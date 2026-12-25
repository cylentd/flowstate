"""Gate on subagent dispatches (Agent/Task tool) that pay frontier rates for non-frontier work.

Week of 2026-10-02: general-purpose agents on Opus were 25% of spend, and a lookup on the generic type
starts at ~58k tokens of context against ~22k for a read-only type. Three refusals, each one retry away:

1. A generic agent (general-purpose, claude, or no type) with no `model` inherits the session's Opus.
2. A generic agent on opus/fable whose description names no judgment task (review, verdict, root cause,
   design, QA...). Only the description counts: a build prompt nearly always says "review" or "design"
   somewhere. Ordinary builds go to Sonnet or the `builder` type, whose maxTurns caps the run. The 2026-10-09 sweep
   found all 210 Opus generic runs set model explicitly; 109 were builds (rigs, ports, storyboards).
3. A generic agent whose description starts with a lookup verb (find, search, where...) and whose prompt
   asks for no writes. Lookups go to `researcher` or `Explore`.

A session outside Flowstate skips refusals 2 and 3 and the worker routing policy. It only has to name the model
on a generic agent. Fable keeps every rule (Owner, 2026-12-22). Without the house rules it skips all of them.

Typed agents (builder, reviewer, designer...) carry their model in frontmatter and pass. `fork` ignores
model and passes. An `Owner named model:` first line in the prompt lifts the model rules (#2141); on a review it
needs another vendor's builder attempt. In `plans` mode a worker may not start agents. An error allows the call,
except for Fable.
Claude adapter: claude/hooks/agent-gate.py.
"""
import re

from worker_routing_hook import (
    fable_grant, load_ledger, mode_problem, native_fable_problem, native_plan_problem, native_problem, owner_named,
    owner_problem, plans_active,
)

# The typed agents, and the generic-agent descriptions, whose work is a review of someone's build.
REVIEW_AGENTS = {'reviewer', 'test-validator', 'taste-reviewer'}
REVIEW_WORD = re.compile(r'\b(review|validat|verif|audit)', re.I)  # anywhere: wording must not skip independence
ROUTINE_PREFIX = '[routine]'
ROUTINE_MODELS = {'haiku', 'sonnet'}
ROUTINE_DENY = 'Routine dispatch requires explicit haiku or sonnet and a non-fork agent. If unavailable, keep it queued.'

GENERIC = {"", "general-purpose", "claude"}
FRONTIER = {"opus", "fable", "claude-fable-5-2"}
FORK = "fork"

# Words that make an Opus run a judgment task (shared instructions, frontier tier).
JUDGMENT = re.compile(
    r"\b(review|verdict|judg|root[- ]cause|design|trade-?off|audit|critique|grade|decid|decision|assess|"
    r"evaluat|adversarial|qa|balance|sim(ulation)?s?\b|diagnos|architect|verif|validat|backtest|playtest|"
    r"walkthrough|post-?mortem)", re.I)
# A description that opens with one of these is a lookup.
LOOKUP = re.compile(
    r"^\s*(find|search|locate|look ?up|where|list|grep|research|explore|map|survey|check|read|scan|"
    r"summari[sz]e|collect|count|inventory)\b", re.I)
# A prompt that asks for any of these is not read-only.
WRITES = re.compile(r"\b(edit|write|commit|implement|fix|create|build|modify|refactor|delete|rename|install)", re.I)

MODEL_UNSET = ("Set `model` on this Agent call. Choose the worker tier in shared/model-routing.md.")
OPUS_BUILD = ("A generic frontier agent needs a description that names the judgment task (such as review, "
              "design or root cause). Use the builder type and the tier in shared/model-routing.md for "
              "implementation.")
LOOKUP_TYPE = ("Read-only lookup on the generic agent type, which starts at ~58k tokens of context. Use "
               "subagent_type researcher (no shell) or Explore (has shell) instead; both start near 22k.")
NESTED = "Workers never start agents; only the parent delegates. Queue the out-of-scope work in your report."
FABLE_UNVERIFIED = "The Fable grant could not be verified. Queue the stage."


def decide(tool_input, *, unregistered=False, nested=False, house_rules=True):
    """None to allow, else the deny reason. `unregistered`: the adapter proved the session is outside Flowstate.
    `nested`: the caller is itself a worker."""
    if unregistered and not house_rules:
        return None
    kind = (tool_input.get("subagent_type") or "").strip()
    raw_model = tool_input.get("model") or ""
    model = raw_model.strip().lower()
    desc = (tool_input.get("description") or "").lstrip()
    prompt = tool_input.get("prompt") or ""
    if unregistered and not fable_grant.is_fable(raw_model):
        return MODEL_UNSET if kind in GENERIC and not model else None
    named = kind != FORK and bool(owner_named.line_for(prompt, 'claude', model))  # a fork ignores its model
    review = kind in REVIEW_AGENTS or kind in GENERIC and bool(REVIEW_WORD.search(desc))
    # A marker lifts model rules for the parent only, so nesting is checked before any mode branch.
    if named and (problem := NESTED if nested else owner_problem(prompt, 'claude', model, load_ledger, review=review)):
        return problem
    if plans_active():
        return ((NESTED if nested else '') or native_plan_problem(kind, named=named)
                or normal_problem(kind, model, desc, prompt, named=named)
                or native_fable_problem(raw_model, prompt) or None)
    mode = mode_problem()
    if mode is not None:
        if named:
            return mode or native_fable_problem(raw_model, prompt) or None
        routine_denial = ROUTINE_DENY if desc.lower().startswith(ROUTINE_PREFIX) else ''
        return mode or native_problem(kind, model, prompt, routine_denial=routine_denial, raw_model=raw_model) or None
    return (normal_problem(kind, model, desc, prompt, named=named)
            or native_fable_problem(raw_model, prompt) or None)


def unverified(payload):
    """The answer when `decide` itself failed: refuse Fable, allow the rest."""
    call = payload.get("tool_input") if isinstance(payload, dict) else None
    return FABLE_UNVERIFIED if isinstance(call, dict) and fable_grant.is_fable(call.get("model")) else None


def normal_problem(kind, model, desc, prompt, *, named=False):
    if desc.lower().startswith(ROUTINE_PREFIX):
        if kind == FORK or model not in ROUTINE_MODELS and not named:
            return ROUTINE_DENY
        desc = desc[len(ROUTINE_PREFIX):].lstrip()
    if kind == FORK or kind not in GENERIC:
        return None
    if not model:
        return MODEL_UNSET
    if model in FRONTIER and not named:
        return None if JUDGMENT.search(desc) else OPUS_BUILD
    if LOOKUP.search(desc) and not WRITES.search(prompt):
        return LOOKUP_TYPE
    return None
