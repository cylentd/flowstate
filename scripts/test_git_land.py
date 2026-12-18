"""Tests for scripts/git-land.sh against a throwaway bare origin. Never touches a real remote."""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_suites import git_bash  # noqa: E402

LAND_SCRIPT = ROOT / "scripts" / "git-land.sh"
# Five sequential runs on a loaded Windows host reached Git p95 1.6 s and Bash p95 10.1 s.
GIT_TIMEOUT_S = 15
GIT_LAND_TIMEOUT_S = 45
TIMELOG_FIELDS = [
    "branch",
    "commits",
    "deletions",
    "files",
    "insertions",
    "kind",
    "landed",
    "minutes",
    "repo",
    "repo_id",
    "result",
    "start",
]
ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
GITCONFIG = "[user]\n\tname = t\n\temail = t@t\n[commit]\n\tgpgsign = false\n[core]\n\thooksPath = {hooks}\n"


def _hours_ago(hours: int) -> str:
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")


class LandRepo:
    """Isolated bare origin + main checkout + linked worktrees under a pytest tmp_path."""

    def __init__(self, root: Path, bash: str, template: tuple[Path, Path] | None = None):
        self.root, self.bash = root, bash
        self.origin, self.main, self.timelog = root / "origin.git", root / "main", root / "lands.jsonl"
        self.home, self.gitconfig = root / "home", root / "gitconfig"
        self.gitconfig.write_text(GITCONFIG.format(hooks=(root / "nohooks").as_posix()), encoding="utf-8", newline="\n")
        if template is not None:
            shutil.copytree(template[0], self.origin)
            shutil.copytree(template[1], self.main)
            return
        self.git(root, "init", "--quiet", "--bare", "-b", "main", str(self.origin))
        self.git(root, "clone", "--quiet", str(self.origin), str(self.main))
        self.git(self.main, "commit", "--quiet", "--allow-empty", "-m", "base")
        self.git(self.main, "push", "--quiet", "origin", "main")
        # Main and every linked test checkout are siblings of the copied bare remote.
        self.git(self.main, "config", "remote.origin.url", "../origin.git")

    def _env(self, overrides: dict[str, str | None] | None = None) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        for key in ("AGENT_LAND_RUN", "AGENT_LAND_TIMER", "STALE_BASE", "STALE_BASE_TODAY"):
            env.pop(key, None)
        env.update({"HOME": self.home.as_posix(), "USERPROFILE": str(self.home),
                    "GIT_CONFIG_GLOBAL": str(self.gitconfig), "GIT_CONFIG_NOSYSTEM": "1"})
        for key, val in (overrides or {}).items():
            if val is None:
                env.pop(key, None)
            else:
                env[key] = val
        return env

    def git(self, cwd: Path, *args: str, env: dict[str, str] | None = None, check: bool = True):
        cmd = ["git", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null",
               "-c", "user.name=t", "-c", "user.email=t@t", *args]
        done = subprocess.run(cmd, cwd=cwd, env=self._env(env), stdin=subprocess.DEVNULL,
                              capture_output=True, encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_S)
        if check and done.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} failed ({done.returncode}): {done.stderr}")
        return done

    def rev_parse(self, repo: Path, ref: str = "HEAD") -> str:
        return self.git(repo, "rev-parse", ref).stdout.strip()

    def branch_exists(self, branch: str) -> bool:
        return self.git(self.main, "rev-parse", "--verify", "--quiet", branch, check=False).returncode == 0

    def add_worktree(self, branch: str, name: str | None = None, base: str = "origin/main",
                     env: dict[str, str] | None = None) -> Path:
        wt = self.root / (name or f"w-{branch}")
        self.git(self.main, "worktree", "add", "--quiet", "-b", branch, str(wt), base, env=env)
        return wt

    def write_and_commit(self, wt: Path, files: dict[str, str], message: str,
                         env: dict[str, str] | None = None) -> None:
        for rel, content in files.items():
            target = wt / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8", newline="\n")
        self.git(wt, "add", ".")
        self.git(wt, "commit", "--quiet", "-m", message, env=env)

    def land(self, cwd: Path, script: Path = LAND_SCRIPT,
             env_overrides: dict[str, str | None] | None = None) -> subprocess.CompletedProcess[str]:
        overrides: dict[str, str | None] = {"AGENT_TIMELOG": self.timelog.as_posix(), "LAND_PYTHON": sys.executable}
        if env_overrides:
            overrides.update(env_overrides)
        return subprocess.run([self.bash, script.as_posix()], cwd=cwd, env=self._env(overrides),
                              stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=GIT_LAND_TIMEOUT_S)

    def seed_main(self, files: dict[str, str], message: str) -> None:
        self.write_and_commit(self.main, files, message)
        self.git(self.main, "push", "--quiet", "origin", "main")

    def land_branch(self, branch: str, message: str, *filenames: str) -> subprocess.CompletedProcess[str]:
        wt = self.add_worktree(branch, base="origin/main")
        self.write_and_commit(wt, {name: f"{branch}\n" for name in filenames}, message)
        return self.land(wt)

    def timelog_entries(self) -> list[dict]:
        if not self.timelog.exists():
            return []
        return [json.loads(line) for line in self.timelog.read_text(encoding="utf-8").splitlines() if line.strip()]

    def make_stale_squash(self, branch: str = "stale9") -> Path:
        wt = self.add_worktree(branch, name="wt9", base="origin/main")
        self.seed_main({"m9.txt": "main9\n"}, "main moves on")
        self.write_and_commit(wt, {"s9.txt": "s\n"}, "work")
        self.git(wt, "reset", "--quiet", "--soft", "origin/main")
        self.git(wt, "commit", "--quiet", "-m", "squash")
        return wt

    def setup_installed_alias(self, canonical_body: str | None, legacy_body: str) -> tuple[Path, Path, dict[str, str]]:
        guard_home = self.root / "home with spaces"
        canonical = guard_home / "Projects" / "flowstate" / "scripts"
        legacy = guard_home / "Github" / "agent-config" / "scripts"
        canonical.mkdir(parents=True)
        legacy.mkdir(parents=True)
        alias_copy = self.root / "alias-copy.sh"
        shutil.copy2(LAND_SCRIPT, alias_copy)
        if canonical_body is not None:
            (canonical / "stale_base.py").write_text(canonical_body, encoding="utf-8", newline="\n")
        (legacy / "stale_base.py").write_text(legacy_body, encoding="utf-8", newline="\n")
        wt = self.add_worktree("installed9", name="wt11", base="origin/main")
        self.git(wt, "commit", "--quiet", "--allow-empty", "-m", "installed")
        return wt, alias_copy, {"HOME": guard_home.as_posix(), "STALE_BASE": ""}


