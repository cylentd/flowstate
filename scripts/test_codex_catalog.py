"""Astra means the newest gpt-*-astra in the Codex model catalog, never older than the floor."""
import json
import os
import subprocess
import sys
from importlib import import_module
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent


def cache_text(*slugs):
    return json.dumps(dict(models=[dict(slug=slug) for slug in slugs]))


@pytest.mark.parametrize('text, expected', [
    (cache_text('gpt-6.3-astra', 'gpt-6.4-astra', 'gpt-6.9-sol'), 'gpt-6.4-astra'),
    (cache_text('gpt-6.10-astra', 'gpt-6.9-astra'), 'gpt-6.10-astra'),
    (cache_text('gpt-7-astra', 'gpt-6.9-astra'), 'gpt-7-astra'),
    (cache_text('gpt-6.2-astra', 'gpt-6-astra'), 'gpt-6.3-astra'),
    (cache_text('gpt-9-astra-mini', 'gpt-reserve'), 'gpt-6.3-astra'),
    (None, 'gpt-6.3-astra'),
    ('not json', 'gpt-6.3-astra'),
    ('[]', 'gpt-6.3-astra'),
    ('{"models": [{"name": "gpt-9-astra"}, "gpt-9-astra"]}', 'gpt-6.3-astra'),
    pytest.param(cache_text('gpt-９-astra'), 'gpt-6.3-astra', id='fullwidth-digit'),
    pytest.param(cache_text('gpt-6.4-astra', 'gpt-９-astra'), 'gpt-6.4-astra', id='fullwidth-beside-real'),
    pytest.param('[' * 20_000 + '0' + ']' * 20_000,
                 'gpt-6.3-astra', id='deeply-nested-json'),
    pytest.param(cache_text(f'gpt-{"9" * (sys.int_info.default_max_str_digits + 1)}-astra'),
                 'gpt-6.3-astra', id='oversized-version'),
])
def test_newest_astra_reads_the_catalog_with_a_floor(tmp_path, text, expected):
    cache = tmp_path / 'models_cache.json'
    if text is not None:
        cache.write_text(text, encoding='utf-8')

    assert import_module('model_fallback').newest_astra(cache) == expected


def test_suite_runner_hides_the_machine_catalog_from_suites(tmp_path, monkeypatch):
    (tmp_path / 'models_cache.json').write_text(cache_text('gpt-9-astra'), encoding='utf-8')
    monkeypatch.setenv('CODEX_HOME', str(tmp_path))

    pinned = Path(import_module('run_suites').child_env()['CODEX_HOME'])

    assert not (pinned / 'models_cache.json').exists()


def test_judgment_route_follows_the_codex_home_catalog(tmp_path):
    (tmp_path / 'models_cache.json').write_text(cache_text('gpt-6.4-astra'), encoding='utf-8')
    script = 'from model_fallback import MODELS; print(MODELS["codex"]["judgment"])'

    done = subprocess.run([sys.executable, '-c', script], cwd=SCRIPTS,capture_output=True, text=True,
                          env=dict(os.environ, CODEX_HOME=str(tmp_path)), check=True)

    assert done.stdout.strip() == 'gpt-6.4-astra'
