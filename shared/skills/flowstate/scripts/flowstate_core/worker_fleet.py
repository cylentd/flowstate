"""The pool of worker machines: configuration, live health, held slots, and least-loaded selection."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import remote_attempt
from .attempt_receipts import started_at
from .conductor_registry import Fail
from .constants import DEFAULT_WORKER_ENVIRONMENT_CAP, MAX_HOST_CPU_PERCENT, SLOT_HOLD_HOURS
from .route_verification import FIELD as ROUTE_FIELD
from .store import read_user_config

ACTIVE_THREAD_STATES = frozenset({"preparing", "queued", "starting", "running", "waiting", "working"})
THREAD_LINK = re.compile(r"\]\(t3-thread://v\d+/([^/]+)/")
HEALTHY_PRESSURE = "none"
# Fractions of a limit closer than this are a tie. Chosen to sit far above float rounding (about 1e-16 near 1.0,
# as in a reading of 25.000000000000004% for 25%) and far below any real load difference (0.001% of a limit is 1e-5).
LOAD_TIE_TOLERANCE = 1e-9
MAX_PLACEMENTS = 500  # Bounds the --placements window.
CLOUD_ENVIRONMENT = "cloud"  # remote_cloud.CLOUD; that module imports this one
UNLABELLED = "unlabelled"
PLACEMENT_COUNTS = ("assigned", "delivered", "accepted")
CHECKOUT_FIELDS = ("repo", "tree", "revision", "scope")  # attempt_receipts.snapshot
DELIVERY_FIELDS = ("report", "delivered", "delivered_thread")  # attempt_delivery.deliver writes them together
ALIAS_SYSTEMS = ("darwin", "linux", "windows")  # the only config text an alias may repeat
PLACEMENTS_UNREADABLE = ("cannot report placements: check worker_environments in the user config "
                         "and that the ledger is readable")
PLACEMENTS_HELP = (
    f"instead of live health, count where the newest N attempts (1 to {MAX_PLACEMENTS}, by recorded start) were "
    "placed, from the live ledger; archived attempts are not read. assigned: recorded, not proof of a start. "
    "delivered: a recorded delivery. accepted: closed as accepted with a verified checkout, so a local one need "
    "not be delivered. unlabelled: no valid recorded or configured host. A host is shown by an alias, never by its "
    "ID or label: local, darwin, linux, windows or host, then its position in the config. Takes only --json")


def _read_json_arg(path_str: str | None) -> Any:
    if not path_str:
        return None
    try:
        return json.loads(Path(path_str).read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise Fail(f"cannot read fleet JSON {path_str}: {err}", 2) from err


def _clean_list(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    return [str(item).strip().lower() for item in values if str(item).strip()]


def _normalize_entry(raw: dict[str, Any], index: int, default_cap: int) -> dict[str, Any]:
    env_id = str(raw.get("id") or raw.get("environmentId") or "").strip()
    if not env_id:
        raise Fail(f"worker_environments[{index}] requires a non-empty 'id'", 2)
    cap_raw = raw.get("cap", default_cap)
    if not isinstance(cap_raw, int) or isinstance(cap_raw, bool) or cap_raw < 1:
        raise Fail(f"worker_environments[{index}].cap must be a positive integer", 2)
    priority_raw = raw.get("priority", 0)
    priority = priority_raw if isinstance(priority_raw, int) and not isinstance(priority_raw, bool) else 0
    min_memory = raw.get("min_memory_gb", 0)
    if isinstance(min_memory, bool) or not isinstance(min_memory, (int, float)) or not min_memory >= 0:  # NaN fails >=
        raise Fail(f"worker_environments[{index}].min_memory_gb must be a number of at least 0", 2)
    local = raw.get("local", False)
    if not isinstance(local, bool):
        raise Fail(f"worker_environments[{index}].local must be true or false", 2)
    return {
        "id": env_id,
        "label": str(raw.get("label") or env_id).strip(),
        "os": str(raw.get("os") or "").strip().lower(),
        "arch": str(raw.get("arch") or "").strip().lower(),
        "cap": cap_raw,
        "priority": priority,
        "enabled": raw.get("enabled") is not False,
        "roles": _clean_list(raw.get("roles")),
        "tags": _clean_list(raw.get("tags")),
        "local": local,
        "min_memory_gb": min_memory,
        "order": index,
    }


def configured_fleet(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Return normalized worker machines from `worker_environments` and legacy scalar keys."""
    legacy_cap = config.get("worker_environment_cap", DEFAULT_WORKER_ENVIRONMENT_CAP)
    if not isinstance(legacy_cap, int) or isinstance(legacy_cap, bool) or legacy_cap < 1:
        legacy_cap = DEFAULT_WORKER_ENVIRONMENT_CAP
    raw_list = config.get("worker_environments")
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    if isinstance(raw_list, list):
        for idx, item in enumerate(raw_list):
            if not isinstance(item, dict):
                raise Fail(f"worker_environments[{idx}] must be an object", 2)
            norm = _normalize_entry(item, idx, legacy_cap)
            if norm["id"] in seen:
                raise Fail(f"worker_environments[{idx}].id repeats an earlier entry: {norm['id']}", 2)
            entries.append(norm)
            seen.add(norm["id"])
    legacy_id = str(config.get("worker_environment_id") or "").strip()
    if legacy_id and legacy_id not in seen:
        entries.append(_normalize_entry({"id": legacy_id, "cap": legacy_cap}, len(entries), legacy_cap))
    if sum(entry["local"] for entry in entries) > 1:
        raise Fail("only one worker_environments entry may set 'local'", 2)
    return entries


