#!/usr/bin/env bash
projects_dir=Projects
github_dir=Github
# Tests for git-land.sh against a throwaway bare origin. Never touches a real remote.
#   bash scripts/test_git_land.sh      -> prints PASS/FAIL per case, exits non-zero on a failure
set -uo pipefail

land="$(cd "$(dirname "$0")" && pwd)/git-land.sh"
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
fails=0
# Every land in this file logs here, never to the real ~/.agent-timelog.
export AGENT_TIMELOG="$root/lands.jsonl"
unset AGENT_LAND_RUN AGENT_LAND_TIMER

g() { git -c core.hooksPath=/dev/null -c user.name=t -c user.email=t@t "$@"; }
check() { if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1 (want $2, got $3)"; fails=$((fails+1)); fi; }

g init --quiet --bare -b main "$root/origin.git"
g clone --quiet "$root/origin.git" "$root/main" 2>/dev/null
g -C "$root/main" commit --quiet --allow-empty -m base
g -C "$root/main" push --quiet origin main

# 1. Lands from a linked worktree while the main checkout holds main.
g -C "$root/main" worktree add --quiet -b feat "$root/wt" main
echo a > "$root/wt/a.txt"
g -C "$root/wt" add a.txt
g -C "$root/wt" commit --quiet -m feat
out="$(g -C "$root/wt" rev-parse HEAD)"
(cd "$root/wt" && bash "$land" >/dev/null 2>&1); rc=$?
check "lands from a worktree" 0 "$rc"
check "origin/main is the feature" "$out" "$(g -C "$root/origin.git" rev-parse main)"
check "main checkout fast-forwarded" "$out" "$(g -C "$root/main" rev-parse HEAD)"
g -C "$root/main" rev-parse --verify --quiet feat >/dev/null; check "branch deleted" 1 "$?"

# 2. Refuses a branch that does not contain origin/main (someone landed first).
g -C "$root/main" worktree add --quiet -b stale "$root/wt2" main
g -C "$root/main" worktree add --quiet -b other "$root/wt3" main
echo b > "$root/wt3/b.txt"; g -C "$root/wt3" add b.txt; g -C "$root/wt3" commit --quiet -m other
(cd "$root/wt3" && bash "$land" >/dev/null 2>&1)
echo c > "$root/wt2/c.txt"; g -C "$root/wt2" add c.txt; g -C "$root/wt2" commit --quiet -m stale
(cd "$root/wt2" && bash "$land" >/dev/null 2>&1); rc=$?
check "behind origin exits 3" 3 "$rc"
check "stale branch kept" 0 "$(g -C "$root/main" rev-parse --verify --quiet stale >/dev/null; echo $?)"

# 3. Refuses from main, and with uncommitted tracked changes.
(cd "$root/main" && bash "$land" >/dev/null 2>&1); check "on main exits 1" 1 "$?"
g -C "$root/wt2" rebase --quiet origin/main
echo dirty >> "$root/wt2/c.txt"
(cd "$root/wt2" && bash "$land" >/dev/null 2>&1); check "dirty exits 1" 1 "$?"
g -C "$root/wt2" checkout --quiet -- c.txt

# 4. With main held by no worktree, the local main ref still moves.
g -C "$root/main" checkout --quiet --detach
(cd "$root/wt2" && bash "$land" >/dev/null 2>&1); check "lands with main unheld" 0 "$?"
check "local main ref moved" "$(g -C "$root/origin.git" rev-parse main)" "$(g -C "$root/main" rev-parse main)"

# 5. A dirty checkout holding main: the land still succeeds, with a warning, and the dirty
#    file is left alone.
g -C "$root/main" checkout --quiet main
g -C "$root/main" merge --quiet --ff-only origin/main
g -C "$root/main" worktree add --quiet -b touch "$root/wt4" main
echo new > "$root/wt4/a.txt"; g -C "$root/wt4" commit --quiet -am touch
echo local > "$root/main/a.txt"
err="$(cd "$root/wt4" && bash "$land" 2>&1 >/dev/null)"; rc=$?
check "dirty holder still lands" 0 "$rc"
check "dirty holder warned" 1 "$(case "$err" in (*"could not fast-forward"*) echo 1;; (*) echo 0;; esac)"
check "dirty file untouched" local "$(cat "$root/main/a.txt")"
g -C "$root/main" checkout --quiet -- a.txt

# 6. A lost race: origin moved after our fetch. Simulated by pushing to a copy of origin that
#    is one commit ahead (pushurl), while fetches still read the old one: exit 2, branch kept.
g -C "$root/main" worktree add --quiet -b race "$root/wt5" origin/main
echo r > "$root/wt5/r.txt"; g -C "$root/wt5" add r.txt; g -C "$root/wt5" commit --quiet -m race
g clone --quiet --bare "$root/origin.git" "$root/ahead.git"
g clone --quiet "$root/ahead.git" "$root/other" 2>/dev/null
g -C "$root/other" commit --quiet --allow-empty -m "someone else"
g -C "$root/other" push --quiet origin main
g -C "$root/main" config remote.origin.pushurl "$root/ahead.git"
(cd "$root/wt5" && bash "$land" >/dev/null 2>&1); rc=$?
check "lost race exits 2" 2 "$rc"
check "branch kept after a lost race" 0 "$(g -C "$root/main" rev-parse --verify --quiet race >/dev/null; echo $?)"

# 7. A push that fails for another reason is not a race: exit 4, so the caller does not rebase
#    and retry. A remote hook that declines, then an unreachable remote.
g -C "$root/main" config --unset remote.origin.pushurl
printf '#!/bin/sh\nexit 1\n' > "$root/origin.git/hooks/pre-receive"
chmod +x "$root/origin.git/hooks/pre-receive"
# A global core.hooksPath would hide the bare repo's own hooks folder; point it back.
g -C "$root/origin.git" config core.hooksPath "$root/origin.git/hooks"
(cd "$root/wt5" && bash "$land" >/dev/null 2>&1); check "declined by a hook exits 4" 4 "$?"
g -C "$root/main" config remote.origin.pushurl "$root/no-such-remote.git"
(cd "$root/wt5" && bash "$land" >/dev/null 2>&1); check "unreachable remote exits 4" 4 "$?"
g -C "$root/main" config --unset remote.origin.pushurl
check "branch kept after a failed push" 0 "$(g -C "$root/main" rev-parse --verify --quiet race >/dev/null; echo $?)"

# 8. The time log. Sections 1-7 made 4 good lands and 7 refusals or failures: only the
#    good lands may have written a line.
g -C "$root/origin.git" config --unset core.hooksPath
rm -f "$root/origin.git/hooks/pre-receive"
log="$AGENT_TIMELOG"
nlines() { if [ -f "$log" ]; then wc -l < "$log" | tr -d ' '; else echo 0; fi; }
# jf <field>: that field of the newest log line, as python prints it.
jf() { tail -n 1 "$log" | python -c 'import json,sys; print(json.load(sys.stdin)[sys.argv[1]])' "$1"; }
# lb <branch> <message> <file>...: a branch off origin/main that adds the files, then land it.
lb() {
  b="$1"; m="$2"; shift 2
  g -C "$root/main" worktree add --quiet -b "$b" "$root/w-$b" origin/main
  for f in "$@"; do mkdir -p "$root/w-$b/$(dirname "$f")"; echo "$b" > "$root/w-$b/$f"; done
  g -C "$root/w-$b" add .
  g -C "$root/w-$b" commit --quiet -m "$m"
  (cd "$root/w-$b" && bash "$land" >/dev/null 2>&1)
}
check "refusals and failures wrote nothing" 4 "$(nlines)"

# 8a. A good land appends exactly one valid line with every field.
printf 'a\nb\nc\n' > "$root/wt5/ref.py"
g -C "$root/wt5" add ref.py; g -C "$root/wt5" commit --quiet -m ref
(cd "$root/wt5" && bash "$land" >/dev/null 2>&1); check "good land exits 0" 0 "$?"
check "good land appends one line" 5 "$(nlines)"
check "line is a JSON object with every field" "branch,commits,deletions,files,insertions,kind,landed,minutes,repo,repo_id,result,start" \
  "$(tail -n 1 "$log" | python -c 'import json,sys; print(",".join(sorted(json.load(sys.stdin))))')"
check "branch field" race "$(jf branch)"
check "repo field is the main checkout's name" main "$(jf repo)"
check "landed is ISO 8601 UTC" 1 "$(jf landed | grep -cE '^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:]{8}Z$')"
check "minutes is small and not negative" 1 "$(jf minutes | python -c 'import sys; m=float(sys.stdin.read()); print(int(0 <= m < 5))')"
check "both commits counted" 2 "$(jf commits)"
check "kind of a .py branch" code "$(jf kind)"

# 8b. Counts come from origin/main...HEAD; the start is the branch's creation, 2 hours back.
hours_ago() {
  python -c 'import datetime as d, sys; sys.stdout.write((d.datetime.now(d.timezone.utc) - d.timedelta(hours=int(sys.argv[1]))).strftime("%Y-%m-%dT%H:%M:%SZ"))' "$1"
}
two_h_ago="$(hours_ago 2)"
GIT_COMMITTER_DATE="$two_h_ago" g -C "$root/main" worktree add --quiet -b counts "$root/wt6" origin/main
printf 'a\nB\nc\nd\n' > "$root/wt6/ref.py"
g -C "$root/wt6" commit --quiet -am edit
echo n > "$root/wt6/n.py"; g -C "$root/wt6" add n.py; g -C "$root/wt6" commit --quiet -m new
(cd "$root/wt6" && bash "$land" >/dev/null 2>&1)
check "commits counted" 2 "$(jf commits)"
check "files counted" 2 "$(jf files)"
check "insertions counted" 3 "$(jf insertions)"
check "deletions counted" 1 "$(jf deletions)"
check "minutes runs from branch creation" 1 "$(jf minutes | python -c 'import sys; m=float(sys.stdin.read()); print(int(119 <= m <= 121))')"
check "start is the creation time" "${two_h_ago%:*}" "$(jf start | cut -c1-16)"

# 8c. With the reflog gone, the start falls back to the first commit's author date.
g -C "$root/main" worktree add --quiet -b noreflog "$root/wt7" origin/main
echo z > "$root/wt7/z.py"; g -C "$root/wt7" add z.py
GIT_AUTHOR_DATE="$(hours_ago 3)" g -C "$root/wt7" commit --quiet -m old
g -C "$root/main" reflog expire --expire=now --all
(cd "$root/wt7" && bash "$land" >/dev/null 2>&1)
check "fallback start is the first commit's author date" 1 \
  "$(jf minutes | python -c 'import sys; m=float(sys.stdin.read()); print(int(179 <= m <= 181))')"

# 8d. A failed land appends nothing, even when it got as far as the gather step.
before="$(nlines)"
g -C "$root/main" worktree add --quiet -b late "$root/wt8" origin/main
echo l > "$root/wt8/l.py"; g -C "$root/wt8" add l.py; g -C "$root/wt8" commit --quiet -m late
lb ahead "ahead" ahead.py
(cd "$root/wt8" && bash "$land" >/dev/null 2>&1); check "late branch exits 3" 3 "$?"
check "only the land that succeeded logged" $((before + 1)) "$(nlines)"

# 8e. An unwritable log path never fails a land: it warns and the branch still lands.
g -C "$root/wt8" rebase --quiet origin/main
echo file > "$root/not-a-dir"
err="$(cd "$root/wt8" && AGENT_TIMELOG="$root/not-a-dir/lands.jsonl" bash "$land" 2>&1 >/dev/null)"; rc=$?
check "unwritable log still exits 0" 0 "$rc"
check "unwritable log warned" 1 "$(case "$err" in (*"time log"*) echo 1;; (*) echo 0;; esac)"
check "branch landed despite the log" "$(g -C "$root/wt8" rev-parse HEAD)" "$(g -C "$root/origin.git" rev-parse main)"

# 8f. Kind: a trailer wins over the paths, lowercased; otherwise inferred from the paths.
lb k1 $'trailer\n\nKind: Docs' code.py;                        check "Kind trailer wins" docs "$(jf kind)"
lb k2 "md only" README.md notes.md;                             check "all .md is docs" docs "$(jf kind)"
lb k3 "docs dir" docs/guide.txt;                                check "under docs/ is docs" docs "$(jf kind)"
lb k4 "tests" test_a.py b_test.go c.test.js d.spec.ts;          check "test files are tests" tests "$(jf kind)"
lb k5 "tests dir" tests/fixture.json;                           check "under tests/ is tests" tests "$(jf kind)"
lb k6 "mixed" README.md src/app.py;                             check "docs plus code is code" code "$(jf kind)"
lb k7 "tests plus code" test_a.py app.py;                       check "tests plus code is code" code "$(jf kind)"

# 9. The stale-base guard. A soft-reset squash on a branch cut before main moved still contains
#    origin/main, so only stale_base.py sees that it deletes a file main gained. From its
#    ENFORCE_FROM date that stops the land (exit 5, branch kept); before it, a warning and the land goes on.
g -C "$root/main" worktree add --quiet -b stale9 "$root/wt9" origin/main
lb main9 "main moves on" m9.txt
echo s > "$root/wt9/s9.txt"; g -C "$root/wt9" add s9.txt; g -C "$root/wt9" commit --quiet -m work
g -C "$root/wt9" reset --quiet --soft origin/main
g -C "$root/wt9" commit --quiet -m squash
before_main="$(g -C "$root/origin.git" rev-parse main)"
(cd "$root/wt9" && STALE_BASE_TODAY=2026-12-07 bash "$land" >/dev/null 2>&1); check "stale squash exits 5 once enforced" 5 "$?"
check "nothing landed when refused" "$before_main" "$(g -C "$root/origin.git" rev-parse main)"
check "stale branch kept" 0 "$(g -C "$root/main" rev-parse --verify --quiet stale9 >/dev/null; echo $?)"
err="$(cd "$root/wt9" && STALE_BASE_TODAY=2026-12-06 bash "$land" 2>&1 >/dev/null)"; rc=$?
check "stale squash lands while only a warning" 0 "$rc"
check "the warning names the guard" 1 "$(case "$err" in (*"stale-base WARNING"*) echo 1;; (*) echo 0;; esac)"
check "branch landed despite the warning" "$(g -C "$root/wt9" rev-parse HEAD)" "$(g -C "$root/origin.git" rev-parse main)"

# 9b. A guard that crashes never blocks a land: it warns and the branch lands.
printf 'import sys\nsys.exit(7)\n' > "$root/crash.py"
g -C "$root/main" worktree add --quiet -b crash9 "$root/wt10" origin/main
echo c > "$root/wt10/c9.txt"; g -C "$root/wt10" add c9.txt; g -C "$root/wt10" commit --quiet -m crash
err="$(cd "$root/wt10" && STALE_BASE="$root/crash.py" bash "$land" 2>&1 >/dev/null)"; rc=$?
check "crashing guard still lands" 0 "$rc"
check "crashing guard warned" 1 "$(case "$err" in (*"could not run (exit 7)"*) echo 1;; (*) echo 0;; esac)"

# 9c. An installed alias runs a temporary copy of git-land.sh. The canonical checkout
# must supply its guard before the legacy checkout does, even in a home with spaces.
guard_home="$root/home with spaces"
canonical="$guard_home/$projects_dir/flowstate/scripts"
legacy="$guard_home/$github_dir/agent-config/scripts"
mkdir -p "$canonical" "$legacy"
cp "$land" "$root/alias-copy.sh"
printf 'import sys\nprint("canonical guard invoked")\nsys.exit(5)\n' > "$canonical/stale_base.py"
cp "$root/crash.py" "$legacy/stale_base.py"
g -C "$root/main" worktree add --quiet -b installed9 "$root/wt11" origin/main
g -C "$root/wt11" commit --quiet --allow-empty -m installed
before_main="$(g -C "$root/origin.git" rev-parse main)"
err="$(cd "$root/wt11" && HOME="$guard_home" STALE_BASE= bash "$root/alias-copy.sh" 2>&1)"; rc=$?
check "canonical guard invoked" 1 "$(case "$err" in (*"canonical guard invoked"*) echo 1;; (*) echo 0;; esac)"
check "installed guard exits 5" 5 "$rc"
check "installed guard refusal leaves origin unchanged" "$before_main" "$(g -C "$root/origin.git" rev-parse main)"
mv "$canonical/stale_base.py" "$legacy/stale_base.py"
(cd "$root/wt11" && HOME="$guard_home" STALE_BASE= bash "$root/alias-copy.sh" >/dev/null 2>&1)
check "legacy guard still exits 5 without the canonical checkout" 5 "$?"
check "legacy guard refusal leaves origin unchanged" "$before_main" "$(g -C "$root/origin.git" rev-parse main)"

echo "$fails failure(s)"
exit "$fails"
