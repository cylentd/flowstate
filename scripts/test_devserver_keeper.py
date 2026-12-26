"""devserver_keeper.py, the Mac's devserver job: the port check, the process start and the stop are faked."""
import json
import re
import socket
from types import SimpleNamespace

import pytest

import devserver
import devserver_keeper as keeper


class Child:
    def __init__(self, exited):
        self.pid, self.exited = 4242, exited

    def poll(self):
        return 1 if self.exited else None


class Port:
    """Port 8000: what listens there, and every process started or stopped."""
    def __init__(self):
        self.info, self.stranger, self.answers, self.exits = None, False, True, 0
        self.started, self.stopped = [], []

    def listening(self):
        return self.stranger or self.info is not None

    def start(self, command, folder):
        self.started.append((command, folder))
        exited = len(self.started) <= self.exits
        if self.answers and not exited:
            self.info = {"devserver": 1, "pid": 4242, "version": devserver.VERSION}
        return Child(exited)

    def stop(self, pid):
        self.stopped.append(pid)
        self.info = None


@pytest.fixture
def port(monkeypatch):
    fake = Port()
    monkeypatch.setattr(keeper, "listening", fake.listening)
    monkeypatch.setattr(keeper, "server_info", lambda: fake.info)
    monkeypatch.setattr(keeper, "start", fake.start)
    monkeypatch.setattr(keeper, "stop", fake.stop)
    monkeypatch.setattr(keeper, "holder", lambda: "pid 77 (nginx)")
    monkeypatch.setattr(keeper.time, "sleep", lambda _: None)
    return fake


def log_lines(home):
    return (home / ".agent-jobs/devserver.log").read_text(encoding="utf-8").splitlines()


def mounts(home):
    return json.loads((home / ".agents/devserver/mounts.json").read_bytes())


def test_nothing_listening_copies_the_code_and_starts_the_server_from_the_copy(tmp_path, port):
    assert keeper.run(tmp_path) == 0
    folder = tmp_path / ".agents/devserver"
    assert port.started == [([keeper.sys.executable, str(folder / "devserver.py"), "serve"], folder)]
    for name in devserver.CODE_FILES:
        assert (folder / name).read_bytes() == (keeper.HERE / name).read_bytes()
    assert re.fullmatch(rf"\d{{4}}-\d\d-\d\d \d\d:\d\d:\d\d job started pid=4242 version={devserver.VERSION} "
                        rf"http://localhost:{devserver.PORT}/", log_lines(tmp_path)[-1])


def test_a_fresh_machine_gets_the_seed_mounts_under_its_home(tmp_path, port):
    keeper.run(tmp_path)
    assert mounts(tmp_path) == {
        "agent-jobs": f"{tmp_path.as_posix()}/.agent-jobs",
        "flowstate": f"{tmp_path.as_posix()}/.agent-config-code/scripts/flowstate_page"}
    assert "job seeded " in log_lines(tmp_path)[0]


def test_existing_mounts_gain_flowstate_and_lose_looks_without_a_bom(tmp_path, port):
    path = tmp_path / ".agents/devserver/mounts.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"m": "/x", "looks": "/old"}).encode())
    keeper.run(tmp_path)
    assert path.read_bytes().startswith(b"{")
    assert mounts(tmp_path) == {
        "m": "/x", "flowstate": f"{tmp_path.as_posix()}/.agent-config-code/scripts/flowstate_page"}
    assert "job updated the Flowstate mount" in log_lines(tmp_path)[0]


def test_mounts_that_already_name_flowstate_are_left_byte_for_byte(tmp_path, port):
    path = tmp_path / ".agents/devserver/mounts.json"
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"flowstate":"/mine"}')
    keeper.run(tmp_path)
    assert path.read_bytes() == b'{"flowstate":"/mine"}'


def test_a_current_server_is_left_alone(tmp_path, port):
    port.info = {"devserver": 1, "pid": 9, "version": devserver.VERSION}
    assert keeper.run(tmp_path) == 0
    assert port.started == [] and port.stopped == []
    assert log_lines(tmp_path)[-1].endswith(f"job ok pid=9 version={devserver.VERSION}")
    assert not (tmp_path / ".agents/devserver/devserver.py").exists()


def test_an_older_server_is_stopped_and_the_new_one_started(tmp_path, port):
    port.info = {"devserver": 1, "pid": 9, "version": "old"}
    assert keeper.run(tmp_path) == 0
    assert port.stopped == [9] and len(port.started) == 1
    assert f"job restarting pid=9: it runs version old, main has {devserver.VERSION}" in log_lines(tmp_path)[-2]


def test_a_restart_tries_again_while_the_port_is_not_yet_free(tmp_path, port):
    # Unix refuses a bind for a while after the old server's connections close.
    port.info, port.exits = {"devserver": 1, "pid": 9, "version": "old"}, 2
    assert keeper.run(tmp_path) == 0
    assert len(port.started) == 3


@pytest.mark.parametrize("info", [None, {"other": True}], ids=["silent", "another-app"])
def test_a_stranger_on_the_port_is_named_and_not_touched(tmp_path, port, info):
    port.stranger, port.info = True, info
    assert keeper.run(tmp_path) == 1
    assert port.started == [] and port.stopped == []
    assert log_lines(tmp_path)[-1].endswith("job refused: port 8000 is held by pid 77 (nginx), not the devserver")


def test_a_server_that_never_answers_is_a_failure(tmp_path, port):
    port.answers = False
    assert keeper.run(tmp_path) == 1
    assert len(port.started) == 1
    assert "job start failed: pid 4242 launched but http://127.0.0.1:8000/__devserver never answered" \
        in log_lines(tmp_path)[-1]


def test_the_server_is_started_in_its_own_session(monkeypatch, tmp_path):
    # launchd kills the job's process group when the keeper exits; a new session is outside it.
    seen = {}
    monkeypatch.setattr(keeper.subprocess, "Popen", lambda command, **kw: seen.update(kw, command=command))
    keeper.start(["python3", "x"], tmp_path)
    assert seen["start_new_session"] is True and seen["cwd"] == tmp_path
    assert {seen[s] for s in ("stdin", "stdout", "stderr")} == {keeper.subprocess.DEVNULL}


@pytest.mark.parametrize("output, said", [
    ("p77\ncnginx\n", "pid 77 (nginx)"),
    ("", "an unknown process"),
])
def test_the_holder_is_read_from_lsof(monkeypatch, output, said):
    monkeypatch.setattr(keeper.subprocess, "run", lambda *a, **kw: SimpleNamespace(stdout=output))
    assert keeper.holder() == said


def test_listening_sees_a_bound_port_and_not_a_closed_one(monkeypatch):
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        monkeypatch.setattr(keeper, "PORT", server.getsockname()[1])
        assert keeper.listening()
    assert not keeper.listening()
