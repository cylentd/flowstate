"""The server a receipt names must be the one this run started, and stopping it must never raise."""
import http.server
import socket
import sys
import threading

import pytest

import history

SLEEPER = [sys.executable, '-c', 'import time; time.sleep(60)']
EXITS_AT_ONCE = [sys.executable, '-c', 'pass']
NEEDS_POSIX_GROUPS = pytest.mark.skipif(sys.platform == 'win32', reason='needs POSIX process groups')


@pytest.fixture
def occupied_url():
    """A listener standing in for another agent's server on a port."""
    listener = http.server.HTTPServer(('127.0.0.1', 0), http.server.BaseHTTPRequestHandler)
    threading.Thread(target=listener.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{listener.server_port}/'
    listener.shutdown()
    listener.server_close()


def test_a_port_that_already_answers_is_refused_not_adopted(occupied_url):
    with pytest.raises(RuntimeError, match='already answering'):
        with history.serve(SLEEPER, '.', occupied_url, wait_s=1):
            pass


@NEEDS_POSIX_GROUPS
def test_a_server_that_dies_after_the_first_answer_is_not_trusted():
    answers = iter([False, True, True])
    with pytest.raises(RuntimeError, match='exited'):
        with history.serve(EXITS_AT_ONCE, '.', 'http://x/', wait_s=5, probe=lambda url: next(answers)):
            pass


@NEEDS_POSIX_GROUPS
def test_stopping_a_group_the_os_refuses_to_signal_does_not_raise(monkeypatch):
    class Gone:
        pid = 1

        def wait(self, timeout=None):
            return 0

    def refuse(pid, sig):
        raise PermissionError(pid)
    monkeypatch.setattr(history.os, 'killpg', refuse, raising=False)  # absent on Windows
    assert history.stop(Gone()) is None


def test_a_free_port_is_one_nobody_is_listening_on():
    port = history.free_port()
    with socket.socket() as probe:
        assert probe.connect_ex(('127.0.0.1', port)) != 0
