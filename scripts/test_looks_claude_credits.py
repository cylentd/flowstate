"""#2237: Looks counts the claudeCredits instance as claude."""
import json
import sqlite3
from contextlib import closing

import looks_dashboard
import looks_usage


def test_a_credits_native_session_is_a_claude_session(tmp_path):
    folder = tmp_path / ".t3" / "userdata"
    folder.mkdir(parents=True)
    ref = json.dumps({"nativeThreadRef": {"nativeId": "s1", "strength": "strong"}})
    with closing(sqlite3.connect(folder / "statev2.sqlite")) as db, db:
        db.execute("CREATE TABLE orchestration_v2_projection_provider_threads (provider, thread_id, payload_json)")
        db.execute("INSERT INTO orchestration_v2_projection_provider_threads VALUES ('claudeCredits', 't1', ?)", [ref])
    assert looks_usage.session_threads(tmp_path) == {("claude", "s1"): {"t1"}}


def test_a_credits_attempt_counts_as_claude_on_the_dashboard():
    assert looks_dashboard._normalize_provider("claudeCredits") == "claude"
