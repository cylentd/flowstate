"""Data side of the Looks page's Status view: GET /__looks/status.

    {"generated", "stale_hours", "alarms": [Alarm], "projects": [{"project", "keys": [Block]}]}
    Alarm: po_observe.prioritize_alarms' row, most urgent first, as {"severity": urgent|warning, "priority",
           "kind", "key", "name", "item_id" | None, "summary", "next_action"}; text is path-free.
    Block: {"key", "name", "slot", "lead": {"state": live|stale|none, "seen_hours", "model": str | None},
            "running": [{"id", "title", "state", "blocker", "stale"}],
            "next_ask": {"id", "title", "waiting", "href"} | None,
            "flags": [str],  # po_observe.flags_for_key's flags, first letter capitalised
            "quiet": bool}   # Lead stale for QUIET_DAYS or more: the page folds it under "Quiet keys"

Read-only, no model call. Every number comes from the code greet and po_observe already run:
the ledger through looks_api.ledger(), Lead liveness from conductor_registry.is_stale, keys and
flags from po_observe (load_keys, work_rows, context_rows, flags_for_key), the ask order from the
page's own queue. The Lead model comes from the current T3 provider thread's last completed turn.
Blockers omit URLs and private path prefixes. When shortening obscures a blocker, retain
its commit hashes and named worktree or report without its directory.
"""
import importlib
import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

import looks_api

LIVE_STATES = ("running", "blocked")  # work in flight; needs-david is the ask line, queued has not started
CLOSED_STATES = ("landed", "dropped")
QUIET_DAYS = 7  # review of #1172: a Lead silent a week is parked work, folded away so live keys lead the view
HOURS_PER_DAY = 24
QUIET_HOURS = QUIET_DAYS * HOURS_PER_DAY
RECENT_LANDINGS_LIMIT = 8  # compact Lead Status landing list without overflowing a phone screen
CONTEXT_WARN_TOKENS = 150_000
CONTEXT_ROTATE_TOKENS = 190_000
_PROVIDER_MAP = {"claudeAgent": "claude", "claude": "claude", "codex": "codex", "antigravity": "antigravity"}
_RUNNING_STATUSES = frozenset(("active", "running", "streaming"))
# File types named in ledger notes. A word ending in one is a file name; js-family names count only with
# a "-", "_", digit or :line in them, so "three.js" the library stays.
_FILE_EXT = r"py|md|ts|tsx|css|scss|html|json|jsonl|ps1|sh|toml|ya?ml|txt|gd|tscn"
_SCRIPT_EXT = r"js|mjs|cjs|jsx"
# A word holding any of these is dropped whole, so no half of a branch name or path is left behind.
_PATH_WORD = re.compile("|".join((
    r"https?://",                                    # a URL
    r"\\", r"^[A-Za-z]:",                            # a Windows path
    r"^[~.]*/", r"/[^/]*\.[A-Za-z]\w*(?::\d+)*$",    # a rooted path or a final segment with an extension
    rf"^\w[\w-]*\.(?:{_FILE_EXT})(?::\d+)*$",         # a file name: TODO.md, run_suites.py, style.css:394
    rf"^(?:[\w-]*[-_\d][\w-]*\.(?:{_SCRIPT_EXT})|\w[\w-]*\.(?:{_SCRIPT_EXT}):\d+)$",  # play-camera.js(:179)
)))
# A commit or digest: 7+ hex with a digit and a letter, so "1000000" stays.
_COMMIT_REF = re.compile(r"(?i:(?<![0-9a-z])(?=[0-9a-f]*\d)(?=[0-9a-f]*[a-f])[0-9a-f]{7,}(?![0-9a-z]))")
_MACHINE_WORD = re.compile("|".join((
    _COMMIT_REF.pattern,
    r"(?<![0-9A-Za-z])\d+(?:-[a-z]+)+\d+(?![0-9A-Za-z])",  # an attempt receipt: 1172-d1, 1172-c-b6
)))
# A branch name: lower-case parts joined by "-", one with a letter, and one mixing letters with digits or
# holding 3+ digits. Two parts count only when both are like that (fix2g-l80); three or more need one
# (spell-direct-939). "gpt-4o", "x86-64", "top-100", "e2e-tests", "2026-11-29" and "plush-valley" stay.
_BRANCH_PART = re.compile(r"[a-z0-9]+")
_HAS_LETTER = re.compile(r"[a-z]")
_MACHINE_PART = re.compile(r"[a-z]\d|\d[a-z]|^\d{3,}$")
_LONG_BRANCH_PARTS = 3  # magic-ok: QA of #1172, spell-direct-939 has 3 parts while gpt-4o and x86-64 have 2
# "line 47" or "lines 40-52" after a removed file name points into that file and goes with it.
_LINE_WORD = frozenset(("line", "lines"))
_LINE_NUMBER = re.compile(r"\d+(?:-\d+)?[.,;:!?)]*")
# A word left pointing at nothing once the machine word after it is gone ("Verification complete at;").
_DANGLING = frozenset(("at", "in", "on", "of", "to", "for", "from", "by", "with", "into", "onto", "per", "over",
                       "under", "the", "a", "an"))
