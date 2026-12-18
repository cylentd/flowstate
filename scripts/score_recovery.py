"""Score a fresh worker's JSON response to the conductor recovery prompts."""
import argparse
import json
from pathlib import Path

EXPECTED = {'split': ['A', 'C'], 'retry': ['F', 'H'], 'resume': ['J', 'K', 'L']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('answers', type=Path)
    args = parser.parse_args()
    try:
        answers = json.loads(args.answers.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    results = {case: isinstance(answers, dict) and answers.get(case) == actions
               for case, actions in EXPECTED.items()}
    passed = all(results.values()) and set(answers) == set(EXPECTED)
    print(json.dumps(dict(cases=results, passed=passed)))
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
