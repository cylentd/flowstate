"""Count repeating reviewer FAIL categories without changing verdict records."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path

from .constants import REVIEW_ROLLUP_MAX_EXAMPLES, REVIEW_ROLLUP_MIN_FAILS, REVIEW_ROLLUP_MIN_ITEMS
from .observer_sources import read_verdicts

UNCATEGORISED = "uncategorised"
REPORT_ONLY = {"other", UNCATEGORISED}
ROLLUP_REPO = "agent-config"
ROLLUP_SOURCE = "rollup"


def recent_failures(records, now, days):
    cutoff = now - timedelta(days=days)
    recent = []
    for record in records:
        if record.get("verdict") != "fail" or record.get("by") != "reviewer":
            continue
        try:
            stamp = datetime.fromisoformat(record["time"].replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            continue
        if stamp.tzinfo is not None and cutoff <= stamp <= now:
            recent.append((stamp, record))
    return [record for _, record in sorted(recent, key=lambda entry: entry[0], reverse=True)]


def categories(record):
    raw = record.get("categories")
    keys = {category for category in raw if isinstance(category, str) and category} if isinstance(raw, list) else set()
    return keys or {UNCATEGORISED}


def repo_path(record):
    for field in ("git_common_dir", "repo"):
        value = record.get(field)
        if isinstance(value, str) and value:
            path = Path(value)
            return path.parent if field == "git_common_dir" and path.name == ".git" else path
    return None


def work_identity(record, repo):
    item_id = record.get("item_id")
    if item_id and (type(item_id) is int or isinstance(item_id, str)):
        return "item", str(item_id)
    branch = record.get("branch")
    if isinstance(branch, str) and branch and branch != "HEAD":
        return ("branch", repo), branch
    return "diff", record.get("diff_key")


def summarise(now, days):
    records = read_verdicts(include_diff_key=True)
    counts, identities, examples = Counter(), defaultdict(set), defaultdict(list)
    for record in recent_failures(records or [], now, days):
        repo = repo_path(record)
        identity = work_identity(record, repo)
        note = record.get("note")
        for category in categories(record):
            counts[category] += 1
            if isinstance(identity[1], str) and identity[1]:
                identities[category].add(identity)
            if isinstance(note, str) and note.strip() and len(examples[category]) < REVIEW_ROLLUP_MAX_EXAMPLES:
                name = repo.name if repo else "unknown repo"
                examples[category].append(f"[{name}] {note.strip()}")
    ranked = sorted(counts, key=lambda category: (-counts[category], category))
    qualifying = [category for category in ranked if category not in REPORT_ONLY
                  and counts[category] >= REVIEW_ROLLUP_MIN_FAILS
                  and len(identities[category]) >= REVIEW_ROLLUP_MIN_ITEMS]
    return {"days": days, "counts": {category: counts[category] for category in ranked},
            "qualifying": qualifying, "ledger_item": None, "ledger_status": None}, examples


def filing_args(category, count, days, examples):
    title = f"Review rollup: {count} FAILs in {category} over {days} days; propose one additive lint"
    note = "\n".join(f"- {example}" for example in examples)
    return ["add", "--json", "--once", "--once-key", f"review-rollup:{category}",
            "--repo", ROLLUP_REPO, "--from", ROLLUP_SOURCE, "--title", title, "--note", note]
