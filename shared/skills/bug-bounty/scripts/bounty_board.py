"""A cross-repo GitHub Projects board for bug-bounty issues, as a generated contract. Never executed here.

`gh project` needs the `project` token scope; `scope_status` reads `gh auth status` and says when it is missing.
Ids that only exist after creation (item, project, field and option ids) are `{placeholders}` the runner fills in
from `gh project field-list <n> --owner <o> --format json`.
"""
import re

import bounty_constants as K
from bounty_replay_check import replay_errors

SCOPES_LINE = re.compile(r'Token scopes:\s*(.+)')


class BoardGateError(ValueError):
    """An issue was moved to a status its evidence does not allow."""


def triaged_errors(record):
    """An issue may enter Triaged only with a replay receipt: booleans from fresh, distinct contexts."""
    if not (record or {}).get('runs'):
        return ['no replay receipt: an issue moves to Triaged only after a replay']
    return replay_errors(record)


def field_spec(name):
    options = K.BOARD_OPTIONS.get(name)
    return {'name': name, 'type': 'SINGLE_SELECT' if options else 'TEXT', 'options': list(options) if options else None}


def field_command(spec, owner, number):
    command = ['gh', 'project', 'field-create', str(number), '--owner', owner, '--name', spec['name'], '--data-type', spec['type']]
    if spec['options']:
        command += ['--single-select-options', ','.join(spec['options'])]
    return command


def rules_for(repos):
    return [{'repo': repo, 'on': event,
             'when': {'label': K.LABEL_BASE, **({'replay_receipt': True} if event == 'labeled' else {})},
             'then': f'add to the board with Status {K.BOARD_INITIAL_STATUS}' if event == 'labeled'
             else f'set Status {K.BOARD_STATUSES[-1]} only when the retro link is present'}
            for repo in repos for event in K.BOARD_EVENTS]


def board_contract(owner, number, repos, project_name):
    """`project_name` is the board's title in the caller's config or adapter; the skill names no project."""
    if not (project_name or '').strip():
        raise ValueError('a project name is required: read it from the config or the repo adapter')
    fields = [field_spec(name) for name in K.BOARD_FIELDS]
    return {
        'executed': False, 'requires_scope': K.BOARD_SCOPE,
        'project': {'owner': owner, 'number': number, 'name': project_name.strip()},
        'fields': fields, 'rules': rules_for(repos),
        'setup_commands': [field_command(spec, owner, number) for spec in fields],
        'notes': ['A new project already has a Status field: set its options to the Status options here instead of creating it.'],
    }


def set_command(name, value):
    if name in K.BOARD_OPTIONS:
        choice = ['--single-select-option-id', f'{{option_id:{name}:{value}}}']
    else:
        choice = ['--text', value]
    return ['gh', 'project', 'item-edit', '--id', '{item_id}', '--project-id', '{project_id}',
            '--field-id', f'{{field_id:{name}}}', *choice]


def item_commands(decision, issue_url, owner, number, replay_record):
    """Add one issue to the board, then set every field from its triage decision. Needs a replay receipt (Triaged gate)."""
    errors = triaged_errors(replay_record)
    if errors:
        raise BoardGateError('; '.join(errors))
    values = {'Priority': decision['priority'], 'Source': ','.join(decision['sources']),
              'Confidence': decision.get('confidence') or K.UNCONFIRMED, 'Fingerprint': decision['fingerprint'],
              'Status': K.BOARD_INITIAL_STATUS}
    add = ['gh', 'project', 'item-add', str(number), '--owner', owner, '--url', issue_url, '--format', 'json']
    return [add, *(set_command(name, values[name]) for name in K.BOARD_FIELDS)]


def scope_status(auth_text):
    """Whether the gh token can run `gh project`. Text with no scope line is not ok: it is not guessed."""
    found = SCOPES_LINE.search(auth_text)
    if not found:
        return {'ok': False, 'scopes': [], 'missing': [K.BOARD_SCOPE]}
    scopes = [item.strip().strip("'") for item in found.group(1).split(',')]
    missing = [] if K.BOARD_SCOPE in scopes else [K.BOARD_SCOPE]
    return {'ok': not missing, 'scopes': scopes, 'missing': missing}
