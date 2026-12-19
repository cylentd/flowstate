"""Tests for clear_check and the clear-guard Stop adapter. Run: python -m pytest test_clear_check.py -q"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from clear_check import check  # noqa: E402

ADAPTER = HERE.parent.parent / "claude" / "hooks" / "clear-guard.py"

SAVED = ["reply phrase go: finish the parser", "other task", "category cleanup"]

# (case name, reply, open item texts)
PASS_CASES = [
    ("plain clear", "Done.\nNext task: /clear first.", SAVED),
    ("no clear at all", 'Say "go" later.', []),
    ("saved phrase", "Next task: /clear, then reply `go`.", SAVED),
    ("case-insensitive match", "Next: /clear then reply `GO`.", SAVED),
    ("quote on a line without clear", "Run `ship it` now.\nThen /clear first.", SAVED),
    ("quote before the token on the same line", "Landed `gate-from-main`. Next task: /clear first.", []),
    ("quote after token but not after a lead word", "/clear is safe because `TODO.md` holds it", []),
    ("slash-clear in backticks is not a phrase", "Next: `/clear` first.", []),
    ("path containing clear_check is not the token", "Edited shared/hooks/clear_check.py, reply `ship it`.", []),
    ("path with dot prefix is not the token", "See ./clear and then reply `ship it`.", []),
    ("a longer command is not the token", "Run /clear-cache, then reply `ship it`.", []),
    ("a home path is not the token", "See ~/clear, then reply `ship it`.", []),
    ("a deeper path is not the token", "See /clear/foo, then reply `ship it`.", []),
    ("a quote mark after no whitespace opens nothing", "After /clear, say:'ship it' isn't saved", []),
    ("saved phrase ending in punctuation", "/clear, then reply `go!`.", ["go!: finish the parser"]),
    ("saved phrase with a leading dash", "/clear, then reply `-Yes`.", ["-Yes: land it"]),
    ("saved phrase ending in a dot", "/clear, then reply `ship v2.`", ["ship v2. next"]),
    ("quote beyond the next line is ignored", "/clear first.\nok\nreply `ship it`", []),
    ("saved phrase with curly quotes", "/clear, then say “go”.", SAVED),
    ("saved phrase in bold", "/clear, then send **go**.", SAVED),
    ("saved phrase in single quotes", "/clear, then type 'go'.", SAVED),
    ("clear quoted inside a longer code span", 'The guard flags `Next: /clear, then reply "ship it"`.', []),
    ("clear quoted inside a double-quoted example", 'A reply like "/clear, then reply `ship it`" is flagged.', []),
    ("quoted example still cited after a stray inch mark", '5" wide. A reply like "/clear, then reply `ship it`" is flagged.', []),
]

# (case name, reply, open item texts, phrase the reason must name)
BLOCK_CASES = [
    ("unsaved backtick phrase", "Next task: /clear, then reply `ship it`.", SAVED, "ship it"),
    ("unsaved double-quoted phrase", 'After /clear, say "ship it".', SAVED, "ship it"),
    ("unsaved curly-quoted phrase", "After /clear, say “ship it”.", SAVED, "ship it"),
    ("unsaved bold phrase", "After /clear, send **ship it**.", SAVED, "ship it"),
    ("unsaved single-quoted phrase", "After /clear, type 'ship it'.", SAVED, "ship it"),
    ("phrase on the line after the token", "Next task: /clear first.\nThen reply `ship it`.", SAVED, "ship it"),
    ("phrase after with", "Do /clear with `ship it`", SAVED, "ship it"),
    ("phrase after the word phrase", "/clear, the phrase `ship it`", SAVED, "ship it"),
    ("no items at all", "Next: /clear, then `go`.", [], "go"),
    ("one saved one unsaved", "After /clear reply `go` or reply `nope`.", SAVED, "nope"),
    ("go not saved by a longer word", "After /clear reply `go`.", ["category cleanup"], "go"),
    ("token at line start", "/clear\nreply `ship it`", SAVED, "ship it"),
    ("bare clear span still counts", "Next: `/clear`, then reply `ship it`.", SAVED, "ship it"),
    ("stray inch mark before the token", '5" wide. /clear, then reply "ship it".', SAVED, "ship it"),
]


@pytest.mark.parametrize("name,reply,items", PASS_CASES, ids=[c[0] for c in PASS_CASES])
def test_check_passes(name, reply, items):
    assert check(reply, items) is None


@pytest.mark.parametrize("name,reply,items,phrase", BLOCK_CASES, ids=[c[0] for c in BLOCK_CASES])
def test_check_blocks_naming_phrase_and_fix(name, reply, items, phrase):
    reason = check(reply, items)
    assert f"`{phrase}`" in reason
    assert 'conductor-ledger.py add --repo <repo> --title "<phrase>: <task>"' in reason


def test_quote_glued_to_a_word_and_to_clear_opens_a_citation():
    assert check('see x"/clear, then reply "ship it"', []) is None


@pytest.mark.parametrize("reply", [
    'Next: "/clear, then reply "ship it"',
    'Type "/clear then reply "go on"',
])
def test_unclosed_quote_after_a_space_does_not_hide_a_real_clear(reply):
    assert check(reply, []) is not None


def test_unclosed_glued_quote_does_not_hide_a_second_real_clear():
    assert check('x"/clear then /clear, then reply "ship it"', []) is not None


@pytest.mark.parametrize("reply", [
    'x"/clear see a/clear then reply "ship it"',
    'x"/clear see /clear_x then reply "ship it"',
])
def test_glued_quote_citation_runs_past_a_path_that_only_contains_clear(reply):
    assert check(reply, []) is None


def test_stray_inch_mark_followed_by_a_space_does_not_hide_a_real_clear():
    assert check('5" /clear, then reply "ship it".', []) is not None


def run_adapter(payload, ledger_dir, raw=None, adapter=ADAPTER):
    env = dict(os.environ, AGENT_CONDUCTOR_DIR=str(ledger_dir))
    return subprocess.run([sys.executable, str(adapter)], input=raw if raw is not None else json.dumps(payload),
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)


@pytest.fixture
def ledger(tmp_path):
    items = [
        {"id": 1, "repo": "a", "title": "go: parser", "state": "queued", "note": ""},
        {"id": 2, "repo": "b", "title": "stop: old", "state": "landed", "note": ""},
    ]
    (tmp_path / "ledger.json").write_text(json.dumps({"items": items, "conductors": {}}), encoding="utf-8")
    return tmp_path


def test_adapter_blocks_unsaved_phrase(ledger):
    r = run_adapter({"last_assistant_message": "Then /clear and reply `ship it`."}, ledger)
    out = json.loads(r.stdout)
    assert out["decision"] == "block"
    assert "ship it" in out["reason"]
    assert r.returncode == 0


def test_adapter_passes_saved_phrase_in_any_repo(ledger):
    r = run_adapter({"last_assistant_message": "Then /clear and reply `go`."}, ledger)
    assert r.stdout == ""


def test_adapter_ignores_phrase_saved_only_in_landed_item(ledger):
    r = run_adapter({"last_assistant_message": "Then /clear and reply `stop`."}, ledger)
    assert json.loads(r.stdout)["decision"] == "block"


def test_adapter_exits_quietly_when_stop_hook_active(ledger):
    r = run_adapter({"stop_hook_active": True, "last_assistant_message": "/clear then `ship it`"}, ledger)
    assert (r.returncode, r.stdout) == (0, "")


def test_adapter_reads_reply_from_transcript(ledger, tmp_path):
    t = tmp_path / "t.jsonl"
    rec = {"type": "assistant", "message": {"content": [{"type": "text", "text": "/clear then `ship it`"}]}}
    t.write_text(json.dumps(rec) + "\n", encoding="utf-8")
    r = run_adapter({"transcript_path": str(t)}, ledger)
    assert json.loads(r.stdout)["decision"] == "block"


def test_adapter_exits_zero_on_bad_stdin(ledger):
    r = run_adapter(None, ledger, raw="not json")
    assert (r.returncode, r.stdout) == (0, "")


def test_adapter_exits_zero_on_unreadable_ledger(tmp_path):
    (tmp_path / "ledger.json").write_text("{broken", encoding="utf-8")
    r = run_adapter({"last_assistant_message": "/clear then `ship it`"}, tmp_path)
    assert (r.returncode, r.stdout) == (0, "")


def test_adapter_exits_zero_when_import_fails(ledger, tmp_path):
    root = tmp_path / "copy"
    (root / "claude" / "hooks").mkdir(parents=True)
    (root / "shared" / "hooks").mkdir(parents=True)
    adapter = root / "claude" / "hooks" / "clear-guard.py"
    shutil.copy(ADAPTER, adapter)
    (root / "shared" / "hooks" / "clear_check.py").write_text("raise ImportError('boom')\n", encoding="utf-8")
    r = run_adapter({"last_assistant_message": "/clear then `ship it`"}, ledger, adapter=adapter)
    assert (r.returncode, r.stdout) == (0, "")
    assert r.stderr.splitlines() == [
        "flowstate hook clear-guard is off: the flowstate skill did not import (partial install?)"
    ]
