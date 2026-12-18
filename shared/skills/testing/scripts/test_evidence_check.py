"""Tests for evidence_check.py: the `evidence` land-gate check, run through land_gate on throwaway repos."""
import json
import os
import shutil

import pytest

from test_land_gate import commit, git, make_repo, run_gate

FOLDER = "docs/testing/ui/feature"
PHONE = f"{FOLDER}/room-390x844.png"
DESKTOP = f"{FOLDER}/room-1500x920.png"
RECEIPT = f"{FOLDER}/ui-gate.txt"
GATE_MD = f"{FOLDER}/GATE.md"
GOOD_GATE = "| Check | Observation |\n| --- | --- |\n| L1, L2 | measured |\n"
BLOCK = {
    "paths": ["ui/**"],
    "captures": {"viewports": ["390x844", "1500x920"]},
    "ui_gate": {"file": "docs/testing/ui/{branch}/ui-gate.txt", "failing": ["^FAIL .*overlap"]},
    "debug": {"patterns": [r"[?&]perf\b"]},
    "gate_md": {"file": "docs/testing/ui/{branch}/GATE.md", "rows": ["L1", "L2"]},
}
# Offsets from the UI commit's own time, so no test reads the clock.
FRESH_S = 3600
STALE_S = -60
UI_DATE = "2025-01-01T00:00:00+00:00"
EARLY_EVIDENCE_DATE = "2025-01-02T00:00:00+00:00"
BASE_UPDATE_DATE = "2025-01-03T00:00:00+00:00"
LATE_EVIDENCE_DATE = "2025-01-04T00:00:00+00:00"
REBASE_DATE = "2025-01-05T00:00:00+00:00"
BASE_SUBJECT = "Change the postcard on main"
MERGE_SUBJECT = "Merge the side branch into base"


def put(r, rel, data=b"x", offset=FRESH_S):
    path = r / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    when = int(git(r, "log", "-1", "--format=%at").stdout) + offset
    os.utime(path, (when, when))


def configure(r, block):
    """Commit .testing.json on the base, then restart the feature branch from it."""
    git(r, "checkout", "-q", "base")
    commit(r, {".testing.json": json.dumps({"evidence": block} if block else {})}, "config")
    git(r, "checkout", "-q", "-B", "feature")


@pytest.fixture(scope="module")
def repo_template(tmp_path_factory):
    return make_repo(tmp_path_factory.mktemp("evidence-base"))


@pytest.fixture
def repo(repo_template, tmp_path):
    return shutil.copytree(repo_template, tmp_path / "repo")


@pytest.fixture(scope="module")
def ready_template(repo_template, tmp_path_factory):
    repo = shutil.copytree(repo_template, tmp_path_factory.mktemp("evidence-ready") / "repo")
    configure(repo, BLOCK)
    commit(repo, {"ui/room.js": "open()\n"})
    put(repo, PHONE)
    put(repo, DESKTOP)
    put(repo, RECEIPT, b"PASS 390x844 room\n")
    put(repo, GATE_MD, GOOD_GATE.encode())
    return repo


@pytest.fixture
def ready(ready_template, tmp_path):
    """A UI change with every piece of evidence in place; each test breaks one."""
    return shutil.copytree(ready_template, tmp_path / "repo")


def check(r):
    return run_gate(r, only="evidence")


