"""Arguments of the commands that register or hand over a Lead."""


def register(sub, hello_command, handoff_command):
    hello = sub.add_parser("hello", help="record this repo's live conductor session")
    hello.add_argument("--repo", required=True)
    hello.add_argument("--session", required=True)
    hello.add_argument("--path", help="the conductor's repo folder; the launcher hook sends it, and a scope key needs one")
    hello.add_argument("--heartbeat", help="T3 scheduled task id that keeps this conductor awake")
    hello.add_argument("--rotate", action="store_true",
                       help="this conductor rotates to a successor thread instead of asking the user to clear")
    hello.add_argument("--david", dest="owner", action="store_true",
                       help="mark this registration a chain root: the user typed /lead in this top-level thread")
    hello.set_defaults(func=hello_command)

    handoff = sub.add_parser("handoff", help="move a scope from one t3 conductor to its successor")
    handoff.add_argument("--from", dest="from_", required=True, help="t3:<old thread id>")
    handoff.add_argument("--to", required=True, help="t3:<new thread id>")
    handoff.add_argument("--note", required=True, help="handoff text of 15 lines or fewer, or a path to it")
    handoff.add_argument("--scope", help="the key to move, required when --from holds more than one")
    handoff.set_defaults(func=handoff_command)
