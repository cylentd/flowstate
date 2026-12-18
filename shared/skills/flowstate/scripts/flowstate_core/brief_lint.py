"""Refuse a worker brief that would misdirect the worker, before its receipt is written."""
import re
import sys
from datetime import date
from pathlib import Path

from .conductor_registry import Fail

REQUIRED_FROM = date(2026, 12, 9)  # #1003 plan, Decision 2: --brief is warn-only before this date
SHA_LENGTH = 40  # hex characters in a full git SHA-1
REQUIRED_TEXT = f'--brief is required from {REQUIRED_FROM.isoformat()}'
HTML_TAGS = ('a|abbr|article|aside|b|body|br|button|canvas|caption|code|dd|details|dialog|div|dl|dt|em|footer|form|'
             'h[1-6]|head|header|hr|html|i|iframe|img|input|label|li|link|main|meta|nav|ol|option|p|path|pre|script|'
             'section|select|small|span|strong|style|sub|summary|sup|svg|table|tbody|td|template|textarea|tfoot|th|'
             'thead|title|tr|ul|video')
HTML_TAG = re.compile(rf'</?(?:{HTML_TAGS})(?=[\s/>])[^<>\n]*>', re.IGNORECASE)
CODE = re.compile(r'^[ \t]*(```|~~~)[\s\S]*?^[ \t]*\1[ \t]*$|`[^`\n]+`', re.MULTILINE)
PLACEHOLDER = re.compile(r'</?[A-Za-z][^<>\n]*>')
# #1036: an email address (a Co-Authored-By trailer) or a web URL in angle brackets is a real value.
REAL_VALUE = re.compile(r'<(?:https?://[^\s<>]+|[^\s<>@:/]+@[^\s<>@:/]+\.[^\s<>@:/]+)>', re.IGNORECASE)
# Keyed by how a finding starts; {attempt} and {revision} are filled in when the refusal is written.
FIX_HINTS = {
    'angle-bracket placeholder': 'write the real value, or put HTML in backticks',
    'one-letter path': 'write the full path',
    'FLOWSTATE_DIR in': 'remove it; only a qa brief may name it',
    'FLOWSTATE_DIR on': 'move FLOWSTATE_DIR to a line without the attempt ID',
    "another attempt's ID": 'remove it or describe that attempt in words',
    'missing own attempt ID': 'name {attempt} in the brief',
    'stale revision': 'use the expected HEAD {revision}',
}
REQUIRED_HINT = 'pass --brief with the worker brief file'
UNREADABLE_HINT = 'point --brief at a readable UTF-8 file'
# A single letter on both sides of the slash (n/a, I/O, A/B) is an abbreviation, not a path.
# A drive letter never matches: its letter is followed by a colon.
SHORT_DIR = r'[A-Za-z]/(?![A-Za-z](?![\w/]|\.\w))'
SHORT_FILE = r'[A-Za-z]\.(?:css|html|js|json|md|ps1|py|sh|toml|ts|txt|yaml|yml)\b'
SHORT_PATH = re.compile(rf'(?<![\w/\\.<-])(?:{SHORT_DIR}|{SHORT_FILE})')
REVISION = re.compile(rf'\b[0-9a-fA-F]{{{SHA_LENGTH}}}\b')
IMPACT_PLAN_KINDS = ('build', 'design')
IMPACT_PLAN_HEADING = re.compile(
    r'^[ \t]*(?:#+[ \t]+|[-*][ \t]+)?(?:\*\*|__)?impact\s*(?:&|and)\s*test\s+plan(?:\*\*|__)?\b',
    re.IGNORECASE | re.MULTILINE,
)
IMPACT_PLAN_WARNING = (
    'warning: brief omits an Impact & Test Plan section; add files to touch, '
    'expected land lane/fallback risk, lowest test layer, and explicit skips'
)


def names(text, attempt):
    """True when text holds the attempt ID as a whole token, not inside a longer name."""
    return re.search(rf'(?<![\w-]){re.escape(attempt)}(?![\w-])', text) is not None


def placeholders(text):
    outside_html = CODE.sub(lambda code: HTML_TAG.sub('', code[0]), text)
    return [match for match in PLACEHOLDER.findall(outside_html) if not REAL_VALUE.fullmatch(match)]


def ledger_override(text, attempt, kind):
    if 'FLOWSTATE_DIR' not in text:
        return []
    if kind != 'qa':
        return [f'FLOWSTATE_DIR in a {kind} brief']
    if any('FLOWSTATE_DIR' in line and names(line, attempt) for line in text.splitlines()):
        return [f'FLOWSTATE_DIR on the {attempt} line: its receipt is in the real ledger']
    return []


def identity(text, attempt, other_ids):
    # Bare words and numbers may describe the work rather than name a receipt.
    found = [f"another attempt's ID: {other}" for other in other_ids
             if other != attempt and not (other.isalpha() or other.isdigit()) and names(text, other)]
    return found if names(text, attempt) else [*found, f'missing own attempt ID: {attempt}']


def problems(text, attempt, other_ids, kind, revision):
    found = [f'angle-bracket placeholder: {match}' for match in placeholders(text)]
    found += [f'one-letter path: {match}' for match in SHORT_PATH.findall(text)]
    found += ledger_override(text, attempt, kind)
    found += identity(text, attempt, other_ids)
    found += [f'stale revision: {match}' for match in REVISION.findall(text) if match.lower() != revision.lower()]
    return list(dict.fromkeys(found))


def warnings(text, kind):
    if kind in IMPACT_PLAN_KINDS and not IMPACT_PLAN_HEADING.search(text):
        return [IMPACT_PLAN_WARNING]
    return []


def with_hint(finding, attempt, revision):
    hint = next(hint for start, hint in FIX_HINTS.items() if finding.startswith(start))
    return f'{finding}; fix: {hint.format(attempt=attempt, revision=revision)}'


def require(path, attempt, other_ids, kind, revision, today):
    """Return the linted brief text, or None for a brief omitted before REQUIRED_FROM."""
    if path is None:
        if today >= REQUIRED_FROM:
            raise Fail(f'{REQUIRED_TEXT}; fix: {REQUIRED_HINT}', 2)
        print(f'warning: no --brief, the worker brief was not linted; {REQUIRED_TEXT}', file=sys.stderr)
        return
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
    except (OSError, UnicodeError) as error:
        raise Fail(f'cannot read brief: {error}; fix: {UNREADABLE_HINT}', 2)
    found = problems(text, attempt, other_ids, kind, revision)
    if found:
        lines = [with_hint(finding, attempt, revision) for finding in found]
        raise Fail('\n'.join(['brief refused; no receipt written:', *lines]), 2)
    return text