def _parse_links(payload: Any) -> dict[str, dict[str, Any]] | None:
    if payload is None:
        return None
    rows = payload.get("links") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise Fail("links payload must be a list or an object with a 'links' list", 2)
    return {
        str(row["environmentId"]).strip(): row
        for row in rows
        if isinstance(row, dict) and str(row.get("environmentId") or "").strip()
    }


def _parse_reads(payload: Any) -> dict[str, dict[str, Any]] | None:
    """Readings by machine ID, or None when the caller supplied none."""
    if payload is None:
        return None
    if isinstance(payload, dict) and "environmentId" not in payload:
        return {str(k): v for k, v in payload.items() if isinstance(v, dict)}
    rows = [payload] if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return {}
    return {
        str(row["environmentId"]).strip(): row
        for row in rows
        if isinstance(row, dict) and str(row.get("environmentId") or "").strip()
    }


def _thread_environment(row: dict[str, Any]) -> str:
    """A t3_thread_list row names its machine only in `link`: [title](t3-thread://v2/ENVIRONMENT/THREAD)."""
    link = THREAD_LINK.search(str(row.get("link") or ""))
    return str(row.get("environmentId") or "").strip() or (link.group(1) if link else "")


def _parse_active_counts(payload: Any) -> dict[str, int]:
    if isinstance(payload, dict) and "threads" not in payload:
        return {
            str(k): int(v)
            for k, v in payload.items()
            if isinstance(v, int) and not isinstance(v, bool) and v >= 0
        }
    rows = payload.get("threads") if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        return {}
    counts: dict[str, int] = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("settled") is True:
            continue
        env_id = _thread_environment(row)
        status = str(row.get("status") or "").strip().lower()
        if env_id and status in ACTIVE_THREAD_STATES:
            counts[env_id] = counts.get(env_id, 0) + 1
    return counts


def slot_holders(
    attempts: dict[str, dict[str, Any]], fleet: list[dict[str, Any]], now: datetime,
) -> dict[str | None, list[str]]:
    """Attempt IDs that hold a slot, by machine ID. Without a remote assignment, a worker runs on the local machine."""
    local = next((entry["id"] for entry in fleet if entry["local"]), None)
    cutoff = now - timedelta(hours=SLOT_HOLD_HOURS)
    holders: dict[str | None, list[str]] = {}
    for attempt, row in attempts.items():
        if row.get("outcome") != "open" or row.get("delivered"):
            continue
        started = started_at(row)
        if started is not None and started > cutoff:
            environment = row["remote"]["assignment"]["environment"] if row.get("remote") else local
            holders.setdefault(environment, []).append(attempt)
    return holders


