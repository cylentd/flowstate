"""Claude cloud runs for nonvisual builds and reviews, used before the worker machines (#2235).

While builds run on usage credits, a build still takes an idle machine.

A run is an ordinary remote attempt whose environment is `cloud`: it takes no machine slot and no T3
thread or checkout path exists for it. Only an agent can call RemoteTrigger, so `cloud-create` prints
the request body. The run's one pushed branch is its delivery.
"""
import json
import re
import subprocess
import sys
import time
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import plan_routing, remote_attempt, remote_attempt_ledger, worker_routing
from .attempt_delivery import REPORT_MAX_LINES
from .attempt_receipts import expiry_due, now
from .conductor_registry import Fail
from .constants import REMOTE_MAX_REPORT_CHARS
from .model_fallback import CREDITS_PLAN, PROVIDER_INSTANCES, instance_of
from .store import read_user_config
from .worker_fleet import select_best_host

CLOUD = 'cloud'  # the environment name on the attempt; the real ID stays in the user config
CONFIG_KEY = 'cloud_environment_id'
BUILD, REVIEW = 'build', 'review'
MAX_OPEN_RUNS = 8  # Owner, 2026-12-25: more needs Owner.
IDLE_CPU_PERCENT = 50  # Starting value of 2026-12-25, not set by the Owner: under it a machine is idle.
START_DELAY_MINUTES = 3  # RemoteTrigger wants run_once_at a few minutes ahead.
WAIT_SECONDS = 6900  # under the two-hour ceiling of a background command
POLL_SECONDS = 60  # one request a minute to the git host
GIT_SECONDS = 120  # a network Git call that hangs longer than this has failed
EXIT_TIMEOUT = 8  # cloud-wait ran out of time; 2 to 7 already mean other things
TOOLS = ('Bash', 'Read', 'Write', 'Edit', 'Glob', 'Grep')
SSH_URL = re.compile(r'(?:ssh://)?git@([^:/]+)[:/](.+)')
URL_USERINFO = re.compile(r'(https?://)[^/@]+@')
# A home tool folder or a Windows drive path (the letter must not end a word such as `https`).
ABSENT_PATH = re.compile(r'~[\\/]\.(?:claude|agents)\b|(?<![A-Za-z0-9])[A-Za-z]:[\\/]')
# Each line answers a real run that went wrong.
RUN_RULES = (
    'Send no notification.',
    'Leave a clean tree before the one push: delete scratch files. If a stop hook asks to commit untracked '
    'files, delete them instead. A second commit would replace the report.',
    'The machine is Linux with 4 CPUs, 15 GB, no GPU and no PowerShell. The default Node is 22; Node 24 is at '
    '/opt/node24/bin, so put it first on PATH when the repository needs it. List tests that fail only for '
    'these reasons in the report; they are not fixed.',
)


def branch_of(attempt):
    return f'claude/{attempt}'


def verdict_file(attempt):
    return f'cloud-verdict/{attempt}.md'


def open_runs(rows):
    current = datetime.now(timezone.utc)
    return sum(row.get('outcome') == 'open' and not row.get('delivered')
               and bool((row.get('remote') or {}).get(CLOUD)) and not expiry_due(row, current)
               for row in rows.values())


def claude_problem(job, builder):
    """Why routing does not let Claude take this job now, or ''."""
    mode = worker_routing.active_mode()
    if mode not in (worker_routing.NORMAL, worker_routing.PLANS):
        return f'{mode} routing keeps builds and reviews off Claude'
    policy, home = worker_routing.plans_policy(), Path.home()
    plans = plan_routing.statuses(policy, home)
    claude = plan_routing.plan_of(policy, 'claude')
    if claude is None or plans[claude].state != plan_routing.OK:
        return f'the claude plan is {plans[claude].state if claude else "not configured"}'
    if job != REVIEW:
        return ''
    if not builder:
        return 'a review needs --builder, the provider that built the work'
    routes = plan_routing.pick(policy, plans, REVIEW, builder=builder)
    if not any(plan_routing.plan_of(policy, route.split('/')[0]) == claude for route in routes):
        return f'route review --builder {builder} does not name Claude'
    return ''


def limit_problem(rows, job, builder):
    """The first limit that keeps this job off the cloud, or ''."""
    if not str(read_user_config(Path.home()).get(CONFIG_KEY) or '').strip():
        return f'{CONFIG_KEY} is not set in the user config'
    if problem := claude_problem(job, builder):
        return problem
    if (running := open_runs(rows)) >= MAX_OPEN_RUNS:
        return f'{running} cloud runs are already open; more needs the Owner'
    return ''


def builds_on_credits():
    """True while the credits plan is ok and leads `route build`."""
    policy = worker_routing.plans_policy()
    plans = plan_routing.statuses(policy, Path.home())
    routes = plan_routing.pick(policy, plans, BUILD)
    return (bool(routes) and plan_routing.plan_of(policy, routes[0].split('/')[0]) == CREDITS_PLAN
            and plans[CREDITS_PLAN].state == plan_routing.OK)


