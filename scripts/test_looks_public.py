"""Only opted-in repo names reach a dashboard data file; every other repo is a neutral label (#1805).

Run: python -m pytest scripts/test_looks_public.py
"""
import hashlib
import json
import os
import unicodedata
from types import SimpleNamespace

import pytest

import test_looks_api as api_tests  # noqa: F401  (puts scripts/ on sys.path)
import looks_api
import looks_public

PRIVATE = ("zqalpha", "zqbravo", "zqcharlie")
ROUTES = ("/__looks/snapshot", "/__looks/live")


def make_home(tmp_path, allow):
    """A home with three repo folders, and an allow-list file holding `allow` (None = no file, str = raw text)."""
    (tmp_path / "store").mkdir()
    (tmp_path / "Projects").mkdir()
    for parent, name in (("Projects", "zqbravo"), ("Github", "zqalpha"), ("Github", "zqcharlie")):
        (tmp_path / parent / name).mkdir(parents=True, exist_ok=True)
    if allow is not None:
        (tmp_path / ".flowstate").mkdir()
        text = allow if isinstance(allow, str) else json.dumps(allow)
        (tmp_path / ".flowstate" / "public-repos.json").write_text(text, encoding="utf-8")
    return tmp_path


def publish(home, monkeypatch):
    """Both data files for a ledger whose three running items live in the three repos, as one string."""
    items = [{"id": n, "state": "running", "repo": name} for n, name in enumerate(PRIVATE, 1)]
    (home / "store" / "ledger.json").write_text(json.dumps({"items": items}), encoding="utf-8")
    monkeypatch.setenv("AGENT_CONDUCTOR_DIR", str(home / "store"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home))
    sent = []
    monkeypatch.setattr(looks_api, "send_json", lambda handler, status, body: sent.append(body))
    for route in ROUTES:
        looks_api.handle(SimpleNamespace(path=route, headers={"Host": "localhost"}), "GET")
    return json.dumps(sent).casefold()


def hash_label(name, width=6):
    """The label the requirement gives an unlisted repo: "repo " and the first hex digits of sha256 of its folded name."""
    return "repo " + hashlib.sha256(unicodedata.normalize("NFC", name).casefold().encode("utf-8")).hexdigest()[:width]


def labels(home, monkeypatch):
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home))
    known = looks_public.known_repos()
    return {name: known[name] for name in PRIVATE}


def test_unlisted_repos_get_distinct_hash_labels(tmp_path, monkeypatch):
    got = labels(make_home(tmp_path, []), monkeypatch)
    assert got == {name: hash_label(name) for name in PRIVATE}
    assert len(set(got.values())) == len(PRIVATE)


def test_a_hash_label_does_not_hold_the_repo_name(tmp_path, monkeypatch):
    got = labels(make_home(tmp_path, []), monkeypatch)
    assert not any(name in label for name, label in got.items())


