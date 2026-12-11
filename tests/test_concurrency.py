import asyncio
import time
from collections.abc import Awaitable, Callable

from app.concurrency import blocking_work, fetch_all, run_blocking_safely


def test_gather_runs_jobs_at_the_same_time() -> None:
    jobs = [("a", 0.1), ("b", 0.1), ("c", 0.1)]
    start = time.perf_counter()
    result = asyncio.run(fetch_all(jobs))
    elapsed = time.perf_counter() - start

    assert result == ["a", "b", "c"]  # results keep the input order
    assert elapsed < 0.25  # one at a time would take 0.3 s


async def _count_ticks(stop: asyncio.Event) -> int:
    """A 'heartbeat': proves whether the event loop is still alive."""
    ticks = 0
    while not stop.is_set():
        await asyncio.sleep(0.01)
        ticks += 1
    return ticks


async def _ticks_during(call: Callable[[], Awaitable[object]]) -> int:
    stop = asyncio.Event()
    ticker = asyncio.create_task(_count_ticks(stop))
    await asyncio.sleep(0)  # let the heartbeat start
    await call()
    stop.set()
    return await ticker


async def _blocking_inline() -> None:
    blocking_work(0.1)  # the mistake: blocking call directly inside async code


def test_blocking_call_freezes_the_event_loop() -> None:
    ticks = asyncio.run(_ticks_during(_blocking_inline))
    assert ticks <= 2  # heartbeat was frozen for the whole 0.1 s


def test_to_thread_keeps_the_event_loop_alive() -> None:
    ticks = asyncio.run(_ticks_during(lambda: run_blocking_safely(0.1)))
    assert ticks >= 5  # heartbeat kept going while the blocking work ran
