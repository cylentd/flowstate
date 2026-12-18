# {{name}}

FILL: one line saying what this project is and who uses it.

## Read first

| File | Holds |
|---|---|
| `VISION.md` | Direction, the scenarios that must never break, decisions, what is out of scope |
| `ARCHITECTURE.md` | The design as built, and every interface with its contract |
| `TODO.md` | Ranked work. The conductor picks from the top |
| `docs/TEST-PLAN.md` | Which layer protects each scenario, and when the slow levels run |
| `docs/MAINTENANCE.md` | How it runs, how to tell it is healthy, what to do when it breaks |
| `PRODUCT.md`, `DESIGN.md` | UI projects only: users and purpose, tokens and components |

## Build

```
FILL: the one build command
```

## Run

```
FILL: the one command that starts it
```

## Land

Follow `<FLOWSTATE_HOME>/shared/landing.md`: freeze approved scope, run the early preflight, wrap the existing command below with `bounded_land.py run`, and report the blocker at five minutes. Preserve all repository safety gates. Pass `--yes` only for an authorized land.

```
python scripts/land.py --yes
```

Work happens in a worktree under `.claude/worktrees/<name>`, branched from `origin/main`. The main checkout stays on `main` and is never edited.

## Documents move with the code

A branch that changes one of these updates its document in the same branch.

| A change to | Updates |
|---|---|
| A boundary, a contract, or where state lives | `ARCHITECTURE.md` |
| A scenario, a direction, or a rejected idea | `VISION.md` |
| A test layer, a risk, or a milestone | `docs/TEST-PLAN.md` |
| A job, a secret, a dependency policy, or a failure mode | `docs/MAINTENANCE.md` |
| A token or a component | `DESIGN.md` |
