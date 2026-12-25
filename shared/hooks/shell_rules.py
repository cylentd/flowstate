"""Shell rules for PreToolUse on Bash/PowerShell calls (plan 852, unit U3).

Everyone: no ad-hoc dev server (python -m http.server, npx serve/http-server, php -S). The shared
devserver job serves every project, so the denial names its mount command.
Workers only (T3 delegated task or native subagent, see worker_role): no git push, git land, land.py, land.ps1,
ts.py land, claude -p, codex exec. A worker commits and reports; the parent publishes and delegates.

Rollout (Owner, 2026-11-29: warn 7 days): before ENFORCE_FROM a match is allowed with a warning,
from it the call is denied. `decide` takes the clock, so tests cover both sides.

Only the command position is matched, so a rule word inside a quoted string or as an argument
(`git commit -m "git push"`, `grep 'git push'`) never fires. `bash -c`, `powershell -Command`,
`pwsh -c` and `cmd /c` wrappers are looked through. Claude adapter: claude/hooks/shell-rules.py.
"""
import json
import os
import re
import shlex
import time
import uuid
from datetime import date

from compound_check import strip_quotes
from warn_log import append_event

# Owner 2026-11-29, warn 7 days: 2026-11-29 plus 7 days.
ENFORCE_FROM = date(2026, 12, 7)
# 3: how many shell wrappers deep we look (`bash -c "pwsh -c 'git push'"`); deeper is not real.
MAX_WRAPPER_DEPTH = 3

EVERYONE, WORKER = "everyone", "worker"
LAND_SCRIPT = "land.ps1"

DEVSERVER = ("Do not start your own web server. Mount the folder on the shared one: "
             "python ~/.agents/devserver/devserver.py add <name> <absolute-dir>, then open "
             "http://127.0.0.1:8000/<name>/.")
PUBLISH = ("Workers commit and report; they never push or land. Say 'ready to land' in your report "
           "and the parent lands it.")
NESTED_AGENT = ("Workers never start another agent (claude -p, codex exec). Queue the out-of-scope "
                "work in your report; only the parent delegates.")
WARNING = "Warning, denied from {date}: {msg}"
# #1496: taste-record writes the taste receipt, so only the taste-reviewer subagent (or a T3-delegated
# Opus review worker carrying `Role: taste-reviewer`, #1641) may run it. Denied at once (no warn period).
# The permit ledger path matches TASTE_LEDGER in flowstate_core/constants.py.
TASTE = "taste"
TASTE_REVIEWER = "taste-reviewer"
TASTE_COMMAND = "taste-record"
TASTE_LEDGER = os.path.join("~", ".flowstate", "taste-ledger.jsonl")
DELEGATED_THREAD_PREFIX = "thread:delegated-task:"
REVIEW_BRIEF_PREFIX = "Act as the review "
# A sender thread, which may be on a linked environment, or a scheduled task (T3 `withMessageSenderNote`).
T3_ATTRIBUTION_LINE = re.compile(
    r'^\[T3 Code: (?:the agent in T3 thread "[^"\s]+"(?: on linked environment "[^"\s]+")? '
    r'sent this message, not the user'
    r'|scheduled task "[^"\s]+" sent this prompt, not the user typing in this chat)\.\]$'
)
# Added to agent-made messages with no sender thread (T3 `withMessageSenderNote`). Exact text only.
T3_TOOLS_LINE = "[T3 Code: this message came through T3 Code's tools, not from the user typing in this chat.]"
TASTE_ROLE_LINE = re.compile(r"^Role:[ \t]+taste-reviewer[ \t]*\r?$", re.MULTILINE)
# A whole Claude Opus ID, as transcripts record it: claude-opus-5-5, claude-opus-5-6, a dated form.
OPUS_MODEL_ID = re.compile(r"claude-opus-[0-9]+(?:-[0-9]+)*")
TASTE_NOT_REVIEWER = ("Only the taste-reviewer agent may run taste-record, because it writes the taste receipt. "
                      "Run the taste-reviewer agent on the captures (or for non-Claude Leads, delegate_task to "
                      "claudeAgent claude-opus-5-5 with role='review' and 'Role: taste-reviewer' on its own line) "
                      "and let it record.")
