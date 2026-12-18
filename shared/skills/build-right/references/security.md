# Security per boundary

The long form of SKILL.md section 6. Seven checklist items, one section each, in SKILL.md's order. Directory names are `core/ adapters/ app/ contracts/` from section 2.

## Secrets never in the repo

### Boundary
Nowhere in `core/ adapters/ app/ contracts/`. Secrets live in env or a credential store, read once at the `app` entry point and passed down. `.gitignore` keeps a file out of a future commit; it does not remove one already tracked and does not stop a paste into a tracked file.

### Check
```bash
git log --all -p | grep -En "(AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{36}|-----BEGIN [A-Z ]*PRIVATE KEY-----)"
git diff <base>...HEAD | grep -Ein "(password|secret|token|api_key)\s*[=:]\s*['\"][^'\"]{8,}"
```
Run the second at the land gate, on the branch diff. The first is a one-time sweep on an existing repo (`scripts/audit.py`).

### Incident
None recorded on this machine. Generic failure: a key committed once stays in history even after a later commit deletes it, so rotation, not deletion, is the fix.

## Every external input validated in the adapter, not the caller

### Boundary
`adapters/`. One module per external thing owns the shape check for what that thing returns. `core` and `app` trust the adapter's return type completely; they never re-check a field that crossed the boundary once already. Shape only. Authorization is decided at the app entry point every call, never cached from a prior boundary crossing.

### Check
A test that feeds the adapter a truncated or reshaped fixture and asserts it raises, not that the caller crashes downstream. Same mechanism as the contract check in `references/testing.md`.
```bash
grep -rLn "need(" adapters/   # adapter modules that never call the shape check
```

### Incident
None recorded on this machine. Generic failure: a caller that assumes the adapter already validated ends up trusting unvalidated data anyway, because someone added a second call site that skips the adapter.

## Injected data escaped

### Boundary
Wherever `app` or a `page-from-data` assembler writes data into a `<script>` block. See architecture.md, "Copy is data": the `</script>` trap is already latent anywhere data is injected that way.

### Check
(a) List serialize sites: `grep -rn "json.dumps\|JSON.stringify" app/ design/`.
(b) Read each site and confirm a `</` to `<\/` replace inside the same function.
A line that serializes into an inline `<script>` without that replace nearby is the miss.

### Incident
architecture.md, "Copy is data": `worker-app`, 2026-09-09. A hand-edited prose blob injected into an inline `<script>` blanks the page with no build error the moment a sentence contains `</`. Documented as latent, not yet triggered, on that repo.

## `subprocess` with arg lists, never `shell=True`

### Boundary
`adapters/`, wherever one shells out to a browser, a CLI tool, or an external process. `shell=True` turns any data that reaches the command line into code.

### Check
```bash
grep -rn "shell=True" --include=*.py .
```
Zero hits is the pass condition. Run at the land gate over the branch diff, not just the whole tree, so a new instance fails even if old ones haven't been cleaned up yet.

### Incident
None recorded on this machine. Generic failure: an argument built from user or scraped input (a filename, a search term) reaches a shell and is interpreted, not just passed.

## Scheduled jobs least-privilege and log what they wrote

### Boundary
`app/` entry points that a scheduler calls, plus the job declaration itself. On this machine that declaration is `scripts/jobs.ps1`: every job names a `Log` path and a `MaxLogAgeHours`, because a Windows scheduled task sits `Ready` with `LastTaskResult 0` whether or not its script did anything. The log's age, not the task's exit code, is the health signal `install.ps1 -Check` reads.

### Check
```powershell
Get-ScheduledTask | Where-Object { $_.Principal.RunLevel -eq "Highest" }
```
Any job that does not need admin should not run elevated. For the log-age signal itself: `install.ps1 -Check` (existing mechanism, not something to rebuild here).

### Incident
`scripts/jobs.ps1`, `agent-jobs-dashboard` job comment: the dashboard's own log is the page it regenerates, so if regeneration silently stops, `-Check` catches it within the hour. `TCG Restock Watch` job comment: it is a logon-persistent poller, not a cron job, and the comment warns that two copies would put two pollers on one IP, "how the Target 403 happened" (see next item), so the installer must check nothing is already running before starting a second instance.

## Dependencies pinned

