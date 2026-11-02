import asyncio
import time


class Pacer:
    """Spaces outbound requests at least `interval` seconds apart, across all concurrent callers.

    The screen asks for several companies at once (asyncio.gather) but a provider's limit is per
    key or per IP, not per company, so every caller shares one pacer.

    There is no `await` between reading and updating `_next_slot`, and asyncio only switches tasks
    at an `await`, so two callers can never claim the same slot. (In Java/C# this would need a
    lock; here the single-threaded event loop does that job.)
    """

    def __init__(self) -> None:
        self._next_slot = 0.0

    async def wait(self, interval: float) -> None:
        now = time.monotonic()
        slot = max(now, self._next_slot)
        self._next_slot = slot + interval
        if slot > now:
            await asyncio.sleep(slot - now)

    def reset(self) -> None:
        self._next_slot = 0.0
