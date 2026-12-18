# Domain pack: web-ui

Read with [proof.md](../proof.md) when the repo's `flowstate.json` lists `"web-ui"` in `domains`: pages, dashboards and app screens a person looks at.

## Evidence rows (added to proof.md)

| Change type | Evidence |
|---|---|
| **Visual** (adds to proof.md's Visual row) | Captures at the repo's desktop and phone sizes, before and after, plus each state the change touches (open menu, modal, empty, error, loading). Name the folder; the repo's UI gate, if any, decides pass or fail. |
| **Interaction** | A real-browser run of the journey (click, type, keyboard, Escape), not only a component test. |
| **Copy** | The changed keys in the content file; no prose added in code. |
| **Styling** | No new literal colour, spacing or font size outside the token file. |

## Brief lines

- "Before judging a capture, confirm it shows the current build (version, hash or a changed string) and the intended zoom and viewport." Caches and saved browser settings serve stale or scaled pages.
- "Look at every capture you send before you report."

## Review traps

- A capture at the wrong viewport or zoom, or older than the last UI commit.
- One fixed copy of shared behaviour (drag, dismiss, focus) while sibling components keep their own copy.
- User text inserted into the page without escaping.
- A control that works by mouse only: check keyboard focus and Escape.

## Reference shelves

Pass 1-2 matching shelf paths in a disposable worker's brief on demand; never inline full shelves into Lead prompts:

- `~/.agents/references/domains/ui-ux-design.md`
- `~/.agents/references/domains/performance.md` (when perf work applies)
