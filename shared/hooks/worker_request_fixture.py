"""Supply a checked worker brief to policy tests without a verified routing claim."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ITEM = 17  # magic-ok: synthetic ledger ID shared by task, receipt and item
REVISION = "a" * 40  # magic-ok: full hexadecimal Git SHA-1 fixture
CLI = ROOT / "shared/skills/flowstate/scripts/flowstate.py"


def worker_request(task, ledger, attempt="unit"):
    rows = dict(ledger.get("attempts", {}))
    marker = f"Worker attempt: {attempt}"
    if marker not in task.splitlines():
        task += "\n" + marker
    expected = dict(tree=str(ROOT), revision=REVISION, scope="app")
    rows[attempt] = dict(rows.get(attempt, {}), task=str(ITEM), item=ITEM, outcome="open", isolated=False, expected=expected)
    data = dict(ledger, attempts=rows, items=[dict(id=ITEM, repo="app", state="running")])
    return task + f'\npython "{CLI.as_posix()}" attempt-check {attempt} --scope app --checkout .', data
