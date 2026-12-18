"""A finding whose fingerprint already has an issue: confirm it, reopen it, or leave it, and who may change its priority."""
import bounty_constants as K


def existing_action(issue, verdict):
    """duplicate | confirm | reopen for a fingerprint that already has an issue."""
    if verdict == K.REPRODUCED and issue['state'] == K.ISSUE_CLOSED:
        return K.REOPEN
    if verdict == K.REPRODUCED and issue.get('confidence') != K.CONFIRMED:
        return K.CONFIRM
    return K.DUPLICATE


def lead_decision_errors(decision):
    """Why a priority decision is not the Lead's explicit one. Empty means it may be applied."""
    if not isinstance(decision, dict):
        return ['no decision']
    errors = [f'missing {name}' for name in K.LEAD_DECISION_FIELDS if not decision.get(name)]
    if decision.get('decided_by') != K.LEAD:
        errors.append('decided_by is not the lead')
    if decision.get('priority') not in K.PRIORITIES:
        errors.append(f"unknown priority: {decision.get('priority')}")
    return errors


def priority_outcome(issue_priority, proposed, confidence, decision):
    """(priority to use, extra decision fields). An existing issue's priority moves only on a Lead decision."""
    if confidence != K.CONFIRMED or proposed == issue_priority:
        return issue_priority, {}
    if not lead_decision_errors(decision) and decision['priority'] != issue_priority:
        update = {'from': issue_priority, 'to': decision['priority'],
                  'decided_by': decision['decided_by'], 'reason': decision['reason']}
        return decision['priority'], {'priority_update': update}
    return issue_priority, {'priority_pending': {'from': issue_priority, 'to': proposed}}
