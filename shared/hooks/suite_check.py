"""Vendor-neutral rule: agents may not start a full test suite. Only land.ps1 does.

A full suite from an agent is slow, repeated per worker, and duplicates the land lane. This module holds
the rule; adapters map a tool's hook payload onto check():

    ~/.claude/hooks/block-full-suite.py   (Claude Code PreToolUse, Bash and PowerShell tools)
    scripts/codex_suite_rules.py          (Codex execpolicy file, generated from CODEX_PREFIXES)

check(cmd) returns None to allow, or a one-line reason to refuse. Refused: run_suites.py, `npm run check`,
`npm test` with no test file, pytest with no target or a directory target. There is no inline bypass:
milestone full regressions run from the scheduled job, which never passes through an agent hook.
There is no land exemption either: a land command holds no suite text, so the normal rules allow it, and
land.ps1's own subprocesses never pass through the hook. Anything the check cannot read (an encoded command
that is not base64) is refused.
"""
import base64
import re

MAX_DEPTH = 5  # wrapper nesting we look through (bash -c "pwsh -c ...")

PYTHON_LAUNCHER = re.compile(r"^(python(\d+(\.\d+)*)?|py|pythonw)$")  # python, python3, python3.12, py
POSIX_SHELLS = {"bash", "sh", "zsh"}
POWERSHELLS = {"powershell", "pwsh"}
POWERSHELL_ENCODED_ALIASES = {"-e", "-ec"}  # -ec is an alias, not a prefix of -encodedcommand
TRANSPARENT = {"env", "exec", "command", "nohup", "time", "call", "{"}  # run the next command unchanged
SUITE_SCRIPT = "run_suites.py"
# A git shell alias: `alias.<name>=!<command>` after -c (attached or not), or a bare `!<command>` value.
GIT_SHELL_ALIAS = re.compile(r"^(?:-c)?(?:alias\.[^=]*=)?!(.+)$", re.IGNORECASE)
NPM_FULL_SCRIPTS = {"check"}
NPM_RUN = {"run", "run-script", "rum", "urn"}
NPM_TEST = {"test", "t", "tst"}
NPM_VALUE_OPTIONS = {"--prefix", "--workspace", "-w", "--cwd"}
PYTEST_VALUE_OPTIONS = {
    "-k", "-m", "-c", "-p", "-o", "-n", "-W", "-r", "--rootdir", "--ignore", "--ignore-glob", "--deselect",
    "--junitxml", "--junit-xml", "--maxfail", "--tb", "--durations", "--basetemp", "--confcutdir",
    "--log-level", "--import-mode", "--override-ini", "--color", "--capture", "--cov", "--cov-report",
    "--timeout",
}
# `uv run` options whose value is the next token (--opt=value is one token and needs no entry).
UV_RUN_VALUE_OPTIONS = {
    "--with", "--with-editable", "--with-requirements", "--python", "-p", "--project", "--directory",
    "--env-file", "--extra", "--group", "--package", "--index", "--default-index", "--index-url", "-w",
    "--no-group", "--only-group", "--index-strategy", "--refresh-package", "--reinstall-package",
    "--upgrade-package", "--config-file", "--cache-dir", "--exclude-newer", "--link-mode",
}
# git options placed before the subcommand whose value is the next token.
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
PYTEST_INFO_FLAGS = {"--version", "-h", "--help"}
TEST_FILE = re.compile(r"\.(py|js|jsx|ts|tsx|mjs|cjs)$", re.IGNORECASE)
SEGMENT_BREAKS = ";|&()`\n"

# argv prefixes that are refused whatever follows. Codex execpolicy can only match a prefix, so it
# gets exactly these; scripts/codex_suite_rules.py renders them and its test runs them through check().
CODEX_PREFIXES = (
    (("python", "python3", "py"), "scripts/run_suites.py"),
    (("python", "python3", "py"), "-m", "pytest", "."),
    (("pytest",), "."),
    (("npm",), "run", "check"),
)

