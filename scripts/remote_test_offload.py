"""Opt-in SSH offload of heavy Flowstate land test suites (e.g. to Owner's Mac mini).

Streams a minimal Git bundle (`base..head`) over SSH into a temporary detached worktree on the
remote checkout, verifies the exact `head` SHA, runs `scripts/run_suites.py` (and `testsched/tests`
when impact does not skip it), and cleans up the worktree on exit. Local `land_gate.py` and
`stale_base.py` still run on the initiating machine; no gate is waived.
"""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile

CONFIG_ENV = "LAND_REMOTE_CONFIG"
TOGGLE_ENV = "LAND_REMOTE_TESTS"
HOST_ENV = "LAND_REMOTE_HOST"
REPO_ENV = "LAND_REMOTE_REPO"
PYTHON_ENV = "LAND_REMOTE_PYTHON"
DEFAULT_CONFIG_PATH = Path.home() / ".flowstate" / "remote-tests.json"
DEFAULT_REPO_DIR = "~/Projects/" + "flowstate"
DEFAULT_PYTHON = "python3"
DEFAULT_SSH_OPTIONS = ("-o", "BatchMode=yes", "-o", "ConnectTimeout=10")
TRUTHY_VALUES = frozenset({"1", "true", "yes", "on", "auto"})
FALSY_VALUES = frozenset({"", "0", "false", "no", "off"})
SAFE_HOST = re.compile(r"^[A-Za-z0-9._@:-]+$")
HEX_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
SHORT_SHA_LENGTH = 12
SSH_TRANSPORT_EXIT = 255  # OpenSSH exits 255 on connection/transport errors vs command exit codes.


@dataclass(frozen=True)
class RemoteTarget:
    host: str
    repo_dir: str = DEFAULT_REPO_DIR
    python: str = DEFAULT_PYTHON
    ssh_options: tuple[str, ...] = DEFAULT_SSH_OPTIONS
    fallbacks: tuple["RemoteTarget", ...] = ()


def _load_config(path):
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"remote test config must be a JSON object: {path}")
    return data


def _validate_host(host):
    cleaned = (host or "").strip()
    if not cleaned:
        raise ValueError(
            "remote test offload enabled but no host is configured; "
            f"set --remote-tests <host>, {HOST_ENV}, or {DEFAULT_CONFIG_PATH}"
        )
    if cleaned.startswith("-") or not SAFE_HOST.fullmatch(cleaned):
        raise ValueError(f"invalid remote test host: {cleaned!r}")
    return cleaned


def _validate_sha(value, label):
    if not HEX_SHA.fullmatch(value or ""):
        raise ValueError(f"remote test offload requires a commit SHA for {label}, got {value!r}")
    return value


def _build_single_target(entry, default_repo, default_py, default_opts):
    if isinstance(entry, str):
        return RemoteTarget(host=_validate_host(entry), repo_dir=default_repo, python=default_py, ssh_options=default_opts)
    if not isinstance(entry, dict):
        raise ValueError(f"remote test host entry must be a string or object, got {type(entry).__name__}")
    host = _validate_host(entry.get("host"))
    repo_dir = str(entry.get("repo_dir") or default_repo).strip()
    python = str(entry.get("python") or default_py).strip()
    raw_opts = entry.get("ssh_options")
    opts = tuple(str(item) for item in raw_opts) if isinstance(raw_opts, list) else default_opts
    return RemoteTarget(host=host, repo_dir=repo_dir, python=python, ssh_options=opts)


def resolve_targets(flag=None, env=None, config_path=None):
    """Return a non-empty tuple of RemoteTargets when offload is opted in, else ()."""
    env = os.environ if env is None else env
    raw_toggle = env.get(TOGGLE_ENV, "").strip()
    if flag is None and raw_toggle.lower() in FALSY_VALUES:
        return ()
    path = Path(config_path) if config_path is not None else Path(env.get(CONFIG_ENV) or DEFAULT_CONFIG_PATH)
    cfg = _load_config(path)
    default_repo = (env.get(REPO_ENV) or cfg.get("repo_dir") or DEFAULT_REPO_DIR).strip()
    default_py = (env.get(PYTHON_ENV) or cfg.get("python") or DEFAULT_PYTHON).strip()
    raw_opts = cfg.get("ssh_options")
    default_opts = tuple(str(item) for item in raw_opts) if isinstance(raw_opts, list) else DEFAULT_SSH_OPTIONS
    explicit_host = None
    if isinstance(flag, str) and flag.strip().lower() not in TRUTHY_VALUES:
        explicit_host = flag.strip()
    elif flag is None and raw_toggle.lower() not in TRUTHY_VALUES:
        explicit_host = raw_toggle
    raw_hosts = explicit_host or env.get(HOST_ENV)
    if raw_hosts is not None:
        parts = [part.strip() for part in str(raw_hosts).split(",") if part.strip()] or [""]
        return tuple(_build_single_target(part, default_repo, default_py, default_opts) for part in parts)
    cfg_hosts = cfg.get("hosts")
    if isinstance(cfg_hosts, list) and cfg_hosts:
        return tuple(_build_single_target(item, default_repo, default_py, default_opts) for item in cfg_hosts)
    return (_build_single_target(cfg.get("host"), default_repo, default_py, default_opts),)


