"""Triage: dedupe, replay verdict, suppression, priority and the issue to file. Pure functions, no I/O.

`replays` maps a fingerprint to a replay record: {'runs': [bool, ...], 'per_run': [{reproduced, provenance, ...}]}.
`issues` maps a fingerprint to {'number', 'state': open|closed, 'priority', 'confidence'}.
`lead_decisions` maps a fingerprint to {'priority', 'decided_by': 'lead', 'reason'}; only that moves an existing priority.
"""
import bounty_constants as K
from bounty_evidence import confirmed_by_check
from bounty_existing import existing_action, priority_outcome
from bounty_finding import capped, evidence_errors, fingerprint, identity_fingerprint, issue_title, labels, viewport_text
from bounty_issues import body_for
from bounty_replay_check import replay_errors
from bounty_suppress import split_suppressions


def replay_verdict(runs):
    if not runs:
        return K.UNREPLAYED
    if not all(isinstance(run, bool) for run in runs):
        return K.INVALID
    if len(runs) < K.REPLAY_RUNS:
        return K.UNSTABLE
    if all(runs):
        return K.REPRODUCED
    return K.NOT_REPRODUCED if not any(runs) else K.UNSTABLE


def best(priorities):
    return min(priorities, key=K.PRIORITIES.index)


def merge_batch(findings):
    """One entry per fingerprint. Priority comes from deterministic members; advisory ones (vision, human) are capped."""
    merged, ranks = {}, {}
    for finding in findings:
        key = fingerprint(finding)
        if key not in merged:
            merged[key] = {**finding, 'sources': [], 'viewports': [], 'finders': [], 'advisory': [], 'context_ids': []}
            ranks[key] = {'deterministic': [], 'advisory': []}
        entry = merged[key]
        entry['check_confirmed'] = entry.get('check_confirmed') or confirmed_by_check(finding)
        advisory = finding.get('method') in K.ADVISORY_METHODS
        ranks[key]['advisory' if advisory else 'deterministic'].append(finding['priority'])
        if not advisory:
            entry['method'] = K.METHOD_DETERMINISTIC
        seen_at = [viewport_text(size) for size in finding.get('viewports') or [finding['viewport']]]
        for field, values in (('sources', [finding['source']]), ('viewports', seen_at),
                              ('finders', [finding.get('finder')]), ('context_ids', [finding.get(K.FINDER_CONTEXT_FIELD)]),
                              ('advisory', [finding['source']] if advisory else [])):
            entry[field] += [value for value in values if value and value not in entry[field]]
    for key, entry in merged.items():
        entry['priority'] = best(ranks[key]['deterministic'] or [capped(p) for p in ranks[key]['advisory']])
    return merged


def verdict_outcome(finding, verdict):
    """(action, confidence, reasons) from the replay verdict alone."""
    vision = finding.get('method') == K.METHOD_VISION
    if verdict == K.NOT_REPRODUCED:
        return K.DROPPED, None, ['did not reproduce in a fresh context']
    if verdict == K.REPRODUCED:
        return K.FILE, K.CONFIRMED, []
    if verdict == K.UNSTABLE:
        return K.FILE, K.UNCONFIRMED, ['replay runs disagreed']
    if vision:
        if finding.get('check_confirmed'):
            return K.FILE, K.UNCONFIRMED, ['vision only: confirmed by a deterministic check, not replayed']
        return K.REJECTED, None, [K.VISION_NEEDS_CONFIRMATION]
    return K.REJECTED, None, ['not replayed: a deterministic finding is filed only after a fresh-context replay']


def judge(finding, record):
    """(verdict, action, confidence, reasons). A record that is not independent evidence is INVALID."""
    errors = replay_errors(record, finding['context_ids'])
    if errors:
        return K.INVALID, K.REJECTED, None, errors
    verdict = replay_verdict(record.get('runs'))
    return (verdict, *verdict_outcome(finding, verdict))


def decide(key, finding, replays, issues, valid_suppressions, lead_decisions):
    verdict, action, confidence, reasons = judge(finding, replays.get(key, {}))
    decision = {'fingerprint': key, 'verdict': verdict, 'sources': finding['sources'], 'viewports': finding['viewports'],
                'finder': finding.get('finder'), 'finders': finding['finders'], 'advisory': finding['advisory'],
                'title': finding['title'], 'method': finding.get('method')}
    priority = finding['priority'] if confidence == K.CONFIRMED else capped(finding['priority'])
    issue = issues.get(key)
    if action == K.FILE and key in valid_suppressions:
        action, reasons = K.SUPPRESSED, [valid_suppressions[key]['reason']]
    elif action == K.FILE and issue:
        action, decision['issue'] = existing_action(issue, verdict), issue['number']
        priority, extra = priority_outcome(issue['priority'], priority, confidence, lead_decisions.get(key))
        decision.update(extra)
    record = replays.get(key, {})
    return {**decision, 'action': action, 'confidence': confidence, 'priority': priority, 'reasons': reasons,
            'labels': labels(finding, priority), 'issue_title': issue_title(finding, priority),
            'body': body_for(finding, confidence, priority, verdict, record) if action in K.ISSUE_ACTIONS else None}


def finder_stats(decisions):
    """Per finder: replays run, the ones that did not repeat, and the false-positive rate (n is `replayed`)."""
    stats = {}
    for decision in decisions:
        if decision['verdict'] in (K.UNREPLAYED, K.UNSTABLE, K.INVALID):
            continue
        row = stats.setdefault(decision['finder'], {'replayed': 0, 'not_reproduced': 0})
        row['replayed'] += 1
        row['not_reproduced'] += decision['verdict'] == K.NOT_REPRODUCED
    return {name: {**row, 'false_positive_rate': row['not_reproduced'] / row['replayed']} for name, row in stats.items()}


def triage(findings, replays, issues, suppressions, today, lead_decisions=None, files_under=None):
    """`files_under`, when given, is the folder a finding's capture and clip must exist in."""
    valid, problems = split_suppressions(suppressions, today)
    decisions = []
    checked = {id(finding): evidence_errors(finding, files_under) for finding in findings}
    for finding in findings:
        errors = checked[id(finding)]
        if errors:
            decisions.append({'fingerprint': identity_fingerprint(finding), 'action': K.REJECTED, 'reasons': errors,
                              'title': finding.get('title'), 'finder': finding.get('finder'),
                              'finders': [finding.get('finder')]})
    complete = [f for f in findings if not checked[id(f)]]
    decisions += [decide(key, entry, replays, issues, valid, lead_decisions or {}) for key, entry in merge_batch(complete).items()]
    scored = [d for d in decisions if 'verdict' in d]
    return {'decisions': decisions, 'finder_stats': finder_stats(scored), 'suppression_errors': problems}
