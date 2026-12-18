import json
import subprocess

import pytest

from test_po_observe import counted_workers, worker_report, worker_report_root


@pytest.fixture()
def observer_repo_store(tmp_path, monkeypatch):
    root = worker_report_root(tmp_path, monkeypatch)
    home = tmp_path / 'home'
    config = home / '.flowstate' / 'config.json'
    config.parent.mkdir(parents=True)
    config.write_text('{"store": "repo"}', encoding='utf-8')
    legacy = home / '.agent-conductor' / 'ledger.json'
    legacy.parent.mkdir()
    legacy.write_text('{"items": []}', encoding='utf-8')
    for name in ('HOME', 'USERPROFILE'):
        monkeypatch.setenv(name, str(home))
    for name in ('FLOWSTATE_DIR', 'AGENT_CONDUCTOR_DIR'):
        monkeypatch.delenv(name, raising=False)
    return root


def test_observer_reads_repo_store_for_the_report_target(monkeypatch, capsys, observer_repo_store):
    root = observer_repo_store
    subprocess.run(['git', 'init', '-q', str(root)], check=True)
    store = root / '.flowstate'
    store.mkdir()
    (store / 'ledger.json').write_text(json.dumps(dict(items=[], attempts=counted_workers())), encoding='utf-8')

    output = worker_report(root, monkeypatch, capsys, {}, '2')

    assert 'worker build claude-opus-5-5' in output
