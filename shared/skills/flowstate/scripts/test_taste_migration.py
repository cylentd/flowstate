"""#2100: import historical evidence without rewriting it or assigning a new seal."""
import hashlib
import json
from pathlib import Path

import pytest
from test_taste_correction import ORCHESTRATOR, REASON, store  # noqa: F401
from test_taste_gate import env, permit, run, shot  # noqa: F401
from test_taste_item_rounds import second_shot  # noqa: F401


def snapshot(path):
    return path.read_bytes(), path.stat().st_mtime_ns


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def record(run, capture, round_no, *extra):
    permit(capture.parent.parent)
    result = run("taste-record", "--verdict", "ITERATE", "--round", str(round_no), "--fix", "Improve spacing",
                 "--reviewer", "taste-reviewer", "--capture", str(capture), *extra)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def legacy(store, run, shot, env):
    record(run, shot, 1)
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    return sealed_entry([shot])


def sealed_entry(captures):
    return {"round": 1, "reviewer": "taste-reviewer", "scope": "full", "evidence_kind": "sealed_legacy_receipt",
            "captures": {str(path): digest(path.read_bytes()) for path in captures}}


def migrate(run, tmp_path, rounds, *flags, item="1", reason=REASON):
    manifest = tmp_path / "manifest.json"
    raw = json.dumps({"rounds": rounds}).encode()
    manifest.write_bytes(raw)
    return run("taste-migrate", "--item", item, "--manifest", str(manifest),
               "--manifest-sha256", digest(raw), "--reason", reason, *flags)


def assert_refused(store, invoke, error):
    before = snapshot(store)
    result = invoke()
    assert snapshot(store) == before, (result.returncode, result.stderr)
    assert result.returncode == 2 and error in result.stderr


def rollback(run, index="1"):
    return run("taste-migrate", "--item", "1", "--rollback", index, "--reason", "Corrected provenance")


def row(store):
    return json.loads(store.read_bytes())["items"][0]


def test_preview_is_read_only_and_shows_exact_counter(store, run, tmp_path, legacy):
    before = snapshot(store)
    result = migrate(run, tmp_path, [legacy], "--dry-run")
    assert result.returncode == 0, result.stderr
    plan = json.loads(result.stdout)
    assert plan["status"] == "planned" and plan["through_round"] == 1
    assert plan["prior_taste_rounds"] == {"present": False}
    assert snapshot(store) == before

def test_apply_and_retry_preserve_originals_and_history(store, run, tmp_path, legacy, shot):
    receipt = shot.with_name("taste.json")
    originals = snapshot(receipt), snapshot(shot)
    applied = migrate(run, tmp_path, [legacy])
    assert applied.returncode == 0, applied.stderr
    before = snapshot(store)
    retry = migrate(run, tmp_path, [legacy])
    assert retry.returncode == 0 and json.loads(retry.stdout)["status"] == "applied"
    assert snapshot(store) == before
    assert (snapshot(receipt), snapshot(shot)) == originals
    audit, = row(store)["taste_migrations"]
    assert audit["rounds"][0]["seal"] == json.loads(originals[0][0])["attest"]["seal"]

@pytest.mark.parametrize("prior", [{}, {"taste_rounds": 0}])
def test_rollback_restores_counter_shape_and_preserves_history(store, run, tmp_path, legacy, prior):
    data = json.loads(store.read_bytes())
    data["items"][0].update(prior)
    store.write_text(json.dumps(data), encoding="utf-8")
    assert migrate(run, tmp_path, [legacy]).returncode == 0
    assert (result := rollback(run)).returncode == 0, result.stderr
    assert {key: value for key, value in row(store).items() if key == "taste_rounds"} == prior
    audit, = row(store)["taste_migrations"]
    assert audit["reversal"]["reason"] == "Corrected provenance"

def test_rollback_refuses_after_a_new_review(store, run, tmp_path, legacy, second_shot):
    assert migrate(run, tmp_path, [legacy]).returncode == 0
    record(run, second_shot, 2, "--item", "1")
    assert_refused(store, lambda: rollback(run), "taste state changed")

