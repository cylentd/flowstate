"""Pure text helpers for the look page: option parsing and the question and note a card shows under its title."""
import os
import re

# Lookarounds, not consumed spaces: a stray mark like `round 5. ` must not eat the space the next `a)` needs.
_OPTION = re.compile(r"(?<!\S)([a-z]|\d{1,2})[.)](?=\s)", re.IGNORECASE)
_URL = re.compile(r"https?://[^\s<>\"')\]]+")
# A sentence ends at . ? or ! followed by space, or at a line break. A dot inside a URL or `5.5` has no space after it.
_SENTENCE_END = re.compile(r"(?<=[.?!])\s+|\n+")
_WORD = re.compile(r"[a-z0-9]+")
MIN_WORD_LEN = 3         # shorter words (a, s, of, in) carry no meaning, so they never count as a repeat
REPEAT_SHARE = 0.6       # 0.6 of a sentence's words in the title; the real giant-entrance restatement scored 0.94, its real ask 0.33


_ROUND_WORD = re.compile(r"\b(?:round|r)(\d+)\b", re.IGNORECASE)


def capture_label(name):
    """A file name as a caption: `oak-close-r4.png` -> `Oak close round 4`."""
    stem = name.rsplit(".", 1)[0] if "." in name else name
    text = _ROUND_WORD.sub(r"round \1", re.sub(r"[-_]+", " ", stem)).strip()
    return text[:1].upper() + text[1:]


_NAME_TOKEN = re.compile(r"[-_.]+")
DESKTOP_MIN_PX = 1000    # a width token of 1000 or more is a desktop capture (1500x920 is the UI gate's desktop)
DESKTOP_WORDS = {"desktop", "wide"}   # phone, mobile and 300-999 need no rule: phone is the default


def capture_viewport(name):
    """`desktop`, `landscape` or `phone` from a capture's file name; unknown is phone, so it stays visible.
    Tokens split on - _ . ; when they conflict, desktop wins over landscape, landscape over phone."""
    tokens = [t.lower() for t in _NAME_TOKEN.split(name or "") if t]
    numbers = [int(t) for t in tokens if t.isdigit()]
    if DESKTOP_WORDS.intersection(tokens) or any(n >= DESKTOP_MIN_PX for n in numbers):
        return "desktop"
    if "landscape" in tokens:
        return "landscape"
    return "phone"


def _norm(path):
    return os.path.normcase(os.path.normpath(path))


def labels_of(stored, relocate):
    """{normalised path: label} for each labelled capture, under its own path and under relocate(path),
    the capture-store copy once its worktree is gone."""
    out = {}
    for path, label in (stored.items() if isinstance(stored, dict) else []):
        for key in (path, relocate(path)):
            out[_norm(key)] = str(label)
    return out


def label_for(path, labels):
    """A file's own label; for a file in a labelled folder, the folder's label and the file's caption
    (`a · Oak close`), so the images in one folder stay apart; None when neither is labelled."""
    norm = _norm(path)
    folder = labels.get(os.path.dirname(norm))
    own = labels.get(norm)
    return own or (f"{folder} · {capture_label(os.path.basename(path))}" if folder else None)


def capture_entry(url, path, labels):
    """One capture as the page gets it: its ledger label when it has one, else a caption from its file name."""
    name = os.path.basename(path)
    label = label_for(path, labels)
    return {"name": name, "label": label or capture_label(name), "labelled": label is not None,
            "viewport": capture_viewport(name), "url": url}


STALE_DAYS = 3           # an open item untouched this long gets a stale flag (Owner, 2026-11-21, ledger #555)
HOURS_PER_DAY = 24


def is_stale(age_hours):
    return age_hours > STALE_DAYS * HOURS_PER_DAY


