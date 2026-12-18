"""Unit tests for landing ticket validation, ordering and attempt outcomes."""
import json
from pathlib import Path

import pytest

import land_queue_core as core
from land_queue_core import (
    AttemptResult, AttemptState, Status, advance, queue_key, review_failure, validate_ticket,
)


PATCH = "a" * 40
OTHER_PATCH = "b" * 40


@pytest.fixture
def ticket():
    return {
        "version": 1,
        "ticket_id": "task-1764",
        "created_at": "2026-12-16T01:00:00Z",
        "lead": "t3:lead",
        "head": "c" * 40,
        "base": "d" * 40,
        "patch_id": PATCH,
        "diff_sha256": "e" * 64,
        "scope": "demo-app",
        "builder_attempt": "1764-u4-f",
        "review_attempt": "1764-u4-r",
        "builder_provider": "claude",
        "verdict": {"verdict": "pass", "provider": "codex", "patch_id": PATCH, "by": "reviewer"},
    }


@pytest.fixture(scope="module")
def schema():
    path = Path(__file__).with_name("land_ticket.schema.json")
    return json.loads(path.read_text(encoding="utf-8"))


def test_schema_required_fields_match_runtime(schema):
    assert set(schema["required"]) == core.TICKET_FIELDS
    assert set(schema["$defs"]["verdict"]["required"]) == core.VERDICT_FIELDS


def test_schema_optional_fields_match_runtime(schema):
    assert set(schema["properties"]) - set(schema["required"]) == core.OPTIONAL_TICKET_FIELDS


@pytest.mark.parametrize("value", [77, 1])
def test_owner_yes_reference_is_optional_and_accepted(ticket, value):
    assert validate_ticket(dict(ticket, owner_yes=value)) is None


@pytest.mark.parametrize("field, value", [
    ("owner_yes", 0), ("owner_yes", "77"), ("owner_yes", True), ("diff_sha256", "e" * 63),
    ("scope", " "), ("builder_attempt", ""), ("review_attempt", None),
])
def test_wrong_authority_field_is_rejected(ticket, field, value):
    with pytest.raises(ValueError, match=field):
        validate_ticket(dict(ticket, **{field: value}))


def test_unknown_ticket_field_is_rejected(ticket):
    with pytest.raises(ValueError, match="unknown fields"):
        validate_ticket(dict(ticket, yes=True))


def test_schema_enums_match_runtime(schema):
    definitions = schema["$defs"]

    assert set(definitions["provider"]["enum"]) == set(core.PROVIDERS)
    assert schema["properties"]["builder_provider"]["$ref"] == "#/$defs/provider"
    assert definitions["verdict"]["properties"]["provider"]["$ref"] == "#/$defs/provider"
    assert set(definitions["verdict"]["properties"]["verdict"]["enum"]) == set(core.VERDICTS)
    assert schema["properties"]["version"]["const"] == core.TICKET_VERSION


def test_runtime_owns_calendar_validation(schema, ticket):
    timestamp = schema["properties"]["created_at"]
    ticket["created_at"] = "2026-02-30T01:00:00Z"

    assert "application validates calendar dates" in timestamp.get("$comment", "")
    with pytest.raises(ValueError, match="created_at must be a valid UTC timestamp"):
        validate_ticket(ticket)


def test_complete_ticket_is_valid(ticket):
    assert validate_ticket(ticket) is None


@pytest.mark.parametrize("field, value", [
    ("version", True), ("ticket_id", "../task"), ("created_at", "2026-02-30T01:00:00Z"),
    ("head", "refs/heads/main"), ("base", "HEAD"), ("lead", "  "), ("patch_id", ""),
    ("builder_provider", "anthropic"), ("verdict", None),
])
def test_wrong_field_value_is_rejected(ticket, field, value):
    with pytest.raises(ValueError, match=field):
        validate_ticket(dict(ticket, **{field: value}))


def test_missing_verdict_is_rejected_at_admission(ticket):
    del ticket["verdict"]

    with pytest.raises(ValueError, match="verdict"):
        validate_ticket(ticket)


def test_queue_orders_by_timestamp_then_ticket_id(ticket):
    later = dict(ticket, ticket_id="0", created_at="2026-12-16T01:00:00.001Z")
    oldest_b = dict(ticket, ticket_id="b")
    oldest_a = dict(ticket, ticket_id="a", created_at="2026-12-16T01:00:00.000Z")

    assert sorted([later, oldest_b, oldest_a], key=queue_key) == [oldest_a, oldest_b, later]


