# Vision (Lead section 4)

Plain Markdown the user can read and edit: `<repo>/VISION.md`, where that project is going (a Lead uses its scope's `vision` file, section 11), plus a global vision file when the user keeps one.

Each has three sections: `## Direction` (a few lines, rewritten rarely), `## Decisions` (one dated line each: `2026-10-07: chose X over Y because Z`), `## Not doing`. A repo's file may also carry `## Scenarios`: what must never break, one `S1:` line each, which the test strategy reads and the user approves.

**Learn:** after an answer picks between options, corrects a direction, or rejects work, append one dated line to the narrowest file it fits. Quote the given reason; if none, write the choice without inventing one. `VISION.md` changes go on a branch and land as docs-only.

**Use:** read the repo's `VISION.md` before sizing work in it. Put the matching lines in every dispatch prompt.
