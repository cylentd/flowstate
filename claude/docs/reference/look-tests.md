# Look tests

A look test is a prototype behind a flag, built so Owner can judge how something looks. Brief it with numbers and rules, not adjectives, and the designer agent stops converging by screenshot.

This doc is for the main thread that writes the brief. The method has run once, on the demo-app window (2026-11-16); the result and two additions from that run are below the method.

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
| Not this round | Land lane, build, capture set, layout gate, docs |

## A look round runs no gates

A round runs the unit test for any geometry it touched and takes the one capture. The land lane, the capture set and the docs run once, after Owner approves the look. demo-app records this as its Look lane in `docs/architecture/TESTING.md`. The cadence comes from the test strategy: tests run when their evidence is needed.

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

- Case: demo-app branch `window-fx`, landed 2026-11-16 as `2f647f7`. Times are the agent run durations and call counts are from the run reports. The split of calls between screenshots and other work was not measured.
- Land timing: demo-app, 2026-11-16, one run each, in `docs/architecture/TESTING.md`.
- Tried once: the three-kind split, the tiled capture, the sliders and the Look lane. Not compared on a second case, so the saving is one case, not a rate.
- Strategy: `shared/skills/testing/framework/strategy.md`, section 3.
