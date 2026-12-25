"""Run the pre-review checks."""
import argparse
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

GATE = Path('testing/scripts/land_gate.py')
AC_ID = re.compile(r'\bAC[-_ ]?\d+(?:[._-]\w+)*\b', re.I)
LIST_MARK = re.compile(r'^\s*(?:[-*+]\s+|\d+[.)]\s+)?(?:\[[ xX]\]\s*)?')
HEADING = re.compile(r'^\s*(?:#{1,6}\s+)?self[- ]check\b\s*:?(.*)$', re.I)
NEXT_SECTION = re.compile(r'^\s*(?:#{1,6}\s|(?:suggestions|deviations|next steps|remaining PIDs?)\s*:)', re.I)
FAIL_WORD = r'(?:fail(?:s|ed|ing|ures?)?|errors?|skipped)'
ZERO_COUNT = re.compile(rf'\b0+\s+{FAIL_WORD}\b', re.I)
RED = re.compile(rf'❌|🔴|✗|\b(?:{FAIL_WORD}|not\s+run|red)\b', re.I)
BARE_NONE = re.compile(r'\bnone\b[\s.,;:|()\-–—]*$', re.I)


def land_gate(repo, base):
    candidates = (repo / 'shared/skills' / GATE, Path(__file__).resolve().parents[2] / GATE,
                  Path.home() / '.agents/skills' / GATE)
    script = next((path for path in candidates if path.is_file()), None)
    if not script:
        raise ValueError('testing skill land_gate.py not found')
    proc = subprocess.run([sys.executable, script, '--repo', repo, '--base', base, '--skip', 'verdict'],
                          capture_output=True, encoding='utf-8', errors='replace')
    if proc.returncode == 0:
        return []
    output = (proc.stdout + '\n' + proc.stderr).strip()
    if proc.returncode != 1:
        raise ValueError(f'land gate: {output or proc.returncode}')
    failures = re.findall(r'^\[([^\]]+)\] FAIL\r?\n((?:  [^\n]*\n?)*)', output, re.M)
    return [f'{name}: {" ".join(detail.split())}' for name, detail in failures] or [output or 'gate failed']


def glob_match(parts, pattern):
    """Match path segments to glob segments, where `**` spans any number of them. PurePosixPath.full_match
    does this, but only from Python 3.13."""
    if not pattern:
        return not parts
    head, rest = pattern[0], pattern[1:]
    if head == '**':
        if not rest:  # `src/**` covers what is under src, not a file named src
            return bool(parts)
        return any(glob_match(parts[start:], rest) for start in range(len(parts) + 1))
    return bool(parts) and fnmatchcase(parts[0], head) and glob_match(parts[1:], rest)


def outside_scope(repo, base, scopes):
    if not base or base.startswith('-') or not all(scopes):
        raise ValueError('expected a base ref and nonempty scope glob')
    proc = subprocess.run(['git', '-C', repo, 'diff', '--name-only', '-z', '--no-renames',
                           f'{base}...HEAD', '--'], capture_output=True)
    if proc.returncode:
        raise ValueError(proc.stderr.decode(errors='replace').strip())
    paths = proc.stdout.decode('utf-8', 'surrogateescape').split('\0')
    directories = {PurePosixPath(scope) for scope in scopes if not any(char in scope for char in '*?[')}
    return [ascii(path) for path in paths if path and not any(
        glob_match(PurePosixPath(path).parts, PurePosixPath(scope).parts) for scope in scopes)
        and directories.isdisjoint(PurePosixPath(path).parents)]


def ac_references(acs, report):
    criteria = [LIST_MARK.sub('', line).strip() for line in acs.splitlines()
                if line.strip() and not line.lstrip().startswith('#')]
    if not criteria or not all(criteria):
        raise ValueError('AC file must contain nonempty acceptance criteria')
    corpus = ' '.join(report.casefold().split())
    ids = {match.casefold() for match in AC_ID.findall(report)}
    missing = []
    for criterion in criteria:
        ident = AC_ID.search(criterion)
        if ident and ident.group().casefold() in ids:
            continue
        text = AC_ID.sub('', criterion, count=1).strip(' \t:.-–—[]()*')
        phrase = re.escape(' '.join(text.casefold().split()))
        if not text or not re.search(r'(?<!\w)' + phrase + r'(?!\w)', corpus):
            missing.append(criterion)
    return missing


def self_check(report):
    lines = (line.replace('**', '').replace('`', '') for line in report.splitlines())
    heading = next((match for line in lines if (match := HEADING.match(line))), None)
    if not heading:
        return ['missing self-check block']
    block = [heading.group(1).strip()]
    for line in lines:
        if NEXT_SECTION.match(line):
            break
        if line.strip():
            block.append(line.strip())
    if not any(block):
        return ['empty self-check block']
    issues = []
    for line in block:
        status = re.sub(r'\bred[- ](?:then[- ])?(?:to[- ])?green\b', '', line, flags=re.I)
        if re.search(r'\bTDD\b', status, re.I):
            status = re.sub(r'\bfailed before implementation\b(?=[^;]*;[^;]*\bnow pass\b)',
                            '', status, flags=re.I)
        if RED.search(ZERO_COUNT.sub('', status)) or BARE_NONE.search(status):
            issues.append(line)
    return issues


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / GATE.parent))
    from git_metadata_guard import add_builder_attempt, verify_builder_metadata

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('repo', 'acs', 'report'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--base', required=True)
    parser.add_argument('--scope', action='append', required=True)
    add_builder_attempt(parser)
    args = parser.parse_args()
    try:
        print(verify_builder_metadata(args.repo, args.builder_attempt), file=sys.stderr)
        report = args.report.read_text(encoding='utf-8-sig')
        acs = args.acs.read_text(encoding='utf-8-sig')
        checks = {'scope': outside_scope(args.repo, args.base, args.scope),
                  'AC references': ac_references(acs, report), 'self-check': self_check(report),
                  'land gate': land_gate(args.repo.resolve(), args.base)}
        for name, reasons in checks.items():
            print(f'[{name}] ' + ('FAIL: ' + '; '.join(reasons) if reasons else 'PASS'))
        return int(any(checks.values()))
    except Exception as exc:
        print(f'precheck setup: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='backslashreplace')
    sys.stderr.reconfigure(encoding='utf-8', errors='backslashreplace')
    sys.exit(main())
