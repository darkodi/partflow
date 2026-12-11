import pytest

from app.batching import batches


def test_splits_into_groups_and_keeps_the_leftover() -> None:
    result = list(batches(list(range(25)), size=10))
    assert [len(group) for group in result] == [10, 10, 5]


def test_empty_list_gives_no_groups() -> None:
    assert list(batches([], size=10)) == []


def test_values_are_lazy_one_group_per_next() -> None:
    gen = batches([1, 2, 3, 4, 5], size=2)
    assert next(gen) == [1, 2]
    assert next(gen) == [3, 4]
    assert next(gen) == [5]
    with pytest.raises(StopIteration):
        next(gen)


def test_a_generator_can_only_be_used_once() -> None:
    gen = batches([1, 2, 3], size=2)
    assert len(list(gen)) == 2
    assert list(gen) == []


@pytest.mark.parametrize("size", [0, -1])
def test_bad_size_is_rejected_when_iteration_starts(size: int) -> None:
    with pytest.raises(ValueError, match="size"):
        next(batches([1, 2, 3], size=size))
