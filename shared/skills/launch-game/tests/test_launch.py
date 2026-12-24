"""launch.py puts a built game on its own subdomain, and stops before touching anything it does not own."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import launch  # noqa: E402
from fake_cloud import TARGET, FakeCloud, sha1  # noqa: E402

HOST = "maze.example.com"
PAGE = b'<!doctype html><script src="./assets/game.js"></script>'


@pytest.fixture
def cloud():
    return FakeCloud()


@pytest.fixture
def home(tmp_path):
    root = tmp_path / "home" / ".flowstate"
    (root / "secrets").mkdir(parents=True)
    settings = {"store": "repo", "launch": {"domain": "example.com", "vercel_team": "team_1"}}
    (root / "config.json").write_text(json.dumps(settings), encoding="utf-8")
    (root / "secrets" / "vercel-token").write_text("v-secret", encoding="utf-8")
    (root / "secrets" / "cloudflare-token").write_text("c-secret", encoding="utf-8")
    return tmp_path / "home"


@pytest.fixture
def game(tmp_path):
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_bytes(PAGE)
    (folder / "assets" / "game.js").write_bytes(b"play()")
    return folder


@pytest.fixture
def run(cloud, home, capsys):
    def call(*args):
        code = launch.main([str(arg) for arg in args], home=home, send=cloud.send, sleep=lambda _: None)
        out = capsys.readouterr()
        return code, out.out + out.err
    return call


def test_plan_says_what_would_happen_and_changes_nothing(run, cloud, game):
    code, text = run("plan", game, "maze")
    assert code == 0
    assert f"https://{HOST}" in text
    assert "new Vercel project" in text
    assert cloud.writes() == []


def test_go_puts_a_new_game_live(run, cloud, game):
    code, text = run("go", game, "maze")
    assert code == 0
    assert f"LIVE https://{HOST}" in text
    assert cloud.site[HOST]["index.html"] == PAGE


def test_the_dns_record_is_grey_cloud_and_uses_vercels_preferred_target(run, cloud, game):
    run("go", game, "maze")
    [record] = cloud.records
    assert (record["name"], record["type"], record["content"]) == (HOST, "CNAME", TARGET)
    assert record["proxied"] is False


def test_the_deployment_is_production_static_and_names_every_file(run, cloud, game):
    run("go", game, "maze")
    sent = cloud.projects["maze"]["deployment"]
    assert sent["target"] == "production"
    assert sent["projectSettings"] == {"framework": None, "outputDirectory": "."}
    assert {row["file"]: row["sha"] for row in sent["files"]} == {
        "index.html": sha1(PAGE), "assets/game.js": sha1(b"play()")}


def test_going_again_updates_the_game_without_new_project_domain_or_record(run, cloud, game):
    run("go", game, "maze")
    cloud.calls.clear()
    (game / "index.html").write_bytes(PAGE + b"v2")
    code, text = run("go", game, "maze", "--update")
    assert code == 0
    assert cloud.site[HOST]["index.html"] == PAGE + b"v2"
    assert {path for _, path in cloud.writes()} == {"/v2/files", "/v13/deployments"}


def test_a_live_game_is_never_replaced_without_saying_update(run, cloud, game):
    run("go", game, "maze")
    cloud.calls.clear()
    code, text = run("go", game, "maze")
    assert code == 1
    assert "--update" in text
    assert cloud.writes() == []


def test_the_plan_for_a_live_address_says_it_replaces_it(run, game):
    run("go", game, "maze")
    code, text = run("plan", game, "maze")
    assert code == 0
    assert f"REPLACES what is live at https://{HOST}" in text


def test_update_of_an_address_that_is_not_live_stops(run, cloud, game):
    code, text = run("go", game, "maze", "--update")
    assert code == 1
    assert "not live" in text
    assert cloud.writes() == []


def test_live_waits_for_the_script_the_page_loads_too(run, cloud, game):
    cloud.stale_files["assets/game.js"] = 2
    code, _ = run("go", game, "maze")
    assert code == 0
    assert cloud.stale_files["assets/game.js"] == 0


def test_a_script_that_stays_old_is_named(run, cloud, game):
    cloud.stale_files["assets/game.js"] = 10_000
    code, text = run("go", game, "maze")
    assert code == 1
    assert "assets/game.js" in text


def test_go_waits_while_the_new_address_is_not_visible_yet(run, cloud, game):
    cloud.stale_page_reads = 3
    code, text = run("go", game, "maze")
    assert code == 0
    assert cloud.stale_page_reads == 0


def test_a_page_that_never_matches_is_reported_not_called_live(run, cloud, game):
    cloud.stale_page_reads = 10_000
    code, text = run("go", game, "maze")
    assert code == 1
    assert "LIVE" not in text
    assert "name not found yet" in text


def test_a_failed_deployment_stops_before_the_domain_and_dns(run, cloud, game):
    cloud.deploy_state = "ERROR"
    code, text = run("go", game, "maze")
    assert code == 1
    assert "boom" in text
    assert cloud.projects["maze"]["hosts"] == []
    assert cloud.records == []


def test_an_unverified_domain_stops_before_dns(run, cloud, game):
    cloud.verified = False
    code, text = run("go", game, "maze")
    assert code == 1
    assert "verify" in text
    assert cloud.records == []


@pytest.mark.parametrize("record, words", [
    ({"content": "elsewhere.example.net"}, "already points"),
    ({"kind": "A", "content": "192.0.2.1"}, "already points"),
])
def test_a_name_that_already_has_a_record_is_never_taken_over(run, cloud, game, record, words):
    cloud.add_record(HOST, **record)
    code, text = run("go", game, "maze")
    assert code == 1
    assert words in text
    assert cloud.writes() == []


def test_a_proxied_record_stops_an_update_with_the_fix(run, cloud, game):
    cloud.add_project("maze", hosts=[HOST])
    cloud.add_record(HOST, proxied=True)
    code, text = run("go", game, "maze")
    assert code == 1
    assert "grey cloud" in text
    assert cloud.writes() == []


def test_a_project_that_deploys_from_git_is_left_alone(run, cloud, game):
    cloud.add_project("maze", hosts=[HOST], link={"type": "github", "repo": "maze"})
    code, text = run("go", game, "maze")
    assert code == 1
    assert "Git" in text
    assert cloud.writes() == []


def test_an_existing_project_without_this_address_needs_naming(run, cloud, game):
    cloud.add_project("maze")
    code, text = run("go", game, "maze")
    assert code == 1
    assert "--project maze" in text
    assert cloud.writes() == []


def test_naming_the_project_uses_it(run, cloud, game):
    cloud.add_project("maze-web")
    code, _ = run("go", game, "maze", "--project", "maze-web")
    assert code == 0
    assert cloud.projects["maze-web"]["hosts"] == [HOST]
    assert list(cloud.projects) == ["maze-web"]


def test_no_output_ever_holds_a_token(run, cloud, game):
    cloud.deploy_state = "ERROR"
    _, text = run("go", game, "maze")
    assert "v-secret" not in text
    assert "c-secret" not in text


def test_a_missing_key_says_how_to_add_it(run, home, game):
    (home / ".flowstate" / "secrets" / "cloudflare-token").unlink()
    code, text = run("plan", game, "maze")
    assert code == 1
    assert "save-key cloudflare" in text


def test_a_missing_domain_setting_is_named(run, home, game):
    (home / ".flowstate" / "config.json").write_text("{}", encoding="utf-8")
    code, text = run("plan", game, "maze")
    assert code == 1
    assert "launch.domain" in text


@pytest.mark.parametrize("answer", [
    (200, {"success": True, "result": []}), (403, {"errors": [{"message": "no"}]})])
def test_a_token_that_cannot_list_zones_asks_for_the_zone_id(run, cloud, game, answer):
    cloud.zones = answer
    code, text = run("plan", game, "maze")
    assert code == 1
    assert "launch.cloudflare_zone" in text


@pytest.mark.parametrize("service", ["vercel", "cloudflare"])
def test_save_key_checks_the_key_then_stores_it(run, home, tmp_path, service):
    stored = home / ".flowstate" / "secrets" / f"{service}-token"
    key = stored.read_text(encoding="utf-8")
    stored.unlink()
    (tmp_path / "key").write_text(f" {key}\n", encoding="utf-8")
    code, text = run("save-key", service, tmp_path / "key")
    assert code == 0
    assert stored.read_text(encoding="utf-8") == key
    assert key not in text


def test_a_key_the_service_refuses_is_not_stored(home, tmp_path, capsys):
    (tmp_path / "key").write_text("bad", encoding="utf-8")
    refuse = lambda *_: (403, b'{"error": {"code": "forbidden", "message": "Not authorized"}}')  # noqa: E731
    code = launch.main(["save-key", "vercel", str(tmp_path / "key")], home=home, send=refuse)
    assert code == 1
    assert "Not authorized" in capsys.readouterr().err
    assert (home / ".flowstate" / "secrets" / "vercel-token").read_text(encoding="utf-8") == "v-secret"


def test_naming_a_project_that_serves_another_game_stops(run, cloud, game):
    cloud.add_project("shop", hosts=["shop.example.com", "shop.vercel.app"])
    code, text = run("go", game, "maze", "--project", "shop")
    assert code == 1
    assert "shop.example.com" in text
    assert cloud.writes() == []


def test_the_plan_names_every_address_an_update_replaces(run, cloud, game):
    cloud.add_project("maze", hosts=[HOST, "play.example.com"])
    cloud.add_record(HOST)
    _, text = run("plan", game, "maze")
    assert "play.example.com" in text


def test_a_named_project_that_does_not_exist_is_not_created(run, cloud, game):
    code, text = run("go", game, "maze", "--project", "mazze")
    assert code == 1
    assert "mazze" in text
    assert cloud.writes() == []


def test_an_address_held_by_another_project_stops_before_any_change(run, cloud, game):
    cloud.add_project("other", hosts=[HOST])
    code, text = run("go", game, "maze")
    assert code == 1
    assert "another Vercel project" in text
    assert cloud.writes() == []


def test_an_update_checks_dns_before_it_deploys(run, cloud, game):
    cloud.add_project("maze", hosts=[HOST])
    cloud.add_record(HOST, content="elsewhere.example.net")
    code, text = run("go", game, "maze", "--update")
    assert code == 1
    assert "already points" in text
    assert cloud.writes() == []


def test_running_again_does_not_get_past_an_unverified_domain(run, cloud, game):
    cloud.verified = False
    run("go", game, "maze")
    code, text = run("go", game, "maze", "--update")
    assert code == 1
    assert "verify" in text
    assert cloud.records == []


def test_following_the_advice_after_a_dns_timeout_finishes_the_launch(run, cloud, game):
    cloud.dns_blind = True
    _, text = run("go", game, "maze")
    assert "--project maze --update" in text
    cloud.dns_blind = False
    code, _ = run("go", game, "maze", "--project", "maze", "--update")
    assert code == 0


def test_following_the_advice_after_a_deploy_timeout_finishes_the_launch(run, cloud, game):
    cloud.deploy_state = "BUILDING"
    _, text = run("go", game, "maze")
    assert "--project maze" in text
    assert "--update" not in text
    cloud.deploy_state = "READY"
    code, _ = run("go", game, "maze", "--project", "maze")
    assert code == 0


BAD_KEYS = [b"abc-one\nabc-two", b"\xff\xfea\x00b\x00c\x00", b"", "abc-é".encode()]


@pytest.mark.parametrize("raw", BAD_KEYS)
def test_a_key_that_is_not_one_plain_word_is_refused_without_showing_it(run, cloud, tmp_path, raw):
    (tmp_path / "key").write_bytes(raw)
    code, text = run("save-key", "vercel", tmp_path / "key")
    assert code == 1
    assert "abc" not in text
    assert cloud.calls == []


def test_a_damaged_stored_key_is_refused_without_showing_it(run, home, cloud, game):
    (home / ".flowstate" / "secrets" / "vercel-token").write_bytes(b"abc-one\nabc-two")
    code, text = run("plan", game, "maze")
    assert code == 1
    assert "abc" not in text
    assert cloud.calls == []


def test_a_key_saved_with_a_byte_order_mark_still_works(run, tmp_path):
    (tmp_path / "key").write_bytes(b"\xef\xbb\xbfv-secret")
    code, _ = run("save-key", "vercel", tmp_path / "key")
    assert code == 0


def test_an_answer_that_is_not_json_stops_with_a_reason(home, game, capsys):
    code = launch.main(["plan", str(game), "maze"], home=home, send=lambda *_: (200, b"<html>"))
    assert code == 1
    assert "not JSON" in capsys.readouterr().err
