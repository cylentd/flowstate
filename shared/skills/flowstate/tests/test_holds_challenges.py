"""Structured holds in the shared eligibility check, and the one-round challenge protocol."""
import json

import pytest
from _ea_helpers import OTHER_SHA, SHA, STALE, UNAUTHORIZED, WORDS, portfolio, release_ready  # noqa: F401

OPERATIONAL = ("--tier", "operational", "--reason", "Quota wall", "--evidence", "HTTP 429 at 10:02")
OWNER = ("--tier", "owner-constraint", "--reason", "Wait for the demo", "--evidence", "msg-7")
IDLE = 6  # idle-check's exit code when a live Lead has work it could pull.


@pytest.fixture
def ready(portfolio):  # noqa: F811
    """The portfolio with one queued item the Lead of `app` should pull."""
    portfolio.ready = portfolio.ok("add", "--repo", "app", "--title", "Ready work")
    assert portfolio("idle-check").code == IDLE
    return portfolio


def place(world, *args, thread="orch"):
    return json.loads(world.ok("hold", *args, thread=thread))["id"]


def test_filtered_holds_use_the_canonical_scope(ready):
    wanted = place(ready, "--repo", "app", *OWNER)
    place(ready, "--repo", "other", *OPERATIONAL, thread="rogue")
    assert [row["id"] for row in json.loads(ready.ok("holds", "--repo", "APP"))] == [wanted]


@pytest.mark.parametrize("tier", [OPERATIONAL, OWNER], ids=["operational", "owner"])
@pytest.mark.parametrize("target", ["item", "scope"])
def test_a_hold_stops_self_pull_and_starts_until_it_is_lifted(ready, tier, target):
    where = ("--item", ready.ready) if target == "item" else ("--repo", "app")
    hold = place(ready, *where, *tier)
    assert ready("idle-check").code == 0
    started = ready("set", ready.ready, "--state", "running", thread="lead")
    assert started.code == 2 and hold in started.err
    ready.ok("hold-lift", hold, "--reason", "Released")
    assert ready("idle-check").code == IDLE


def test_a_held_scope_takes_no_new_running_item(ready):
    hold = place(ready, "--repo", "app", *OWNER)
    added = ready("add", "--repo", "app", "--title", "Sneak in", "--state", "running", thread="lead")
    assert (added.code, hold in added.err) == (2, True)


def test_an_operational_hold_always_expires(ready):
    hold = place(ready, "--repo", "app", *OPERATIONAL)
    assert ready.data()["holds"][hold]["until"]
    ready.edit(lambda data: data["holds"][hold].update(until=STALE))
    assert ready("idle-check").code == IDLE


def test_an_owner_constraint_ignores_expiry_and_refuses_one(ready):
    assert ready("hold", "--repo", "app", *OWNER, "--until", "2099-01-01T00:00:00Z", thread="orch").code == 2
    hold = place(ready, "--repo", "app", *OWNER)
    ready.edit(lambda data: data["holds"][hold].update(until=STALE))
    assert ready("idle-check").code == 0


@pytest.mark.parametrize("thread", ["orch", "ea"])
def test_an_agent_cannot_release_an_owner_constraint_by_itself(ready, thread):
    hold = place(ready, "--repo", "app", *OWNER, thread="ea")
    ready.refused("hold-lift", hold, "--reason", "Looks fine", thread=thread)


def test_the_ea_releases_an_owner_constraint_with_the_users_words(ready):
    hold = place(ready, "--repo", "app", *OWNER)
    ready.ok("hold-lift", hold, "--reason", "Demo done", "--owner-quote", "Go ahead", *WORDS, thread="ea")
    lifted = ready.data()["holds"][hold]["lifted"]
    assert (lifted["by"], lifted["quote"], lifted["message"]) == ("t3:ea", "Go ahead", "msg-1")


def test_one_message_releases_one_owner_constraint(ready):
    first, second = (place(ready, "--repo", "app", *OWNER) for _ in range(2))
    words = ("--reason", "Done", "--owner-quote", "Lift the first", *WORDS)
    ready.ok("hold-lift", first, *words, thread="ea")
    ready.refused("hold-lift", second, *words, thread="ea")


def test_lifting_a_hold_waives_no_other_gate(portfolio):  # noqa: F811
    gate = portfolio.ok("add", "--repo", "app", "--title", "Play it", "--gate", "play")
    item = portfolio.ok("add", "--repo", "app", "--title", "After", "--after", gate)
    hold = place(portfolio, "--item", item, *OPERATIONAL)
    portfolio.ok("hold-lift", hold, "--reason", "Done", thread="orch")
    assert "play gate" in portfolio("set", item, "--state", "running", thread="lead").err