_HINT = (
    "Name the test files you touched and run them directly (pytest <file>, npm test -- <file>); "
    "full suites run only in land.ps1."
)


def _refusal(what: str) -> str:
    return f"Full-suite run refused ({what}). {_HINT}"


def split_segments(cmd: str) -> list[list[str]]:
    """Split on unquoted separators; return each segment as a token list. Quotes are removed from tokens
    and backslashes are kept as-is, so Windows paths survive."""
    segments, tokens, current, has_token, quote = [], [], [], False, ""
    for ch in cmd:
        if quote:
            if ch == quote:
                quote = ""
            else:
                current.append(ch)
        elif ch in "\"'":
            quote, has_token = ch, True
        elif ch in SEGMENT_BREAKS:
            if has_token or current:
                tokens.append("".join(current))
            segments.append(tokens)
            tokens, current, has_token = [], [], False
        elif ch.isspace():
            if has_token or current:
                tokens.append("".join(current))
            current, has_token = [], False
        else:
            current.append(ch)
    if has_token or current:
        tokens.append("".join(current))
    segments.append(tokens)
    return [s for s in segments if s]


def _name(token: str) -> str:
    """Executable or script name: last path part, lowercase, no .exe."""
    base = re.split(r"[\\/]", token)[-1].lower()
    return base.removesuffix(".exe")


def _strip_prefix(tokens: list[str]) -> list[str]:
    """Drop VAR=value assignments, `&`, and transparent launchers (env, exec) from the front."""
    i = 0
    while i < len(tokens):
        name = _name(tokens[i])
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", tokens[i]) or name in TRANSPARENT:
            i += 1
        elif name == "uv" and i + 1 < len(tokens) and tokens[i + 1] == "run":
            i += 2
            while i < len(tokens) and tokens[i].startswith("-"):
                i += 2 if tokens[i] in UV_RUN_VALUE_OPTIONS else 1
        else:
            break
    return tokens[i:]


def _wrapped_command(name: str, args: list[str]) -> str | None:
    """The command string a shell wrapper runs, or None when this is not a wrapper call."""
    lowered = [a.lower() for a in args]
    if name in POSIX_SHELLS:
        for i, arg in enumerate(args):
            if re.fullmatch(r"-[a-z]*c", arg) and i + 1 < len(args):
                return " ".join(args[i + 1:])
    elif name in POWERSHELLS:
        seen_file = False  # after -File, -e/-ec are the script's own arguments (-Command stays checked)
        for i, arg in enumerate(lowered):
            seen_file = seen_file or (len(arg) > 1 and "-file".startswith(arg))
            if arg == "-c" or (len(arg) > 2 and "-command".startswith(arg)):
                return " ".join(args[i + 1:])
            is_encoded = arg in POWERSHELL_ENCODED_ALIASES or (len(arg) > 1 and "-encodedcommand".startswith(arg))
            if is_encoded and not seen_file and i + 1 < len(args):
                return _decode_powershell(args[i + 1])
    elif name == "cmd":
        for i, arg in enumerate(lowered):
            if arg in ("/c", "/k"):
                return " ".join(args[i + 1:])
    return None


def _decode_powershell(blob: str) -> str:
    """The command text of a -EncodedCommand payload. Bad UTF-16 is replaced, not rejected, because
    PowerShell runs what it can read; a payload that is not base64 raises ValueError."""
    text = base64.b64decode(blob, validate=True).decode("utf-16-le", errors="replace")
    return text.replace("�", " ")  # a stray byte must not glue itself to the last token


def _git_alias_command(token: str, bare_ok: bool = True) -> str | None:
    """The shell command of a git alias definition (`alias.x=!cmd`, `-calias.x=!cmd`, or a bare `!cmd`
    value as in `git config alias.x '!cmd'`), else None."""
    match = GIT_SHELL_ALIAS.search(token)
    if not match or (token.startswith("!") and not bare_ok):
        return None  # a bare !value is an alias only for `git config`, else an ordinary argument
    return match.group(1)


