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

Typed agents (builder, reviewer, designer...) carry their model in frontmatter and pass. `fork` ignores
model and passes. Fails open on any error. Claude adapter: claude/hooks/agent-gate.py.
"""
import re

from worker_routing_hook import mode_problem, native_fable_problem, native_problem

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


def decide(tool_input):
    """None to allow, else the deny reason."""
    kind = (tool_input.get("subagent_type") or "").strip()
    raw_model = tool_input.get("model") or ""
    model = raw_model.strip().lower()
    desc = (tool_input.get("description") or "").lstrip()
    prompt = tool_input.get("prompt") or ""
    mode = mode_problem()
    if mode is not None:
        routine_denial = ROUTINE_DENY if desc.lower().startswith(ROUTINE_PREFIX) else ''
        return mode or native_problem(kind, model, prompt, routine_denial=routine_denial, raw_model=raw_model) or None
    return normal_problem(kind, model, desc, prompt) or native_fable_problem(raw_model, prompt) or None


def normal_problem(kind, model, desc, prompt):
    if desc.lower().startswith(ROUTINE_PREFIX):
        if kind == FORK or model not in ROUTINE_MODELS:
            return ROUTINE_DENY
        desc = desc[len(ROUTINE_PREFIX):].lstrip()
    if kind == FORK or kind not in GENERIC:
        return None
    if not model:
        return MODEL_UNSET
    if model in FRONTIER:
        return None if JUDGMENT.search(desc) else OPUS_BUILD
    if LOOKUP.search(desc) and not WRITES.search(prompt):
        return LOOKUP_TYPE
    return None