def offer(choice, hosts, args, load):
    """Answer `cloud` when the caller says the work may go there and every limit holds."""
    if args.os not in (None, 'linux') or args.arch or args.tag:
        return dict(choice, cloud='the work needs a particular machine')
    try:
        if problem := limit_problem(load().get('attempts') or {}, args.cloud_eligible, args.builder):
            return dict(choice, cloud=problem)
        idle = [host for host in hosts if host['eligible'] and host['cpu_measured']
                and host['cpu_used_percent'] < IDLE_CPU_PERCENT]
        if idle and args.cloud_eligible == BUILD and builds_on_credits():
            return select_best_host(idle)
    except Fail as err:
        return dict(choice, cloud=str(err))
    reason = 'fleet-full' if choice['target'] == 'queue' else 'cloud-first'
    return dict(target=CLOUD, selected=CLOUD, label=CLOUD, reason=reason)


def git(tree, *args):
    try:
        done = subprocess.run(['git', '-C', tree, *args], capture_output=True, text=True, encoding='utf-8',
                              errors='replace', timeout=GIT_SECONDS,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.TimeoutExpired) as err:
        raise Fail(f'git {args[0]} failed: {err}', 2) from err
    if done.returncode:
        raise Fail(f'git {args[0]} failed: {done.stderr.strip()}', 2)
    return done.stdout.strip()


def source_url(tree):
    """The origin as an https address with no credentials in it."""
    url = git(tree, 'remote', 'get-url', 'origin')
    if ssh := SSH_URL.fullmatch(url):
        return f'https://{ssh[1]}/{ssh[2]}'
    return URL_USERINFO.sub(r'\1', url)


def cloud_row(rows, attempt):
    row = remote_attempt_ledger.open_row(rows, attempt)
    if (row.get('remote') or {}).get('assignment', {}).get('environment') != CLOUD:
        raise Fail(f'not a cloud attempt; start it with --remote-environment {CLOUD}', 2)
    return row


def started_row(rows, attempt):
    row = cloud_row(rows, attempt)
    if not row['remote'].get(CLOUD):
        raise Fail('no cloud run for this attempt; run cloud-create first', 2)
    if row.get('delivered'):
        raise Fail('attempt already delivered', 2)
    return row


def prompt(attempt, row, job, brief):
    branch, base = branch_of(attempt), row['expected']['revision']
    lines = [f'You are the only worker for Flowstate attempt {attempt}. Start no subagents.',
             f'Start from commit {base}: `git switch -c {branch} {base}`.',
             f'Push exactly one branch, {branch}, once, after your last commit. Open no pull request. '
             'Do not land, merge or push any other branch.',
             *RUN_RULES]
    if job == BUILD:
        lines.append('Write the failing test first and see it fail; never skip or weaken a test.')
    if job == REVIEW:
        lines.append(f'This is a review. Change no code. Push only the verdict file {verdict_file(attempt)} in one '
                     f'commit: PASS or FAIL first, then the findings, in at most {REPORT_MAX_LINES} lines.')
    else:
        lines.append(f'Your final commit message is your report: at most {REPORT_MAX_LINES} lines, '
                     'with the tests run and their results.')
    return '\n'.join([*lines, '', 'Brief:', brief])


def create_body(attempt, row, job, brief, environment):
    due = datetime.now(timezone.utc) + timedelta(minutes=START_DELAY_MINUTES)
    message = dict(role='user', content=prompt(attempt, row, job, brief))
    data = dict(uuid=str(uuid.uuid4()), session_id='', type='user', parent_tool_use_id=None, message=message)
    context = dict(model=row['model'], allowed_tools=list(TOOLS),
                   sources=[dict(git_repository=dict(url=source_url(row['expected']['tree'])))])
    ccr = dict(environment_id=environment, session_context=context, events=[dict(data=data)])
    return dict(name=f'flowstate {attempt}', run_once_at=due.strftime('%Y-%m-%dT%H:%M:%SZ'), enabled=True,
                clear_mcp_connections=True, job_config=dict(ccr=ccr))


def create(rows, attempt, builder, brief):
    """Check every limit again, count the run as open and return the RemoteTrigger body."""
    row = cloud_row(rows, attempt)
    job = row.get('kind')
    if job not in (BUILD, REVIEW):
        raise Fail('only a build or a review may run in the cloud', 2)
    if instance_of(row['provider']) != PROVIDER_INSTANCES['claude']:
        raise Fail('not a Claude attempt on the included plan; a cloud run takes no credits or extra instance', 2)
    if row.get('delivered'):
        raise Fail('attempt already delivered', 2)
    if row['remote'].get(CLOUD):
        raise Fail('this attempt already has a cloud run; close it before another one', 2)
    if problem := limit_problem(rows, job, builder):
        raise Fail(f'cloud: {problem}', 2)
    if found := ABSENT_PATH.search(brief):
        raise Fail(f'cloud: the brief names {found[0]}, and the cloud machine has no such path. Write the method '
                   'into the brief and use paths relative to the repository.', 2)
    tree, base = row['expected']['tree'], row['expected']['revision']
    if not git(tree, 'branch', '-r', '--list', 'origin/*', '--contains', base):
        raise Fail('no origin branch holds the starting revision; push the starting revision first', 2)
    body = create_body(attempt, row, job, brief, read_user_config(Path.home())[CONFIG_KEY].strip())
    row['remote'][CLOUD] = dict(branch=branch_of(attempt), created=now())
    return body


