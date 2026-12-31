#!/usr/bin/env bash
projects_dir=Projects
github_dir=Github
# git land [--checked-head SHA] [--checked-base SHA] [--verified-branch NAME [--require-update]] [base]
# --require-update (verified runs only): succeed only if the pre-push hook saw this push move
# origin/<base> from the checked base to the checked head. A remote already at the head exits 4.
# Finish the current task branch from wherever it is checked out, a linked worktree
# included: push it onto origin/<base> (default main) as a fast-forward, move the local
# <base> to match, and delete the branch. Registered as `git land` (see install/README).
#
# It never runs `git checkout <base>`. That is the point: git refuses to check out a
# branch another worktree holds, so a lander that switches to main can only run from the
# one checkout that has main free, and every parallel session queues behind it.
#
# The caller rebases and tests first (each repo's scripts/land.ps1). This script only
# refuses what would be wrong to push:
#   - on <base> itself, or a detached HEAD           exit 1
#   - uncommitted tracked changes                    exit 1
#   - HEAD does not contain origin/<base>            exit 3  (rebase onto origin/<base>, re-test)
#   - the branch removes lines or files origin/<base>    exit 5  (stale base: rebase, or a Replaces-Main
#     gained after the branch was cut (stale_base.py)           trailer with Owner's yes; warns only
#                                                                until its ENFORCE_FROM date)
#   - push rejected: someone pushed since the fetch  exit 2  (same fix; the caller retries once)
#   - push failed any other way (network, auth, a    exit 4  (not a race: retrying after a rebase
#     remote hook)                                            would only hide the real error)
# Exit 0 means origin/<base> is HEAD and the branch is gone.
#
# A successful push appends one line to the land time log with result=landed and the
# branch's age and size. When the caller starts shared land timing, the line also gets
# run_s and stage durations. A run started in another repository is left untouched (a fake
# land in a test inherits the live one); this land then logs a plain row. The caller records
# failed or killed attempts. Read both with git timelog --runs (AGENT_TIMELOG overrides
# ~/.agent-timelog/lands.jsonl).
# Collect branch metadata before the push, then log before deleting the reflog.
set -euo pipefail

land_python="${LAND_PYTHON:-python}"
if [ -z "${LAND_PYTHON:-}" ] && ! command -v "$land_python" >/dev/null; then
  land_python=python3
fi

# Everything the log line needs from the branch. Never fails: a missing number is left empty
# and timelog_write skips the line with a warning.
timelog_gather() {
  tl_start="$(git reflog show --date=unix --format=%gd "refs/heads/$cur" 2>/dev/null | tail -n 1 | sed -n 's/.*@{\([0-9]*\)}.*/\1/p')"
  if [ -z "$tl_start" ]; then
    read -r tl_start < <(git log --reverse --format=%at "origin/$base..HEAD" 2>/dev/null)
  fi
  tl_commits="$(git rev-list --count "origin/$base..HEAD" 2>/dev/null)"
  tl_paths="$(git diff --name-only "origin/$base...HEAD" 2>/dev/null)"
  read -r tl_files tl_ins tl_del < <(git diff --numstat "origin/$base...HEAD" 2>/dev/null |
    awk '{f++; if ($1 != "-") {i += $1; d += $2}} END {print f+0, i+0, d+0}')
  tl_kind="$(git log --format='%(trailers:key=Kind,valueonly,separator=%x20)' "origin/$base..HEAD" 2>/dev/null |
    tr 'A-Z' 'a-z' | tr -cd 'a-z0-9_\n-' | grep -m 1 .)"
  if [ -z "$tl_kind" ]; then
    tl_kind=code
    docs=1 tests=1 any=0
    while IFS= read -r p; do
      [ -n "$p" ] || continue
      any=1
      case "$p" in *.md|docs/*|*/docs/*) ;; *) docs=0 ;; esac
      case "$p" in
        tests/*|*/tests/*) ;;
        *) case "${p##*/}" in test_*|*_test.*|*.test.*|*.spec.*) ;; *) tests=0 ;; esac ;;
      esac
    done <<< "$tl_paths"
    if [ "$any" = 1 ] && [ "$docs" = 1 ]; then tl_kind=docs
    elif [ "$any" = 1 ] && [ "$tests" = 1 ]; then tl_kind=tests; fi
  fi
}

