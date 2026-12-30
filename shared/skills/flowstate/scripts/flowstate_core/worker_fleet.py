"""The pool of worker machines: configuration, live health, held slots, and least-loaded selection."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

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
PLACEMENTS_HELP = (
    f"instead of live health, count where the newest N attempts (1 to {MAX_PLACEMENTS}, by recorded start) were "
    "placed, from the live ledger; archived attempts are not read. assigned: recorded, not proof of a start. "
    "delivered: a recorded delivery. accepted: closed as accepted with a verified checkout, so a local one need "
    "not be delivered. unlabelled: no recorded or configured host. Takes only --json")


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


def _placement(row: dict[str, Any], labels: dict[str, str]) -> tuple[str, str]:
    """(kind, label) from the remote assignment, else the verified dispatch host. No evidence is not local."""
    if row.get("remote"):
        host = row["remote"]["assignment"]["environment"]
    else:
        host = (row.get(ROUTE_FIELD) or {}).get("host")
    if host == CLOUD_ENVIRONMENT:
        return "cloud", CLOUD_ENVIRONMENT
    return ("host", labels[host]) if host in labels else (UNLABELLED, UNLABELLED)


def _delivery_recorded(row: dict[str, Any]) -> bool:
    """What attempt-deliver, attempt-remote-import or cloud-record write; a created cloud run is not enough."""
    observed = row.get("observed")
    if not (observed and row.get("report") and started_at(row, "delivered")):
        return False
    remote = row.get("remote")
    if not remote:
        return True
    environment = remote["assignment"]["environment"]
    if environment == CLOUD_ENVIRONMENT and not remote.get(CLOUD_ENVIRONMENT):
        return False
    return bool(remote.get("head")) and observed.get("environment") == environment


def _accepted(row: dict[str, Any], delivered: bool) -> bool:
    if row.get("outcome") != "accepted" or not started_at(row, "closed"):
        return False
    if row.get("remote"):
        return delivered
    # attempt-close accepts a local landing whose worktree is gone without a checked-in checkout.
    return bool(row.get("observed")) or row.get("stage") == "land"


def placement_report(
    attempts: dict[str, dict[str, Any]], fleet: list[dict[str, Any]], count: int,
) -> dict[str, Any]:
    """Count the newest `count` attempts by placement. The result holds configured labels and numbers only."""
    # A label that defaulted to the environment ID is replaced, so that no ID is printed.
    labels = {entry["id"]: entry["label"] if entry["label"] != entry["id"] else f"unnamed-host-{entry['order'] + 1}"
              for entry in fleet}
    dated = [(started_at(row), attempt, row) for attempt, row in attempts.items()]
    newest = sorted((item for item in dated if item[0]), key=lambda item: item[:2], reverse=True)[:count]
    groups = {("host", label): dict.fromkeys(PLACEMENT_COUNTS, 0) for label in labels.values()}
    for key in (("cloud", CLOUD_ENVIRONMENT), (UNLABELLED, UNLABELLED)):
        groups[key] = dict.fromkeys(PLACEMENT_COUNTS, 0)
    for _, _, row in newest:
        group = groups[_placement(row, labels)]
        delivered = _delivery_recorded(row)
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
    fleet = configured_fleet(read_user_config(Path.home()))
    report = placement_report(load().get("attempts") or {}, fleet, args.placements)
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
