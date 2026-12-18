"""Model ids resolved from the Codex model catalog on this machine."""
import json
import os
import re
from pathlib import Path

ASTRA_FLOOR = 'gpt-6.3-astra'  # verified against T3 orchestrator_capabilities 2026-12-12
ASTRA_SLUG = re.compile(r'gpt-(\d+(?:\.\d+)*)-astra', re.ASCII)


def catalog_path():
    return Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex') / 'models_cache.json'


def version_of(slug):
    return tuple(int(part) for part in ASTRA_SLUG.fullmatch(slug)[1].split('.'))


def newest_astra(cache):
    """Return the highest gpt-*-astra the catalog lists, or the floor when it lists nothing newer."""
    try:
        slugs = [entry['slug'] for entry in json.loads(cache.read_text(encoding='utf-8'))['models']]
        listed = [slug for slug in slugs if ASTRA_SLUG.fullmatch(slug)]
        return max([ASTRA_FLOOR, *listed], key=version_of)
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return ASTRA_FLOOR