# Append the line. Returns non-zero with the reason on stdout; the caller turns that into a warning.
timelog_write() {
  local log="${AGENT_TIMELOG:-$HOME/.agent-timelog/lands.jsonl}" now gc repo repo_id mins stamps row
  case "$tl_start" in ''|*[!0-9]*) echo "no branch start time"; return 1 ;; esac
  now="$(date -u +%s)"
  gc="$(git rev-parse --git-common-dir)" || { echo "no repo path"; return 1; }
  repo_id="$("$land_python" -c 'import json, os, sys; print(json.dumps(os.path.normcase(os.path.realpath(sys.argv[1]))))' "$gc")" \
    || { echo "cannot resolve repository identity"; return 1; }
  gc="$(cd "$gc" && pwd)" || { echo "no repo path"; return 1; }
  if [ "${gc##*/}" = ".git" ]; then repo="${gc%/.git}"; else repo="$gc"; fi
  repo="${repo##*/}"
  mins="$(awk -v a="$tl_start" -v b="$now" 'BEGIN { m = (b - a) / 60; if (m < 0) m = 0; printf "%.1f", m }')"
  stamps="$("$land_python" -c 'import datetime as d, sys
def iso(timestamp):
    return d.datetime.fromtimestamp(int(timestamp), d.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
sys.stdout.write(" ".join(map(iso, sys.argv[1:])))' "$tl_start" "$now")" || { echo "cannot format timestamps"; return 1; }
  mkdir -p "$(dirname "$log")" 2>/dev/null || { echo "cannot create $(dirname "$log")"; return 1; }
  printf -v row '{"landed":"%s","repo":"%s","repo_id":%s,"branch":"%s","start":"%s","minutes":%s,"commits":%s,"files":%s,"insertions":%s,"deletions":%s,"kind":"%s","result":"landed"}' \
    "${stamps#* }" "$(json_str "$repo")" "$repo_id" "$(json_str "$cur")" "${stamps% *}" "$mins" \
    "${tl_commits:-0}" "${tl_files:-0}" "${tl_ins:-0}" "${tl_del:-0}" "$tl_kind"
  if [ -n "${AGENT_LAND_RUN:-}" ] && [ -n "${AGENT_LAND_TIMER:-}" ]; then
    if "$land_python" "$AGENT_LAND_TIMER" landed "$now" <<< "$row"; then return 0; fi
  fi
  printf '%s\n' "$row" >> "$log" 2>/dev/null || { echo "cannot write $log"; return 1; }
}

# Escape a string for a JSON value: backslash and double quote are the only ones a repo or
# branch name can carry.
json_str() { local s="${1//\\/\\\\}"; printf '%s' "${s//\"/\\\"}"; }

require_verified_checkout() {
  if [ "$(git symbolic-ref --quiet HEAD)" != "refs/heads/$verified_branch" ] ||
     [ "$(git rev-parse HEAD)" != "$checked_head" ]; then
    echo "git land: checkout no longer matches the verified branch or head." >&2
    exit 1
  fi
}

