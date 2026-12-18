"""Retro: why the bug escaped, and the prevention check that fails on the broken revision and passes on the fix."""
import bounty_constants as K


def prevention_errors(prevention):
    errors = [f'missing prevention field: {name}' for name in K.PREVENTION_FIELDS if not prevention.get(name)]
    if errors:
        return errors
    if prevention['broken_result'] != K.CHECK_FAILS:
        errors.append('the prevention check must fail on the broken revision')
    if prevention['fixed_result'] != K.CHECK_PASSES:
        errors.append('the prevention check must pass on the fixed revision')
    if prevention['broken_rev'] == prevention['fixed_rev']:
        errors.append('broken_rev and fixed_rev must differ')
    return errors


def retro_errors(retro):
    errors = [f'missing retro field: {name}' for name in K.RETRO_FIELDS if not retro.get(name)]
    if errors:
        return errors
    if retro['escape_reason'] not in K.ESCAPE_REASONS:
        errors.append(f'escape_reason must be one of {list(K.ESCAPE_REASONS)}')
    return errors + prevention_errors(retro['prevention'])


def can_close(issue, retro):
    """Why issue `issue` cannot close yet. An issue closes with its retro link."""
    if not retro:
        return ['no retro: an issue closes with its retro link']
    if not isinstance(retro.get('issue'), int) or isinstance(retro.get('issue'), bool):
        return [f"retro issue must be an integer, got {type(retro.get('issue')).__name__}"]
    if retro['issue'] != issue:
        return [f"retro is for issue {retro.get('issue')}, not {issue}"]
    return retro_errors(retro)
