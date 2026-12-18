"""Rules for the clear-guard Stop hook: a reply that tells the user to /clear and answer with a
phrase must have that phrase saved in an open ledger item, or the phrase is lost when the
context is cleared. Used by the Flowstate Stop hook."""
import re

from . import BUNDLED_CLI

# /clear as a command, not a substring of a path such as shared/hooks/clear_check.py.
CLEAR_TOKEN = re.compile(r"(?<![\w/.~-])/clear(?![\w/-])")
# A reply phrase is quoted straight after one of these words.
LEAD_WORDS = ("reply", "type", "say", "send", "then", "phrase", "with")
# Forms: backticks, straight or curly double quotes, **bold**, single quotes after
# whitespace (so an apostrophe never opens one).
PHRASE = re.compile(
    r"\b(?:" + "|".join(LEAD_WORDS) + r")\b[\s:,]*"
    r"(?:`([^`]+)`|\"([^\"]+)\"|“([^”]+)”|\*\*([^*]+)\*\*|(?<=\s)'([^']+)')",
    re.IGNORECASE,
)
# A code span or double-quoted example on one line. A straight quote opens a pair only when no
# word character sits before it and closes one only when none follows, so a stray inch mark
# (`5" wide`) pairs with nothing and never swallows the /clear after it. The one exception is a
# quote glued straight onto /clear (`x"/clear`): it can only be an opening quote, so it pairs with
# the next quote whatever surrounds it, unless a second /clear comes first: then the quote never closed
# and that second /clear is real.
CITATION = re.compile(
    r"`[^`\n]*`|(?<!\w)\"[^\"\n]*\"(?!\w)|(?<=\w)\"/clear(?:(?!" + CLEAR_TOKEN.pattern + r")[^\"\n])*\"|“[^”\n]*”"
)
ADD_ARGS = 'add --repo <repo> --title "<phrase>: <task>"'
ADD_CMD = f'python "{BUNDLED_CLI}" {ADD_ARGS}'


def is_cited(line: str, start: int) -> bool:
    """True when the /clear at `start` sits inside a longer code span or double-quoted example,
    so the reply quotes a reply rather than giving one. A bare `/clear` span still counts."""
    for span in CITATION.finditer(line):
        if span.start() < start < span.end() and span.group(0)[1:-1].strip() != "/clear":
            return True
    return False


def phrases(reply: str) -> list[str]:
    """Phrases quoted after a lead word, on the rest of a /clear line or the line after it."""
    lines = reply.splitlines()
    found: list[str] = []
    for i, line in enumerate(lines):
        for token in CLEAR_TOKEN.finditer(line):
            if is_cited(line, token.start()):
                continue
            scope = line[token.end():] + "\n" + (lines[i + 1] if i + 1 < len(lines) else "")
            for m in PHRASE.finditer(scope):
                text = next(g for g in m.groups() if g).strip()
                if text and not text.startswith("/clear") and text not in found:
                    found.append(text)
    return found


def is_saved(phrase: str, open_items: list[str]) -> bool:
    pattern = re.compile(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", re.IGNORECASE)
    return any(pattern.search(text) for text in open_items)


def check(reply: str, open_items: list[str]) -> str | None:
    """Return the block reason, or None. open_items: title and note text of each open item."""
    missing = [p for p in phrases(reply) if not is_saved(p, open_items)]
    if not missing:
        return None
    names = ", ".join(f"`{p}`" for p in missing)
    return (f"Your reply asks the user to /clear and answer with {names}, but no open ledger "
            f"item saves it. Save it with `{ADD_CMD}`, then repeat the reply. "
            f"Legacy CLI: `conductor-ledger.py {ADD_ARGS}`.")
