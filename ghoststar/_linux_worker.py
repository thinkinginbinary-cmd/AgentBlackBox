"""Linux replay-worker policy. Install once in the child, before importing the agent."""
import ctypes as C
import errno
import os
from pathlib import Path
import socket
import sys
import sysconfig
import termios


# Linux UAPI: landlock.h. ABI 3 mediates cross-directory references and truncation.
_WRITE_FILE = 1 << 1
_READ_FILE = 1 << 2
_READ_DIR = 1 << 3
_REMOVE_DIR = 1 << 4
_REMOVE_FILE = 1 << 5
_MAKE_DIR = 1 << 7
_MAKE_REG = 1 << 8
_REFER = 1 << 13
_TRUNCATE = 1 << 14
_HANDLED = (1 << 15) - 1
_READ_ONLY = _READ_FILE | _READ_DIR
_SCRATCH = (_READ_ONLY | _WRITE_FILE | _REMOVE_DIR | _REMOVE_FILE |
            _MAKE_DIR | _MAKE_REG | _REFER | _TRUNCATE)

_SCMP_ACT_ERRNO = 0x00050000
_SCMP_ACT_ALLOW = 0x7fff0000
_SCMP_CMP_EQ = 4


class _PathRule(C.Structure):
    _pack_ = 1
    _fields_ = [("allowed_access", C.c_uint64), ("parent_fd", C.c_int32)]


class _ArgCmp(C.Structure):
    _fields_ = [("arg", C.c_uint), ("op", C.c_uint),
                ("datum_a", C.c_uint64), ("datum_b", C.c_uint64)]


def _checked(value):
    if value < 0:
        number = C.get_errno()
        raise OSError(number, os.strerror(number))
    return value


def _libseccomp():
    lib = C.CDLL("libseccomp.so.2", use_errno=True)
    lib.seccomp_syscall_resolve_name.argtypes = [C.c_char_p]
    lib.seccomp_init.argtypes = [C.c_uint32]
    lib.seccomp_init.restype = C.c_void_p
    lib.seccomp_rule_add_array.argtypes = [C.c_void_p, C.c_uint32, C.c_int, C.c_uint, C.POINTER(_ArgCmp)]
    lib.seccomp_load.argtypes = [C.c_void_p]
    lib.seccomp_release.argtypes = [C.c_void_p]
    lib.seccomp_release.restype = None
    return lib


def _restrict_files(lib, libc, readonly, scratch):
    def syscall(name, *args):
        number = lib.seccomp_syscall_resolve_name(name)
        if number < 0:
            raise OSError(errno.ENOSYS, "Unknown Landlock syscall")
        return _checked(libc.syscall(number, *args))

    abi = syscall(b"landlock_create_ruleset", None, 0, 1)
    if abi < 3:
        raise OSError(errno.ENOTSUP, "Landlock ABI 3 required")
    handled = C.c_uint64(_HANDLED)
    ruleset = syscall(b"landlock_create_ruleset", C.byref(handled), C.sizeof(handled), 0)
    try:
        grants = [(path, _READ_ONLY) for path in readonly]
        grants.append((scratch, _SCRATCH))
        for path, access in grants:
            fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
            try:
                rule = _PathRule(access, fd)
                syscall(b"landlock_add_rule", ruleset, 1, C.byref(rule), 0)
            finally:
                os.close(fd)
        syscall(b"landlock_restrict_self", ruleset, 0)
    finally:
        os.close(ruleset)


# Keep the syscall surface small. Landlock mediates path-based opens and writes.
# Normal external sockets, process creation, exec and path metadata changes are
# outside this profile. Asyncio can use a local socketpair as a wakeup channel.
_ALLOWED = """
read write readv writev pread64 pwrite64 close close_range lseek dup dup2 dup3 fcntl
fstat newfstatat stat lstat statx statfs fstatfs getdents64 open openat
access faccessat faccessat2 readlink readlinkat getcwd chdir fchdir
mkdir mkdirat unlink unlinkat rmdir rename renameat renameat2 truncate ftruncate
fsync fdatasync flock umask getpid getppid gettid getuid geteuid getgid getegid
getrandom clock_gettime clock_getres gettimeofday time clock_nanosleep nanosleep
brk mmap mprotect munmap mremap madvise futex futex_waitv sched_yield
rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack restart_syscall
exit exit_group poll ppoll select pselect6 epoll_create epoll_create1 epoll_ctl
epoll_wait epoll_pwait epoll_pwait2 eventfd2 pipe pipe2 recvfrom getsockname
getpeername getsockopt shutdown getrusage times uname sched_getaffinity
""".split()


def _restrict_syscalls(lib):
    context = lib.seccomp_init(_SCMP_ACT_ERRNO | errno.EPERM)
    if not context:
        raise OSError(errno.ENOMEM, "Cannot initialize seccomp")

    def allow(name, comparison=None):
        number = lib.seccomp_syscall_resolve_name(name.encode("ascii"))
        if number < 0:  # No such native syscall on this architecture.
            return
        condition = C.byref(comparison) if comparison is not None else None
        result = lib.seccomp_rule_add_array(context, _SCMP_ACT_ALLOW, number, int(condition is not None), condition)
        if result < 0:
            raise OSError(-result, "Cannot configure seccomp rule")

    try:
        for name in _ALLOWED:
            allow(name)
        allow("socketpair", _ArgCmp(0, _SCMP_CMP_EQ, socket.AF_UNIX, 0))
        allow("ioctl", _ArgCmp(1, _SCMP_CMP_EQ, termios.FIONBIO, 0))  # Socket nonblocking mode.
        allow("sendto", _ArgCmp(4, _SCMP_CMP_EQ, 0, 0))  # Connected local pair only.
        result = lib.seccomp_load(context)
        if result < 0:
            raise OSError(-result, "Cannot install seccomp policy")
    finally:
        lib.seccomp_release(context)


def restrict_worker(agent_root, site_dirs):
    """Return only once both kernel policies are active. Never called in parent."""
    if sys.platform != "linux":
        raise OSError(errno.ENOTSUP, "Restricted workers require Linux")
    readonly = {Path(agent_root).resolve(), Path(__file__).resolve().parent}
    readonly.update(Path(sysconfig.get_path(key)).resolve() for key in ("stdlib", "platstdlib"))
    readonly.update(Path(path).resolve() for path in site_dirs)
    if any(path.parent == path for path in readonly):
        raise ValueError("Choose a narrower agent or runtime root")
    lib = _libseccomp()
    libc = C.CDLL(None, use_errno=True)
    libc.syscall.restype = C.c_long
    _checked(libc.prctl(38, 1, 0, 0, 0))  # PR_SET_NO_NEW_PRIVS
    _restrict_files(lib, libc, readonly, Path.cwd())
    _restrict_syscalls(lib)
