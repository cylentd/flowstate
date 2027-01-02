# Look tests

A look test is a prototype Owner is still judging: a whole new game until Owner says "keep it", or a flagged change to how something looks. Neither lands until Owner approves it. Only a new game's rounds skip test-first work, test validation, review and QA. A flagged change follows the method for judging a look, further down, and skips only what that lists.

This doc is for the main thread that writes the brief. The new-game rule comes first and has not run yet (2027-01-01). The method for judging a look follows. Brief a look with numbers and rules, not adjectives, and the designer agent stops converging by screenshot. A new game is briefed that way too. Only a flagged prototype needs the method's unit tests and capture. The method has run once, on the demo-app window (2026-11-16); the result and two additions from that run are below it.

## A new game is a look test until Owner says "keep it"

Decided by Owner, 2027-01-01. It covers how the game plays as well as how it looks, so don't ask whether a new game is one. A game already playable on `main` counts as kept: new work in it follows the normal rules, or the method for judging a look when Owner calls it a look test.

The rounds are Stage 3 of the 5-stage pipeline (`<FLOWSTATE_HOME>/shared/visual-pipeline.md`). Three things still come first, with their usual checks: a new repo's day-one setup (`~/.agents/skills/build-right/SKILL.md`, section 7), the loop brief and the target images.

| | Until "keep it" | After "keep it" |
|---|---|---|
| **A round is done when** | The game loads, starts and plays through once at the size people play it, with no errors. The agent that built it does this and reports what it saw | Each AC has passed its check |
| **Tests** | Only where a test is the quickest way to get a rule right, such as scoring, collisions or positions | Test first |
| **Independent checks** | None: no `test-validator`, `reviewer`, `taste-reviewer` or QA | All that apply, plus the player entry checks (`~/.agents/skills/lead/reference/domains/game.md`) |
| **Code** | One prototype branch. Owner plays it on a private `https://` link to the local build | `main`, through the normal land |

**High-risk work keeps every check from the start:** saves, money, access, data loss, safety and multiplayer. Leave it out of the first rounds when the game can be judged without it, and say so in the playtest brief. When it can't, give it its own unit with tests first, test validation, independent review and QA, so the rest of the game stays light. A remembered sound or graphics setting is not a save.

Track the whole look test as one ledger item, so nothing else starts early:

1. Add the item with `--gate play`, titled "Keep <game>?". Add the catch-up work with `--after <that ID>`.
2. Build each round on that item. Put `Look test (new game)` in the brief in place of the self-check. Its `Impact & Test Plan:` block says "look test" for the land lane and the test layer. A high-risk unit fills in both as usual. Start from the prototype branch, not `origin/main` (`--base-ref` in the T3 preflight). Where the repo's own `AGENTS.md` or a general rule disagrees, for example on tests first, the starting branch or document updates, this page wins until "keep it". Say so in the brief, with the high-risk exception above. Rules and game-loop code go to `builder` as `--kind build`. Scenes, UI and animation go to `designer` as `--kind design`.
3. Park the play ask on the same item with `ask ID --decision look-direction` and the options `keep`, `change` and `drop`. The play link and its playtest brief go on `keep`. Attach no captures, because those need a taste review first.
4. On `change`, build the next round from Owner's words. Praise for one part is not "keep it".
5. On `keep`, set the item to `landed`. The answer alone releases nothing. On `drop`, set both items to `dropped`.

**"Keep it" ends the look test and starts the catch-up work.** First write tests for the rules Owner kept, so the art pass can't change them unnoticed. The code already exists, so see each test fail with its rule broken before it counts. Then do Stages 4 and 5 the normal way: art, then the document updates, validation, review, QA and entry checks that apply, then land. The land gate refuses a branch that adds over 2,500 handwritten lines, so land a bigger game in parts, each on its own branch with its tests.

## An adjective brief cost 16 minutes a round

The demo-app rain window went to the designer agent in rounds. The briefs described the rain as "bead, slide, merge, subtle". Each of the first two rounds came back with a look Owner wanted changed.

| | Round 1 | Round 2 |
|---|---|---|
| Wall time | 16 min | 17 min |
| Tool calls | 208 | 212 |
| Tokens | 223k | 211k |

Tests were not the cost. The whole demo-app land lane measured 29 s, and a real land 48 s. The agent spent its calls editing a shader, taking one still, looking, and repeating, then producing a capture set of about ten shots, a build and doc updates for a branch that was not landing.

Three things made looking slow:

- "Looks like rain" has no pass mark, so the agent keeps adjusting.
- An agent sees one still per call. Judging motion takes five or more calls.
- Facts that can be computed were checked by eye, such as whether a drop stops at the window timber.

## Sort every requirement into one of three kinds

| Kind | Example | Who settles it | How |
|---|---|---|---|
| Geometry | Which panes get a light beam; where a drop stops | The agent | A pure function and a unit test. No screenshot |
| Taste number | Drop size, mist opacity, beam strength | Owner | A slider in the project's debug panel, with the agent's default |
| Motion | Does a drop run and leave a track | The agent, once | One capture that tiles the surface at 8 time steps |

