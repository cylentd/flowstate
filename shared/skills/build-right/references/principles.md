# Principles with judgment

Long form of section 4 of `SKILL.md`. The five principles conflict, so each one here is a yes/no check, the shape the repo takes when it is over-applied, and the condition that overrides it. The ladder at the end resolves a tie.

Rules, their failure cases and their enforcement snippets live in `<FLOWSTATE_HOME>/shared/architecture.md`. This file cites that one by section heading and does not repeat it. Every worked case below is one of its cases.

"The section 2 seams" means the four directories and the inward dependency rule in `SKILL.md` section 2: `core/`, `adapters/`, `app/`, `contracts/`.

## KISS

### Check

Can you name every moving part and the test that needs it? A part no test needs is not simple, it is spare.

Run the line-count sweep from architecture.md's *Budgets, not vibes*. It answers the check from the other side: a top line far above the rest is one part doing several jobs.

### Failure mode

Under-structure. Everything lands in the file that already exists, because the third file has nowhere to go. architecture.md's case under *Budgets, not vibes* is `wireBuilder()` at 143 lines, wiring two unrelated surfaces in one body so parlay code and DFS code share a local scope. Nobody chose that. It was the simplest next edit, eight times running.

### Break it when

The part is a section 2 seam. A seam is the floor, not a moving part. An adapter around one HTTP host on day one is two files and no cleverness, and it is the difference between adding a second host and rewriting every call site.

## YAGNI

### Check

Does a caller that exists today use it? If the answer needs a future tense, cut it.

### Failure mode

The missing seam, which is the enterprise case arriving early. architecture.md's case under *One direction of dependency* is the Yahoo half-PPR scoring formula sitting in `design/build.py`, a presentation builder, alongside the model's staleness calibration constants. There was no contract seam for scored rows, so the formula went where the caller was. Its test is architecture.md's: if the model changed, would this file be wrong?

### Break it when

It is a section 2 seam or a file in `contracts/`. Those are exempt. Nothing else is, including the config flag with one value and the plugin registry with one plugin.

## DRY

### Check

Is the duplicated thing a fact or a shape? A fact is a formula, a field name, a constant, a table. A shape is a control flow that reads alike.

```bash
grep -rn "mirrors sample-api" --include='*.py' .
```

A comment or docstring claiming a mirror is a duplicated fact that has already been noticed once.

### Failure mode

One abstraction over four different prop bags. architecture.md's case under *Rule of three* is worker-app's four player-row builders. They render four genuinely different things, and the unified function taking four prop bags reads worse than the four functions it replaces.

### Break it when

The duplicate is a shape and the third occurrence has not arrived, or has arrived and still differs. See rung 4.

## SRP

### Check

How many of the five kinds of file does this file hold? One is the answer. The kinds are listed in architecture.md under *Five kinds of file, never mixed*.

### Failure mode

200 two-function files. The import graph becomes the program, and finding the code that runs means opening nine files that each forward to the next.

### Break it when

The file is one honest thing that happens to be long. architecture.md's *Budgets, not vibes* already grants that exception and says which long files it does not cover. Read it before splitting on line count alone.

## SOLID

### Check

Do dependencies point inward, and does each external thing sit behind one small interface? Two questions, both yes/no, both answerable from the import lines at the top of each module.

```bash
grep -rn "^from\|^import" core/ | grep -v "^core/.*:import \(os\|re\|json\|math\|dataclasses\|typing\)"
```

Anything of ours importing into `core/` is a direction failure.

### Failure mode

Interface-per-class in a solo Python repo. An abstract base with one implementation, a factory that returns it, and a test that mocks the base rather than the behaviour.

### Break it when

L and O are the ones to skip below one team. Substitutability and open-closed pay off when someone else's code depends on yours and you cannot see their call sites. In a solo repo you can see them, so the cheaper move is to change the code.

D and I still earn their keep. architecture.md's case under *Contracts fail the build* is `build.py` reading a dozen JSON files from a sibling repo and reshaping them inline. That is a host boundary with no interface, so a renamed field produces a blank panel instead of a failed build.

## Tie-break ladder

Top rung wins. Each rung below names the two principles in conflict, the concrete duplicate or seam, the choice, and the check that locks it in.