_TRAILING_PUNCT = re.compile(r"[.,;:!?)'\"]+$")
_LEADING_PUNCT = re.compile(r"^[(\"'\[]+")
_DOUBLE_PUNCT = re.compile(r"[,;:]+([.,;:!?])")
_LOOSE_END = re.compile(r"^[,;:.\s]+|[,;:\s]+$")
_ATTACHED_CLAUSE = re.compile(r"""(?<=;)(?=[^\s'")\]])""")
_CLAUSE_END = re.compile(r"[.?!;]['\")\]]*$")
_SENTENCE_END = re.compile(r"[.?!]['\")\]]*$")
_SENTENCE = re.compile(r"(?<=[.?!])\s|(?<=[.?!]['\"])\s")
_OPEN_QUOTE = re.compile(r"""^[(\[]*(?P<quote>['"])""")
_CLOSE_QUOTE = re.compile(r"""(?<=[\w.,;:!?])(?P<quote>['"])[.,;:!?)\]]*$""")
# A name that is a path: a drive letter, a leading slash, or two or more slashes ("Art/UI" stays).
_PATH_NAME = re.compile(r"^[A-Za-z]:|^[/\\]|^[~.]+[/\\]|[/\\].*[/\\]")
# Reserve a single letter before :// for Windows drive paths, which can extend past whitespace.
_REMOTE_LOCATION = re.compile(r"(?:[a-z][\w+.-]+://|[\w.-]+@[\w.-]+:)\S+", re.I)
_BLOCKER_LOCATION = re.compile(r"(?<![\w/\\])(?:[a-z]:[/\\]|[.~]*[/\\](?=\S))", re.I)
# Alarm text only: relative paths (2+ slashes, dotfiles/dot-dirs, known path prefixes, or underscore path segments).
# Ordinary prose keeps words like "typecheck/boundaries/docs/size" or "yes/no", so clean() applies this only when asked.
_PATH_PREFIXES = (
    r"docs|scripts|src|notes|shared|config|configs|etc|var|tmp|home|users|private|secrets|"
    r"captures|worktrees|assets|logs|backups|artifacts|reports|projects|repos|workspaces|"
    r"creds|credentials|certs|usr|srv|opt|mnt|appdata|documents|downloads|desktop|"
    r"lib|bin|pkg|cmd|dist|vendor|node_modules|venv"
)
_BARE_PATH = re.compile(
    rf"^(?:[\w.-]+(?:/[\w.-]+){{2,}}"
    rf"|(?:[\w.-]+/)*\.[A-Za-z_][\w.-]*(?:/[\w.-]+)*"
    rf"|(?:{_PATH_PREFIXES})/[\w.-]+"
    rf"|[\w.-]*_[\w.-]*/[\w.-]+|[\w.-]+/[\w.-]*_[\w.-]*)$",
    re.I,
)
_ANY_SEPARATOR = re.compile(r"[/\\]|^\s*(?:[A-Za-z]:|[~.])")
_PATH_KEY_LABEL = "scope"  # shown in place of an alarm key that is a path
_REDACTED = "\x00"
# Match long digests in revision context without capturing them for display.
_REVISION = r"(?:[0-9a-f]{32,}|([0-9a-f]{7,12}))(?![\w-])"
_REVISION_CONTEXT = re.compile(
    rf"\b(?:commit|revision|integrated|rebased|landed|cherry-picked|round \d+ \([^()\n]*\) on)"
    rf"\s+{_REVISION}(?:\s+(?:over|onto)\s+{_REVISION})?", re.I)
