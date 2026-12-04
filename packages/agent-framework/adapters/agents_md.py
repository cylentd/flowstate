"""Render selected sections to AGENTS.md text with a provenance header, and verify it back.

AGENTS.md is the one shared output; CLAUDE.md only imports it (adapters/claude_code.py).
The header is a visible Markdown blockquote: Claude Code strips block HTML comments when it
loads memory files, so a comment banner would never reach the model.
"""
import hashlib
import re
from dataclasses import dataclass

from core.constants import FRAMEWORK_VERSION

OUTPUT_NAME = "AGENTS.md"
BOM = "﻿"
QUOTE = "> "
BANNER = "> **GENERATED FILE - DO NOT EDIT.**"
FIELD_SOURCE = "Source"
FIELD_VERSION = "Framework version"
FIELD_HASH = "Body SHA-256"
REQUIRED_FIELDS = (FIELD_SOURCE, FIELD_VERSION, FIELD_HASH)
REGEN_HINT = "> Regenerate with: python -m app.generate generate --config <file> --out <dir>"
HEADER_END = "\n\n"  # the first blank line closes the header; the body may contain more
HASH_RE = re.compile(r"^[0-9a-f]{64}$")


class ProvenanceError(ValueError):
    """The generated file has no valid header, or its body no longer matches it."""


@dataclass(frozen=True)
class Header:
    source: str
    version: str
    body_sha256: str


def render_body(sections):
    return "\n".join(f"## [{s.id}] {s.title}\n\n{s.body}\n" for s in sections)


def body_hash(body):
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def render(sections, source_label):
    body = render_body(sections)
    lines = (BANNER,
             f"{QUOTE}{FIELD_SOURCE}: {source_label}",
             f"{QUOTE}{FIELD_VERSION}: {FRAMEWORK_VERSION}",
             f"{QUOTE}{FIELD_HASH}: {body_hash(body)}",
             REGEN_HINT)
    return "\n".join(lines) + HEADER_END + body


def _fields(head):
    pairs = (line[len(QUOTE):].split(": ", 1) for line in head.split("\n")[1:]
             if line.startswith(QUOTE) and ": " in line)
    return {k: v for k, v in pairs}


def split(text):
    """Return (Header, body). Raises ProvenanceError when the header is absent or incomplete."""
    if text.startswith(BOM):
        raise ProvenanceError("file starts with a byte order mark; it must be UTF-8 without BOM")
    if "\r" in text:
        raise ProvenanceError("line endings changed (CR found); the file must use LF")
    if not text.startswith(BANNER + "\n"):
        raise ProvenanceError("missing provenance header")
    if HEADER_END not in text:
        raise ProvenanceError("header is not closed by a blank line")
    head, body = text.split(HEADER_END, 1)
    fields = _fields(head)
    for name in REQUIRED_FIELDS:
        if name not in fields:
            raise ProvenanceError(f"header is missing field: {name}")
    if not HASH_RE.match(fields[FIELD_HASH]):
        raise ProvenanceError(f"header field {FIELD_HASH} is not a SHA-256")
    return Header(fields[FIELD_SOURCE], fields[FIELD_VERSION], fields[FIELD_HASH]), body


def parse_header(text):
    return split(text)[0]


def verify(text):
    header, body = split(text)
    if body_hash(body) != header.body_sha256:
        raise ProvenanceError("body does not match its header hash: file was hand-edited")
    return header
