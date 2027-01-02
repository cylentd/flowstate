# Domain pack: game

Read with [proof.md](../proof.md) when the repo's `flowstate.json` lists `"game"` in `domains`. Adapted from a game studio's agent playbook (r/gamedev, read 2026-11-30) and [playtest lessons from r/SoloDevelopment](https://www.reddit.com/r/SoloDevelopment/comments/1yvr7jb/) (read 2026-12-31).

## Day-one requirements

Check these exist before the first feature Epic. A missing one is its own Story, ahead of features.

**A new game is a look test until Owner says "keep it"** (`~/.claude/docs/reference/look-tests.md`). Build the one step function, seeded rolls and tuning file from the first round, because adding them later means a rewrite. The reset test, the player entry checks and the first-time-player run wait for "keep it". Saves wait too. If the game can't be judged without them, build them with full checks, including their fixtures and load test.

- **Core feel.** Name in one sentence what makes the activity fun. In the prototype, prove the basic motion feels good before adding moves, scenery or content.
- **First playable.** Include the player journey from `~/.agents/references/domains/game-brief.md` in the first Story. Run the [player entry checks](#player-entry-checks) before handing it over (for a new game, once Owner says "keep it") and again before each release or update.
- **Seeded gameplay randomness.** All gameplay rolls go through seeded generators; rendering may use plain random. A new roll goes at the end of a sequence or gets its own generator, never in the middle.
- **One step function.** Tests, tools and bots call the game's own step, never a copy of the loop.
- **Reset on new game.** Each module has a reset hook. One test plays a busy game, starts two new games, and fails if they differ.
- **Versioned saves.** Real save files from every format stay in the repo as fixtures, with a test that loads them all. A format change gets a migration, never a refusal.
- **Tuning in one file.** Balance numbers live in one tuning file, game data in data files.

## Player entry checks

Run every applicable check on both phone (touch) and desktop (mouse and keyboard) on the first playable (for a new game, once Owner says "keep it") and before deploying any release or update. Record the build, device and observed outcome for each check. Fix failures and repeat before publishing.

- **Release package** Build it with the live site's public settings. Compare the package's mode with the live site's before testing.
- **First 10 seconds** Test on phones with several screen shapes. On each one, check that a new player can tell what each control does, taps feel responsive and the screen stays uncluttered.
- **Touch** Taps on empty areas do nothing. Special moves never fire on touch-down.
- **Start button** During a slow cold load, tap the button while it shows “Loading…”. Check that the initial HTML includes `disabled` and the tap never starts play. Enable the button only when a fresh tap starts play immediately. Verify that one such tap starts exactly one run.
- **First visit** Open with fresh storage and wait through loading. The title scene shows the game's signature detail and an obvious Quick Play action. Open help, inspect controls and dismiss it. Try customization and multiplayer setup if offered. Gameplay stays idle until an explicit Start or Join. No tap or key carries into play.
- **Return** Change audio, graphics and accessibility settings, enable reduced motion and reload. Confirm the saved choices apply on the title screen and in play. With system reduced motion enabled on a fresh visit, no nonessential motion plays even on the first frame. Returning never starts a run.
- **Invite** Where supported, open a room link, visit settings and simulate a connection failure. Retry must restore the intended room. Join only on confirmation. Decline or open an expired link and verify a clear exit to the menu without starting another match.
- **Play** Choose Quick Play. Interrupt loading and retry after restoring access. Exactly one run starts. Pause and resume at the same state (in live matches, verify the stated online pause behavior). When the player fails, explain why in a few words. Finish, check results, replay with a fresh run, then return to the menu and verify play stops.

## Release window and checks

[Game releases](../../../../instructions.md#deployment-environments) are limited to one per game per day, Pacific time. Include only work finished by noon. Ask one release question per game per day, by 3 PM. A build that misses the window is not released: the current version stays live and unfinished work moves to the next day.

1. **Check each change as it joins the build.** Cover affected screens on desktop and phone with representative art, normal and 200% text, scrolling and touch. Settle design choices during development.
2. **Plan one play session per game.** Reviewers give the Lead one combined list: journeys, devices, expected results and proof to save.
3. **Rehearse** the first click, test data and result reader on a fixture before booking the test machine.
4. **Run the list against one build.** Keep evidence only while its inputs are unchanged. Retest gaps and affected paths. No required check leaves the list, including the [player entry checks](#player-entry-checks). A new blocking defect stops the release.
5. **Ask and publish** as in [Release to production](../adapters/landing-authority.md#release-to-production). The question also carries the changes, known issues and a working preview link. Trying the build is optional.

**Playtest notes** publish separately from the game, with their own typed `land it`. A release approval never covers them.

## Evidence rows (added to proof.md)

| Change type | Evidence |
|---|---|
| **Gameplay** | The scenario played out by the step function, not faked by setting the end state. Count who did what. Where reactions matter, include slow and casual timings. Reading the opponent must beat blind input. |
| **Save format or saved field** | The all-formats load test passes, and a save-then-load test covers the new field. |
| **Look change** | Built behind a switch, off by default. An options sheet of 2-3 variants: same camera, close and far, low angle, mid-animation. The user picks; the switch is removed once a look has shipped. |
| **Frame cost** | Measured on the dedicated GPU in the game's own window, with paced frames and a fresh profile for first-time costs. Report "arriving" and "staying" separately. |
| **Simulation balance** | The seed-noise floor first: the same build with one extra roll. A delta smaller than that floor is no result. |

## Brief lines

- "Before saying it works in the game, read the version the running build reports." Browsers and caches serve stale scripts.
- "Change only that part." Name what must not change in the brief.
- "When a moment falls flat, clarify its motion, effect, sound or response before adding content."
- Balance and difficulty belong to the user. A hard section is design until a `VISION.md` line says otherwise; a worker reports it, never retunes it.

## Review traps

- A function that gains a new reason to return "no": read what every caller does with that "no".
- A fix to one copy of a behaviour: search for the other copies.
- A benchmark that does not count what it exercised (how many of the test objects actually carried the feature) proves nothing.
- A licence on an asset's site is a claim; read each file's own licence line. Permissive only for a shipped game.

## Play gates

Give every playtest build to one first-time player with no instructions. Log pauses and wrong touches in the first minute, and fix these first. A new game is the exception until Owner says "keep it": that is its first play gate, and its steps are in `~/.claude/docs/reference/look-tests.md`.

An Epic whose check is "the user plays it and says yes" is a play gate. Write its check as the exact session the user plays (what to press, how long, what question it answers), park it as an `ask` with the session in the question and no captures, and start no Story that depends on it until the answer is recorded. Add the gate item with `--gate play` and each dependent with `--after <gate id>`, so the ledger refuses to start them early.

## Reference shelves

Pass 1-2 matching shelf paths in a disposable worker's brief on demand; never inline full shelves into Lead prompts:

- `~/.agents/references/domains/game-dev.md`
- `~/.agents/references/domains/game-brief.md` (Stage 1 of a new game or minigame: fill it in with the owner before any build)
- `~/.agents/references/domains/performance.md` (when profiling or frame-cost work applies)
- [Game speed](game-speed.md) (measure first, then pick a fix for the biggest cost)