_LONG_HEX = re.compile(r"[0-9a-f]{32,}", re.I)
_WORKTREE_REF = re.compile(r"/worktrees/[^/]+/(t3-[0-9a-f]+(?:-[0-9a-f]+)*)$", re.I)
_REPORT_REF = re.compile(r"/(report[-\w]*\.(?:txt|md))$", re.I)
_LEAD_MODEL = """
    SELECT CASE WHEN json_type(turn.payload_json, '$.model') = 'text'
                THEN NULLIF(json_extract(turn.payload_json, '$.model'), '') END
    FROM orchestration_v2_projection_threads AS thread
    JOIN orchestration_v2_projection_provider_turns AS turn
      ON turn.thread_id = thread.thread_id AND turn.provider_thread_id = thread.active_provider_thread_id
    WHERE thread.thread_id = ? AND turn.status = 'completed'
    ORDER BY turn.started_at DESC, turn.ordinal DESC
    LIMIT 1
"""


def _module(name):
    looks_api.ledger()  # puts the flowstate scripts folder on sys.path
    return importlib.import_module(name)


def po_observe():
    return _module("po_observe")


def observer_sources():
    return _module("flowstate_core.observer_sources")


def registry():
    return _module("flowstate_core.conductor_registry")


def is_branch(core):
    parts = core.split("-")
    if len(parts) < 2 or not all(_BRANCH_PART.fullmatch(p) for p in parts) or not any(_HAS_LETTER.search(p) for p in parts):
        return False
    machine = [bool(_MACHINE_PART.search(p)) for p in parts]
    return any(machine) if len(parts) >= _LONG_BRANCH_PARTS else all(machine)


def word_core(word):
    return _LEADING_PUNCT.sub("", _TRAILING_PUNCT.sub("", word))


def is_machine(word, *, bare_paths=False):
    """True when the word, less its brackets and closing punctuation, is a path, name or ID Owner cannot use."""
    if _REDACTED in word:
        return True
    core = word_core(word)
    if bare_paths and _BARE_PATH.match(core.strip("`")):
        return True
    return bool(core) and (bool(_PATH_WORD.search(core) or _MACHINE_WORD.search(core)) or is_branch(core))


def is_path(word):
    return bool(_PATH_WORD.search(word_core(word)))


def drop_groups(tokens):
    """A bracketed group with a machine word inside goes whole: "(checkout, base)" says nothing on its own.

    tokens: [(raw word, shown text, gap)]. A dropped group becomes one gap showing the punctuation after its ")".
    """
    out, start = [], None
    for raw, text, gap in tokens:
        if start is None and raw.startswith("("):
            start = len(out)
        out.append((raw, text, gap))
        if start is not None and ")" in raw:
            group, start = out[start:], None
            if any(g for _, _, g in group):
                del out[len(out) - len(group):]
                out.append((raw, raw[raw.rindex(")") + 1:], True))
    return out


def gap_text(word):
    """Keep closing punctuation that still belongs to surrounding text."""
    stop = _TRAILING_PUNCT.search(word)
    opener = _OPEN_QUOTE.match(word)
    return "".join(c for c in (stop.group() if stop else "")
                   if c != ")" and not (opener and c == opener["quote"]))


