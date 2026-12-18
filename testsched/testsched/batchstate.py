"""A batch land's state records: `<LOADGATE_HOME>/tests/batches/<id>.json` (SPEC 12)."""
from loadgate import procs, state


def batches_dir():
    d = state.home() / "tests" / "batches"
    d.mkdir(parents=True, exist_ok=True)
    return d


def read_batch(batch_id):
    """A batch's state record, or None when it is missing or unreadable."""
    return state.read_json(batches_dir() / f"{batch_id}.json")


def reap():
    """Mark every `running` batch whose lander is gone as `abandoned`; returns their ids."""
    gone = []
    for path in sorted(batches_dir().glob("*.json")):
        rec = state.read_json(path)
        if not rec or rec.get("status") != "running" or procs.alive(rec.get("pid", -1), rec.get("created")):
            continue
        rec["status"] = "abandoned"
        state.atomic_write(path, rec)
        state.event("batch_abandoned", batch=rec.get("id"), branches=rec.get("branches"))
        gone.append(rec["id"])
    return gone
