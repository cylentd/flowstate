# Flowstate dashboard today: keep Questions, replace the other two views

Measured 2026-12-26 at `53ff026f`, the revision being served. Screenshots show real project names, so they stay outside Git in `~/.agent-land/captures/fs-2333/current/`.

## What each view is for

| View or panel | Decision it helps with | Verdict | Screenshot |
|---|---|---|---|
| Questions | What to answer now, with choices and captures | **Keep** as it is | `questions-*-small.jpg` |
| Dashboard: Goal progress | None today | **Drop**, ask the EA | `dashboard-*-small.jpg` |
| Dashboard: goal dialog | None. It lists item numbers without titles | **Drop** | `goal-dialog-desktop-small.jpg` |
| Dashboard: Bottlenecks | Which item to chase | **Drop** the list, ask the EA. Show stuck work in the flow | `dashboard-*-small.jpg` |
| Dashboard: Quota remaining | Whether to start more work | **Keep**, as one line | `dashboard-*-small.jpg` |
| Dashboard: Items landed | Whether output is healthy | **Replace** with work arriving at Live | `dashboard-*-small.jpg` |
| Lead Status | Who is working on what | **Replace** with the flow | `status-*-small.jpg` |

## Goals and bottlenecks: ask the EA

The panels cannot answer the question they pose.

| Evidence | Number |
|---|---|
| Goal records in the feed | 0 |
| Open items that name a goal | 3 of 316 |
| flowstate items shown as "Unmapped work" | 414 |
| Entries in the flowstate Bottlenecks list | 25 |
| Blocked items older than 7 days, all projects | 60 of 149 |

The new view keeps two facts on screen: what waits on you, and what is stuck. A button copies a question for the EA. The EA needs items linked to goals before it can answer the goal half well.

## Faults found on the way

- **Two answers to one question.** For flowstate, Goal progress counts 1 item waiting on Owner. Lead Status says None.
- **Slow first load.** `/__looks/live` took 27.5 s uncached. It is cached for 10 s.
- **Nudge is mostly off.** 1 of 14 Leads reads as live, and Nudge needs a live Lead.
- **Quota covers one provider.** Claude and Antigravity read "Unavailable".

## What a real version needs from the ledger

| The flow shows | In the feed today |
|---|---|
| Item title | No. Titles are held back on purpose (#1721) |
| Staging and Live as separate stages | No. There is one state, `landed` |
| Who holds it: EA, orchestrator or Lead | No. Only open worker attempts are listed |
| When it entered each stage | No. Only the last update |
| Waiting on Owner, blocked, silent | Yes |
| Worker stage and start time | Yes |

## How the concepts hold up at real load

49 unfinished, started items changed in the last two days. 44 belong to one project. Each concept was tested with 49 items in that shape (`?busy`).

| Concept | Overlapping titles, desktop | Overlapping titles, phone | Page height, desktop |
|---|---|---|---|
| Timetable (round 3) | 0 | 0 | 900 px |
| River | 26 | 14 | 900 px |
| Mobile | 20 | 64 | 900 px |

Timetable names waiting and stuck work and shows moving work as a count per stage. A phone names the 4 longest stuck items and folds the rest into one row. River and Mobile are readable at light load only. They would need to group items per Lead and show counts.