def drop_cut_quote_closers(tokens):
    """Remove a closing quote when its opening quote was on a removed token."""
    opened = {}
    for raw, text, gap in tokens:
        opener = _OPEN_QUOTE.match(raw)
        if opener:
            opened[opener["quote"]] = gap
        closer = _CLOSE_QUOTE.search(raw)
        if closer and opened.pop(closer["quote"], False):
            quote_at = text.rfind(closer["quote"])
            if quote_at >= 0:
                text = text[:quote_at] + text[quote_at + 1:]
        yield raw, text, gap


def drop_line_refs(tokens):
    """ "line 47" right after a removed file name goes with it, keeping the punctuation after the number."""
    out = []
    for raw, text, gap in tokens:
        if (len(out) > 1 and out[-2][2] and out[-1][0].lower() in _LINE_WORD and not out[-1][2]
                and _LINE_NUMBER.fullmatch(raw)):
            out[-1] = (out[-1][0], "", True)
            text, gap = gap_text(raw), True
        out.append((raw, text, gap))
    return out


def drop_lone_words(kept):
    """Drop empty or reduced one-word clauses, keeping a sole one-word clause."""
    clauses, current, quoted = [], [], set()
    for text, gap in kept:
        current.append((text, gap))
        opener = _OPEN_QUOTE.match(text)
        closer = _CLOSE_QUOTE.search(text)
        if opener:
            quoted.add(opener["quote"])
        if closer:
            quoted.discard(closer["quote"])
        if not quoted and _CLAUSE_END.search(text):
            clauses.append(current)
            current = []
    if current:
        clauses.append(current)
    out = []
    for clause in clauses:
        words = sum(1 for text, gap in clause if not gap and any(c.isalnum() for c in text))
        cut = any(gap for _, gap in clause)
        if not cut or words > 1 or (words and len(clauses) == 1):
            out.extend(clause)
        elif out and (end := _SENTENCE_END.search(clause[-1][0])) and not _SENTENCE_END.search(out[-1][0]):
            out.append((end.group()[0], True))
    return out


def join_kept(kept):
    """Words joined by spaces; a removed word's punctuation is glued to the word before it, and only there."""
    pieces = []
    for text, gap in kept:
        if gap and text and pieces:
            pieces[-1] = _DOUBLE_PUNCT.sub(r"\1", pieces[-1] + text)
        elif text:
            pieces.append(text)
    return _LOOSE_END.sub("", " ".join(pieces)).strip()


def clean(text, *, keep_slash=False, bare_paths=False):
    """One line with paths, file names, branch names, attempt IDs, commit hashes and URLs taken out.

    The sentence around a removed word is tidied: a preposition left pointing at it goes, so does a "line 47"
    after it, a one-word clause left behind, and punctuation left with nothing to separate. Text the cleaner
    did not touch keeps its spacing.
    """
    words = str(text or "").split()
    parts = []
    for word in words:
        parts.extend([word] if word_core(word).startswith(("http://", "https://")) else _ATTACHED_CLAUSE.split(word))
    tokens = [(word, gap_text(word), True) if is_machine(word, bare_paths=bare_paths) and not (keep_slash and word == "/")
              else (word, word, False) for word in parts]
    if not any(gap for _, _, gap in tokens):
        return _LOOSE_END.sub("", " ".join(words)).strip()
    kept = []
    for _, text, gap in drop_cut_quote_closers(drop_groups(drop_line_refs(tokens))):
        while gap and kept and not kept[-1][1] and kept[-1][0] in _DANGLING:  # lower case only: "option A" keeps its A
            kept.pop()
        kept.append((text, gap))
    return join_kept(drop_lone_words(kept))


def open_quotes(text):
    words = text.split()
    return sum(1 for w in words if _OPEN_QUOTE.search(w)) - sum(1 for w in words if _CLOSE_QUOTE.search(w))


def first_sentence(text):
    """The first sentence, run on to the end of any quote it opens so a quote is never cut in half."""
    parts = _SENTENCE.split(text.strip())
    taken = parts[:1]
    while parts[len(taken):] and open_quotes(" ".join(taken)) > 0:
        taken.append(parts[len(taken)])
    return " ".join(taken)