# Git's pre-push hook sees the ref advertised by receive-pack. Check that value
# before allowing the normal fast-forward push, then preserve the configured hook.
# Receive-pack compares the same old value again when it updates the ref.
push_task() (
  if [ -z "$verified_branch" ]; then
    git push --quiet origin "${checked_head:-HEAD}:refs/heads/$base"
    exit $?
  fi
  hooks="$(mktemp -d)" || exit 1
  trap 'rm -f -- "$hooks/pre-push" "$hooks/refs" "$hooks/proven"; rmdir -- "$hooks"' EXIT
  original="$(git rev-parse --path-format=absolute --git-path hooks/pre-push)" || exit 1
  cat > "$hooks/pre-push" <<'HOOK' || exit 1
#!/usr/bin/env bash
set -euo pipefail
refs="${BASH_SOURCE[0]%/*}/refs"
cat > "$refs"
proven=0
while read -r local_ref local_sha remote_ref remote_sha; do
  if [ "$remote_ref" = "$LAND_VERIFIED_REF" ] && [ "$remote_sha" != "$LAND_VERIFIED_BASE" ]; then
    echo "verified pre-push: remote base differs from the checked base (fetch first)" >&2
    exit 1
  fi
  if [ "$remote_ref" = "$LAND_VERIFIED_REF" ] && [ "$local_sha" = "$LAND_VERIFIED_HEAD" ]; then
    proven=1
  fi
done < "$refs"
if [ "$LAND_REQUIRE_UPDATE" = 1 ]; then
  if [ "$proven" != 1 ]; then
    echo "verified pre-push: this push does not update the base to the checked head" >&2
    exit 1
  fi
  : > "${BASH_SOURCE[0]%/*}/proven"
fi
if [ -f "$LAND_ORIGINAL_PRE_PUSH" ] && [ -x "$LAND_ORIGINAL_PRE_PUSH" ]; then
  "$LAND_ORIGINAL_PRE_PUSH" "$@" < "$refs"
fi
HOOK
  chmod +x "$hooks/pre-push" || exit 1
  config_path="$hooks"
  if command -v cygpath >/dev/null; then config_path="$(cygpath -am "$hooks")" || exit 1; fi
  LAND_ORIGINAL_PRE_PUSH="$original" LAND_VERIFIED_REF="refs/heads/$base" LAND_VERIFIED_BASE="$checked_base" \
    LAND_VERIFIED_HEAD="$checked_head" LAND_REQUIRE_UPDATE="$require_update" \
    git -c "core.hooksPath=$config_path" push --quiet --no-follow-tags origin "$checked_head:refs/heads/$base" || exit $?
  # With nothing to update git exits 0, and need not run the hook at all: only its proof counts.
  if [ "$require_update" = 1 ] && [ ! -f "$hooks/proven" ]; then
    echo "verified push: no proof that this push updated origin/$base" >&2
    exit 1
  fi
)

base=""
checked_head="${GIT_LAND_CHECKED_HEAD:-}"
checked_base="${GIT_LAND_CHECKED_BASE:-}"
verified_branch=""
require_update=0
while [ "$#" -gt 0 ]; do
  case "$1" in
    --checked-head)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "git land: --checked-head requires a commit SHA." >&2
        exit 1
      fi
      checked_head="$2"
      shift 2 ;;
    --checked-base)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "git land: --checked-base requires a commit SHA." >&2
        exit 1
      fi
      checked_base="$2"
      shift 2 ;;
    --verified-branch)
      if [ "$#" -lt 2 ] || [ -z "$2" ]; then
        echo "git land: --verified-branch requires a branch name." >&2
        exit 1
      fi
      verified_branch="$2"
      shift 2 ;;
    --require-update)
      require_update=1
      shift ;;
    --)
      shift
      break ;;
    -*)
      echo "git land: unknown option '$1'." >&2
      exit 1 ;;
    *)
      if [ -n "$base" ]; then
        echo "git land: unexpected argument '$1'." >&2
        exit 1
      fi
      base="$1"
      shift ;;
  esac
done
if [ "$#" -gt 0 ]; then
  if [ -n "$base" ] || [ "$#" -gt 1 ]; then
    echo "git land: unexpected argument '$1'." >&2
    exit 1
  fi
  base="$1"
