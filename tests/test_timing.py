import logging

import pytest

from app.timing import timed, timer


@timed
def add(a: int, b: int) -> int:
    """Add two numbers."""
    return a + b


@timed
def explode() -> None:
    raise RuntimeError("boom")


def test_timed_returns_the_original_result() -> None:
    assert add(2, 3) == 5


def test_timed_keeps_name_and_docstring() -> None:
    assert add.__name__ == "add"
    assert add.__doc__ == "Add two numbers."


def test_timed_logs_the_name_but_not_the_arguments(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.timing"):
        add(1234, 5678)
    assert "add took" in caplog.text
    assert "1234" not in caplog.text


def test_timer_logs_even_when_the_block_raises(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.timing"), pytest.raises(RuntimeError):
        explode()
    assert "explode took" in caplog.text


def test_timer_works_as_a_with_block(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="app.timing"), timer("load-order"):
        pass
    assert "load-order took" in caplog.text
