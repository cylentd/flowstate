"""Validate an attempt-scoped provider usage summary; never persist raw transcripts."""
import json
from pathlib import Path

from .conductor_registry import Fail
from .model_fallback import normalize_provider


def record_usage(rows, row, args):
    """Fill a missing total without changing the outcome or counting a session subtotal."""
    if row.get('tokens') is not None:
        raise Fail('attempt usage already recorded', 2)
    if args.tokens is not None:
        if args.tokens < 0:
            raise Fail('negative token count', 2)
        row['tokens'] = args.tokens
    elif args.usage_file:
        row['usage'], row['tokens'] = read_usage(row['provider'], args.usage_file)
    elif row['provider'] == 'codex':
        from . import codex_attempt_usage
        captured = codex_attempt_usage.capture(rows, row)
        if captured is not None:
            row['usage'], row['tokens'] = captured
    if args.action == 'usage' and row.get('tokens') is None:
        raise Fail('usage unavailable; supply verified attempt counts', 2)


def read_usage(provider, path):
    try:
        raw = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, UnicodeError, ValueError) as exc:
        raise Fail('cannot read usage summary: ' + str(exc), 2)
    return usage_counts(provider, raw)


def usage_counts(provider, raw):
    if normalize_provider(provider) == 'claude':
        fields = ('input_tokens', 'output_tokens', 'cache_read_input_tokens', 'cache_creation_input_tokens')
    elif provider == 'codex':
        fields = ('input_tokens', 'output_tokens', 'total_tokens')
    else:
        raise Fail('unsupported usage format; supply verified --tokens or leave unknown', 2)
    if not isinstance(raw, dict) or not all(key in raw for key in fields):
        raise Fail('incomplete provider usage summary', 2)
    if provider == 'codex':
        fields += tuple(key for key in ('cached_input_tokens', 'reasoning_output_tokens') if key in raw)
    usage = {key: raw[key] for key in fields}
    if any(type(value) is not int or value < 0 for value in usage.values()):
        raise Fail('invalid token counts', 2)
    return usage, usage['total_tokens'] if provider == 'codex' else sum(usage.values())