def test_a_held_scope_is_not_reported_stuck(portfolio):  # noqa: F811
    item = portfolio.ask()
    portfolio.edit(lambda data: (data["conductors"]["app"].update(last_activity="2026-12-01T00:00:00Z"),
                                 next(i for i in data["items"] if i["id"] == int(item)).update(updated="2026-12-01T00:00:00Z")))
    assert "stuck" in portfolio("idle-check").out
    place(portfolio, "--repo", "app", *OWNER)
    assert portfolio("idle-check").code == 0


def test_a_hold_follows_its_key_through_a_rekey(ready):
    place(ready, "--repo", "app", *OWNER)
    ready.ok("rekey", "--from", "app", "--to", "renamed")
    ready.ok("rekey", "--from", "renamed", "--to", "app")
    assert ready("idle-check").code == 0


@pytest.mark.parametrize("command", ["move", "rekey-item", "rekey-then-move"])
def test_uppercase_legacy_item_cannot_leave_its_held_scope(ready, command):
    place(ready, "--repo", "app", *OWNER)
    ready.edit(lambda data: data["items"][0].update(repo="APP"))
    if command == "rekey-then-move":
        ready.ok("rekey", "--from", "APP", "--to", "renamed")
        assert ready.item(ready.ready)["repo"] == "renamed"
    before = ready.path.read_bytes()
    args = ("rekey", "--from", "app", "--item", ready.ready, "--to", "temp") if command == "rekey-item" else (
        "move", ready.ready, "--repo", "temp")
    done = ready(*args)
    assert (done.code, "the user's hold h1" in done.err, ready.path.read_bytes() == before) == (2, True, True)


def test_rekey_cannot_detach_an_alias_from_its_held_scope(ready):
    place(ready, "--repo", "app", *OWNER)
    ready.edit(lambda data: data.update(aliases={"old-app": "app"}))
    ready.edit(lambda data: data["items"][0].update(repo="OLD-APP"))
    before = ready.path.read_bytes()
    done = ready("rekey", "--from", "old-app", "--to", "temp", thread="lead")
    assert (done.code, "alias of app" in done.err, ready.path.read_bytes() == before) == (2, True, True)


# ---- migration -----------------------------------------------------------------------------------

@pytest.fixture
def legacy(portfolio):  # noqa: F811
    """Holds as they were kept before: a scope flag, an item flag and prose in two notes."""
    for title in ("Flagged", "Owner prose", "Quota prose", "Plain"):
        portfolio.ok("add", "--repo", "app", "--title", title)

    def mark(data):
        data["conductors"]["app"]["paused"] = True
        flagged, prose, quota, _ = data["items"]
        flagged["hold"] = "until the demo"
        prose["note"] = "Owner: do not start before Friday"
        quota["note"] = "Paused, Codex quota resets at 9"
    portfolio.edit(mark)
    return portfolio


def test_migration_previews_without_writing_then_keeps_every_owner_constraint(legacy):
    before = legacy.path.read_bytes()
    previewed = {row["source"]: row["tier"] for row in json.loads(legacy.ok("holds-migrate", thread="orch"))}
    assert legacy.path.read_bytes() == before
    assert previewed == {"scope:app": "owner-constraint", "item:1": "owner-constraint",
                         "item:2": "owner-constraint", "item:3": "operational"}


@pytest.mark.parametrize("flags", [{"held": "quota", "hold": "Owner: do not start"}, {"held": "quota", "paused": True},
                                   {"held": "quota; hold until Sam approves"}, {"held": "quota, waiting for the demo"}])
def test_migration_keeps_an_owner_constraint_beside_a_capacity_flag(portfolio, flags):  # noqa: F811
    portfolio.edit(lambda data: data["conductors"]["app"].update(flags))
    placed, = json.loads(portfolio.ok("holds-migrate", "--apply", thread="orch"))
    assert (placed["tier"], placed["until"]) == ("owner-constraint", None)
    assert all(text in placed["reason"] for text in flags.values() if isinstance(text, str))


def test_migration_runs_once_and_leaves_one_record_deciding(legacy):
    assert len(json.loads(legacy.ok("holds-migrate", "--apply", thread="orch"))) == 4
    assert json.loads(legacy.ok("holds-migrate", "--apply", thread="orch")) == []
    data = legacy.data()
    assert "paused" not in data["conductors"]["app"] and "hold" not in data["items"][0]
    assert legacy("idle-check").code == 0


@pytest.mark.parametrize("command", [
    ("hello", "--repo", "app", "--session", "t3:lead"),
    ("hello", "--repo", "app", "--session", "t3:next"),
    ("launch", "--repo", "app", "--by", "t3:orch", "--to", "t3:next", "--replace", "--note", "Rotate"),
    ("handoff", "--from", "t3:lead", "--to", "t3:next", "--note", "Rotate"),
])
def test_registration_changes_keep_every_legacy_hold_until_migration(ready, command):
    ready.edit(lambda data: data["conductors"]["app"].update(held="quota", hold="Owner: do not start", paused=True))
    ready.ok(*command)
    assert ready("idle-check").code == 0
    hold, = json.loads(ready.ok("holds-migrate", "--apply"))
    assert (hold["tier"], hold["reason"]) == (
        "owner-constraint", "quota scope:app was marked held Owner: do not start")