@pytest.fixture(scope="module")
def _template_repo(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path, str]:
    bash = git_bash()
    base = LandRepo(tmp_path_factory.mktemp("git_land_template"), bash=bash)
    return base.origin, base.main, bash


@pytest.fixture
def repo(tmp_path: Path, _template_repo: tuple[Path, Path, str]) -> LandRepo:
    origin, main, bash = _template_repo
    return LandRepo(tmp_path, bash=bash, template=(origin, main))


@pytest.fixture(scope="module")
def main_refusal(tmp_path_factory, _template_repo):
    origin, main, bash = _template_repo
    repo = LandRepo(tmp_path_factory.mktemp("land_main_refusal"), bash, (origin, main))
    result = repo.land(repo.main)
    return result, repo.timelog_entries()


@pytest.fixture(scope="module")
def dirty_refusal(tmp_path_factory, _template_repo):
    origin, main, bash = _template_repo
    repo = LandRepo(tmp_path_factory.mktemp("land_dirty_refusal"), bash, (origin, main))
    wt = repo.add_worktree("dirty")
    repo.write_and_commit(wt, {"d.txt": "d\n"}, "dirty")
    (wt / "d.txt").write_text("changed\n", encoding="utf-8", newline="\n")
    result = repo.land(wt)
    return result, repo.branch_exists("dirty"), repo.timelog_entries()


@pytest.fixture(scope="module")
def timed_land(tmp_path_factory, _template_repo):
    origin, main, bash = _template_repo
    repo = LandRepo(tmp_path_factory.mktemp("land_timed"), bash, (origin, main))
    wt = repo.add_worktree("race", name="wt5")
    repo.write_and_commit(wt, {"r.txt": "r\n"}, "race")
    repo.write_and_commit(wt, {"ref.py": "a\nb\nc\n"}, "ref")
    result = repo.land(wt)
    return result, repo.timelog_entries()


