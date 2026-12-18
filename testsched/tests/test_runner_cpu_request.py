"""A caller can bound scheduled workers without bypassing loadgate admission."""
from test_runner import CAP, TODAY, Fake, environ, events, lg_home, repo
from loadgate import ledger
from testsched import runner


def test_requested_cpu_bounds_the_real_claim_and_execution(repo, environ, lg_home, monkeypatch):
    workers_seen = []
    monkeypatch.setattr(runner, "_execute", lambda *args: (workers_seen.append(args[-1]) or ([], {}, [])))
    result = runner.run(repo, ["test_b.py"], environ=environ, browser=True, cpu=2,
                        lg={"cap": CAP, "readers": Fake(), "today": TODAY}, out=lambda line: None)
    assert result["workers"] == 2
    assert events(lg_home, "claim")[-1]["cpu"] == 2
    assert workers_seen == [2]
    assert ledger.claims() == []
