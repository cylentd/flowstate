"""Data side of http://127.0.0.1:8000/flowstate/: one page where Owner answers every Lead's
"needs your decision" item. devserver.py hands every /__looks/* request to handle().

    GET  /__looks/api       {"generated", "open": [Item], "answered": [Item]}
    GET  /__looks/img       ?id=<item>&n=<index>: one capture of an open or answered item
    GET  /__looks/snapshot  the dashboard's ledger view: numbers, statuses, repo names; looks_snapshot.py
    GET  /__looks/live      the dashboard's live checks, under the same no-free-text rule; looks_snapshot.py
    GET  /__looks/usage     recorded hourly token counts and attempt receipt outliers
    POST /__looks/answer  {"answers": [{"id", "text"}, ...]} (or one {"id", "text"}), header X-Looks: 1
                          -> {"results": [...], "woken": [repo]}; each repo with a 200 gets a T3 wake

The ledger uses the Flowstate store resolved by scripts/conductor-ledger.py;
this module reads it through that script's own load() and answers
through its own cmd_answer(), so the lock and first-answer-wins rule are the ledger's, not a copy.
Stdlib only. devserver.ps1 copies this file next to devserver.py in ~/.agents/devserver/.
"""
import argparse
import contextlib
import glob
import importlib.util
import io
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from looks_text import (  # noqa: F401  (re-exported for callers and tests)
    DEFAULT_PRIORITY, STALE_DAYS, capture_entry, capture_label, capture_viewport, is_stale, keep_within_cap, labels_of,
    NOTE_LEAD_LINES, note_parts, note_points, note_text, options_of, parse_options, priority_of, question_text, queue_order,
    store_rel, visible_note_points)

HOME_DIR = os.path.expanduser("~")
LEDGER_NAME = "conductor-ledger.py"
SCOPE_CONFIGS = ("flowstate.json", "conductor-scopes.json")
CODE_SCRIPTS = os.path.join(".agent-config-code", "scripts")  # the detached job copy at origin/main
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp")
CAPTURE_CAP = 24                 # images per item; the page is a phone-sized review, not a gallery
ANSWERED_WINDOW = timedelta(hours=24)
BODY_CAP = 8192                  # bytes; an answer is a sentence, so a larger body is a mistake or an attack
DRAIN_CAP = 65536                # bytes read and dropped on a 413 so the client sees the reply, not a reset
GUARD_HEADER = "X-Looks"         # a custom header forces a CORS preflight, which devserver never answers
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
TAILNET_SUFFIX = "." + "ts.net"       # tailscale serve proxies the devserver to Owner's phone under this domain
SECONDS_PER_HOUR = 3600
AGE_DIGITS = 1
VIA = "page"
STATUS_OK, STATUS_BAD, STATUS_FORBIDDEN, STATUS_NOT_FOUND = 200, 400, 403, 404
STATUS_CONFLICT, STATUS_TOO_LARGE, STATUS_SERVER_ERROR, STATUS_REDIRECT = 409, 413, 500, 300  # last: first non-2xx
EXIT_ALREADY_ANSWERED = 3        # conductor-ledger.py answer: first answer wins
BATCH_CAP = 20                   # answers per Send; 20 entries still fit BODY_CAP at about 400 bytes each
WAKE_URL_PREFIX = "https://relay.t3.codes/"  # the T3 relay; a wake file holds a token, so nothing else is called
WAKE_TIMEOUT_S = 5               # a slow relay must not hold the page's Send
WAKE_AGENT = "looks-page/1"      # Cloudflare before the relay refuses urllib's default agent (error 1010, 2026-11-19)

CAPTURE_STORE = (".agent-land", "captures")  # screenshots leave git (Owner, 2026-11-20): <store>/<project>/<repo path>
_UI_PATH = re.compile(r"docs/testing/ui/[\w./-]+")
_T3_WORKTREE = re.compile(r"\bt3-[0-9a-f]{8}\b")  # T3 names a worker's worktree t3-<8 hex>
_URL = re.compile(r"https?://[^\s<>\"')\]]+")
LINK_CAP = 4                     # buttons per card; more is a list to read, not a decision to make
DEVSERVER_PORT = 8000            # the shared devserver; its links work through any host that proxies it
_answer_lock = threading.Lock()  # redirect_stdout is process-wide, so one answer at a time
_ledger_module = {}


