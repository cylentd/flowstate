"""Inline Markdown the board scan reads: live field names, task lines, code spans, HTML comments.

Pure line-level helpers for contracts/board.py, which owns fences and the Scan result. The rules
are project-management/rules/field-ownership.md."""
import re

COMMENT_OPEN = "<!--"
COMMENT_CLOSE = "-->"

_LIVE_NAMES = "status|column|priority|owner|assignee|sprint|milestone"
_DELIMITER = r"\*\*|__|\*|_"
_LINE_END = r"[ \t]*(?:#+[ \t]*)?$"
_LIST_MARKER = r"(?:[-*+]|[0-9]+[.)])"
_QUOTE = r"(?:>[ \t]*)*"
_TASK_BOX = r"(?:\[[ xX]\]\s+)?"
# The name between optional emphasis delimiters: `lead` before it, `mid` after it.
_NAMED = rf"(?P<lead>{_DELIMITER})?(?P<name>{_LIVE_NAMES})(?P<mid>{_DELIMITER})?"
# A live field opens a line, after optional quote, list, task box, heading and emphasis markers
# (`tail` is a delimiter closing right after the colon, as in `**Status:**`); or it is the first
# cell of a table row; or it is a heading that is exactly the field name, quoted or emphasised.
_LIVE_FIELDS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in (
    rf"^\s*{_QUOTE}(?:{_LIST_MARKER}\s+{_TASK_BOX})?(?:#{{1,6}}\s+)?"
    rf"{_NAMED}\s*:(?P<tail>{_DELIMITER})?",
    rf"^\s*\|\s*{_NAMED}\s*\|",
    rf"^ {{0,3}}{_QUOTE}#{{1,6}}[ \t]+{_NAMED}{_LINE_END}",
))
# A setext heading is a text line of exactly the field name, then a line of `=` or `-`. The text
# line must open its block: after a line of text, a list item or a quote it is a continuation, and
# the heading reads "text Status". These lines end a block, so the next line opens one: a blank, an
# ATX heading, a `=`/`-` line (an underline or a thematic break), a one-line HTML comment.
_SETEXT_TEXT = re.compile(rf"^ {{0,3}}{_NAMED}[ \t]*$", re.IGNORECASE)
_SETEXT_UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_BLOCK_ENDS = (
    re.compile(r"^[ \t]*$"),
    re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)"),
    _SETEXT_UNDERLINE,
    re.compile(r"^ {0,3}<!--.*-->[ \t]*$"),
)
TASK_LINE = re.compile(rf"^\s*(?:>\s*)*{_LIST_MARKER}\s+\[[ xX]\]\s")
_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`).+?(?<!`)\1(?!`)", re.DOTALL)


def _field_name(match):
    """The field name a match holds, or None when its delimiters show an identifier, not emphasis.

    A leading delimiter must close: after the name, or right after the colon. `_owner: str` is a
    Python name; `__status__: Done` is bold, whatever its case. A Python name belongs in a code span."""
    found = match.groupdict()
    lead = found["lead"]
    if lead and lead != found["mid"] and lead != found.get("tail"):
        return None
    return found["name"].capitalize()


def _opens_block(previous_line):
    return previous_line is None or any(end.match(previous_line) for end in _BLOCK_ENDS)


def live_field(line, next_line, previous_line=None):
    """The live field name `line` holds, or None. `next_line` and `previous_line` are the
    neighbouring unfenced lines, or None at the file's edge or beside a fence."""
    for pattern in _LIVE_FIELDS:
        found = pattern.match(line)
        if found:
            return _field_name(found)
    found = _SETEXT_TEXT.match(line)
    if (found and next_line is not None and _SETEXT_UNDERLINE.match(next_line)
            and _opens_block(previous_line)):
        return _field_name(found)
    return None


def _code_spans(classified):
    """For each (line, fenced) pair, the (start, end) offsets of inline code spans within that line.

    A span may run over line breaks, but never over a blank line or a fenced line: both end a paragraph."""
    spans = [[] for _ in classified]
    paragraph = []  # indexes of the consecutive lines that form the current paragraph
    for index in range(len(classified) + 1):
        if index < len(classified) and not classified[index][1] and classified[index][0].strip():
            paragraph.append(index)
            continue
        text = "\n".join(classified[i][0] for i in paragraph)
        offset = 0
        for i in paragraph:
            end = offset + len(classified[i][0])
            for found in _CODE_SPAN.finditer(text):
                a, b = max(found.start(), offset), min(found.end(), end)
                if a < b:
                    spans[i].append((a - offset, b - offset))
            offset = end + 1
        paragraph = []
    return spans


def strip_comments(classified):
    """Drop HTML comments from the unfenced lines. An unclosed comment runs to the end of the file."""
    inside = False
    classified = list(classified)
    all_spans = _code_spans(classified)
    for (line, fenced), spans in zip(classified, all_spans):
        if fenced and not inside:
            yield line, True
            continue
        kept, pos = [], 0
        while pos <= len(line):
            marker = COMMENT_CLOSE if inside else COMMENT_OPEN
            at = line.find(marker, pos)
            while not inside and at >= 0 and any(a <= at < b for a, b in spans):
                at = line.find(marker, at + 1)  # an opener inside an inline code span is text
            if at < 0:
                if not inside:
                    kept.append(line[pos:])
                break
            if not inside:
                kept.append(line[pos:at])
            pos = at + len(marker)
            inside = not inside
        yield "".join(kept), False