fi
base="${base:-main}"
if [ "$require_update" = 1 ] && [ -z "$verified_branch" ]; then
  echo "git land: --require-update requires --verified-branch." >&2
  exit 1
fi
cur="$(git rev-parse --abbrev-ref HEAD)"

if [ "$cur" = "$base" ] || [ "$cur" = "HEAD" ]; then
  echo "git land: on '$cur' -- run this from the task branch." >&2
  exit 1
fi
if ! git diff --quiet HEAD --; then
  echo "git land: uncommitted tracked changes -- commit or stash them first." >&2
  exit 1
fi
if [ -n "$verified_branch" ]; then
  if [ -z "$checked_head" ] || [ -z "$checked_base" ]; then
    echo "git land: --verified-branch requires --checked-head and --checked-base." >&2
    exit 1
  fi
  require_verified_checkout
elif [ -n "$checked_head" ] && [ "$(git rev-parse HEAD)" != "$checked_head" ]; then
  echo "git land: HEAD changed after checks -- re-test the new head." >&2
  exit 1
fi

git fetch --quiet origin "$base"
if [ -n "$verified_branch" ]; then
  require_verified_checkout
fi
if [ -n "$checked_base" ] && [ "$(git rev-parse "origin/$base")" != "$checked_base" ]; then
  echo "git land: origin/$base changed after checks -- restack and re-test." >&2
  exit 3  # magic-ok: existing stale-base retry status
fi
if ! git merge-base --is-ancestor "origin/$base" HEAD; then
  echo "git land: '$cur' does not contain origin/$base -- rebase onto origin/$base and re-test." >&2
  exit 3
fi

# Stale-base guard: HEAD contains origin/<base>, but a soft-reset squash made on a stale base still
# reverts what <base> gained (d8b0e57). stale_base.py warns until its ENFORCE_FROM date, then exits 5.
# Only that exit stops the land (set -e would also stop on a crash or a missing file, and a broken
# guard must not block every land). The alias runs a temp copy of this file, so the script is found
# next to it, then in the canonical or legacy checkout; STALE_BASE points at another copy.
stale_base="${STALE_BASE:-}"
[ -n "$stale_base" ] || stale_base="$(dirname "$0")/stale_base.py"
[ -f "$stale_base" ] || stale_base="$HOME/$projects_dir/flowstate/scripts/stale_base.py"
[ -f "$stale_base" ] || stale_base="$HOME/$github_dir/agent-config/scripts/stale_base.py"
if [ -f "$stale_base" ]; then
  stale_rc=0
  "$land_python" "$stale_base" --base "$base" || stale_rc=$?
  case "$stale_rc" in
    0) ;;
    5) echo "git land: '$cur' replaces what origin/$base gained -- see above. Nothing landed." >&2; exit 5 ;;  # magic-ok: stale_base.EXIT_REFUSED
    *) echo "git land: stale-base check could not run (exit $stale_rc); landing without it." >&2 ;;
  esac
else
  echo "git land: stale_base.py not found; landing without the stale-base check." >&2
fi

floor_parent=""
# A checked batch pins the published commit. A floor amendment belongs in a checked commit.
if [ -z "$checked_head" ] && git ls-files --error-unmatch -- .testing.json >/dev/null 2>&1; then
  skill="${TESTING_SKILL:-$HOME/.agents/skills/testing/scripts}"
  # floor-proposal prints the new .testing.json only when C6 is on and a matching passing milestone beats the floor.
  # A proposal that cannot be made (a malformed mutate block, a missing tool) leaves the floor alone; it never blocks the land.
  proposal_err="$(mktemp)"
  if proposal="$("$land_python" "$skill/milestone.py" floor-proposal --base "origin/$base" 2>"$proposal_err")"; then
    cat "$proposal_err" >&2
  else
    proposal=""
    echo "floor unchanged: $(tail -n 1 "$proposal_err")" >&2
  fi
  rm -f "$proposal_err"
  if [ -n "$proposal" ]; then
    floor_parent="$(git rev-parse HEAD)"
    printf '%s\n' "${proposal//$'\r'/}" > .testing.json  # Windows python prints CRLF
    if ! git commit --quiet --only -m "Raise C6 mutation floor from matching milestone" -- .testing.json; then
      git restore --source=HEAD -- .testing.json
      exit 1
    fi
  fi
