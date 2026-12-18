"""Read trusted builder baselines before running candidate Git commands."""
from . import git_metadata, ledger_io
from .conductor_registry import Fail
from .store import shared_store_dir


def verify(attempt, checkout):
    if attempt is None:
        return f'{git_metadata.UNVERIFIED}: no builder attempt supplied'
    directory = shared_store_dir()
    if directory is None:
        raise Fail('Git metadata receipt requires a trusted repo ledger directory in FLOWSTATE_DIR', 2)
    data = ledger_io.load(ledger_io.ledger_path(directory))
    return git_metadata.verify_receipt(data.get('attempts') or {}, attempt, checkout)


def register(sub):
    parser = sub.add_parser('attempt-verify', help='verify the builder Git metadata receipt before running candidate commands')
    parser.add_argument('--checkout', required=True)
    parser.add_argument('--builder-attempt', required=True)
    parser.set_defaults(func=lambda args: print(verify(args.builder_attempt, args.checkout)))
