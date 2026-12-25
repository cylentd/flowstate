"""The `Owner named model:` line: the Owner named this dispatch's model or vendor, for this one task.

`Owner named model: <model or vendor>; <where the Owner said it>` goes in the task and the brief. It lifts the
routing rules that would refuse that model. Out plans, nesting and review independence stay (#2141).
"""
import re

from .conductor_registry import Fail
from .model_fallback import MODELS, REVIEW_KINDS, normalize_provider

FIELD = 'owner_named'
LINE = re.compile(r'^Owner named model:[ \t]*([^\s;]+);[ \t]*\S[^\r\n]*?(?=[ \t]*\r?$)', re.MULTILINE)
VENDORS = {*MODELS, 'antigravity'}


def names(name, provider, model):
    """True when name is this dispatch's model, the full ID of its Claude alias, or its vendor."""
    name, model = name.casefold(), str(model or '').casefold()
    vendor = normalize_provider(str(provider or ''))
    if name == model or vendor == 'claude' and model and name.startswith(f'claude-{model}-'):
        return True
    named_vendor = normalize_provider(name)
    return named_vendor in VENDORS and named_vendor == vendor


def line_for(text, provider, model):
    """The marker line that names this dispatch, or None. The line is what the receipt records."""
    if not isinstance(text, str):
        return None
    return next((match[0] for match in LINE.finditer(text) if names(match[1], provider, model)), None)


def for_target(task, target):
    """line_for a T3 delegate target."""
    if not isinstance(target, dict):
        return None
    return line_for(task, target.get('providerInstanceId'), target.get('model'))


def same_vendor(provider, other):
    return normalize_provider(provider) == normalize_provider(other)


def record(rows, row, builder_attempt, brief, route):
    """Put the brief's marker line on the receipt. A marked review keeps its independence."""
    from . import route_verification  # route_verification imports this module

    line = line_for(brief, row['provider'], row['model'])
    if route is not None and route.get(FIELD) != line:
        raise route_verification.refusal(f'receipt-mismatch.{FIELD}',
                                         'put the same Owner named model line in the brief and the task')
    if not line:
        return False
    author = rows.get(builder_attempt) or {}
    if row['kind'] in REVIEW_KINDS and author and same_vendor(author.get('provider'), row['provider']):
        raise Fail('an Owner-named model does not let a vendor review its own work', 2)
    row[FIELD] = line
    return True