### Boundary
Wherever the dependency manifest lives for the app type: `requirements.txt` / `pyproject.toml` for Python, `package.json` lockfile for node. Not a per-file concern; checked once per repo.

### Check
```bash
grep -vE "==|@[0-9]" requirements.txt   # any line without a pinned version
```
For node, an unpinned dependency shows as a caret/tilde range in `package.json` with no committed lockfile. `scripts/audit.py` reports unpinned deps as part of its existing-repo sweep.

### Incident
None recorded on this machine. Generic failure: an unpinned transitive dependency updates silently between two clean checkouts and changes behavior with no diff to review.

## A key scraped from a site's JS bundle is not yours

### Boundary
`adapters/`, at the point of adding auth for a new external host. This is a judgment call, not a lint rule, so the check is a question asked before the code is written, not after.

### Check
Before wiring any key or token found in a public JS bundle or page source into an adapter: is this the official, documented way to authenticate to this API? If not, name it to the user and get an explicit decision before it goes into a scheduled job. See `shared/live-apis.md`, "Diagnose from the response, not from the symptom", the rule and why it isn't yours to use unilaterally.

### Incident
See `shared/live-apis.md`, "Live APIs and websites" and "Discover the schema before guessing at requests": the 2026-09-06 Target incident, a dozen search calls in one minute against a single host, earned a 403 captcha on every Target endpoint for over twenty minutes. Not a scraped-key incident specifically, but the same section covers both: read the schema and the response before hitting a host harder, and don't treat a found credential as available for use.

## Web and API boundary additions

Apply these four checks whenever the repo serves HTTP routes, accepts user-supplied URLs, or uses a database (see `~/.agents/references/domains/security.md` for scanners, auth/sanitization libraries, and OWASP references):

- **Object-level authorization on every call (`app/`):** re-verify user ownership and role on every read and write. Never trust a client-supplied user ID, tenant ID, or role claim without checking it against the authenticated session.
- **Parameterized queries only (`adapters/`):** bind every dynamic value through the SQL driver or query builder. Never interpolate strings into SQL, and pass untrusted rich HTML through `DOMPurify` before rendering.
- **SSRF guard on user-supplied URLs (`adapters/`):** allowlist `https`, resolve DNS before connecting, and reject loopback, private, and cloud-metadata IP ranges (`127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.169.254`, `::1`).
- **Session cookies and HTTP headers (`app/`):** set `HttpOnly`, `Secure`, and `SameSite=Lax` (or `Strict`) on session cookies, send `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, and `Strict-Transport-Security`, and rate-limit auth and webhook endpoints.

## Land gate

`/security-review` runs on the branch diff at the land gate (SKILL.md section 8). It reviews what changed in this branch: new code paths, new external calls, new data flows, secrets in the diff, injection risk in new code.

It does not check:
- Whether a scheduled job is actually running least-privilege, or whether its log is fresh, that's `install.ps1 -Check` against `scripts/jobs.ps1`, not a diff review.
- Whether an env file or credential store on disk holds something it shouldn't, a diff review sees what's committed, not what's sitting in `.env` uncommitted or in a credential manager.
- Whether a scheduled-task's Windows permissions (run level, principal) match least-privilege, that's a machine-state check, not a code check.

UI work also runs `/web-design-guidelines` in the same land gate pass, alongside `/security-review`, whenever the branch touches `app/` or `design/` rendering.

Two things to check by hand that neither tool sees: whether a job declared in `scripts/jobs.ps1` this session is actually registered and running (`install.ps1 -Check`, not assumed from the file diff), and whether a new adapter's auth method is the documented one for that API, not one lifted from a JS bundle (see "A key scraped from a site's JS bundle" above, this is a decision, not a scan result).

## Secret patterns

The patterns `scripts/audit.py` greps for, and this doc's own checks use the same list so the two agree:

| Pattern | Regex |
|---|---|
| AWS access key | `AKIA[0-9A-Z]{16}` |
| OpenAI-style key | `sk-[A-Za-z0-9]{20,}` |
| GitHub token | `ghp_[A-Za-z0-9]{36}` |
| Private key block | `-----BEGIN [A-Z ]*PRIVATE KEY-----` |
| Assignment to a secret-shaped name (case-insensitive) | `(password\|secret\|token\|api_key)\s*[=:]\s*['"][^'"]{8,}` |
