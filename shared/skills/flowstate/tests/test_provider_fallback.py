"""#1012: a Codex HTTP 400 moves the failed stage to the matching Claude tier, like a usage limit."""
import json
import subprocess
import sys

import pytest
from _fresh_helpers import FLOWSTATE, run, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
from flowstate_core.model_fallback import MODELS, PROVIDER_INSTANCES, decide  # noqa: E402

CODEX_400 = "unexpected status 400 Bad Request: unsupported model"


@pytest.fixture(scope="module")
def checkout(tmp_path_factory):
    folder = tmp_path_factory.mktemp("checkout")
    env = sandbox_env(folder)
    for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                  "--allow-empty", "-m", "base"]):
        subprocess.run(["git", *args], cwd=folder, env=env, check=True)
    return folder


@pytest.fixture
def cli(tmp_path, checkout):
    env = sandbox_env(tmp_path)

    def invoke(*args):
        return run([FLOWSTATE / "scripts" / "flowstate.py", *args], env, checkout)
    invoke.home = tmp_path
    return invoke


def start(cli, attempt, provider, model, stage="build", task="7"):
    brief = cli.home / f"{attempt}-brief.md"
    brief.write_text(f"Attempt {attempt}: fixture brief.\n", encoding="utf-8")
    done = cli("attempt-start", attempt, "--task", task, "--stage", stage, "--provider", provider,
               "--model", model, "--checkout", ".", "--scope", "alpha", "--brief", str(brief))
    assert done.returncode == 0, done.stderr


def switched_item(cli, error):
    item = cli("add", "--repo", "alpha", "--title", "Plan").stdout.strip()
    start(cli, "a1", "codex", MODELS["codex"]["mid"], task=item)
    done = cli("attempt-fallback", "a1", "--error", error, "--item", item)
    assert done.returncode == 0, done.stderr
    ledger = json.loads(open(cli("store-path").stdout.strip() + "/ledger.json", encoding="utf-8").read())
    return ledger["items"][0]["note"], ledger["attempts"]["a1"]


def test_codex_http_400_switches_build_to_sonnet(cli):
    start(cli, "a1", "codex", MODELS["codex"]["mid"])

    done = cli("attempt-fallback", "a1", "--error", CODEX_400)

    assert done.returncode == 0, done.stderr
    target = json.loads(done.stdout)
    assert (target["action"], target["provider"], target["providerInstanceId"], target["model"]) == (
        "switch", "claude", PROVIDER_INSTANCES["claude"], MODELS["claude"]["mid"])


def test_codex_400_judgment_tier_switches_to_opus(cli):
    start(cli, "a1", "codex", MODELS["codex"]["judgment"], stage="review")

    done = cli("attempt-fallback", "a1", "--error", CODEX_400, "--builder-provider", "codex")

    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["model"] == MODELS["claude"]["judgment"]


@pytest.mark.parametrize("error", [
    "HTTP 400: unsupported parameter", "Error code: 400", '{"type":"error","status":400}', "400 Bad Request",
    "status_code=400",
])
def test_codex_400_spellings_are_matched(error):
    row = dict(task="7", stage="build", provider="codex", model=MODELS["codex"]["mid"],
               expected=dict(repo="r", scope="alpha"))

    assert decide({"a1": row}, "a1", error)["cause"] == "http-400"


def test_claude_400_is_not_a_switch(cli):
    start(cli, "a1", "claude", MODELS["claude"]["mid"])

    done = cli("attempt-fallback", "a1", "--error", CODEX_400)

    assert (done.returncode, json.loads(done.stdout)) == (2, {"action": "not-limit"})


@pytest.mark.parametrize("error", [
    "error code 4001", "HTTP 4000", "status: 14000 tokens", "used 400 tokens", "4001 Bad Request",
    "1400 bad request", "error: 400 tokens",
])
def test_400_inside_other_numbers_not_matched(error):
    row = dict(task="7", stage="build", provider="codex", model=MODELS["codex"]["mid"],
               expected=dict(repo="r", scope="alpha"))

    assert decide({"a1": row}, "a1", error) == dict(action="not-limit")


@pytest.mark.parametrize("error", ["HTTP 429", "status 429", "error code: 429", '{"type":"error","status": 429}'])
def test_429_status_spellings_are_a_limit(error):
    row = dict(task="7", stage="build", provider="claude", model=MODELS["claude"]["mid"],
               expected=dict(repo="r", scope="alpha"))

    assert decide({"a1": row}, "a1", error)["cause"] == "limit"


@pytest.mark.parametrize("error", ["error: 429 tokens", "status 429 token", "error: 429  tokens", "status 429   token"])
def test_429_token_count_is_not_a_limit(error):
    row = dict(task="7", stage="build", provider="claude", model=MODELS["claude"]["mid"],
               expected=dict(repo="r", scope="alpha"))

    assert decide({"a1": row}, "a1", error) == dict(action="not-limit")


def test_second_400_same_stage_exits_3(cli):
    start(cli, "a1", "codex", MODELS["codex"]["mid"])
    assert cli("attempt-fallback", "a1", "--error", CODEX_400).returncode == 0
    start(cli, "a2", "codex", MODELS["codex"]["mid"])

    done = cli("attempt-fallback", "a2", "--error", CODEX_400)

    assert (done.returncode, json.loads(done.stdout)) == (3, {"action": "already-switched"})


def test_400_after_a_limit_switch_on_same_stage_exits_3(cli):
    start(cli, "a1", "codex", MODELS["codex"]["mid"])
    assert cli("attempt-fallback", "a1", "--error", "usage limit reached").returncode == 0
    start(cli, "a2", "codex", MODELS["codex"]["mid"])

    done = cli("attempt-fallback", "a2", "--error", CODEX_400)

    assert (done.returncode, json.loads(done.stdout)) == (3, {"action": "already-switched"})


def test_switch_note_names_http_400(cli):
    note, row = switched_item(cli, CODEX_400)

    assert note == f"fallback: build {MODELS['codex']['mid']} -> {MODELS['claude']['mid']} (http-400), once"
    assert (row["outcome"], row["switch_cause"]) == ("failed", "http-400")


def test_switch_note_still_names_limit(cli):
    note, row = switched_item(cli, "usage limit reached")

    assert note == f"fallback: build {MODELS['codex']['mid']} -> {MODELS['claude']['mid']} (limit), once"
    assert (row["outcome"], row["switch_cause"]) == ("limit", "limit")
