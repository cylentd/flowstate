"""#1522: hello --repo and rekey --to reject a path as a ledger key, the way add does; rekey --from still takes one."""
import pytest
from test_taste_gate import env, run  # noqa: F401  (fixtures)

PATHS = ("~/Github/story_studio", "~/demo-app", "a/b", "C:\\x")


@pytest.mark.parametrize("key", PATHS)
def test_hello_refuses_a_path_as_the_repo_key(run, key):
    result = run("hello", "--repo", key, "--session", "t3:abc")
    assert result.returncode == 2 and "looks like a path" in result.stderr


@pytest.mark.parametrize("key", PATHS)
def test_rekey_refuses_a_path_as_the_new_key(run, key):
    result = run("rekey", "--from", "old-key", "--to", key)
    assert result.returncode == 2 and "looks like a path" in result.stderr


def test_rekey_still_accepts_a_legacy_path_key_as_the_source(run):
    result = run("rekey", "--from", "C:/old/story_studio", "--to", "story_studio", "--dry-run")
    assert result.returncode == 0, result.stderr