### 1. Correct and observable beats elegant

| | |
|---|---|
| Conflict | KISS versus SOLID (I) |
| Case | `build.py` loads a dozen JSON files from a sibling repo. A shape check at each loader is a dozen more lines and a dozen more things to keep current. |
| Choice | Add the check. A blank panel found by looking at the site is not correct, and it is not observable either. |
| Locks it in | One `need(d, *keys, src=...)` call per loader, as in architecture.md under *Contracts fail the build*, plus a contract test that renames a field in a fixture and asserts the build exits naming that file. |

### 2. YAGNI beats DRY when removing the duplication needs new machinery

| | |
|---|---|
| Conflict | DRY versus YAGNI |
| Case | The `BACKUP_DEPTH` table lives in both sample-api and worker-app's `build.py`. Sharing it means publishing a package or adding a cross-repo build step. |
| Choice | Keep both copies. This is the fourth option in architecture.md's list under *Never hand-mirror logic across repos*, and it is the only one on that list that costs nothing today. |
| Locks it in | `test_backup_depth_matches_sample_api` reads both tables from disk and asserts equality, so divergence fails a test instead of shipping a wrong page. |

### 3. DRY beats YAGNI when the duplicate is a fact

| | |
|---|---|
| Conflict | YAGNI versus DRY |
| Case | `norm_name`, `sleeper_flag` and `slugify` in `build.py`, each with a docstring saying it mirrors sample-api. `norm_name` claims to match "exactly". Three facts kept true by hand. |
| Choice | Move them down architecture.md's options list under *Never hand-mirror logic across repos*: import, publish as data, or generate. A comment is not on that list. |
| Locks it in | `test_no_hand_mirrored_logic_grows` greps for the mirror docstring and asserts the count is at most today's number, four. A ratchet, so the next mirror fails the test and the number only ever comes down. |

### 4. Identical: extract. Merely similar: leave

| | |
|---|---|
| Conflict | DRY versus rule of three |
| Case | Four player-row builders and, inside them, the same headshot-or-initials ternary copied eight times byte for byte. |
| Choice | The four builders stay four. The ternary comes out, along with the "last N games" button markup copied three times. architecture.md's *Rule of three* draws the line at identical versus similar. |
| Locks it in | A grep count for the ternary that must equal 1. It is the same shape of check as the colour-literal grep in architecture.md under *Tokens or nothing*. |

### 5. Prefer the choice a machine can check

| | |
|---|---|
| Conflict | SRP versus KISS |
| Case | Splitting `wireBuilder()`, 143 lines over two surfaces. "Does this have a single responsibility?" is unfalsifiable in an argument, and every file feels cohesive to whoever just wrote it. |
| Choice | Split it the way that makes the line-count sweep come down, and stop when it does. |
| Locks it in | The `wc -l` sweep from architecture.md under *Budgets, not vibes*, run in the build. Two surfaces, two wirings, neither over budget. |

## DRY versus YAGNI

The canonical conflict, one decision end to end.

**The duplicate.** The Yahoo half-PPR scoring formula exists twice: once in sample-api, which owns scoring, and once in worker-app's `design/build.py:586-604`, which renders a page.

**Fact or shape?** A fact. A scoring rule is a formula, and the two copies are either equal or one page is wrong.

**Does removing it need new machinery?** No, which is what settles this. sample-api already writes JSON that `build.py` already reads. Adding a scored-points field to a file that already crosses the boundary is one field, not a package and not a build step. Rung 2 does not apply, so rung 3 does.

**The choice.** sample-api emits the scored value. `build.py` reads it and renders it. The formula leaves the presentation builder. Direction of dependency now matches the test in architecture.md under *One direction of dependency*.

**What locks it in.** Two checks, both cheap. A shape check at the loader for the new field, per rung 1. And `test_no_hand_mirrored_logic_grows`, whose count drops by one and can never climb back.

**What stays duplicated.** The staleness calibration constants at `build.py:86-96` are a fact too, but they are a snapshot of one week's medians with a comment saying so. They are data, not logic, and the same decision applies: they belong in the JSON the model already writes, and until they move, the ratchet counts them.
