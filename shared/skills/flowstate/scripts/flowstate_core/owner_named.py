"""The `Owner named model:` line: the Owner named this dispatch's model or vendor, for this one task.

`Owner named model: <model or vendor>; task #<N>; <where the Owner said it>` is the first non-blank line of
the task and the brief, so a copied or quoted one does not count. It lifts the routing rules that would refuse
that model, for retries inside task N only. Out plans, nesting and review independence stay (#2141).
"""
import re

from .conductor_registry import Fail
from .model_fallback import MODELS, REVIEW_KINDS, normalize_provider

FIELD = 'owner_named'
LINE = re.compile(r'Owner named model:[ \t]*(?P<name>[^\s;]+);[ \t]*task #(?P<task>\d+);[ \t]*\S.*')
VENDORS = {*MODELS, 'antigravity'}
BUILDER_KINDS = ('build', 'design')
WRONG_TASK = 'this Owner named model line is for task #{named}, not task #{task}. It approves one task.'
NOT_INDEPENDENT = ('an Owner-named model does not let a vendor review its own work. Pass the builder attempt: '
                   'attempt-start --builder-attempt ID with another vendor\'s build of this task, and '
                   'Worker attempt: ID on its own line.')


def names(name, provider, model):
    """True when name is this dispatch's model, the full ID of its Claude alias, or its vendor. A dispatch
    with no model is never named."""
    name, model = name.casefold(), str(model or '').strip().casefold()
    if not model:
        return False
    vendor = normalize_provider(str(provider or ''))
    if name == model or vendor == 'claude' and name.startswith(f'claude-{model}-'):
        return True
    named_vendor = normalize_provider(name)
    return named_vendor in VENDORS and named_vendor == vendor


def parse(text, provider, model):
    """The match for a first line that names this dispatch, or None."""
    if not isinstance(text, str):
        return None
    first = next((line for line in text.splitlines() if line.strip()), '')
    match = LINE.fullmatch(first.rstrip())
    return match if match and names(match['name'], provider, model) else None


def line_for(text, provider, model):
    """The marker line that names this dispatch, or None. The line is what the receipt records."""
    match = parse(text, provider, model)
    return match[0] if match else None


def for_target(task, target):
    """line_for a T3 delegate target."""
    if not isinstance(target, dict):
        return None
    return line_for(task, target.get('providerInstanceId'), target.get('model'))


def same_vendor(provider, other):
    return normalize_provider(str(provider or '')) == normalize_provider(str(other or ''))


def refusal_for(match, rows, row, builder_attempt, provider, *, review):
    """Why this marker cannot be honored for this receipt, or ''. `row` is None when no receipt resolves."""
    task = str(row.get('task')).lstrip('#') if row else None
    if task is not None and task != match['task']:
        return WRONG_TASK.format(named=match['task'], task=task)
    if not (review or row and row.get('kind') in REVIEW_KINDS):
        return ''
    author = rows.get(builder_attempt)
    independent = (row and author and author.get('kind') in BUILDER_KINDS
                   and str(author.get('task')).lstrip('#') == task
                   and normalize_provider(str(provider or '')) in VENDORS  # unknown cannot prove independence
                   and not same_vendor(author.get('provider'), provider))
    return '' if independent else NOT_INDEPENDENT


def record(rows, row, builder_attempt, brief, route):
    """Put the brief's marker line on the receipt. A marked review keeps its independence."""
    from . import route_verification  # route_verification imports this module

    match = parse(brief, row['provider'], row['model'])
    line = match[0] if match else None
    if route is not None and route.get(FIELD) != line:
        raise route_verification.refusal(f'receipt-mismatch.{FIELD}',
                                         'put the same Owner named model line in the brief and the task')
    if not match:
        return False
    review = row['kind'] in REVIEW_KINDS
    if problem := refusal_for(match, rows, row, builder_attempt, row['provider'], review=review):
        raise Fail(problem, 2)
    row[FIELD] = line
    if review:
        row['builder_attempt'] = builder_attempt
    return True