A requirement that fits none of the three is still an adjective. Turn it into a number or a rule before dispatch.

## The brief carries a spec table

Write the table before dispatching. If the look is new and no number is known, say so: the agent writes the table as its first step and puts it at the top of its report, so Owner corrects numbers and not prose.

| Row | Holds |
|---|---|
| Source of truth | The thing in the scene the effect follows, with its position. "The moon as painted, upper right of the window" |
| Rules | One line each, checkable. "Light passes only through glass. One beam per pane column the moon reaches" |
| Numbers | Name, default, unit and range for each slider. "Drop radius: 6 px, 2 to 14" |
| Fixed | What must not change. "Flag absent: renders as on main" |
| Capture | The one surface to show, and the time steps |
| Not this round | Land lane, build (unless a new game needs one to play), capture set, layout gate, docs |

## A look round runs no gates

A round on a flagged prototype runs the unit test for any geometry it touched and takes the one capture. The land lane, the capture set and the docs run once, after Owner approves the look. demo-app records this as its Look lane in `docs/architecture/TESTING.md`. The cadence comes from the test strategy: tests run when their evidence is needed.

## The designer runs it; no new agent role

Visual work already goes to the `designer` agent, so the method belongs there and in the brief. A separate "shader" or "look" role would be an abstraction over one case. Revisit after the third look test.

## First run: rounds were shorter, the look still took many rounds

Seven look rounds, then one gate round, ran on the same window with spec tables, unit tests written first and one tiled capture. Each round was one designer run.

| Round | What it changed | Minutes | Tool calls |
|---|---|---|---|
| 1 | One look: frosted glass; sliders; weather cycle | 7.8 | 97 |
| 2 | Falling streaks back over the frost | 5.8 | 85 |
| 3 | Drops read as outside: lens, moon-lit, behind timbers | 7.4 | 90 |
| 4 | Dark top crescent from Owner's photos; resident shadow | 12.7 | 119 |
| 5 | No bounce at a bar; phone drop size; stronger shadow | 13.2 | 112 |
| 6 | Rest then fade at the end of a run | 7.8 | 76 |
| 6b | Rest then slow shrink (Owner wanted a shrink, not a fade) | 3.4 | 48 |
| 7 | Drops lose mass as they run; stop as a bead; wiped by the next | 14.6 | 97 |
| Gate | Default on, off flag, suite, build, ui-gate, frame cost | 17.7 | 213 |

Rounds 1 to 7 took 3 to 15 minutes and 48 to 119 calls, against 16 to 17 minutes and 208 to 212 calls before the method. The gate round is a full land lane and was never a look round. The sliders made Owner's taste calls cheap. The test written first in round 5 failed on the old code and showed the cause of a runner that sat against a bar and hopped: a clamp that no capture had shown.

## Two additions from that run

**Check that Owner can see motion before the first look.** Two rounds of "I do not see the rain" came from the viewer, not the effect.

- The T3 preview pane ran 0 animation frames in a second, so every rain effect was one still. Measure it with a page evaluate that counts `requestAnimationFrame` calls over 1 s. Zero means the pane cannot show motion; give Owner the URL for a real browser.
- A URL flag that freezes the clock (demo-app's `still`) freezes the effect too. Check the link you hand over for flags that stop time.
- A tiled capture advanced by hand shows that something moves between frames. It does not show that the motion looks right at 60 frames per second. Owner watches once in a real browser, and the report says so.

**Ask the fork before building it.** Two rounds were spent on a word that had two readings.

- "Moving rain" meant falling streaks, not moving beads. "It disappears or shrinks too fast" meant a slower shrink, not a fade. Each cost a round.
- When a phrase can mean two looks, the main thread asks Owner one question with a picture or a one-line description of each, then writes the answer into the spec table's Rules row.
- A real photo from Owner is a spec. The dark crescent on a drop came from two photos he pasted, and it gave the drops the look that Owner's earlier wording ("they look inside the pane") had not.

## Footer

- New-game rule: a planning trial on 2027-01-01, three Sonnet agents per rule set, one made-up game. Before the first play, all three with the old rules planned tests first, a test validator, a reviewer and QA. All three with the new rules planned none of them. That draft also skipped most of a new repo's day-one setup, which this version keeps. These were plans; no game has been built this way yet.
- Case: demo-app branch `window-fx`, landed 2026-11-16 as `2f647f7`. Times are the agent run durations and call counts are from the run reports. The split of calls between screenshots and other work was not measured.
- Land timing: demo-app, 2026-11-16, one run each, in `docs/architecture/TESTING.md`.
- Tried once: the three-kind split, the tiled capture, the sliders and the Look lane. Not compared on a second case, so the saving is one case, not a rate.
- Strategy: `shared/skills/testing/framework/strategy.md`, section 3.
