"""The Executive Assistant's map of active projects, and the user's own priorities.

`~/.flowstate/portfolio.json` holds what a ledger cannot know: each project's canonical root, its host
environment and project IDs, and which ledger store its commands write. The bound Orchestrator is read
from that ledger, never copied here. A new Orchestrator thread is started from this map only, never from
the folder a command happens to run in.
"""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from . import ledger_io
from .authority import EA, LOCAL, identify, require_role
from .conductor_registry import Fail
from .constants import EXIT_INVALID_ITEM
from .executive import live_ea, live_orchestrator, scope_project
from .store import project_identity, repo_root, shared_store_dir, store_dir

FIELDS = ("name", "root", "environmentId", "projectId", "store")
SHARED, REPO = STORES = ("shared", "repo")
VISION_TEMPLATE = Path(__file__).resolve().parents[2] / "owner-vision.template.md"


def config_file(name):
    return Path(os.path.expanduser("~")) / ".flowstate" / name


def portfolio_path():
    return config_file("portfolio.json")


def read():
    """Every active project, checked. A missing file is an empty portfolio."""
    path = portfolio_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise Fail(f"cannot read {path}: {err}", 1) from err
    projects = data.get("projects") if isinstance(data, dict) else None
    if not isinstance(projects, list):
        raise Fail(f"{path} needs a 'projects' list", EXIT_INVALID_ITEM)
    for project in projects:
        check(project, path)
    return projects


def check(project, path):
    bad = [key for key in FIELDS if not (isinstance(project, dict) and str(project.get(key) or "").strip())]
    if bad:
        raise Fail(f"a project in {path} has no {', '.join(bad)}", EXIT_INVALID_ITEM)
    if project["store"] not in STORES or not Path(project["root"]).is_absolute():
        raise Fail(f"{project['name']} in {path} needs an absolute root and store {' or '.join(STORES)}",
                   EXIT_INVALID_ITEM)


def find(folder):
    """The portfolio project this folder belongs to, by its Git identity."""
    wanted = project_identity(folder)
    for project in read():
        if scope_project({"path": project["root"]}) == wanted:  # A removed folder matches nothing.
            return project
    raise Fail(f"{folder} is in no active project of {portfolio_path()}; add it with portfolio-add", EXIT_INVALID_ITEM)


def ledger_store(project):
    """The one store this project's commands write. Fails when the map and the config name different
    ones, because two stores would each accept writes for the same project."""
    actual = SHARED if shared_store_dir() else REPO
    if project["store"] != actual:
        raise Fail(f"{project['name']} is mapped to a {project['store']} store but Flowstate writes a {actual} one; "
                   f"correct {portfolio_path()} or the store setting", EXIT_INVALID_ITEM)
    return store_dir(cwd=project["root"])


def require_own_store(project):
    """A command about a project must write that project's ledger, not the one beside the caller."""
    wanted, here = ledger_store(project), store_dir()
    if wanted.resolve() != here.resolve():
        raise Fail(f"{project['name']} keeps its ledger in {wanted}, not {here}; run this from {project['root']}",
                   EXIT_INVALID_ITEM)


def status(project):
    """One bounded line per project for the EA: no items, notes or transcripts."""
    folder = ledger_store(project)
    data = ledger_io.load(ledger_io.ledger_path(folder))
    identity = project_identity(project["root"])
    events = (data.get("ea_events") or {}).values()
    unread = sum(row.get("project") == identity and not row.get("ack") for row in events)
    return {"name": project["name"], "root": project["root"], "ledger": str(folder),
            "orchestrator": live_orchestrator(data, identity),
            "ea": live_ea(data), "unread_events": unread}


def write(projects):
    path = portfolio_path()
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False, mode="w", encoding="utf-8") as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps({"projects": projects}, ensure_ascii=False, indent=2) + "\n")
        ledger_io.retry_busy(lambda: os.replace(temporary, path), "write the portfolio")
    except OSError as err:
        raise Fail(f"cannot write {path}: {err}", 1) from err
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def add(args):
    """Add a project, or correct the one with the same root."""
    root = repo_root(args.path).resolve()
    project = {"name": args.name or root.name, "root": str(root), "environmentId": args.environment_id,
               "projectId": args.project_id, "store": SHARED if shared_store_dir() else REPO}
    path = portfolio_path()
    check(project, path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_io.locked(path.parent, filename="portfolio.json.lock"):
        write([row for row in read() if Path(row["root"]) != root] + [project])
    return project


def vision(create):
    """The user's priorities the EA steers by. --init copies the blank template and never overwrites."""
    path = config_file("owner-vision.md")
    if create and not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(VISION_TEMPLATE.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise Fail(f"{path} does not exist; create it with owner-vision --init and ask the user to fill it in. "
                   "Until then the Executive Assistant decides nothing on the user's behalf", EXIT_INVALID_ITEM) from None


def register(sub, load):
    def run_add(args):
        require_role(identify(load()), (LOCAL, EA), "change the portfolio")
        print(json.dumps(add(args)))

    listed = sub.add_parser("portfolio", help="list active projects with their ledger and live Orchestrator, as JSON")
    listed.set_defaults(func=lambda _: print(json.dumps([status(project) for project in read()], indent=2)))

    added = sub.add_parser("portfolio-add", help="add or correct one active project")
    added.add_argument("--path", required=True, help="any folder of the project's repository")
    added.add_argument("--environment-id", required=True, help="the host environment ID, as the host lists it")
    added.add_argument("--project-id", required=True, help="the host project ID, as the host lists it")
    added.add_argument("--name")
    added.set_defaults(func=run_add)

    seen = sub.add_parser("owner-vision", help="print the user's priorities the Executive Assistant steers by")
    seen.add_argument("--init", action="store_true", help="create the file from the template when it is missing")
    seen.set_defaults(func=lambda args: print(vision(args.init)))
