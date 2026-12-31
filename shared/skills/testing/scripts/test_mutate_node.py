"""A `node --test` file list too long for Windows CreateProcess still runs exactly those files."""
import contextlib
import functools
import json
import os
import subprocess
import sys
import tempfile

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import mutate_node  # noqa: E402
import mutate_select as sel  # noqa: E402

TEMPLATE = "node --import ./support/first.ts --import ./support/second.ts --test {tests}"
# Windows: three such paths pass the 32767-character command line, and each child's stays under it. Other systems
# have no such limit and refuse paths this long, so they run the same files by their short names.
PADDING = "./" * 6000 if os.name == "nt" else ""
PASSES = ("import test from 'node:test';\nimport assert from 'node:assert';\n"
          "test('both preloads ran', () => assert.deepStrictEqual([globalThis.first, globalThis.second], [1, 2]));\n")
FAILS = "import test from 'node:test';\ntest('late failure marker', () => { throw new Error('boom'); });\n"
TODO_FAILS = "import test from 'node:test';\ntest('not built yet', { todo: true }, () => { throw new Error(); });\n"
# A killed runner can leave this child behind, so it exits as soon as its parent is gone.
HANGS = ("import test from 'node:test';\n"
         "setInterval(() => { try { process.kill(process.ppid, 0); } catch { process.exit(1); } }, 100).unref();\n"
         "test('slow', () => new Promise((done) => setTimeout(done, 8000)));\n")


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """A directory with a space and a non-ASCII name; `decoy.test.mjs` fails and is never listed."""
    root = tmp_path_factory.mktemp("node") / "sp ace ü"
    (root / "support").mkdir(parents=True)
    files = {"support/first.ts": "const n: number = 1;\n(globalThis as any).first = n;\n",
             "support/second.ts": "const n: number = 2;\n(globalThis as any).second = n;\n",
             "one ü.test.mjs": PASSES, "two.test.mjs": PASSES, "todo.test.mjs": TODO_FAILS,
             "fails.test.mjs": FAILS, "hangs.test.mjs": HANGS, "decoy.test.mjs": FAILS}
    for rel, text in files.items():
        (root / rel).write_text(text, encoding="utf-8")
    return root


def runner(root):
    return sel.make_runner({"test_command": {"js": TEMPLATE}, "timeout_s": 60}, "js", root)


@pytest.fixture
def forced(monkeypatch):
    """Take the stdin route on every system, with short names every system can open."""
    monkeypatch.setattr(mutate_node, "COMMAND_LINE_LIMIT", 1)
    monkeypatch.setattr(mutate_node, "long_form", functools.partial(mutate_node.long_form, system="nt"))


@pytest.mark.parametrize("last, code", [("todo.test.mjs", 0), ("fails.test.mjs", 1)])
def test_a_really_overlong_windows_list_runs_to_its_last_file(project, last, code):
    files = [PADDING + name for name in ("one ü.test.mjs", "two.test.mjs", last)]
    assert runner(project)(files) == code


def test_the_stdin_route_runs_with_both_preloads_and_nothing_unlisted(project, forced):
    assert runner(project)(["one ü.test.mjs", "two.test.mjs", "todo.test.mjs"]) == 0


@pytest.mark.parametrize("last", ["fails.test.mjs", "missing.test.mjs"])
def test_the_stdin_route_fails_on_its_last_file(project, forced, last):
    assert runner(project)(["one ü.test.mjs", "two.test.mjs", last]) == 1


def test_a_red_baseline_on_the_stdin_route_says_why(project, forced):
    code, out = runner(project).baseline(["one ü.test.mjs", "two.test.mjs", "fails.test.mjs"])
    assert code == 1
    assert "late failure marker" in out


def test_a_hung_run_on_the_stdin_route_times_out(project, forced):
    run = runner(project)
    assert run.with_timeout(["one ü.test.mjs", "two.test.mjs", "hangs.test.mjs"], 2) == sel.TIMEOUT_CODE


# Outlasts the timeout several times over, then leaves a mark: a mark means the preload was allowed to finish.
SLOW_PRELOAD = ("import { writeFileSync } from 'node:fs';\n"
                "await new Promise((done) => setTimeout(done, 5000));\n"
                "writeFileSync(new URL('./finished', import.meta.url), '');\n")


def test_the_timeout_ends_a_slow_preload_before_an_overlong_list_is_read(project, forced, tmp_path):
    (tmp_path / "slow.mjs").write_text(SLOW_PRELOAD, encoding="utf-8")
    template = f"node --import {(tmp_path / 'slow.mjs').as_uri()} --import ./support/second.ts --test {{tests}}"
    run = sel.make_runner({"test_command": {"js": template}, "timeout_s": 1}, "js", project)
    assert run([PADDING + name for name in ("one ü.test.mjs", "two.test.mjs", "todo.test.mjs")]) == sel.TIMEOUT_CODE
    assert not (tmp_path / "finished").exists()