def keep_within_cap(names, cap):
    """At most `cap` of `names` in their order, dropping desktop captures (last first) before anything else."""
    extra = len(names) - cap
    if extra <= 0:
        return list(names)
    desktop = [n for n, name in enumerate(names) if capture_viewport(os.path.basename(name)) == "desktop"]
    drop = set(desktop[-extra:] if extra < len(desktop) else desktop)
    return [name for n, name in enumerate(names) if n not in drop][:cap]


def _option_run(question):
    """The marks that form one run in sequence: letters from `a`, else numbers from `1`; [] when under two.
    The latest start that still makes a run wins, so a stray `a)` earlier in the text stays text."""
    marks = list(_OPTION.finditer(question or ""))
    for first, step in (("a", lambda k: chr(ord(k) + 1)), ("1", lambda k: str(int(k) + 1))):
        starts = [n for n, mark in enumerate(marks) if mark.group(1).lower() == first]
        for start in reversed(starts):
            run, want = [], first
            for mark in marks[start:]:
                if mark.group(1).lower() == want:
                    run.append(mark)
                    want = step(want)
            if len(run) >= 2:
                return run
    return []


def parse_options(question):
    """`a) warm b) cool` (also `a. `, `1) `) to [{"key", "text"}]; [] when fewer than two."""
    marks = _option_run(question)
    if not marks:
        return []
    options = []
    for n, mark in enumerate(marks):
        end = marks[n + 1].start() if n + 1 < len(marks) else len(question)
        options.append({"key": mark.group(1).lower(), "text": question[mark.end():end].strip()})
    return options


DEFAULT_PRIORITY = 2     # the middle of conductor-ledger.py's PRIORITIES (1 first, 3 last)


def option_of(stored):
    """A stored option with every decision field present, so an older or partial one still renders."""
    option = {"key": str(stored.get("key")), "text": str(stored.get("text") or ""),
              "effect": str(stored.get("effect") or ""), "cost": str(stored.get("cost") or ""),
              "recommended": stored.get("recommended") is True, "why": str(stored.get("why") or "")}
    if stored.get("play"):
        option["play"] = str(stored["play"])
    return option


def options_of(item, question):
    """The item's structured options when it has them, else the a) b) run parsed out of its question."""
    stored = item.get("options")
    if isinstance(stored, list) and stored:
        return [option_of(o) for o in stored if isinstance(o, dict) and o.get("key") not in (None, "")]
    return parse_options(question)


def priority_of(item):
    priority = item.get("priority")
    return priority if type(priority) is int else DEFAULT_PRIORITY


SECONDS_PER_HOUR = 3600


def queue_order(item, updated, now=None):
    """Priority first (1 leads), then fresh before stale (an item nobody touched in STALE_DAYS is not being worked on,
    Owner 2026-11-21), then items with a goal grouped by it, then oldest `updated` first."""
    goal = str(item.get("goal") or "")
    stale = now is not None and is_stale((now - updated).total_seconds() / SECONDS_PER_HOUR)
    return (priority_of(item), stale, goal == "", goal, updated)


def _words(text):
    return [w for w in _WORD.findall(_URL.sub(" ", text).lower()) if len(w) >= MIN_WORD_LEN]


def _repeats(sentence, title_words):
    words = _words(sentence)
    if not words or sentence.rstrip().endswith("?"):  # a question is the ask itself, never a restatement
        return False
    return sum(1 for w in words if w in title_words) / len(words) >= REPEAT_SHARE


def _drop_repeats(text, title, keep_last):
    """`text` without its leading sentences that mostly repeat `title`; keep_last keeps the final sentence."""
    title_words = set(_words(title or ""))
    starts = [0] + [m.end() for m in _SENTENCE_END.finditer(text)]
    ends = starts[1:] + [len(text)]
    limit = len(starts) - 1 if keep_last else len(starts)
    first = 0
    while first < limit and _repeats(text[starts[first]:ends[first]], title_words):
        first += 1
    return text[starts[first]:].strip() if first < len(starts) else ""


