"""Render CLAUDE.md for Claude Code: a visible generated-file note, then an import of AGENTS.md.

The import line is the whole point: the standards live once, in AGENTS.md. The note is plain
text, not an HTML comment, because Claude Code strips block comments when it loads CLAUDE.md.
Imported files are not copied here, so the content has one home and nothing to drift.
"""
from adapters.agents_md import OUTPUT_NAME as IMPORTED_NAME

OUTPUT_NAME = "CLAUDE.md"
NOTE = ("> Generated file, do not edit. Regenerate with: "
        "python -m app.generate generate --config <file> --out <dir>")
IMPORT_LINE = f"@{IMPORTED_NAME}"


def render():
    return f"{NOTE}\n\n{IMPORT_LINE}\n"
