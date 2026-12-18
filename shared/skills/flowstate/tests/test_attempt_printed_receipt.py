"""#1559: attempt-* commands print receipts without the stored Git baseline, which the ledger keeps."""
import json

import pytest
from _fresh_helpers import run, sandbox_env, write_brief
from test_live_lead_delivery import SCRIPT, make_repo

ATTEMPT = "a1"
REVIEW = "neon-review"
BASELINE = "git_metadata"
CLOSED_IN_TRIAL = "2026-12-10T00:00:00Z"  # inside REVIEW_TRIAL_START..END, the window review-miss rates count


@pytest.fixture
def cli(tmp_path):
    (tmp_path / "main").mkdir()
    env, main = sandbox_env(tmp_path), make_repo(tmp_path / "main")

    def call(*args):
        done = run([SCRIPT, *args], env, main)
        assert done.returncode == 0, done.stderr
        return done.stdout

    return call


def ledger_path(cli):
    return cli("store-path").strip() + "/ledger.json"


def stored(cli, attempt=ATTEMPT):
    with open(ledger_path(cli), encoding="utf-8") as ledger:
        return json.load(ledger)["attempts"][attempt]


def start(cli, tmp_path, attempt=ATTEMPT, stage="build"):
    return cli("attempt-start", attempt, "--task", attempt, "--stage", stage, "--provider", "claude",
               "--model", "m", "--checkout", ".", "--scope", "app", "--brief", str(write_brief(tmp_path, attempt)))


def check(cli, attempt=ATTEMPT):
    return cli("attempt-check", attempt, "--checkout", ".", "--scope", "app")


def shown(row):
    return {key: value for key, value in row.items() if key != BASELINE}


def test_start_prints_the_stored_row_without_the_baseline(cli, tmp_path):
    printed = json.loads(start(cli, tmp_path))

    assert printed == shown(stored(cli))


def test_start_keeps_the_baseline_in_the_ledger(cli, tmp_path):
    start(cli, tmp_path)

    assert stored(cli)[BASELINE]["common"]


def test_check_prints_the_stored_row_without_the_baseline(cli, tmp_path):
    start(cli, tmp_path)

    printed = json.loads(check(cli))

    assert printed == shown(stored(cli))


def test_deliver_prints_the_stored_row_without_the_baseline(cli, tmp_path):
    start(cli, tmp_path)
    check(cli)
    report = tmp_path / "report.txt"
    report.write_text("done\n", encoding="utf-8")

    printed = json.loads(cli("attempt-deliver", ATTEMPT, "--checkout", ".", "--report", str(report)))

    assert printed == shown(stored(cli))


def test_close_prints_the_stored_row_without_the_baseline(cli, tmp_path):
    start(cli, tmp_path)
    check(cli)

    printed = json.loads(cli("attempt-close", ATTEMPT, "accepted"))

    assert printed == shown(stored(cli))


def test_split_reports_a_scope_that_shares_the_baseline_name(cli, tmp_path):
    cli("attempt-start", ATTEMPT, "--task", ATTEMPT, "--stage", "build", "--provider", "claude", "--model", "m",
        "--checkout", ".", "--scope", BASELINE, "--brief", str(write_brief(tmp_path, ATTEMPT)))
    cli("attempt-check", ATTEMPT, "--checkout", ".", "--scope", BASELINE)
    cli("attempt-close", ATTEMPT, "accepted")

    assert BASELINE in json.loads(cli("attempt-split"))


def test_review_miss_rates_report_a_model_that_shares_the_baseline_name(cli, tmp_path):
    cli("attempt-start", REVIEW, "--task", REVIEW, "--stage", "review", "--kind", "review", "--provider", "claude",
        "--model", BASELINE, "--checkout", ".", "--scope", "app", "--brief", str(write_brief(tmp_path, REVIEW)))
    check(cli, REVIEW)
    cli("attempt-close", REVIEW, "accepted")
    path = ledger_path(cli)  # pin the close date: it otherwise comes from the real clock
    with open(path, encoding="utf-8") as ledger:
        data = json.load(ledger)
    data["attempts"][REVIEW].update(closed=CLOSED_IN_TRIAL)
    with open(path, "w", encoding="utf-8") as ledger:
        json.dump(data, ledger)

    assert BASELINE in json.loads(cli("attempt-split", "--review-misses"))


@pytest.mark.parametrize("flags", [[], ["--full"]])
def test_report_prints_no_baseline(cli, tmp_path, flags):
    start(cli, tmp_path)

    assert BASELINE not in cli("attempt-report", ATTEMPT, *flags)


def test_full_report_prints_every_other_stored_field(cli, tmp_path):
    start(cli, tmp_path)

    printed = json.loads(cli("attempt-report", ATTEMPT, "--full"))["attempts"]

    assert printed == [dict(shown(stored(cli)), attempt=ATTEMPT)]


def test_review_miss_prints_the_stored_row_without_the_baseline(cli, tmp_path):
    start(cli, tmp_path, REVIEW, "review")
    check(cli, REVIEW)
    cli("attempt-close", REVIEW, "accepted")

    printed = json.loads(cli("attempt-review-miss", REVIEW, "--evidence", "fix commit"))

    assert printed == shown(stored(cli, REVIEW))
