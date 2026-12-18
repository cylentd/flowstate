"""The rotation successor card: short, loses no hard limit, and is where a successor looks first (#1559)."""
import re
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2]
CARD = SKILLS / 'flowstate' / 'adapters' / 'successor-card.md'
LEAD_SKILL = SKILLS / 'lead' / 'SKILL.md'
ROTATION = SKILLS / 'flowstate' / 'adapters' / 't3-rotation.md'
CARD_MAX_LINES = 80  # #1559 AC1: the card replaces about 12k tokens of startup reads
HARD_LIMITS_HEADING = 'Hard limits, never crossed without the user'
FULL_FILES = [LEAD_SKILL, SKILLS / 'flowstate' / 'adapters' / 't3-workers.md',
              SKILLS.parent / 'model-routing.md']
ENTRY_DOCS = ['flowstate/adapters/t3-successor.md', 'flowstate/adapters/t3.md',
              'flowstate/SKILL.md', 'lead/SKILL.md']


def card_links():
    targets = re.findall(r'\]\(([^)#]+)', CARD.read_text(encoding='utf-8'))
    return {(CARD.parent / target).resolve() for target in targets}


def hard_limits():
    section = LEAD_SKILL.read_text(encoding='utf-8').split(HARD_LIMITS_HEADING, 1)[1]
    bullets = section.split('\n\n')[1]
    return [line for line in bullets.splitlines() if line.startswith('- ')]


def test_card_fits_its_line_budget():
    assert len(CARD.read_text(encoding='utf-8').splitlines()) <= CARD_MAX_LINES


def test_lead_playbook_still_lists_hard_limits_to_copy():
    assert hard_limits()


@pytest.mark.parametrize('limit', hard_limits())
def test_card_repeats_each_lead_hard_limit_word_for_word(limit):
    assert limit in CARD.read_text(encoding='utf-8').splitlines()


@pytest.mark.parametrize('full_file', FULL_FILES, ids=lambda path: path.name)
def test_card_links_each_full_file_it_replaces(full_file):
    assert full_file.resolve() in card_links()


def test_card_links_all_resolve():
    assert [target for target in card_links() if not target.is_file()] == []


@pytest.mark.parametrize('doc', ENTRY_DOCS)
def test_entry_doc_sends_a_successor_to_the_card(doc):
    assert 'successor-card.md' in (SKILLS / doc).read_text(encoding='utf-8')


def test_successor_launch_message_does_not_invoke_the_full_lead_skill():
    message = re.search(r'Message: `([^`]*)`', ROTATION.read_text(encoding='utf-8')).group(1)

    assert not message.startswith('/lead')
