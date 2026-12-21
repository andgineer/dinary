"""Tell the refresh task that the data behind the Recurring screen changed."""

import asyncio
import contextlib
import threading
from collections.abc import Iterator


class RefreshSignal:
    """Coalesces requests from any thread. Requests before the task starts are not lost,
    because the task always refreshes when it starts."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._event: asyncio.Event | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        # Requests are numbered so that one arriving during a refresh is never taken as handled.
        self._requested = 0
        self._handled = 0
        self._running = False
        self._failed = False

    def attach(self) -> None:
        with self._lock:
            self._event = asyncio.Event()
            self._loop = asyncio.get_running_loop()
            self._handled = self._requested
            self._running = self._failed = False

    def detach(self) -> None:
        with self._lock:
            self._event, self._loop = None, None

    @property
    def is_attached(self) -> bool:
        return self._loop is not None

    @property
    def is_pending(self) -> bool:
        """True while a change may be missing from the published result."""
        with self._lock:
            pending = self._requested != self._handled or self._running
            return self._loop is not None and pending

    @property
    def is_failing(self) -> bool:
        return self.is_attached and self._failed

    def request(self) -> None:
        with self._lock:
            event, loop = self._event, self._loop
            if event is None or loop is None:
                return
            self._requested += 1
        # The loop can close between the check and the call while the server stops.
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(event.set)

    async def wait(self, timeout: float) -> None:
        """Wait for a request or the timeout. Called only by the refresh task."""
        event = self._event
        if event is None:
            raise RuntimeError("The refresh task is not running")
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(event.wait(), timeout)
        # Only the waiting task clears the wake-up, so a late one costs one empty pass.
        event.clear()

    @contextlib.contextmanager
    def refreshing(self) -> Iterator[None]:
        """Mark one refresh. A failed one leaves the request open."""
        with self._lock:
            self._running = True
            covered = self._requested
        try:
            yield
        except BaseException:
            with self._lock:
                self._failed = True
            raise
        else:
            with self._lock:
                self._handled = max(self._handled, covered)
                self._failed = False
        finally:
            with self._lock:
                self._running = False


refresh_signal = RefreshSignal()


def request_refresh() -> None:
    """Call after committing a change to expenses, categories of expenses or user rules."""
    refresh_signal.request()