def close_cut(name):
    """A title cut inside its brackets ("combat (terrain") ends before the bracket it never closes."""
    return name[:name.rindex("(")].rstrip(" ,;:") if name.count("(") > name.count(")") else name


def blocker_source(item):
    """A blocked item's reason before the cleaner removes machine text."""
    if item.get("state") != "blocked":
        return ""
    note = looks_api.note_text(item.get("note", ""), item.get("title", ""))
    first = next((line for line in note.splitlines() if line.strip()), "")
    return first_sentence(first)


def blocker_reference(word):
    core = word_core(word).replace("\\", "/")
    if core.startswith("//") or any(marker in core for marker in ("://", "@", "?", "#")):
        return None
    ref = _WORKTREE_REF.search(core) or _REPORT_REF.search(core)
    return ref.group(1) if ref else None


def blocker_of(item):
    """Keep cleaned prose and only named references across an ambiguous path boundary."""
    source = blocker_source(item)
    # Give the cleaner a removable sentinel; the URL's contents never enter its output.
    sanitized = _REMOTE_LOCATION.sub(lambda m: _REDACTED + gap_text(m.group()), source)
    location = _BLOCKER_LOCATION.search(sanitized)
    # An unquoted path can contain spaces. Its end cannot be inferred from whitespace.
    prefix = sanitized[:location.start()].rstrip("'\"(").rstrip() if location else sanitized
    if location and prefix.split() and prefix.split()[-1] in _DANGLING | {"via"}:
        prefix = prefix.rpartition(" ")[0]
    prose = clean(_LONG_HEX.sub(_REDACTED, prefix), keep_slash=True)
    if location:
        prose = prose.removesuffix(" via")
    commits = [ref for match in _REVISION_CONTEXT.finditer(prefix) for ref in match.groups()
               if ref and _COMMIT_REF.fullmatch(ref)]
    redacted_source = _LONG_HEX.sub(_REDACTED, source)
    refs = dict.fromkeys(commits + [ref for word in redacted_source.split() if (ref := blocker_reference(word))])
    if refs:
        return " ".join(filter(None, (prose, "(" + ", ".join(refs) + ")")))
    return prose or ("Private location omitted." if location else "")


_LEAD_TELEMETRY = """
    SELECT pt.provider, pt.status, pt.updated_at, pt.payload_json, t.updated_at, t.payload_json
    FROM orchestration_v2_projection_threads AS t
    LEFT JOIN orchestration_v2_projection_provider_threads AS pt
      ON pt.provider_thread_id = t.active_provider_thread_id
    WHERE t.thread_id = ?
    LIMIT 1
"""


def _parse_json_obj(raw):
    if not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _t3_thread_map(conductors):
    threads = {key: next((token.removeprefix("t3:") for token in registry().session_tokens(entry)
                          if token.startswith("t3:")), None) for key, entry in (conductors or {}).items()}
    return {key: thread for key, thread in threads.items() if thread}


def t3_lead_models(conductors):
    """Read completed-turn model metadata for the exact registered threads from the local T3 store."""
    models, _ = t3_lead_state(conductors)
    return models


