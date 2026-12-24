"""The real transport turns every broken connection into OSError, so a launch stops with a sentence."""
import http.client
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import launch_api  # noqa: E402


def test_a_connection_cut_mid_answer_is_an_oserror(monkeypatch):
    def cut(*_, **__):
        raise http.client.IncompleteRead(b"")
    monkeypatch.setattr(launch_api.urllib.request, "urlopen", cut)
    with pytest.raises(OSError):
        launch_api.send("GET", "https://api.example.com/", {}, None)
