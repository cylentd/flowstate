# Shared Flowstate jobs, declared once. Dot-sourced by install.ps1
# (which registers and checks them) and by jobs-dashboard.ps1 (which renders them).
# Defining it here rather than inside install.ps1 means the dashboard cannot drift
# out of sync with what is actually installed.
#
# Owner decides who registers a job. "agent-config" jobs are registered by
# install.ps1. A job a project owns keeps its own installer -- a project owns its
# own agentic files -- and is only verified, never re-registered from here.
#
# MaxLogAgeHours is the check that earns its keep: a task sits "Ready" with
# LastTaskResult 0 whether or not its script did anything, so a log that stopped
# moving is the only honest failure signal.
#
# Group is the heading the dashboard files the job under. LogFilter narrows a log
# directory that several jobs share to this job's own files; without it, a busy
# neighbour (news-scan writes every 10 min) keeps a dead job's log looking fresh.
#
# Retry says job-doctor.ps1 may re-run this job after a failed run. It is opt-in per
# job, not a default: a retry of a job that posts to Discord posts twice, and a second
# copy of a poller puts two of them on one IP. Safe means idempotent and silent --
# re-fetch, re-test, commit or push only when something actually changed.

# Jobs run their scripts from ~/.agent-config-code, a detached copy that run-job.ps1 moves to
# origin/main before every run -- never from <FLOWSTATE_HOME>, whose branch belongs to whichever
# session is working there (2026-09-24: a skill branch, so a landed job fix never reached the job).
# install.ps1 registers each job as run-job.ps1 <Script> <Arguments>.
$JobsHome = $env:USERPROFILE
$JobsCheckout = if ($env:FLOWSTATE_HOME) { $env:FLOWSTATE_HOME } else { Join-Path $JobsHome (Join-Path "Projects" "flowstate") }
$JobsRepo = "$JobsHome\.agent-config-code"

