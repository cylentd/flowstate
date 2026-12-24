import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("conductor-ledger.py")


def _env(tmp_path):
    env = dict(os.environ)
    env.pop("T3CODE_THREAD_ID", None)  # These commands run as the user's own terminal.
    env["AGENT_CONDUCTOR_DIR"] = str(tmp_path)
    home = tmp_path / "home"  # #1499: a test that writes this folder runs with its own user config
    if home.is_dir():
        env["HOME"] = env["USERPROFILE"] = str(home)

    return env


LOOKS = "https://host.example\x2ets.net/looks/"


def _config(tmp_path, data):
    (tmp_path / "home" / ".flowstate").mkdir(parents=True, exist_ok=True)
    (tmp_path / "home" / ".flowstate" / "config.json").write_text(json.dumps(data), encoding="utf-8")


def _run(tmp_path, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=_env(tmp_path),
    )


def _ok(tmp_path, *args):
    r = _run(tmp_path, *args)
    assert r.returncode == 0, r.stderr

    return r.stdout


def _add(tmp_path, repo, title, *extra):
    return int(_ok(tmp_path, "add", "--repo", repo, "--title", title, *extra).strip())


def _items(tmp_path):
    return json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))["items"]


def _seed(tmp_path, rows):
    """Write many items straight into the store; one process per add is slow on Windows."""
    items = []
    for n, (repo, title, state) in enumerate(rows, start=1):
        stamp = f"2026-10-07T00:00:{n % 60:02d}Z"
        items.append({
            "id": n, "repo": repo, "title": title, "state": state, "owner": "",
            "branch": "", "started": stamp, "updated": stamp, "note": "", "from": "",
            "pair": "",
        })
    (tmp_path / "ledger.json").write_text(
        json.dumps({"items": items, "conductors": {}}), encoding="utf-8"
    )


def _ids(text):
    return [int(m) for m in re.findall(r"#(\d+)", text)]


def test_add_prints_sequential_ids_and_defaults_to_queued(tmp_path):
    assert _add(tmp_path, "worker-app", "first") == 1
    assert _add(tmp_path, "worker-app", "second") == 2
    item = _items(tmp_path)[0]
    assert item["id"] == 1
    assert item["repo"] == "worker-app"
    assert item["title"] == "first"
    assert item["state"] == "queued"
    assert item["owner"] == ""
    assert item["branch"] == ""
    assert item["note"] == ""
    assert item["from"] == ""
    assert item["pair"] == ""


def test_add_stores_every_flag_and_utc_timestamps(tmp_path):
    new = _add(
        tmp_path, "sample-api", "field", "--state", "running", "--owner", "bash:42",
        "--branch", "field-x", "--from", "worker-app", "--pair", "7",
    )
    item = _items(tmp_path)[0]
    assert new == 1
    assert item["state"] == "running"
    assert item["owner"] == "bash:42"
    assert item["branch"] == "field-x"
    assert item["from"] == "worker-app"
    assert item["pair"] == 7
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|\+00:00)", item["started"])
    assert item["updated"] == item["started"]


def test_add_with_invalid_state_exits_2_and_writes_nothing(tmp_path):
    r = _run(tmp_path, "add", "--repo", "r", "--title", "t", "--state", "bogus")
    assert r.returncode == 2
    assert "bogus" in r.stderr
    assert not (tmp_path / "ledger.json").exists()


def test_add_without_title_exits_2(tmp_path):
    assert _run(tmp_path, "add", "--repo", "r").returncode == 2


def test_default_store_is_dot_agent_conductor_under_home(tmp_path):
    env = _env(tmp_path)
    del env["AGENT_CONDUCTOR_DIR"]
    env.pop("T3CODE_THREAD_ID", None)  # Exercise the home default as a standalone CLI caller.
    env["HOME"] = str(tmp_path)
    env["USERPROFILE"] = str(tmp_path)
    r = subprocess.run(
        [sys.executable, str(SCRIPT), "add", "--repo", "r", "--title", "t"],
        capture_output=True, text=True, env=env, cwd=tmp_path,
    )
    assert r.returncode == 0, r.stderr
    assert (tmp_path / ".agent-conductor" / "ledger.json").exists()


def test_set_changes_given_fields_and_keeps_the_rest(tmp_path):
    _add(tmp_path, "r", "t", "--owner", "agent-a")
    before = _items(tmp_path)[0]
    _ok(tmp_path, "set", "1", "--state", "blocked", "--note", "waiting on CI",
        "--branch", "b1", "--pair", "9")
    after = _items(tmp_path)[0]
    assert after["state"] == "blocked"
    assert after["note"] == "waiting on CI"
    assert after["branch"] == "b1"
    assert after["pair"] == 9
    assert after["owner"] == "agent-a"
    assert after["started"] == before["started"]
    assert after["updated"] >= before["updated"]


def test_set_owner(tmp_path):
    _add(tmp_path, "r", "t")
    _ok(tmp_path, "set", "1", "--owner", "job:nightly")
    assert _items(tmp_path)[0]["owner"] == "job:nightly"


