"""Split a long list into small groups (SQS accepts at most 10 messages per call)."""

from collections.abc import Iterator


def batches[T](items: list[T], size: int = 10) -> Iterator[list[T]]:
    """Yield `items` in groups of at most `size`, one group at a time."""
    if size <= 0:
        raise ValueError("size must be greater than 0")
    for start in range(0, len(items), size):
        yield items[start : start + size]
