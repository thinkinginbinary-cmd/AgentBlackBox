"""Sequential asynchronous boundaries with strict offline replay."""
from . import BlackBox


class AsyncBlackBox(BlackBox):
    """One in-flight boundary per session. Disk IO remains synchronous."""

    def __enter__(self):
        raise TypeError("Use async with AsyncBlackBox")

    async def __aenter__(self):
        return super().__enter__()

    async def __aexit__(self, typ, value, tb):
        return super().__exit__(typ, value, tb)

    async def call(self, name, inputs, execute=None):
        with self._boundary(name, inputs) as event:
            if self.mode == "replay":
                return self._replay(event)
            if not callable(execute):
                raise ValueError("Recording requires async callback")
            try:
                result = await execute()
            except Exception as exc:
                self._record_failure(event, exc)
            return self._record_result(event, result)