def test_set_unknown_id_exits_2_with_one_line_error(tmp_path):
    _add(tmp_path, "r", "t")
    r = _run(tmp_path, "set", "99", "--state", "landed")
    assert r.returncode == 2
    assert len(r.stderr.strip().splitlines()) == 1
    assert "99" in r.stderr


def test_set_invalid_state_exits_2_and_leaves_item_unchanged(tmp_path):
    _add(tmp_path, "r", "t")
    r = _run(tmp_path, "set", "1", "--state", "finished")
    assert r.returncode == 2
    assert "finished" in r.stderr
    assert _items(tmp_path)[0]["state"] == "queued"


def test_set_with_nothing_to_change_exits_2(tmp_path):
    _add(tmp_path, "r", "t")
    assert _run(tmp_path, "set", "1").returncode == 2


@pytest.mark.parametrize("state", ["queued", "running", "blocked", "needs-david", "landed", "dropped"])
def test_every_state_is_accepted(tmp_path, state):
    _add(tmp_path, "r", "t")
    _ok(tmp_path, "set", "1", "--state", state)
    assert _items(tmp_path)[0]["state"] == state


def test_list_on_empty_ledger_prints_nothing_and_exits_0(tmp_path):
    assert _ok(tmp_path, "list") == ""


def test_list_json_on_empty_ledger_is_an_empty_array(tmp_path):
    assert json.loads(_ok(tmp_path, "list", "--json")) == []


def test_list_shows_every_item_with_id_state_repo_title(tmp_path):
    _add(tmp_path, "alpha", "do alpha")
    _add(tmp_path, "beta", "do beta", "--state", "running")
    lines = _ok(tmp_path, "list").strip().splitlines()
    assert len(lines) == 2
    assert "#1" in lines[0] and "queued" in lines[0] and "alpha" in lines[0] and "do alpha" in lines[0]
    assert "#2" in lines[1] and "running" in lines[1] and "beta" in lines[1]


def test_list_open_hides_landed_and_dropped(tmp_path):
    for state in ["queued", "landed", "dropped", "blocked"]:
        _add(tmp_path, "r", state, "--state", state)
    assert _ids(_ok(tmp_path, "list", "--open")) == [1, 4]


def test_list_repo_filters_by_repo(tmp_path):
    _add(tmp_path, "alpha", "a")
    _add(tmp_path, "beta", "b")
    _add(tmp_path, "alpha", "c")
    assert _ids(_ok(tmp_path, "list", "--repo", "alpha")) == [1, 3]


def test_list_clips_long_notes_and_points_to_full_json(tmp_path):
    note = "x" * 180 + "\nlast line"
    item = _add(tmp_path, "alpha", "finished", "--state", "landed", "--note", note)

    lines = _ok(tmp_path, "list", "--repo", "alpha").splitlines()

    assert lines == [f"#{item} [landed] alpha: finished - " + "x" * 157 + "...",
                     "For full notes, run: list --repo alpha --json"]
    assert json.loads(_ok(tmp_path, "list", "--repo", "alpha", "--json"))[0]["note"] == note


def test_list_json_returns_all_fields(tmp_path):
    _add(tmp_path, "r", "t", "--from", "other")
    data = json.loads(_ok(tmp_path, "list", "--json"))
    assert len(data) == 1
    assert set(data[0]) >= {
        "id", "repo", "title", "state", "owner", "branch", "started", "updated",
        "note", "from", "pair",
    }
    assert data[0]["from"] == "other"


def test_list_json_pair_landed_is_true_once_the_paired_item_landed(tmp_path):
    _add(tmp_path, "sample-api", "producer")
    _add(tmp_path, "worker-app", "consumer", "--pair", "1")
    before = {i["id"]: i for i in json.loads(_ok(tmp_path, "list", "--json"))}
    assert before[2]["pair_landed"] is False
    _ok(tmp_path, "set", "1", "--state", "landed")
    after = {i["id"]: i for i in json.loads(_ok(tmp_path, "list", "--json"))}
    assert after[2]["pair_landed"] is True


def test_list_json_pair_landed_is_false_when_paired_id_does_not_exist(tmp_path):
    _add(tmp_path, "r", "t", "--pair", "55")
    assert json.loads(_ok(tmp_path, "list", "--json"))[0]["pair_landed"] is False


def test_list_json_pair_landed_is_absent_without_a_pair(tmp_path):
    _add(tmp_path, "r", "t")
    assert "pair_landed" not in json.loads(_ok(tmp_path, "list", "--json"))[0]


def test_list_json_does_not_write_pair_landed_into_the_store(tmp_path):
    _add(tmp_path, "r", "t", "--pair", "1")
    _ok(tmp_path, "list", "--json")
    assert "pair_landed" not in _items(tmp_path)[0]


def test_brief_orders_requests_then_needs_owner_running_blocked_queued_landed(tmp_path):
    _add(tmp_path, "me", "queued one", "--state", "queued")  # 1
    _add(tmp_path, "me", "landed one", "--state", "landed")  # 2
    _add(tmp_path, "me", "blocked one", "--state", "blocked")  # 3
    _add(tmp_path, "me", "running one", "--state", "running")  # 4
    _add(tmp_path, "me", "asks owner", "--state", "needs-david")  # 5
    _add(tmp_path, "me", "request from other", "--from", "other")  # 6
    out = _ok(tmp_path, "brief", "--repo", "me")
    assert _ids(out) == [6, 5, 4, 3, 1, 2]