def t3_lead_state(conductors):
    """Read model, runtime activity, context usage, and last update for registered T3 Lead threads."""
    threads = _t3_thread_map(conductors)
    if not threads:
        return {}, {}
    db = Path.home() / ".t3" / "userdata" / "statev2.sqlite"
    models, telemetry = {}, {}
    try:
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=0)) as connection:
            for key, thread in threads.items():
                turn_row = None
                try:
                    turn_row = connection.execute(_LEAD_MODEL, (thread,)).fetchone()
                except sqlite3.Error:
                    turn_row = None
                if turn_row is not None:
                    models[key] = turn_row[0]
                try:
                    info = connection.execute(_LEAD_TELEMETRY, (thread,)).fetchone()
                except sqlite3.Error:
                    info = None
                if not info:
                    continue
                provider, status, pt_updated, pt_json, t_updated, t_json = info
                pt_obj = _parse_json_obj(pt_json)
                t_obj = _parse_json_obj(t_json)
                ctx = pt_obj.get("contextUsage") if isinstance(pt_obj.get("contextUsage"), dict) else {}
                used = ctx.get("usedTokens")
                max_tok = ctx.get("maxTokens")
                if key not in models:
                    sel = t_obj.get("modelSelection") if isinstance(t_obj.get("modelSelection"), dict) else {}
                    sel_model = sel.get("model")
                    if isinstance(sel_model, str) and sel_model.strip():
                        models[key] = sel_model.strip()
                norm_provider = _PROVIDER_MAP.get(provider, provider.lower() if isinstance(provider, str) else None)
                activity = ("running" if status in _RUNNING_STATUSES else "idle") if isinstance(status, str) and status else None
                telemetry[key] = {
                    "provider": norm_provider,
                    "activity": activity,
                    "context_tokens": used if type(used) is int and used >= 0 else None,
                    "context_max_tokens": max_tok if type(max_tok) is int and max_tok > 0 else None,
                    "warn_tokens": CONTEXT_WARN_TOKENS,
                    "rotate_tokens": CONTEXT_ROTATE_TOKENS,
                    "updated_at": pt_updated or t_updated,
                }
    except sqlite3.Error:
        return {}, {}
    return models, telemetry


def lead_of(key, data, now, models):
    entry = (data.get("conductors") or {}).get(key)
    if not entry:
        return {"state": "none", "seen_hours": None, "model": None}
    seen = looks_api.parse_time(entry.get("seen"))
    hours = round((now - seen).total_seconds() / looks_api.SECONDS_PER_HOUR, looks_api.AGE_DIGITS) if seen else None
    stale = registry().is_stale(entry.get("seen"), now)
    return {"state": "stale" if stale else "live", "seen_hours": hours, "model": models.get(key)}


def is_quiet(lead):
    return lead["state"] == "stale" and lead["seen_hours"] is not None and lead["seen_hours"] >= QUIET_HOURS


def running_of(items, key, now):
    stale_after = po_observe().STALE_HOURS * looks_api.SECONDS_PER_HOUR
    rows = []
    for item in items:
        if item.get("repo") != key or item.get("state") not in LIVE_STATES:
            continue
        updated = looks_api.parse_time(item.get("updated"))
        stale = item["state"] == "running" and updated is not None and (now - updated).total_seconds() > stale_after
        rows.append({"id": item["id"], "title": clean(item.get("title")), "state": item["state"],
                     "blocker": blocker_of(item), "stale": stale})
    return sorted(rows, key=lambda row: LIVE_STATES.index(row["state"]))  # running first, then blocked


def next_ask_of(items, key, now):
    waiting = [i for i in items if i.get("repo") == key and looks_api.is_open(i)]
    if not waiting:
        return None
    first = min(waiting, key=lambda i: looks_api.queue_order(i, looks_api.sort_time(i, "updated"), now))
    return {"id": first["id"], "title": status_decision(first)["question"],
            "waiting": len(waiting), "href": f"#{first['id']}"}


def flags_of(key, work, context, workers):
    """po_observe's own flags for a key, so a flag it adds reaches Status with no change here."""
    flags = (clean(flag) for flag in po_observe().flags_for_key(key, work, context, workers))
    return [flag.capitalize() if flag.isupper() else flag[:1].upper() + flag[1:] for flag in flags if flag]  # IDLE -> Idle


def short_name(text):
    """A key or project that is a folder path ("V:/Comfy/Story_Studio") is named by its last folder."""
    return os.path.basename(os.path.normpath(text)) if _PATH_NAME.search(text) else text


def project_keys(data):
    """{project: (root or None, [keys])} for every project with a registered Lead or an open item."""
    observe = po_observe()
    active = list(dict.fromkeys([*(data.get("conductors") or {}),
                                 *(i["repo"] for i in data["items"] if i.get("state") not in CLOSED_STATES)]))
    projects = {}
    for key in active:
        root = looks_api.repo_root(key, data)
        name = os.path.basename(os.path.normpath(root)) if root else key
        if name not in projects:
            declared = observe.load_keys(Path(root)) if root else None
            projects[name] = (root, list(declared or [key]))
        if key not in projects[name][1]:
            projects[name][1].append(key)
    return projects


