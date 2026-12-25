"""A receipt built from the real replay runner's own output closes an issue: the replay files are what can-close reads."""
import json

import bounty_constants as K
from bounty_fixtures import repo  # noqa: F401
from bounty_verify import closure_errors
from closure_kit import CHECK, ISSUE, RECEIPT_NAME, git
from history import run_history
from replay import replay
from test_replay import CARD_PAGE, overlap_spec, page_url


def history_receipt(tmp_path, repo, fixed_card_top):
    """Run the real replay on a broken page and a page at `fixed_card_top`, one per revision, and write the receipt."""
    urls = {repo['broken']: page_url(tmp_path, 'broken', CARD_PAGE.format(card_top=90)),
            repo['fixed']: page_url(tmp_path, 'fixed', CARD_PAGE.format(card_top=fixed_card_top))}
    got = run_history(overlap_spec(id=CHECK), {'broken': repo['broken'], 'fixed': repo['fixed']}, urls, replay_fn=replay,
                      checkout_fn=lambda rev: None, out_dir=tmp_path / 'out',
                      resolve_fn=lambda rev: git(repo['path'], 'rev-parse', f'{rev}^{{commit}}'))
    (tmp_path / 'out' / RECEIPT_NAME).write_text(json.dumps(got))
    retro = {'issue': ISSUE, 'fingerprint': 'fingerprint-one', 'escape_reason': 'no-check-existed', 'why': 'the card covered Build',
             'link': 'docs/retro/7.md', 'prevention': {**{key: got[key] for key in K.PREVENTION_FIELDS}, 'receipt': RECEIPT_NAME}}
    return retro, tmp_path / 'out'


def test_real_replay_output_passes_can_close_when_the_fix_clears_the_defect(tmp_path, repo):
    retro, base = history_receipt(tmp_path, repo, fixed_card_top=300)
    assert closure_errors(ISSUE, retro, base, repo['path']) == []


def test_real_replay_output_is_refused_by_can_close_when_the_defect_remains(tmp_path, repo):
    retro, base = history_receipt(tmp_path, repo, fixed_card_top=90)
    assert closure_errors(ISSUE, retro, base, repo['path']) == ['the prevention check must pass on the fixed revision']