@pytest.mark.parametrize("outcome", [
    subprocess.CompletedProcess([], mutate_node.PASSED_EXIT), subprocess.TimeoutExpired("node", 1),
    OSError("cannot start"),
], ids=["passed", "timed-out", "not-started"])
def test_the_list_file_is_rewound_and_closed_after_every_run(project, monkeypatch, outcome):
    seen = []

    def fake(*args, stdin, **kwargs):
        seen.extend([stdin, stdin.read()])
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome
    monkeypatch.setattr(sel.mutate_node, "long_form", lambda template, files: (["node"], b'["a"]'))
    monkeypatch.setattr(sel.subprocess, "run", fake)
    with contextlib.suppress(mutate_node.TransportError):
        runner(project)(["a"])
    assert (seen[1], seen[0].closed) == (b'["a"]', True)


def test_a_list_file_that_cannot_be_made_is_not_a_kill_or_a_pass(project, forced, monkeypatch):
    def full_disk(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(tempfile, "TemporaryFile", full_disk)
    with pytest.raises(mutate_node.TransportError):
        runner(project)(["two.test.mjs"])


BROKEN_HELPERS = {
    "absent": None,
    "import-error": "import './no-such-module.mjs';\n",
    "throws": "throw new Error('boom');\n",
    "exits-0": "process.exit(0);\n",
    "exits-1": "process.exit(1);\n",
}


@pytest.mark.parametrize("source", BROKEN_HELPERS.values(), ids=BROKEN_HELPERS.keys())
def test_a_helper_that_never_ran_the_tests_is_not_a_kill_or_a_pass(project, forced, monkeypatch, tmp_path, source):
    helper = tmp_path / "helper.mjs"
    if source is not None:
        helper.write_text(source, encoding="utf-8")
    monkeypatch.setattr(mutate_node, "RUNNER", str(helper))
    with pytest.raises(mutate_node.TransportError):
        runner(project)(["two.test.mjs"])


@pytest.mark.parametrize("name", ["*.test.mjs", "t?o.test.mjs", "[tw]wo.test.mjs", "{one,two}.test.mjs",
                                  "@(two).test.mjs"])
def test_an_overlong_glob_is_refused_instead_of_read_as_a_file_name(name):
    with pytest.raises(mutate_node.TransportError, match="glob"):
        mutate_node.long_form(TEMPLATE, [*FULL, name], system="nt")


# ---------------------------------------------------------------- what is rewritten

FULL = [f"game/tests/some folder/é scenario number {n:03}.test.mjs" for n in range(671)]  # about 37k characters


def test_671_paths_travel_whole_and_in_order_over_stdin():
    argv, feed = mutate_node.long_form(TEMPLATE, FULL, system="nt")
    preloads = ["--import", "./support/first.ts", "--import", "./support/second.ts"]
    assert argv == ["node", *preloads, mutate_node.RUNNER]
    assert json.loads(feed.decode("utf-8")) == FULL


@pytest.mark.parametrize("template, files, system", [
    (TEMPLATE, FULL[:3], "nt"),
    (TEMPLATE, FULL, "posix"),
    ("node --test-only --test {tests}", FULL, "nt"),
    ("node --test {tests} --test-reporter=dot", FULL, "nt"),
    ("python -m pytest {tests}", FULL, "nt"),
], ids=["short", "not-windows", "other-flag", "trailing-flag", "python"])
def test_every_other_command_keeps_its_normal_argv(template, files, system):
    assert mutate_node.long_form(template, files, system=system) is None


def test_the_runner_refuses_a_list_it_cannot_read(project):
    done = subprocess.run(["node", mutate_node.RUNNER], cwd=project, input=b"not json", capture_output=True)
    assert done.returncode == mutate_node.TRANSPORT_EXIT


@pytest.mark.parametrize("outcome", [
    OSError("cannot start"), subprocess.CompletedProcess([], mutate_node.TRANSPORT_EXIT),
], ids=["not-started", "list-unread"])
def test_a_transport_failure_raises_instead_of_counting_as_a_kill(project, monkeypatch, outcome):
    def fake(*args, **kwargs):
        if isinstance(outcome, OSError):
            raise outcome
        return outcome
    monkeypatch.setattr(sel.mutate_node, "long_form", lambda template, files: (["node"], b"[]"))
    monkeypatch.setattr(sel.subprocess, "run", fake)
    with pytest.raises(mutate_node.TransportError):
        runner(project)(["one ü.test.mjs"])