def distinguish_path_names(blocks):
    """Qualify a path scope's label when it would otherwise repeat another scope's label."""
    counts = Counter(block["name"].casefold() for block in blocks)
    for block in blocks:
        key, name = block["key"], block["name"]
        if counts[name.casefold()] > 1 and _PATH_NAME.search(key):
            parent = Path(key.replace("\\", "/")).parent.name
            block["name"] = f"{parent}/{name}" if parent else key


def active_workers_of(attempts, key):
    """Count open, undelivered worker attempts scoped to `key`."""
    return len(active_worker_details(attempts, (), key))


def active_worker_details(attempts, items, key):
    """Open, undelivered worker attempts scoped to `key`, with cleaned item titles."""
    titles = {str(item.get("id")): clean(item.get("title")) for item in (items or ()) if item.get("id") is not None}
    rows = []
    for receipt_id, row in (attempts or {}).items():
        if not isinstance(row, dict) or row.get("outcome") != "open" or row.get("delivered"):
            continue
        expected = row.get("expected") if isinstance(row.get("expected"), dict) else {}
        observed = row.get("observed") if isinstance(row.get("observed"), dict) else {}
        if expected.get("scope") != key and observed.get("scope") != key:
            continue
        task = str(row.get("task") or "")
        rows.append({
            "attempt": receipt_id,
            "task": task,
            "title": titles.get(task) or clean(row.get("stage")) or f"Item #{task}" if task else clean(row.get("stage")),
            "stage": row.get("kind") or row.get("stage") or "",
            "model": row.get("model"),
            "started": row.get("started"),
        })
    return sorted(rows, key=lambda r: r.get("started") or "", reverse=True)


def lead_telemetry_of(key, data, telemetry, context):
    """Live Lead runtime activity, context tokens vs 150k/190k threshold, and last update."""
    entry = (data.get("conductors") or {}).get(key) or {}
    base = dict(telemetry.get(key) or {})
    ctx_tokens = base.get("context_tokens")
    if ctx_tokens is None:
        for row in context or ():
            if isinstance(row, dict) and row.get("key") == key and type(row.get("tokens")) is int:
                ctx_tokens = row["tokens"]
                break
    return {
        "provider": base.get("provider"),
        "activity": base.get("activity"),
        "context_tokens": ctx_tokens,
        "context_max_tokens": base.get("context_max_tokens"),
        "warn_tokens": CONTEXT_WARN_TOKENS,
        "rotate_tokens": CONTEXT_ROTATE_TOKENS,
        "updated_at": base.get("updated_at") or entry.get("seen"),
    }


def queued_count_of(items, key):
    return sum(1 for item in items if item.get("repo") == key and item.get("state") == "queued")


def recent_landings_of(items, data, limit=RECENT_LANDINGS_LIMIT):
    """Recent landed items with verified landed_at timestamps, sanitized for display."""
    landed = []
    for item in items:
        if item.get("state") != "landed":
            continue
        stamp = looks_api.parse_time(item.get("landed_at"))
        if stamp is None:
            continue
        key = item.get("repo") or ""
        game = looks_api.game_of(key, data)
        landed.append((stamp, {
            "id": item["id"],
            "key": key,
            "name": short_name(close_cut(game["name"])),
            "title": clean(item.get("title")) or f"Item #{item['id']}",
            "landed_at": item["landed_at"],
        }))
    landed.sort(key=lambda entry: entry[0], reverse=True)
    return [row for _, row in landed[:limit]]


