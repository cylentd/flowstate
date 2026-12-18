"""Triage decisions as `gh` argument lists and an issue body. Generated here, run by the caller; nothing is executed."""
import bounty_constants as K
from bounty_finding import issue_body


def replay_section(verdict, record):
    """The replay as the issue reader needs it: the verdict, then one line per fresh-context run."""
    per_run = record.get('per_run') or []
    hits = sum(1 for item in per_run if item.get('reproduced') is True)
    lines = [f'Replay: {verdict} in {hits} of {len(per_run)} fresh contexts (empty storage each).']
    for item in per_run:
        outcome = 'reproduced' if item.get('reproduced') else 'did not reproduce'
        lines.append(f"- run {item['run']}: {outcome}, {item.get('duration_s')} s, context {item['provenance']['context_id']}")
    return '\n'.join(lines)


def body_for(finding, confidence, priority, verdict, record):
    parts = [issue_body(finding, confidence or K.UNCONFIRMED, priority), replay_section(verdict, record)]
    if finding.get('advisory'):
        parts.append(f"Advisory only (cannot raise severity): {', '.join(finding['advisory'])}")
    return '\n\n'.join(parts)


def create_command(decision, repo):
    labels = list(decision['labels'])
    if decision.get('confidence') == K.UNCONFIRMED:
        labels.append(K.UNCONFIRMED_LABEL)
    return ['gh', 'issue', 'create', '-R', repo, '--title', decision['issue_title'], '--body', decision['body'],
            '--label', ','.join(labels)]


def edit_arguments(decision):
    arguments = []
    if decision['action'] == K.CONFIRM:
        arguments += ['--remove-label', K.UNCONFIRMED_LABEL]
    update = decision.get('priority_update')
    if update:
        arguments += ['--remove-label', update['from'], '--add-label', update['to'], '--title', decision['issue_title']]
    return arguments


def notes_for(decision):
    notes = {K.CONFIRM: 'Confirmed: reproduced in fresh contexts.', K.REOPEN: 'Reopened: the defect reproduces again.'}
    lines = [notes[decision['action']]] if decision['action'] in notes else []
    update, pending = decision.get('priority_update'), decision.get('priority_pending')
    if update:
        lines.append(f"Priority {update['from']} to {update['to']}, decided by {update['decided_by']}: {update['reason']}")
    if pending:
        lines.append(f"Lead decision needed: {pending['from']} to {pending['to']} (the replay supports the higher severity).")
    return lines


def issue_commands(decision, repo):
    """The gh calls for one decision: create, or reopen/edit/comment on the existing issue. Often none."""
    if decision['action'] == K.FILE and 'issue' not in decision:
        return [create_command(decision, repo)]
    if 'issue' not in decision:
        return []
    number, commands = str(decision['issue']), []
    if decision['action'] == K.REOPEN:
        commands.append(['gh', 'issue', 'reopen', number, '-R', repo])
    arguments = edit_arguments(decision)
    if arguments:
        commands.append(['gh', 'issue', 'edit', number, '-R', repo, *arguments])
    notes = notes_for(decision)
    if notes:
        commands.append(['gh', 'issue', 'comment', number, '-R', repo, '--body', '\n\n'.join(notes)])
    return commands