def _git_subcommand(args: list[str]) -> str:
    """The git subcommand in args, skipping global options and their values (`-C <path>`, `-c k=v`)."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GIT_VALUE_OPTIONS else 1
    return args[i] if i < len(args) else ""


def _npm_args(args: list[str]) -> list[str]:
    """npm arguments with global options (and their values) removed up to the subcommand."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in NPM_VALUE_OPTIONS else 1
    return args[i:]


def _npm_refusal(args: list[str]) -> str | None:
    rest = _npm_args(args)
    if not rest:
        return None
    if rest[0] in NPM_RUN and len(rest) > 1 and rest[1] in NPM_FULL_SCRIPTS:
        return _refusal("npm run " + rest[1])
    is_test = rest[0] in NPM_TEST or (rest[0] in NPM_RUN and len(rest) > 1 and rest[1] == "test")
    if not is_test:
        return None
    skip = 1 if rest[0] in NPM_TEST else 2
    if any(TEST_FILE.search(a) for a in rest[skip:] if not a.startswith("-")):
        return None
    return _refusal("npm test with no test file")


def _pytest_args(tokens: list[str]) -> list[str] | None:
    """Arguments after `pytest` / `python -m pytest`, or None when this is not a pytest call."""
    name = _name(tokens[0])
    if name in ("pytest", "py.test"):
        return tokens[1:]
    if PYTHON_LAUNCHER.match(name):
        for i in range(1, len(tokens) - 1):
            if tokens[i] == "-m" and tokens[i + 1] == "pytest":
                return tokens[i + 2:]
    return None


def _pytest_refusal(args: list[str]) -> str | None:
    if PYTEST_INFO_FLAGS & set(args):
        return None
    targets, skip_value = [], False
    for arg in args:
        if skip_value:
            skip_value = False
        elif arg.startswith("-"):
            skip_value = arg in PYTEST_VALUE_OPTIONS
        else:
            targets.append(arg.split("::")[0])
    if not targets:
        return _refusal("pytest with no target")
    if any(not t.lower().endswith(".py") for t in targets):
        return _refusal("pytest on a directory")
    return None


def _segment_refusal(tokens: list[str], depth: int) -> str | None:
    tokens = _strip_prefix(tokens)
    if not tokens:
        return None
    name = _name(tokens[0])
    try:
        wrapped = _wrapped_command(name, tokens[1:])
    except ValueError:
        return _refusal("encoded command could not be checked")
    if wrapped is not None:
        return check(wrapped, depth + 1)
    if name == "git":
        is_config = _git_subcommand(tokens[1:]) == "config"
        for prev, token in zip(["", *tokens[1:]], tokens[1:]):
            # a bare !value is an alias only as the value of an alias.* key: `config user.name "!x"` is not
            alias_command = _git_alias_command(token, is_config and prev.lower().startswith("alias."))
            reason = alias_command and check(alias_command, depth + 1)
            if reason:
                return reason
    if name == SUITE_SCRIPT or (
        PYTHON_LAUNCHER.match(name) and any(_name(t) == SUITE_SCRIPT for t in tokens[1:])
    ):
        return _refusal(SUITE_SCRIPT)
    if name == "npm":
        return _npm_refusal(tokens[1:])
    pytest_args = _pytest_args(tokens)
    return None if pytest_args is None else _pytest_refusal(pytest_args)


def check(cmd: str, depth: int = 0) -> str | None:
    """None when allowed; otherwise a one-line reason for the agent."""
    if not cmd or depth > MAX_DEPTH:
        return None
    for tokens in split_segments(cmd):
        reason = _segment_refusal(tokens, depth)
        if reason:
            return reason
    return None


def reason_for_payload(payload: dict) -> str | None:
    """Refusal reason for a Claude/Codex tool payload with tool_input.command, else None."""
    cmd = (payload.get("tool_input") or {}).get("command") or ""
    return check(cmd) if isinstance(cmd, str) else None