fi

timelog_gather || true

# A plain push is fast-forward-only on the remote, so a racing push from another session
# or a scheduled job is rejected rather than overwritten.
# A receive-side compare-and-swap can also fail if main moves after push negotiation.
if [ -n "${AGENT_LAND_RUN:-}" ] && [ -n "${AGENT_LAND_TIMER:-}" ]; then
  "$land_python" "$AGENT_LAND_TIMER" stage push "$(date -u +%s)" || echo "git land: could not time push." >&2
fi
if [ -n "$verified_branch" ]; then
  require_verified_checkout
fi
if ! out="$(push_task 2>&1)"; then
  printf '%s\n' "$out" >&2
  if [ -n "$floor_parent" ]; then git reset --keep "$floor_parent"; fi
  case "$out" in
    *"(fetch first)"*|*"(non-fast-forward)"*|*"failed to update ref"*"is at "*" but expected "*|*"is at "*" but expected "*"failed to update ref"*)
      echo "git land: push rejected -- origin/$base moved. Rebase onto it, re-test, land again." >&2
      exit 2 ;;
    *)
      echo "git land: push failed, and not because origin/$base moved (see above). Nothing landed." >&2
      exit 4 ;;
  esac
fi
# From here the land has happened. Nothing below may turn it into a non-zero exit, or the
# caller would report "nothing landed" about a branch that is on origin: failures are warnings.
set +e
why="$(timelog_write)" || echo "git land: landed, but the time log was not written ($why)." >&2
git fetch --quiet origin "$base" || echo "git land: landed, but the fetch after the push failed." >&2

# The verified runner owns refresh, hooks and cleanup after verifying the remote.
if [ -n "$verified_branch" ]; then
  exit 0
fi

# Move the local <base>. Where a worktree has it checked out, fast-forward that worktree
# (it is never edited by design, so this is a clean fast-forward in practice); a dirty file
# the merge would touch makes it refuse, which is reported, never forced. Otherwise move the ref.
holder=""
wt=""
while read -r key val; do
  case "$key" in
    worktree) wt="$val" ;;
    branch) if [ "$val" = "refs/heads/$base" ]; then holder="$wt"; fi ;;
  esac
done < <(git worktree list --porcelain)

if [ -n "$holder" ]; then
  # A Git shell alias can export the calling worktree's Git directory and index.
  if ! (unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_PREFIX
        git -C "$holder" merge --quiet --ff-only "origin/$base"); then
    echo "git land: landed, but $holder could not fast-forward $base (dirty files it would overwrite, or local commits)." >&2
  fi
else
  git update-ref "refs/heads/$base" "origin/$base"
fi

# The branch is checked out right here, so step off it before deleting it. In a linked
# worktree, detach at the same commit (now origin/<base>); in the main checkout, go back to
# <base>, which is where a main checkout belongs.
linked=0
[ "$(git rev-parse --git-dir)" != "$(git rev-parse --git-common-dir)" ] && linked=1
if [ "$linked" = 1 ]; then git checkout --quiet --detach; else git checkout --quiet "$base"; fi
git branch -d "$cur" >/dev/null || echo "git land: landed, but could not delete '$cur'." >&2

echo "landed '$cur' -> origin/$base ($(git rev-parse --short HEAD))."
if [ "$linked" = 1 ]; then
  echo "This worktree is finished: leave it and remove it (Claude Code: ExitWorktree). No need to end the session."
fi
exit 0
