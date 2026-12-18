"""Exercise folder links with the filesystem backend of the current host."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from flowstate_platform.folder_links import ensure, inspect  # noqa: E402
from flowstate_platform import folder_links  # noqa: E402


def test_inspect_directory_without_windows_mount_tag(tmp_path, monkeypatch):
    monkeypatch.delattr(folder_links.stat, "IO_REPARSE_TAG_MOUNT_POINT", raising=False)
    assert inspect(tmp_path).kind == "directory"


def test_failed_replacement_restores_previous_link(tmp_path, monkeypatch):
    previous, target, link = (tmp_path / name for name in ("previous", "target", "link"))
    previous.mkdir()
    target.mkdir()
    ensure(link, previous, set())
    create = folder_links._create_link

    def fail_new_link(path, destination, kind):
        if destination == target:
            raise OSError("injected creation failure")
        create(path, destination, kind)

    monkeypatch.setattr(folder_links, "_create_link", fail_new_link)
    with pytest.raises(OSError, match="injected creation failure"):
        ensure(link, target, {previous})
    assert link.samefile(previous)


def test_replacement_reports_changed_entry_without_removing_it(tmp_path):
    link, target = tmp_path / "link", tmp_path / "target"
    link.mkdir()
    target.mkdir()
    previous = inspect(link)
    link.rmdir()
    link.write_text("new owner", encoding="utf-8")
    change = folder_links._replace(link, target, previous, "symlink")
    assert change.status == "conflict"
    assert change.detail == f"{link} changed during inspection"
    assert link.read_text(encoding="utf-8") == "new owner"


def test_ensure_creates_native_link_and_then_does_no_work(tmp_path):
    target = tmp_path / "données & %PATH%!"
    target.mkdir()
    link = tmp_path / "aliases" / "répo & %PATH%!"
    assert ensure(link, target, set()).status == "created"
    original = link.lstat()
    assert inspect(link).kind == ("junction" if os.name == "nt" else "symlink")
    assert inspect(link).target == target
    assert link.samefile(target)
    assert ensure(link, target, set()).status == "unchanged"
    current = link.lstat()
    assert (current.st_ino, current.st_ctime_ns) == (original.st_ino, original.st_ctime_ns)


@pytest.mark.parametrize("owns_target", [True, False])
def test_ensure_only_replaces_owned_dangling_link(tmp_path, owns_target):
    previous, target, link = (tmp_path / name for name in ("previous", "current", "link"))
    previous.mkdir()
    target.mkdir()
    ensure(link, previous, set())
    previous.rmdir()
    assert inspect(link).target == previous
    assert inspect(link).dangling
    change = ensure(link, target, {previous} if owns_target else set())
    assert change.status == ("replaced" if owns_target else "conflict")
    assert inspect(link).target == (target if owns_target else previous)
    assert ensure(link, target, set()).status == ("unchanged" if owns_target else "conflict")


def test_ensure_reports_foreign_live_link_and_preserves_its_contents(tmp_path):
    foreign, target, link = (tmp_path / name for name in ("foreign", "target", "link"))
    foreign.mkdir()
    target.mkdir()
    ensure(link, foreign, set())
    (foreign / "keep").write_text("mine", encoding="utf-8")
    change = ensure(link, target, set())
    assert change.status == "conflict"
    assert str(foreign) in change.detail
    assert link.samefile(foreign)
    assert (link / "keep").read_text(encoding="utf-8") == "mine"


def test_ensure_reports_occupied_directory_even_when_allowlisted(tmp_path):
    link, target = tmp_path / "link", tmp_path / "target"
    link.mkdir()
    target.mkdir()
    sentinel = link / "keep"
    sentinel.write_text("mine", encoding="utf-8")
    change = ensure(link, target, {link})
    assert change.status == "conflict"
    assert str(link) in change.detail
    assert inspect(link).kind == "directory"
    assert sentinel.read_text(encoding="utf-8") == "mine"


def test_ensure_replaces_empty_directory_like_the_installer(tmp_path):
    link, target = tmp_path / "link", tmp_path / "target"
    link.mkdir()
    target.mkdir()
    assert ensure(link, target, set()).status == "replaced"
    assert link.samefile(target)


def test_ensure_reports_a_file_and_preserves_it(tmp_path):
    path, target = tmp_path / "file", tmp_path / "target"
    path.write_text("mine", encoding="utf-8")
    target.mkdir()
    assert ensure(path, target, {path}).status == "conflict"
    assert path.read_text(encoding="utf-8") == "mine"


def test_ensure_requires_existing_directory_before_removing_owned_link(tmp_path):
    previous, target, link = (tmp_path / name for name in ("previous", "missing", "link"))
    previous.mkdir()
    ensure(link, previous, set())
    change = ensure(link, target, {previous})
    assert change.status == "conflict"
    assert str(target) in change.detail
    assert link.samefile(previous)


@pytest.mark.parametrize("dangling", [True, False])
def test_inspect_native_link_keeps_target_when_it_disappears(tmp_path, dangling):
    target, link = tmp_path / "target", tmp_path / "links" / "link"
    target.mkdir()
    if os.name == "nt":
        ensure(link, target, set())
    else:
        link.parent.mkdir()
        link.symlink_to(Path("..") / target.name, target_is_directory=True)
    if dangling:
        target.rmdir()
    state = inspect(link)
    assert state.target == target
    assert state.dangling is dangling
