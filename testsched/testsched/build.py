"""The build cache (SPEC 10): `ensure` copies a build's outputs on a hit, else builds and puts.

The key is the build command, the git blobs of the source dirs (index hashes for clean files, content hashes for
modified and untracked ones, declared outputs left out) and the content of each external path. A put runs the
build under the input recorder (trace.py) in a child python; a read outside the declared inputs, a process or
socket the recorder cannot follow, or a build that is not a python script refuses the put and logs why
(SPEC 1.3: any doubt is a miss). Env vars the build read are stored with the entry and must match on a hit.

Layout: <LOADGATE_HOME>/tests/build/<repo id>/<key>/<env hash>/{meta.json, out/<output path>}
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Optional, Tuple

from loadgate import state

from . import keys, repoconf, trace

VERSION = 1
CODE_ROOT = os.path.normcase(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) + os.sep
REFUSING_FLAGS = ("subprocess", "socket", "opaque")
DEFAULT_CAP_GB = 10


class BuildFailed(RuntimeError):
    """The build command exited nonzero."""


@dataclass(frozen=True)
class BuildSpec:
    argv: Tuple[str, ...]
    sources: Tuple[str, ...]
    outputs: Tuple[str, ...]
    external: Tuple[str, ...] = ()

    @classmethod
    def from_conf(cls, conf, sources, outputs, external=()):
        if conf.build is None:
            raise repoconf.ConfigError("build", "no build command in .testsched.json")
        return cls(tuple(conf.build.argv), tuple(sources), tuple(outputs), tuple(external))


# ---- paths and the cache layout ----

def cache_dir(repo):
    return state.home() / "tests" / "build" / state.repo_id(repo)


def entries(repo):
    base = cache_dir(repo)
    if not base.is_dir():
        return []
    return [v for k in base.iterdir() if k.is_dir() for v in k.iterdir() if (v / "meta.json").is_file()]


def entry_size(path):
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())


def _norm(path):
    return os.path.normcase(os.path.abspath(str(path)))


def _within(path, base):
    return path == base or path.startswith(base.rstrip(os.sep) + os.sep)


def _is_output(path, outputs):
    return any(path == o or path.startswith(o.rstrip("/") + "/") for o in outputs)


# ---- the key ----

def _git_z(repo, *args):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True)
    return [p for p in out.stdout.decode("utf-8", "surrogateescape").split("\0") if p]


def source_hashes(repo, spec):
    """{repo-relative path: blob hash} for every file the sources hold, outputs excluded."""
    dirs = list(spec.sources)
    if not dirs:
        return {}
    files = {}
    for rec in _git_z(repo, "ls-files", "-s", "-z", "--", *dirs):
        meta, path = rec.split("\t", 1)
        files[path] = meta.split()[1]
    changed = _git_z(repo, "ls-files", "-m", "-d", "-o", "--exclude-standard", "-z", "--", *dirs)
    for path in changed:
        full = os.path.join(str(repo), *path.split("/"))
        digest = keys.blob_hash(full)
        if digest == keys.ABSENT:
            files.pop(path, None)
        else:
            files[path] = digest
    return {p: h for p, h in files.items() if not _is_output(p, spec.outputs)}


def external_hashes(spec):
    return {_norm(p): keys.tree_hash(_norm(p)) for p in spec.external}


def entry_key(spec, sources, external):
    body = {"v": VERSION, "argv": list(spec.argv), "sources": sources, "external": external,
            "outputs": list(spec.outputs), "python": sys.version}
    return hashlib.sha1(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _env_hash(env):
    return hashlib.sha1(json.dumps(env, sort_keys=True).encode()).hexdigest()[:16]


def _lookup(environ, name):
    return keys._env_lookup(environ, name)


# ---- get ----

def _find(repo, key, environ):
    """The newest stored variant of `key` whose recorded env vars match `environ`."""
    base = cache_dir(repo) / key
    if not base.is_dir():
        return None
    for variant in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        meta = state.read_json(variant / "meta.json")
        if meta and meta.get("version") == VERSION and all(
                _lookup(environ, n) == v for n, v in meta.get("env", {}).items()):
            return variant, meta
    return None


def _remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def _copy(src, dst):
    _remove(dst)
    os.makedirs(os.path.dirname(dst) or ".", exist_ok=True)
    if os.path.isdir(src):
        shutil.copytree(src, dst)
    else:
        shutil.copy2(src, dst)


def _restore(repo, spec, variant, meta):
    for out in spec.outputs:
        target = os.path.join(str(repo), *out.split("/"))
        if out in meta["present"]:
            _copy(str(variant / "out" / out), target)
        else:
            _remove(target)
    os.utime(variant / "meta.json")


def get(repo, spec, key=None, environ=None):
    """Copy the outputs of a matching entry into `repo`. True on a hit."""
    environ = os.environ if environ is None else environ
    key = key or entry_key(spec, source_hashes(repo, spec), external_hashes(spec))
    found = _find(repo, key, environ)
    if found is None:
        state.event("build-miss", repo=str(repo), key=key)
        return False
    _restore(repo, spec, *found)
    state.event("build-hit", repo=str(repo), key=key)
    return True


# ---- put: build under the recorder ----

def _is_python(argv):
    exe = os.path.basename(argv[0]).lower()
    return exe.startswith("python") or exe in ("py", "py.exe")


def _recordable(argv):
    return len(argv) > 1 and _is_python(argv) and not argv[1].startswith("-")


def _run(repo, argv, snap_path):
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (CODE_ROOT.rstrip(os.sep), env.get("PYTHONPATH")) if p)
    if _recordable(argv):
        cmd = [sys.executable, "-m", "testsched.build", "--record", str(snap_path), str(repo), "--", *argv[1:]]
    else:
        cmd = [sys.executable if _is_python(argv) else argv[0], *argv[1:]]
    done = subprocess.run(cmd, cwd=str(repo), env=env, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode != 0:
        raise BuildFailed(f"build exit {done.returncode}: {(done.stderr or done.stdout)[-400:].strip()}")


def undeclared(repo, spec, snap, sources):
    """What the build read that the key does not cover: repo-relative paths, then `flag:` and `missing:` notes."""
    repo_n = _norm(repo)
    listed = {_norm(os.path.join(str(repo), *p.split("/"))) for p in sources}
    src_dirs = [_norm(os.path.join(str(repo), d)) for d in spec.sources]
    ext = [_norm(p) for p in spec.external]
    bad = []
    for path, digest in snap["files"].items():
        if _within(path, CODE_ROOT) or path in listed or any(_within(path, e) for e in ext):
            continue
        if digest == keys.ABSENT and any(_within(path, d) for d in src_dirs):
            continue
        bad.append(keys.rel(path, repo_n))
    for path in (*snap["dirs"], *snap["pydirs"]):
        if _within(path, CODE_ROOT) or any(_within(path, d) for d in (*src_dirs, *ext)):
            continue
        bad.append(keys.rel(path, repo_n))
    bad += [f"flag:{f}" for f in snap["flags"] if f in REFUSING_FLAGS]
    bad += [f"missing:{m}" for m in snap["missing_events"]]
    return sorted(set(bad))


def _store(repo, spec, key, snap):
    present = [o for o in spec.outputs if os.path.exists(os.path.join(str(repo), *o.split("/")))]
    env = {n: v for n, v in snap["env"].items()}
    final = cache_dir(repo) / key / _env_hash(env)
    tmp = cache_dir(repo) / f".tmp-{os.getpid()}-{key[:8]}"
    _remove(tmp)
    for out in present:
        _copy(os.path.join(str(repo), *out.split("/")), str(tmp / "out" / out))
    state.atomic_write(tmp / "meta.json", {"version": VERSION, "key": key, "present": present, "env": env,
                                           "created": time.time()})
    _remove(final)
    os.makedirs(final.parent, exist_ok=True)
    os.replace(tmp, final)


def put(repo, spec, key=None):
    """Run the build under the recorder and store its outputs. Returns the reasons the put was refused,
    [] when stored. A build that exits nonzero raises BuildFailed and stores nothing."""
    sources = source_hashes(repo, spec)
    key = key or entry_key(spec, sources, external_hashes(spec))
    snap_path = state.home() / f"build-{os.getpid()}.snap.json"
    _remove(snap_path)
    try:
        _run(repo, spec.argv, snap_path)
        snap = state.read_json(snap_path)
    finally:
        _remove(snap_path)
    problems = ["unrecorded: build is not a python script"] if not _recordable(spec.argv) else \
        (undeclared(repo, spec, snap, sources) if snap else ["unrecorded: the recorder wrote no snapshot"])
    if problems:
        state.event("build-refused", repo=str(repo), key=key, problems=problems)
        return problems
    _store(repo, spec, key, snap)
    prune(repo)
    return []


def ensure(repo, spec, environ=None):
    """"hit" when the outputs were copied from the cache, else "built" (stored unless the put was refused)."""
    key = entry_key(spec, source_hashes(repo, spec), external_hashes(spec))
    if get(repo, spec, key, environ):
        return "hit"
    put(repo, spec, key)
    return "built"


# ---- the cap ----

def cap_bytes():
    cfg = state.read_json(state.home() / "config.json") or {}
    return int(float(cfg.get("build_cap_gb", DEFAULT_CAP_GB)) * 1024 ** 3)


def prune(repo, cap=None):
    """Remove the least recently used entries until the repo's cache fits `cap` bytes. Returns how many went."""
    cap = cap_bytes() if cap is None else cap
    found = sorted(entries(repo), key=lambda p: (p / "meta.json").stat().st_mtime)
    total = sum(entry_size(p) for p in found)
    removed = 0
    while found and total > cap:
        oldest = found.pop(0)
        total -= entry_size(oldest)
        shutil.rmtree(oldest)
        removed += 1
    return removed


# ---- the recorder wrapper: `python -m testsched.build --record SNAP ROOT -- script args...` ----

def _record_main(argv):
    import runpy
    snap_path, root, script = argv[1], argv[2], argv[4]
    rec = trace.Recorder(root)
    rec.install()
    code = 0
    sys.argv = list(argv[4:])
    sys.path[0] = os.path.dirname(os.path.abspath(script))
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    except BaseException:
        import traceback
        traceback.print_exc()
        code = 1
    rec.scan_modules()
    rec.stop()
    state.atomic_write(snap_path, rec.snapshot())
    return code


def _main(argv: Optional[list] = None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) >= 5 and argv[0] == "--record" and argv[3] == "--":
        return _record_main(argv)
    print("usage: python -m testsched.build --record SNAP ROOT -- script [args]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_main())
