"""AC2 CLI integration. Apply the optional frame cap before rendering."""
import pytest

from agent_storage_fixture import storage  # noqa: F401


@pytest.mark.parametrize("count", [1, 2, 11, 12])
def test_AC2_small_sequences_keep_every_frame(storage, count):
    assert storage.success("sample", count).split() == list(map(str, range(count)))


@pytest.mark.parametrize("count", [13, 23, 24, 115, 10001])
def test_AC2_long_sequences_keep_twelve_evenly_spaced_frames(storage, count):
    indexes = list(map(int, storage.success("sample", count).split()))
    gaps = [right - left for left, right in zip(indexes, indexes[1:])]
    assert len(indexes) == 12
    assert (indexes[0], indexes[-1]) == (0, count - 1)
    assert min(gaps) > 0
    assert max(gaps) - min(gaps) <= 1


@pytest.mark.parametrize("count", ["", "-1", "0", "1.5", "no"])
def test_AC2_rejects_nonpositive_or_noninteger_counts(storage, count):
    storage.rejected("count|positive|integer", "sample", count)
