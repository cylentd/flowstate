"""Provider fallback is opt-in: `attempt-fallback` switches nothing until config sets provider_fallback.

Unit tests cover the decision; CLI tests run the real CLI in a throwaway home and store (conftest.py).
"""
import json
import sys

import pytest
from conftest import CHECKOUT, DEFAULT_CLI

sys.path.insert(0, str(DEFAULT_CLI.parent))
from flowstate_core.model_fallback import MODELS, decide  # noqa: E402

LIMIT = "You hit your usage limit"
ROW = {"task": "1", "stage": "build", "kind": "build", "provider": "claude", "model": MODELS["claude"]["mid"],
       "expected": {"repo": "r", "scope": "s"}, "outcome": "open"}


def test_decide_is_off_without_the_opt_in():
    assert decide({"a": dict(ROW)}, "a", LIMIT)["action"] == "off"


def test_decide_switches_when_enabled():
    result = decide({"a": dict(ROW)}, "a", LIMIT, enabled=True)
    assert (result["action"], result["provider"], result["model"]) == ("switch", "codex", MODELS["codex"]["mid"])


def test_decide_off_still_ignores_a_non_limit_error():
    assert decide({"a": dict(ROW)}, "a", "syntax error")["action"] == "not-limit"


@pytest.fixture()
def attempt(cli):
    started = cli("attempt-start", "a1", "--task", "1", "--stage", "build", "--model", ROW["model"],
                  "--provider", "claude", "--checkout", CHECKOUT, "--scope", "demo")
    assert started.returncode == 0, started.stderr


def set_config(home, text):
    (home / ".flowstate").mkdir(exist_ok=True)
    (home / ".flowstate" / "config.json").write_text(text, encoding="utf-8")


def test_cli_fallback_is_off_by_default(cli, attempt, ledger):
    done = cli("attempt-fallback", "a1", "--error", LIMIT)
    assert done.returncode == 4
    assert "fallback is off" in done.stdout
    assert "switched_to" not in ledger()["attempts"]["a1"]


def test_cli_fallback_switches_when_opted_in(cli, attempt, ledger, home):
    set_config(home, json.dumps({"provider_fallback": True}))
    done = cli("attempt-fallback", "a1", "--error", LIMIT)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["model"] == MODELS["codex"]["mid"]
    assert ledger()["attempts"]["a1"]["switched_to"]["provider"] == "codex"


@pytest.mark.parametrize("value", ['"true"', "1", "null", "[]"])
def test_cli_rejects_a_non_boolean_value(cli, attempt, ledger, home, value):
    set_config(home, '{"provider_fallback": %s}' % value)
    done = cli("attempt-fallback", "a1", "--error", LIMIT)
    assert done.returncode == 2
    assert "provider_fallback" in done.stderr and "true or false" in done.stderr
    assert "switched_to" not in ledger()["attempts"]["a1"]


def test_cli_false_keeps_fallback_off(cli, attempt, home):
    set_config(home, json.dumps({"provider_fallback": False}))
    assert cli("attempt-fallback", "a1", "--error", LIMIT).returncode == 4
