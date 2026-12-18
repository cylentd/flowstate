"""Use the Flowstate receipt verifier from the same installed skills directory."""
from pathlib import Path
import sys


def add_builder_attempt(parser):
    parser.add_argument('--builder-attempt', help='trusted builder attempt ID for Git metadata verification')


def verify_builder_metadata(repo, attempt):
    if attempt is None:
        return 'Git metadata unverified: no builder attempt supplied'
    scripts = Path(__file__).resolve().parents[2] / 'flowstate' / 'scripts'
    if not (scripts / 'flowstate_core' / 'git_metadata_receipt.py').is_file():
        raise ValueError('Git metadata verification requires the installed Flowstate receipt verifier')
    sys.path.insert(0, str(scripts))
    try:
        from flowstate_core.conductor_registry import Fail
        from flowstate_core.git_metadata_receipt import verify

        try:
            return verify(attempt, repo)
        except Fail as error:
            raise ValueError(str(error)) from None
    finally:
        sys.path.pop(0)
