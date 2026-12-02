"""CLI for flowstate.py coordinator and launch.

A Coordinator thread the user started registers as a chain root; the Leads it launches chain to it.
Pure rules: conductor_registry.py.
"""
import os

from .aliases import canon
from .conductor_registry import Fail, chain_root, coordinator_for, launch, register_coordinator


def register(sub, locked, load, save, now):
    def run_coordinator(args):
        with locked():
            data = load()
            token = register_coordinator(data, args.session, now(), os.environ.get("T3CODE_THREAD_ID", "").strip())
            for key in args.repo:
                scope = canon(data, key)
                if scope not in data['conductors']:
                    raise Fail(f'{scope} has no Lead registration', 2)
                data['conductors'][scope]['coordinator'] = token
            save(data)

    def run_launch(args):
        with locked():
            data = load()
            scope = launch(data, args.by, args.to, canon(data, args.repo), args.note, now(), args.path, args.replace)
            save(data)
        print(f"scope {scope}")

    chain = sub.add_parser("chain", help="print the root of a t3:<id> predecessor chain")
    chain.add_argument("token", help="t3:<thread id>")
    chain.set_defaults(func=lambda args: print(chain_root(load(), args.token)))

    coord = sub.add_parser("coordinator", help="record this top-level /flowstate thread as a chain root")
    coord.add_argument("--session", required=True, help='"<name> t3:<thread id>"')
    coord.add_argument('--repo', action='append', default=[], help='bind an existing Lead key to this Coordinator')
    coord.set_defaults(func=run_coordinator)

    def address(args):
        data = load()
        print(f"coordinator: {coordinator_for(data, canon(data, args.repo)) or 'none'}")

    lookup = sub.add_parser('coordinator-for', help='resolve the report address for a Lead key')
    lookup.add_argument('--repo', required=True)
    lookup.set_defaults(func=address)

    lnc = sub.add_parser("launch", help="a registered Coordinator hands a key to a Lead it launched")
    lnc.add_argument("--by", required=True, help="t3:<coordinator thread id>")
    lnc.add_argument("--to", required=True, help="t3:<new Lead thread id>")
    lnc.add_argument("--repo", required=True, help="the ledger key the Lead owns")
    lnc.add_argument("--path", help="the key's repo folder; required when the key has no registration")
    lnc.add_argument("--replace", action="store_true",
                     help="take over a live registration; only when the user retired its owner")
    lnc.add_argument("--note", required=True, help="the brief, or a path to it")
    lnc.set_defaults(func=run_launch)
