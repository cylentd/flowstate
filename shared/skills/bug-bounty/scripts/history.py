"""Historical replay: run one repro spec on a broken and a fixed revision, as a prevention receipt.

The receipt is what a retro cites. The check must fail on the broken revision and pass on the fix.
Servers started here are always killed, even when the replay raises.
"""
import contextlib
import hashlib
import os
import signal
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import bounty_constants as K
import discovery_constants as D

VERDICT_RESULT = {K.REPRODUCED: K.CHECK_FAILS, K.NOT_REPRODUCED: K.CHECK_PASSES}


def result_for(verdict):
    return VERDICT_RESULT.get(verdict, verdict)


def prevention_receipt(check_id, revs, verdicts):
    """Shape the two verdicts as a prevention block. A missing fixed revision stays pending (None)."""
    fixed = revs.get('fixed')
    return {
        'check': check_id, 'broken_rev': revs['broken'], 'fixed_rev': fixed,
        'broken_result': result_for(verdicts[revs['broken']]),
        'fixed_result': result_for(verdicts[fixed]) if fixed else None,
    }


def file_digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).exists() else None


def revision_entry(spec, rev, out_dir, resolve_fn, identity_fn):
    """What a reader needs to check one revision's replay later: the commit, the replay file and its hash, the server."""
    relative = f"{rev[:K.SHORT_REV_LEN]}/{spec['id']}{K.RECEIPT_SUFFIX}"
    return {'resolved_sha': resolve_fn(rev) if resolve_fn else None, 'replay_file': relative,
            'replay_sha256': file_digest(Path(out_dir) / relative), 'server': identity_fn(rev) if identity_fn else None}


def run_history(spec, revs, urls, replay_fn, checkout_fn, out_dir, resolve_fn=None, identity_fn=None):
    """Replay `spec` at each revision. `urls` maps revision to the page URL for that revision."""
    results, revisions = {}, {}
    for rev in [rev for rev in (revs['broken'], revs.get('fixed')) if rev]:
        checkout_fn(rev)
        results[rev] = replay_fn(spec, urls[rev], Path(out_dir) / rev[:K.SHORT_REV_LEN])
        revisions[rev] = revision_entry(spec, rev, out_dir, resolve_fn, identity_fn)
    receipt = prevention_receipt(spec['id'], revs, {rev: item['verdict'] for rev, item in results.items()})
    receipt.update(replays=results, revisions=revisions)
    return receipt


def answers(url):
    try:
        with urllib.request.urlopen(url, timeout=D.PROBE_TIMEOUT_S):
            return True
    except urllib.error.HTTPError:
        return True  # any HTTP answer means the server is up
    except (urllib.error.URLError, OSError):
        return False


def free_port():
    """A port nothing is listening on right now, so a receipt never names someone else's server."""
    with socket.socket() as probe:
        probe.bind((K.LOCALHOST, 0))
        return probe.getsockname()[1]


def signal_group(process, sig):
    # macOS answers EPERM for a group whose leader already died; there is then nothing left to signal
    with contextlib.suppress(ProcessLookupError, PermissionError):
        if hasattr(os, 'killpg'):
            os.killpg(process.pid, sig)
        else:  # Windows has no process groups to signal: end the server and its children by tree
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(process.pid)], capture_output=True)


def stop(process):
    signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=D.STOP_WAIT_S)
    except subprocess.TimeoutExpired:
        signal_group(process, getattr(signal, 'SIGKILL', signal.SIGTERM))
        process.wait()


@contextlib.contextmanager
def serve(command, cwd, url, wait_s=D.SERVER_WAIT_S, probe=answers):
    """Start a dev server in its own process group; kill the whole group on exit.

    Refuses a URL that already answers (it is another process's server) and a server that exits
    after its first answer (the answer came from someone else).
    """
    if probe(url):
        raise RuntimeError(f'{url} is already answering; a receipt would name a server this run did not start')
    process = subprocess.Popen(command, cwd=cwd, start_new_session=True,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + wait_s
        while not probe(url):
            if time.monotonic() > deadline or process.poll() is not None:
                raise TimeoutError(f'server never answered at {url}')
            time.sleep(D.SERVER_POLL_S)
        time.sleep(D.SERVER_SETTLE_S)
        if process.poll() is not None:
            raise RuntimeError(f'the server started for {url} exited; the answer came from another process')
        yield process
    finally:
        stop(process)


def checkout(worktree, rev):
    subprocess.run(['git', '-C', str(worktree), 'checkout', '--detach', '--quiet', rev], check=True)


def head_sha(worktree):
    """The commit a worktree is on, read from git, never from the revision name that was asked for."""
    done = subprocess.run(['git', '-C', str(worktree), 'rev-parse', 'HEAD'], capture_output=True, text=True, check=True)
    return done.stdout.strip()


class Server:
    """One dev server at a time, restarted for each revision so no module cache crosses a checkout."""

    def __init__(self, command, cwd, url):
        self.command, self.cwd, self.url, self.stack, self.process = command, cwd, url, None, None

    def restart(self):
        self.close()
        self.stack = contextlib.ExitStack()
        self.process = self.stack.enter_context(serve(self.command, self.cwd, self.url))

    def identity(self):
        return {'url': self.url, 'pid': self.process.pid if self.process else None,
                'command': self.command, 'cwd': str(self.cwd)}

    def close(self):
        if self.stack:
            self.stack.close()
            self.stack, self.process = None, None


def run_project(spec, revs, worktree, server_command, port, replay_fn, out_dir):
    """Check out each revision in `worktree`, serve it, replay, and always stop the server."""
    base = f'http://{K.LOCALHOST}:{port}/'
    server = Server([part.replace('{port}', str(port)) for part in server_command], worktree, base)

    def at_revision(rev):
        checkout(worktree, rev)
        server.restart()

    urls = {rev: base + spec.get('page', '') for rev in (revs['broken'], revs.get('fixed')) if rev}
    try:
        return run_history(spec, revs, urls, replay_fn, at_revision, out_dir,
                           resolve_fn=lambda rev: head_sha(worktree), identity_fn=lambda rev: server.identity())
    finally:
        server.close()