$Jobs = @(
    @{
        Name = "weekly-review-rollup"; Owner = "agent-config"; Group = "This machine"
        Script = "python"; WorkDir = $JobsRepo
        Arguments = "`"$JobsRepo\shared\skills\flowstate\scripts\review_rollup.py`" --log `"$JobsHome\.agent-jobs\weekly-review-rollup.log`""
        Day = "Monday"; At = "9:15AM"
        Log = "$JobsHome\.agent-jobs\weekly-review-rollup.log"; MaxLogAgeHours = 192; Retry = $true  # magic-ok: weekly freshness budget
        Blurb = "Counts reviewer FAILs and files one lint proposal for the top repeating reason."
    },
    @{
        # Its own Retry is absent on purpose: a doctor that retries itself is a loop, and it
        # exits 0 even when a job stays sick, so its log age is the only signal it is alive.
        Name = "job-doctor"; Owner = "agent-config"; Group = "This machine"
        Script = "$JobsRepo\scripts\job-doctor.ps1"; WorkDir = $JobsRepo
        Day = @("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"); At = "9:30AM"
        Hidden = $true
        Log = "$JobsHome\.agent-jobs"; MaxLogAgeHours = 36; LogFilter = "doctor-*"
        Blurb = "Re-runs any job whose last run failed, so a fixed bug stops showing as broken."
    },
    @{
        # A land runs only the suites its diff selects (2026-11-01), so this is the net for a suite
        # the map in scripts/impact.json should have selected. 1:00 AM clears Tuesday's 2:00 week
        # turn at about 10 min. It exits non-zero on a failure, so the dashboard shows it and
        # job-doctor's 9:30 re-run tells a flake from a real break.
        Name = "full-regression"; Owner = "agent-config"; Group = "This machine"
        Script = "$JobsRepo\scripts\full-regression.ps1"; WorkDir = $JobsRepo
        Day = @("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"); At = "1:00AM"
        Hidden = $true
        Log = "$JobsHome\.agent-jobs"; MaxLogAgeHours = 36; LogFilter = "full-regression-*"  # magic-ok: same as job-doctor, a daily job
        Blurb = "1am: runs every agent-config test, so a suite a land skipped by mistake still fails within a day."
    },
    @{
        # Runs often, so it must be invisible: Hidden gives it an S4U principal, which
        # runs in session 0 where no console window can appear. That matters here more
        # than anywhere else -- a visible console every 15 minutes is exactly the
        # nuisance the CREATE_NO_WINDOW fix in inventory-demo-watch removed.
        #
        # Its Log is the dashboard itself. The page's own mtime is the freshness
        # signal, so if regeneration silently stops, -Check says so within the hour.
        Name = "agent-jobs-dashboard"; Owner = "agent-config"; Group = "This machine"
        Script = "$JobsRepo\scripts\jobs-dashboard.ps1"; WorkDir = $JobsRepo
        EveryMinutes = 15; Hidden = $true
        Log = "$JobsHome\.agent-jobs\dashboard.html"; MaxLogAgeHours = 1
        Blurb = "Regenerates the local status console so the open tab is never far behind."
    },
    @{
        # One local web server for every project and session, http://127.0.0.1:8000/<mount>/
        # (2026-10-03). Sessions each used to start their own http.server on a port of their own
        # (8000, 8010, 8773 at once), so nobody knew which page lived where. This job does not serve
        # anything itself: it checks the server answers, starts it if not, and restarts it when main
        # has a newer devserver.py. Every 5 minutes caps an outage (a reboot, a kill) at 5 minutes.
        # Hidden is wscript in Owner's own logon session, not S4U, so the server can read his profile.
        # Retry is safe: every run is the same idempotent check.
        # Mac: launchd_jobs.py runs MacScript, the Python keeper; Windows runs Script.
        Name = "devserver"; Owner = "agent-config"; Group = "This machine"; Mac = $true
        Script = "$JobsRepo\scripts\devserver.ps1"; WorkDir = $JobsRepo
        MacScript = "$JobsRepo\scripts\devserver_keeper.py"
        EveryMinutes = 5; Hidden = $true
        Log = "$JobsHome\.agent-jobs\devserver.log"; MaxLogAgeHours = 2; Retry = $true
        Blurb = "Keeps the shared dev server up on 127.0.0.1:8000, one URL prefix per project."
    },
    @{
        Name = "coordinator-idle-wake"; Owner = "agent-config"; Group = "This machine"
        Script = "python"; Arguments = "`"$JobsRepo\scripts\coordinator_idle_wake.py`" --log `"$JobsHome\.agent-jobs\coordinator-idle-wake.log`" --wake"; WorkDir = $JobsRepo
        EveryMinutes = 20; Hidden = $true  # magic-ok: Coordinator idle wake interval for #1606
        Log = "$JobsHome\.agent-jobs\coordinator-idle-wake.log"; MaxLogAgeHours = 1
        Blurb = "Wakes the owning project Orchestrator once per stalled or stopped Lead rotation, or the EA if the Orchestrator is stuck."
    },
    @{
        # Finished worktrees were never removed: on 2026-11-20 demo-app had 124 (~3 GB each) and filled
        # the C drive. Hourly, it removes clean worktrees idle 6 h and snapshots dirty ones idle 24 h
        # to wip/<folder> first; ledger items, running processes and unknown ignored files keep one.
        # Hidden for the same reason as devserver. Retry is safe: a re-run finds the work already done.
        # Mac: launchd_jobs.py also registers it on macOS, from Name, Arguments and EveryMinutes.
        Name = "worktree-sweep"; Owner = "agent-config"; Group = "This machine"; Mac = $true
        Script = "python"; Arguments = "`"$JobsRepo\scripts\worktree_sweep.py`""; WorkDir = $JobsRepo
        EveryMinutes = 60; Hidden = $true  # magic-ok: hourly; the idle thresholds are 6 h and 24 h
        Log = "$JobsHome\.agent-jobs\worktree-sweep.log"; MaxLogAgeHours = 3; Retry = $true  # magic-ok: three missed hourly runs
        Blurb = "Removes finished git worktrees (clean after 6 h, dirty after 24 h, saved to a wip branch first) so they stop filling the disk."
    },
    @{
        # Added 2026-12-11: merges made outside a local land (remote merges, cloud PRs) left the live checkout behind origin/main.
        # Hourly, it fetches and fast-forwards a clean main; a skip prints LIVE CHECKOUT BEHIND in the log.
        # Retry is safe: a re-run is an idempotent fast-forward.
        Name = "live-checkout-sync"; Owner = "agent-config"; Group = "This machine"
        Script = "python"; Arguments = "`"$JobsRepo\scripts\live_checkout_sync.py`" --repo `"$JobsCheckout`" --log `"$JobsHome\.agent-jobs\live-checkout-sync.log`""; WorkDir = $JobsRepo
        EveryMinutes = 60; Hidden = $true  # magic-ok: hourly
        Log = "$JobsHome\.agent-jobs\live-checkout-sync.log"; MaxLogAgeHours = 3; Retry = $true  # magic-ok: three missed hourly runs
        Blurb = "Fast-forwards the live flowstate checkout to origin/main every hour so merges made elsewhere reach it."
    },
    @{
        # On 2026-11-26 the PC hit its commit limit (~54 GB = RAM + page file): Windows logged low
        # virtual memory from 04:57, apps failed from 05:03, services and winlogon crashed at 06:20 and
        # remote access was lost for 3 days. Every 5 min this warns on Discord at 85% commit and, at 90%,
        # stops ComfyUI and agent-browser Chrome, then reports before and after. It stops only matched
        # pids (taskkill without /T, so a stale parent pid cannot reach an unrelated process).
        # Retry is safe: a re-run re-measures, and the warning has its own one-hour cooldown.
        Name = "memory-watchdog"; Owner = "agent-config"; Group = "This machine"
        Script = "python"; Arguments = "`"$JobsRepo\scripts\memory_watchdog.py`""; WorkDir = $JobsRepo
        EveryMinutes = 5; Hidden = $true  # magic-ok: the 2026-11-26 warning window was ~80 min
        Log = "$JobsHome\.agent-jobs\memory-watchdog.log"; MaxLogAgeHours = 1; Retry = $true
        Blurb = "Warns on Discord when memory commit passes 85% and stops ComfyUI and agent-browser Chrome at 90%, before Windows crashes."
    },
    @{
        # Hidden is wscript in Owner's logon session, so its box reaches his desktop. Retry is safe:
        # a re-run compares against the same baseline and a finding is queued once.
        Name = "guard-watch"; Owner = "agent-config"; Group = "This machine"
        Script = "$JobsRepo\scripts\guard-watch.ps1"; WorkDir = $JobsRepo
        EveryMinutes = 15; Hidden = $true  # magic-ok: scans pause while a box is open, then catch up
        Log = "$JobsHome\.agent-guard\watch.log"; MaxLogAgeHours = 2; Retry = $true  # magic-ok: same as devserver
        Blurb = "Shows a box on any new SSH key, Startup item, scheduled task, Run key or SSH server, or if the firewall rule goes off."
    }
)
