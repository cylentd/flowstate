---
paths:
  - "**/*.ts"
  - "**/*.tsx"
  - "**/*.js"
  - "**/*.jsx"
  - "**/*.mjs"
  - "**/*.cjs"
  - "**/*.py"
  - "**/*.ps1"
  - "**/*.go"
  - "**/*.rs"
  - "**/*.css"
  - "**/*.scss"
  - "**/*.html"
  - "**/*.vue"
  - "**/*.svelte"
---

# Architecture: build it so it can be changed

Applies to anything meant to outlive a month or pass ~1,000 lines. A one-off script is exempt — that exemption is the KISS half of this, and it is not a loophole for the third file in a growing app. Long form, with the failure each rule prevents and the enforcement snippets: `<FLOWSTATE_HOME>/shared/architecture.md`.

- **Budgets, not vibes.** A file over 500 lines or a function over 60 is a split trigger, not a preference. "Single responsibility" is unfalsifiable in an argument; a line count is not, which is the only reason the budget works.
- **Five kinds of file, never mixed:** structure, style, behaviour, copy, data. A file holding two of them is the next thing to split, and the one holding all five is why the refactor got postponed.
- **Tokens or nothing.** Colour, spacing, type and motion are defined once as variables. A literal anywhere else is a bug, and it is greppable, so check it in the build rather than in review.
- **No magic numbers.** A threshold, limit or weight is a named constant in the module's constants file, with a comment saying where the number came from. A bare number in logic is a bug, except 0, 1, -1 and 2, and rounding digits. The testing skill's `magic` land check enforces it. (Owner, 2026-10-07)
- **Copy is data.** User-facing prose lives in a keyed content file that the build injects; code references keys. Rewording then never touches logic, and the whole voice is reviewable in one place.
- **State has one home.** Declare it in one module. Render is a pure function of state; wiring is separate from rendering; no feature reads another feature's state.
- **Rule of three.** No abstraction until the third occurrence. Two similar things are a coincidence, and an abstraction over four different prop bags is harder to read than the four functions it replaced.
- **One direction of dependency:** model → contract → view. A view that recomputes model logic will disagree with the model the week the model changes.
- **Never hand-mirror logic across repos.** A comment saying "mirrors X" is a scheduled bug with no due date. Export it, generate it, or share it.
- **Generated files are not source.** Mark them in `.gitattributes`, never hand-edit them, and rebuild them once at land time — not on every commit, where they turn every parallel branch into an unmergeable conflict.
- **Contracts fail the build.** Injected or external data gets a shape check where it enters, so a missing field breaks the build and not the page.

Retrofitting any of this later costs more than doing it first, and the interest compounds silently: the cost shows up as a refactor nobody schedules, not as a bug anybody files.

Starting something new? The `build-right` skill turns these rules into decisions in the order they come up: the structure for the app's shape, the principles with their tie-breaks, the test layers, security per boundary, and the day-one files. Use it for a new app, module or repo, to scaffold its test layers, and when a file passes 500 lines or a repo passes 1,000. It cites `shared/architecture.md` rather than repeating it.
