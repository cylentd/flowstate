"""In-process Git and command runner for the batch scenarios; unknown commands fail closed."""
import itertools
import pathlib
import subprocess
from dataclasses import dataclass
from threading import Lock

from testsched import batch


@dataclass
class Commit:
    parent: str | None
    subject: str
    files: dict[str, str]


class Git:
    """Separate remote and tracking refs, shared branch refs, and per-worktree HEAD and index."""

    def __init__(self, root, files):
        self.common = root / "common"
        self.commits, self.refs, self.heads, self.index = {}, {}, {}, {}
        self.sequence = itertools.count(1)
        self.remote = self.commit(None, "base", files)
        self.refs.update(main=self.remote, **{"origin/main": self.remote})

    def commit(self, parent, subject, files):
        sha = f"{next(self.sequence):040x}"
        self.commits[sha] = Commit(parent, subject, files.copy())
        return sha

    def resolve(self, worktree, ref):
        ref, _, generations = ref.removesuffix("^{commit}").partition("~")
        if ref == "HEAD":
            ref = self.heads[worktree]
        sha = self.remote if ref == "main" and worktree.name == "origin.git" else self.refs.get(ref, ref)
        for _ in range(int(generations or 0)):
            sha = self.commits[sha].parent
        return sha

    def walk(self, sha):
        while sha is not None:
            yield sha
            sha = self.commits[sha].parent

    def diff(self, worktree, before, after):
        old = self.commits[self.resolve(worktree, before)].files if before else {}
        new = self.commits[self.resolve(worktree, after)].files
        return sorted(name for name in old.keys() | new.keys() if old.get(name) != new.get(name))

    def checkout(self, worktree, ref):
        worktree.mkdir(exist_ok=True)
        files = self.commits[self.resolve(worktree, ref)].files
        for path in worktree.iterdir():
            if path.is_file() and path.name not in files:
                path.unlink()
        for name, text in files.items():
            (worktree / name).write_text(text, encoding="utf-8")
        self.heads[worktree] = ref

    def content(self, worktree, name):
        path = worktree / name
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def status(self, worktree):
        files = self.commits[self.resolve(worktree, "HEAD")].files
        names = files.keys() | {path.name for path in worktree.iterdir() if path.is_file()}
        return "".join(f"{'??' if name not in files else ' M'} {name}\0" for name in sorted(names)
                       if self.content(worktree, name) != files.get(name))

    def rebase(self, worktree, tip, upstream, ref):
        old = self.commits[self.refs[ref]]
        parent = self.resolve(worktree, upstream)
        if parent != tip:
            files = self.commits[tip].files.copy()
            for name in self.diff(worktree, upstream, ref):
                if name in old.files:
                    files[name] = old.files[name]
                else:
                    files.pop(name, None)
            self.refs[ref] = self.commit(tip, old.subject, files)
        self.checkout(worktree, ref)

    def amend(self, worktree):
        ref = self.heads[worktree]
        old = self.commits[self.refs[ref]]
        files = old.files | self.index.pop(worktree, {})
        self.refs[ref] = self.commit(old.parent, old.subject, files)

    def push(self, worktree, checked_head=None, checked_base=None):
        ref = self.heads[worktree]
        sha = self.refs[ref]
        if checked_head and sha != checked_head:
            return 1, "HEAD changed after checks"
        if checked_base and self.remote != checked_base:
            return 3, "origin/main changed after checks"
        if self.remote not in self.walk(sha):
            return 2, "non-fast-forward"
        self.remote = self.refs["origin/main"] = sha
        self.heads[worktree] = sha
        del self.refs[ref]
        return 0, ""

    def query(self, worktree, args):
        match args:
            case ["rev-parse", "--path-format=absolute", "--git-common-dir"]:
                return str(self.common)
            case ["rev-parse", "--abbrev-ref", "HEAD"]:
                return self.heads[worktree]
            case ["rev-parse", *options, ref] if options in ([], ["--verify", "--quiet"]):
                return self.resolve(worktree, ref)
            case ["rev-list", *options, refs] if options in ([], ["--reverse"]):
                start, end = refs.split("..")
                excluded = set(self.walk(self.resolve(worktree, start)))
                shas = [sha for sha in self.walk(self.resolve(worktree, end)) if sha not in excluded]
                return "\n".join(reversed(shas) if options else shas)
            case ["diff", "--name-only", "--no-renames", "-z", before, after]:
                return "".join(f"{name}\0" for name in self.diff(worktree, before, after))
            case ["diff-tree", "--no-commit-id", "--name-only", "-r", sha]:
                return "\n".join(self.diff(worktree, self.commits[sha].parent, sha))
            case ["ls-tree", ref, "--", path]:
                return path if path in self.commits[self.resolve(worktree, ref)].files else ""
            case ["show", spec]:
                ref, path = spec.split(":", 1)
                return self.commits[self.resolve(worktree, ref)].files[path]
            case ["branch", "--list", *names]:
                return "\n".join(name for name in names if name in self.refs)
            case ["log", "--reverse", "--format=%s", ref]:
                shas = reversed(list(self.walk(self.resolve(worktree, ref))))
                return "\n".join(self.commits[sha].subject for sha in shas)
            case ["status", "--porcelain=v1", "-z", "--untracked-files=all"]:
                return self.status(worktree)
        raise AssertionError(f"unexpected git query: {worktree} {args}")

    def command(self, worktree, args):
        match args:
            case ["fetch", option, "origin", *branch] if option in ("-q", "--quiet") and branch in ([], ["main"]):
                self.refs["origin/main"] = self.remote
            case ["config", "--local", "--get", "merge.ours.driver"]:
                return 0, "true"
            case ["rebase", "--no-update-refs", "--onto", tip, upstream, ref]:
                self.rebase(worktree, tip, upstream, ref)
            case ["add", "-A", "--", *names]:
                self.index[worktree] = {name: self.content(worktree, name) for name in names}
            case ["commit", "--quiet", "--amend", "--no-edit"]:
                self.amend(worktree)
            case ["reset", "--quiet", "--hard", sha]:
                ref = self.heads[worktree]
                self.refs[ref] = sha
                self.checkout(worktree, ref)
            case ["checkout", "--quiet", "--detach"]:
                self.heads[worktree] = self.resolve(worktree, "HEAD")
            case ["branch", "-d", ref]:
                if self.refs[ref] not in self.walk(self.remote):
                    return 1, "branch is not merged"
                del self.refs[ref]
            case ["merge-base", "--is-ancestor", older, newer]:
                try:
                    return (0 if self.resolve(worktree, older) in self.walk(self.resolve(worktree, newer)) else 1), ""
                except KeyError:
                    return 128, "unknown commit"
            case ["land"]:
                return self.push(worktree)
            case ["land", "--checked-head", head, "--checked-base", base]:
                return self.push(worktree, head, base)
            case _:
                return 0, self.query(worktree, args)
        return 0, ""


