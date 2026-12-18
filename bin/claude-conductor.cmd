@echo off
rem Alias kept for old habits and scripts: claude-conductor <repo | full path> is claude-lead.
call "%~dp0claude-lead.cmd" %*
exit /b %ERRORLEVEL%
