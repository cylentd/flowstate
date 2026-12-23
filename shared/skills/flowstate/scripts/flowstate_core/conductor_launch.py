"""CLI for conductor-ledger.py coordinator and launch (2026-11-24).

A Coordinator thread Owner started registers as a chain root; the Leads it launches chain to it.
Pure rules: conductor_registry.py. Spec: shared/skills/coordinator/SKILL.md, section 0.
"""
import argparse
import sys

import preflight

from .aliases import canon
from .authority import authorize_launch, identify
from .conductor_registry import (
    Fail, bind_scope, chain_root, coordinator_for, launch, lead_for, register_coordinator, settle_lines,
    thread_settled)
from .executive import bind_project, report_to, require_vacant_project, scope_project
from .scope_conformance import emit_registration_warnings
from .self_pull import answer_lines
from . import wake_binding
from .store import project_identity

NO_LEAD_HINT = 'send the report to the thread that dispatched you, or have the Orchestrator launch a Lead'


def require_project_path(data, by_token, scope, path=None):
    """A project-bound Orchestrator takes a scope only when its folder is in that project. A scope that
    names a project is checked by that name instead."""
    project = (data.get("coordinators") or {}).get(by_token, {}).get("project_binding")
    entry = data["conductors"].get(scope) or {}
    folders = [entry.get("path") if not entry.get("project_binding") else None, path]
    for folder in filter(None, folders if project else ()):
        if (project_identity(path) if folder == path else scope_project(entry)) not in (None, project):
            raise Fail(f"{folder} is not in {by_token}'s project {project}", 2)


def register(sub, locked, load, save, now):
    def run_coordinator(args):
        with locked():
            data = load()
            token = register_coordinator(data, args.session, now())
            if args.path:
                bind_project(data, token, project_identity(args.path))
            require_vacant_project(data, token, data["coordinators"][token].get("project_binding"))
            if args.reports_to:
                report_to(data, token, args.reports_to)
            for key in args.repo:
                scope = canon(data, key)
                if scope not in data['conductors']:
                    raise Fail(f'{scope} has no Lead registration', 2)
                require_project_path(data, token, scope)
                bind_scope(data, scope, token)
            save(data)
        for line in wake_binding.lines(wake_binding.orchestrator_key(token), token):
            print(line, file=sys.stderr)

    def run_launch(args):
        with locked():
            data = load()
            authorize_launch(identify(data), args.by)
            require_project_path(data, args.by, canon(data, args.repo), args.path)
            old_session = (data["conductors"].get(canon(data, args.repo)) or {}).get("session")
            scope = launch(data, args.by, args.to, canon(data, args.repo), args.note, now(),
                           args.path, args.replace, args.rotate)
            repo_path = args.path or (data["conductors"].get(scope) or {}).get("path")
            save(data)
        print(f"scope {scope}")
        for line in settle_lines(data, old_session) + answer_lines(data, scope) + wake_binding.lines(scope, args.to):
            print(line)
        emit_registration_warnings(repo_path, sys.stderr)
        preflight.emit_context_bloat_warnings(repo_path, sys.stderr)

    def run_thread_settled(args):
        with locked():
            data = load()
            for token in args.tokens:
                thread_settled(data, token, now(), args.refused)
            save(data)
        for token in args.tokens:
            print(f"{token} cleared; idle-check lists it again" if args.refused else
                  f"{token} stamped: valid only if T3 accepted the settle; if it refused, rerun with --refused")

    done = sub.add_parser("thread-settled", help="record that retired Leads' T3 threads were settled")
    done.add_argument("tokens", nargs="+", metavar="token", help="t3:<retired thread id>, one or more; "
                      "an unknown token stamps none")
    done.add_argument("--refused", action="store_true", help="T3 refused the settle: clear the stamp")
    done.set_defaults(func=run_thread_settled)

    chain = sub.add_parser("chain", help="print the root of a t3:<id> predecessor chain")
    chain.add_argument("token", help="t3:<thread id>")
    chain.set_defaults(func=lambda args: print(chain_root(load(), args.token)))

    coord = sub.add_parser("orchestrator", aliases=["coordinator"],
                           help="register an Orchestrator root or renew an existing registration")
    coord.add_argument("--session", required=True, help='"<name> t3:<thread id>"')
    coord.add_argument('--repo', action='append', default=[], help='bind an existing Lead key to this Orchestrator')
    coord.add_argument('--path', help='bind this Orchestrator to the project that holds this folder')
    coord.add_argument('--reports-to', metavar='t3:ID', help='the Executive Assistant this Orchestrator reports to')
    coord.set_defaults(func=run_coordinator)

    def address(args):
        data = load()
        label = "orchestrator" if args.command == "orchestrator-for" else "coordinator"
        print(f"{label}: {coordinator_for(data, canon(data, args.repo)) or 'none'}")

    lookup = sub.add_parser('orchestrator-for', aliases=['coordinator-for'],
                            help='resolve the report address for a Lead key')
    lookup.add_argument('--repo', required=True)
    lookup.set_defaults(func=address)

    def lead_address(args):
        data = load()
        found = lead_for(data, canon(data, args.repo))
        print(found or 'none')  # stdout stays the bare address; the hint goes to stderr
        if not found:
            print(f'no live Lead for {args.repo}; fix: {NO_LEAD_HINT}', file=sys.stderr)
        return 0 if found else 1

    lead = sub.add_parser('lead-for', help="print the live Lead's address for a key; none and exit 1 without one")
    lead.add_argument('--repo', required=True)
    lead.set_defaults(func=lead_address)

    lnc = sub.add_parser("launch", help="a registered Orchestrator hands a key to a Lead it launched")
    lnc.add_argument("--by", required=True, help="t3:<orchestrator thread id>")
    lnc.add_argument("--to", required=True, help="t3:<new Lead thread id>")
    lnc.add_argument("--repo", required=True, help="the ledger key the Lead owns")
    lnc.add_argument("--path", help="the key's repo folder; required when the key has no registration")
    lnc.add_argument("--replace", action="store_true",
                     help="take over a live registration; only when the user retired its owner")
    lnc.add_argument("--rotate", action=argparse.BooleanOptionalAction, default=True,
                     help="opt the launched Lead into context rotation checkpoints (default: enabled)")
    lnc.add_argument("--note", required=True, help="the brief, or a path to it")
    lnc.set_defaults(func=run_launch)
