"""launch_rules.py decides, without any network, whether a folder and a name are safe to publish."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))

import launch_rules as rules  # noqa: E402


@pytest.fixture
def game(tmp_path):
    (tmp_path / "index.html").write_text("<p>hi</p>", encoding="utf-8")
    return tmp_path


def put(folder, name, text="x"):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("name", ["maze", "black-maze", "a", "maze2", "a" * 63])
def test_a_plain_name_becomes_the_address(name):
    assert rules.host_for(name, "example.com") == f"{name}.example.com"


@pytest.mark.parametrize("name", ["", "Maze", "-maze", "maze-", "a.b", "my maze", "a" * 64, "www"])
def test_a_name_that_is_not_one_free_label_is_refused(name):
    with pytest.raises(rules.Stop):
        rules.host_for(name, "example.com")


def test_files_are_listed_with_forward_slashes(game):
    put(game, "assets/deep/a.js")
    assert sorted(rules.game_files(game)) == ["assets/deep/a.js", "index.html"]


def test_a_folder_without_a_front_page_is_refused(tmp_path):
    with pytest.raises(rules.Stop, match="index.html"):
        rules.game_files(tmp_path)


@pytest.mark.parametrize("name", [
    ".env", ".env.local", "assets/.env", "server.pem", "private.key", "id_rsa", ".npmrc", ".git/config",
    "credentials.json", "Secrets.json", "service-account.json", "release.keystore"])
def test_anything_that_may_hold_a_secret_is_refused_by_name(game, name):
    put(game, name)
    with pytest.raises(rules.Stop, match="secret"):
        rules.game_files(game)


@pytest.mark.parametrize("name, words", [
    ("package.json", "built folder"), ("node_modules/a.js", "built folder"), ("api/save.js", "server"),
    ("middleware.js", "server")])
def test_source_folders_and_server_code_are_refused(game, name, words):
    put(game, name)
    with pytest.raises(rules.Stop, match=words):
        rules.game_files(game)


def test_a_folder_over_the_upload_limit_is_refused(game, monkeypatch):
    monkeypatch.setattr(rules, "MAX_BYTES", 8)
    with pytest.raises(rules.Stop, match="MB"):
        rules.game_files(game)


def test_a_folder_at_the_upload_limit_is_allowed(game, monkeypatch):
    monkeypatch.setattr(rules, "MAX_BYTES", len("<p>hi</p>"))
    assert list(rules.game_files(game)) == ["index.html"]


def test_too_many_files_are_refused(game, monkeypatch):
    monkeypatch.setattr(rules, "MAX_FILES", 1)
    put(game, "a.js")
    with pytest.raises(rules.Stop, match="files"):
        rules.game_files(game)


@pytest.mark.parametrize("tag", [
    '<script src="./Assets/game.js"></script>', "<script src='/assets/gone.js'></script>",
    '<link rel="stylesheet" href="assets/gone.css">'])
def test_a_script_or_style_missing_by_exact_case_is_refused(game, tag):
    put(game, "assets/game.js")
    put(game, "index.html", tag)
    with pytest.raises(rules.Stop, match="(?i)assets/"):
        rules.game_files(game)


@pytest.mark.parametrize("tag", [
    '<script src="/assets/game.js?v=2"></script>', '<script src="https://cdn.example.net/x.js"></script>',
    '<script src="//cdn.example.net/x.js"></script>', '<img src="data:image/png;base64,AA">',
    "<script>img.src = 'sprites/' + name</script>", "<!-- <script src='old.js'></script> -->",
    "<img data-src='lazy.png'>", "<iframe src='play/'></iframe>", "<iframe src='play'></iframe>",
    '<a href="/about">about</a>', '<link rel="icon" href="/gone.svg">', '<img src="assets/my%20cat.png">'])
def test_references_that_work_online_are_allowed(game, tag):
    put(game, "assets/game.js")
    put(game, "assets/my cat.png")
    put(game, "play/index.html")
    put(game, "index.html", tag)
    assert "index.html" in rules.game_files(game)


def test_the_target_is_the_best_ranked_one_without_its_final_dot():
    config = {"recommendedCNAME": [{"rank": 2, "value": "b.net."}, {"rank": 1, "value": "a.net."}]}
    assert rules.cname_target(config) == "a.net"


def test_no_recommended_target_is_an_error_not_a_guess():
    with pytest.raises(rules.Stop, match="CNAME"):
        rules.cname_target({"recommendedCNAME": []})


def test_a_record_already_pointing_at_the_target_is_kept():
    record = {"type": "CNAME", "content": "A.net", "proxied": False}
    assert rules.needs_record([record], "h.example.com", "a.net") is False


def test_no_record_means_one_is_needed():
    assert rules.needs_record([], "h.example.com", "a.net") is True


def test_loaded_files_are_the_pages_own_scripts_images_and_styles(game):
    page = """<link rel="stylesheet" href="a.css"><script src="./b.js?v=1"></script>
              <img src="gone.png"><script src="https://cdn.example.net/x.js"></script>"""
    assert rules.loaded_files(page, {"index.html", "a.css", "b.js", "c.js"}) == ["a.css", "b.js"]


def test_a_loaded_folder_counts_as_its_front_page():
    files = {"index.html", "play/index.html"}
    assert rules.loaded_files('<iframe src="play/"></iframe>', files) == ["play/index.html"]