def question_text(question, title=""):
    """The question without its parsed `a) ... b) ...` run (the page shows those as buttons) and without
    leading sentences that restate the title; "" when nothing else is left."""
    question = question or ""
    marks = _option_run(question)
    if marks:
        question = question[:marks[0].start()].strip()
    return _drop_repeats(question, title, keep_last=False)


def note_text(note, title):
    """The note without a first line equal to the title, then without leading sentences that restate it."""
    note = (note or "").strip()  # a trailing newline must not count as an empty last sentence
    lines = note.split("\n")
    if lines[0].strip() and lines[0].strip() == (title or "").strip():
        return _drop_repeats("\n".join(lines[1:]).strip(), title, keep_last=True)
    return _drop_repeats(note, title, keep_last=True)


NOTE_LEAD_LINES = 2      # Split point for the note_lead and note_rest payload fields.


def note_parts(note):
    """(lead, rest): the first NOTE_LEAD_LINES lines of the note, else of its sentences when it is one line."""
    note = (note or "").strip()
    lines = [line for line in note.split("\n") if line.strip()]
    if len(lines) < 2:
        lines = [s for s in _SENTENCE_END.split(note) if s.strip()]
    lead, rest = lines[:NOTE_LEAD_LINES], lines[NOTE_LEAD_LINES:]
    joiner = "\n" if "\n" in note else " "
    return joiner.join(lead), joiner.join(rest)


# A note line's leading word that becomes a coloured tag on the page (Owner, 2026-11-21, ledger #572).
NOTE_TAGS = {"why": "why", "evidence": "evidence", "test": "evidence", "data": "evidence", "sim": "evidence",
             "risk": "risk", "cost": "cost"}
_POINT = re.compile(r"^(?:[-*•]\s+)?(?:([a-z]+):\s+)?(.*)$", re.IGNORECASE | re.DOTALL)


def note_points(note, *, split_sentences=True):
    """The note as [{"tag", "text"}]: a point per line, else per sentence; a known leading `Tag:` is the tag."""
    note = (note or "").strip()
    lines = [line.strip() for line in note.split("\n") if line.strip()]
    if split_sentences and len(lines) < 2:
        lines = [s.strip() for s in _SENTENCE_END.split(note) if s.strip()]
    points = []
    for line in lines:
        word, text = _POINT.match(line).groups()
        tag = NOTE_TAGS.get((word or "").lower(), "")
        points.append({"tag": tag, "text": text if tag else line.lstrip("-*• ")})
    return points


def visible_note_points(note):
    """The first Why and Cost lines, in that order."""
    first = {}
    for point in note_points(note, split_sentences=False):
        first.setdefault(point["tag"], point)
    return [first[tag] for tag in ("why", "cost") if tag in first]


# What the page may never record (flowstate-page.md, "Answered on the page"): a land yes or a reapproval token.
# A line is offered only for explicit intent; anything else that might need typed words says so without one.
_REAPPROVE = re.compile(r"\breapprove [0-9a-f]{12}\b")  # freeze_approvals.py: TOKEN_LEN hex characters
_LAND_WORD = re.compile(r"\b(?:merge|land)\b", re.IGNORECASE)
_LAND_ASK = re.compile(r"\s*(?:(?:should|shall|can|may)\s+(?:i|we)\s+|(?:ok|okay|ready)\s+to\s+)?(?:merge|land)\b",
                       re.IGNORECASE)
_LAND_OPTION = re.compile(r"\s*(?:merge|land)\b", re.IGNORECASE)
_RELEASE_ASK = re.compile(r"\s*release\b", re.IGNORECASE)  # "release notes" mid-sentence is not an ask to release
_EITHER = re.compile(r"\bor\b|:", re.IGNORECASE)          # a bare yes to "merge or rebase?" picks neither
_QUALIFIED = re.compile(r"\b(?:but|after|later|unless|until|not|wait|hold)\b", re.IGNORECASE)
_DECLINED = re.compile(r"\s*(?:no\b|not\b|never\b|reject|decline|cancel|stop\b|hold|wait|later\b|defer|keep|close|"
                       r"discard|abandon|drop|do not|don't|redo)", re.IGNORECASE)
