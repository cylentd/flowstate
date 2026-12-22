import importlib.util
import json
import pathlib

import pytest

spec = importlib.util.spec_from_file_location("po_observe", pathlib.Path(__file__).with_name("po_observe.py"))
po = importlib.util.module_from_spec(spec)
spec.loader.exec_module(po)

KEYS = ["demo-app", "loft-rumble", "plush-valley"]
NOW = po.iso("2026-11-19T20:00:00Z")


def turn(size_read, cmd=None, agent=False, sidechain=False):
    content = []
    if cmd:
        content.append({"type": "tool_use", "name": "Bash", "input": {"command": cmd}})
    if agent:
        content.append({"type": "tool_use", "name": "Agent", "input": {}})
    return json.dumps({"type": "assistant", "isSidechain": sidechain, "message": {
        "model": "claude-opus-5-5", "content": content,
        "usage": {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": size_read}}})


def test_context_is_last_main_turn_and_peak_is_max():
    s = po.summarise_session([turn(100), turn(500), turn(200), turn(9999, sidechain=True)], KEYS)
    assert (s["ctx"], s["peak"], s["turns"], s["cache_read"]) == (210, 510, 3, 800)


def test_fragments_share_usage_but_keep_distinct_tool_calls():
    row = json.loads(turn(90, agent=True))
    row['message']['id'] = 'response'
    rows = []
    for tool_id in ('first', 'first', 'second'):
        row['message']['content'][0]['id'] = tool_id
        rows.append(json.dumps(row))
    result = po.summarise_session(rows, KEYS)
    assert (result['turns'], result['cache_read'], result['agents']) == (1, 90, 2)


def test_error_turns_with_no_usage_do_not_reset_context():
    error = json.dumps({"type": "assistant", "message": {"model": "<synthetic>", "content": [],
                        "usage": {"input_tokens": 0, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}}})
    s = po.summarise_session([turn(400_000), error, error], KEYS)
    assert (s["ctx"], s["turns"], s["model"]) == (400_010, 1, "claude-opus-5-5")


def test_role_is_the_most_used_ledger_repo():
    cmd = "python conductor-ledger.py set 4 --repo {} --note x"
    lines = [turn(1, cmd.format("plush-valley")), turn(1, cmd.format("plush-valley")),
             turn(1, cmd.format("demo-app"), agent=True)]
    s = po.summarise_session(lines, KEYS)
    assert (s["role"], s["agents"]) == ("plush-valley", 1)


def test_po_thread_and_worker_roles():
    po_prompt = json.dumps({"type": "user", "message": {"content": "<command-name>/coordinator</command-name>"}})
    assert po.summarise_session([po_prompt,
                                 turn(1, "conductor-ledger.py brief --repo demo-app")], KEYS)["role"] == "po"
    assert po.summarise_session([turn(1, "npm test")], KEYS)["role"] == "worker"


def test_flowstate_classifies_selected_role_not_entry_command():
    prompt = json.dumps({'type': 'user', 'message': {'content': '<command-name>/flowstate</command-name>'}})
    for role, expected in [('Coordinator', 'po'), ('Lead', 'demo-app')]:
        selection = json.dumps({'type': 'assistant', 'message': {'content': [
            {'type': 'text', 'text': 'Flowstate role: ' + role}]}})
        assert po.summarise_session([prompt, selection, turn(1, 'conductor-ledger.py brief --repo demo-app')], KEYS)['role'] == expected


def test_ea_context_is_separate_from_the_project_it_reads():
    marker = json.dumps({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Flowstate role: Executive Assistant"}]}})
    prompt = json.dumps({"type": "user", "message": {"content": "Ask /orchestrator about progress"}})
    sampled = turn(123, "flowstate.py brief --repo demo-app")

    assert po.summarise_session([marker, prompt, sampled], KEYS)["role"] == "ea"


def item(id_, repo, state, started, updated, branch="", note=""):
    return dict(id=id_, repo=repo, state=state, started=started, updated=updated, branch=branch, note=note)


def test_work_rows_counts_landed_stale_and_waiting():
    items = [
        item(1, "demo-app", "landed", "2026-11-19T10:00:00Z", "2026-11-19T14:00:00Z"),
        item(2, "demo-app", "landed", "2026-11-17T10:00:00Z", "2026-11-17T14:00:00Z"),  # outside window
        item(3, "loft-rumble", "running", "2026-11-19T10:00:00Z", "2026-11-19T15:00:00Z"),  # 5 h silent
        item(4, "loft-rumble", "running", "2026-11-19T10:00:00Z", "2026-11-19T19:00:00Z"),
        item(5, "plush-valley", "needs-david", "2026-11-19T10:00:00Z", "2026-11-19T12:00:00Z"),
    ]
    rows = po.work_rows(items, [], KEYS, "demo-app", 24, NOW)
    assert (rows["demo-app"]["landed"], rows["demo-app"]["median_h"]) == (1, 4)
    assert (rows["loft-rumble"]["running"], rows["loft-rumble"]["stale"]) == (2, 1)
    assert (rows["plush-valley"]["waiting"], rows["plush-valley"]["oldest_h"]) == (1, 8)


def queue(key, live, waiting, stale=0):
    """Ledger items for one key: live and stale running items, and needs-david ones."""
    fresh, old = "2026-11-19T19:00:00Z", "2026-11-19T15:00:00Z"  # 1 h and 5 h before NOW
    return ([item(i, key, "running", fresh, fresh) for i in range(live)]
            + [item(100 + i, key, "running", fresh, old) for i in range(stale)]
            + [item(200 + i, key, "needs-david", fresh, fresh) for i in range(waiting)])


def test_idle_boundaries():
    table = [(0, 1, True), (1, 2, True), (1, 1, False), (2, 5, False), (0, 0, False)]
    for live, waiting, idle in table:
        r = po.work_rows(queue("demo-app", live, waiting), [], KEYS, "demo-app", 24, NOW)["demo-app"]
        assert r["idle"] is idle, (live, waiting)


def test_a_stale_running_item_is_not_live():
    r = po.work_rows(queue("loft-rumble", 1, 2, stale=1), [], KEYS, "demo-app", 24, NOW)["loft-rumble"]
    assert (r["running"], r["live"], r["idle"]) == (2, 1, True)


def verdict(branch, result, time, by="reviewer"):
    return dict(by=by, branch=branch, verdict=result, time=time)


def test_a_branch_maps_to_its_ledger_item_and_counts_a_failed_first_review():
    items = [item(1, "loft-rumble", "running", "2026-11-19T10:00:00Z", "2026-11-19T19:00:00Z", branch="synergy-a1")]
    verdicts = [verdict("synergy-a1", "fail", "2026-11-19T15:00:00Z"),
                verdict("synergy-a1", "pass", "2026-11-19T16:00:00Z")]
    r = po.work_rows(items, verdicts, KEYS, "demo-app", 24, NOW)["loft-rumble"]
    assert (r["reviewed"], r["first_pass"], r["fails"]) == (1, 0, 1)


def test_first_review_before_the_window_still_decides_first_pass():
    verdicts = [verdict("valley-sky", "pass", "2026-11-19T15:00:00Z"),
                verdict("valley-old", "fail", "2026-11-17T15:00:00Z"),
                verdict("valley-old", "pass", "2026-11-19T15:00:00Z"),
                verdict("valley-ancient", "pass", "2026-11-16T15:00:00Z")]
    r = po.work_rows([], verdicts, KEYS, "demo-app", 24, NOW)["plush-valley"]
    assert (r["reviewed"], r["first_pass"], r["fails"]) == (2, 1, 0)


def test_only_reviewer_verdicts_with_a_branch_count():
    verdicts = [verdict("fix-view", "pass", "2026-11-19T15:00:00Z"),
                verdict("fix-view", "pass", "2026-11-19T15:00:00Z", by="owner"),
                dict(by="reviewer", verdict="fail", time="2026-11-19T15:00:00Z")]
    r = po.work_rows([], verdicts, KEYS, "demo-app", 24, NOW)["demo-app"]
    assert (r["reviewed"], r["first_pass"], r["fails"]) == (1, 1, 0)


def worker_report_root(tmp_path, monkeypatch):
    monkeypatch.setenv('AGENT_CONDUCTOR_DIR', str(tmp_path))
    monkeypatch.setenv('AGENT_LAND_HOME', str(tmp_path))
    monkeypatch.setattr(po, 'project_dir', lambda root: tmp_path)
    (tmp_path / 'conductor-scopes.json').write_text(json.dumps({'scopes': dict.fromkeys(KEYS, {})}), encoding='utf-8')
    return tmp_path


def worker_report(tmp_path, monkeypatch, capsys, attempts, hours):
    with monkeypatch.context() as clock:
        clock.setattr(po, 'now', lambda: NOW, raising=False)
        clock.setattr(po.time, 'time', lambda: NOW)
        (tmp_path / 'ledger.json').write_text(json.dumps(dict(items=[], attempts=attempts)), encoding='utf-8')
        po.main([str(tmp_path), '--hours', hours])
    return capsys.readouterr().out


def counted_workers():
    worker = dict(stage='worker', kind='build', provider='claude', model='claude-opus-5-5', outcome='failed',
                  closed='2026-11-19T18:00:00Z', expected=dict(scope='demo-app'))
    attempts = {f'flag-{index}': worker for index in range(6)}
    attempts.update({f'codex-{index}': dict(worker, provider='openai', model='gpt-6.2-sol') for index in range(6)})
    attempts['outside-key-list'] = dict(worker, expected=dict(scope='unlisted'))
    attempts['too-old'] = dict(worker, expected=dict(scope='loft-rumble'), closed='2026-11-19T17:59:59Z')
    attempts['valley'] = dict(worker, expected=dict(scope='plush-valley'), kind='design')
    return attempts


def test_workers_section_uses_ledger_scope_window_and_caps_flagged_details(tmp_path, monkeypatch, capsys):
    root = worker_report_root(tmp_path, monkeypatch)
    output = worker_report(root, monkeypatch, capsys, counted_workers(), '2')
    work, heading, workers = output.partition('Workers, last 2 h\n')
    assert (heading, 'Work, last 2 h\n' in work) == ('Workers, last 2 h\n', True), output
    header, *body = workers.splitlines()
    assert header.split() == ['key', 'claude', 'codex', 'gpt%', 'flagged']
    totals = [line.split() for line in body if not line.startswith('  ')]
    assert [(key, int(claude), int(codex), percent.rstrip('%'), int(flagged))
            for key, claude, codex, percent, flagged in totals] == [('demo-app', 6, 6, '50', 6), ('plush-valley', 1, 0, '0', 0)]
    details = [line for line in body if line.startswith('  ')]
    assert (len(details), len(set(details))) == (5, 5)
    assert set(details) <= {f'  flag-{index} worker build claude-opus-5-5' for index in range(6)}


def test_workers_gpt_percent_rounds_excludes_other_and_dashes_without_claude_or_codex(tmp_path, monkeypatch, capsys):
    worker = dict(stage='worker', kind='build', provider='claude', model='claude-sonnet-5-5', outcome='failed',
                  closed='2026-11-19T19:00:00Z', expected=dict(scope='demo-app'))
    attempts = {'c1': worker, 'c2': worker, 'x1': dict(worker, provider='codex', model='gpt-6.2-sol'),
                'o1': dict(worker, provider='gemini', model='gemini-x'),
                'o2': dict(worker, provider='gemini', model='gemini-x', expected=dict(scope='loft-rumble'))}
    output = worker_report(worker_report_root(tmp_path, monkeypatch), monkeypatch, capsys, attempts, '2')
    header, *body = output.partition('Workers, last 2 h\n')[2].splitlines()
    totals = [line.split() for line in body if not line.startswith('  ')]
    assert [(key, claude, codex, percent.rstrip('%')) for key, claude, codex, percent, _ in totals] == [
        ('demo-app', '2', '1', '33'), ('loft-rumble', '0', '0', '-')]


def test_workers_flag_unrouted_claude_build_but_not_sonnet_or_haiku(tmp_path, monkeypatch, capsys):
    root = worker_report_root(tmp_path, monkeypatch)
    worker = dict(stage='worker', kind='build', provider='claude', outcome='failed',
                  closed='2026-11-19T19:00:00Z', expected=dict(scope='demo-app'))
    attempts = {model: dict(worker, model=model) for model in
                ('claude-sonnet-5-5', 'claude-haiku-5-5', 'unknown')}
    output = worker_report(root, monkeypatch, capsys, attempts, '2')
    assert [line for line in output.splitlines() if line.startswith('  ')] == ['  unknown worker build unknown']


def test_workers_section_reports_when_no_closed_workers_count(tmp_path, monkeypatch, capsys):
    root = worker_report_root(tmp_path, monkeypatch)
    attempts = dict(counted_workers(), legacy=dict(outcome='failed', expected=dict(scope=root.name)))
    output = worker_report(root, monkeypatch, capsys, attempts, '1')
    work, heading, workers = output.partition('Workers, last 1 h\n')
    assert (heading, 'Work, last 1 h\n' in work) == ('Workers, last 1 h\n', True), output
    assert workers.rstrip().endswith('no closed worker attempts')


@pytest.fixture()
def runnable_item():
    stamp = "2026-11-19T19:00:00Z"
    return item(12, "demo-app", "queued", stamp, stamp)


def test_ac_1337_u2_1_alarms_sort_work_before_efficiency(runnable_item):
    active = dict(runnable_item, id=13, state="running", owner="lead", updated="2026-11-19T15:00:00Z")
    unowned = dict(runnable_item, id=14, state="running")
    blocked = dict(active, id=15, depends_on=[14])
    ledger = {"items": [active, runnable_item, blocked, unowned]}
    reviews = [verdict("fix-view", "fail", "2026-11-19T15:00:00Z")]
    context = [{"role": "demo-app", "ctx": 160_000}]

    rows = po.build_alarms(ledger, KEYS, "demo-app", context, reviews, 24, NOW)

    assert [(row["kind"], row["item_id"]) for row in rows] == [
        ("idle_ready_work", 12), ("blocked_running", 15), ("unowned_running", 14),
        ("stale_running", 13), ("high_context", None), ("low_first_review_pass", None)]


@pytest.mark.parametrize("state", ["needs-david", "blocked", "delegate"])
def test_ac_1337_u2_4_active_exception_is_scoped(runnable_item, state):
    exception = dict(runnable_item, id=13, state=state, question="Which locale?")
    other = dict(runnable_item, id=14, repo="plush-valley")
    ledger = {"items": [runnable_item, exception, other]}
    if state == "delegate":
        ledger["attempts"] = {"worker": {"outcome": "open", "task": "12", "started": runnable_item["started"],
                                         "expected": {"scope": "demo-app"}}}

    rows = po.build_alarms(ledger, KEYS, "demo-app", [], [], 24, NOW)

    assert [(row["kind"], row["key"]) for row in rows] == [("idle_ready_work", "plush-valley")]


def test_ac_1337_u2_4_queue_waits_for_parent_prerequisite(runnable_item):
    parent = dict(runnable_item, id=13, state="running", kind="epic", owner="lead", depends_on=[14])
    dependency = dict(runnable_item, id=14, state="running", repo="outside", owner="worker")
    ledger = {"items": [dict(runnable_item, parent=13), parent, dependency]}

    assert po.build_alarms(ledger, KEYS, "demo-app", [], [], 24, NOW) == []


def test_ac_1337_u2_4_empty_snapshot_has_no_alarms():
    assert po.build_alarms({"items": []}, KEYS, "demo-app", [], [], 24, NOW) == []


def test_ac_1337_u2_1_repeated_rework_surfaces_when_first_pass_rate_is_healthy():
    records = [verdict("fix-view", "fail", "2026-11-19T15:00:00Z"),
               verdict("fix-view", "fail", "2026-11-19T16:00:00Z"),
               verdict("fix-search", "pass", "2026-11-19T17:00:00Z")]

    rows = po.build_alarms({"items": []}, KEYS, "demo-app", [], records, 24, NOW)

    assert [(row["kind"], row["key"]) for row in rows] == [("repeated_rework", "demo-app")]


@pytest.mark.parametrize("attempt", [
    {"outcome": "open", "delivered": "2026-11-19T19:00:00Z"},
    {"outcome": "open", "started": "2026-11-18T19:00:00Z"},
    {"outcome": "accepted"},
], ids=["delivered", "expired", "closed"])
def test_ac_1337_u2_4_finished_worker_does_not_hide_ready_work(runnable_item, attempt):
    receipt = dict({"task": "12", "started": runnable_item["started"],
                    "expected": {"scope": "demo-app"}}, **attempt)
    ledger = {"items": [runnable_item], "attempts": {"worker": receipt}}

    rows = po.build_alarms(ledger, KEYS, "demo-app", [], [], 24, NOW)

    assert [row["kind"] for row in rows] == ["idle_ready_work"]


def test_ac_1337_u2_1_a_stopped_checkpoint_does_not_hide_ready_work(runnable_item):
    checkpoint = {"state": "pending", "stop_observed": True}
    running = dict(runnable_item, id=13, state="running", owner="lead",
                   checkpoint="build", resume_records={"build": checkpoint})

    rows = po.build_alarms({"items": [runnable_item, running]}, KEYS, "demo-app", [], [], 24, NOW)

    assert [row["kind"] for row in rows] == ["idle_ready_work"]


def test_ac_1337_u2_2_json_cli_has_stable_path_free_alarm(
    tmp_path, monkeypatch, capsys, runnable_item,
):
    root = worker_report_root(tmp_path, monkeypatch)
    row = dict(runnable_item, title=r"C:\Users\Private\title", note="/home/private/note")
    (root / "ledger.json").write_text(json.dumps({"items": [row]}), encoding="utf-8")
    monkeypatch.setattr(po.time, "time", lambda: NOW)

    po.main([str(root), "--json"])

    assert json.loads(capsys.readouterr().out)["alarms"] == [{
        "severity": "urgent", "priority": 1, "kind": "idle_ready_work", "key": "demo-app", "item_id": 12,
        "summary": "Item #12 is ready and the Lead has no recorded work in motion.",
        "next_action": "Confirm the Lead is idle, then start item #12.",
    }]


def test_ac_1337_u2_2_text_cli_leads_with_the_next_action(tmp_path, monkeypatch, capsys, runnable_item):
    root = worker_report_root(tmp_path, monkeypatch)
    (root / "ledger.json").write_text(json.dumps({"items": [runnable_item]}), encoding="utf-8")
    monkeypatch.setattr(po.time, "time", lambda: NOW)

    po.main([str(root)])

    output = capsys.readouterr().out
    assert output.startswith("Lead alarms\ndemo-app | Item #12 is ready")
    assert "Confirm the Lead is idle, then start item #12.\n\nContext," in output
