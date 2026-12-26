"""`plans` routing mode: each job has ranked routes, and each subscription plan is ok, paced, low or out (Owner, 2026-12-23).

A healthy plan gets the best route for the job. A plan at or below `taper_percent` keeps only `taper_jobs`,
whatever its size. A plan that is out is skipped until its reset. Policy: `modes.plans` in routing.json. A route is
"<T3 provider instance>/<model>"; routes in one rank are equally good and the Lead picks by task.
"""
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import gemini_usage
from .conductor_registry import Fail
from .model_fallback import (
    CREDIT_NOTE, CREDITS_PLAN, PROVIDER_INSTANCES, is_credit_error, logical_stage, normalize_provider,
    switch_cause,
)
from .plan_usage import (
    CREDITS_RETRY_AFTER, LOW, OK, OUT, PERCENT, READERS, RETRY_AFTER, STATES, active_mark, mark, parse_time,
)

PACED = 'paced'
BUILD, REVIEW, HARD = 'build', 'review', 'hard'
# T3 roles and receipt kinds, to the job whose routes they use. Anything else routes like a build.
JOBS = {'research': 'lookup', 'lookup': 'lookup', 'summary': 'lookup', 'design': 'design',
        'review': REVIEW, 'validate': REVIEW}
UNNAMED = 'plans: name the provider and model on this dispatch. Run `flowstate.py route <job>` for the current choice.'
WAIT = 'no plan can take this job now, so wait for a reset'
REVIEWER = 'A review never uses the vendor that built the work: `flowstate.py route review --builder <provider>`.'
CLOCK ='%b %d %H:%M'
NO_READING = 'no usage reading'
# A second opinion is a read-only question to another model. Its own job lets a low plan answer it.
OPINION = 'opinion'
OPINION_ROLES = {'research', 'general'}
OPINION_EFFORT = 'medium'  # Owner, 2026-12-24
OPINION_LINE = re.compile(r'^Advisory opinion:[ \t]*\S', re.MULTILINE)


@dataclass(frozen=True)
class Plan:
    state: str
    why: str = ''


def job_for(name):
    return JOBS.get((name or '').lower(), BUILD)


def effort_of(target):
    options = target.get('options') or {}
    if isinstance(options, list):
        options = {option.get('id'): option.get('value') for option in options}
    # Codex names it reasoningEffort, Claude names it effort.
    return options.get('reasoningEffort') or options.get('effort')


def dispatch_job(policy, request):
    """The job of one T3 delegation. It is an opinion only when the task is marked and the role, route and
    effort all fit; anything else routes by its role."""
    role, target = str(request.get('role') or '').lower(), request.get('target') or {}
    route = f"{target.get('providerInstanceId')}/{target.get('model')}"
    listed = any(route in rank for rank in policy['jobs'].get(OPINION, []))
    marked = OPINION_LINE.search(str(request.get('task') or ''))
    if listed and marked and role in OPINION_ROLES and effort_of(target) == OPINION_EFFORT:
        return OPINION
    return job_for(role)


def check_policy(policy):
    """Fail on a policy that cannot route, so a typo stops dispatch with its cause."""
    try:
        routes = [route for ranks in policy['jobs'].values() for rank in ranks for route in rank]
        unknown = [route for route in routes if '/' not in route or plan_of(policy, route.split('/')[0]) is None]
        policy['taper_percent'] + 0, set(policy['taper_jobs'])
    except (KeyError, TypeError, AttributeError) as err:
        raise Fail(f'plans: modes.plans in routing.json is incomplete: {err!r}', 2) from err
    if unknown:
        raise Fail(f'plans: no plan in routing.json pays for {", ".join(unknown)}', 2)
    return policy


def local(stamp):
    try:
        return stamp.astimezone().strftime(CLOCK)
    except (OSError, OverflowError):  # Windows has no local time this far ahead
        return stamp.isoformat()


def gemini(name, settings):
    return name == 'gemini' or 'antigravity' in settings['instances']


