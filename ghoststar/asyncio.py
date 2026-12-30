"""Sequential asynchronous boundaries with durable, off-loop recording."""
import asyncio

from . import Ghoststar, RecordedFailure


class AsyncGhoststar(Ghoststar):
    """Await durable writes. An active boundary owns the session until it finishes."""

    def _open_record(self, path):
        # Construction cannot await. Open on async entry or the first direct call.
        self._record_path = path
        self.file = None
        self._io_lock = asyncio.Lock()

    async def _disk_io(self, operation, *args):
        async def run():
            async with self._io_lock:
                return await asyncio.to_thread(operation, *args)

        # A running filesystem operation cannot be cancelled. Drain it before
        # releasing session ownership, even if the caller is cancelled again.
        task = asyncio.create_task(run())
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError as cancelled:
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    continue
                except Exception as exc:
                    raise cancelled from exc
            if not task.cancelled() and task.exception() is not None:
                raise cancelled from task.exception()
            raise

    async def _ensure_open(self):
        if self.file is None:
            await self._disk_io(super()._open_record, self._record_path)
        self._check_active()

    def __enter__(self):
        raise TypeError("Use async with AsyncGhoststar")

    async def __aenter__(self):
        super().__enter__()
        if self.mode == "record":
            self.busy = True
            try:
                await self._ensure_open()
            except BaseException:
                self.closed = self.poisoned = True
                if self.file is not None:
                    await self._disk_io(self.file.close)
                raise
            finally:
                self.busy = False
        return self

    async def __aexit__(self, typ, value, tb):
        if self.mode == "replay":
            return super().__exit__(typ, value, tb)
        self.closed = True
        if self.busy:
            self.poisoned = True
            # A header or call write may still own the descriptor.
            await self._disk_io(self._close_if_open)
            raise RuntimeError("Finish all boundary calls before closing")
        return await self._disk_io(super().__exit__, typ, value, tb)

    def _close_if_open(self):
        if self.file is not None:
            self.file.close()

    async def call(self, name, inputs, execute=None):
        with self._boundary(name, inputs) as event:
            if self.mode == "replay":
                return self._replay(event)
            await self._ensure_open()
            if not callable(execute):
                raise ValueError("Recording requires async callback")
            try:
                result = await execute()
            except Exception as exc:
                self._check_active()
                error = type(exc).__name__
                await self._disk_io(self._append, dict(event, status="error", error=error))
                self._check_active()
                self.cursor += 1
                raise RecordedFailure(error) from None
            result, event = self._result_event(event, result)
            await self._disk_io(self._append, event)
            self._check_active()
            self.cursor += 1
            return result


AsyncBlackBox = AsyncGhoststar