@pytest.mark.parametrize("caller", ["", "thread:unregistered", "thread:other-orchestrator"])
@pytest.mark.parametrize("mode", ["apply", "preview", "rollback"])
def test_refuses_unauthorized_caller(store, run, tmp_path, legacy, env, caller, mode):
    data = json.loads(store.read_bytes())
    data["coordinators"][f"t3:{caller}"] = data["coordinators"][f"t3:{ORCHESTRATOR}"]
    if caller == "thread:other-orchestrator":
        store.write_text(json.dumps(data), encoding="utf-8")
    if mode == "rollback":
        assert migrate(run, tmp_path, [legacy]).returncode == 0
    env["T3CODE_THREAD_ID"] = caller
    before = snapshot(store)
    flags = ("--dry-run",) if mode == "preview" else ()
    result = rollback(run) if mode == "rollback" else migrate(run, tmp_path, [legacy], *flags)
    assert result.returncode != 0 and "may not migrate" in result.stderr
    assert snapshot(store) == before

@pytest.mark.parametrize(("change", "error"), [
    ({"round": True}, "positive integer"), ({"round": 0}, "positive integer"),
    ({"round": 2}, "receipt round"), ({"reviewer": "other"}, "receipt reviewer"),
    ({"captures": {}}, "capture hashes"), ({"scope": "narrow"}, "scope_note"),
])
def test_invalid_expected_evidence_cannot_write(store, run, tmp_path, legacy, change, error):
    assert_refused(store, lambda: migrate(run, tmp_path, [{**legacy, **change}]), error)

@pytest.mark.parametrize(("filename", "error"), [("now.png", "capture"), ("taste.json", "was not written")])
def test_tampered_original_cannot_write(store, run, tmp_path, legacy, shot, filename, error):
    if filename == "taste.json":
        receipt = shot.with_name(filename)
        data = json.loads(receipt.read_bytes())
        data["attest"]["seal"] = "tampered"
        receipt.write_text(json.dumps(data), encoding="utf-8")
    else:
        shot.write_bytes(b"changed")
    assert_refused(store, lambda: migrate(run, tmp_path, [legacy]), error)

@pytest.mark.parametrize("reverse_first", [False, True])
def test_seal_cannot_be_reused_on_another_item(store, run, tmp_path, legacy, reverse_first):
    assert run("add", "--repo", "alpha", "--title", "Another review").returncode == 0
    assert migrate(run, tmp_path, [legacy]).returncode == 0
    if reverse_first:
        assert rollback(run).returncode == 0
    assert_refused(store, lambda: migrate(run, tmp_path, [legacy], item="2"), "already migrated onto item #1")

def test_duplicate_rounds_cannot_write(store, run, tmp_path, legacy):
    assert_refused(store, lambda: migrate(run, tmp_path, [legacy, legacy]), "duplicate or unordered rounds")

def test_bound_receipt_cannot_be_migrated(store, run, tmp_path, env, shot):
    record(run, shot, 1, "--item", "1")
    assert run("add", "--repo", "alpha", "--title", "Another review").returncode == 0
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    assert_refused(store, lambda: migrate(run, tmp_path, [sealed_entry([shot])], item="2"), "already bound to an item")

def imported_round(tmp_path, number, verdict, scope, count):
    folder = tmp_path / f"review-{number}"
    folder.mkdir()
    captures = {}
    for index in range(count):
        capture = folder / f"screen-{index}.png"
        capture.write_bytes(f"synthetic capture {number}/{index}".encode())
        captures[str(capture)] = digest(capture.read_bytes())
    summary = folder / "summary.md"
    report = f"{verdict} · {scope} review" + (" · Retained controls only" if scope == "narrow" else "")
    summary.write_text(report, encoding="utf-8")
    entry = {"round": number, "reviewer": "visual-reviewer", "scope": scope, "captures": captures,
             "evidence_kind": "imported_attempt_evidence", "attempt": f"review-{number}", "reported_verdict": verdict,
             "report_sha256": digest(report.encode()), "summary": {"path": str(summary), "sha256": digest(report.encode())}}
    return entry, report

