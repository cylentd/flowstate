"""The startup-reads rules tell a Lead which ledger command to use for which need."""

from pathlib import Path

import pytest

DOC = Path(__file__).resolve().parents[1] / 'reference' / 'startup-reads.md'


@pytest.mark.parametrize(('command', 'need'), [
    ('list --repo K --running', 'At startup'),
    ('brief --repo K', 'for queued work'),
    ('list --repo K --open --json', 'only when a full note is required'),
])
def test_startup_rule_names_the_command_for_the_need(command, need):
    rules = [line for line in DOC.read_text(encoding='utf-8').splitlines() if f'`{command}`' in line]
    assert need in ''.join(rules[:1])  # the first rule that names the command
