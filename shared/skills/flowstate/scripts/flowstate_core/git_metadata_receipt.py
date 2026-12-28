"""Read trusted builder baselines before running candidate Git commands."""
from . import git_metadata, ledger_io
from .conductor_registry import Fail
from .store import shared_store_dir


def verify(attempt, checkout, *, strict=False):
    if attempt is None and not strict:
        return f'{git_metadata.UNVERIFIED}: no builder attempt supplied'
    directory = shared_store_dir()
    if directory is None:
        raise Fail('Git metadata receipt requires a trusted repo ledger directory in FLOWSTATE_DIR', 2)
    data = ledger_io.load(ledger_io.ledger_path(directory))
    rows = data.get('attempts') or {}
    result = git_metadata.verify_receipt(rows, attempt, checkout)
    if not strict:
        return result
    if result != git_metadata.VERIFIED:
        raise Fail(result, 2)
    row = rows[attempt]
    if not row.get('observed'):
        raise Fail('Strict verification requires builder check-in', 2)
    # Only invoke candidate Git after verifying the bound checkout and its metadata.
    from .remote_attempt import contains
    if not contains(checkout, row['expected']['revision'], 'HEAD'):
        raise Fail('Cannot prove HEAD contains the starting revision', 2)
    return f'{result}. HEAD contains the starting revision.'


def register(sub):
    parser = sub.add_parser('attempt-verify', help='verify the builder Git metadata receipt before running candidate commands')
    parser.add_argument('--checkout', required=True)
    parser.add_argument('--builder-attempt', required=True)
    parser.add_argument('--strict', action='store_true',
                        help='require verified builder Git metadata, check-in and starting revision ancestry')
    parser.set_defaults(func=lambda args: print(verify(args.builder_attempt, args.checkout, strict=args.strict)))
