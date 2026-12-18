"""A finding: its identity, its evidence pack, its priority and the issue it becomes. Pure functions, no I/O."""
import hashlib
import json

import bounty_constants as K
from bounty_evidence import file_errors, type_errors


def fingerprint(finding):
    """project + state + rule + control ids. The same defect seen at another size or by another finder matches."""
    parts = [finding['project'], finding['state'], finding['rule'], ','.join(sorted(finding['controls']))]
    digest = hashlib.sha256(K.FINGERPRINT_SEP.join(parts).encode()).hexdigest()
    return digest[:K.FINGERPRINT_LEN]


def evidence_errors(finding, files_under=None):
    """Why the evidence pack is incomplete or wrongly typed. A bad priority is reported alone.

    `files_under` (a directory) also checks that the capture and clip exist on disk.
    """
    if finding.get('priority') not in K.PRIORITIES:
        return [f"unknown priority: {finding.get('priority')}"]
    errors = [f'missing evidence: {name}' for name in K.EVIDENCE_FIELDS if finding.get(name) is None]
    errors += type_errors(finding)
    if finding.get(K.NEEDS_INPUT_FIELD) is True and not finding.get(K.CLIP_FIELD):
        errors.append(f'missing evidence: {K.CLIP_FIELD} (the bug needs input or motion)')
    if files_under is not None:
        errors += file_errors(finding, files_under)
    return errors


def identity_fingerprint(finding):
    """The fingerprint, or None when an identity field is missing or mistyped (the finding is rejected, not crashed on)."""
    fields = ('project', 'state', 'rule')
    if not all(isinstance(finding.get(name), str) for name in fields) or not isinstance(finding.get('controls'), list):
        return None
    if not all(isinstance(item, str) for item in finding['controls']):
        return None
    return fingerprint(finding)


def capped(priority):
    """The less severe of `priority` and the unconfirmed cap."""
    return max(priority, K.VISION_PRIORITY_CAP, key=K.PRIORITIES.index)


def effective_priority(finding):
    """A finding read off a picture alone is P2 at most."""
    if finding.get('method') == K.METHOD_VISION:
        return capped(finding['priority'])
    return finding['priority']


def blocks(finding, confidence):
    """Only a confirmed, deterministic P0 or P1 may fail a gate."""
    return (finding.get('method') == K.METHOD_DETERMINISTIC and confidence == K.CONFIRMED
            and finding.get('priority') in K.BLOCKING_PRIORITIES)


def labels(finding, priority):
    sources = finding.get('sources') or [finding['source']]
    return [K.LABEL_BASE, priority, *(f'{K.SOURCE_LABEL_PREFIX}{name}' for name in sources)]


def issue_title(finding, priority):
    return f"[{K.LABEL_BASE}][{priority}] {finding['title']}"


def viewport_text(viewport):
    return f"{viewport['width']}x{viewport['height']}"


def issue_body(finding, confidence, priority):
    steps = '\n'.join(f'{n}. {step}' for n, step in enumerate(finding['steps'], 1))
    measured = json.dumps(finding['measured'], indent=2, sort_keys=True)
    clip = finding.get(K.CLIP_FIELD)
    lines = [
        f"{priority} ({K.PRIORITY_MEANING[priority]}), {confidence}. Source: {finding['source']} ({finding.get('finder', '')}).",
        f"Fingerprint: `{fingerprint(finding)}` (project {finding['project']}, state {finding['state']}, rule {finding['rule']}, "
        f"controls {', '.join(sorted(finding['controls']))}).",
        *(f'{label}: {finding[name]}' for name, label in ((K.STANDARD_FIELD, 'Standard violated'),
                                                         (K.EFFECT_FIELD, 'User effect')) if finding.get(name)),
        f"Viewport {viewport_text(finding['viewport'])}. Seed: {finding['seed']}.",
        f'Measured:\n```json\n{measured}\n```',
        f'Repro from empty storage:\n{steps}',
        f"Capture (defect boxed): {finding['capture']}",
    ]
    if clip:
        lines.append(f'Clip: {clip}')
    lines.append(f'Fix with a commit that says `{K.FIX_TRAILER.format(n="N")}`; close with the retro link.')
    return '\n\n'.join(lines)
