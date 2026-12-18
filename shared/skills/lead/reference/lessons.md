# Lessons (Lead sections 2 and 7)

`VISION.md` records what the user decided. `LESSONS.md` records failure lessons and reusable diagnostic checks beside the key's `VISION.md` (a scope uses its vision file's folder).

One line per lesson:

```text
- 2026-11-30 [area] What happened, in one clause. Rule: what to do instead. (#item)
```

`area` is a folder, a file glob or a short tag the repo already uses (`saves`, `ui`, `bench`). Keep it as narrow as the incident.

## When to write one

- A review fails for a reason a written rule would have prevented.
- A defect reaches QA, a play session or `main`.
- A measurement or fix turned out wrong (the cause was elsewhere, the benchmark measured the wrong thing).
- An approach was tried and did not help: write it as `Tried X: no gain (numbers). Rule: don't retry without new evidence.`

- A successful diagnosis uncovered a repeatable check that distinguished plausible causes. Include the symptom, what the check showed, and when to run it again. For example, if a save disappears after reopening and the stored record still exists, check the reload filter before changing the writer. Skip routine fixes and lessons already recorded for that area.

Write the lesson with the ledger note for the failure or successful diagnosis. Like a `VISION.md` change, it goes on a branch and lands docs-only.

## Who may widen a rule

The Lead writes a lesson only as narrow as the incident: one area, the observed case. Turning it into a repo-wide rule, moving it into `AGENTS.md`, or applying it to a new area is an `ask` (section 10). An agent that widens its own lessons turns "this button" into "never red" and applies it everywhere.

## Use

Before dispatch, grep `LESSONS.md` for the Story's areas and paste only the matching lines into the brief. Never paste the whole file. The reviewer checks matching lines against the diff.

## Size

At 60 lines, park an ask listing the 5 oldest or most-repeated lessons, each with a proposal: promote to `AGENTS.md`, merge, or delete as no longer true.
