#!/usr/bin/env bash
# Tests for git-hooks/pre-push. Calls the hook the way git does (remote name and URL as
# arguments, one line per ref on stdin) inside a throwaway repo. Never touches a real remote.
#   bash git-hooks/test_pre_push.sh    -> prints PASS/FAIL per case, exits non-zero on a failure
set -uo pipefail

hook="$(cd "$(dirname "$0")" && pwd)/pre-push"
root="$(mktemp -d)"
trap 'rm -rf "$root"' EXIT
fails=0
github="https://github.com/cylentd/example.git"
zero="0000000000000000000000000000000000000000"
unset LAND_VIA

g() { git -c core.hooksPath=/dev/null -c user.name=t -c user.email=t@t "$@"; }
commit() { g -C "$1" commit --quiet --allow-empty -m "$2"; g -C "$1" rev-parse HEAD; }

# hook_rc <repo> <url> <local sha> <remote ref> <remote sha> -> the hook's exit code, its stderr in $root/err
hook_rc() {
  (cd "$1" && printf 'refs/heads/x %s %s %s\n' "$3" "$4" "$5" | bash "$hook" origin "$2" 2>"$root/err")
}
check() { if [ "$2" = "$3" ]; then echo "PASS  $1"; else echo "FAIL  $1 (want $2, got $3)"; fails=$((fails+1)); fi; }
says() { if grep -qF -- "$2" "$root/err"; then echo "PASS  $1"; else echo "FAIL  $1 (no '$2' in: $(cat "$root/err"))"; fails=$((fails+1)); fi; }

# A repo with a land script: base, then a commit ahead of it, and a sibling that is not.
g init --quiet -b main "$root/gated"
mkdir -p "$root/gated/scripts"
echo '# land' > "$root/gated/scripts/land.ps1"
g -C "$root/gated" add scripts/land.ps1
base="$(commit "$root/gated" base)"
ahead="$(commit "$root/gated" ahead)"
g -C "$root/gated" checkout --quiet -b sibling "$base"
sibling="$(commit "$root/gated" sibling)"

# The same shape with no land script.
g init --quiet -b main "$root/plain"
pbase="$(commit "$root/plain" base)"
pahead="$(commit "$root/plain" ahead)"

hook_rc "$root/gated" "$github" "$ahead" refs/heads/main "$base"
check "main without the land marker is refused" 1 "$?"
says  "the refusal names land.ps1" "scripts/land.ps1"

LAND_VIA=land.ps1 hook_rc "$root/gated" "$github" "$ahead" refs/heads/main "$base"
check "main with the land marker passes" 0 "$?"

LAND_VIA=run-job.ps1 hook_rc "$root/gated" "$github" "$ahead" refs/heads/main "$base"
check "a scheduled job's marker passes" 0 "$?"

g -C "$root/gated" mv scripts/land.ps1 scripts/land.py
python_only="$(commit "$root/gated" python-only)"

hook_rc "$root/gated" "$github" "$python_only" refs/heads/main "$sibling"
check "a Python-only land script requires the marker" 1 "$?"
says  "the refusal names land.py" "scripts/land.py"

LAND_VIA=land.py hook_rc "$root/gated" "$github" "$python_only" refs/heads/main "$sibling"
check "a Python land marker passes" 0 "$?"

hook_rc "$root/plain" "$github" "$pahead" refs/heads/main "$pbase"
check "a repo with no land script needs no marker" 0 "$?"

LAND_VIA=land.ps1 hook_rc "$root/gated" "$github" "$sibling" refs/heads/main "$ahead"
check "a rewind of main is refused even with the marker" 1 "$?"
says  "a rewind reads as a lost race to git land" "(non-fast-forward)"

LAND_VIA=land.ps1 hook_rc "$root/plain" "$github" "$pbase" refs/heads/main "$pahead"
check "a rewind is refused in a repo with no land script" 1 "$?"

LAND_VIA=land.ps1 hook_rc "$root/gated" "$github" "$zero" refs/heads/main "$ahead"
check "deleting main is refused" 1 "$?"
says  "the refusal says delete" "delete"

LAND_VIA=land.ps1 hook_rc "$root/gated" "$github" "$ahead" refs/heads/main "1111111111111111111111111111111111111111"
check "a remote commit not fetched yet is refused" 1 "$?"
says  "an unknown remote commit reads as a lost race to git land" "(fetch first)"

LAND_VIA=land.ps1 hook_rc "$root/gated" "$github" "$ahead" refs/heads/main "$zero"
check "a first push of main passes with the marker" 0 "$?"

hook_rc "$root/gated" "$github" "$ahead" refs/heads/master "$base"
check "master is guarded like main" 1 "$?"

hook_rc "$root/gated" "$github" "$sibling" refs/heads/feature "$ahead"
check "a feature branch may rewind without the marker" 0 "$?"

hook_rc "$root/gated" "/tmp/throwaway/origin.git" "$sibling" refs/heads/main "$ahead"
check "a remote that is not GitHub is left alone" 0 "$?"

# Two refs in one push: a bad one fails the push even after a good one.
printf 'refs/heads/x %s refs/heads/feature %s\nrefs/heads/y %s refs/heads/main %s\n' "$ahead" "$base" "$ahead" "$base" \
  | (cd "$root/gated" && bash "$hook" origin "$github" 2>/dev/null)
check "any refused ref fails the whole push" 1 "$?"

# A job that pushes main directly must carry the marker, or its next run stops at the hook.
scripts_dir="$(dirname "$hook")/../scripts"
for job in "$scripts_dir"/*.ps1; do
  grep -Eq 'HEAD:(refs/heads/)?main' "$job" || continue
  check "$(basename "$job") marks its push to main" 1 "$(grep -c '^\$env:LAND_VIA = ' "$job")"
done

[ "$fails" -eq 0 ]