def ledger():
    """The ledger script as a module, found beside this file or in the job copy."""
    if "mod" not in _ledger_module:
        here = os.path.join(os.path.dirname(os.path.abspath(__file__)), LEDGER_NAME)
        path = here if os.path.isfile(here) else os.path.join(HOME_DIR, CODE_SCRIPTS, LEDGER_NAME)
        spec = importlib.util.spec_from_file_location("conductor_ledger", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _ledger_module["mod"] = mod
    return _ledger_module["mod"]


# --- pure helpers --------------------------------------------------------------------------------


def parse_time(text):
    try:
        stamp = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def scope_roots(key):
    """Repo folders whose active scope config declares `key`."""
    found = []
    for base in ("Projects", "Github"):
        roots = {
            os.path.dirname(path)
            for name in SCOPE_CONFIGS
            for path in glob.glob(os.path.join(HOME_DIR, base, "*", name))
        }
        for root in sorted(roots):
            if key in read_scopes(root):
                found.append(root)
    return found


def repo_root(repo, data):
    path = (data.get("conductors", {}).get(repo) or {}).get("path")
    candidates = [path] if path else []
    candidates += [os.path.join(HOME_DIR, base, repo) for base in ("Projects", "Github")]
    candidates += scope_roots(repo)
    return next((c for c in candidates if c and os.path.isdir(c)), None)


def project_of(repo, data):
    """The project a ledger key belongs to: its repo folder's name (a scope key maps to its repo)."""
    root = repo_root(repo, data)
    return os.path.basename(os.path.normpath(root)) if root else repo


def read_scopes(root):
    """Scopes in file order, from flowstate.json or the legacy config if not declared there."""
    for name in SCOPE_CONFIGS:
        try:
            with open(os.path.join(root, name), encoding="utf-8") as handle:
                config = json.load(handle)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return {}
        if not isinstance(config, dict):
            return {}
        if "scopes" in config:
            scopes = config["scopes"]
            return scopes if isinstance(scopes, dict) else {}
    return {}


def game_of(repo, data):
    """{"key", "name", "slot"}: which game inside a project an item belongs to.

    slot 0 is the repo's own conductor; a scope gets 1, 2, ... in the active config's scope order,
    so a newly declared game gets the next colour with no page change. The name is the scope's
    `title` up to its first comma ("Loft Rumble, the arena brawler" -> "Loft Rumble").
    """
    root = repo_root(repo, data)
    scopes = read_scopes(root) if root else {}
    if repo in scopes:
        entry = scopes[repo] if isinstance(scopes[repo], dict) else {}
        name = str(entry.get("title") or "").split(",")[0].strip() or repo.replace("-", " ").title()
        return {"key": repo, "name": name, "slot": list(scopes).index(repo) + 1}
    return {"key": repo, "name": repo.replace("-", " ").title(), "slot": 0}


def image_files(path):
    if os.path.isdir(path):
        names = sorted(n for n in os.listdir(path) if n.lower().endswith(IMAGE_EXT))
        return [os.path.join(path, n) for n in names if os.path.isfile(os.path.join(path, n))]
    return [path] if path.lower().endswith(IMAGE_EXT) and os.path.isfile(path) else []


def item_text(item):
    """Every free-text field a conductor may have named a path or worktree in."""
    return "\n".join(item.get(k, "") or "" for k in ("question", "note", "title"))


def candidate_roots(item, data):
    """Where an item's captures live: its worktree first, then the repo folder, then the capture store.

    A worker writes captures in its worktree (a T3 one named in the note, `t3-<hex>`, or
    `.claude/worktrees/<branch>`); they are never committed, so once it is removed only the store has them.
    """
    root = repo_root(item["repo"], data)
    text = item_text(item)
    roots = []
    for wt in _T3_WORKTREE.findall(text):
        roots += sorted(glob.glob(os.path.join(HOME_DIR, ".t3", "worktrees", "*", wt)))
    if root and item.get("branch"):
        roots.append(os.path.join(root, ".claude", "worktrees", item["branch"]))
    if root:
        roots.append(root)
    roots.append(store_root(item, data))
    return [r for r in roots if os.path.isdir(r)]


def store_root(item, data):
    return os.path.join(HOME_DIR, *CAPTURE_STORE, project_of(item["repo"], data))


def in_store(path, item, data):
    """The store copy of a capture path whose worktree is gone; the path itself while it exists."""
    if os.path.exists(path):
        return path
    parts = store_rel(path, repo_root(item["repo"], data))
    return os.path.join(store_root(item, data), *parts) if parts else path


def capture_paths(item, data):
    """Declared captures, else docs/testing/ui/<name> paths named in the note or title."""
    declared = item.get("captures")
    if not declared:
        found = [m.group(0).rstrip(".,/") for m in _UI_PATH.finditer(item_text(item))]
        found = [p for p in found if ".." not in p.split("/")]
        roots = candidate_roots(item, data)
        declared = []
        for p in found:
            hit = next((os.path.normpath(os.path.join(r, p)) for r in roots
                        if os.path.exists(os.path.join(r, p))), None)
            if hit:
                declared.append(hit)
    files = []
    for path in declared:
        files += [f for f in image_files(in_store(path, item, data)) if f not in files]
    return keep_within_cap(files, CAPTURE_CAP)


def link_of(url):
    """{"url", "label", "local_only"} for one URL in an item's text.

    A devserver URL (127.0.0.1:8000) becomes a root-relative path, so it opens through whatever
    host serves the page, the tailscale name on Owner's phone included. Another localhost port
    (a Vite dev server) only works on this PC, so it is flagged.
    """
    url = url.rstrip(".,;:")
    if "\\" in url:
        return None
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:  # a bad port or bracket: not a link, and never a reason to fail the page
        return None
    if parts.path.startswith("//"):  # would turn into a protocol-relative link to another host
        return None
    local = (parts.hostname or "") in LOCAL_HOSTS
    if local and port == DEVSERVER_PORT:
        url = urllib.parse.urlunsplit(("", "", parts.path or "/", parts.query, parts.fragment))
    segments = [s for s in parts.path.split("/") if s]
    label = segments[0] if segments else (parts.hostname or url)
    return {"url": url, "label": label, "local_only": local and port != DEVSERVER_PORT}


def links_of(question, points):
    """Up to LINK_CAP distinct links from the question and visible note points."""
    seen, out = set(), []
    text = "\n".join([question, *(point["text"] for point in points)])
    for raw in _URL.findall(text):
        link = link_of(raw)
        if link and link["url"] not in seen:
            seen.add(link["url"])
            out.append(link)
    out = out[:LINK_CAP]
    labels = [l["label"] for l in out]
    for link in out:
        if labels.count(link["label"]) > 1:  # same mount twice: say what differs
            link["label"] = f"{link['label']} {distinguisher(link['url'])}".strip()
    return out


def distinguisher(url):
    """What tells two links on one mount apart: the query, else the last path segment."""
    parts = urllib.parse.urlsplit(url)
    if parts.query:
        return parts.query.split("&")[0].replace("=", " ")
    tail = [s for s in parts.path.split("/") if s][1:]
    return os.path.splitext(tail[-1])[0] if tail else ""


def build_age(item, now):
    """Hours since the item's last update; 0 when it has none."""
    updated = parse_time(item.get("updated"))
    return (now - updated).total_seconds() / SECONDS_PER_HOUR if updated else 0


def build_item(item, data, now):
    age = build_age(item, now)
    files = capture_paths(item, data)
    labels = labels_of(item.get("capture_labels"), lambda path: in_store(path, item, data))
    question = item.get("question") or item.get("title", "")
    note = note_text(item.get("note", ""), item.get("title", ""))
    lead, rest = note_parts(note)
    points = visible_note_points(item.get("note"))
    return {
        "id": item["id"], "repo": item["repo"], "project": project_of(item["repo"], data),
        "game": game_of(item["repo"], data), "title": item.get("title", ""), "question": question,
        "options": options_of(item, question), "question_text": question_text(question, item.get("title", "")),
        "links": links_of(item.get("question") or "", points), "note": item.get("note", ""), "note_text": note,
        "note_lead": lead, "note_rest": rest,
        "lead_points": points,
        "priority": priority_of(item), "goal": str(item.get("goal") or ""),
        "updated": item.get("updated", ""), "stale": is_stale(age),
        "age_hours": round(age, AGE_DIGITS), "answer": item.get("answer", ""),
        "answered_via": item.get("answered_via", ""), "answered_at": item.get("answered_at", ""),
        "captures": [capture_entry(f"/__looks/img?id={item['id']}&n={n}", f, labels) for n, f in enumerate(files)],
    }


def is_open(item):
    return item.get("state") == "needs-david" and not item.get("answer")


def is_recently_answered(item, now):
    answered = parse_time(item.get("answered_at")) if item.get("answer") else None
    return answered is not None and now - answered <= ANSWERED_WINDOW


def sort_time(item, key):
    return parse_time(item.get(key)) or datetime.min.replace(tzinfo=timezone.utc)


def build_payload(now=None):
    now = now or datetime.now(timezone.utc)
    data = ledger().load()
    opened = sorted((i for i in data["items"] if is_open(i)), key=lambda i: queue_order(i, sort_time(i, "updated"), now))
    done = sorted((i for i in data["items"] if is_recently_answered(i, now)),
                  key=lambda i: sort_time(i, "answered_at"), reverse=True)
    return {"generated": iso(now), "open": [build_item(i, data, now) for i in opened],
            "answered": [build_item(i, data, now) for i in done]}


def image_for(item_id, index, now=None):
    """The file behind /__looks/img, or None. Only an open or answered item's own captures."""
    now = now or datetime.now(timezone.utc)
    data = ledger().load()
    item = next((i for i in data["items"] if i["id"] == item_id), None)
    if item is None or not (is_open(item) or is_recently_answered(item, now)):
        return None
    files = capture_paths(item, data)
    return files[index] if 0 <= index < len(files) else None


def answer(item_id, text):
    """Record a page answer. Returns (status, body) for the handler."""
    if type(item_id) is not int or not isinstance(text, str) or not text.strip():
        return STATUS_BAD, {"ok": False, "error": "need an integer id and non-empty text"}
    led = ledger()
    args = argparse.Namespace(id=item_id, text=text, via=VIA, env={})  # The page is the user, not the thread that started it.
    with _answer_lock, contextlib.redirect_stdout(io.StringIO()):
        try:
            code = led.cmd_answer(args) or 0
        except led.Fail as err:
            return STATUS_BAD, {"ok": False, "error": str(err)}
        except Exception as err:  # a lock timeout or disk error still owes the page a reply
            return STATUS_SERVER_ERROR, {"ok": False, "error": f"could not record the answer: {err}"}
    if code == EXIT_ALREADY_ANSWERED:
        earlier = next(i for i in led.load()["items"] if i["id"] == item_id)
        return STATUS_CONFLICT, {"ok": False, "answer": earlier.get("answer", "")}
    return STATUS_OK, {"ok": True}


def wake_post(url, payload):
    """POST the wake body; the HTTP status. Tests replace this, so none touches the network."""
    request = urllib.request.Request(url, json.dumps(payload).encode(),
                                     {"Content-Type": "application/json", "User-Agent": WAKE_AGENT})
    with urllib.request.urlopen(request, timeout=WAKE_TIMEOUT_S) as reply:
        return reply.status


def wake_store(repo):
    """The store holding `repo`'s wake file, or None. Store "repo" keeps one store per repository, so
    it is asked from inside the named repo; the server's own working folder says nothing about it."""
    ledger()  # puts flowstate_core on sys.path
    from flowstate_core.store import shared_store_dir
    shared = shared_store_dir()
    root = shared is None and repo_root(repo, {})
    if not root:
        return shared
    cli = os.path.join(os.path.dirname(os.path.dirname(sys.modules["flowstate_core.store"].__file__)), "flowstate.py")
    result = subprocess.run([sys.executable, "-X", "utf8", cli, "store-path"], cwd=root, capture_output=True,
                            encoding="utf-8", timeout=WAKE_TIMEOUT_S,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return Path(result.stdout.strip()) if result.returncode == 0 and result.stdout.strip() else None


def wake_url(repo, *, thread=None):
    """Return the relay URL when valid and bound to the requested thread, if supplied."""
    if not re.fullmatch(r"\w[\w.-]*", repo):  # no leading dot: never ..
        return None
    store = wake_store(repo)
    path = store and store / "wake" / f"{repo}.url"
    if not path or not path.is_file():
        return None
    if thread is not None:
        try:
            bound = path.with_suffix(".thread").read_text(encoding="utf-8").strip()
        except (FileNotFoundError, UnicodeError):
            return None
        if bound != thread:
            return None
    with open(path, encoding="utf-8") as handle:
        url = handle.readline().strip()
    if not url.startswith(WAKE_URL_PREFIX):
        print(f"looks: wake url for {repo} is not on {WAKE_URL_PREFIX}, skipped", file=sys.stderr)
        return None
    return url


def wake(repo, count):
    """Wake the current T3 Lead, and report whether the transport acknowledged the wake."""
    try:  # best effort: the answer is already recorded, so an unreadable file or bad reply only logs
        led = ledger()
        data = led.load()
        scope = led.canon(data, repo)
        recipient = led.answer_notify.live_lead(data, scope)
        if not recipient or not recipient.startswith("t3:"):
            return False
        thread = recipient.removeprefix("t3:")
        url = wake_url(scope, thread=thread)
        if not url:
            status, detail = led.answer_notify.send_handoff(
                thread, f"Flowstate page answers arrived for {scope}. Check the ledger for unacted answers.")
            if status != "sent":
                print(f"looks: wake {scope} unavailable ({status}): {detail}", file=sys.stderr)
            return status == "sent"
        status = wake_post(url, {"repo": scope, "count": count})
    except Exception as err:  # an HTTPError carries the relay's status in .code
        print(f"looks: wake {repo} failed: {getattr(err, 'code', type(err).__name__)}", file=sys.stderr)
        return False
    if STATUS_OK <= status < STATUS_REDIRECT:
        return True
    print(f"looks: wake {repo} got status {status}", file=sys.stderr)
    return False


def answer_batch(entries):
    """Answer each entry on its own, then wake each repo that took one: results, woken, and
    `single` (the first entry's own answer() reply, for the old one-answer body)."""
    repos = {i["id"]: i["repo"] for i in ledger().load()["items"]}
    results, taken, replies = [], {}, []
    for entry in entries:
        code, body = answer(entry.get("id"), entry.get("text"))
        replies.append((code, body))
        row = {"id": entry.get("id"), "status": code}
        if code != STATUS_OK:
            row["error"] = body.get("error") or "already answered"
        elif entry["id"] in repos:
            taken[repos[entry["id"]]] = 1 + taken.get(repos[entry["id"]], 0)
        results.append(row)
    return {"results": results, "single": replies[0],
            "woken": [repo for repo, count in taken.items() if wake(repo, count)]}


# --- HTTP ----------------------------------------------------------------------------------------


def send(handler, code, body, ctype):
    handler.send_response(code)
    handler.send_header("Content-Type", ctype)
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    if handler.command != "HEAD":
        handler.wfile.write(body)


def send_json(handler, code, payload):
    send(handler, code, json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json")


def serve_image(handler, query):
    params = urllib.parse.parse_qs(query)
    try:
        item_id, index = (int(params[k][0]) for k in ("id", "n"))
    except (KeyError, ValueError):
        handler.send_error(STATUS_NOT_FOUND)
        return
    path = image_for(item_id, index)
    if path is None:
        handler.send_error(STATUS_NOT_FOUND)
        return
    with open(path, "rb") as handle:
        send(handler, STATUS_OK, handle.read(), mimetypes.guess_type(path)[0] or "application/octet-stream")


def read_body(handler):
    """The request body, or None after replying 400 or 413."""
    try:
        length = int(handler.headers.get("Content-Length", ""))
    except ValueError:
        send_json(handler, STATUS_BAD, {"ok": False, "error": "Content-Length required"})
        return None
    if length > BODY_CAP:
        handler.rfile.read(min(length, DRAIN_CAP))
        send_json(handler, STATUS_TOO_LARGE, {"ok": False, "error": f"body over {BODY_CAP} bytes"})
        return None
    return handler.rfile.read(length)


def parse_answers(body):
    """(entries, single), or (None, False) when the body's shape is wrong."""
    if not isinstance(body, dict):
        return None, False
    if "answers" not in body and "id" in body:
        return [body], True
    entries = body.get("answers")
    if not isinstance(entries, list) or not 1 <= len(entries) <= BATCH_CAP:
        return None, False
    well_formed = all(isinstance(e, dict) and type(e.get("id")) is int and isinstance(e.get("text"), str)
                      for e in entries)  # the old single body skips this: answer() gives it its own 400
    return (entries, False) if well_formed else (None, False)


def post_answer(handler):
    if handler.headers.get(GUARD_HEADER) != "1":
        send_json(handler, STATUS_FORBIDDEN, {"ok": False, "error": f"{GUARD_HEADER}: 1 required"})
        return
    raw = read_body(handler)
    if raw is None:
        return
    try:
        entries, single = parse_answers(json.loads(raw))
    except ValueError:
        entries, single = None, False
    if entries is None:  # not JSON, wrong shape, empty, or over BATCH_CAP
        send_json(handler, STATUS_BAD, {"ok": False, "error": "body must be JSON with answers, or id and text"})
        return
    out = answer_batch(entries)
    if single:  # the old one-answer body keeps its old reply exactly
        send_json(handler, *out["single"])
    else:
        send_json(handler, STATUS_OK, {"results": out["results"], "woken": out["woken"]})


def trusted_origin(host, origin):
    """Host must be this machine or its tailnet name; an Origin, when sent, must match Host.

    Blocks DNS rebinding (a foreign name pointed at 127.0.0.1 keeps its own Host header) and a
    page on another origin posting through the tailscale proxy.
    """
    h = (host or "").lower()
    if h.startswith("["):            # [::1]:8000
        name = h[1:].split("]")[0]
    else:                            # 127.0.0.1:8000, or a bare host
        name = h.rsplit(":", 1)[0] if h.count(":") == 1 else h
    if name not in LOCAL_HOSTS and not name.endswith(TAILNET_SUFFIX):
        return False
    if not origin:
        return True
    return urllib.parse.urlsplit(origin).netloc.lower() == (host or "").lower()


def handle(handler, method):
    """Serve one /__looks/* request. devserver.py calls this once it sees the prefix."""
    if not trusted_origin(handler.headers.get("Host"), handler.headers.get("Origin")):
        send_json(handler, STATUS_FORBIDDEN, {"ok": False, "error": "untrusted host or origin"})
        return
    parts = urllib.parse.urlsplit(handler.path)
    route = parts.path.rstrip("/")
    if method == "GET" and route == "/__looks/api":
        send_json(handler, STATUS_OK, build_payload())
    elif method == "GET" and route == "/__looks/snapshot":
        import looks_snapshot
        send_json(handler, STATUS_OK, looks_snapshot.build_snapshot())
    elif method == "GET" and route == "/__looks/live":
        import looks_snapshot
        sources = (os.environ.get("FLOWSTATE_DIR"), os.environ.get("AGENT_CONDUCTOR_DIR"),
                   os.environ.get("AGENT_LAND_HOME"))
        send_json(handler, STATUS_OK, looks_snapshot.cached(("live", *sources), looks_snapshot.build_live))
    elif method == "GET" and route == "/__looks/usage":
        import looks_usage
        attempts = ledger().load().get("attempts") or {}
        send_json(handler, STATUS_OK, looks_usage.build_usage(Path(HOME_DIR), attempts, looks_usage.utc_now()))
    elif method == "GET" and route == "/__looks/img":
        serve_image(handler, parts.query)
    elif method == "POST" and route == "/__looks/answer":
        post_answer(handler)
    else:
        handler.send_error(STATUS_NOT_FOUND)
