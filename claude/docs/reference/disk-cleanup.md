# Disk cleanup and the project timeline

Read this when a drive is low on space or Owner asks to clear captures, worktrees or temp files. Agent leftovers fill the disk faster than anything else: on 2026-12-22 captures, project copies and temp files held about 370 GB, and one project added 95 GB of worktrees in a day.

Report sizes first. Delete only what Owner has approved in this conversation.

## Captures: save a timeline, then clear

Owner's decision, 2026-12-23: keep a small set that shows how each project progressed. Do not keep every screenshot, and do not move the full store to another drive.

1. **Pick.** Choose first versions, big changes and final looks for each project. The first set was 214 pictures and 24 videos (0.9 GB) from about 357,000 files. Skip near-duplicates, diffs, crops, test close-ups and private material.
2. **Build.** Copy, never move, into `Project Timeline/<Project>/Pictures` and `/Videos` on a drive with room. Name files `YYYY-MM-DD Plain title.ext`. Add one overview picture per project. Compare hashes with the originals.
3. **Upload.** First confirm the signed-in Drive account (see "Uploading to Google Drive" below). Then add the new files to the "Project Timeline" folder in Owner's Google Drive, in the matching project folders. Keep sharing Restricted.
4. **Check.** Open each Drive folder and match every file in the new set by name and displayed size. A matching count is not enough, because older files can hide a missing one. An upload that has only started does not count.
5. **Clear.** Delete captures older than 7 days from `~/.agent-land/captures`, after Owner approves. Do not start until step 4 passes.

Always keep the items below. If the ledger or the mount list cannot be read, stop and delete nothing.

- the whole folder of any capture named by a ledger item that is not landed or dropped
- any folder the shared local server mounts (`~/.agents/devserver/mounts.json`), since these are playable builds
- notes, patches, Git bundles and Blender files, which may be the only copy

## Uploading to Google Drive

Use the T3 Code preview browser at `https://drive.google.com`, where Owner is already signed in (verified 2026-12-23). Codex has no Drive plugin, so checking only for a plugin gives a wrong "no access" answer. Owner prefers Codex for this job.

Follow this order:

1. If Drive asks for a sign-in, stop and let Owner do it.
2. Before any upload, confirm the signed-in account is the one Owner named, by its address in the account menu. Storage size alone does not identify it. If unsure, stop and ask. Keep the address out of repos and reports.
3. Use New > Folder upload. The file picker call can time out after the upload has started, so check Drive before retrying.

## Worktrees and temp files

The hourly `worktree-sweep` job already removes finished worktrees on Windows and macOS under its own rules ([scheduled jobs](scheduled-jobs.md)). Read `~/.agent-jobs/worktree-sweep.json` for what it kept and why. The steps below are for a manual cleanup.

- **Worktrees:** remove with `git worktree remove`, without `--force`. First check that there are no uncommitted, untracked or ignored files, that the commit is on a branch in the main repo, that no Git operation is in progress, and that no running thread or open ledger item uses it. Save a list of folder, branch and commit.
- **Temp:** clear only folders at least 3 days old that no process uses. Check every clone inside for commits or edits that exist nowhere else.
- **Package caches:** use `npm cache clean --force` and `python -m pip cache purge` when no install is running.
- **Do not judge by name.** A large file called `cache` can be an encrypted drive. Check what uses it.