@pytest.fixture
def sealed_with_attempt(store, run, shot):
    captures = [shot, *(shot.with_name(f"screen-{index}.png") for index in range(7))]
    for capture in captures[1:]:
        capture.write_bytes(capture.name.encode())
    args = [value for capture in captures[1:] for value in ("--capture", str(capture))]
    record(run, shot, 1, "--fix", "Shows only a flat disc, no bubble or Skip, so narrow it.", *args)
    report = "ITERATE · full review. Shows only a flat disc, no bubble or Skip, so narrow it. Fix 1 is resolved on desktop only."
    return dict(sealed_entry(captures), attempt="review-1", report_sha256=digest(report.encode())), report

@pytest.fixture
def chain(store, tmp_path, env, sealed_with_attempt):
    first, report_one = sealed_with_attempt
    second, report_two = imported_round(tmp_path, 2, "ITERATE", "full", 8)
    third, report_three = imported_round(tmp_path, 3, "PASS", "narrow", 4)
    third["scope_note"] = "Retained controls only"
    data = json.loads(store.read_bytes())
    data["attempts"] = {f"review-{i}": {"item": 1, "expected": {"scope": "alpha"}, "outcome": "closed",
                                       "delivered": "2026-01-01T00:00:00Z", "report": report}
                        for i, report in enumerate((report_one, report_two, report_three), 1)}
    store.write_text(json.dumps(data), encoding="utf-8")
    env["T3CODE_THREAD_ID"] = ORCHESTRATOR
    return [first, second, third]

def test_mixed_three_round_chain_preserves_proof_kind_and_narrow_pass(store, run, tmp_path, chain, second_shot):
    result = migrate(run, tmp_path, chain)
    assert result.returncode == 0, result.stderr
    sealed, second, third = json.loads(result.stdout)["rounds"]
    assert (sealed["evidence_kind"], sealed["verdict"], len(sealed["captures"])) == ("sealed_legacy_receipt", "ITERATE", 8)
    assert (second["evidence_kind"], second["reported_verdict"], len(second["captures"])) == ("imported_attempt_evidence", "ITERATE", 8)
    assert (third["evidence_kind"], third["reported_verdict"], len(third["captures"])) == ("imported_attempt_evidence", "PASS", 4)
    assert "seal" not in second and "seal" not in third and "taste" not in row(store)
    assert (third["scope"], third["scope_note"]) == ("narrow", "Retained controls only")
    record(run, second_shot, 4, "--item", "1")

QA_REPORTS = (
    "case-1966-review2 taste-reviewer round 2: ITERATE (8/8 PNGs viewed, <path>). read-only.\n"
    "PASS criteria: spacing;\nFAIL 1 hierarchy.\nFAIL 2 contrast (outcome still fails).\n"
    "FAIL 3 bubble+Skip. Round 1 fix 3 unresolved.\nFIX 4 position.\nRESIDUAL 5 motion. Boss face never in frame.\n"
    "RECEIPT NOT WRITTEN: taste-record refused '--round 2' with and without '--item 1966': "
    "round 1 receipt lives in another folder (<path>/taste.json) with no item tag. Did not fake round 1.",
    "Visual PASS for #1966 retained controls only at c11a354da0dc521ab5d61db6a213f0c672dede8c. "
    "Receipt BLOCKED.\n<path>/\nBoth sizes: no visible clipping. No scoped fixes.\n"
    "No paired staging reference or motion evidence. World labels outside scope.\n"
    "taste-record --item 1966 --round 3 refused: round must be 1 here. Earlier receipt at <path>/taste.json.",
)


@pytest.fixture
def qa_chain(store, chain):
    data = json.loads(store.read_bytes())
    chain[-1]["scope"] = "narrowed"
    for entry, outcome, report in zip(chain[1:], ("failed", "accepted"), QA_REPORTS):
        names = [Path(path).name for path in entry["captures"]]
        labels = [Path(name).stem for name in names]
        qa = dict(fixture="synthetic", folder="<path>", expectedCaptures=labels, passedCaptures=labels,
                  pngs=names, failures=[], results=[])
        path = Path(entry["summary"]["path"]).with_name("capture-summary.json")
        path.write_text(json.dumps(qa), encoding="utf-8")
        entry.update(summary=dict(path=str(path), sha256=digest(path.read_bytes())), report_sha256=digest(report.encode()))
        data["attempts"][entry["attempt"]].update(outcome=outcome, report=report)
    store.write_text(json.dumps(data), encoding="utf-8")
    return chain


