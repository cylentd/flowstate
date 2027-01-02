"""A portfolio in one shared ledger, driven through flowstate.main() as different T3 threads."""
import json
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _fresh_helpers import FLOWSTATE, sandbox_env

sys.path.insert(0, str(FLOWSTATE / "scripts"))
import flowstate  # noqa: E402
from flowstate_core import ea_events, landing_authority  # noqa: E402
from flowstate_core.store import project_identity  # noqa: E402

HOST = {"app": ("env-1", "proj-app"), "other": ("env-1", "proj-other")}
STALE = "2000-01-01T00:00:00Z"
SHA = "a" * 40
OTHER_SHA = "b" * 40
WORKER = "thread:delegated-task:w1"
UNAUTHORIZED = 7  # The CLI contract for a refused privileged command.
WORDS = ("--message", "msg-1")
LOOKS = "https://example.test/looks/"


class Portfolio:
    """EA `ea` over Orchestrator `orch` (Lead `lead`, key `app`). Orchestrator `rogue` reports to nobody
    and has Lead `stranger` on key `other`, in a second project."""

    def __init__(self, tmp_path, monkeypatch, capsys):
        self.home, self.monkeypatch, self.capsys = tmp_path, monkeypatch, capsys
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

    def set_config(self, payload):
        path = self.home / ".flowstate" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")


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


def release_world(monkeypatch, home, store, roots, candidates=(SHA, OTHER_SHA)):
    """Production config and passing evidence for each scope in `roots`, so a release ask can be filed.
    Only Git's lookup of the synthetic commits is doubled; every other landing gate runs."""
    landing = {}
    for scope, root in roots.items():
        project, directory = project_identity(root), home / "evidence" / scope
        (directory / "production").mkdir(parents=True)
        for sha in candidates:
            record = dict(project=project, repo=scope, action="production", target="live", candidate=sha,
                          review="pass", ci="pass", qa="pass")
            (directory / "production" / f"{sha}.json").write_text(json.dumps(record), encoding="utf-8")
        landing[project] = {"production": {"target": "live", "evidence_dir": str(directory)}}
    config = home / ".flowstate" / "config.json"
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(json.dumps({"store": str(store), "landing": landing}), encoding="utf-8")
    real = landing_authority.run_git

    def lookup(cwd, *args):
        sha = args[-1].removesuffix("^{commit}")
        if args[:2] == ("rev-parse", "--verify") and sha in candidates:
            return SimpleNamespace(returncode=0, stdout=f"{sha}\n")
        return real(cwd, *args)

    monkeypatch.setattr(landing_authority, "run_git", lookup)


@pytest.fixture
def release_ready(portfolio, monkeypatch):
    release_world(monkeypatch, portfolio.home, portfolio.store, portfolio.roots)


@pytest.fixture
def rooted_under_ea(portfolio):
    """The same portfolio with `orch` launched by the EA, so the chain of `lead` ends at the EA."""
    def descend(data):
        entry = data["coordinators"]["t3:orch"]
        entry.pop("root")
        entry["predecessor"] = "t3:ea"
    portfolio.edit(descend)
    return portfolio


def host_ids(name):
    environment, project = HOST[name]
    return "--environment-id", environment, "--project-id", project


@pytest.fixture
def mapped(portfolio, monkeypatch):  # noqa: F811
    """The portfolio with both projects in portfolio.json and T3 sends captured in `mapped.sent`."""
    portfolio.sent = Mock(return_value=("sent", None))
    monkeypatch.setattr(ea_events, "send_handoff", portfolio.sent)
    for name, root in portfolio.roots.items():
        portfolio.ok("portfolio-add", "--path", root, *host_ids(name), thread="ea")
    return portfolio


@pytest.fixture
def vacant(mapped):
    """`app` has a Lead and a ticket, but its Orchestrator has gone stale."""
    mapped.ticket = mapped.ok("ticket", "open", "--repo", "app", "--title", "T", "--root", "t3:orch", thread="orch")
    mapped.ok("ticket", "wake", mapped.ticket, "--session", "t3:lead", thread="lead")
    mapped.edit(lambda data: data["coordinators"]["t3:orch"].update(seen=STALE))
    return mapped


def prepare(world, name="app", message="msg-9", thread="ea"):
    return ("launch-orchestrator", "prepare", "--path", world.roots[name], "--authorized-by", message)


def launched(world, token="t3:fresh"):
    row = json.loads(world.ok(*prepare(world), thread="ea"))
    return row, ("launch-orchestrator", "register", row["id"], "--to", token)
