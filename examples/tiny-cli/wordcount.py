#!/usr/bin/env python3
"""Count the words in a file, or in standard input when no file is given."""
import argparse
import sys


def count_words(text):
    return len(text.split())


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", nargs="?")
    args = parser.parse_args(argv)
    if args.path:
        with open(args.path, encoding="utf-8") as handle:
            text = handle.read()
    else:
        text = sys.stdin.read()
    print(count_words(text))
    return 0


if __name__ == "__main__":
    sys.exit(main())
