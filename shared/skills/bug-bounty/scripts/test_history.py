"""Historical replay: broken vs fixed revision becomes a prevention receipt."""
import subprocess
import sys

import pytest

import bounty_constants as K
from bounty_retro import prevention_errors
from history import prevention_receipt, run_history, serve


def fake_replay(verdicts):
    def replay_fn(spec, url, out_dir):
        return {'verdict': verdicts[url], 'runs': [True], 'facts': {}}
    return replay_fn


def run(verdicts, checkouts):
    return run_history(
        {'id': 'card-over-build'}, {'broken': 'aaa', 'fixed': 'bbb'},
        urls={'aaa': 'broken-url', 'bbb': 'fixed-url'}, replay_fn=fake_replay(verdicts), checkout_fn=checkouts.append,
        out_dir='unused')


def test_a_defect_on_the_broken_revision_only_is_a_valid_prevention_receipt():
    seen = []
    got = run({'broken-url': K.REPRODUCED, 'fixed-url': K.NOT_REPRODUCED}, seen)
    assert (got['broken_result'], got['fixed_result'], seen) == (K.CHECK_FAILS, K.CHECK_PASSES, ['aaa', 'bbb'])
    assert prevention_errors(got) == []


@pytest.mark.parametrize('verdicts,errors', [
    ({'broken-url': K.NOT_REPRODUCED, 'fixed-url': K.NOT_REPRODUCED}, 'must fail on the broken revision'),
    ({'broken-url': K.REPRODUCED, 'fixed-url': K.REPRODUCED}, 'must pass on the fixed revision'),
    ({'broken-url': K.REPRODUCED, 'fixed-url': K.UNSTABLE}, 'must pass on the fixed revision'),
])
def test_a_check_that_does_not_separate_the_revisions_is_rejected(verdicts, errors):
    assert errors in prevention_errors(run(verdicts, []))[0]


def test_receipt_without_a_fixed_revision_is_pending_not_passing():
    got = prevention_receipt('c', {'broken': 'aaa', 'fixed': None}, {'aaa': K.REPRODUCED})
    assert (got['broken_result'], got['fixed_result']) == (K.CHECK_FAILS, None)


def test_a_server_that_never_listens_is_killed_and_reported():
    command = [sys.executable, '-c', 'import time; time.sleep(60)']
    with pytest.raises(TimeoutError, match='never answered'):
        with serve(command, '.', 'http://127.0.0.1:1/', wait_s=1):
            pass
    if sys.platform == 'win32':  # no pgrep: read the command lines of live processes
        listing = subprocess.run(
            ['powershell', '-NoProfile', '-Command',
             "(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*time.sleep(60)*' "
             "-and $_.CommandLine -notlike '*Get-CimInstance*' }).Count"],
            capture_output=True, text=True)
        assert int(listing.stdout.strip() or 0) == 0
    else:
        assert subprocess.run(['pgrep', '-f', 'time.sleep\\(60\\)'], capture_output=True).returncode == 1
