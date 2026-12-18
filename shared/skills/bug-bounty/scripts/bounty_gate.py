"""The deterministic-only gate: what triage decided, reduced to block or pass."""
import bounty_constants as K
from bounty_finding import blocks

PRESENT = (K.FILE, K.DUPLICATE, K.CONFIRM, K.REOPEN)  # the defect reproduced and is not suppressed


def gate(triaged):
    """{'blocked', 'blockers'}: a confirmed deterministic P0/P1 that is still present blocks; nothing else does."""
    blockers = [{'fingerprint': item['fingerprint'], 'title': item['title'], 'priority': item['priority'],
                 'issue': item.get('issue')}
                for item in triaged['decisions'] if item['action'] in PRESENT and blocks(item, item.get('confidence'))]
    return {'blocked': bool(blockers), 'blockers': blockers}