def project_block(name, root, keys, data, now, models, telemetry=None):
    observe = po_observe()
    stamp = now.timestamp()
    leads = {key: lead_of(key, data, now, models) for key in keys}
    all_quiet = bool(leads) and all(is_quiet(lead) for lead in leads.values())
    verdicts = (observer_sources().read_verdicts(Path(root)) if root and not all_quiet else None) or []
    work_keys = list(dict.fromkeys([*keys, name]))
    work = observe.work_rows(data["items"], verdicts, work_keys, name, observe.DEFAULT_HOURS, stamp)
    workers = observe.split(data.get("attempts", {}), stamp - observe.DEFAULT_HOURS * looks_api.SECONDS_PER_HOUR)
    context = []
    if root and not all_quiet:
        transcripts = observer_sources().project_dir(Path(root))
        context = observe.context_rows(transcripts, keys, observe.DEFAULT_HOURS, stamp, limit=None) or []
    blocks = []
    for key in keys:
        game, lead = looks_api.game_of(key, data), leads[key]
        worker_rows = active_worker_details(data.get("attempts"), data["items"], key)
        blocks.append({"key": key, "name": short_name(close_cut(game["name"])), "slot": game["slot"], "lead": lead,
                       "lead_telemetry": lead_telemetry_of(key, data, telemetry or {}, context),
                       "active_workers": len(worker_rows), "workers": worker_rows,
                       "queued_count": queued_count_of(data["items"], key),
                       "running": running_of(data["items"], key, now), "next_ask": next_ask_of(data["items"], key, now),
                       "flags": flags_of(key, work[key], context, workers), "quiet": is_quiet(lead)})
    distinguish_path_names(blocks)
    # On-demand only: po_observe owns every threshold; Status reads them each request and starts no timer.
    alarms = observe.prioritize_alarms(data, work, context, stamp)
    return {"project": short_name(name), "keys": blocks}, alarms


def alarm_of(row, data):
    """One po_observe alarm as plain text for Owner: no path, hash or file name in any text field."""
    key = str(row["key"])
    if _ANY_SEPARATOR.search(key):  # a scope key is never a path or dotfile, so none of it is shown
        shown_key, name = _PATH_KEY_LABEL, _PATH_KEY_LABEL.capitalize()
    else:
        shown_key, name = key, short_name(close_cut(looks_api.game_of(key, data)["name"]))
    return {"severity": row["severity"], "priority": row["priority"], "kind": row["kind"],
            "key": shown_key, "name": name, "item_id": row.get("item_id"),
            "summary": clean(row["summary"], bare_paths=True),
            "next_action": clean(row["next_action"], bare_paths=True)}


def alarms_of(raw, data):
    ordered = sorted(raw, key=lambda row: (row["priority"], str(row["key"]), row.get("item_id") or 0))
    return [alarm_of(row, data) for row in ordered]


def live_first(project):
    return (not any(b["lead"]["state"] == "live" for b in project["keys"]), project["project"])


def status_decision(item):
    summary = _module("flowstate_core.ledger_decision").normalize_status_summary(item.get("status_summary"))
    row = {"id": item["id"], "question": summary.get("question", f"Decision #{item['id']}")}
    impact = [summary[key] for key in ("why", "cost") if key in summary]
    if impact:
        row["impact"] = impact
    return row


def decisions_of(items, now):
    waiting = (item for item in items if looks_api.is_open(item))
    return [status_decision(item) for item in sorted(
        waiting, key=lambda i: looks_api.queue_order(i, looks_api.sort_time(i, "updated"), now),
    )]


def build_status(now=None):
    now = now or datetime.now(timezone.utc)
    data = looks_api.ledger().load()
    models, telemetry = t3_lead_state(data.get("conductors") or {})
    built = [project_block(name, root, keys, data, now, models, telemetry)
             for name, (root, keys) in project_keys(data).items()]
    projects = [block for block, _ in built]
    alarms = alarms_of([row for _, rows in built for row in rows], data)
    return {"generated": looks_api.iso(now), "stale_hours": po_observe().STALE_HOURS,
            "decisions": decisions_of(data["items"], now), "alarms": alarms,
            "recent_landings": recent_landings_of(data["items"], data),
            "projects": sorted(projects, key=live_first)}