def test_brief_marks_requests_from_other_repos(tmp_path):
    _add(tmp_path, "me", "needs a field", "--from", "other")
    out = _ok(tmp_path, "brief", "--repo", "me")
    assert "other" in out.splitlines()[0]


def test_brief_shows_items_other_repos_do_for_me_as_waiting_on(tmp_path):
    _add(tmp_path, "producer", "ship the field", "--from", "me", "--state", "running")  # 1
    _add(tmp_path, "me", "own work", "--state", "queued")  # 2
    out = _ok(tmp_path, "brief", "--repo", "me")
    waiting = [ln for ln in out.splitlines() if "#1" in ln]
    assert len(waiting) == 1
    assert "waiting on producer" in waiting[0]
    assert _ids(out) == [2, 1]


def test_brief_repo_hides_other_repos_unrelated_items(tmp_path):
    _add(tmp_path, "me", "mine")
    _add(tmp_path, "elsewhere", "theirs")
    _add(tmp_path, "elsewhere", "theirs, asked by someone else", "--from", "third")
    assert _ids(_ok(tmp_path, "brief", "--repo", "me")) == [1]


def test_brief_hides_dropped_items(tmp_path):
    _add(tmp_path, "me", "gone", "--state", "dropped")
    _add(tmp_path, "me", "kept")
    assert _ids(_ok(tmp_path, "brief", "--repo", "me")) == [2]


def test_brief_shows_only_the_last_five_landed(tmp_path):
    _seed(tmp_path, [("me", f"done {n}", "landed") for n in range(7)])
    assert _ids(_ok(tmp_path, "brief", "--repo", "me")) == [3, 4, 5, 6, 7]


def test_brief_lists_landed_after_open_items(tmp_path):
    _add(tmp_path, "me", "landed", "--state", "landed")
    _add(tmp_path, "me", "queued")
    out = _ok(tmp_path, "brief", "--repo", "me")
    assert _ids(out) == [2, 1]


def test_brief_is_capped_at_25_lines(tmp_path):
    _seed(tmp_path, [("me", f"queued {n}", "queued") for n in range(40)])
    lines = _ok(tmp_path, "brief", "--repo", "me").splitlines()
    assert len(lines) == 25


def test_brief_cap_keeps_the_highest_priority_items(tmp_path):
    _seed(tmp_path, [("me", f"queued {n}", "queued") for n in range(30)])
    new = _add(tmp_path, "me", "urgent", "--state", "needs-david")
    lines = _ok(tmp_path, "brief", "--repo", "me").splitlines()
    assert f"#{new}" in lines[0]
    assert len(lines) == 25


def test_brief_cap_says_how_many_items_were_cut(tmp_path):
    _seed(tmp_path, [("me", f"queued {n}", "queued") for n in range(40)])
    last = _ok(tmp_path, "brief", "--repo", "me").splitlines()[-1]
    assert re.search(r"\b16 more\b", last)


def test_brief_under_the_cap_prints_every_line_and_no_more_line(tmp_path):
    _seed(tmp_path, [("me", f"queued {n}", "queued") for n in range(5)])
    lines = _ok(tmp_path, "brief", "--repo", "me").splitlines()
    assert len(lines) == 5
    assert "more" not in lines[-1]


def test_brief_without_repo_groups_by_repo_with_a_header_each(tmp_path):
    _add(tmp_path, "beta", "b1")  # 1
    _add(tmp_path, "alpha", "a1")  # 2
    _add(tmp_path, "beta", "b2", "--state", "running")  # 3
    lines = _ok(tmp_path, "brief").splitlines()
    alpha = next(i for i, ln in enumerate(lines) if ln.startswith("alpha"))
    beta = next(i for i, ln in enumerate(lines) if ln.startswith("beta"))
    assert alpha < beta
    assert _ids("\n".join(lines[alpha:beta])) == [2]
    assert _ids("\n".join(lines[beta:])) == [3, 1]


def test_brief_without_repo_is_also_capped_at_25_lines(tmp_path):
    rows = [(repo, f"{repo}{n}", "queued") for n in range(20) for repo in ("alpha", "beta")]
    _seed(tmp_path, rows)
    assert len(_ok(tmp_path, "brief").splitlines()) == 25


def test_brief_on_empty_ledger_says_so_and_exits_0(tmp_path):
    out = _ok(tmp_path, "brief", "--repo", "me")
    assert len(out.strip().splitlines()) == 1
    assert "me" in out


def test_hello_records_the_session_and_who_lists_it(tmp_path):
    _ok(tmp_path, "hello", "--repo", "worker-app", "--session", "tw-conductor")
    data = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))
    entry = data["conductors"]["worker-app"]
    assert entry["session"] == "tw-conductor"
    assert re.match(r"\d{4}-\d\d-\d\dT", entry["seen"])
    out = _ok(tmp_path, "who")
    assert "worker-app" in out and "tw-conductor" in out