def wait(tree, branch, seconds, poll):
    """The branch's commit once origin has it, else None at the deadline."""
    deadline, problem = time.monotonic() + seconds, ''
    while True:
        try:
            if found := git(tree, 'ls-remote', 'origin', f'refs/heads/{branch}'):
                return found.split()[0], ''
            problem = ''
        except Fail as err:  # a passing network error must not end the wait
            problem = str(err)
        left = deadline - time.monotonic()
        if left <= 0:
            return None, problem
        time.sleep(min(poll, left))


def clip_report(text):
    """A report the ledger accepts; the full text stays on the branch."""
    lines = '\n'.join(text.strip().splitlines()[:REPORT_MAX_LINES])
    clean = ''.join(char for char in lines if char in '\n\t' or unicodedata.category(char) not in ('Cc', 'Cs'))
    return clean[:REMOTE_MAX_REPORT_CHARS]


def pushed(attempt, row):
    """Fetch the run's branch and return its commit and report."""
    tree, base, branch = row['expected']['tree'], row['expected']['revision'], branch_of(attempt)
    tracking = f'refs/remotes/origin/{branch}'
    git(tree, 'fetch', '--quiet', 'origin', f'+refs/heads/{branch}:{tracking}')
    head = git(tree, 'rev-parse', tracking)
    if head == base or not remote_attempt.contains(tree, base, head):
        raise Fail(f'{branch} does not build on the starting revision {base}', 2)
    if row.get('kind') != REVIEW:
        report = git(tree, 'log', '-1', '--format=%B', head)
    elif remote_attempt.run_git(tree, 'cat-file', '-e', f'{head}:{verdict_file(attempt)}').returncode:
        raise Fail(f'the verdict file {verdict_file(attempt)} is missing from {branch}', 2)
    else:
        report = git(tree, 'show', f'{head}:{verdict_file(attempt)}')
    report = clip_report(report)
    remote_attempt.check_report(report)
    return head, report


def record(row, head, report):
    assignment = row['remote']['assignment']
    row['observed'] = dict(scope=assignment['scope'], revision=assignment['revision'], tree='',
                           environment=CLOUD, thread='')
    row['remote']['head'] = head
    row.update(report=report, delivered=now(), delivered_thread='')


def register(sub, locked, load, save):
    def attempts():
        return load().get('attempts') or {}

    def run_create(args):
        try:
            brief = Path(args.brief).read_text(encoding='utf-8')
        except (OSError, UnicodeError) as err:
            raise Fail(f'cannot read the brief: {err}', 2) from err
        with locked():
            data = load()
            body = create(data.get('attempts') or {}, args.attempt, args.builder, brief)
            save(data)
        print(json.dumps(body))
        print('Send this body with RemoteTrigger action create. The response must show mcp_connections []; '
              'if it does not, disable the trigger.', file=sys.stderr)

    def run_wait(args):
        row = started_row(attempts(), args.attempt)
        branch = branch_of(args.attempt)
        head, problem = wait(row['expected']['tree'], branch, args.timeout, args.interval)
        if head is None:
            raise Fail(f'{branch} has not appeared on origin after {args.timeout:g}s. {problem}'.strip(), EXIT_TIMEOUT)
        print(branch, head)

    def run_record(args):
        head, report = pushed(args.attempt, started_row(attempts(), args.attempt))  # network, outside the lock
        with locked():
            data = load()
            record(started_row(data.get('attempts') or {}, args.attempt), head, report)
            save(data)
        print(json.dumps(dict(attempt=args.attempt, head=head)))

    start = sub.add_parser('cloud-create', help='PC: print the RemoteTrigger create body for a cloud attempt')
    start.add_argument('--brief', required=True, help='the task text for the run')
    start.add_argument('--builder', help='for a review: the provider that built the work')
    start.set_defaults(func=run_create)
    waiting = sub.add_parser('cloud-wait', help='PC: wait for the run to push its branch; run in the background')
    waiting.add_argument('--timeout', type=float, default=WAIT_SECONDS, help='seconds; exit 8 when they run out')
    waiting.add_argument('--interval', type=float, default=POLL_SECONDS, help='seconds between looks at origin')
    waiting.set_defaults(func=run_wait)
    take = sub.add_parser('cloud-record', help="PC: record the run's pushed branch on the attempt")
    take.set_defaults(func=run_record)
    for parser in (start, waiting, take):
        parser.add_argument('attempt')
