"""The bounty CLI end to end, as a subprocess: replay, triage, gate, ledger, can-close, board."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

import bounty_constants as K
from bounty_finding import fingerprint
from bounty_fixtures import case, make_finding, repo  # noqa: F401
from testkit import open_issue, replay_record

CLI = str(Path(__file__).with_name('bounty.py'))
TODAY = '2026-12-17'
REPO = 'owner/name'
PAGE = '<!doctype html><body><button id="b" style="position:absolute;left:0;top:0;width:50px;height:50px">x</button></body>'
SPEC = {'id': 'always-broken', 'viewport': {'width': 390, 'height': 844},
        'checks': [{'id': 'c', 'js': "() => ({ok: false, facts: {n: 1}, boxes: [{rect: [0, 0, 50, 50], label: 'b'}]})"}]}


def bounty(*args):
    return subprocess.run([sys.executable, CLI, *args], capture_output=True, text=True)


def write_json(path, data):
    path.write_text(json.dumps(data))
    return str(path)


def triage(tmp_path, findings, replays, *extra, issues=None):
    args = ['triage', '--findings', write_json(tmp_path / 'f.json', findings), '--replays', write_json(tmp_path / 'r.json', replays),
            '--today', TODAY, *extra]
    if issues:
        args += ['--issues', write_json(tmp_path / 'i.json', issues)]
    return bounty(*args)


def decisions_by_action(got):
    return {d['fingerprint']: d['action'] for d in json.loads(got.stdout)['decisions']}


def test_replay_prints_the_verdict_and_exits_1_while_the_defect_is_present(tmp_path):
    page = tmp_path / 'p.html'
    page.write_text(PAGE)
    got = bounty('replay', '--spec', write_json(tmp_path / 's.json', SPEC), '--url', page.as_uri(), '--out', str(tmp_path / 'o'))
    assert (got.returncode, json.loads(got.stdout)['verdict']) == (1, K.REPRODUCED)


def test_a_viewport_override_reruns_the_same_spec_at_another_size_under_its_own_id(tmp_path):
    page = tmp_path / 'p.html'
    page.write_text(PAGE)
    got = bounty('replay', '--spec', write_json(tmp_path / 's.json', SPEC), '--url', page.as_uri(), '--out', str(tmp_path / 'o'),
                 '--viewport', '1500x920')
    result = json.loads(got.stdout)
    assert (result['viewport'], result['id']) == ({'width': 1500, 'height': 920}, 'always-broken-1500x920')


def test_triage_files_a_replayed_finding_and_drops_one_that_did_not_reproduce(tmp_path, make_finding):
    kept, gone = make_finding(rule='overlap'), make_finding(rule='other-rule')
    replays = {fingerprint(kept): replay_record([True, True]), fingerprint(gone): replay_record([False, False])}
    got = triage(tmp_path, [kept, gone], replays)
    assert (got.returncode, decisions_by_action(got)) == (0, {fingerprint(kept): K.FILE, fingerprint(gone): K.DROPPED})


def test_triage_counts_each_finder_in_the_ledger_and_remembers_the_run(tmp_path, make_finding):
    kept, gone = make_finding(rule='overlap'), make_finding(rule='other-rule')
    replays = {fingerprint(kept): replay_record([True, True]), fingerprint(gone): replay_record([False, False])}
    ledger = tmp_path / 'ledger.json'
    triage(tmp_path, [kept, gone], replays, '--ledger', str(ledger), '--run-id', 'run-1')
    got = json.loads(ledger.read_text())
    assert (got['runs'], got['finders']['crew-a']['submitted'], got['finders']['crew-a']['not_reproduced']) == (['run-1'], 2, 1)


def test_a_ledger_needs_a_run_id_so_a_rerun_cannot_double_count(tmp_path, make_finding):
    got = triage(tmp_path, [make_finding()], {}, '--ledger', str(tmp_path / 'ledger.json'))
    assert (got.returncode, 'run-id' in got.stderr) == (2, True)


@pytest.mark.parametrize('flags, code', [(['--enforce-gate'], 1), ([], 0)])
def test_the_gate_blocks_only_when_asked_and_only_for_a_confirmed_deterministic_p1(tmp_path, make_finding, flags, code):
    finding = make_finding(priority='P1')
    got = triage(tmp_path, [finding], {fingerprint(finding): replay_record([True, True])}, *flags)
    assert (got.returncode, json.loads(got.stdout)['gate']['blocked']) == (code, True)


def test_a_vision_finding_never_trips_the_gate(tmp_path, make_finding):
    finding = make_finding(priority='P0', method='vision')
    got = triage(tmp_path, [finding], {fingerprint(finding): replay_record([True, True])}, '--enforce-gate')
    assert (got.returncode, json.loads(got.stdout)['gate']['blocked']) == (0, False)


def test_a_repo_turns_each_decision_into_the_gh_calls_without_running_them(tmp_path, make_finding):
    finding = make_finding()
    got = triage(tmp_path, [finding], {fingerprint(finding): replay_record([True, True])}, '--repo', REPO)
    command = json.loads(got.stdout)['decisions'][0]['commands'][0]
    assert command[:5] == ['gh', 'issue', 'create', '-R', REPO]


@pytest.mark.parametrize('present, action', [(True, K.FILE), (False, K.REJECTED)])
def test_check_files_rejects_evidence_whose_capture_is_not_on_disk(tmp_path, make_finding, present, action):
    if present:
        (tmp_path / 'boxed.png').write_bytes(b'png')
    finding = make_finding()
    got = triage(tmp_path, [finding], {fingerprint(finding): replay_record([True, True])}, '--check-files', str(tmp_path))
    assert list(decisions_by_action(got).values()) == [action]


def test_only_an_explicit_lead_decision_changes_an_existing_issues_priority(tmp_path, make_finding):
    finding = make_finding(priority='P1')
    key = fingerprint(finding)
    lead = {key: {'priority': 'P1', 'decided_by': K.LEAD, 'reason': 'blocks the first visit'}}
    got = triage(tmp_path, [finding], {key: replay_record([True, True])}, '--lead-decisions', write_json(tmp_path / 'l.json', lead),
                 issues={key: open_issue(priority='P2')})
    assert json.loads(got.stdout)['decisions'][0]['priority_update']['to'] == 'P1'


def test_can_close_refuses_an_issue_without_its_retro(tmp_path, case):
    retro = write_json(tmp_path / 'retro.json', {'issue': 7})
    got = bounty('can-close', '--issue', '23', '--retro', retro, '--base-dir', str(case.base), '--repo', str(case.repo['path']))
    assert (got.returncode, 'retro is for issue 7, not 23' in got.stdout) == (1, True)


def test_can_close_passes_only_when_the_receipt_the_replays_and_git_back_the_retro(tmp_path, case):
    got = bounty('can-close', '--issue', '7', '--retro', case.save_retro(tmp_path / 'retro.json'), '--base-dir', str(case.base),
                 '--repo', str(case.repo['path']))
    assert (got.returncode, json.loads(got.stdout)['problems']) == (0, [])


def test_can_close_refuses_a_retro_whose_receipt_is_missing(tmp_path, case):
    case.retro['prevention']['receipt'] = 'gone.json'
    got = bounty('can-close', '--issue', '7', '--retro', case.save_retro(tmp_path / 'retro.json'), '--base-dir', str(case.base),
                 '--repo', str(case.repo['path']))
    assert (got.returncode, json.loads(got.stdout)['problems']) == (1, ['receipt file not found: gone.json'])


def test_board_prints_the_contract_and_runs_nothing(tmp_path):
    got = bounty('board', '--owner', 'me', '--number', '4', '--repos', 'me/a', 'me/b', '--project-name', 'Quality')
    contract = json.loads(got.stdout)
    assert (got.returncode, contract['executed'], contract['requires_scope']) == (0, False, K.BOARD_SCOPE)


def test_board_reads_the_project_name_from_the_adapter(tmp_path):
    adapter = tmp_path / 'adapter.py'
    adapter.write_text("PROJECT_NAME = 'From Adapter'\n")
    got = bounty('board', '--owner', 'me', '--number', '4', '--repos', 'me/a', '--adapter', str(adapter))
    assert (got.returncode, json.loads(got.stdout)['project']['name']) == (0, 'From Adapter')


def test_board_without_any_project_name_exits_1(tmp_path):
    got = bounty('board', '--owner', 'me', '--number', '4', '--repos', 'me/a')
    assert (got.returncode, 'project name' in got.stderr) == (1, True)


@pytest.mark.parametrize('scopes, code', [("'gist', 'repo'", 1), (f"'repo', '{K.BOARD_SCOPE}'", 0)])
def test_board_scope_exits_1_while_the_token_cannot_use_projects(tmp_path, scopes, code):
    auth = tmp_path / 'auth.txt'
    auth.write_text(f'  - Token scopes: {scopes}\n')
    got = bounty('board-scope', '--auth-file', str(auth))
    assert (got.returncode, json.loads(got.stdout)['ok']) == (code, code == 0)