def require_slot(attempts: dict[str, dict[str, Any]], environment: str | None = None) -> None:
    """Refuse one more worker on a full machine. None is the local machine; one outside the pool has no limit."""
    fleet = configured_fleet(read_user_config(Path.home()))
    target = next((entry for entry in fleet
                   if (entry["local"] if environment is None else entry["id"] == environment)), None)
    if target is None:
        return
    held = slot_holders(attempts, fleet, datetime.now(timezone.utc)).get(target["id"], [])
    if len(held) >= target["cap"]:
        raise Fail(f"{target['label']} already runs {len(held)} of {target['cap']} workers: {', '.join(held)}. "
                   "Use another machine (select-worker-host), close a finished attempt or queue the job.", 2)


def _pressure_healthy(machine: dict[str, Any]) -> bool:
    pressure = machine.get("pressure")
    if pressure is None:
        return True
    if isinstance(pressure, str):
        return pressure.strip().lower() == HEALTHY_PRESSURE
    if isinstance(pressure, dict):
        return all(str(val).strip().lower() == HEALTHY_PRESSURE for val in pressure.values())
    return False


def _evaluate_host(
    entry: dict[str, Any],
    links: dict[str, dict[str, Any]] | None,
    reads: dict[str, dict[str, Any]] | None,
    active_counts: dict[str, int],
    filters: dict[str, Any],
) -> dict[str, Any]:
    env_id = entry["id"]
    link = (links or {}).get(env_id) or {}
    read = (reads or {}).get(env_id) or {}
    platform = read.get("platform") if isinstance(read.get("platform"), dict) else {}
    machine = read.get("machine") if isinstance(read.get("machine"), dict) else {}
    active = active_counts.get(env_id, 0)
    cpu_pct = float(machine.get("cpuUsedPercent") or 0.0)
    host = {
        "id": env_id,
        "label": entry["label"] if entry["label"] != env_id else str(read.get("label") or link.get("label") or env_id),
        "os": entry["os"] or str(platform.get("os") or "").strip().lower(),
        "arch": entry["arch"] or str(platform.get("arch") or "").strip().lower(),
        "local": entry["local"],
        "cap": entry["cap"],
        "active": active,
        "utilization": round(active / entry["cap"], 4),
        "cpu_used_percent": cpu_pct,
        "cpu_measured": machine.get("cpuUsedPercent") is not None,  # 0.0 above also stands for no reading
        "memory_available_gb": float(machine.get("memoryAvailableGb") or 0.0),
        "reachable": entry["local"] or links is None or str(link.get("status") or "").lower() == "reachable",
        "pressure_ok": _pressure_healthy(machine),
        "priority": entry["priority"],
        "order": entry["order"],
    }
    reasons = _rejection_reasons(entry, host, reads, filters)
    return {**host, "eligible": not reasons, "reasons": reasons}


def _rejection_reasons(
    entry: dict[str, Any],
    host: dict[str, Any],
    reads: dict[str, dict[str, Any]] | None,
    filters: dict[str, Any],
) -> list[str]:
    reasons: list[str] = []
    measured = host["id"] in (reads or {})
    if not entry["enabled"]:
        reasons.append("disabled")
    if not host["reachable"]:
        reasons.append("unreachable")
    if reads is not None and not measured:
        reasons.append("no-reading")
    if not host["pressure_ok"]:
        reasons.append("pressure")
    if host["cpu_used_percent"] >= MAX_HOST_CPU_PERCENT:
        reasons.append("cpu-busy")
    if measured and host["memory_available_gb"] < entry["min_memory_gb"]:
        reasons.append("low-memory")
    if host["active"] >= entry["cap"]:
        reasons.append("at-cap")
    req_os = filters.get("os")
    if req_os and host["os"] != req_os:
        reasons.append(f"os!={req_os}")
    req_arch = filters.get("arch")
    if req_arch and host["arch"] != req_arch:
        reasons.append(f"arch!={req_arch}")
    req_role = filters.get("role")
    if req_role and entry["roles"] and req_role not in entry["roles"]:
        reasons.append(f"role!={req_role}")
    req_tags = filters.get("tags") or []
    missing_tags = [tag for tag in req_tags if tag not in entry["tags"]]
    if missing_tags:
        reasons.append(f"missing-tags:{','.join(missing_tags)}")
    return reasons