def test_hello_again_replaces_the_session_for_that_repo(tmp_path):
    _ok(tmp_path, "hello", "--repo", "r", "--session", "old")
    _ok(tmp_path, "hello", "--repo", "r", "--session", "new")
    out = _ok(tmp_path, "who")
    assert len(out.strip().splitlines()) == 1
    assert "new" in out and "old" not in out


def test_hello_keeps_items(tmp_path):
    _add(tmp_path, "r", "t")
    _ok(tmp_path, "hello", "--repo", "r", "--session", "s")
    assert len(_items(tmp_path)) == 1


def test_who_lists_every_repo_sorted(tmp_path):
    _ok(tmp_path, "hello", "--repo", "zeta", "--session", "z1")
    _ok(tmp_path, "hello", "--repo", "alpha", "--session", "a1")
    lines = _ok(tmp_path, "who").strip().splitlines()
    assert [ln.split()[0] for ln in lines] == ["alpha", "zeta"]


def test_hello_path_is_stored_and_shown_by_who(tmp_path):
    _ok(tmp_path, "hello", "--repo", "rumble", "--session", "s1", "--path", "C:/r/demo-app")
    entry = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))["conductors"]["rumble"]
    assert entry["path"] == "C:/r/demo-app"
    line = _ok(tmp_path, "who").strip()
    assert line.split()[:2] == ["rumble", "s1"]
    assert line.split()[3] == "C:/r/demo-app"
    assert json.loads(_ok(tmp_path, "who", "--json"))[0]["path"] == "C:/r/demo-app"


def test_hello_without_path_keeps_entry_and_who_output_unchanged(tmp_path):
    _ok(tmp_path, "hello", "--repo", "r", "--session", "s")
    entry = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))["conductors"]["r"]
    assert sorted(entry) == ["seen", "session"]
    assert len(_ok(tmp_path, "who").split()) == 3
    assert "path" not in json.loads(_ok(tmp_path, "who", "--json"))[0]


def test_hello_again_without_path_drops_the_old_path(tmp_path):
    _ok(tmp_path, "hello", "--repo", "r", "--session", "s", "--path", "/p")
    _ok(tmp_path, "hello", "--repo", "r", "--session", "s")
    assert "/p" not in _ok(tmp_path, "who")


def test_a_scope_key_works_as_repo_for_items(tmp_path):
    _ok(tmp_path, "hello", "--repo", "loft-rumble", "--session", "s", "--path", "/p")
    item = _add(tmp_path, "loft-rumble", "prototype fix")
    _add(tmp_path, "demo-app", "request", "--from", "loft-rumble")
    assert [i["repo"] for i in _items(tmp_path)] == ["loft-rumble", "demo-app"]
    assert _ids(_ok(tmp_path, "list", "--repo", "loft-rumble")) == [item]
    assert "waiting on demo-app" in _ok(tmp_path, "brief", "--repo", "loft-rumble")


def test_who_on_empty_ledger_prints_nothing_and_exits_0(tmp_path):
    assert _ok(tmp_path, "who") == ""


def test_hello_requires_repo_and_session(tmp_path):
    assert _run(tmp_path, "hello", "--repo", "r").returncode == 2
    assert _run(tmp_path, "hello", "--session", "s").returncode == 2


def test_no_command_exits_2(tmp_path):
    assert _run(tmp_path).returncode == 2


def test_unknown_command_exits_2(tmp_path):
    assert _run(tmp_path, "frobnicate").returncode == 2


def test_non_ascii_title_round_trips(tmp_path):
    _add(tmp_path, "r", "caf\u00e9 \u2014 plan")
    assert "caf\u00e9 \u2014 plan" in _ok(tmp_path, "list")


def test_corrupt_ledger_exits_1_with_one_line_error(tmp_path):
    (tmp_path / "ledger.json").write_text("{not json", encoding="utf-8")
    r = _run(tmp_path, "list")
    assert r.returncode == 1
    assert len(r.stderr.strip().splitlines()) == 1