def status(policy, name, home, now):
    settings = policy['plans'][name]
    saved = active_mark(home, name, now)
    until = f'until {local(parse_time(saved["until"]))}' if saved else ''
    is_gemini = gemini(name, settings)
    if saved.get('state') == OUT and not is_gemini:
        return Plan(OUT, until)
    reader = gemini_usage.reading if is_gemini else READERS.get(settings.get('usage'))
    reading = reader(home, now) if reader else None
    left = reading.left if reading else saved.get('left')
    if is_gemini:
        details = until
        estimate = 'usage unknown'
        if reading:
            scope = 'local' if reading.sources == 1 else f'{reading.sources} sources'
            details = f'estimate ({scope}, n=1), reset {local(reading.reset)}'
            estimate = f'{left:g}% left, {details}'
        if saved.get('state') == OUT:
            if saved.get('source') == 'provider':
                return Plan(OUT, '0% left, ' + until)
            return Plan(OUT, f'{until}, {estimate}')
        if reading and reading.countdown:
            return Plan(OUT, f'0% left, until {local(reading.reset)}')
        if saved.get('state') == OK:
            hand = saved.get('left')
            if hand is None:
                return Plan(OK, f'set by hand {until}')
            state = OUT if hand <= 0 else LOW if hand <= policy['taper_percent'] else OK
            return Plan(state, f'{hand:g}% left, set by hand {until}')
        if reading and reading.paced:
            return Plan(PACED if left else OUT, estimate)
        until = details
    elif reading:
        until = f'until {local(reading.reset)}'
    if left is not None and left <= 0:
        return Plan(OUT, until)
    if saved.get('state') == OK and 'left' not in saved:
        return Plan(OK, f'set by hand until {local(parse_time(saved["until"]))}')
    amount = '' if left is None else f'{left:g}% left, '
    if saved.get('state') == LOW or left is not None and left <= policy['taper_percent']:
        return Plan(LOW, amount + until)
    if is_gemini and not amount:
        return Plan(OK, 'usage unknown')
    missing = NO_READING if settings.get('usage') else ''
    return Plan(OK, amount + until if amount else missing)


def statuses(policy, home, now=None):
    now = now or datetime.now(timezone.utc)
    return {name: status(policy, name, home, now) for name in policy['plans']}


def plan_of(policy, provider):
    """The plan that pays for a T3 provider instance or a receipt's provider name, or None."""
    if listed := listed_plan(policy, provider):
        return listed
    name = normalize_provider(provider)
    names = {provider, name, PROVIDER_INSTANCES.get(name)}
    return next((plan for plan, settings in policy['plans'].items()
                 if plan in names or names & set(settings['instances'])), None)


def listed_plan(policy, provider):
    """The plan that names this provider as itself or as one of its instances, or None."""
    return next((plan for plan, settings in policy['plans'].items()
                 if provider == plan or provider in settings['instances']), None)


def plans_of_builder(policy, builder):
    """Every plan of the builder's vendor, so no vendor reviews its own work."""
    vendor = normalize_provider(builder)
    same = {plan for plan, settings in policy['plans'].items()
            if vendor in map(normalize_provider, settings['instances'])}
    return {plan_of(policy, builder), *same}


def pick(policy, plans, job, *, builder=None, skip=()):
    """The best rank of routes usable now. A low plan takes other jobs only when no healthy plan can."""
    skipped = {*skip, *plans_of_builder(policy, builder)} if builder else set(skip)
    ranks = [[route for route in rank if plan_of(policy, route.split('/')[0]) not in skipped]
             for rank in policy['jobs'].get(job, [])]
    first = (OK, LOW) if job in policy['taper_jobs'] else (OK,)
    for allowed in (first, (LOW,)):
        for rank in ranks:
            if usable := [route for route in rank if plans[plan_of(policy, route.split('/')[0])].state in allowed]:
                # The dispatch gate sees a hard unit as a build, so it refuses a low plan while another is healthy.
                if job == HARD and allowed == (LOW,):
                    return pick(policy, plans, BUILD, builder=builder, skip=skip)
                return usable
    return []


def suggestion(job, routes):
    text = f'Use {" or ".join(routes)}.' if routes else f'{WAIT[0].upper()}{WAIT[1:]}.'
    return f'{text} {REVIEWER}' if job == REVIEW else text


def block(policy, plans, job, provider, model, *, owner_named=False):
    """The refusal for a plan that is out, or that is low and saved for other jobs. '' allows the dispatch.
    A model the Owner named may use a low or paced plan."""
    if not provider or not str(model or '').strip():
        return UNNAMED
    name = plan_of(policy, provider)
    if name is None or plans[name].state == OK or owner_named and plans[name].state in (LOW, PACED):
        return ''
    routes = pick(policy, plans, job)
    if plans[name].state == LOW:
        if job in policy['taper_jobs'] or not routes or any(plan_of(policy, r.split('/')[0]) == name for r in routes):
            return ''
        saved = ', '.join(policy['taper_jobs'])
        return f'plans: {name} is low ({plans[name].why}) and saved for {saved}. {suggestion(job, routes)}'
    if plans[name].state == PACED:
        return f'plans: {name} is ahead of pace ({plans[name].why}). {suggestion(job, routes)}'
    return f'plans: {name} is out ({plans[name].why}). {suggestion(job, routes)}'


def advice(policy, plans, job, provider, model):
    """A note, never a refusal, when the route is not one of today's best for the job. Any listed review
    route passes, because the best one depends on who built the work."""
    routes = pick(policy, plans, job)
    fine = [route for rank in policy['jobs'][job] for route in rank] if job == REVIEW else routes
    if not routes or f'{provider}/{model}' in fine:
        return ''
    return f'plans: {provider}/{model} is allowed. The preferred {job} route now is {" or ".join(routes)}.'


