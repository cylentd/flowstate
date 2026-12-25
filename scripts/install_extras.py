"""The optional parts of an install: who decides them, and what the person installing is asked and told."""

import argparse
import json
from pathlib import Path
import sys

from install_transaction import json_bytes

EXTRAS = ("rules", "git-hooks", "jobs")
TEXT = json.loads(Path(__file__).with_name("install_text.json").read_text(encoding="utf-8"))


def parse_extras(value):
    """The parts --extras names, in the order they are offered."""
    names = {name.strip() for name in value.split(",")}
    if names == {"all"}:
        return EXTRAS
    if names == {"none"}:
        return ()
    if not names <= set(EXTRAS):
        raise argparse.ArgumentTypeError(f"expected all, none, or any of {', '.join(EXTRAS)}")
    return tuple(name for name in EXTRAS if name in names)


def choose(requested, saved, existing, ask=None, all_jobs=False):
    """The parts to install, and whether this run decided them. An install from before the choice keeps them all."""
    if requested is not None:
        chosen, decided = requested, True
    elif ask:
        chosen, decided = ask(), True
    elif existing:
        chosen, decided = EXTRAS if saved is None else saved, False
    else:
        chosen, decided = saved or (), True
    if all_jobs and "jobs" not in chosen:
        chosen, decided = (*chosen, "jobs"), True
    return tuple(name for name in EXTRAS if name in chosen), decided


def save_choice(config, extras):
    """Flowstate's config with the parts this machine has. An unchanged choice keeps the file as it is."""
    data = json.loads(config)
    install = {**data.get("install", {}), "extras": list(extras)}
    return config if install == data.get("install") else json_bytes({**data, "install": install})


def at_terminal():
    """Whether a person can answer. Windows calls its null device a terminal, so both ends have to be one."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def agreed(question, read=input):
    try:
        return read(f"{question} [y/N] ").strip().lower() in {"y", "yes"}
    except (EOFError, KeyboardInterrupt):
        print()
        raise ValueError(TEXT["stopped"]) from None


def show(passage, **values):
    print("\n".join(TEXT[passage]).format(**values))


def ask_extras(read=input):
    """Describe each optional part and ask for it."""
    show("intro")
    chosen = []
    for number, name in enumerate(EXTRAS, start=1):
        part = TEXT["extras"][name]
        print("", f"{number} of {len(EXTRAS)}: {part['title']}", *part["effect"], sep="\n")
        if agreed(part["question"], read):
            chosen.append(name)
    print()
    return tuple(chosen)


def show_next_steps(extras):
    """What a first install left out, how to undo it, and where to start."""
    show("installed")
    if left_out := [TEXT["extras"][name]["title"] for name in EXTRAS if name not in extras]:
        show("left-out", parts=", ".join(left_out), every=",".join(EXTRAS))
    show("next-steps")
