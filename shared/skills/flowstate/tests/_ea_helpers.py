"""A portfolio in one shared ledger, driven through flowstate.main() as different T3 threads."""
import json
import subprocess
import sys
from types import SimpleNamespace

import pytest
from _fresh_helpers import FLOWSTATE, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
import flowstate  # noqa: E402

STALE = "2000-01-01T00:00:00Z"
SHA = "a" * 40
OTHER_SHA = "b" * 40
WORKER = "thread:delegated-task:w1"
UNAUTHORIZED = 7  # The CLI contract for a refused privileged command.
WORDS = ("--message", "msg-1")


class Portfolio:
    """EA `ea` over Orchestrator `orch` (Lead `lead`, key `app`). Orchestrator `rogue` reports to nobody
    and has Lead `stranger` on key `other`, in a second project."""

    def __init__(self, tmp_path, monkeypatch, capsys):
        self.monkeypatch, self.capsys = monkeypatch, capsys
        self.store = tmp_path / "store"
        self.roots = {name: self._repo(tmp_path, name) for name in ("app", "other")}
        for name, value in dict(sandbox_env(tmp_path), FLOWSTATE_DIR=str(self.store)).items():
            monkeypatch.setenv(name, value)
        monkeypatch.delenv("T3CODE_CLI_PATH", raising=False)
        monkeypatch.chdir(self.roots["app"])

    @staticmethod
    def _repo(tmp_path, name):
        folder = tmp_path / name
        folder.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=folder, env=sandbox_env(tmp_path), check=True)
        return folder

    def __call__(self, *args, thread=None):
        """Run one command as `thread` (None: the user's own terminal)."""
        if thread:
            self.monkeypatch.setenv("T3CODE_THREAD_ID", thread)
        else:
            self.monkeypatch.delenv("T3CODE_THREAD_ID", raising=False)
        self.capsys.readouterr()
        code = flowstate.main([str(arg) for arg in args])
        done = self.capsys.readouterr()
        return SimpleNamespace(code=code, out=done.out.strip(), err=done.err)

    def ok(self, *args, thread=None):
        done = self(*args, thread=thread)
        assert done.code == 0, done.err
        return done.out

    @property
    def path(self):
        return self.store / "ledger.json"

    def data(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def edit(self, change):
        data = self.data()
        change(data)
        self.path.write_text(json.dumps(data), encoding="utf-8")

    def refused(self, *args, thread=None):
        """The error text of a command that must exit unauthorized and leave the ledger as it was."""
        before = self.path.read_bytes()
        done = self(*args, thread=thread)
        assert (done.code, self.path.read_bytes() == before) == (UNAUTHORIZED, True), (done.code, done.err)
        return done.err

    def ask(self, *extra, repo="app"):
        item = self.ok("add", "--repo", repo, "--title", "Choose")
        self.ok("ask", item, "--question", "Which one?", *extra, thread="lead" if repo == "app" else "stranger")
        return item

    def item(self, item_id):
        return next(row for row in self.data()["items"] if row["id"] == int(item_id))


@pytest.fixture
def portfolio(tmp_path, monkeypatch, capsys):
    world = Portfolio(tmp_path, monkeypatch, capsys)
    world.ok("ea", "--session", "EA t3:ea", thread="ea")
    world.ok("orchestrator", "--session", "App t3:orch", "--path", world.roots["app"], "--reports-to", "t3:ea",
             thread="orch")
    world.ok("orchestrator", "--session", "Other t3:rogue", "--path", world.roots["other"], thread="rogue")
    for owner, lead, key in (("orch", "lead", "app"), ("rogue", "stranger", "other")):
        world.ok("launch", "--by", f"t3:{owner}", "--to", f"t3:{lead}", "--repo", key, "--path", world.roots[key],
                 "--note", "Brief", thread=owner)
    return world


@pytest.fixture
def rooted_under_ea(portfolio):
    """The same portfolio with `orch` launched by the EA, so the chain of `lead` ends at the EA."""
    def descend(data):
        entry = data["coordinators"]["t3:orch"]
        entry.pop("root")
        entry["predecessor"] = "t3:ea"
    portfolio.edit(descend)
    return portfolio
