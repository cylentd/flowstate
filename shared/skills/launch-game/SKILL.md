---
name: launch-game
description: Put a finished browser game online at its own subdomain, or update one that is already there. One script creates the Vercel project, uploads the built folder, adds the address, writes the Cloudflare DNS record and checks the public page.
when_to_use: >-
  "/launch-game <game> <name>", "put this game online", "launch it on a subdomain",
  "deploy my game to Vercel", "ship the new build of <game>", "set up the DNS for <game>".
  Not for apps with a server or database, for projects that already deploy from a Git push,
  or for landing code (that is `git land`).
argument-hint: "[game folder] [subdomain]"
---

`SCRIPT` below is `scripts/launch.py` in this skill's folder. It needs Python 3.10+ and nothing else.

## 1. Check the setup (first time only)

Read `launch` in `~/.flowstate/config.json`, and look for `vercel-token` and `cloudflare-token` in `~/.flowstate/secrets/` (names only, never open them). If anything is missing, set it up once:

1. Add the settings, keeping the rest of the file as it is:
   ```json
   "launch": {"domain": "example.com", "vercel_team": "team_...", "showcase": "~/path/to/portfolio-repo"}
   ```
   `vercel_team` is the `orgId` in any linked project's `.vercel/project.json`. `showcase` is optional (step 5).
2. Get each API key from the user through a private prompt that hands you a file (in T3 Code: `request_secret` with `delivery: "file"`). Never ask for a key in chat, and never print one.

   | Key | Page | What to pick |
   |---|---|---|
   | `vercel` | https://vercel.com/account/tokens | Scope: the team that owns the domain |
   | `cloudflare` | https://dash.cloudflare.com/?to=/:account/settings/profile/api-tokens | Template "Edit zone DNS", limited to the one domain |

3. Store each one: `python SCRIPT save-key vercel FILE`, then `python SCRIPT save-key cloudflare FILE`. The script tests a key before it keeps it. Then delete FILE.

If it stops with "cannot look up" the domain, ask the user for the Zone ID (the domain's Overview page; it is not a secret) and set `launch.cloudflare_zone`.

## 2. Build the game

Read the game repo's `AGENTS.md` or `CLAUDE.md` and use its build command. Publish what is on the main branch, unless the user names another build.

Pass the built folder, the one holding `index.html` (often `dist/`), never the source. The game's own page must be `index.html`: if the build's front page is a test page or a menu of prototypes, stop and ask which page players should land on.

Then open that folder locally in a headless browser at phone size (390x844) and check that the first screen draws with no console errors. Don't publish a build that fails this.

For both a first launch and `--update`, run the [player entry checks](../lead/reference/domains/game.md#player-entry-checks) on this local build at phone and desktop sizes. Stop before publishing if any applicable check fails or remains unverified.

## 3. Plan

```
python SCRIPT plan FOLDER NAME
```

This changes nothing. NAME is the subdomain: `maze` gives `maze.<domain>`. If the user gave none, propose the game's name.

- **`Address:`** means a new address. Show the user the plan and get a yes, because it makes the files public. Vercel's free plan is for non-commercial use, so say so if the game takes money or shows ads.
- **`REPLACES what is live at`** means players there now get this build instead. The user's request is the yes only if they named this game and it is the one at that address. Load the address to check. If it is a different game, stop and ask.
- **Under Flowstate** (you are a Lead or Orchestrator), this is a production release: get the `prod-release` approval in [landing authority](../lead/reference/adapters/landing-authority.md) before step 4.

## 4. Go

```
python SCRIPT go FOLDER NAME            # new address
python SCRIPT go FOLDER NAME --update   # new version of the game already there
```

It can wait up to 10 minutes each on the deployment, DNS and the certificate, so run it in the background. Only `LIVE https://...` means it worked: the public front page, and the scripts, images and styles its tags load, match this build byte for byte.

| It stops with | Do |
|---|---|
| already live | Same game: add `--update`. Another game: ask for another name |
| served by another Vercel project | If that project is this game, add `--project` with its name, now and on every later update. Otherwise ask for another name |
| already serves | That project belongs to another game. Drop `--project` |
| already points to | The name is in use outside Vercel. Ask for another name. Never delete or edit the record yourself |
| deployment limit | Follow [Deployment environments](../../instructions.md#deployment-environments) |
| run it again with | Check the existing deployment, DNS and certificate first. Wait for pending work. Use the suggested flags only if another upload is needed. |
| exists but does not serve | If your own earlier run created the project, add `--project`. Otherwise ask whether it is this game |
| deploys from Git | Update it by landing in its repo, not with this skill |
| grey cloud | Ask the user to switch the record to DNS only |
| may hold a secret | Remove the file from the build. Never rename it to get past the check. The check reads file names, not contents, so also look for keys in the build yourself |
| files that are not in the folder | Fix the path or its capitals in the game, then rebuild |

Then load the live address the way you loaded the local build. If it fails there, tell the user at once and offer to put the previous version back: rebuild the last good commit and run `go` with `--update`.

## 5. Finish

For both first launch and `--update`, give the verified live link with its [playtest brief](../lead/reference/playtest.md). Use the actual deployed build and checks. Keep the playtest request focused.

If `launch.showcase` is set and the game is new, offer to add it to that site, following that repo's own rules for a new game.
