# Flowstate

Delivery skills for Claude Code: one goal in, reviewed, QA'd and landed work out, with a ledger on
disk that survives restarts.

## Try it

1. Copy `.claude/` into a Git project that has an `origin` remote. For every project at once, see
   the user install in [the Flowstate README](.claude/skills/flowstate/README.md#install).
2. Start Claude Code there, run `/agents` and check that `builder`, `reviewer` and `qa` are listed.
3. Type `/flowstate <goal>`.

On plain Claude Code one thread is both Coordinator and Lead. It files the goal in the ledger,
sends a `builder` agent to a worktree, has a `reviewer` agent record a verdict for the exact diff,
has a fresh `qa` agent run the real product from a clean checkout and record the transcript, and
lands by fast-forward only when both records are current.

## The story, by hand

The same path with the CLIs alone, from a feature branch of a project:

```
python .claude/skills/flowstate/scripts/flowstate.py add --repo demo --title "Add count_lines" --kind story
python .claude/skills/flowstate/scripts/flowstate.py set 1 --state running --branch feature
python .claude/skills/flowstate/tools/verdict.py record --verdict pass --by reviewer --note "ok"
python .claude/skills/flowstate/tools/verdict.py qa --result pass --by qa --note "ran it" --evidence ../qa.txt
python .claude/skills/flowstate/tools/land.py --check "python -m pytest -q"
python .claude/skills/flowstate/scripts/flowstate.py land-record 1 --hash <sha> --note "count_lines"
```

`land.py` refuses a missing, failed or stale review verdict or QA record, a branch that is not a
fast-forward of `origin/main`, and a failing check. `examples/tiny-cli/` is a practice project;
`tests/test_story.py` runs this story against it with a local bare origin.

These gates catch mistakes by cooperating agents. They are not a security control between agents
running as the same user: read the
[trust boundary](.claude/skills/flowstate/README.md#trust-boundary) before relying on them.

## Docs

| Read | For |
|---|---|
| [.claude/skills/flowstate/README.md](.claude/skills/flowstate/README.md) | Install, config, store, schema names, trust boundary |
| [.claude/skills/lead/SKILL.md](.claude/skills/lead/SKILL.md) | How the Lead sizes, dispatches, reviews, QAs and lands |
| [.claude/skills/lead/reference/ledger.md](.claude/skills/lead/reference/ledger.md) | Ledger fields and commands |

## Tests

```
python -m pytest -q tests/test_compat_ledger.py tests/test_land.py tests/test_story.py tests/test_worktree.py tests/test_roles.py tests/test_active_views.py
```