def evaluate_fleet(
    home: Path | None = None,
    *,
    links_payload: Any = None,
    reads_payload: Any = None,
    active_payload: Any = None,
    attempts: dict[str, dict[str, Any]] | None = None,
    now: datetime | None = None,
    req_os: str | None = None,
    req_arch: str | None = None,
    req_role: str | None = None,
    req_tags: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Rate every configured machine. Held slots come from the thread list, or else from the ledger's attempts."""
    config = read_user_config(home or Path.home())
    entries = configured_fleet(config)
    links = _parse_links(links_payload)
    reads = _parse_reads(reads_payload)
    if active_payload is None:
        holders = slot_holders(attempts or {}, entries, now or datetime.now(timezone.utc))
        active = {environment: len(held) for environment, held in holders.items()}
    else:
        active = _parse_active_counts(active_payload)
    filters = {
        "os": (req_os or "").strip().lower() or None,
        "arch": (req_arch or "").strip().lower() or None,
        "role": (req_role or "").strip().lower() or None,
        "tags": _clean_list(req_tags or []),
    }
    return [_evaluate_host(entry, links, reads, active, filters) for entry in entries]


def _lowest(hosts: list[dict[str, Any]], load) -> list[dict[str, Any]]:
    """The hosts that tie for the lowest load."""
    floor = min(load(host) for host in hosts)
    return [host for host in hosts if load(host) <= floor + LOAD_TIE_TOLERANCE]


def _cpu_load(host: dict[str, Any]) -> float:
    return host["cpu_used_percent"] / MAX_HOST_CPU_PERCENT


def _nearest_limit(host: dict[str, Any]) -> float:
    """How far toward its closest limit a machine is: much of its CPU load is outside the ledger's slots."""
    return max(host["active"] / host["cap"], _cpu_load(host))


def select_best_host(evaluated: list[dict[str, Any]]) -> dict[str, Any]:
    eligible = [host for host in evaluated if host["eligible"]]
    if not eligible and any(host["local"] for host in evaluated):
        return {"target": "queue", "selected": None, "label": "queue", "reason": "no-room",
                "reasons": {host["id"]: host["reasons"] for host in evaluated}}  # IDs are unique, labels need not be
    if not eligible:
        reason = "no-worker-environments" if not evaluated else "no-eligible-remote-host"
        return {"target": "local", "selected": None, "label": "local", "reason": reason}
    first = min(host["priority"] for host in eligible)
    tied = _lowest([host for host in eligible if host["priority"] == first], _nearest_limit)
    winner = min(_lowest(tied, _cpu_load), key=lambda h: (-h["memory_available_gb"], h["order"]))
    return {
        "target": "local" if winner["local"] else "remote",
        "selected": winner["id"],
        "label": winner["label"],
        "active": winner["active"],
        "cap": winner["cap"],
        "reason": "least-loaded",
    }


def _evaluated_from_args(args, load) -> list[dict[str, Any]]:
    active_payload = _read_json_arg(getattr(args, "active_json", None))
    return evaluate_fleet(
        links_payload=_read_json_arg(getattr(args, "links_json", None)),
        reads_payload=_read_json_arg(getattr(args, "reads_json", None)),
        active_payload=active_payload,
        attempts=load().get("attempts") if active_payload is None else None,
        req_os=getattr(args, "os", None),
        req_arch=getattr(args, "arch", None),
        req_role=getattr(args, "role", None),
        req_tags=getattr(args, "tag", None),
    )


def _host_alias(entry: dict[str, Any]) -> str:
    """A stable name from trusted values only: configured IDs and labels may hold anything."""
    system = entry["os"] if entry["os"] in ALIAS_SYSTEMS else "host"
    return f"{'local' if entry['local'] else system}-{entry['order'] + 1}"


def _remote_assignment(row: dict[str, Any]) -> dict[str, Any] | None:
    """The assignment as attempt-remote-assign writes it, or None."""
    remote = row.get("remote")
    assignment = remote.get("assignment") if isinstance(remote, dict) else None
    if not isinstance(assignment, dict) or set(assignment) != set(remote_attempt.ASSIGNMENT_FIELDS):
        return None
    if type(assignment["version"]) is not int or assignment["version"] != remote_attempt.VERSION:
        return None
    try:
        remote_attempt.check_types(assignment, "assignment")
    except Fail:
        return None
    return assignment if started_at(assignment, "expires") else None


def _placement(row: dict[str, Any], aliases: dict[str, str]) -> tuple[str, str]:
    """(kind, alias) from the remote assignment, else the verified dispatch host. No evidence is not local,
    and a row with any remote evidence never falls back to the dispatch host."""
    if "remote" in row:
        host = (_remote_assignment(row) or {}).get("environment")
        if host == CLOUD_ENVIRONMENT:
            return "cloud", CLOUD_ENVIRONMENT
    else:
        route = row.get(ROUTE_FIELD)
        host = route.get("host") if isinstance(route, dict) else None
    if isinstance(host, str) and host in aliases:
        return "host", aliases[host]
    return UNLABELLED, UNLABELLED


def _cloud_marker_recorded(attempt: str, row: dict[str, Any]) -> bool:
    """cloud-create names the run's branch; cloud-record has no thread and no checkout."""
    marker, observed = row["remote"].get(CLOUD_ENVIRONMENT), row["observed"]
    if not isinstance(marker, dict) or marker.get("branch") != f"claude/{attempt}":  # remote_cloud.branch_of
        return False
    created = started_at(marker, "created")
    if not created or not started_at(row) <= created <= started_at(row, "delivered"):
        return False
    return observed.get("tree") == "" and observed.get("thread") == ""


def _linked_identity_recorded(row: dict[str, Any]) -> bool:
    """attempt-remote-import records the worker's thread and checkout, and for some threads needs a requester."""
    tree, thread = row["observed"].get("tree"), row["observed"].get("thread")
    if CLOUD_ENVIRONMENT in row["remote"] or not (isinstance(tree, str) and tree and isinstance(thread, str)):
        return False
    if not remote_attempt.worker_thread_shape(thread):
        return False
    return not remote_attempt.needs_delegator(thread) or bool(row["remote"].get("requester"))


def _report_accepted(report: Any) -> bool:
    if not isinstance(report, str):
        return False
    try:
        remote_attempt.check_report(report)
    except Fail:
        return False
    return True


def _remote_delivery_recorded(attempt: str, row: dict[str, Any]) -> bool:
    """The proof attempt-remote-import or cloud-record leaves; a created cloud run is not enough."""
    assignment, observed = _remote_assignment(row), row.get("observed")
    if not assignment or assignment["attempt"] != attempt or not isinstance(observed, dict):
        return False
    if any(observed.get(key) != assignment[key] for key in ("scope", "revision", "environment")):
        return False
    head = row["remote"].get("head")
    if not (isinstance(head, str) and remote_attempt.OBJECT_ID.fullmatch(head)):
        return False
    if assignment["environment"] == CLOUD_ENVIRONMENT and head == assignment["revision"]:
        return False  # remote_cloud.pushed refuses it; a linked review may end where it started
    started, delivered = started_at(row), started_at(row, "delivered")
    if not (delivered and started <= delivered <= started_at(assignment, "expires")):
        return False
    closed = started_at(row, "closed")  # both writers deliver to an open row only
    if row.get("closed") is not None and not (closed and delivered <= closed):
        return False
    if not _report_accepted(row.get("report")) or row.get("delivered_thread") != observed.get("thread"):
        return False
    if assignment["environment"] == CLOUD_ENVIRONMENT:
        return _cloud_marker_recorded(attempt, row)
    return _linked_identity_recorded(row)


def _filled(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _checkout_shape(value: Any) -> bool:
    """A checkout as attempt-start and attempt-check record it, judged without reading it."""
    if not isinstance(value, dict) or set(value) != set(CHECKOUT_FIELDS):
        return False
    return all(map(_filled, value.values())) and bool(remote_attempt.OBJECT_ID.fullmatch(value["revision"]))


def _observation_recorded(row: dict[str, Any]) -> bool:
    """attempt-check keeps the expected checkout; an isolated worker's tree is its own, never the starting one."""
    expected, observed = row.get("expected"), row.get("observed")
    if not (_checkout_shape(expected) and _checkout_shape(observed)):
        return False
    if any(observed[key] != expected[key] for key in ("repo", "revision", "scope")):
        return False
    return (observed["tree"] != expected["tree"]) == bool(row.get("isolated"))


def _aware(row: dict[str, Any], field: str) -> datetime | None:
    """A stamp with its zone, as the writers record it, or None."""
    try:
        stamp = datetime.fromisoformat(row.get(field))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo else None


def _local_delivery_recorded(row: dict[str, Any]) -> bool:
    started, delivered = _aware(row, "started"), _aware(row, "delivered")
    if not (_observation_recorded(row) and _filled(row.get("report")) and started and delivered):
        return False
    if delivered < started:
        return False
    if row.get("closed") is None:
        return True
    closed = _aware(row, "closed")
    # An expired attempt still takes its report, after the time it was closed.
    return bool(closed) and (row.get("outcome") == "expired" or delivered <= closed)


def _delivery_recorded(attempt: str, row: dict[str, Any]) -> bool:
    if "remote" in row:
        return _remote_delivery_recorded(attempt, row)
    return _local_delivery_recorded(row)


def _accepted(row: dict[str, Any], delivered: bool) -> bool:
    if row.get("outcome") != "accepted":
        return False
    if "remote" in row:
        return delivered and bool(started_at(row, "closed"))
    started, closed = _aware(row, "started"), _aware(row, "closed")
    if not (started and closed and started <= closed):
        return False
    if any(row.get(field) is not None for field in DELIVERY_FIELDS):
        return delivered  # broken delivery evidence earns nothing
    if row.get("observed") is not None:
        return _observation_recorded(row)
    # attempt-close accepts a local landing whose worktree is gone without a checked-in checkout.
    return row.get("stage") == "land" and _checkout_shape(row.get("expected"))


def placement_report(
    attempts: dict[str, dict[str, Any]], fleet: list[dict[str, Any]], count: int,
) -> dict[str, Any]:
    """Count the newest `count` attempts by placement. The result holds generated aliases and numbers only."""
    aliases = {entry["id"]: _host_alias(entry) for entry in fleet}  # one per host, so hosts never merge
    dated = [(started_at(row), attempt, row) for attempt, row in attempts.items()]
    newest = sorted((item for item in dated if item[0]), key=lambda item: item[:2], reverse=True)[:count]
    groups = {("host", label): dict.fromkeys(PLACEMENT_COUNTS, 0) for label in aliases.values()}
    for key in (("cloud", CLOUD_ENVIRONMENT), (UNLABELLED, UNLABELLED)):
        groups[key] = dict.fromkeys(PLACEMENT_COUNTS, 0)
    for _, attempt, row in newest:
        group = groups[_placement(row, aliases)]
        delivered = _delivery_recorded(attempt, row)
        group["assigned"] += 1
        group["delivered"] += delivered
        group["accepted"] += _accepted(row, delivered)
    return {
        "requested": count,
        "sample": len(newest),
        "undated": sum(not item[0] for item in dated),
        "placements": [dict(kind=kind, label=label, **totals)
                       for (kind, label), totals in groups.items() if totals["assigned"]],
    }


def _placement_count(text: str) -> int:
    if not (text.isdecimal() and 1 <= int(text) <= MAX_PLACEMENTS):
        raise argparse.ArgumentTypeError(f"must be a whole number from 1 to {MAX_PLACEMENTS}")
    return int(text)


def _cmd_placements(args, load) -> int:
    if any(getattr(args, name) for name in ("links_json", "reads_json", "active_json", "os", "arch", "role", "tag")):
        raise Fail("--placements takes only --json", 2)
    try:
        fleet = configured_fleet(read_user_config(Path.home()))
        report = placement_report(load().get("attempts") or {}, fleet, args.placements)
    except Exception:  # any detail may repeat a configured ID, label or path
        raise Fail(PLACEMENTS_UNREADABLE, 2) from None
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
        return 0
    print(f"placements: {report['sample']} of {report['requested']} requested, "
          f"{report['undated']} skipped without a recorded start")
    for row in report["placements"]:
        name = f"host {row['label']}" if row["kind"] == "host" else row["label"]
        print(name, *(f"{key}={row[key]}" for key in PLACEMENT_COUNTS))
    return 0


def _cmd_worker_hosts(args, load) -> int:
    if args.placements is not None:
        return _cmd_placements(args, load)
    rows = _evaluated_from_args(args, load)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    if not rows:
        print("no worker environments configured")
        return 0
    for row in rows:
        free = "ready" if row["cpu_measured"] else "no-reading"  # eligible without a CPU reading is not known ready
        state = free if row["eligible"] else ",".join(row["reasons"])
        print(f"{row['id']} ({row['label']}) slots={row['active']}/{row['cap']} os={row['os'] or '?'} {state}")
    return 0


def _cmd_select_host(args, load) -> int:
    hosts = _evaluated_from_args(args, load)
    choice = select_best_host(hosts)
    if args.cloud_eligible:
        from . import remote_cloud  # remote_cloud imports this module through remote_attempt_ledger
        choice = remote_cloud.offer(choice, hosts, args, load)
    if args.json:
        print(json.dumps(choice, ensure_ascii=False))
    else:
        print(choice["selected"] if choice["target"] == "remote" else choice["target"])
    return 0


def _add_filter_args(parser) -> None:
    parser.add_argument("--links-json", help="path to t3_environment_links JSON output")
    parser.add_argument("--reads-json", help="path to t3_environment_read JSON object or array")
    parser.add_argument("--active-json", help="path to {envId: count} or t3_thread_list JSON output "
                        "(default: the ledger's open attempts)")
    parser.add_argument("--os", help="require target OS (e.g. darwin, linux, windows)")
    parser.add_argument("--arch", help="require target CPU architecture (e.g. arm64, x64)")
    parser.add_argument("--role", help="require worker role support (e.g. implementation, review, test)")
    parser.add_argument("--tag", action="append", help="require capability tag (repeatable, e.g. ios-sim)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")


def register(sub, load) -> None:
    hosts = sub.add_parser("worker-hosts", help="list the worker machines with their held slots and health")
    _add_filter_args(hosts)
    hosts.add_argument("--placements", type=_placement_count, metavar="N", help=PLACEMENTS_HELP)
    hosts.set_defaults(func=lambda args: _cmd_worker_hosts(args, load))

    pick = sub.add_parser("select-worker-host", help="pick the least-loaded worker machine with room: "
                          "a remote environment ID, local or queue")
    _add_filter_args(pick)
    pick.add_argument("--cloud-eligible", choices=("build", "review"),
                      help="state that the work is nonvisual: answer 'cloud' whenever the cloud's limits "
                      "allow it (a build on credits keeps an idle machine)")
    pick.add_argument("--builder", help="for a cloud-eligible review: the provider that built the work")
    pick.set_defaults(func=lambda args: _cmd_select_host(args, load))
