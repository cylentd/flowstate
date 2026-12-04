"""Pure: standards source text -> sections. Heading form: `## [section-id] Title`."""
import re
from dataclasses import dataclass

BOM = "﻿"
HEADING_PREFIX = "## "
HEADING = re.compile(r"^## \[([a-z0-9][a-z0-9-]*)\] (\S.*)$")


class SectionError(ValueError):
    """The standards source is malformed or a requested section does not exist."""


@dataclass(frozen=True)
class Section:
    id: str
    title: str
    body: str


def _split(text):
    """Return [(heading_line, body_lines)] per `## ` heading; text before the first is dropped."""
    blocks = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith(HEADING_PREFIX):
            blocks.append((line, []))
        elif blocks:
            blocks[-1][1].append(line)
    return blocks


def parse_sections(text):
    if text.startswith(BOM):
        raise SectionError("source starts with a byte order mark; strip it before parsing")
    sections = []
    seen = set()
    for heading, lines in _split(text):
        match = HEADING.match(heading)
        if not match:
            raise SectionError(f"malformed section heading: {heading!r}")
        sid, title = match.groups()
        if sid in seen:
            raise SectionError(f"duplicate section id: {sid}")
        seen.add(sid)
        body = "\n".join(lines).strip("\n")
        if not body.strip():
            raise SectionError(f"empty section body: {sid}")
        sections.append(Section(sid, title, body))
    if not sections:
        raise SectionError("no sections found")
    return tuple(sections)