TASTE_UNKNOWN_CALLER = ("Cannot verify who runs taste-record: the hook input has no agent_type. Run the "
                        "taste-reviewer agent on the captures (or for non-Claude Leads, delegate_task to "
                        "claudeAgent claude-opus-5-5 with role='review' and 'Role: taste-reviewer' on its own line) "
                        "and let it record.")
TASTE_NOT_OPUS = ("Delegated taste-reviewer must run on Opus (claude-opus-5-5). Re-dispatch via delegate_task "
                  "to claudeAgent claude-opus-5-5 with role='review' and 'Role: taste-reviewer' on its own line.")
TASTE_SESSION_NOT_OPUS = ("A taste-reviewer session must run on Opus for every turn (claude-opus-5-5). Start a "
                          "new one with `claude --agent taste-reviewer --model claude-opus-5-5`.")
TASTE_SUBAGENT_NOT_OPUS = ("A taste-reviewer subagent must run on Opus for every turn (claude-opus-5-5). Dispatch "
                           "the taste-reviewer agent again without a model override.")
TASTE_NO_PERMIT = ("Could not write the taste-record permit. Run the taste-reviewer agent again once "
                   "~/.flowstate is writable.")
RULE_IDS = {DEVSERVER: "dev_server", PUBLISH: "worker_publish", NESTED_AGENT: "nested_agent",
            TASTE_NOT_REVIEWER: "taste_not_reviewer", TASTE_UNKNOWN_CALLER: "taste_unknown_caller",
            TASTE_NOT_OPUS: "taste_not_opus", TASTE_SESSION_NOT_OPUS: "taste_not_opus",
            TASTE_SUBAGENT_NOT_OPUS: "taste_not_opus",
            TASTE_NO_PERMIT: "taste_no_permit"}

ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*=")
PYTHON = re.compile(r"^py(thon[\d.]*)?w?$")
PREFIXES = {"env", "sudo", "command", "nohup", "time", "exec", "call"}
# Options of a prefix wrapper whose value is the next token (`sudo -u bob cmd`, `env -u VAR cmd`).
PREFIX_VALUE_OPTS = {
    "sudo": {"-u", "-g", "-h", "-p", "-r", "-t", "-U", "-C", "-D", "-R", "-T", "-c", "--login-class", "--user", "--group", "--host",
             "--prompt", "--role", "--type", "--other-user", "--close-from", "--chdir", "--chroot",
             "--command-timeout"},
    "env": {"-u", "-C", "--unset", "--chdir"},
    "exec": {"-a"},
}
# Every long option of sudo and env, so an abbreviation resolves by unique prefix like getopt_long.
PREFIX_LONG_OPTS = {
    "sudo": {"--askpass", "--background", "--bell", "--close-from", "--chdir", "--chroot", "--command-timeout",
             "--edit", "--group", "--set-home", "--help", "--host", "--login", "--list", "--login-class",
             "--non-interactive", "--preserve-env", "--preserve-groups", "--prompt", "--remove-timestamp",
             "--reset-timestamp", "--role", "--stdin", "--shell", "--other-user", "--type", "--user",
             "--validate", "--version"},
    "env": {"--ignore-environment", "--null", "--unset", "--chdir", "--split-string", "--default-signal",
            "--ignore-signal", "--block-signal", "--list-signal-handling", "--debug", "--help", "--version"},
}
SPLIT_LONG = "--split-string"
MIN_SPLIT_ABBREV = 3   # "--s" is the shortest unambiguous prefix of --split-string
POSIX_SHELLS = {"bash", "sh", "zsh"}
POSIX_C_FLAG = re.compile(r"^-[a-z]*c$")   # -c, -lc, -ec
NPX_VERSION = re.compile(r"@[^@/]+$")      # serve@14 -> serve
PS_SHELLS = {"powershell", "pwsh"}
WRAPPER_FLAGS = {"bash": {"-c"}, "sh": {"-c"}, "zsh": {"-c"}, "powershell": {"-c", "-command"},
                 "pwsh": {"-c", "-command"}, "cmd": {"/c", "/k"}}
GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}
SEPARATORS = set("&|;(){}")


def _base(tok: str) -> str:
    return re.split(r"[\\/]", tok)[-1].lower()


def _program(tok: str) -> str:
    return re.sub(r"\.(exe|cmd|bat)$", "", _base(tok))


def _mark_newlines(cmd: str) -> str:
    """Turn a newline outside quotes into ` ; ` so each line is its own command."""
    out, quote = [], ""
    for ch in cmd:
        if quote:
            quote = "" if ch == quote else quote
        elif ch in "\"'":
            quote = ch
        elif ch == "\n":
            ch = " ; "
        out.append(ch)
    return "".join(out)


def _segments(cmd: str) -> list[list[str]]:
    cmd = re.sub(r"\\(?=[\w.])", "/", cmd)   # C:\a\land.ps1 -> C:/a/land.ps1; keeps \" and \;
    try:
        lex = shlex.shlex(_mark_newlines(cmd), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:      # unbalanced quote: fall back to the quote-stripped text
        tokens = strip_quotes(cmd).replace("\n", " ; ").split()
    segs, cur = [], []
    for tok in tokens:
        if tok and set(tok) <= SEPARATORS:
            segs.append(cur)
            cur = []
        else:
            cur.append(tok)
    segs.append(cur)
    return [s for s in segs if s]


def _bundled_split(tok: str) -> str | None:
    """For a short-flag bundle holding -S (`-S`, `-iS`, `-iSgit push`) the text attached after the S
    ('' when S ends the bundle), None when the bundle has no -S. A value flag (-u, -C) eats the rest."""
    for pos, ch in enumerate(tok[1:], start=1):
        if ch == "S":
            return tok[pos + 1:]
        if "-" + ch in PREFIX_VALUE_OPTS["env"]:
            return None
    return None


def _split_string(seg: list[str], i: int) -> list[str] | None:
    """seg with an `env -S <string>` option at i replaced by the words of its string, else None."""
    tok = seg[i]
    name, eq, attached = tok.partition("=")
    if tok.startswith("--"):
        # getopt accepts any unambiguous abbreviation; no other env long option starts with "s".
        if len(name) < MIN_SPLIT_ABBREV or not SPLIT_LONG.startswith(name):
            return None
        value, used = (attached, 1) if eq else ((seg[i + 1], 2) if i + 1 < len(seg) else ("", 1))
    else:
        flags = _bundled_split(tok)
        if flags is None:
            return None
        value, used = (flags, 1) if flags else ((seg[i + 1], 2) if i + 1 < len(seg) else ("", 1))
    try:
        words = shlex.split(value)
    except ValueError:
        words = value.split()
    return seg[:i] + words + seg[i + used:]


def _option_width(prefix: str, tok: str) -> int:
    """Words a wrapper option token takes: 2 when its value is the next word, else 1.
    In a short bundle (`-nD /tmp`) a value option eats the rest of the bundle, or the next word when it
    is last. A long option may be abbreviated to any unique prefix, as getopt_long does."""
    values = PREFIX_VALUE_OPTS.get(prefix, ())
    if tok.startswith("--"):
        name, eq, _ = tok.partition("=")
        longs = PREFIX_LONG_OPTS.get(prefix, set()) | {v for v in values if v.startswith("--")}
        matches = [o for o in longs if o.startswith(name)]
        full = name if name in longs else (matches[0] if len(matches) == 1 else "")
        return 2 if full in values and not eq else 1
    for pos, ch in enumerate(tok[1:], start=1):
        if "-" + ch in values:
            return 1 if tok[pos + 1:] else 2
    return 1


def _command(seg: list[str]) -> tuple[str, list[str]]:
    """(program, args) after env assignments and prefix wrappers like `env` or `sudo`."""
    i = 0
    while i < len(seg) and (ASSIGNMENT.match(seg[i]) or _program(seg[i]) in PREFIXES):
        prefix = _program(seg[i])
        i += 1
        while prefix in PREFIXES and i < len(seg) and seg[i].startswith("-"):   # env -i, sudo -u bob
            spliced = _split_string(seg, i) if prefix == "env" else None
            if spliced is not None:   # env -S "git push": the string is the command line
                seg = spliced
                continue
            i += _option_width(prefix, seg[i])
    return (seg[i], seg[i + 1:]) if i < len(seg) else ("", [])


def _git_sub(args: list[str]) -> str:
    i = 0
    while i < len(args):
        if args[i] in GIT_VALUE_OPTS:
            i += 2
        elif args[i].startswith("-"):
            i += 1
        else:
            return args[i]
    return ""


def _first_plain(args: list[str]) -> str:
    return next((a for a in args if not a.startswith("-")), "")


def _dev_server(name: str, args: list[str]) -> bool:
    if PYTHON.match(name):
        return any(a == "-m" and i + 1 < len(args) and args[i + 1] == "http.server"
                   for i, a in enumerate(args))
    if name == "npx":
        return NPX_VERSION.sub("", _first_plain(args)) in ("serve", "http-server")
    if name == "php":
        return "-S" in args
    return name == "http-server"


def _worker_only(name: str, args: list[str]) -> str:
    """The deny text when a worker may not run this command, else ''."""
    if name == "git" and _git_sub(args) in ("push", "land"):
        return PUBLISH
    if name == LAND_SCRIPT or (name in PS_SHELLS and any(_base(a) == LAND_SCRIPT for a in args)):
        return PUBLISH
    if name == "land.py" or (PYTHON.match(name) and _base(_first_plain(args)) == "land.py"):
        return PUBLISH
    if PYTHON.match(name) and any(_base(a) == "ts.py" and args[i + 1:i + 2] == ["land"]
                                  for i, a in enumerate(args)):
        return PUBLISH
    if name == "ts.py" and args[:1] == ["land"]:
        return PUBLISH
    if (name == "claude" and ({"-p", "--print"} & set(args))) or (name == "codex" and _first_plain(args) == "exec"):
        return NESTED_AGENT
    return ""


def _inner(name: str, args: list[str]) -> str | None:
    """The command string a shell wrapper runs, or None when this is not a wrapper."""
    flags = WRAPPER_FLAGS.get(name)
    if not flags:
        return None
    for i, a in enumerate(args):
        if a.lower() in flags or (name in POSIX_SHELLS and POSIX_C_FLAG.match(a)):
            rest = args[i + 1:]
            return rest[0] if len(rest) == 1 else " ".join(rest)
    return None


def check(cmd: str, depth: int = 0) -> list[tuple[str, str]]:
    """(scope, message) for every rule the command breaks. Empty means no rule applies."""
    hits = []
    for seg in _segments(cmd or ""):
        program, args = _command(seg)
        name = _program(program)
        inner = _inner(name, args)
        if inner is not None and depth < MAX_WRAPPER_DEPTH:
            hits += check(inner, depth + 1)
        if name and _dev_server(name, args):
            hits.append((EVERYONE, DEVSERVER))
        text = _worker_only(name, args)
        if text:
            hits.append((WORKER, text))
        if name == "flowstate.py" and args[:1] == [TASTE_COMMAND] or (
                PYTHON.match(name) and any(_base(a) == "flowstate.py" and args[i + 1:i + 2] == [TASTE_COMMAND]
                                           for i, a in enumerate(args))):
            hits.append((TASTE, ""))
    return hits


def _read_caller_field(value) -> str:
    if callable(value):
        try:
            value = value()
        except Exception:
            return ""
    return value if isinstance(value, str) else ""


def _all_opus(read_models) -> bool:
    """True when the session has at least one model on record and every one is Opus."""
    try:
        models = read_models()
        return bool(models) and all(OPUS_MODEL_ID.fullmatch(model) for model in models)
    except Exception:
        return False


def _brief_first_line(first_text: str) -> str:
    """First line of the brief, skipping at most one anchored T3 attribution line and following blanks.
    Only LF or CRLF ends a skipped line; any other break character hides what follows it (#2124)."""
    lines = re.split(r"\r?\n", first_text)
    line = lines[0]
    if line == T3_TOOLS_LINE or T3_ATTRIBUTION_LINE.match(line):
        line = next((rest for rest in lines[1:] if rest.strip(" \t")), "")
    return (line.splitlines() or [""])[0]


def _resolve_taste_caller(caller: dict) -> tuple[dict | None, str]:
    """Return (permit_fields, '') when caller may run taste-record, else (None, deny_msg)."""
    agent_type = caller.get("agent_type")
    agent_id = caller.get("agent_id")
    if agent_type:
        if agent_type != TASTE_REVIEWER:
            return None, TASTE_NOT_REVIEWER
        # A `claude --agent taste-reviewer` session (no agent_id, #2124) or a subagent whose dispatch may
        # have overridden the model (#2127).
        if not _all_opus(caller.get("session_models")):
            return None, TASTE_SUBAGENT_NOT_OPUS if agent_id else TASTE_SESSION_NOT_OPUS
        return {"agent_id": agent_id, "agent_type": agent_type}, ""
    if agent_id:
        return None, TASTE_UNKNOWN_CALLER
    thread_id = str(caller.get("thread_id") or "")
    if not thread_id.startswith(DELEGATED_THREAD_PREFIX):
        return None, TASTE_UNKNOWN_CALLER
    first_text = _read_caller_field(caller.get("first_text"))
    first_line = _brief_first_line(first_text)
    if not (first_line.startswith(REVIEW_BRIEF_PREFIX) and "sub-agent" in first_line
            and TASTE_ROLE_LINE.search(first_text)):
        return None, TASTE_NOT_REVIEWER
    model = _read_caller_field(caller.get("model"))
    if not OPUS_MODEL_ID.fullmatch(model):
        return None, TASTE_NOT_OPUS
    return {"agent_id": thread_id, "agent_type": TASTE_REVIEWER, "via": "t3-delegate", "model": model}, ""


def decide(cmd: str, is_worker_fn, today: date | None = None, *, session: str | None = None,
           caller: dict | None = None, house_rules: bool = True) -> tuple[str, str]:
    """(kind, text), kind allow/warn/deny. is_worker_fn runs only when a worker-only rule matched.
    caller holds the hook input's agent_id and agent_type, plus optional T3 delegation metadata
    (thread_id, first_text, model) and session_models (callable: the models of a `--agent` session or subagent);
    a taste-record call needs the taste-reviewer. Without the house rules, the rules for everyone are off."""
    today = today or date.today()
    caller = caller or {}
    for scope, msg in check(cmd):
        if scope == TASTE:
            permit_fields, msg = _resolve_taste_caller(caller)
            if not msg and permit_fields is not None:
                permit = {"id": uuid.uuid4().hex, **permit_fields, "time": time.time()}
                try:
                    path = os.path.expanduser(TASTE_LEDGER)
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    with open(path, "a", encoding="utf-8") as handle:
                        handle.write(json.dumps(permit) + "\n")
                except OSError:
                    msg = TASTE_NO_PERMIT
            if msg:
                append_event("shell_rules", "block", RULE_IDS[msg], session, cmd)
                return "deny", msg
            continue
        if scope == EVERYONE and not house_rules or scope == WORKER and not _safe(is_worker_fn):
            continue
        blocked = today >= ENFORCE_FROM
        append_event("shell_rules", "block" if blocked else "warn", RULE_IDS[msg], session, cmd)
        if blocked:
            return "deny", msg
        return "warn", WARNING.format(date=ENFORCE_FROM.isoformat(), msg=msg)
    return "allow", ""


def _safe(fn) -> bool:
    try:
        return bool(fn())
    except Exception:
        return False