def mark_limit(policy, home, plan, now, error=""):
    """Mark a plan out after a limit error: until its quota resets when little is left, else for a short window.
    Only provider evidence can shorten an automatic Gemini estimate."""
    if gemini(plan, policy['plans'][plan]):
        reset = gemini_usage.reset_time(error, now)

        def replace(reopening):
            held = active_mark(home, plan, now)
            if held.get('state') != OUT:
                return True
            if not reset:
                return False
            return not reopening or held.get('source') == 'estimate'

        mark(home, plan, OUT, until=reset or now + gemini_usage.WINDOW, now=now,
             source='provider' if reset else 'estimate', check=replace)
        return
    reader = READERS.get(policy['plans'][plan].get('usage'))
    reading = reader(home, now) if reader else None
    until = reading.reset if reading and reading.left <= policy['taper_percent'] else now + RETRY_AFTER
    mark(home, plan, OUT, until=until, now=now, check=lambda reopening: not reopening)


def mark_no_credits(home, now):
    """Mark the credits plan out for a day, then try it again: no error or log names the renewal date."""
    mark(home, CREDITS_PLAN, OUT, until=now + CREDITS_RETRY_AFTER, now=now, check=lambda reopening: not reopening)


def fallback(policy, home, rows, attempt, error, builder=None, now=None):
    """Move a failed stage to the next plan, once per attempt. A usage limit also marks the failed plan out."""
    now = now or datetime.now(timezone.utc)
    if attempt not in rows:
        return dict(action='unknown')
    row = rows[attempt]
    credit_plan = policy['plans'].get(CREDITS_PLAN)
    cause = switch_cause(row['provider'], error, credit_plan)
    if cause is None:
        return dict(action='not-limit')
    if 'switched_to' in row:
        return dict(action='already-switched')
    failed = plan_of(policy, row['provider'])
    note = {}
    if is_credit_error(row['provider'], error, credit_plan):
        note = dict(note=CREDIT_NOTE)
        mark_no_credits(home, now)
    elif cause == 'limit' and failed:
        mark_limit(policy, home, failed, now, error)
    job = job_for(row.get('kind') or row['stage'])
    if job == REVIEW and not builder:
        return dict(action='no-target', **note)
    slot = logical_stage(row)
    earlier = [prior for prior in rows.values() if 'switched_to' in prior and logical_stage(prior) == slot]
    tried = {failed, *(plan_of(policy, prior['provider']) for prior in earlier)}
    plans = statuses(policy, home, now)
    routes = [route for route in pick(policy, plans, job, builder=builder, skip=tried)
              if not block(policy, plans, job, *route.split('/', 1))]  # the dispatch gate asks the same question
    if not routes:
        return dict(action='already-switched' if earlier else 'no-target', **note)
    instance, model = routes[0].split('/', 1)
    provider = next((name for name, value in PROVIDER_INSTANCES.items() if value == instance), instance)
    return dict(action='switch', cause=cause, provider=provider, providerInstanceId=instance, model=model,
                from_provider=row['provider'], from_model=row['model'], same_family_review=False, **note)


def lines(policy, plans):
    return [f'{name}: {plan.state}{" " if plan.why else ""}{plan.why}' for name, plan in plans.items()]


def register(sub, load, load_policy, require_caller):
    route = sub.add_parser('route', help='print the best routes for a job now, then each plan')
    route.add_argument('job', help='build, hard, design, lookup, review, lead or a T3 role')
    route.add_argument('--builder', help='provider that built the work; a review skips that plan')

    def show(args):
        policy = load_policy()
        plans = statuses(policy, Path.home())
        job = args.job if args.job in policy['jobs'] else job_for(args.job)
        print('\n'.join([*(pick(policy, plans, job, builder=args.builder) or [WAIT]), *lines(policy, plans)]))

    route.set_defaults(func=show)
    setter = sub.add_parser('plan-set', help='record that a subscription plan is ok, low or out')
    setter.add_argument('plan')
    setter.add_argument('state', choices=STATES)
    setter.add_argument('--until', type=parse_time, help='ISO reset time, local unless it has an offset')
    setter.add_argument('--left', type=float, help='percent of the plan left')

    def save(args):
        policy, home, now = load_policy(), Path.home(), datetime.now(timezone.utc)
        if args.plan not in policy['plans']:
            raise Fail(f'plans: unknown plan {args.plan!r}; use {", ".join(policy["plans"])}', 2)
        until = args.until or now + RETRY_AFTER
        if until <= now:
            raise Fail('plans: --until must be in the future', 2)
        if args.left is not None and not 0 < args.left <= PERCENT:
            raise Fail('plans: --left must be above 0 and at most 100. Use `out` for an empty plan.', 2)
        data = load()

        def authorize(reopening):
            require_caller(data, OK if reopening else args.state)
            return True

        mark(home, args.plan, args.state, left=args.left, until=until, now=now, check=authorize)
        print('\n'.join(lines(policy, statuses(policy, home))))

    setter.set_defaults(func=save)