def test_a_label_is_stable_when_a_repo_is_added_or_the_order_changes(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    before = labels(make_home(tmp_path / "a", []), monkeypatch)
    home = make_home(tmp_path / "b", [])
    (home / "Github" / "aaaa-first").mkdir()  # sorts before every existing name
    (home / "Projects" / "zzzz-last").mkdir()  # and after
    assert labels(home, monkeypatch) == before


def test_the_same_repo_gets_the_same_label_on_every_run(tmp_path, monkeypatch):
    home = make_home(tmp_path, [])
    assert labels(home, monkeypatch) == labels(home, monkeypatch)


def test_unicode_and_case_equivalent_identities_share_a_label(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    one, two = make_home(tmp_path / "a", []), make_home(tmp_path / "b", [])
    (one / "Github" / "Café").mkdir()  # precomposed
    (two / "Github" / "CAFÉ").mkdir()  # decomposed, upper case
    monkeypatch.setattr(looks_api, "HOME_DIR", str(one))
    first = looks_public.known_repos()["café"]
    monkeypatch.setattr(looks_api, "HOME_DIR", str(two))
    second = looks_public.known_repos()["café"]
    assert first == second == hash_label("café")


def test_unlisted_repos_whose_hashes_collide_get_longer_labels_and_the_rest_keep_theirs(tmp_path, monkeypatch):
    fake = {"zqalpha": "aaaaaa1" + "0" * 57, "zqbravo": "aaaaaa2" + "0" * 57, "zqcharlie": "bbbbbb3" + "0" * 57}
    monkeypatch.setattr(looks_public, "identity_hash", lambda folded: fake[folded])
    got = labels(make_home(tmp_path, []), monkeypatch)
    assert got == {"zqalpha": "repo aaaaaa1", "zqbravo": "repo aaaaaa2", "zqcharlie": "repo bbbbbb"}


def test_a_listed_repo_keeps_its_name_and_the_rest_keep_their_labels(tmp_path, monkeypatch):
    home = make_home(tmp_path, ["zqbravo"])
    assert labels(home, monkeypatch) == {
        "zqalpha": hash_label("zqalpha"), "zqbravo": "zqbravo", "zqcharlie": hash_label("zqcharlie")}


@pytest.mark.parametrize("allow", [None, "{not json", '{"zqalpha": true}', "[1, null]"])
def test_a_missing_or_corrupt_allow_list_names_nothing(tmp_path, monkeypatch, allow):
    home = make_home(tmp_path, allow)
    assert set(labels(home, monkeypatch).values()) == {hash_label(name) for name in PRIVATE}


def test_the_payloads_never_hold_an_unlisted_folder_name(tmp_path, monkeypatch):
    published = publish(make_home(tmp_path, ["zqbravo"]), monkeypatch)
    assert not any(name in published for name in ("zqalpha", "zqcharlie"))
    assert '"zqbravo"' in published
    assert f'"{hash_label("zqalpha")}"' in published and f'"{hash_label("zqcharlie")}"' in published


def test_with_no_allow_list_no_folder_name_is_in_the_payloads(tmp_path, monkeypatch):
    published = publish(make_home(tmp_path, None), monkeypatch)
    assert not any(name in published for name in PRIVATE)
    assert f'"{hash_label("zqcharlie")}"' in published


def test_an_unknown_key_stays_unidentified(tmp_path, monkeypatch):
    monkeypatch.setattr(looks_api, "HOME_DIR", str(make_home(tmp_path, [])))
    namer = looks_public.repo_namer({})
    assert namer("not-a-folder") == looks_public.UNKNOWN_REPO
    assert namer(os.path.join("x", "zqalpha")) == hash_label("zqalpha")


def test_an_allow_list_saved_with_a_utf8_bom_is_read(tmp_path, monkeypatch):
    home = make_home(tmp_path, [])
    (home / ".flowstate" / "public-repos.json").write_bytes(b"\xef\xbb\xbf" + b'["zqbravo"]')
    assert labels(home, monkeypatch)["zqbravo"] == "zqbravo"


def test_listing_a_repo_does_not_change_the_others_labels(tmp_path, monkeypatch):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    before = labels(make_home(tmp_path / "a", []), monkeypatch)
    after = labels(make_home(tmp_path / "b", ["zqbravo"]), monkeypatch)
    assert after["zqalpha"] == before["zqalpha"] and after["zqcharlie"] == before["zqcharlie"]


def test_two_folders_that_differ_only_in_case_are_never_named(tmp_path, monkeypatch):
    home = make_home(tmp_path, ["zqdelta"])
    (home / "Projects" / "ZqDelta").mkdir()
    (home / "Github" / "zqdelta").mkdir()
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home))
    assert looks_public.known_repos()["zqdelta"].startswith("repo ")


def test_a_listed_folder_shaped_like_a_label_cannot_collide_with_one(tmp_path, monkeypatch):
    home = make_home(tmp_path, ["repo 3"])
    (home / "Github" / "repo 3").mkdir()
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home))
    known = looks_public.known_repos()
    assert len(set(known.values())) == len(known)
    assert known["repo 3"] != "repo 3"


def test_a_tab_spelled_label_matches_the_label_shape():
    assert looks_public.LABEL_SHAPE.fullmatch("repo\t2")  # no folder: a tab is not a legal name on Windows


@pytest.mark.parametrize("name", ["repo 2", "repo  2"], ids=["nbsp", "two-spaces"])
def test_a_listed_folder_with_a_label_look_alike_spelling_is_published_as_a_neutral_label(tmp_path, monkeypatch, name):
    home = make_home(tmp_path, [name])
    (home / "Github" / name).mkdir()
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home))
    known = looks_public.known_repos()
    assert known[name] != name
    assert known[name] == hash_label(name)
    assert len(set(known.values())) == len(known)


def test_an_accented_entry_matches_a_folder_spelled_with_the_other_unicode_form(tmp_path, monkeypatch):
    home = make_home(tmp_path, ["Café"])  # precomposed in the allow-list
    (home / "Github" / "Café").mkdir()  # decomposed on disk
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home))
    assert list(looks_public.known_repos().values()).count("Café") == 1


def test_a_case_differing_entry_matches_its_folder(tmp_path, monkeypatch):
    home = make_home(tmp_path, ["ZQBRAVO"])
    assert labels(home, monkeypatch)["zqbravo"] == "zqbravo"


def test_a_listed_folder_named_like_the_unknown_repo_is_not_published_under_that_name(tmp_path, monkeypatch):
    home = make_home(tmp_path, [looks_public.UNKNOWN_REPO])
    (home / "Github" / looks_public.UNKNOWN_REPO).mkdir()
    monkeypatch.setattr(looks_api, "HOME_DIR", str(home))
    known = looks_public.known_repos()
    assert known[looks_public.UNKNOWN_REPO] != looks_public.UNKNOWN_REPO
    assert known[looks_public.UNKNOWN_REPO].startswith("repo ")