# 1. Lands from a linked worktree while the main checkout holds main.
def test_lands_from_linked_worktree_and_fast_forwards_main(repo: LandRepo):
    wt = repo.add_worktree("feat", name="wt", base="main")
    repo.write_and_commit(wt, {"a.txt": "a\n"}, "feat")
    expected_sha = repo.rev_parse(wt)

    res = repo.land(wt)

    assert res.returncode == 0, res.stderr
    assert repo.rev_parse(repo.origin, "main") == expected_sha
    assert repo.rev_parse(repo.main, "HEAD") == expected_sha
    assert not repo.branch_exists("feat")


# 2. Refuses a branch that does not contain origin/main (someone landed first).
def test_refuses_branch_behind_origin_main(repo: LandRepo):
    wt_stale = repo.add_worktree("stale", name="wt2", base="main")
    repo.seed_main({"b.txt": "b\n"}, "other")

    repo.write_and_commit(wt_stale, {"c.txt": "c\n"}, "stale")
    res = repo.land(wt_stale)

    assert res.returncode == 3
    assert repo.branch_exists("stale")


# 3. Refuses from main, and with uncommitted tracked changes.
def test_refuses_from_main_branch(main_refusal):
    res, _ = main_refusal

    assert res.returncode == 1


def test_refuses_with_uncommitted_tracked_changes(dirty_refusal):
    res, branch_exists, _ = dirty_refusal

    assert res.returncode == 1
    assert branch_exists


# 4. With main held by no worktree, the local main ref still moves.
def test_lands_when_main_is_unheld_and_moves_local_main_ref(repo: LandRepo):
    wt = repo.add_worktree("unheld", name="wt", base="main")
    repo.write_and_commit(wt, {"c.txt": "c\n"}, "unheld")
    repo.git(repo.main, "checkout", "--quiet", "--detach")

    res = repo.land(wt)

    assert res.returncode == 0, res.stderr
    assert repo.rev_parse(repo.main, "main") == repo.rev_parse(repo.origin, "main")


# 5. A dirty checkout holding main: the land still succeeds, with a warning, and the dirty file is left alone.
def test_dirty_main_holder_still_lands_with_warning_and_preserves_dirty_file(repo: LandRepo):
    repo.seed_main({"a.txt": "a\n"}, "seed")
    wt = repo.add_worktree("touch", name="wt4", base="main")
    repo.write_and_commit(wt, {"a.txt": "new\n"}, "touch")
    (repo.main / "a.txt").write_text("local\n", encoding="utf-8", newline="\n")

    res = repo.land(wt)

    assert res.returncode == 0, res.stderr
    assert "could not fast-forward" in res.stderr
    assert (repo.main / "a.txt").read_text(encoding="utf-8").strip() == "local"


# 6. A lost race: origin moved after our fetch (simulated via ahead pushurl).
def test_lost_race_exits_2_and_keeps_branch(repo: LandRepo):
    wt = repo.add_worktree("race", name="wt5", base="origin/main")
    repo.write_and_commit(wt, {"r.txt": "r\n"}, "race")
    ahead, other = repo.root / "ahead.git", repo.root / "other"
    repo.git(repo.root, "clone", "--quiet", "--bare", str(repo.origin), str(ahead))
    repo.git(repo.root, "clone", "--quiet", str(ahead), str(other))
    repo.git(other, "commit", "--quiet", "--allow-empty", "-m", "someone else")
    repo.git(other, "push", "--quiet", "origin", "main")
    repo.git(repo.main, "config", "remote.origin.pushurl", ahead.as_posix())

    res = repo.land(wt)

    assert res.returncode == 2
    assert repo.branch_exists("race")
    assert repo.timelog_entries() == []


# 7. A push that fails for another reason is not a race: exit 4 (remote hook decline, unreachable remote).
def test_push_declined_by_remote_hook_exits_4(repo: LandRepo):
    wt = repo.add_worktree("race", name="wt5", base="origin/main")
    repo.write_and_commit(wt, {"r.txt": "r\n"}, "race")
    hook = repo.origin / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    # A global core.hooksPath would hide the bare repo's own hooks folder; point it back.
    repo.git(repo.origin, "config", "core.hooksPath", (repo.origin / "hooks").as_posix())

    res = repo.land(wt)

    assert res.returncode == 4
    assert repo.branch_exists("race")
    assert repo.timelog_entries() == []


def test_push_to_unreachable_remote_exits_4(repo: LandRepo):
    wt = repo.add_worktree("race", name="wt5", base="origin/main")
    repo.write_and_commit(wt, {"r.txt": "r\n"}, "race")
    repo.git(repo.main, "config", "remote.origin.pushurl", (repo.root / "no-such-remote.git").as_posix())

    res = repo.land(wt)

    assert res.returncode == 4
    assert repo.branch_exists("race")
    assert repo.timelog_entries() == []


