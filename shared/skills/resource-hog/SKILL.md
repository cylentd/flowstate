---
name: resource-hog
description: Find what is eating CPU or memory on this Windows machine and say which processes to stop. One read-only snapshot script measures live CPU, lifetime CPU, private memory (commit), paged-out memory, and duplicate command lines (orphans), then the skill names the culprits and asks before killing anything.
when_to_use: >-
  "/resource-hog", "something is eating my CPU", "my PC is slow", "fans are loud",
  "what's using my memory/RAM", "why is my computer laggy", "find orphan processes".
  Not for profiling code inside one app or for Linux/macOS.
---

Read-only until the user says which processes to stop.

## 1. Snapshot

Run the script once (it samples CPU for 3 s):

```powershell
& "$HOME\.claude\skills\resource-hog\scripts\snapshot.ps1"
```

Flags: `-SampleSeconds 10` for bursty load, `-Top 20` for longer tables. Run it again only to confirm a fix; never loop it.

## 2. Read it

| Signal | Meaning |
|---|---|
| `CpuNowPct` ≥ 100 | One full core busy right now. Sum across cores, so 200 = two cores. |
| `CpuMinPerH` ≥ 30 | Burned half a core or more for its whole life: a spin loop, not a spike. |
| `PrivMB` ≫ `WsMB` | Memory committed but paged out. Costs pagefile and Memory Compression, not live RAM. |
| Commit used > RAM, Compress > 2 GB | Real memory pressure. Rank by `PrivMB`, not `WsMB`. |
| Duplicate command line, oldest one busy or huge | Orphan: a copy that outlived its launcher. Only one copy should own the port. |
| chrome `--type=gpu-process` with `warp` in its command line | WebGL rendered on the CPU (software). A WebGL tab is the cost, not Chrome itself. |

Before calling a duplicate an orphan, check its parent: `Get-CimInstance Win32_Process -Filter "ProcessId=<parent>"`. No parent, or a parent that is a dead launcher, means orphan. Multiple `claude.exe` with matching `bun server.ts` / discord plugin copies are separate live sessions, one set per session; they are not orphans.

## 3. Known repeat offenders on this machine

Check these first; each has bitten before.

- **`pythonw serve.py`** (media-app): copies pile up, and one old copy can spin at ~2 cores with 60+ threads. Keep the newest copy that owns the port, if any; stop the rest.
- **ComfyUI `python.exe main.py`** on `V:\Comfy`: holds ~14 GB commit after a generation, mostly paged out. Stopping it frees commit; restart it when needed.
- **`agent-browser-win32-x64.exe`** daemon and its headless Chrome (`.agent-browser\browsers\chrome-*`): leak when a session or subagent never closes. Since 2026-10-02 `install.ps1` sets `AGENT_BROWSER_IDLE_TIMEOUT_MS` (15 min), so both exit on their own; leftovers mean the variable is missing (`install.ps1 -Check`) or the daemon predates it. Clean up with `agent-browser close --all`. Never stop only the daemon: its Chrome lives on as an orphan. Stop the Chrome tree too (`taskkill /T /F /PID <chrome pid>`).
- **`tail.exe -f .../watch.log`**: one per TCG watcher terminal ever opened. Cheap each, but they never exit.

## 4. Report, then ask

Lead with the culprit. One table, worst first, at most 5 rows:

| Process | PID | Problem | Cost | Safe to stop? |

Cost is cores or GB, as a number. "Safe to stop" says what breaks: nothing (orphan), a session, unsaved work.

Then one `AskUserQuestion` (multiSelect) listing the stoppable PIDs. Never stop a process without a yes in this conversation: a killed process can lose unsaved work. On yes, one call per PID:

```powershell
Stop-Process -Id <pid> -Confirm:$false
```

Rerun the snapshot and show the before/after line for CPU and commit.

If a culprit comes from a bug in a repo under `~/Github` (a server that never exits, a leak), name the repo and the evidence, and offer to fix it as a separate task.
