"""Private branch handoff uses disposable Git repositories and no live network."""
import io
import os
from pathlib import Path
import subprocess
import sys

import pytest

from test_worktree_sweep import git


def test_missing_private_route(tmp_path):
    env = dict(os.environ, HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    script = Path(__file__).with_name("mac_branch.py")
    result = subprocess.run([sys.executable, script, "send", "topic"], cwd=tmp_path,
                            env=env, capture_output=True, text=True)
    assert result.returncode != 0
    assert "link_url" in result.stderr and "config.json" in result.stderr


@pytest.fixture
def transfer(tmp_path):
    pc, mac = tmp_path / "pc", tmp_path / "mac"
    git(tmp_path, "init", "-b", "base", str(pc))
    git(pc, "config", "user.name", "test")
    git(pc, "config", "user.email", "test@example.invalid")
    git(pc, "commit", "--allow-empty", "-m", "base")
    git(pc, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(tmp_path, "clone", str(pc), str(mac))
    git(pc, "checkout", "-b", "topic/a")
    git(pc, "commit", "--allow-empty", "-m", "branch")
    return pc, mac, tmp_path


def test_round_trip(transfer):
    import mac_branch as mb
    pc, mac, folder = transfer
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic/a")
    assert sha == git(pc, "rev-parse", "HEAD")
    mb.receive(mac, url, "topic/a", sha)
    assert git(mac, "rev-parse", "refs/heads/topic/a") == sha
    assert git(mac, "branch", "--show-current") == "base"


def test_mismatch_no_refs(transfer):
    import mac_branch as mb
    pc, mac, folder = transfer
    url, _ = mb.send(pc, folder, folder.as_uri(), "topic/a")
    before = git(mac, "show-ref")
    with pytest.raises(ValueError, match="SHA"):
        mb.receive(mac, url, "topic/a", git(mac, "rev-parse", "HEAD"))
    assert git(mac, "show-ref") == before
    assert git(pc, "rev-parse", "HEAD") not in git(mac, "cat-file", "--batch-all-objects", "--batch-check")


def test_fast_forward(transfer):
    import mac_branch as mb
    pc, mac, folder = transfer
    git(mac, "branch", "topic/a")
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic/a")
    mb.receive(mac, url, "topic/a", sha)
    assert git(mac, "rev-parse", "topic/a") == sha


@pytest.mark.parametrize("linked", [False, True])
def test_checked_out_branch_refused(transfer, linked):
    import mac_branch as mb
    pc, mac, folder = transfer
    git(mac, "branch", "topic/a")
    args = ("worktree", "add", str(folder / "linked")) if linked else ("checkout",)
    git(mac, *args, "topic/a")
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic/a")
    with pytest.raises(ValueError, match="checked out"):
        mb.receive(mac, url, "topic/a", sha)
    assert git(mac, "rev-parse", "topic/a") == git(mac, "rev-parse", "base")


def test_descendant_is_not_the_destination(transfer):
    import mac_branch as mb
    pc, mac, folder = transfer
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic/a")
    mb.receive(mac, url, "topic/a", sha)
    git(pc, "branch", "-m", "topic")
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic")
    with pytest.raises(ValueError, match="conflict"):
        mb.receive(mac, url, "topic", sha)
    assert git(mac, "rev-parse", "topic/a") == sha


def test_unrelated_refused(transfer):
    import mac_branch as mb
    pc, mac, folder = transfer
    root = git(pc, "commit-tree", "HEAD^{tree}", "-m", "independent")
    git(pc, "update-ref", "refs/heads/topic/a", root)
    git(mac, "branch", "topic/a")
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic/a")
    with pytest.raises(ValueError, match="non-fast-forward"):
        mb.receive(mac, url, "topic/a", sha)


def test_failed_send_preserves_previous_bundle(transfer):
    import mac_branch as mb
    pc, mac, folder = transfer
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic/a")
    git(pc, "commit", "--allow-empty", "-m", "later")
    with pytest.raises(ValueError, match="private route"):
        mb.send(pc, folder, folder.as_uri(), "topic/a", opener=lambda _: io.BytesIO(b"wrong"))
    mb.receive(mac, url, "topic/a", sha)
    assert git(mac, "rev-parse", "topic/a") == sha


def test_mount_hides_listing(tmp_path):
    import mac_branch as mb
    server = tmp_path / ".agents/devserver"
    server.mkdir(parents=True)
    (server / "mounts.json").write_text('{"mac-branches": "."}')
    with pytest.MonkeyPatch.context() as patch:
        patch.chdir(tmp_path)
        assert (mb.mount(tmp_path) / "index.html").read_bytes() == b""


def test_dash_branch_refused(transfer):
    import mac_branch as mb
    pc, _, folder = transfer
    git(pc, "update-ref", "refs/heads/-topic", "HEAD")
    with pytest.raises(ValueError, match="dash"):
        mb.send(pc, folder, folder.as_uri(), "-topic")


def test_rewind_refused(transfer):
    import mac_branch as mb
    pc, mac, folder = transfer
    url, sha = mb.send(pc, folder, folder.as_uri(), "topic/a")
    saved = next(folder.glob("*.bundle")).read_bytes()
    git(pc, "commit", "--allow-empty", "-m", "later")
    latest, tip = mb.send(pc, folder, folder.as_uri(), "topic/a")
    assert len(list(folder.glob("*.bundle"))) == 1
    mb.receive(mac, latest, "topic/a", tip)
    with pytest.raises(ValueError, match="fast-forward"):
        mb.receive(mac, url, "topic/a", sha, opener=lambda _: io.BytesIO(saved))
    assert git(mac, "rev-parse", "topic/a") == tip


def test_wrong_mount(transfer):
    import mac_branch as mb
    pc, _, folder = transfer
    with pytest.raises(ValueError, match="private route"):
        mb.send(pc, folder, folder.as_uri(), "topic/a", opener=lambda _: io.BytesIO(b"wrong"))
    assert not list(folder.glob("*.bundle"))


def test_expiry(transfer):
    import mac_branch as mb
    pc, _, folder = transfer
    stale, fresh = folder / "stale.bundle", folder / "fresh.bundle"
    stale.touch()
    fresh.touch()
    os.utime(stale, (0, 0))
    mb.send(pc, folder, folder.as_uri(), "topic/a")
    assert not stale.exists()
    assert fresh.exists()


def test_secret_removed_at_tip_still_refused(transfer):
    import mac_branch as mb
    pc, _, folder = transfer
    (pc / "settings").write_text("password=" + "synthetic-value")
    git(pc, "add", "settings")
    git(pc, "commit", "-m", "add")
    git(pc, "rm", "settings")
    git(pc, "commit", "-m", "remove")
    with pytest.raises(ValueError, match="secret"):
        mb.send(pc, folder, folder.as_uri(), "topic/a")
    assert not list(folder.glob("*.bundle"))