# 8. Refusals and failures write nothing to the time log; good lands append one valid JSON line.
def test_refusal_on_main_writes_nothing_to_timelog(main_refusal):
    res, entries = main_refusal

    assert res.returncode == 1
    assert entries == []


def test_dirty_worktree_refusal_writes_nothing_to_timelog(dirty_refusal):
    res, _, entries = dirty_refusal

    assert res.returncode == 1
    assert entries == []


# 8a. A good land appends exactly one valid line with every field.
def test_good_land_appends_one_timelog_entry_with_expected_schema(timed_land):
    res, entries = timed_land

    assert res.returncode == 0, res.stderr
    assert len(entries) == 1
    assert sorted(entries[0]) == TIMELOG_FIELDS
    assert ISO_UTC_RE.match(entries[0]["landed"])
    assert 0 <= float(entries[0]["minutes"]) < 5


def test_good_land_records_branch_repo_commits_and_kind(timed_land):
    res, entries = timed_land
    row = entries[0]

    assert res.returncode == 0, res.stderr
    assert row["branch"] == "race"
    assert row["repo"] == "main"
    assert row["commits"] == 2
    assert row["kind"] == "code"


# 8b. Counts come from origin/main...HEAD; the start is the branch's creation, 2 hours back.
def test_timelog_counts_diff_stats_from_origin_main(repo: LandRepo):
    repo.seed_main({"ref.py": "a\nb\nc\n"}, "seed")
    wt = repo.add_worktree("counts", name="wt6", base="origin/main")
    repo.write_and_commit(wt, {"ref.py": "a\nB\nc\nd\n"}, "edit")
    repo.write_and_commit(wt, {"n.py": "n\n"}, "new")

    res = repo.land(wt)
    row = repo.timelog_entries()[-1]

    assert res.returncode == 0, res.stderr
    assert row["commits"] == 2
    assert row["files"] == 2
    assert row["insertions"] == 3
    assert row["deletions"] == 1


def test_timelog_uses_branch_creation_time_as_start(repo: LandRepo):
    two_h_ago = _hours_ago(2)
    wt = repo.add_worktree("counts", name="wt6", base="origin/main", env={"GIT_COMMITTER_DATE": two_h_ago})
    repo.write_and_commit(wt, {"n.py": "n\n"}, "new")

    res = repo.land(wt)
    row = repo.timelog_entries()[-1]

    assert res.returncode == 0, res.stderr
    assert 119 <= float(row["minutes"]) <= 121
    assert row["start"][:16] == two_h_ago[:16]


# 8c. With the reflog gone, the start falls back to the first commit's author date.
def test_timelog_falls_back_to_first_commit_author_date_without_reflog(repo: LandRepo):
    wt = repo.add_worktree("noreflog", name="wt7", base="origin/main")
    repo.write_and_commit(wt, {"z.py": "z\n"}, "old", env={"GIT_AUTHOR_DATE": _hours_ago(3)})
    repo.git(repo.main, "reflog", "expire", "--expire=now", "--all")

    res = repo.land(wt)

    assert res.returncode == 0, res.stderr
    row = repo.timelog_entries()[-1]
    assert 179 <= float(row["minutes"]) <= 181


# 8d. A failed land appends nothing, even when it got as far as the gather step.
def test_failed_late_land_appends_nothing_to_timelog(repo: LandRepo):
    wt_late = repo.add_worktree("late", name="wt8", base="origin/main")
    repo.write_and_commit(wt_late, {"l.py": "l\n"}, "late")

    assert repo.land_branch("ahead", "ahead", "ahead.py").returncode == 0
    before_count = len(repo.timelog_entries())

    res = repo.land(wt_late)

    assert res.returncode == 3
    assert len(repo.timelog_entries()) == before_count


# 8e. An unwritable log path never fails a land: it warns and the branch still lands.
def test_unwritable_timelog_warns_and_still_lands(repo: LandRepo):
    wt = repo.add_worktree("unwritable", name="wt8", base="origin/main")
    repo.write_and_commit(wt, {"l.py": "l\n"}, "late")
    expected_sha = repo.rev_parse(wt)

    not_a_dir = repo.root / "not-a-dir"
    not_a_dir.write_text("file\n", encoding="utf-8", newline="\n")

    res = repo.land(wt, env_overrides={"AGENT_TIMELOG": (not_a_dir / "lands.jsonl").as_posix()})

    assert res.returncode == 0, res.stderr
    assert "time log" in res.stderr
    assert repo.rev_parse(repo.origin, "main") == expected_sha