def test_1966_qa_chain_dry_run(store, run, tmp_path, qa_chain):
    before = snapshot(store)
    result = migrate(run, tmp_path, qa_chain, "--dry-run")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["through_round"] == 3
    assert snapshot(store) == before


def list_pngs(entry, pngs):
    path = Path(entry["summary"]["path"])
    qa = dict(json.loads(path.read_bytes()), pngs=pngs)
    path.write_text(json.dumps(qa), encoding="utf-8")
    entry["summary"]["sha256"] = digest(path.read_bytes())


DESKTOP_PNGS = ["screen-0.png", "screen-1.png", "screen-2.png", "screen-3.png"]


@pytest.mark.parametrize("pngs", [DESKTOP_PNGS, [*DESKTOP_PNGS, "screen-0.png"]], ids=["listed_once", "listed_twice"])
def test_qa_duplicate_capture_basenames_cannot_write(store, run, tmp_path, qa_chain, pngs):
    mobile = tmp_path / "review-3" / "mobile" / "screen-0.png"
    mobile.parent.mkdir()
    mobile.write_bytes(b"synthetic mobile capture")
    qa_chain[2]["captures"][str(mobile)] = digest(mobile.read_bytes())
    list_pngs(qa_chain[2], pngs)
    assert_refused(store, lambda: migrate(run, tmp_path, qa_chain), "QA capture coverage")


def test_qa_png_listed_twice_cannot_write(store, run, tmp_path, qa_chain):
    list_pngs(qa_chain[2], [*DESKTOP_PNGS, "screen-0.png"])
    assert_refused(store, lambda: migrate(run, tmp_path, qa_chain), "QA capture coverage")


@pytest.mark.parametrize(("field", "value", "error"), [
    ("attempt", "missing", "delivered to item"), ("report_sha256", "0" * 64, "report digest"),
    ("summary", {"path": "missing", "sha256": "0" * 64}, "summary"),
])
def test_imported_attempt_must_match_delivered_proof(store, run, tmp_path, chain, field, value, error):
    chain[1][field] = value
    assert_refused(store, lambda: migrate(run, tmp_path, chain), error)


@pytest.mark.parametrize(("field", "value", "error"), [
    ("reported_verdict", "ITERATE", "reported verdict"), ("scope", "full", "full scope"),
    ("scope_note", "All screens and controls", "scope note"),
])
def test_manifest_cannot_invent_verdict_or_broaden_scope(store, run, tmp_path, chain, field, value, error):
    chain[2][field] = value
    assert_refused(store, lambda: migrate(run, tmp_path, chain), error)


NARROW_PASS = "PASS · narrow review · Retained controls only"
FULL_PASS = "PASS · full review"
NEGATED_FULL = "PASS for retained controls. This was not a full review."


def set_sources(store, entry, report, summary):
    entry["report_sha256"] = digest(report.encode())
    entry["summary"]["sha256"] = digest(summary.encode())
    Path(entry["summary"]["path"]).write_bytes(summary.encode())
    data = json.loads(store.read_bytes())
    data["attempts"][entry["attempt"]]["report"] = report
    store.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("wording", ["Full Taste Review", "Scope: FULL", "All Surfaces"])
def test_full_scope_accepts_affirmative_wording_in_both_sources(store, run, tmp_path, chain, wording):
    report = f"Verdict: iterate. {wording}."
    set_sources(store, chain[1], report, report)
    result = migrate(run, tmp_path, chain)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["rounds"][1]["scope"] == "full"


@pytest.mark.parametrize("source", [0, 1], ids=["report", "summary"])
@pytest.mark.parametrize("suffix", (
    "Scope: narrow. Checkout was not reviewed.", "Scope: desktop only.", "Scope is narrow.", "Checkout was never reviewed.", "The review covered desktop only."))