def test_concurrent_adds_from_two_processes_both_land(tmp_path):
    procs = [
        subprocess.Popen(
            [sys.executable, str(SCRIPT), "add", "--repo", f"repo{n}", "--title", f"t{n}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(tmp_path),
        )
        for n in range(2)
    ]
    results = [p.communicate() for p in procs]
    assert [p.returncode for p in procs] == [0, 0], results
    items = _items(tmp_path)
    assert sorted(i["title"] for i in items) == ["t0", "t1"]
    assert sorted(i["id"] for i in items) == [1, 2]


def test_many_concurrent_adds_get_unique_ids_and_all_land(tmp_path):
    count = 8
    procs = [
        subprocess.Popen(
            [sys.executable, str(SCRIPT), "add", "--repo", "r", "--title", f"t{n}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(tmp_path),
        )
        for n in range(count)
    ]
    outs = [p.communicate() for p in procs]
    assert [p.returncode for p in procs] == [0] * count, outs
    printed = sorted(int(o[0]) for o in outs)
    assert printed == list(range(1, count + 1))
    assert len(_items(tmp_path)) == count


def test_concurrent_add_and_hello_do_not_lose_either_write(tmp_path):
    procs = [
        subprocess.Popen(
            [sys.executable, str(SCRIPT), *args],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(tmp_path),
        )
        for args in (
            ["add", "--repo", "r", "--title", "t"],
            ["hello", "--repo", "r", "--session", "s"],
        )
    ]
    for p in procs:
        p.communicate()
    data = json.loads((tmp_path / "ledger.json").read_text(encoding="utf-8"))
    assert len(data["items"]) == 1
    assert data["conductors"]["r"]["session"] == "s"


def test_stale_lock_file_is_reaped(tmp_path):
    lock = tmp_path / "ledger.json.lock"
    lock.write_text("", encoding="utf-8")
    old = time.time() - 3600
    os.utime(lock, (old, old))
    assert _add(tmp_path, "r", "t") == 1
    assert not lock.exists()


def test_lock_is_released_after_every_command(tmp_path):
    _add(tmp_path, "r", "t")
    _ok(tmp_path, "set", "1", "--note", "n")
    _ok(tmp_path, "hello", "--repo", "r", "--session", "s")
    assert not (tmp_path / "ledger.json.lock").exists()


def test_lock_is_released_when_set_fails(tmp_path):
    _run(tmp_path, "set", "5", "--state", "landed")
    assert not (tmp_path / "ledger.json.lock").exists()


def test_write_leaves_no_temp_files_behind(tmp_path):
    _add(tmp_path, "r", "t")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ledger.json"]


def _module(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("conductor_ledger_under_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    return mod


def _age(path, seconds):
    old = time.time() - seconds
    os.utime(path, (old, old))


def test_release_does_not_delete_a_lock_another_process_now_owns(tmp_path, monkeypatch):
    mod = _module(monkeypatch, tmp_path)
    lock = tmp_path / "ledger.json.lock"
    with mod.locked():
        lock.write_text("someone-else", encoding="utf-8")
    assert lock.read_text(encoding="utf-8") == "someone-else"


def _refuse_open(monkeypatch, mod, error, times):
    """Make the lock's os.open raise `error` for its first `times` calls, as Windows does mid-delete."""
    real_open = os.open
    calls = []

    def fake_open(*args, **kwargs):
        calls.append(args)
        if len(calls) <= times:
            raise error
        return real_open(*args, **kwargs)

    monkeypatch.setattr(mod.os, "open", fake_open)
    return calls


def test_lock_is_retried_when_windows_refuses_the_open_mid_delete(tmp_path, monkeypatch):
    mod = _module(monkeypatch, tmp_path)
    calls = _refuse_open(monkeypatch, mod, PermissionError(13, "Permission denied"), times=1)
    with mod.locked():
        pass
    assert len(calls) == 2
    assert not (tmp_path / "ledger.json.lock").exists()


def test_lock_is_retried_when_the_lock_cannot_be_read_mid_delete(tmp_path, monkeypatch):
    mod = _module(monkeypatch, tmp_path)
    lock = tmp_path / "ledger.json.lock"
    _refuse_open(monkeypatch, mod, FileExistsError(17, "File exists"), times=1)
    real_stat = Path.stat
    refused = []

    def fake_stat(self, *args, **kwargs):
        if self == lock and not refused:
            refused.append(self)
            raise PermissionError(13, "Permission denied")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake_stat)
    with mod.locked():
        pass
    assert refused == [lock]
    assert not lock.exists()


def test_a_lock_that_stays_refused_fails_with_the_locked_error(tmp_path, monkeypatch):
    mod = _module(monkeypatch, tmp_path)
    monkeypatch.setattr(mod, "LOCK_WAIT", 0)
    _refuse_open(monkeypatch, mod, PermissionError(13, "Permission denied"), times=10 ** 6)
    with pytest.raises(mod.Fail, match="ledger is locked"):
        with mod.locked():
            pass


def test_reap_leaves_a_fresh_lock_that_replaced_the_stale_one(tmp_path, monkeypatch):
    mod = _module(monkeypatch, tmp_path)
    lock = tmp_path / "ledger.json.lock"
    lock.write_text("fresh-owner", encoding="utf-8")
    assert mod.reap_stale(lock, "old-owner") is False
    assert lock.read_text(encoding="utf-8") == "fresh-owner"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ledger.json.lock"]


def test_reap_removes_the_stale_lock_it_saw(tmp_path, monkeypatch):
    mod = _module(monkeypatch, tmp_path)
    lock = tmp_path / "ledger.json.lock"
    lock.write_text("old-owner", encoding="utf-8")
    _age(lock, 3600)
    assert mod.reap_stale(lock, "old-owner") is True
    assert sorted(p.name for p in tmp_path.iterdir()) == []


def test_reapers_racing_on_a_stale_lock_lose_no_writes(tmp_path):
    lock = tmp_path / "ledger.json.lock"
    lock.write_text("dead-owner", encoding="utf-8")
    _age(lock, 3600)
    count = 8
    procs = [
        subprocess.Popen(
            [sys.executable, str(SCRIPT), "add", "--repo", "r", "--title", f"t{n}"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(tmp_path),
        )
        for n in range(count)
    ]
    outs = [p.communicate() for p in procs]
    assert [p.returncode for p in procs] == [0] * count, outs
    assert sorted(int(o[0]) for o in outs) == list(range(1, count + 1))
    assert sorted(i["id"] for i in _items(tmp_path)) == list(range(1, count + 1))
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ledger.json"]


def _hello_at(tmp_path, repo, seen):
    data = {"items": [], "conductors": {repo: {"session": "s", "seen": seen}}}
    (tmp_path / "ledger.json").write_text(json.dumps(data), encoding="utf-8")


def _hours_ago(hours):
    from datetime import datetime, timedelta, timezone

    when = datetime.now(timezone.utc) - timedelta(hours=hours)

    return when.isoformat(timespec="seconds").replace("+00:00", "Z")


def test_who_marks_a_conductor_unseen_for_over_24h_as_stale(tmp_path):
    _hello_at(tmp_path, "old-repo", _hours_ago(25))
    out = _ok(tmp_path, "who", "--all")
    assert "old-repo" in out and "stale" in out


def test_who_does_not_mark_a_recent_conductor_stale(tmp_path):
    _hello_at(tmp_path, "new-repo", _hours_ago(23))
    out = _ok(tmp_path, "who")
    assert "new-repo" in out and "stale" not in out


def test_who_json_has_a_stale_field_and_keeps_the_stale_entry(tmp_path):
    _hello_at(tmp_path, "old-repo", _hours_ago(48))
    rows = json.loads(_ok(tmp_path, "who", "--json", "--all"))
    assert len(rows) == 1
    assert rows[0]["repo"] == "old-repo"
    assert rows[0]["stale"] is True
    _ok(tmp_path, "hello", "--repo", "fresh", "--session", "s2")
    by_repo = {r["repo"]: r for r in json.loads(_ok(tmp_path, "who", "--json", "--all"))}
    assert by_repo["fresh"]["stale"] is False
    assert by_repo["old-repo"]["stale"] is True


def test_who_hides_stale_registrations_in_text_and_json(tmp_path):
    _hello_at(tmp_path, "old-repo", _hours_ago(48))
    _ok(tmp_path, "hello", "--repo", "fresh", "--session", "s2")

    text = _ok(tmp_path, "who").splitlines()
    rows = json.loads(_ok(tmp_path, "who", "--json"))

    assert [line.split()[0] for line in text] == ["fresh"]
    assert [(row["repo"], row["stale"]) for row in rows] == [("fresh", False)]


def test_save_that_cannot_replace_exits_1_with_one_line_error(tmp_path, monkeypatch, capsys):
    mod = _module(monkeypatch, tmp_path)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)

    def denied(src, dst):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(mod.os, "replace", denied)
    assert mod.main(["add", "--repo", "r", "--title", "t"]) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err
    assert sorted(p.name for p in tmp_path.iterdir()) == []


def test_load_retries_a_sharing_violation_then_succeeds(tmp_path, monkeypatch):
    mod = _module(monkeypatch, tmp_path)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    (tmp_path / "ledger.json").write_text('{"items": [], "conductors": {}}', encoding="utf-8")
    real = mod.Path.read_text
    calls = {"n": 0}

    def flaky(self, *a, **kw):
        calls["n"] += 1
        if calls["n"] < 4:
            raise PermissionError(13, "sharing violation")

        return real(self, *a, **kw)

    monkeypatch.setattr(mod.Path, "read_text", flaky)
    assert mod.load() == {"items": [], "conductors": {}}
    assert calls["n"] == 4


def test_load_that_stays_locked_exits_1_with_one_line_error(tmp_path, monkeypatch, capsys):
    mod = _module(monkeypatch, tmp_path)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)

    def denied(self, *a, **kw):
        raise PermissionError(13, "sharing violation")

    monkeypatch.setattr(mod.Path, "read_text", denied)
    assert mod.main(["list"]) == 1
    err = capsys.readouterr().err
    assert len(err.strip().splitlines()) == 1
    assert "Traceback" not in err


# --- questions: one question lives once in the ledger; a repeated answer changes nothing ---


def _ask(tmp_path, item_id, question):
    _ok(tmp_path, "ask", str(item_id), "--question", question)


def _answer(tmp_path, item_id, text, via="terminal"):
    return _run(tmp_path, "answer", str(item_id), "--text", text, "--via", via)


def test_ask_sets_needs_owner_and_stores_the_question(tmp_path):
    _add(tmp_path, "r", "t", "--state", "running")
    _ask(tmp_path, 1, "ship it?")
    item = _items(tmp_path)[0]
    assert item["state"] == "needs-david"
    assert item["question"] == "ship it?"
    assert item["answer"] == ""


def test_answer_round_trip_stores_answer_via_time_and_requeues(tmp_path):
    _add(tmp_path, "r", "t")
    _ask(tmp_path, 1, "ship it?")
    r = _answer(tmp_path, 1, "yes", "discord")
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == "answered"
    item = _items(tmp_path)[0]
    assert item["answer"] == "yes"
    assert item["answered_via"] == "discord"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|\+00:00)", item["answered_at"])
    assert item["state"] == "queued"
    assert item["question"] == "ship it?"


def test_second_answer_exits_3_names_the_first_and_changes_nothing(tmp_path):
    _add(tmp_path, "r", "t")
    _ask(tmp_path, 1, "ship it?")
    _answer(tmp_path, 1, "yes", "discord")
    first = _items(tmp_path)[0]
    r = _answer(tmp_path, 1, "yes", "terminal")
    assert r.returncode == 3
    assert r.stdout.strip() == f"already answered via discord at {first['answered_at']}: yes"
    assert _items(tmp_path)[0] == first


def _answer_at_once(tmp_path, *answers):
    _add(tmp_path, "r", "t")
    _ask(tmp_path, 1, "ship it?")
    procs = [
        subprocess.Popen(
            [sys.executable, str(SCRIPT), "answer", "1", "--text", text, "--via", via],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=_env(tmp_path),
        )
        for text, via in answers
    ]
    outs = [p.communicate() for p in procs]
    return [p.returncode for p in procs], outs


def test_two_processes_giving_different_answers_at_once_keep_both(tmp_path):
    answers = (("from terminal", "terminal"), ("from discord", "discord"))
    codes, outs = _answer_at_once(tmp_path, *answers)
    assert codes == [0, 0], outs
    item = _items(tmp_path)[0]
    [earlier] = item["earlier_answers"]
    stored = [(row["answer"], row["answered_via"]) for row in (item, earlier)]
    assert sorted(stored) == sorted(answers)


def test_two_processes_answering_at_once_exactly_one_wins(tmp_path):
    codes, outs = _answer_at_once(tmp_path, ("yes", "terminal"), ("yes", "discord"))
    assert sorted(codes) == [0, 3], outs
    winner = codes.index(0)
    item = _items(tmp_path)[0]
    assert item["answer"] == "yes"
    assert item["answered_via"] == ("terminal", "discord")[winner]
    assert "earlier_answers" not in item
    loser_out = outs[1 - winner][0].strip()
    assert loser_out.startswith(f"already answered via {item['answered_via']} at ")
    assert loser_out.endswith(f": {item['answer']}")


def test_ask_after_an_answer_reopens_and_clears_the_old_answer(tmp_path):
    _add(tmp_path, "r", "t")
    _ask(tmp_path, 1, "first?")
    _answer(tmp_path, 1, "yes")
    _ask(tmp_path, 1, "second?")
    item = _items(tmp_path)[0]
    assert item["state"] == "needs-david"
    assert item["question"] == "second?"
    assert item["answer"] == ""
    assert item["answered_via"] == ""
    assert item["answered_at"] == ""
    assert _answer(tmp_path, 1, "ok", "discord").returncode == 0
    assert _items(tmp_path)[0]["answer"] == "ok"


def test_questions_lists_only_open_questions_one_line_each(tmp_path):
    _add(tmp_path, "alpha", "a")  # 1 open
    _add(tmp_path, "beta", "b")  # 2 open
    _add(tmp_path, "alpha", "c")  # 3 answered
    _add(tmp_path, "alpha", "d", "--state", "needs-david")  # 4 no question
    _add(tmp_path, "alpha", "e")  # 5 no question
    _ask(tmp_path, 1, "which color?")
    _ask(tmp_path, 2, "which size?")
    _ask(tmp_path, 3, "done?")
    _answer(tmp_path, 3, "yes")
    _config(tmp_path, {"link_url": LOOKS})
    out = _ok(tmp_path, "questions")
    assert out.splitlines() == [f"1 alpha \u00b7 which color? \u00b7 {LOOKS}#1",
                                f"2 beta \u00b7 which size? \u00b7 {LOOKS}#2"]


def test_questions_repo_filter(tmp_path):
    _add(tmp_path, "alpha", "a")
    _add(tmp_path, "beta", "b")
    _ask(tmp_path, 1, "q1")
    _ask(tmp_path, 2, "q2")
    _config(tmp_path, {"looks_url": LOOKS})
    assert _ok(tmp_path, "questions", "--repo", "beta").splitlines() == [f"2 beta \u00b7 q2 \u00b7 {LOOKS}#2"]


def test_questions_json_returns_the_open_items(tmp_path):
    _add(tmp_path, "alpha", "a")
    _add(tmp_path, "alpha", "b")
    _ask(tmp_path, 2, "q?")
    _config(tmp_path, {"link_url": LOOKS})
    rows = json.loads(_ok(tmp_path, "questions", "--json"))
    assert [(r["id"], r["question"], r["link"]) for r in rows] == [(2, "q?", f"{LOOKS}#2")]


@pytest.mark.parametrize("flags", [[], ["--json"]], ids=["text", "json"])
def test_questions_refuses_and_names_the_fix_when_no_looks_url_is_set(tmp_path, flags):
    _add(tmp_path, "alpha", "a")
    _ask(tmp_path, 1, "q?")
    _config(tmp_path, {})
    r = _run(tmp_path, "questions", *flags)
    assert r.returncode != 0 and r.stdout == ""
    assert "link_url" in r.stderr and "~/.flowstate/config.json" in r.stderr and "#1" in r.stderr


def test_questions_with_nothing_open_prints_nothing(tmp_path):
    _add(tmp_path, "r", "t")
    assert _ok(tmp_path, "questions") == ""
    assert json.loads(_ok(tmp_path, "questions", "--json")) == []


def test_brief_shows_the_question_on_a_needs_owner_line(tmp_path):
    _add(tmp_path, "me", "pick a palette")
    _ask(tmp_path, 1, "warm or cool?")
    line = _ok(tmp_path, "brief", "--repo", "me").splitlines()[0]
    assert "#1" in line and "needs-david" in line and "warm or cool?" in line


def test_brief_drops_the_question_once_answered(tmp_path):
    _add(tmp_path, "me", "pick a palette")
    _ask(tmp_path, 1, "warm or cool?")
    _answer(tmp_path, 1, "warm")
    assert "warm or cool?" not in _ok(tmp_path, "brief", "--repo", "me")


def test_brief_needs_owner_without_a_question_is_unchanged(tmp_path):
    _add(tmp_path, "me", "plain", "--state", "needs-david")
    assert _ok(tmp_path, "brief", "--repo", "me").strip() == "#1 [needs-david] plain"


def test_old_ledger_without_question_fields_still_loads_and_works(tmp_path):
    _seed(tmp_path, [("me", "old item", "needs-david"), ("me", "other", "queued")])
    assert "old item" in _ok(tmp_path, "list")
    assert "old item" in _ok(tmp_path, "brief", "--repo", "me")
    assert _ok(tmp_path, "questions") == ""
    _ask(tmp_path, 1, "now with a question")
    assert _answer(tmp_path, 1, "fine").returncode == 0
    assert _items(tmp_path)[0]["answer"] == "fine"


def test_ask_unknown_id_exits_2(tmp_path):
    _add(tmp_path, "r", "t")
    r = _run(tmp_path, "ask", "99", "--question", "q")
    assert r.returncode == 2
    assert "99" in r.stderr
    assert len(r.stderr.strip().splitlines()) == 1


def test_answer_unknown_id_exits_2(tmp_path):
    _add(tmp_path, "r", "t")
    r = _answer(tmp_path, 99, "yes")
    assert r.returncode == 2
    assert "99" in r.stderr


def test_answer_with_no_open_question_exits_2_and_changes_nothing(tmp_path):
    _add(tmp_path, "r", "t")
    before = _items(tmp_path)[0]
    r = _answer(tmp_path, 1, "yes")
    assert r.returncode == 2
    assert "question" in r.stderr
    assert _items(tmp_path)[0] == before


def test_answer_rejects_an_unknown_via_with_exit_2(tmp_path):
    _add(tmp_path, "r", "t")
    _ask(tmp_path, 1, "q")
    assert _answer(tmp_path, 1, "yes", "carrier-pigeon").returncode == 2
    assert _items(tmp_path)[0]["answer"] == ""


def test_ask_and_answer_require_their_flags(tmp_path):
    _add(tmp_path, "r", "t")
    assert _run(tmp_path, "ask", "1").returncode == 2
    assert _run(tmp_path, "answer", "1", "--text", "x").returncode == 2
    assert _run(tmp_path, "answer", "1", "--via", "terminal").returncode == 2


def test_lock_is_released_after_ask_and_answer_including_failures(tmp_path):
    _add(tmp_path, "r", "t")
    _ask(tmp_path, 1, "q")
    _answer(tmp_path, 1, "a")
    _answer(tmp_path, 1, "again")
    _run(tmp_path, "ask", "9", "--question", "q")
    assert sorted(p.name for p in tmp_path.iterdir()) == ["ledger.json"]


# --- looks page: captures on ask, via page, answering a needs-david item with no question ---


def test_ask_stores_captures_and_a_plain_ask_stores_an_empty_list(tmp_path):
    _add(tmp_path, "r", "t")
    _add(tmp_path, "r", "u")
    _ok(tmp_path, "ask", "1", "--question", "q", "--capture", "/a/x.png", "--capture", "/b",
        "--taste-exempt", "fixture paths, no real images")
    _ask(tmp_path, 2, "q2")
    items = _items(tmp_path)
    assert items[0]["captures"] == [os.path.abspath("/a/x.png"), os.path.abspath("/b")]
    assert items[1]["captures"] == []


def test_answer_accepts_via_page(tmp_path):
    _add(tmp_path, "r", "t")
    _ask(tmp_path, 1, "q")
    assert _answer(tmp_path, 1, "yes", "page").returncode == 0
    assert _items(tmp_path)[0]["answered_via"] == "page"


def test_a_needs_owner_item_with_no_question_can_be_answered_and_its_title_becomes_the_question(tmp_path):
    _add(tmp_path, "r", "pick a look", "--state", "needs-david")
    assert _answer(tmp_path, 1, "b", "page").returncode == 0
    item = _items(tmp_path)[0]
    assert item["question"] == "pick a look"
    assert item["answer"] == "b"
    assert _answer(tmp_path, 1, "c", "page").returncode == 3
