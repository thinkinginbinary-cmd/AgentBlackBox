"""Sequential asynchronous boundaries with strict offline replay."""
import inspect
from . import BlackBox, RecordedFailure, PolicyViolation, snapshot


class AsyncBlackBox(BlackBox):
    """One in-flight boundary per session; concurrent calls invalidate the trace.

    Disk IO remains synchronous. A callback must return an awaitable in record
    mode. No callback is invoked or awaited in replay mode.
    """

    def __enter__(self):
        raise TypeError("Use async with AsyncBlackBox")

    async def __aenter__(self):
        return super().__enter__()

    async def __aexit__(self, typ, value, tb):
        if self.busy:
            self.poisoned = self.closed = True
            # Never finalize a recording while a callback is still running.
            raise RuntimeError("Await all boundary calls before closing")
        return super().__exit__(typ, value, tb)

    async def call(self, name, inputs, execute=None):
        if self.closed or self.poisoned or self.busy:
            self.poisoned = True
            raise RuntimeError("Session closed, invalidated, or concurrent")
        self.busy = True
        before = self.cursor
        try:
            if self.mode == "replay":
                return self._call(name, inputs, None)
            if type(name) is not str or not name:
                raise ValueError("Invalid boundary name")
            inputs = snapshot(inputs)
            if self.policy is not None and self.policy(name, snapshot(inputs)) is not True:
                raise PolicyViolation("Policy denied boundary at step %d" % self.cursor)
            if self.poisoned:
                raise RuntimeError("Session invalidated")
            if not callable(execute):
                raise ValueError("Recording requires async callback")
            event = {"type": "call", "seq": self.cursor, "name": name, "input": inputs}
            try:
                pending = execute()
                if not inspect.isawaitable(pending):
                    raise TypeError("Expected awaitable callback result")
                result = await pending
            except Exception as exc:
                if self.poisoned or self.closed:
                    raise RuntimeError("Session invalidated") from None
                error = type(exc).__name__
                self._append(dict(event, status="error", error=error))
                self.cursor += 1
                raise RecordedFailure(error) from None
            if self.poisoned or self.closed:
                raise RuntimeError("Session invalidated")
            result = snapshot(result)
            self._append(dict(event, status="ok", output=result))
            self.cursor += 1
            return result
        except RecordedFailure:
            if self.cursor == before:
                self.poisoned = True
            raise
        except BaseException:
            self.poisoned = True
            raise
        finally:
            self.busy = False
            # If context exit raced this boundary, release the invalid file.
            if self.closed and self.mode == "record" and not self.file.closed:
                self.file.close()