def test_full_scope_iterate_contradiction_cannot_write(store, run, tmp_path, chain, source, suffix):
    sources = ["ITERATE · full review."] * 2
    sources[source] += " " + suffix
    set_sources(store, chain[1], *sources)
    assert_refused(store, lambda: migrate(run, tmp_path, chain), "full scope cannot have scope limits")


@pytest.mark.parametrize(("report", "summary", "scope", "note", "error"), [
    *((*sources, "full", "full review", "full scope") for suffix in (
        ". Checkout was skipped.", ". Mobile was unreviewed.", ". Mobile was not reviewed.", " (desktop-only).",
    ) for sources in ((FULL_PASS + suffix, FULL_PASS + "."), (FULL_PASS + ".", FULL_PASS + suffix))),
    (NEGATED_FULL, NEGATED_FULL, "full", "full review", "full scope"),
    (FULL_PASS, NEGATED_FULL, "full", "full review", "full scope"),
    (FULL_PASS, FULL_PASS, "full", "not a full review", "full scope"),
    *((report, summary, "narrow", "Retained controls only", "reported verdict") for report, summary in (
        (NARROW_PASS, "Retained controls only."), ("ITERATE · Retained controls only", NARROW_PASS),
        ("PASS · Retained controls only. Verdict deferred.", NARROW_PASS),
    )),
    ("PASS · Retained controls only", "PASS · Retained controls only", "narrow", "Retained controls", "scope note"),
])
def test_inconsistent_historical_evidence_cannot_write(store, run, tmp_path, chain, report, summary, scope, note, error):
    assert_inconsistent_evidence_refused(store, run, tmp_path, chain, report, summary, scope, note, error)


def assert_inconsistent_evidence_refused(store, run, tmp_path, chain, report, summary, scope, note, error):
    chain[-1].update(scope=scope, scope_note=note)
    set_sources(store, chain[-1], report, summary)
    assert_refused(store, lambda: migrate(run, tmp_path, chain), error)


def test_partial_sealed_capture_set_cannot_write(store, run, tmp_path, chain, shot):
    del chain[0]["captures"][str(shot)]
    assert_refused(store, lambda: migrate(run, tmp_path, chain), "every capture")


@pytest.mark.parametrize("source", [0, 1], ids=["report", "summary"])
@pytest.mark.parametrize(("wording", "scope", "note", "error"), [
    ("PASS · full review. Checkout was left out.", "full", "full review", "full scope"),
    ("PASS for retained controls only. Verdict: blocked.", "narrow", "Retained controls only", "reported verdict"),
    ("PASS for retained controls only. PASS has been rescinded.", "narrow", "Retained controls only", "reported verdict"),
    ("PASS for retained controls only. PASS is a placeholder.", "narrow", "Retained controls only", "reported verdict"),
    ("PASS for retained controls only. The PASS is no longer valid.", "narrow", "Retained controls only", "reported verdict"),
    ("PASS for retained controls only. This review is no longer valid.", "narrow", "Retained controls only", "reported verdict"),
    ("PASS for retained controls only. See the pass above.", "narrow", "Retained controls only", "reported verdict"),
    ("PASS for retained controls only. \nVerdict: iterate.", "narrow", "Retained controls only", "reported verdict"),
    ("Review pending. Retained controls only.", "narrow", "Retained controls only", "reported verdict"),
])
def test_round_three_blockers_cannot_write(store, run, tmp_path, chain, source, wording, scope, note, error):
    sources = [NARROW_PASS if scope == "narrow" else FULL_PASS + "."] * 2
    sources[source] = wording
    assert_inconsistent_evidence_refused(store, run, tmp_path, chain, *sources, scope, note, error)


def test_gap_in_verified_rounds_cannot_write(store, run, tmp_path, chain):
    assert_refused(store, lambda: migrate(run, tmp_path, [chain[0], chain[2]]), "consecutive starting at 1")


def test_unpinned_manifest_cannot_write(store, run, tmp_path, legacy):
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"rounds": [legacy]}), encoding="utf-8")
    assert_refused(store, lambda: run("taste-migrate", "--item", "1", "--manifest", str(manifest),
                                    "--manifest-sha256", "0" * 64, "--reason", REASON), "manifest digest does not match")