@pytest.mark.parametrize("changes", [
    {"provider": "claude"}, {"provider": "anthropic"}, {"verdict": "fail"},
    {"patch_id": OTHER_PATCH}, {"by": " "},
])
def test_unusable_review_returns_invalid_verdict(ticket, changes):
    ticket["verdict"].update(changes)

    assert review_failure(ticket, PATCH, patch_bytes_unchanged=True) is AttemptResult.INVALID_VERDICT


def test_missing_review_returns_missing_verdict(ticket):
    del ticket["verdict"]

    assert review_failure(ticket, PATCH, patch_bytes_unchanged=True) is AttemptResult.MISSING_VERDICT


@pytest.mark.parametrize("changes", [
    {"builder_provider": "anthropic"}, {"version": 2}, {"head": "HEAD"}, {"lead": None},
])
def test_review_validation_rejects_invalid_ticket_fields(ticket, changes):
    invalid_ticket = dict(ticket, **changes)

    assert review_failure(invalid_ticket, PATCH, patch_bytes_unchanged=True) is AttemptResult.INVALID_VERDICT


def test_verdict_must_match_recomputed_patch_id(ticket):
    assert review_failure(ticket, OTHER_PATCH, patch_bytes_unchanged=True) is AttemptResult.CHANGED_BYTES


def test_equal_patch_ids_cannot_hide_changed_patch_bytes(ticket):
    assert review_failure(ticket, PATCH, patch_bytes_unchanged=False) is AttemptResult.CHANGED_BYTES


def test_independent_pass_on_the_same_patch_allows_attempt(ticket):
    assert review_failure(ticket, PATCH, patch_bytes_unchanged=True) is None


def test_third_lost_push_race_bounces_with_exhaustion_reason():
    first = advance(AttemptState(), AttemptResult.LOST_PUSH_RACE)
    second = advance(first, AttemptResult.LOST_PUSH_RACE)
    third = advance(second, AttemptResult.LOST_PUSH_RACE)

    assert first == AttemptState(1, Status.RETRY, AttemptResult.LOST_PUSH_RACE)
    assert second == AttemptState(2, Status.RETRY, AttemptResult.LOST_PUSH_RACE)
    assert third.attempts == 3
    assert third.status is Status.BOUNCED
    assert third.result.value == "push_race_exhausted"


@pytest.mark.parametrize("result", [
    AttemptResult.CONFLICT, AttemptResult.CHANGED_BYTES, AttemptResult.GATE_FAILURE,
    AttemptResult.MISSING_VERDICT, AttemptResult.INVALID_VERDICT, "outcome_unknown",
])
def test_bounce_stops_retry_and_retains_reason(result):
    state = advance(AttemptState(), AttemptResult.LOST_PUSH_RACE)

    assert advance(state, result) == AttemptState(2, Status.BOUNCED, result)


def test_success_can_land_on_the_third_attempt():
    state = AttemptState(2, Status.RETRY, AttemptResult.LOST_PUSH_RACE)

    assert advance(state, AttemptResult.LANDED) == AttemptState(3, Status.LANDED, AttemptResult.LANDED)


@pytest.mark.parametrize("state", [
    AttemptState(1, Status.LANDED, AttemptResult.LANDED),
    AttemptState(1, Status.BOUNCED, AttemptResult.CONFLICT),
])
def test_terminal_states_refuse_another_attempt(state):
    with pytest.raises(ValueError, match="cannot advance"):
        advance(state, AttemptResult.LOST_PUSH_RACE)


@pytest.mark.parametrize("state", [
    AttemptState(1, Status.READY),
    AttemptState(0, Status.READY, AttemptResult.LANDED),
    AttemptState(0, Status.RETRY, AttemptResult.LOST_PUSH_RACE),
    AttemptState(1, Status.RETRY, AttemptResult.GATE_FAILURE),
    AttemptState(1, Status.RETRY),
    AttemptState(1.5, Status.RETRY, AttemptResult.LOST_PUSH_RACE),
    AttemptState(True, Status.RETRY, AttemptResult.LOST_PUSH_RACE),
    AttemptState(3, Status.RETRY, AttemptResult.LOST_PUSH_RACE),
])
def test_inconsistent_attempt_states_are_rejected(state):
    with pytest.raises(ValueError, match="cannot advance"):
        advance(state, AttemptResult.LOST_PUSH_RACE)


def test_exhaustion_cannot_be_reported_as_a_single_attempt_outcome():
    with pytest.raises(ValueError, match="derived result"):
        advance(AttemptState(), "push_race_exhausted")


def test_unknown_attempt_result_is_rejected():
    with pytest.raises(ValueError, match="not a valid AttemptResult"):
        advance(AttemptState(), "timeout")