# 8f. Kind: a trailer wins over the paths, lowercased; otherwise inferred from the paths.
@pytest.mark.parametrize(
    ("branch", "message", "files", "expected_kind"),
    [
        ("k1", "trailer\n\nKind: Docs", ("code.py",), "docs"),
        ("k2", "md only", ("README.md", "notes.md"), "docs"),
        ("k3", "docs dir", ("docs/guide.txt",), "docs"),
        ("k4", "tests", ("test_a.py", "b_test.go", "c.test.js", "d.spec.ts"), "tests"),
        ("k5", "tests dir", ("tests/fixture.json",), "tests"),
        ("k6", "mixed", ("README.md", "src/app.py"), "code"),
        ("k7", "tests plus code", ("test_a.py", "app.py"), "code"),
    ],
    ids=["trailer_wins", "all_md", "docs_dir", "test_files", "tests_dir", "docs_plus_code", "tests_plus_code"],
)
def test_timelog_kind_inference(repo: LandRepo, branch: str, message: str, files: tuple[str, ...], expected_kind: str):
    res = repo.land_branch(branch, message, *files)

    assert res.returncode == 0, res.stderr
    assert repo.timelog_entries()[-1]["kind"] == expected_kind


# 9. The stale-base guard: refused (exit 5) on/after ENFORCE_FROM, warning-only (exit 0) before it.
def test_stale_base_guard_refuses_on_enforce_date(repo: LandRepo):
    wt = repo.make_stale_squash()
    before_main = repo.rev_parse(repo.origin, "main")

    refused = repo.land(wt, env_overrides={"STALE_BASE_TODAY": "2026-12-07"})

    assert refused.returncode == 5
    assert repo.rev_parse(repo.origin, "main") == before_main
    assert repo.branch_exists("stale9")


def test_stale_base_guard_warns_before_enforce_date(repo: LandRepo):
    wt = repo.make_stale_squash()
    expected_sha = repo.rev_parse(wt)

    warned = repo.land(wt, env_overrides={"STALE_BASE_TODAY": "2026-12-06"})

    assert warned.returncode == 0, warned.stderr
    assert "stale-base WARNING" in warned.stderr
    assert repo.rev_parse(repo.origin, "main") == expected_sha


# 9b. A guard that crashes never blocks a land: it warns and the branch lands.
def test_crashing_stale_base_guard_warns_and_still_lands(repo: LandRepo):
    crash_script = repo.root / "crash.py"
    crash_script.write_text("import sys\nsys.exit(7)\n", encoding="utf-8", newline="\n")

    wt = repo.add_worktree("crash9", name="wt10", base="origin/main")
    repo.write_and_commit(wt, {"c9.txt": "c\n"}, "crash")

    res = repo.land(wt, env_overrides={"STALE_BASE": crash_script.as_posix()})

    assert res.returncode == 0, res.stderr
    assert "could not run (exit 7)" in res.stderr


# 9c. Installed alias copy finds canonical checkout guard before legacy checkout, even with spaces in HOME.
def test_installed_alias_prefers_canonical_guard(repo: LandRepo):
    wt, alias_copy, env = repo.setup_installed_alias(
        'import sys\nprint("canonical guard invoked")\nsys.exit(5)\n',
        "import sys\nsys.exit(7)\n",
    )
    before_main = repo.rev_parse(repo.origin, "main")

    res = repo.land(wt, script=alias_copy, env_overrides=env)

    assert "canonical guard invoked" in (res.stdout + res.stderr)
    assert res.returncode == 5
    assert repo.rev_parse(repo.origin, "main") == before_main


def test_installed_alias_falls_back_to_legacy_guard(repo: LandRepo):
    wt, alias_copy, env = repo.setup_installed_alias(
        None,
        'import sys\nprint("legacy guard invoked")\nsys.exit(5)\n',
    )
    before_main = repo.rev_parse(repo.origin, "main")

    res = repo.land(wt, script=alias_copy, env_overrides=env)

    assert "legacy guard invoked" in (res.stdout + res.stderr)
    assert res.returncode == 5
    assert repo.rev_parse(repo.origin, "main") == before_main
