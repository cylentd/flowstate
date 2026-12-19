"""Forward actionable idle-check rows to the Orchestrator webhook."""

import argparse
import json
import subprocess
import sys
from http import HTTPStatus
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

LEDGER_SCRIPTS = Path("skills/flowstate/scripts")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "shared" / LEDGER_SCRIPTS))
from flowstate_core.constants import EXIT_IDLE_WITH_WORK  # noqa: E402
from flowstate_core.store import Fail, read_user_config  # noqa: E402

CONFIG_KEY = "coordinator_wake_url"
CONFIG_KEYS = ("orchestrator_wake_url", CONFIG_KEY)
LEDGER_TIMEOUT_SECONDS = 30  # Bound a local CLI invocation within the job interval.
POST_TIMEOUT_SECONDS = 10  # One attempt should finish promptly even when the relay is down.
WAKE_USER_AGENT = "flowstate-coordinator-wake/1"
# The wire fields come from flowstate_core.idle_check. Eligibility stays in that producer.
COMMON_FIELDS = {"kind": (str,), "scope": (str,), "session": (str,)}
ROW_FIELDS = {
    "idle": {"queued": (int,), "items": (list,)},
    "answer": {"id": (int,), "title": (str,), "answered_via": (str,), "minutes": (int,)},
    "delivered": {"attempt": (str,), "id": (str, int), "stage": (str,), "minutes": (int,)},
    "unsettled": {"successor": (str,), "minutes": (int,), "call": (str,)},
    "stuck": {"thread": (str,), "minutes": (int,), "source": (str,), "ask": (str,)},
}
ITEM_FIELDS = {"id": (int,), "priority": (int,), "title": (str,)}


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON object key")
    return obj


def has_fields(obj, fields):
    return (type(obj) is dict and obj.keys() == fields.keys()
            and all(type(obj[key]) in kinds for key, kinds in fields.items()))


def valid_row(row):
    if type(row) is not dict or type(row.get("kind")) is not str:
        return False
    kind = row["kind"]
    if kind not in ROW_FIELDS or not has_fields(row, COMMON_FIELDS | ROW_FIELDS[kind]):
        return False
    if kind == "idle":
        return bool(row["items"]) and all(has_fields(item, ITEM_FIELDS) for item in row["items"])
    return True


def valid_output(raw):
    try:
        rows = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    except (ValueError, RecursionError):
        return False
    return isinstance(rows, list) and bool(rows) and all(valid_row(row) for row in rows)


def configured_webhook(home):
    try:
        config = read_user_config(home)
        value = next((config.get(key) for key in CONFIG_KEYS if isinstance(config.get(key), str)), None)
        if not isinstance(value, str):
            return None
        url = urlsplit(value)
        if url.scheme in ("https", "http") and url.hostname:
            return value
    except (Fail, ValueError, RecursionError):
        return None
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post_rows(url, raw):
    request = Request(url, data=raw, headers={"Content-Type": "application/json",
                                              "User-Agent": WAKE_USER_AGENT}, method="POST")
    with build_opener(NoRedirect()).open(request, timeout=POST_TIMEOUT_SECONDS) as response:
        return response.status


def run_check(home):
    cli = home / ".agents" / LEDGER_SCRIPTS / "flowstate.py"
    try:
        result = subprocess.run([sys.executable, "-X", "utf8", str(cli), "idle-check", "--json"],
                                capture_output=True, timeout=LEDGER_TIMEOUT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return 1, "could not run idle-check"
    if result.returncode == 0:
        return 0, "no actionable rows"
    if result.returncode != EXIT_IDLE_WITH_WORK:
        return 1, f"idle-check exited {result.returncode}"
    if not valid_output(result.stdout):
        return 1, "idle-check returned invalid rows"
    url = configured_webhook(home)
    if not url:
        return 1, f"actionable rows require a valid {CONFIG_KEY} in ~/.flowstate/config.json"
    try:
        status = post_rows(url, result.stdout)
    except HTTPError as error:
        status = error.code
        error.close()
    except (OSError, ValueError, HTTPException):
        return 1, "Orchestrator webhook request failed"
    if HTTPStatus.OK <= status < HTTPStatus.MULTIPLE_CHOICES:
        return 0, "posted actionable rows"
    return 1, f"Orchestrator webhook returned HTTP {status}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log", type=Path, help="append the run status to this file")
    args = parser.parse_args(argv)
    code, message = run_check(Path.home())
    print(message, file=sys.stderr if code else sys.stdout)
    if args.log:
        try:
            args.log.parent.mkdir(parents=True, exist_ok=True)
            with args.log.open("a", encoding="utf-8") as log:
                log.write(message + "\n")
        except OSError:
            print("could not write the Orchestrator wake job log", file=sys.stderr)
            return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
