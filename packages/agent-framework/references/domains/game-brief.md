# Game design brief

Fill this in before the first line of a new game or minigame. For work inside a game that already has code and a `VISION.md`, use only the sections that change. The library shelf is [game-dev.md](game-dev.md).

Verified: 2026-12-23. Sources are at the end.

## The brief

Copy the block, replace every `<...>`, and delete any line that does not apply. An unknown is a question for the owner, not a guess.

```text
# <Game name>

Build <one sentence: what it is> for <who plays>, on <phone, desktop browser, PC>.
Why it matters: <who will play it, and what they should feel or say afterwards>.

FEEL
Three words: <heavy, calm, readable>.
Like <reference game> in <the one quality to match>. Not like <what to avoid>.
A new player succeeds at <the basic action> within <seconds>.

LOOP
Every 30 seconds the player <does what, against what, for what reward>.
A run lasts <minutes> and ends when <condition>.

PLAYER JOURNEY FROM THE FIRST PLAYABLE
Open on a title scene unique to this game through <signature detail or action>.
Make Quick Play obvious. Wait for an explicit Start or Join. Never play on load.
Show controls and help before play. Offer multiplayer and customization where supported.
Keep an invite's room through setup and retry until the player joins or declines.
Remember audio, graphics and accessibility choices. Respect reduced motion from launch.
Show loading progress and retry on failure. Support pause and resume during play.
Show results with replay and back to menu.

UNITS (one row each, with numbers)
Name | role | strength | weakness | beaten by | speed, health, damage

ONE MAP
<Area>: <what the player does here, what they see first, what is dangerous>.

LOOK
References: <image paths or links, and what to take from each>.
Must hold everywhere: <palette, light, camera>. Free to invent: <props, shapes>.
Make visuals look better than a first draft: finished materials, light and motion.

TARGETS
<fps> at <resolution> on <named device>. Loads in under <seconds>.

NOT IN THIS BUILD
<online play, second map, shop, ...>

TOOLS YOU HAVE
<Blender from the command line, image generator, sound generator, browser>.
Use them. Do not settle for boxes and spheres where a tool can make the real thing.

RULES
Game logic runs without graphics. The same seed gives the same result.
No stubs or placeholders in a finished step. Original names and art only.
Keep progress, known faults and decisions in TODO.md, so a fresh session can continue.

ORDER
1. One or two target images at game size. Stop. The owner approves the look.
2. One playable minute with plain shapes and the player journey above. Stop. The owner plays it.
3. Fix the feel until the owner says "keep it".
4. Art and sound to match the images, one asset or area per worker, each with its own files.
5. More content.

CHECK STEPS 2 AND 3 OF A WHOLE NEW GAME
Play it through once at the size people play it, with no errors.
Tests and reviews start after "keep it".
Work on saves, money, access, data loss, safety or multiplayer has them from the start.

CHECK ALL OTHER STEPS THAT HAVE A PLAYABLE BUILD
Run the game and capture it at the size people play it, still and in motion.
List the five worst faults you can see, fix them, and capture again.
Play it with a scripted player who reacts 0.25 s late and has only on/off keys.
Measure the targets on the named device. Report the numbers, including misses.
A reviewer who did not build it judges the captures against LOOK and FEEL.
```

## What gets more out of the model

Ranked by how much the evidence supports each one. "Docs" is Anthropic's prompting guidance. "Rug Burn" is one toy-car game built overnight by Opus 5.6, as reported by its author. Nobody tested its techniques one at a time.

| Do this | Why | Evidence |
|---|---|---|
| **Ask for the extra quality in words** | Opus 5.6 keeps visual work simple unless asked. The line "Make visuals look better." improved most visuals | Docs. Costs about 15-40% more output tokens |
| **Let it see its own work** | It cannot fix what it cannot see. Give it a command that renders, captures or measures the game | Docs. In Rug Burn, about 740 test renders went into 12 cars |
| **Demand faults, not approval** | "Is this good?" invites a yes. "List the five worst faults" gives it work to do | Rug Burn: at least five faults per round on the car models |
| **Give it real tools** | Scripted Blender replaced primitive shapes. A model that can hear judged sounds for one that cannot | Rug Burn |
| **Test with human limits** | A perfect bot hides bad controls. A driver who reacted 0.2 s late entered the track cleanly in 2 of 96 tries, then 83 after the rework | Rug Burn |
| **Explain why** | The model generalizes from a reason better than from a bare rule | Docs |
| **Split by asset, then run in parallel** | Each worker keeps one small thing in view. Name the model on every worker | Rug Burn: 28 helpers started on a smaller model by mistake and their drafts were taken over |
| **Save state in files** | Long builds outlive one context. A fresh session continues from Git and `TODO.md` | Docs |

## What does not help

- **"Double-check everything."** Opus 5 already verifies its work, and Opus 5.6 can spend a long time on tests. Name the exact check instead.
- **Asking for everything at once.** Rug Burn's brief asked for online play, four modes, a garage and 12-player matches. Its driving was rebuilt the day after.
- **Targets for the machine only.** That brief had frame rates for three graphics cards and no test of how driving should feel. The cars came out far too fast for the room.
- **Trusting one AI score.** The sound judge moved 1.1 points out of 10 on repeats and took hints from file names. Use neutral names, shuffle, and repeat.
- **Maximum effort by default.** Anthropic says to start at medium and compare. Under Flowstate, `<FLOWSTATE_HOME>/shared/model-routing.md` decides model and effort, and a max-effort run needs the owner's yes.

Flowstate's round limits, look approval and play gates still apply. This brief is Stage 1 of the 5-stage pipeline in `<FLOWSTATE_HOME>/shared/visual-pipeline.md`.

## Sources

Read 2026-12-23.

- [Prompting Claude Opus 5.6](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6) and [prompting best practices](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices)
- Rug Burn: [author's post](https://www.reddit.com/r/aigamedev/comments/1yqr2et/1_prompt_2_small_adjusts_room_raiders/), [original brief](https://github.com/hold-my-keyboard/rug-burn/blob/main/docs/BRIEF.md), [driving notes](https://github.com/hold-my-keyboard/rug-burn/blob/main/docs/notes/dynamics.md), [sound judging](https://github.com/hold-my-keyboard/rug-burn/blob/main/docs/notes/listening.md). The game is PolyForm Noncommercial and its Blender scripts are GPL, so borrow ideas and write your own code.
