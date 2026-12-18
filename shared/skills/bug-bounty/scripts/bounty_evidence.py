"""Typed checks for an evidence pack. A field that is present must also be the right kind of thing."""
from pathlib import Path

import bounty_constants as K

TEXT_RULE = 'must be a non-empty string'


def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def is_size(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def text_errors(finding):
    required = [name for name in K.EVIDENCE_TEXT_FIELDS if not is_text(finding.get(name))]
    judged = (K.STANDARD_FIELD, K.EFFECT_FIELD)  # a vision finding must carry both; others may
    required += [name for name in judged if finding.get('method') == K.METHOD_VISION and not is_text(finding.get(name))]
    typed = [name for name in ('capture', 'seed', K.FINDER_CONTEXT_FIELD, *judged)
             if name not in required and finding.get(name) is not None and not is_text(finding[name])]
    return [f'{name} {TEXT_RULE}' for name in required + typed]


def confirmed_by_check(finding):
    """A passing deterministic check named in `confirmation`: the one non-replay way to back a vision finding."""
    proof = finding.get(K.CONFIRMATION_FIELD)
    return (isinstance(proof, dict) and proof.get('kind') == K.CONFIRM_CHECK and is_text(proof.get('check'))
            and proof.get('ok') is True)


def shape_errors(finding):
    errors = []
    for name in K.EVIDENCE_LIST_FIELDS:
        value = finding.get(name)
        if value is not None and not (isinstance(value, list) and value and all(is_text(item) for item in value)):
            errors.append(f'{name} must be a non-empty list of strings')
    if finding.get('measured') is not None and not (isinstance(finding['measured'], dict) and finding['measured']):
        errors.append('measured must be a non-empty object')
    size = finding.get('viewport')
    if size is not None and not (isinstance(size, dict) and is_size(size.get('width')) and is_size(size.get('height'))):
        errors.append('viewport must have a positive integer width and height')
    return errors


def flag_errors(finding):
    errors = []
    if finding.get('method') not in K.METHODS:
        errors.append(f"method must be one of {', '.join(K.METHODS)}")
    if finding.get(K.NEEDS_INPUT_FIELD) is not None and not isinstance(finding[K.NEEDS_INPUT_FIELD], bool):
        errors.append(f'{K.NEEDS_INPUT_FIELD} must be true or false')
    if finding.get(K.CLIP_FIELD) is not None and not is_text(finding[K.CLIP_FIELD]):
        errors.append(f'{K.CLIP_FIELD} must be a path (a non-empty string)')
    return errors


def type_errors(finding):
    return text_errors(finding) + shape_errors(finding) + flag_errors(finding)


def file_errors(finding, files_under):
    """Named files that are not on disk. A relative path is read under `files_under`."""
    base = Path(files_under)
    return [f'{name} file not found: {finding[name]}' for name in K.EVIDENCE_PATH_FIELDS
            if is_text(finding.get(name)) and not (base / finding[name]).exists()]
