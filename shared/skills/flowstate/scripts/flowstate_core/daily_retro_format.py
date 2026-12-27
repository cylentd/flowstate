"""Pure ASCII table formatting for the `daily-retro` report."""
from __future__ import annotations

from typing import Any

SECTION_GAP = ""
UNKNOWN_LABEL = "unknown"
NONE_LABEL = "none"
COL_SEP = "  "
ELLIPSIS = "..."
MAX_EXAMPLE_TEXT = 80  # Cap combined EXAMPLES cell width to keep human tables readable.
MAX_DETAIL_TEXT = 80  # Cap DETAIL cell width so long titles or asks stay readable.


def _cap_text(text: str, limit: int) -> str:
    cleaned = " ".join(str(text).split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[:limit - len(ELLIPSIS)].rstrip() + ELLIPSIS


def _render_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    if not rows:
        return [NONE_LABEL]
    widths = [max(len(headers[i]), *(len(row[i]) for row in rows)) for i in range(len(headers))]
    fmt = lambda cells: COL_SEP.join(cell.ljust(widths[i]) for i, cell in enumerate(cells)).rstrip()
    rule = COL_SEP.join("-" * widths[i] for i in range(len(headers)))
    return [fmt(headers), rule, *(fmt(row) for row in rows)]


def _thread_rows(items: list[dict[str, Any]]) -> list[list[str]]:
    rows = []
    for row in items:
        kind = str(row.get("kind", ""))
        age = str(row["minutes"]) if "minutes" in row else "-"
        if kind == "idle":
            detail = f"{row.get('queued', 0)} eligible queued"
        elif kind == "answer":
            detail = f"#{row.get('id', '')} ({row.get('answered_via', '')}) {row.get('title', '')}".strip()
        elif kind == "stuck":
            detail = f"{row.get('source', '')}: {row.get('ask', '')}".strip(": ")
        elif kind == "unsettled":
            detail = f"successor {row.get('successor', '')}".strip()
        else:
            detail = ""
        rows.append([kind, str(row.get("scope", "")), str(row.get("session", "")), age,
                     _cap_text(detail, MAX_DETAIL_TEXT)])
    return rows


def _worker_rows(items: list[dict[str, Any]]) -> list[list[str]]:
    rows = []
    for row in items:
        detail = f"#{row.get('id', '')} {row.get('model', '')}".strip()
        rows.append([
            str(row.get("kind", "")),
            str(row.get("attempt", "")),
            str(row.get("scope", "")),
            str(row.get("stage", "")),
            str(row.get("minutes", "-")),
            detail,
        ])
    return rows


def _rotation_rows(items: list[dict[str, Any]]) -> list[list[str]]:
    return [
        [
            str(row.get("kind", "")),
            str(row.get("scope", "") or row.get("project", "")),
            str(row.get("session", "")),
            str(row.get("id", "")),
            str(row.get("minutes", "-")),
        ]
        for row in items
    ]


def _fmt_metric(entry: dict[str, Any], suffix: str = "") -> str:
    if entry.get("status") != "ok" or entry.get("value") is None:
        return UNKNOWN_LABEL
    return f"{entry['value']}{suffix}"


def _metric_note(w24: dict[str, Any], w7: dict[str, Any]) -> str:
    notes = []
    for label, entry in (("24h", w24), ("7d", w7)):
        if entry.get("status") != "ok" and entry.get("missing"):
            notes.append(f"{label}: {entry['missing']}")
    if len(notes) == 2 and w24.get("missing") == w7.get("missing"):
        return f"missing: {w24['missing']}"
    return "; ".join(notes)


def _metric_rows(windows: dict[str, Any]) -> list[list[str]]:
    w24, w7 = windows["24h"], windows["7d"]
    specs = (
        ("Landed PRs", "landed_prs", ""),
        ("Stalls / landed PR", "stalls_per_landed_pr", ""),
        ("Median time to unstick", "median_time_to_unstick_minutes", " min"),
        ("Failed-check rate / landed PR", "failed_check_rate_per_landed_pr", ""),
        ("Failed-review rate / landed PR", "failed_review_rate_per_landed_pr", ""),
    )
    return [
        [label, _fmt_metric(w24[key], suffix), _fmt_metric(w7[key], suffix), _metric_note(w24[key], w7[key])]
        for label, key, suffix in specs
    ]


def _attempt_links(row):
    if row.get("linked_count") is None:
        return UNKNOWN_LABEL
    groups = row["linked_groups"]
    unit = "group" if groups == 1 else "groups"
    return f"{row['linked_count']} linked / {groups} {unit} / {row['unattributed_count']} unknown"


def _promotion_rows(flags: list[dict[str, Any]]) -> list[list[str]]:
    return [
        [
            _cap_text(row["root_cause"], MAX_DETAIL_TEXT),
            UNKNOWN_LABEL if row["count"] is None else str(row["count"]),
            str(row["independent_count"]) if row.get("independent_count") is not None else UNKNOWN_LABEL,
            str(row["held_count"]) if row.get("held_count") is not None else UNKNOWN_LABEL,
            _attempt_links(row),
            f"P{row['suggested_priority']}" if row["suggested_priority"] is not None else "triage",
            _cap_text("; ".join(" ".join(str(ex).split()) for ex in (row.get("examples") or [])), MAX_EXAMPLE_TEXT),
        ]
        for row in flags
    ]


def _stall_lines(report: dict[str, Any], key: str, headers: list[str], to_rows) -> list[str]:
    """Never says "none" when there is no ledger to read."""
    if report[key] is None:
        return [f"{UNKNOWN_LABEL}: {report['ledger_missing']}"]
    return _render_table(headers, to_rows(report[key]))


def _promotion_lines(report: dict[str, Any]) -> list[str]:
    """Never says "none" while a source is incomplete."""
    rows = _promotion_rows(report["p1_promotion_flags"])
    missing = report.get("p1_promotion_missing")
    headers = ["CLUSTER", "SEEN (7D)", "INCIDENTS", "HELD", "ATTEMPT LINKS", "SUGGESTED", "EXAMPLES"]
    lines = [] if missing and not rows else _render_table(headers, rows)
    if missing:
        lines.append(f"{UNKNOWN_LABEL}: {missing}")
    return lines


def format_report(report: dict[str, Any]) -> str:
    """Render a daily-retro report dict as aligned human-readable ASCII tables."""
    mode = "offline" if report.get("offline") else f"github ({report.get('github_repo') or 'fixture'})"
    header = f"Daily Retro Report (as of {report['generated_at']}, mode={mode})"
    if report.get("repo"):
        header += f" [repo={report['repo']}]"
    sections = [
        header,
        SECTION_GAP,
        "Stalled Threads",
        *_stall_lines(report, "stalled_threads", ["KIND", "SCOPE", "SESSION", "AGE (MIN)", "DETAIL"], _thread_rows),
        SECTION_GAP,
        "Stalled Workers",
        *_stall_lines(report, "stalled_workers", ["KIND", "ATTEMPT", "SCOPE", "STAGE", "AGE (MIN)", "DETAIL"],
                      _worker_rows),
        SECTION_GAP,
        "Missed Rotation Wakes",
        *_stall_lines(report, "missed_rotation_wakes", ["KIND", "SCOPE", "SESSION", "ID", "AGE (MIN)"],
                      _rotation_rows),
        SECTION_GAP,
        "Metrics (24h vs 7d)",
        *_render_table(["METRIC", "LAST 24H", "LAST 7D", "NOTE"], _metric_rows(report["windows"])),
        SECTION_GAP,
        "P1 Promotion Flags (P1 requires 2 independent incidents in 7d, read-only)",
        *_promotion_lines(report),
    ]
    return "\n".join(sections)
