"""Since when has this computer been awake?

Containers freeze while the computer sleeps. A thread notes the time every few seconds; a
jump between two notes means everything was frozen in between. Without this, the status
right after waking up looks like a crash ("consumer silent for 93 min").
"""

import threading
import time
from datetime import UTC, datetime, timedelta

TICK_SECONDS = 10
JUMP = timedelta(seconds=60)


class AwakeClock:
    def __init__(self, now: datetime | None = None):
        self.since = self._last = now or datetime.now(UTC)

    def tick(self, now: datetime | None = None) -> datetime:
        """Note the time; return since when the computer has been awake."""
        now = now or datetime.now(UTC)
        if now - self._last > JUMP:
            self.since = now
        self._last = now
        return self.since

    def start(self) -> None:
        def run() -> None:
            while True:
                self.tick()
                time.sleep(TICK_SECONDS)

        threading.Thread(target=run, daemon=True, name="awake-clock").start()