class FakeRepo:
    def __init__(self, root, config):
        self.root, self.ctrl = root, root / "ctrl"
        self.main, self.origin = root / "main", root / "origin.git"
        self.fake = root / "fake_test.py"
        self.history = Git(root, {"base.txt": "base\n", "gen.txt": "generated v0\n", ".testsched.json": config})
        self.history.checkout(self.main, "main")
        self.records, self.seen = [], set()
        self.lock = Lock()

    def branch(self, name, files):
        history = self.history
        base = history.remote
        tree = history.commits[base].files | files
        history.refs[name] = history.commit(base, f"{name}: {', '.join(files)}", tree)
        worktree = self.root / f"wt_{name}"
        history.checkout(worktree, name)
        return name, str(worktree)

    def commit_file(self, worktree, name, text, subject):
        history = self.history
        ref = history.heads[pathlib.Path(worktree)]
        parent = history.refs[ref]
        history.refs[ref] = history.commit(parent, subject, history.commits[parent].files | {name: text})
        history.checkout(pathlib.Path(worktree), ref)

    def push_to_main(self, name, text, subject=None):
        history = self.history
        parent = history.remote
        history.remote = history.commit(parent, subject or f"main: {name}", history.commits[parent].files | {name: text})

    def git(self, worktree, *args):
        code, out = self.history.command(pathlib.Path(worktree), list(args))
        if code:
            raise subprocess.CalledProcessError(code, args, output=out)
        return out.strip()

    def origin_log(self):
        return self.git(self.origin, "log", "--reverse", "--format=%s", "main").splitlines()

    def files_in(self, sha):
        return self.git(self.origin, "diff-tree", "--no-commit-id", "--name-only", "-r", sha).splitlines()

    def runs(self, mode="test"):
        return [record for record in self.records if record["mode"] == mode]

    def fake_test(self, worktree, base, ids, env):
        self.records.append(dict(mode="test", wt=worktree.name, base=base, ids=ids,
                                 serial=env.get("TESTSCHED_SERIAL") == "1"))
        push = self.ctrl / "push_once"
        if push.exists():
            push.unlink()
            self.push_to_main("moved.txt", "main moved\n", "main moved")
        failed = (self.history.content(worktree, "fail.marker") or "").split()
        flaky = (self.history.content(worktree, "flaky.marker") or "").strip()
        if flaky and flaky not in self.seen:
            self.seen.add(flaky)
            failed.append(flaky)
        failed = [name for name in failed if not ids or name in ids]
        return int(bool(failed)), "\n".join(f"FAILED {name} - AssertionError: boom" for name in failed)

    def run_process(self, argv, **kwargs):
        match argv:
            case ["git", "-C", worktree, *args]:
                with self.lock:
                    code, out = self.history.command(pathlib.Path(worktree), args)
            case [_, script, mode, *args] if script == str(self.fake):
                worktree = pathlib.Path(kwargs["cwd"])
                with self.lock:
                    if mode == "test":
                        base, *ids = args
                        code, out = self.fake_test(worktree, base, ids, kwargs["env"])
                    elif mode in ("after", "check"):
                        self.records.append(dict(mode=mode, wt=worktree.name, args=args))
                        code, out = 0, ""
                    else:
                        raise AssertionError(f"unexpected fake test mode: {mode}")
            case [_, "-m", "pytest", *args]:
                return subprocess.run(argv, **kwargs)
            case _:
                raise AssertionError(f"unexpected command: {argv}")
        stderr = ""
        if not kwargs.get("encoding"):
            out, stderr = out.encode(), stderr.encode()
        result = subprocess.CompletedProcess(argv, code, out, stderr)
        if kwargs.get("check"):
            result.check_returncode()
        return result

    def land(self, branches, **kwargs):
        return batch.land(str(self.main), branches, run_process=self.run_process, **kwargs)