def resolve_target(flag=None, env=None, config_path=None):
    """Return primary RemoteTarget (with any pool fallbacks attached) when opted in, else None."""
    targets = resolve_targets(flag=flag, env=env, config_path=config_path)
    if not targets:
        return None
    primary = targets[0]
    if len(targets) == 1:
        return primary
    return RemoteTarget(
        host=primary.host,
        repo_dir=primary.repo_dir,
        python=primary.python,
        ssh_options=primary.ssh_options,
        fallbacks=targets[1:],
    )


def _posix_repo_expr(repo_dir):
    if repo_dir == "~":
        return '"$HOME"'
    if repo_dir.startswith("~/"):
        return '"$HOME/"' + shlex.quote(repo_dir.removeprefix("~/"))
    return shlex.quote(repo_dir)


def remote_script(target, base, head, *, full=False):
    """Build a POSIX bash script that verifies `head` from stdin bundle and runs the land suites."""
    base = _validate_sha(base, "base")
    head = _validate_sha(head, "head")
    repo_expr = _posix_repo_expr(target.repo_dir)
    py = shlex.quote(target.python)
    suite_cmd = f"{py} scripts/run_suites.py --full" if full else f"{py} scripts/run_suites.py --base {shlex.quote(base)}"
    testsched_step = (
        "" if full else
        f"\nif ! {py} scripts/impact.py --base {shlex.quote(base)} --skips testsched; then\n"
        f"  {py} -m pytest testsched/tests -q -rs -p no:cacheprovider\n"
        "fi"
    )
    return (
        "set -euo pipefail\n"
        f"repo={repo_expr}\n"
        'tmp=$(mktemp -d "${TMPDIR:-/tmp}/flowstate-remote-test.XXXXXX")\n'
        'wt="$tmp/worktree"\n'
        'cleanup() { git -C "$repo" worktree remove --force "$wt" >/dev/null 2>&1 || true; '
        'git -C "$repo" worktree prune >/dev/null 2>&1 || true; rm -rf "$tmp"; }\n'
        "trap cleanup EXIT\n"
        'cat > "$tmp/changes.bundle"\n'
        f'git -C "$repo" cat-file -e {base}^{{commit}} 2>/dev/null || git -C "$repo" fetch --quiet origin\n'
        'git -C "$repo" fetch --quiet "$tmp/changes.bundle" HEAD\n'
        'fetched=$(git -C "$repo" rev-parse FETCH_HEAD)\n'
        f'if [ "$fetched" != {shlex.quote(head)} ]; then echo "fetch mismatch: $fetched" >&2; exit 2; fi\n'
        'git -C "$repo" worktree add --detach --quiet "$wt" "$fetched"\n'
        'actual=$(git -C "$wt" rev-parse HEAD)\n'
        f'if [ "$actual" != {shlex.quote(head)} ]; then echo "head mismatch: $actual" >&2; exit 2; fi\n'
        'cd "$wt"\n'
        f"{suite_cmd}"
        f"{testsched_step}\n"
    )


def create_bundle(repo, base, head, bundle_path, runner=subprocess.run):
    """Create a minimal Git bundle covering `base..HEAD` after verifying `HEAD == head`."""
    _validate_sha(base, "base")
    _validate_sha(head, "head")
    rev = runner(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True)
    if rev.returncode != 0:
        raise RuntimeError(f"git rev-parse HEAD failed: {rev.stderr.strip() or rev.returncode}")
    actual_head = rev.stdout.strip()
    if actual_head != head:
        raise RuntimeError(f"HEAD mismatch before bundle create: expected {head}, got {actual_head}")
    result = runner(
        ["git", "-C", str(repo), "bundle", "create", str(bundle_path), "HEAD", f"^{base}"],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"git bundle create failed: {result.stderr.strip() or result.returncode}")
    return bundle_path


def run_remote_suites(repo, target, base, head, *, full=False, runner=subprocess.run):
    """Stream `base..head` to `target` (failing over across `target.fallbacks` on SSH transport error)."""
    candidates = tuple(target) if isinstance(target, (list, tuple)) else (target, *target.fallbacks)
    with tempfile.TemporaryDirectory(prefix="flowstate-bundle-") as scratch:
        bundle = create_bundle(repo, base, head, Path(scratch) / "changes.bundle", runner=runner)
        payload = bundle.read_bytes()
    last_code = SSH_TRANSPORT_EXIT
    for idx, candidate in enumerate(candidates):
        script = remote_script(candidate, base, head, full=full)
        command = ["ssh", *candidate.ssh_options, candidate.host, f"bash -c {shlex.quote(script)}"]
        print(
            f"remote-tests: offloading suites for {head[:SHORT_SHA_LENGTH]} to {candidate.host} ({candidate.repo_dir})",
            flush=True,
        )
        done = runner(command, input=payload)
        last_code = done.returncode
        if last_code != SSH_TRANSPORT_EXIT:
            return last_code
        if idx + 1 < len(candidates):
            print(f"remote-tests: SSH unreachable on {candidate.host}, failing over to next host", flush=True)
    return last_code
