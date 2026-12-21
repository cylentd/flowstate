"""Multi-system remote T3 worker fleet configuration, health checks, and least-loaded selection."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .conductor_registry import Fail
from .constants import DEFAULT_WORKER_ENVIRONMENT_CAP
from .store import read_user_config

ACTIVE_THREAD_STATES = frozenset({"running", "waiting", "working", "queued"})
HEALTHY_PRESSURE = "none"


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
        "order": index,
    }


def configured_fleet(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Return normalized remote worker hosts from `worker_environments` and legacy scalar keys."""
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
            if norm["id"] not in seen:
                entries.append(norm)
                seen.add(norm["id"])
    legacy_id = str(config.get("worker_environment_id") or "").strip()
    if legacy_id and legacy_id not in seen:
        entries.append(_normalize_entry({"id": legacy_id, "cap": legacy_cap}, len(entries), legacy_cap))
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


def _parse_reads(payload: Any) -> dict[str, dict[str, Any]]:
    if payload is None:
        return {}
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


def _parse_active_counts(payload: Any) -> dict[str, int]:
    if payload is None:
        return {}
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
        env_id = str(row.get("environmentId") or "").strip()
        status = str(row.get("status") or "").strip().lower()
        if env_id and status in ACTIVE_THREAD_STATES:
            counts[env_id] = counts.get(env_id, 0) + 1
    return counts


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
    reads: dict[str, dict[str, Any]],
    active_counts: dict[str, int],
    filters: dict[str, Any],
) -> dict[str, Any]:
    env_id = entry["id"]
    link = links.get(env_id) if links is not None else None
    read = reads.get(env_id) or {}
    platform = read.get("platform") if isinstance(read.get("platform"), dict) else {}
    machine = read.get("machine") if isinstance(read.get("machine"), dict) else {}
    host_os = entry["os"] or str(platform.get("os") or "").strip().lower()
    host_arch = entry["arch"] or str(platform.get("arch") or "").strip().lower()
    label = entry["label"] if entry["label"] != env_id else str(read.get("label") or (link or {}).get("label") or env_id)
    active = active_counts.get(env_id, 0)
    reachable = True if links is None else (link is not None and str(link.get("status") or "").lower() == "reachable")
    pressure_ok = _pressure_healthy(machine)
    cpu_pct = float(machine.get("cpuUsedPercent") or 0.0)
    mem_gb = float(machine.get("memoryAvailableGb") or 0.0)
    reasons = _rejection_reasons(entry, host_os, host_arch, active, reachable, pressure_ok, filters)
    return {
        "id": env_id,
        "label": label,
        "os": host_os,
        "arch": host_arch,
        "cap": entry["cap"],
        "active": active,
        "utilization": round(active / entry["cap"], 4),
        "cpu_used_percent": cpu_pct,
        "memory_available_gb": mem_gb,
        "reachable": reachable,
        "pressure_ok": pressure_ok,
        "eligible": not reasons,
        "reasons": reasons,
        "priority": entry["priority"],
        "order": entry["order"],
    }


def _rejection_reasons(
    entry: dict[str, Any],
    host_os: str,
    host_arch: str,
    active: int,
    reachable: bool,
    pressure_ok: bool,
    filters: dict[str, Any],
) -> list[str]:
    reasons: list[str] = []
    if not entry["enabled"]:
        reasons.append("disabled")
    if not reachable:
        reasons.append("unreachable")
    if not pressure_ok:
        reasons.append("pressure")
    if active >= entry["cap"]:
        reasons.append("at-cap")
    req_os = filters.get("os")
    if req_os and host_os != req_os:
        reasons.append(f"os!={req_os}")
    req_arch = filters.get("arch")
    if req_arch and host_arch != req_arch:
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
    req_os: str | None = None,
    req_arch: str | None = None,
    req_role: str | None = None,
    req_tags: list[str] | None = None,
) -> list[dict[str, Any]]:
    config = read_user_config(home or Path.home())
    entries = configured_fleet(config)
    links = _parse_links(links_payload)
    reads = _parse_reads(reads_payload)
    active = _parse_active_counts(active_payload)
    filters = {
        "os": (req_os or "").strip().lower() or None,
        "arch": (req_arch or "").strip().lower() or None,
        "role": (req_role or "").strip().lower() or None,
        "tags": _clean_list(req_tags or []),
    }
    return [_evaluate_host(entry, links, reads, active, filters) for entry in entries]


def select_best_host(evaluated: list[dict[str, Any]]) -> dict[str, Any]:
    eligible = [host for host in evaluated if host["eligible"]]
    if not eligible:
        reason = "no-worker-environments" if not evaluated else "no-eligible-remote-host"
        return {"target": "local", "selected": None, "label": "local", "reason": reason}
    winner = min(
        eligible,
        key=lambda h: (h["priority"], h["utilization"], h["cpu_used_percent"], -h["memory_available_gb"], h["order"]),
    )
    return {
        "target": "remote",
        "selected": winner["id"],
        "label": winner["label"],
        "active": winner["active"],
        "cap": winner["cap"],
        "reason": "least-loaded",
    }


def _evaluated_from_args(args) -> list[dict[str, Any]]:
    return evaluate_fleet(
        links_payload=_read_json_arg(getattr(args, "links_json", None)),
        reads_payload=_read_json_arg(getattr(args, "reads_json", None)),
        active_payload=_read_json_arg(getattr(args, "active_json", None)),
        req_os=getattr(args, "os", None),
        req_arch=getattr(args, "arch", None),
        req_role=getattr(args, "role", None),
        req_tags=getattr(args, "tag", None),
    )


def _cmd_worker_hosts(args) -> int:
    rows = _evaluated_from_args(args)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False))
        return 0
    if not rows:
        print("no remote worker environments configured")
        return 0
    for row in rows:
        state = "ready" if row["eligible"] else ",".join(row["reasons"])
        print(f"{row['id']} ({row['label']}) slots={row['active']}/{row['cap']} os={row['os'] or '?'} {state}")
    return 0


def _cmd_select_host(args) -> int:
    choice = select_best_host(_evaluated_from_args(args))
    if args.json:
        print(json.dumps(choice, ensure_ascii=False))
    else:
        print(choice["selected"] or "local")
    return 0


def _add_filter_args(parser) -> None:
    parser.add_argument("--links-json", help="path to t3_environment_links JSON output")
    parser.add_argument("--reads-json", help="path to t3_environment_read JSON object or array")
    parser.add_argument("--active-json", help="path to {envId: count} or t3_thread_list JSON output")
    parser.add_argument("--os", help="require target OS (e.g. darwin, linux, windows)")
    parser.add_argument("--arch", help="require target CPU architecture (e.g. arm64, x64)")
    parser.add_argument("--role", help="require worker role support (e.g. implementation, review, test)")
    parser.add_argument("--tag", action="append", help="require capability tag (repeatable, e.g. ios-sim)")
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")


def register(sub) -> None:
    hosts = sub.add_parser("worker-hosts", help="list configured remote worker hosts and live slot availability")
    _add_filter_args(hosts)
    hosts.set_defaults(func=_cmd_worker_hosts)

    pick = sub.add_parser("select-worker-host", help="pick the least-loaded eligible remote worker host or local")
    _add_filter_args(pick)
    pick.set_defaults(func=_cmd_select_host)
