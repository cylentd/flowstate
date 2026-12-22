"""Move one ledger item to another repo key, leaving the key's other items alone."""
from flowstate_core.aliases import canon, reject_path_key
from flowstate_core.authority import authorize_decision, identify
from flowstate_core.conductor_registry import Fail
from flowstate_core.constants import EXIT_INVALID_ITEM


def register(sub, locked, load, save, find_item):
    def cmd_move(args):
        repo = args.repo.strip()
        if not repo:
            raise Fail("repo key is empty", EXIT_INVALID_ITEM)
        reject_path_key(repo)
        with locked():
            data = load()
            item = find_item(data, args.id)
            target = canon(data, repo)
            reject_path_key(target)
            if item["repo"] != target:
                if item.get("decision"):
                    authorize_decision(data, item, canon(data, item["repo"]), identify(data), "move the decision")
                item["repo"] = target
                save(data, expire_attempts=False)

    move = sub.add_parser("move", help="move one item to another repo key")
    move.add_argument("id", type=int)
    move.add_argument("--repo", required=True, help="destination ledger key")
    move.set_defaults(func=cmd_move)