# ---- challenge and override ----------------------------------------------------------------------

def challenge(item, ref="bench.json", candidate=SHA, conflict="Adds 40 ms"):
    return ("challenge", item, "--decision-id", "d1", "--conflict", conflict, "--evidence", "p95 140 ms",
            "--alternative", "Cache it", "--override-cost", "Slower start", "--evidence-ref", ref, "--candidate", candidate)


def test_an_open_challenge_fits_six_lines_and_stops_no_work(ready):
    sent = ready.ok(*challenge(ready.ready), thread="orch")
    assert len(sent.splitlines()) <= 6 and "Measured evidence: p95 140 ms [bench.json]" in sent
    assert ready("idle-check").code == IDLE
    ready.ok("set", ready.ready, "--state", "running", thread="lead")


def test_repeating_a_challenge_writes_and_sends_nothing(ready):
    ready.ok(*challenge(ready.ready), thread="orch")
    before = ready.path.read_bytes()
    assert "already open" in ready.ok(*challenge(ready.ready, conflict="Reworded"), thread="orch")
    assert ready.path.read_bytes() == before


def test_an_override_settles_in_one_round_and_only_new_evidence_or_commit_reopens(ready):
    ready.ok(*challenge(ready.ready), thread="orch")
    ready.refused("override", "d1", "--reason", "I agree with me", thread="orch")
    ready.ok("override", "d1", "--reason", "Ship date wins", thread="ea")
    assert "already override-confirmed" in ready.ok(*challenge(ready.ready), thread="orch")
    ready.ok(*challenge(ready.ready, candidate=OTHER_SHA), thread="orch")
    row = ready.data()["challenges"]["d1"]
    assert (row["status"], len(row["history"])) == ("open", 1)


def test_leaving_out_the_commit_does_not_reopen_a_settled_challenge(ready):
    ready.ok(*challenge(ready.ready), thread="orch")
    ready.ok("override", "d1", "--reason", "Ship date wins", thread="ea")
    without_commit = challenge(ready.ready)[:-2]
    assert "already override-confirmed" in ready.ok(*without_commit, thread="orch")


def test_first_candidate_sets_a_silent_baseline_for_a_settled_challenge(ready):
    ready.ok(*challenge(ready.ready)[:-2], thread="orch")
    ready.ok("override", "d1", "--reason", "Ship date wins", thread="ea")
    assert "already override-confirmed" in ready.ok(*challenge(ready.ready), thread="orch")
    settled = ready.data()["challenges"]["d1"]
    assert (settled["candidate"], settled["status"]) == (SHA, "override-confirmed")
    assert "Challenge d1" in ready.ok(*challenge(ready.ready, candidate=OTHER_SHA), thread="orch")
    reopened = ready.data()["challenges"]["d1"]
    assert (reopened["candidate"], reopened["status"]) == (OTHER_SHA, "open")
    assert reopened["history"] == [{key: value for key, value in settled.items() if key != "history"}]


@pytest.mark.usefixtures("release_ready")
def test_a_challenge_is_about_the_commit_the_item_decides(portfolio):  # noqa: F811
    item = portfolio.ask("--decision", "prod-release", "--candidate", SHA)
    assert portfolio(*challenge(item, candidate=OTHER_SHA), thread="orch").code == 2
    portfolio.ok(*challenge(item)[:-2], thread="orch")
    portfolio.ok("override", "d1", "--reason", "Go", thread="ea")
    assert "already override-confirmed" in portfolio.ok(*challenge(item), thread="orch")


def test_a_challenge_to_the_user_needs_the_users_words(ready):
    ready.ok(*challenge(ready.ready), thread="ea")
    ready.refused("override", "d1", "--reason", "Decided", thread="ea")
    ready.ok("override", "d1", "--reason", "Decided", "--owner-quote", "Do it anyway", *WORDS, thread="ea")


@pytest.mark.usefixtures("release_ready")
def test_an_override_never_approves_a_hard_gate(portfolio):  # noqa: F811
    item = portfolio.ask("--decision", "prod-release", "--candidate", SHA)
    portfolio.ok(*challenge(item), thread="orch")
    portfolio.ok("override", "d1", "--reason", "Go", thread="ea")
    assert portfolio("owner-approval", item, "--candidate", SHA).code == UNAUTHORIZED
    assert portfolio.item(item)["state"] == "needs-david"


def test_a_challenge_field_is_one_line(ready):
    done = ready(*challenge(ready.ready, conflict="one\ntwo"), thread="orch")
    assert done.code == 2 and "--conflict must be one line" in done.err


def test_a_decision_id_is_one_line(ready):
    done = ready(*(("d1\nmore" if arg == "d1" else arg) for arg in challenge(ready.ready)), thread="orch")
    assert done.code == 2 and "--decision-id must be one line" in done.err