def test_no_evidence_block_passes(repo):
    commit(repo, {"ui/room.js": "open()\n"})
    r = check(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "not configured" in r.stdout


def test_diff_outside_evidence_paths_skips(repo):
    configure(repo, BLOCK)
    commit(repo, {"app.py": "print('v2')\n"})
    r = check(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "no changed file matches evidence.paths" in r.stdout


def test_deletion_only_ui_diff_requires_evidence(repo):
    configure(repo, BLOCK)
    git(repo, "checkout", "-q", "base")
    commit(repo, {"ui/room.css": ".room {}\n", "ui/postcard.webp": "image"}, "add postcard")
    git(repo, "checkout", "-q", "-B", "feature")
    git(repo, "rm", "ui/room.css", "ui/postcard.webp")
    git(repo, "commit", "-qm", "remove postcard")
    r = check(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"missing ui-gate receipt {RECEIPT}" in r.stdout
    assert f"missing gate table {GATE_MD}" in r.stdout


def test_complete_evidence_passes(ready):
    r = check(ready)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout


def test_missing_viewport_fails_naming_it(ready):
    (ready / PHONE).unlink()
    put(ready, f"{FOLDER}/room-1390x844.png")
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no capture for viewport 390x844" in r.stdout
    assert "viewport 1500x920" not in r.stdout


def test_capture_older_than_last_ui_commit_fails(ready):
    put(ready, PHONE, offset=STALE_S)
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "capture for viewport 390x844 is older than the last UI commit" in r.stdout


def test_a_rebase_alone_keeps_captures_fresh(ready, monkeypatch):
    authored = int(git(ready, "log", "-1", "--format=%at").stdout)
    git(ready, "checkout", "-q", "base")
    git(ready, "commit", "-q", "--allow-empty", "-m", "main moves")
    git(ready, "checkout", "-q", "feature")
    monkeypatch.setenv("GIT_COMMITTER_DATE", f"@{authored + 2 * FRESH_S} +0000")
    git(ready, "rebase", "-q", "base")
    r = check(ready)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout


def commit_at(repo, monkeypatch, files, subject, authored, committed=None):
    monkeypatch.setenv("GIT_AUTHOR_DATE", authored)
    monkeypatch.setenv("GIT_COMMITTER_DATE", committed or authored)
    commit(repo, files, subject)


@pytest.fixture(scope="module")
def rebase_template(repo_template, tmp_path_factory):
    repo = shutil.copytree(repo_template, tmp_path_factory.mktemp("evidence-rebase") / "repo")
    with pytest.MonkeyPatch.context() as dates:
        dates.setenv("GIT_AUTHOR_DATE", UI_DATE)
        dates.setenv("GIT_COMMITTER_DATE", UI_DATE)
        configure(repo, BLOCK)
        commit(repo, {"ui/room.js": "open()\n"}, "open room")
    return repo


@pytest.fixture
def rebase_evidence(rebase_template, tmp_path, monkeypatch):
    repo = shutil.copytree(rebase_template, tmp_path / "repo")

    def prepare(base_path, evidence_date):
        files = {PHONE: "image", DESKTOP: "image", RECEIPT: "PASS room\n", GATE_MD: GOOD_GATE}
        commit_at(repo, monkeypatch, files, "capture room", evidence_date)
        git(repo, "checkout", "-q", "base")
        commit_at(repo, monkeypatch, {base_path: "changed\n"}, BASE_SUBJECT, UI_DATE, BASE_UPDATE_DATE)
        git(repo, "checkout", "-q", "feature")
        monkeypatch.setenv("GIT_COMMITTER_DATE", REBASE_DATE)
        git(repo, "rebase", "-q", "base")
        return repo
    return prepare


def test_capture_predating_base_ui_change_fails_after_rebase(rebase_evidence):
    repo = rebase_evidence("ui/postcard.css", EARLY_EVIDENCE_DATE)
    revision = git(repo, "rev-parse", "--short", "base").stdout.strip()
    r = check(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{revision} {BASE_SUBJECT}" in r.stdout
    assert "retake the captures" in r.stdout
    assert "record them in a new commit" in r.stdout


def test_capture_predating_non_ui_base_change_passes_after_rebase(rebase_evidence):
    r = check(rebase_evidence("postcard.css", EARLY_EVIDENCE_DATE))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout


def test_capture_after_base_ui_change_passes_after_rebase(rebase_evidence):
    r = check(rebase_evidence("ui/postcard.css", LATE_EVIDENCE_DATE))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout


@pytest.fixture
def merge_base_evidence(rebase_evidence, monkeypatch):
    def prepare(side_path):
        repo = rebase_evidence("ui/postcard.css", LATE_EVIDENCE_DATE)
        git(repo, "checkout", "-q", "-b", "side", "base^")
        commit_at(repo, monkeypatch, {side_path: "side change\n"}, "side change", BASE_UPDATE_DATE)
        git(repo, "checkout", "-q", "base")
        monkeypatch.setenv("GIT_AUTHOR_DATE", REBASE_DATE)
        monkeypatch.setenv("GIT_COMMITTER_DATE", REBASE_DATE)
        git(repo, "merge", "-q", "--no-ff", "-m", MERGE_SUBJECT, "side")
        git(repo, "checkout", "-q", "feature")
        git(repo, "rebase", "-q", "base")
        return repo
    return prepare


def test_docs_only_base_merge_preserves_captures(merge_base_evidence):
    r = check(merge_base_evidence("docs/notes.md"))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout


def test_ui_base_merge_invalidates_captures_and_names_merge(merge_base_evidence):
    repo = merge_base_evidence("ui/side.css")
    revision = git(repo, "rev-parse", "--short", "base").stdout.strip()
    r = check(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"evidence predates base UI commit {revision} {MERGE_SUBJECT}" in r.stdout


@pytest.mark.parametrize("ref", ["refs/heads/feature", "refs/remotes/origin/feature"])
def test_detached_head_reads_captures_of_the_branch_pointing_at_it(ready, ref):
    git(ready, "checkout", "-q", "--detach")
    git(ready, "branch", "-q", "-D", "feature")
    git(ready, "update-ref", ref, "HEAD")
    r = check(ready)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout


@pytest.mark.parametrize("extra,named", [([], "none"), (["feature", "twin"], "feature, twin")])
def test_detached_head_without_exactly_one_branch_is_an_error(ready, extra, named):
    git(ready, "checkout", "-q", "--detach")
    git(ready, "branch", "-q", "-D", "feature")
    for name in extra:
        git(ready, "branch", name)
    r = check(ready)
    assert r.returncode == 2, r.stdout + r.stderr
    assert f"detached HEAD: need exactly one branch pointing at it, found {named}" in r.stdout


def test_ui_gate_overlap_row_fails(ready):
    put(ready, RECEIPT, b"PASS 390x844 room\nFAIL 1500x920 room: overlap with HUD\n")
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{RECEIPT}:2: failing ui-gate row" in r.stdout


def test_missing_ui_gate_receipt_fails(ready):
    (ready / RECEIPT).unlink()
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"missing ui-gate receipt {RECEIPT}" in r.stdout


def test_debug_param_fails(ready):
    commit(ready, {"ui/room.js": "open()\ngo('/?perf')\n"})
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "ui/room.js:2: debug pattern" in r.stdout


def test_debug_pattern_on_a_removed_line_passes(ready):
    git(ready, "branch", "-f", "base")
    commit(ready, {"ui/room.js": "go('/?perf')\n"}, "debug lands on base")
    git(ready, "branch", "-f", "base")
    commit(ready, {"ui/room.js": "open()\n"}, "remove it")
    r = check(ready)
    assert r.returncode == 0, r.stdout + r.stderr


def test_gate_md_missing_row_fails(ready):
    put(ready, GATE_MD, b"| Check | Observation |\n| L12, L2 | measured |\nL1 in prose\n")
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{GATE_MD}: missing row L1" in r.stdout
    assert "missing row L2" not in r.stdout


def test_gate_md_fail_result_does_not_satisfy_required_row(ready):
    put(ready, GATE_MD, b"| Check | Result | Observation |\n| --- | --- | --- |\n"
                        b"| L1 | Fail | overlap |\n| L2 | Pass | measured |\n")
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{GATE_MD}: missing row L1" in r.stdout
    assert "missing row L2" not in r.stdout


@pytest.mark.parametrize("result", ["Fail: overlap", "\u274c fAiL", "! Fail"])
def test_gate_md_fail_prefix_does_not_satisfy_required_row(ready, result):
    table = f"| Check | Result |\n| --- | --- |\n| L1 | {result} |\n| L2 | Pass |\n"
    put(ready, GATE_MD, table.encode())
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{GATE_MD}: missing row L1" in r.stdout
    assert "missing row L2" not in r.stdout


def test_missing_gate_md_fails_naming_it(ready):
    (ready / GATE_MD).unlink()
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"missing gate table {GATE_MD}" in r.stdout


def test_gate_md_bad_utf8_fails(ready):
    put(ready, GATE_MD, GOOD_GATE.encode() + b"\xff\xfe\n")
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{GATE_MD}: not valid UTF-8" in r.stdout


def test_evidence_exempt_trailer_passes_and_prints_reason(ready):
    (ready / PHONE).unlink()
    git(ready, "commit", "-q", "--allow-empty", "-m", "x\n\nEvidence-Exempt: look unchanged")
    r = check(ready)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "Evidence-Exempt: look unchanged" in r.stdout


def test_a_part_with_its_own_paths_skips_a_change_outside_them(repo):
    configure(repo, {"paths": ["ui/**"], "captures": {"paths": ["ui/art/**"], "viewports": ["390x844"]}})
    commit(repo, {"ui/room.js": "open()\n"})
    r = check(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete for 1 changed files" in r.stdout


def test_a_branch_cannot_loosen_its_own_evidence_block(repo):
    configure(repo, BLOCK)
    commit(repo, {".testing.json": "{}", "ui/room.js": "open()\n"})
    r = check(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert "no capture for viewport 390x844" in r.stdout


@pytest.mark.parametrize("block,named", [
    ({"captures": {"viewports": ["390x844"]}}, "evidence.paths"),
    ({"paths": ["ui/**"], "capture": {}}, "unknown key capture"),
    ({"paths": ["ui/**"], "captures": {}}, "evidence.captures.viewports"),
    ({"paths": ["ui/**"], "debug": {"patterns": ["("]}}, "evidence.debug.patterns"),
])
def test_a_malformed_block_is_a_config_error(repo, block, named):
    configure(repo, block)
    commit(repo, {"ui/room.js": "open()\n"})
    r = check(repo)
    assert r.returncode == 2, r.stdout + r.stderr
    assert named in r.stdout


def test_unknown_base_reports_one_actionable_line(ready):
    r = run_gate(ready, "--base", "missing-base", only="evidence")
    assert r.returncode == 2, r.stdout + r.stderr
    _, evidence_output = r.stdout.split("[evidence] ERROR\n", 1)
    assert evidence_output.splitlines() == [
        "  unknown base ref 'missing-base' (fetch it, or pass --base)",
        "land gate: FAIL (evidence)",
    ]
    assert r.stderr == ""


@pytest.mark.parametrize("result", ["Failover", "Failsafe"])
def test_gate_md_failure_prefix_in_a_distinct_word_passes(ready, result):
    table = f"| Check | Result |\n| --- | --- |\n| L1 | {result} |\n| L2 | Pass |\n"
    put(ready, GATE_MD, table.encode())
    r = check(ready)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout


@pytest.mark.parametrize("result", ["FAIL", "failed", "failing"])
def test_gate_md_failure_words_do_not_satisfy_required_row(ready, result):
    table = f"| Check | Result |\n| --- | --- |\n| L1 | {result} |\n| L2 | Pass |\n"
    put(ready, GATE_MD, table.encode())
    r = check(ready)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"{GATE_MD}: missing row L1" in r.stdout


def test_uncommitted_evidence_older_than_base_ui_fails_despite_newer_gate_table(rebase_evidence):
    repo = rebase_evidence("ui/postcard.css", EARLY_EVIDENCE_DATE)
    git(repo, "reset", "--mixed", "HEAD^")
    put(repo, PHONE)
    put(repo, DESKTOP)
    put(repo, RECEIPT, b"PASS room\n")
    base_time = int(git(repo, "log", "-1", "--format=%ct", "base").stdout)
    os.utime(repo / GATE_MD, (base_time + FRESH_S, base_time + FRESH_S))
    revision = git(repo, "rev-parse", "--short", "base").stdout.strip()
    r = check(repo)
    assert r.returncode == 1, r.stdout + r.stderr
    assert f"evidence predates base UI commit {revision} {BASE_SUBJECT}" in r.stdout


def test_newer_uncommitted_capture_advances_committed_evidence_date(rebase_evidence):
    repo = rebase_evidence("ui/postcard.css", EARLY_EVIDENCE_DATE)
    capture = f"{FOLDER}/new-room-390x844.png"
    put(repo, capture)
    after_base = int(git(repo, "log", "-1", "--format=%ct", "base").stdout) + FRESH_S
    os.utime(repo / capture, (after_base, after_base))
    r = check(repo)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "evidence complete" in r.stdout