_AGREED = re.compile(r"\s*(?:yes|approved?|ok|okay|go ahead|do it)\s*[.!]?\s*$", re.IGNORECASE)
_PICKED = re.compile(r"\s*([\w-]+)\s*:\s*(.*)$", re.DOTALL)
RECORDED_RELEASE = "prod-release"  # owner_relay accepts this decision's plain approval from the page
ORCHESTRATOR_PLACE = "the Orchestrator thread"


def _approving(words):
    return bool((_LAND_OPTION.match(words) or _REAPPROVE.search(words)) and not _QUALIFIED.search(words))


def _verdict(answer, options):
    """(verdict, picked words): "open", "declined", "agreed" or "unclear"."""
    if not answer:
        return "open", ""
    picked = _PICKED.match(answer)
    key = picked.group(1).lower() if picked else ""
    if key != "approve" and key not in {o["key"].lower() for o in options}:
        key = ""
    words = picked.group(2) if key else answer
    if key == "reject" or _DECLINED.match(words):
        return "declined", words
    agreed = _AGREED.match(words) or _approving(words) or (key == "approve" and not _QUALIFIED.search(words))
    return ("agreed" if agreed else "unclear"), words


def next_step(item, orchestrator):
    """{"line", "where"} when this ask may still need words typed in a thread, else None. `line` is "" when
    the intent, the target or the thread is not certain. `orchestrator` is a verified live thread or None.
    Advice only: nothing here records or grants an approval."""
    question = str(item.get("question") or item.get("title") or "")
    options = options_of(item, question)
    asked = "\n".join([question, *(o["text"] for o in options)])
    tokens = set(_REAPPROVE.findall(asked))
    sentences = _SENTENCE_END.split(question)
    if not tokens and ((item.get("decision") or {}).get("kind") == RECORDED_RELEASE or not (
            _LAND_WORD.search(asked) or any(_RELEASE_ASK.match(s) for s in sentences))):
        return None
    verdict, words = _verdict(str(item.get("answer") or ""), options)
    if verdict == "declined":
        return None
    where = f"{ORCHESTRATOR_PLACE} ({orchestrator})" if orchestrator else ORCHESTRATOR_PLACE
    line = ""
    if orchestrator and verdict != "unclear":
        if len(tokens) == 1:
            line = tokens.pop()
        elif not tokens and item.get("branch") and _means_landing(sentences, options, verdict, words):
            line = f"Yes: land #{item['id']} on branch {item['branch']}"
    return {"line": line, "where": where}


def _means_landing(sentences, options, verdict, words):
    if any(s.rstrip().endswith("?") and _LAND_ASK.match(s) and not _EITHER.search(s) for s in sentences):
        return True
    if verdict == "open":
        return any(_approving(o["text"]) for o in options)
    return _approving(words)


_WORKTREE_REL = re.compile(r"/(?:\.t3/worktrees/[^/]+/[^/]+|\.claude/worktrees/[^/]+)/(.+)$", re.IGNORECASE)


def store_rel(path, repo_root):
    """The repo-relative parts of a capture path, for the capture store; None when it has none or is unsafe.

    The part after a T3 or .claude worktree folder, else after the repo root. Checked on the raw
    path, before any normalising, so `..`, a drive (`D:`) or an empty part can never steer the
    result outside the store.
    """
    raw = str(path).replace("\\", "/")
    match = _WORKTREE_REL.search(raw)
    rel = match.group(1) if match else None
    if rel is None and repo_root:
        prefix = str(repo_root).replace("\\", "/").rstrip("/") + "/"
        rel = raw[len(prefix):] if raw.lower().startswith(prefix.lower()) else None
    parts = rel.split("/") if rel else []
    if not parts or any(p in ("", ".", "..") or ":" in p for p in parts):
        return None
    return parts
