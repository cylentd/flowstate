@echo off
rem Claude Code session that leads one repo: claude-lead <repo | full path>
rem A bare name means %USERPROFILE%\Github\<name>, else %USERPROFILE%\Projects\<name>; a path (V:\Comfy\story_studio) is used as is,
rem and the repo name is its last folder. Sets CLAUDE_CONDUCTOR (name) and CLAUDE_CONDUCTOR_PATH
rem (folder), the stored env names, so the SessionStart hook (conductor-context.py) injects the ledger brief and visions,
rem and starts from %USERPROFILE%\Github (multi-repo launch point).
rem A .cmd on PATH, not a profile function, so CMD and PowerShell both find it.
if "%~1"=="" goto usage
setlocal
set "ARG=%~1"
rem A path contains a drive colon or a slash; a bare name contains neither.
set "ISPATH="
if not "%ARG::=%"=="%ARG%" set "ISPATH=1"
if not "%ARG:\=%"=="%ARG%" set "ISPATH=1"
if not "%ARG:/=%"=="%ARG%" set "ISPATH=1"
if defined ISPATH (
  set "REPO_PATH=%~f1"
  set "REPO_NAME=%~nx1"
) else (
  set "REPO_PATH=%USERPROFILE%\Github\%~1"
  if not exist "%USERPROFILE%\Github\%~1\" if exist "%USERPROFILE%\Projects\%~1\" set "REPO_PATH=%USERPROFILE%\Projects\%~1"
  set "REPO_NAME=%~1"
)
if not exist "%REPO_PATH%\" (
  echo claude-lead: no repo folder %REPO_PATH%
  endlocal
  goto usage
)
set "CLAUDE_CONDUCTOR=%REPO_NAME%"
set "CLAUDE_CONDUCTOR_PATH=%REPO_PATH%"
set "LEAD_NAME=lead-%REPO_NAME%"
rem Fan-out is one level deep: the harness refuses a worker's own Agent call (docs: sub-agents,
rem nesting since v2.1.219, default depth 3; 1 means only the main thread spawns). Verified 2026-10-07.
set "CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1"
cd /d "%USERPROFILE%\Github"
rem The opening prompt greets once per launch (lead skill, section 0); a resume never re-sends it.
rem Opus for sizing and routing judgment. Compaction at 200k: a Lead restarts at about 85k after
rem one, so 120k left 35k of room and would loop (measured 2026-11-19). fresh-start-guard.py holds the
rem prompt at 150k or 190k first, so /clear (restart at 64k) is the normal exit and this is the backstop.
rem One session ran 22% of a week's usage at a 196k median context. Needs claude 2.1.221+.
claude --name "%LEAD_NAME%" --model opus --effort medium --autocompact 200000 "/lead greet"
endlocal
exit /b %ERRORLEVEL%
:usage
echo Usage: claude-lead ^<repo^>        (a folder under %USERPROFILE%\Github or \Projects)
echo        claude-lead ^<full path^>   (a repo anywhere, e.g. V:\Comfy\story_studio)
exit /b 1
