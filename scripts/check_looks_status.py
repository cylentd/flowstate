"""Scan the real ledger for text lost or damaged by the Looks Status cleaner."""
import re
from collections import Counter

import looks_api
import looks_status

_CLAUSE_BREAK = re.compile(r";|[.?!]['\")\]]*(?=\s|$)")
_BRACKETS = {"(": ")", "[": "]", "{": "}"}
_QUOTES = ("'", '"', "‘", "“")
_QUOTE_MARKS = re.compile(r"""(?<!\w)['"‘“](?=\S)|(?<=\S)['"’”](?!\w)""")


def words(text):
    cores = map(looks_status.word_core, text.split())
    return [core for core in cores if any(c.isalnum() for c in core)]


def short_clauses(text):
    return Counter(parts[0] for clause in _CLAUSE_BREAK.split(text) if len(parts := words(clause)) == 1)


def bad_quotes(text):
    opened, unmatched = [], set()
    for mark in _QUOTE_MARKS.finditer(text):
        char = mark.group()
        closing = {"’": "‘", "”": "“"}.get(char, char)
        if opened and opened[-1] == closing:
            opened.pop()
        elif char in _QUOTES and (mark.start() == 0 or not text[mark.start() - 1].isalnum()):
            opened.append(char)
        else:
            unmatched.add(closing)
    return unmatched.union(opened)


def bad_brackets(text):
    opened, unmatched = [], set()
    for char in text:
        if char in _BRACKETS:
            opened.append(_BRACKETS[char])
        elif char in _BRACKETS.values():
            if opened and opened[-1] == char:
                opened.pop()
            else:
                unmatched.add(char)
    return unmatched.union(opened)


def issues(source, cleaned):
    flags = set()
    if short_clauses(cleaned) - short_clauses(source):
        flags.add("short_clause")
    if bad_quotes(cleaned) - bad_quotes(source):
        flags.add("quotes")
    if bad_brackets(cleaned) - bad_brackets(source):
        flags.add("brackets")
    non_path = sum(not looks_status.is_path(word) for word in words(source))
    if 2 * len(words(cleaned)) < non_path:
        flags.add("word_loss")
    return flags


def main():
    items = [item for item in looks_api.ledger().load()["items"] if item.get("state") not in looks_status.CLOSED_STATES]
    counts = Counter(short_clause=0, quotes=0, brackets=0, word_loss=0)
    checked = 0
    for item in items:
        title = item.get("title") or item.get("question")
        for field, source in (("title", title), ("blocker", looks_status.blocker_source(item))):
            if not source:
                continue
            checked += 1
            cleaned = looks_status.clean(source)
            flags = issues(source, cleaned)
            counts.update(flags)
            if flags:
                print(f"#{item['id']} {field} {', '.join(sorted(flags))}: {source!r} -> {cleaned!r}")
    print(f"{len(items)} open items, {checked} texts, " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    return int(any(counts.values()))


if __name__ == "__main__":
    raise SystemExit(main())
