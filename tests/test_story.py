"""One Story on plain Claude Code, end to end with the real CLIs: file, ask, answer, review, QA, land, record.

The roles are played by plain function calls here; nothing dispatches an agent."""
import subprocess
import sys

from conftest import CLI, TOOLS, sh


def run(project, script, *args):
    work, env = project
    done = subprocess.run([sys.executable, str(script), *map(str, args)], cwd=work, env=env,
                          capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, f"{script.name} {args}: {done.stdout}{done.stderr}"
    return done.stdout.strip()


def build_change(project):
    """What the builder role does in its worktree: one commit on the feature branch."""
    work, env = project
    with open(work / "wordcount.py", "a", encoding="utf-8") as handle:
        handle.write("\n\ndef count_lines(text):\n    return len(text.splitlines())\n")
    sh(work, env, "git", "commit", "-q", "-am", "Add count_lines")
    return sh(work, env, "git", "rev-parse", "HEAD")


def qa_in_a_fresh_checkout(project):
    """What the QA role does: run the real CLI from a clean checkout of HEAD and keep the transcript."""
    work, env = project
    fresh = work.parent / "qa-checkout"
    sh(work, env, "git", "worktree", "add", "-q", "--detach", str(fresh), "HEAD")
    output = sh(fresh, env, sys.executable, "wordcount.py", "README.md")
    sh(work, env, "git", "worktree", "remove", str(fresh))
    transcript = work.parent / "qa-transcript.txt"
    transcript.write_text(f"$ python wordcount.py README.md\n{output}\n", encoding="utf-8")
    return transcript


def test_a_story_lands_and_the_ledger_records_it(project):
    item = run(project, CLI, "add", "--repo", "tiny-cli", "--title", "Add count_lines", "--kind", "story")
    run(project, CLI, "ask", item, "--question", "Count blank lines too?")
    run(project, CLI, "answer", item, "--text", "yes", "--via", "coordinator")
    run(project, CLI, "set", item, "--state", "running", "--owner", "builder", "--branch", "feature")
    head = build_change(project)
    run(project, TOOLS / "verdict.py", "record", "--verdict", "pass", "--by", "reviewer", "--note", "ok")
    run(project, TOOLS / "verdict.py", "qa", "--result", "pass", "--by", "qa", "--note", "counted README",
        "--evidence", qa_in_a_fresh_checkout(project))
    run(project, TOOLS / "land.py", "--check", f"{sys.executable} -m pytest -q -p no:cacheprovider test_wordcount.py")
    run(project, CLI, "land-record", item, "--hash", head, "--note", "count_lines")
    assert run(project, CLI, "brief", "--repo", "tiny-cli") == f"#{item} [landed] Add count_lines"
