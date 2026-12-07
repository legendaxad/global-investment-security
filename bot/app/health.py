"""Heartbeat for the container health check, in both polling and webhook mode.

The bot is a thin client with no database or Redis access, so instead of a Redis key it
touches a local file every HEARTBEAT_SECONDS from inside its event loop. If the loop
hangs or the process dies, the file goes stale and `python -m app.health` exits 1.
"""

import asyncio
import os
import sys
import time
from pathlib import Path

HEARTBEAT_SECONDS = 20
MAX_AGE_SECONDS = 90


def beat(path: str) -> None:
    Path(path).touch()


async def heartbeat_loop(path: str, every: float = HEARTBEAT_SECONDS) -> None:
    while True:
        beat(path)
        await asyncio.sleep(every)


def is_healthy(path: str, max_age: float = MAX_AGE_SECONDS, now: float | None = None) -> bool:
    try:
        age = (now if now is not None else time.time()) - os.stat(path).st_mtime
    except FileNotFoundError:
        return False
    return age <= max_age


if __name__ == "__main__":
    sys.exit(0 if is_healthy(os.environ.get("HEARTBEAT_FILE", "/tmp/bot-heartbeat")) else 1)
