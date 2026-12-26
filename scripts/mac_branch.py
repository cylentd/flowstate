"""Transfer a committed branch through the existing private devserver mount."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import urlopen

MOUNT = "mac-branches"
DAY = 86400
TIMEOUT = 60
SUFFIX = "." + "ts.net"
SECRET = re.compile(
    rb"-----BEGIN [A-Z ]*PRIVATE KEY-----|AKIA[0-9A-Z]{16}|(?:sk-|ghp_|github_pat_)[\w-]{20,}"
    rb"|(?im:^\s*['\x22]?(?:\w+_)?(?:password|secret|token|api_key)['\x22]?\s*[:=]\s*"
    rb"['\x22]?[A-Za-z0-9_+/=-]{8,})"
)


def git(repo, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=repo,
                                   timeout=TIMEOUT, text=True, encoding="utf-8").strip()


def route(home):
    config = home / ".flowstate/config.json"
    settings = json.loads(config.read_text("utf-8-sig")) if config.exists() else {}
    url = urlsplit(settings.get("link_url") or "")
    if url.scheme != "https" or not (url.hostname or "").endswith(SUFFIX):
        raise ValueError("Set link_url to the PC's private HTTPS URL in ~/.flowstate/config.json")
    return f"https://{url.hostname}/{MOUNT}"


def mount(home):
    server = home / ".agents/devserver"
    path = server / "mounts.json"
    mounts = json.loads(path.read_text("utf-8-sig")) if path.exists() else {}
    folder = Path(mounts.get(MOUNT, home / ".flowstate" / MOUNT))
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_bytes(b"")
    if MOUNT not in mounts:
        subprocess.run([sys.executable, server / "devserver.py", "add", MOUNT, folder],
                       check=True, stdout=subprocess.DEVNULL, timeout=TIMEOUT)
    return folder


def download(url):
    return urlopen(url, timeout=TIMEOUT)


def check_route(folder, base, opener):
    marker = secrets.token_bytes()
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
        stream.write(marker)
    path = Path(stream.name)
    try:
        with opener(f"{base}/{path.name}") as response:
            if response.read(len(marker) + 1) != marker:
                raise ValueError("The private route did not serve the mac-branches mount")
    except OSError as error:
        raise ValueError(f"Cannot verify the private route to mac-branches: {error}") from error
    finally:
        path.unlink()


def branch_ref(repo, branch):
    if branch.startswith("-"):
        raise ValueError("Branch names must not start with a dash")
    ref = f"refs/heads/{branch}"
    git(repo, "check-ref-format", ref)
    return ref


def screen(repo, sha, exclude):
    # Check intermediate versions too, including files removed before the tip.
    objects = git(repo, "rev-list", "--objects", "--no-object-names", sha, exclude)
    if not objects:
        raise ValueError("No commits to send beyond origin/main")
    data = subprocess.check_output(["git", "--no-replace-objects", "cat-file", "--batch"],
                                   input=(objects + "\n").encode(), cwd=repo, timeout=TIMEOUT)
    if SECRET.search(data):
        raise ValueError("Possible secret in outgoing history. Review the commits before sending.")


def send(repo, folder, base, branch, opener=download):
    ref = branch_ref(repo, branch)
    sha = git(repo, "rev-parse", "--verify", ref)
    prefix = hashlib.sha256(branch.encode()).hexdigest() + "-"
    exclude = "^" + git(repo, "rev-parse", "--verify", "refs/remotes/origin/main")
    screen(repo, sha, exclude)
    check_route(folder, base, opener)
    target = folder / f"{prefix}{sha}.bundle"
    with tempfile.TemporaryDirectory(dir=folder.parent) as temp:
        bundle = Path(temp) / "branch.bundle"
        git(repo, "bundle", "create", bundle, ref, exclude)
        if git(repo, "bundle", "list-heads", bundle) != f"{sha} {ref}":
            raise ValueError("Branch changed during send")
        bundle.replace(target)
    cutoff = time.time() - DAY
    for old in folder.glob("*.bundle"):
        if old != target and (old.name.startswith(prefix) or old.stat().st_mtime < cutoff):
            old.unlink()
    return f"{base}/{target.name}", sha


def local_tip(repo, ref):
    try:
        git(repo, "show-ref", "--verify", "--quiet", ref)
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        child = git(repo, "for-each-ref", "--count=1", "--format=%(refname)", ref + "/")
        if child:
            raise ValueError(f"Local branch {child} conflicts with {ref}") from error
        return None
    return git(repo, "show-ref", "--verify", "--hash", ref)


def receive(repo, url, branch, expected, opener=download):
    ref = branch_ref(repo, branch)
    with tempfile.TemporaryDirectory() as temp:
        bundle = Path(temp) / "branch.bundle"
        with opener(url) as response, bundle.open("wb") as stream:
            shutil.copyfileobj(response, stream)
        git(repo, "bundle", "verify", bundle)
        heads = git(repo, "bundle", "list-heads", bundle)
        if heads != f"{expected} {ref}":
            raise ValueError("Fetched branch or SHA differs from the expected branch and full SHA")
        # Unbundle imports objects without writing refs, tags or FETCH_HEAD.
        git(repo, "bundle", "unbundle", bundle)
    if git(repo, "cat-file", "-t", expected) != "commit":
        raise ValueError("Expected a commit")
    old = local_tip(repo, ref)
    if old == expected:
        return
    if f"branch {ref}" in git(repo, "worktree", "list", "--porcelain").splitlines():
        raise ValueError("Branch is checked out in a worktree")
    if old:
        try:
            git(repo, "merge-base", "--is-ancestor", old, expected)
        except subprocess.CalledProcessError as error:
            if error.returncode != 1:
                raise
            raise ValueError("Refusing a non-fast-forward update") from error
    git(repo, "update-ref", "--no-deref", ref, expected, old or "0" * len(expected))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("send").add_argument("branch")
    take = commands.add_parser("receive")
    take.add_argument("url")
    take.add_argument("branch")
    take.add_argument("sha")
    args = parser.parse_args()
    repo = Path.cwd()
    if args.action == "send":
        base = route(Path.home())
        url, sha = send(repo, mount(Path.home()), base, args.branch)
        print(shlex.join(["python3", "scripts/mac_branch.py", "receive", url, args.branch, sha]))
    else:
        receive(repo, args.url, args.branch, args.sha)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
