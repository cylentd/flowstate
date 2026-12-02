# Lessons

`LESSONS.md`, at the repo root, records failure lessons and reusable diagnostic checks. One line per lesson:

```text
- YYYY-MM-DD [area] What happened, in one clause. Rule: what to do instead. (#item)
```

`area` is a folder, a file glob or a short tag the repo already uses (`saves`, `cli`, `parser`). Keep it as narrow as the incident.

## When to write one

- A review or QA run fails for a reason a written rule would have prevented.
- A defect reaches `main`.
- A fix or measurement turned out wrong: the cause was elsewhere.
- An approach was tried and did not help: `Tried X: no gain (numbers). Rule: don't retry without new evidence.`
- A diagnosis found a repeatable check that told plausible causes apart. Write the symptom, what the check showed, and when to run it again. Example: a save disappears after reopening, but the stored record still exists: check the reload filter before changing the writer.

Skip routine fixes and lessons already recorded for that area. A lesson goes on a branch and lands as a docs-only change, through review like any other.

## Keep it narrow

The Lead writes a lesson only as wide as the incident: one area, the observed case. Turning it into a repo-wide rule, or applying it to a new area, is an `ask` for the user. An agent that widens its own lessons turns "this button" into "never red" and applies it everywhere.

## Use

Before dispatch, search `LESSONS.md` for the Story's areas and paste only the matching lines into the brief, never the whole file. The reviewer checks those lines against the diff.

At 60 lines, park an ask listing the 5 oldest or most repeated lessons, each with a proposal: promote to the repo's agent instructions, merge, or delete as no longer true.
