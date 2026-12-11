"""Async basics for PartFlow: doing waiting-work concurrently, and not blocking the loop."""

import asyncio
import time


async def fake_io(label: str, seconds: float) -> str:
    """Stands in for a network call (database, Redis, another service)."""
    await asyncio.sleep(seconds)  # "I'm waiting, someone else can run meanwhile"
    return label


async def fetch_all(jobs: list[tuple[str, float]]) -> list[str]:
    """Run all jobs at the same time. Total time is about the slowest one, not the sum."""
    return list(await asyncio.gather(*(fake_io(label, secs) for label, secs in jobs)))


def blocking_work(seconds: float) -> str:
    """Stands in for a blocking library call (a sync SDK, a big file read, heavy CPU)."""
    time.sleep(seconds)  # freezes whatever thread it runs on
    return "done"


async def run_blocking_safely(seconds: float) -> str:
    """Run blocking code in a helper thread so the event loop keeps serving others."""
    return await asyncio.to_thread(blocking_work, seconds)
