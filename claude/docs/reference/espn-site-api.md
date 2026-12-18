# ESPN site API is blocked for scripts

Purpose: which ESPN endpoints work from this machine's scripts and which do not.

Last verified: 2026-09-22. Status unknown since: see agent-config TODO.md ("ESPN 403 for scripts still true?").

- `site.api.espn.com/apis/site/v2/sports/football/nfl/{scoreboard,summary?event=}` returned HTTP 403 (Server: AkamaiGHost, "Access Denied") from Python urllib with a plain UA, and again with full Chrome-style headers. Owner's own browser loads the same URLs from the same IP.
- sample-api production clients use only the fantasy endpoints (`apis/v3/games/ffl`, `apis/fantasy/v2/.../news`), which work with plain `requests`.
- 2026-09-28: Owner's browser on worker-app-three.vercel.app fetched the scoreboard cross-origin with 200, so the page can read ESPN directly. Headless Playwright from this machine gets "Failed to fetch" even with a desktop UA, so local tests must use fixtures.

Rules:
- Do not plan the Live tab's play-by-play or clips on a scripted fetch of the site API without first finding a path that passes (a real browser context, or another source).
- After a 403, no retries for 15 minutes, and say so.
