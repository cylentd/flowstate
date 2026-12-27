"""AC3 CLI integration. Only verified, independent files can serve as cache hits."""
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent_storage_fixture import storage  # noqa: F401


DATA = b"original\x00\xff\r\n"
LINK = r"\b(?:\w*links?|linked|hardlinked|symlinked|junction|reparse)\b"
BLOCKED = LINK + r"|\b(?:cache|corrupt|mismatch|digest)\b"


@pytest.fixture()
def asset(storage):
    source = storage.home / "source.bin"
    source.write_bytes(DATA)
    cache = storage.root / "cache"
    entry = cache / hashlib.sha256(DATA).hexdigest()
    return SimpleNamespace(source=source, cache=cache, entry=entry)


def cache_path(storage, asset, source):
    printed = storage.success("asset", source)
    assert printed == str(asset.entry)
    assert list(asset.cache.iterdir()) == [asset.entry]
    return Path(printed)


def identity(path):
    info = path.stat()
    return info.st_ino, info.st_mtime_ns, info.st_nlink, path.read_bytes()


def test_AC3_detached_copy_preserves_input(storage, asset):
    before = identity(asset.source)
    cached = cache_path(storage, asset, asset.source)
    assert cached.read_bytes() == DATA
    assert not cached.samefile(asset.source)
    assert not cached.is_symlink()
    assert identity(asset.source) == before


def test_AC3_identical_bytes_across_names_reuse_verified_entry(storage, asset):
    other = storage.base / "different.dat"
    other.write_bytes(DATA)
    first = cache_path(storage, asset, asset.source)
    before = identity(first)
    source_before = identity(other)
    second = cache_path(storage, asset, other)
    assert identity(other) == source_before
    assert other.stat().st_nlink == 1
    assert asset.source.read_bytes() == DATA
    assert second == first
    assert identity(second) == before
    assert second.read_bytes() == DATA


def test_AC3_changed_input_leaves_first_copy_intact(storage, asset):
    first = cache_path(storage, asset, asset.source)
    original = identity(first)
    asset.source.write_bytes(b"changed")
    before = identity(asset.source)
    expected = asset.cache / hashlib.sha256(b"changed").hexdigest()
    printed = storage.success("asset", asset.source)
    assert printed == str(expected)
    assert set(asset.cache.iterdir()) == {asset.entry, expected}
    assert identity(first) == original and first.read_bytes() == DATA
    assert not expected.samefile(asset.source) and not expected.is_symlink()
    assert expected.read_bytes() == b"changed"
    assert identity(asset.source) == before


def test_AC3_rejects_directory_at_digest_without_modifying_contents(storage, asset):
    asset.entry.mkdir(parents=True)
    sentinel = asset.entry / "only-copy.dat"
    sentinel.write_bytes(b"preserve")
    before = storage.snapshot()
    source = identity(asset.source)
    storage.rejected(BLOCKED + "|directory|regular file|not a file", "asset", asset.source)
    assert storage.snapshot() == before
    assert sentinel.read_bytes() == b"preserve"
    assert identity(asset.source) == source


def test_AC3_same_size_corruption_is_never_overwritten(storage, asset):
    asset.cache.mkdir()
    asset.entry.write_bytes(DATA[::-1])
    storage.rejected(BLOCKED, "asset", asset.source)
    assert asset.entry.read_bytes() == DATA[::-1]
    assert asset.source.read_bytes() == DATA


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "linked-parent"])
def test_AC3_rejects_linked_sources_before_caching(storage, asset, kind):
    alias = storage.base / "alias"
    if kind == "linked-parent":
        alias.symlink_to(storage.home, target_is_directory=True)
        source = alias / asset.source.name
    elif kind == "hardlink":
        alias.hardlink_to(asset.source)
        source = asset.source
    else:
        alias.symlink_to(asset.source)
        source = alias
    storage.rejected(LINK, "asset", source)
    assert not asset.cache.exists()
    assert asset.source.read_bytes() == DATA
    assert (alias if kind == "hardlink" else source).samefile(asset.source)


@pytest.mark.parametrize("name", ["home", "missing"])
def test_AC3_rejects_directory_or_missing_input(storage, asset, name):
    storage.rejected("input|source|regular file|not a file|missing|no such file|directory",
                     "asset", storage.base / name)
    assert not asset.entry.exists()


def test_AC3_rejects_redirected_cache_directory(storage, asset):
    target = storage.base / "other"
    target.mkdir()
    asset.cache.symlink_to(target, target_is_directory=True)
    storage.rejected(BLOCKED, "asset", asset.source)
    assert not list(target.iterdir())


@pytest.mark.parametrize("kind", ["symlink", "hardlink", "independent-hardlink"])
def test_AC3_rejects_linked_cache_even_when_contents_match(storage, asset, kind):
    target = asset.source
    if kind == "independent-hardlink":
        target = storage.base / "independent.bin"
        target.write_bytes(DATA)
    asset.cache.mkdir()
    link = asset.entry.symlink_to if kind == "symlink" else asset.entry.hardlink_to
    link(target)
    before = identity(asset.source)
    storage.rejected(BLOCKED, "asset", asset.source)
    assert asset.entry.is_symlink() == (kind == "symlink")
    assert target.samefile(asset.entry)
    assert target.read_bytes() == DATA
    assert identity(asset.source) == before
