"""Read-only verification of historical taste receipts and pinned attempt evidence."""
import hashlib
import json
import re
from pathlib import Path, PureWindowsPath

from .scope_keys import canon
from .taste_receipt import RECEIPT_NAME, VERDICTS, file_hash, refuse, unique_fields, verified_receipt

SEALED = "sealed_legacy_receipt"
IMPORTED = "imported_attempt_evidence"
COMMON = {"round", "reviewer", "scope", "evidence_kind", "captures"}
ATTEMPT = {"attempt", "report_sha256"}
SUMMARY = {"path", "sha256"}
QA = {"expectedCaptures", "passedCaptures", "pngs", "failures"}
PROSE = {"report", "summary", "verdict"}
OUTCOME = {"PASS": "accepted", "ITERATE": "failed"}
SHA256 = re.compile(r"[0-9a-f]{64}", re.IGNORECASE | re.ASCII)
VERDICT_WORD = re.compile(r"\b(?:pass|iterate|block(?:ed)?|fail(?:ed)?|reject(?:ed)?|deny|denied)\b", re.I)
VERDICT_LABEL = re.compile(r"\bverdict\s*:\s*(\w*)", re.I)
ROUND_HEADER = r"(?:[\w.-]+ taste-reviewer )?round (?P<round>\d+)\s*:\s*"
AFFIRMATIVE_VERDICT = re.compile(
    rf"^(?:verdict\s*:\s*|{ROUND_HEADER}|visual\s+)?(?P<verdict>PASS|ITERATE)\b"
    r"(?=$|[.!;]|\s+(?:for\b|\()|\s*[:·—–-])\s*", re.I,
)
CRITERIA = re.compile(r"\bpass criteria:[^\n]*(?:\n[ \t]*fail[ \t]+\d+\b[^\n]*)*", re.I)
CRITERION_VERDICT = re.compile(r"^pass criteria:|\bfail(?=[ \t]+\d+\b)", re.I)
COVERAGE = re.compile(rf"^{ROUND_HEADER}iterate\s*\((\d+)/(\d+) PNGs viewed\b", re.I)
UNRESOLVED_VERDICT = re.compile(
    r"\b(?:placeholder|pending|tbd|todo|draft|incomplete|inconclusive|deferred|provisional|tentative|"
    r"unverified|awaiting|example|sample|mock|fake|undecided|unconfirmed|withheld|"
    r"rescind(?:ed)?|revok(?:e|ed)|withdraw(?:n)?|retract(?:ed)?|void(?:ed)?|invalidat(?:e|ed)|"
    r"supersed(?:e|ed)|overturned|conditional|not (?:yet|final|complete|confirmed|a pass|pass|iterate)|"
    r"no longer|not valid|invalid|does not apply|does not count|cancelled|canceled|obsolete|stale|expired|"
    r"no verdict|(?:failed to|did not) pass)\b|\?",
)
FULL_SCOPE = re.compile(
    r"\b(?:(?:this was|this is) a )?(?:full (?:scope|(?:taste )?review)|scope\s*:\s*full|all surfaces)\b"
)
LIMITED_SCOPE = re.compile(
    r"\b(?:narrow(?:ed)?|only|partial|limited|subset|retained controls|out(?:side| of) scope|"
    r"exclud(?:e[ds]?|ing)|except|not (?:a full|reviewed|covered)|never|without(?! ' item \d+')|"
    r"skip(?:s|ped|ping)?|unreviewed|"
    r"wasn't reviewed|didn't review|left out|omitted|incomplete|deferred|uncovered|missing)\b",
)
SCOPE_SEPARATOR = re.compile(r"[.!;·\n]+")
EXPLICIT_SCOPE_LIMIT = re.compile(
    r"\bscope(?:\s*:|\s+(?:is|was)\b)(?!\s*full\b)\s*\w|"
    r"\b(?:(?:not|never|wasn't|didn't)\s+(?:a full|full|reviewed|covered|review|cover)|"
    r"(?:reviewed|checked|tested|covered)\s+(?:desktop|mobile|phone|controls|subset|partial)\s+only|only\s+(?:reviewed|checked|tested|covered)|"
    r"(?:narrow(?:ed)?|partial) (?:review|scope)|retained controls|out(?:side| of) scope|"
    r"unreviewed|excluded|omitted|left out|was skipped|uncovered)\b",
)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def valid_digest(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def read_manifest(path, expected_digest):
    if not valid_digest(expected_digest):
        refuse("--manifest-sha256 must be the SHA-256 of the reviewed manifest")
    try:
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != expected_digest.lower():
            refuse("manifest digest does not match --manifest-sha256")
        manifest = json.loads(raw, object_pairs_hook=unique_fields)
    except (OSError, ValueError, RecursionError) as err:
        refuse(f"cannot read evidence manifest: {err}")
    if not isinstance(manifest, dict) or set(manifest) != {"rounds"}:
        refuse("manifest must contain a rounds list")
    entries = manifest["rounds"]
    if not isinstance(entries, list) or not entries:
        refuse("manifest must contain at least one evidence round")
    for entry in entries:
        validate_entry(entry)
    rounds = [entry["round"] for entry in entries]
    if rounds != sorted(set(rounds)):
        refuse("manifest contains duplicate or unordered rounds")
    return entries


def validate_entry(entry):
    if not isinstance(entry, dict) or not COMMON <= entry.keys():
        refuse("each round needs evidence_kind, round, reviewer, scope and capture hashes")
    kind = entry["evidence_kind"]
    if kind not in (SEALED, IMPORTED):
        refuse("unknown evidence_kind")
    required = COMMON | ATTEMPT | {"reported_verdict", "summary"} if kind == IMPORTED else COMMON
    allowed = required | ATTEMPT | {"scope_note"}
    if not required <= entry.keys() <= allowed or bool(ATTEMPT & entry.keys()) != (ATTEMPT <= entry.keys()):
        refuse("invalid fields for the round's evidence_kind")
    if type(entry["round"]) is not int or entry["round"] < 1:
        refuse("expected round must be a positive integer")
    if not nonempty(entry["reviewer"]):
        refuse("expected reviewer is required")
    if entry["scope"] not in ("full", "narrow", "narrowed"):
        refuse("review scope must be full or narrowed")
    if (entry["scope"] != "full" or "scope_note" in entry) and not nonempty(entry.get("scope_note")):
        refuse("narrow scope requires a non-empty scope_note")
    if kind == IMPORTED and entry["reported_verdict"] == "PASS" and entry["scope"] == "full":
        refuse("full scope PASS requires a sealed taste receipt")
    check_full_scope(entry, entry.get("scope_note", ""))
    captures = entry["captures"]
    if not isinstance(captures, dict) or not captures or not all(
        nonempty(path) and valid_digest(digest) for path, digest in captures.items()
    ):
        refuse("round requires capture hashes keyed by file path")


def evidence_path(value, directory, ledger_dir, label):
    try:
        path = (directory / Path(value).expanduser()).resolve()
    except (OSError, ValueError, RuntimeError) as err:
        refuse(f"invalid {label} path {value!r}: {err}")
    if path.is_relative_to(ledger_dir):
        refuse(f"evidence cannot be inside the ledger store: {path}")
    if not path.is_file():
        refuse(f"missing {label} file {path}")
    return path


def capture_map(entry, directory, ledger_dir):
    captures = {}
    for name, digest in entry["captures"].items():
        path = evidence_path(name, directory, ledger_dir, "capture")
        if path.name == RECEIPT_NAME or str(path) in captures:
            refuse(f"duplicate or invalid capture path {path}")
        captures[str(path)] = digest.lower()
    return captures


def sealed_details(entry, captures):
    receipt = verified_receipt(list(captures), complete=True)
    if "item" in receipt:
        refuse("taste receipt already bound to an item; migration requires an unbound receipt")
    if receipt["round"] != entry["round"]:
        refuse(f"sealed receipt round is {receipt['round']}, expected {entry['round']}")
    if receipt["reviewer"] != entry["reviewer"]:
        refuse(f"sealed receipt reviewer is {receipt['reviewer']}, expected {entry['reviewer']}")
    if any(receipt["captures"][Path(path).name] != digest for path, digest in captures.items()):
        refuse("manifest capture hashes disagree with the sealed receipt")
    check_full_scope(entry, " ".join(receipt["fixes"]), receipt["verdict"])
    return {"receipt_path": str(Path(next(iter(captures))).with_name(RECEIPT_NAME)),
            "seal": receipt["attest"]["seal"], "verdict": receipt["verdict"]}


def check_capture(path, digest):
    try:
        if file_hash(path) != digest:
            refuse(f"capture digest does not match: {path}")
    except OSError as err:
        refuse(f"cannot verify capture {path}: {err}")


def imported_details(entry, captures, directory, ledger_dir):
    if entry["reported_verdict"] not in VERDICTS:
        refuse("imported attempt evidence requires its reported verdict")
    summary = entry["summary"]
    if (not isinstance(summary, dict) or set(summary) != SUMMARY
            or not nonempty(summary["path"]) or not valid_digest(summary["sha256"])):
        refuse("imported attempt evidence requires a summary path and SHA-256")
    for capture, digest in captures.items():
        if Path(capture).with_name(RECEIPT_NAME).exists():
            refuse(f"capture {capture} has a taste receipt; use sealed evidence")
        check_capture(capture, digest)
    path = evidence_path(summary["path"], directory, ledger_dir, "summary")
    digest = summary["sha256"].lower()
    try:
        raw = path.read_bytes()
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeError) as err:
        refuse(f"cannot read attempt summary {path}: {err}")
    if hashlib.sha256(raw).hexdigest() != digest:
        refuse(f"summary digest does not match: {path}")
    return {"summary": {"path": str(path), "sha256": digest}}, text


def summary_sources(summary, captures):
    if not summary.lstrip().startswith("{"):
        return (summary,)
    try:
        fields = json.loads(summary, object_pairs_hook=unique_fields)
    except (ValueError, RecursionError) as err:
        refuse(f"cannot read JSON attempt summary: {err}")
    if not QA & fields.keys():
        sources = tuple(fields[key] for key in sorted(PROSE & fields.keys()))
        if sources and all(nonempty(source) for source in sources):
            return sources
    elif QA <= fields.keys() and not PROSE & fields.keys() and fields["failures"] == []:
        expected, passed, pngs = (fields[key] for key in ("expectedCaptures", "passedCaptures", "pngs"))
        if all(isinstance(values, list) and all(nonempty(value) for value in values)
               for values in (expected, passed, pngs)):
            names = sorted(Path(path).name for path in captures if Path(path).suffix.lower() == ".png")
            listed = sorted(PureWindowsPath(path).name for path in pngs)
            # QA summaries identify PNGs by basename, so a repeated one cannot say which capture passed.
            if set(expected) <= set(passed) and names and len(set(names)) == len(names) and names == listed:
                return ()
    refuse("invalid attempt summary or QA capture coverage does not match the manifest")


def verify_files(entries, directory, ledger_dir):
    rounds = []
    for entry in entries:
        captures = capture_map(entry, directory, ledger_dir)
        if entry["evidence_kind"] == SEALED:
            details, summary = sealed_details(entry, captures), None
        else:
            details, summary = imported_details(entry, captures, directory, ledger_dir)
        rounds.append(({**entry, "captures": captures, **details}, summary))
    return rounds


def verify_attempt(data, item, evidence, summary):
    attempt = evidence["attempt"]
    digest = evidence["report_sha256"]
    if not nonempty(attempt) or not valid_digest(digest):
        refuse("attempt evidence requires a delivered attempt ID and report digest")
    row = (data.get("attempts") or {}).get(attempt) or {}
    scope = (row.get("expected") or {}).get("scope")
    if (not row.get("delivered") or not nonempty(scope) or canon(data, scope) != canon(data, item["repo"])
            or str(row.get("item", row.get("task"))) != str(item["id"])):
        refuse(f"attempt {attempt} was not delivered to item #{item['id']} in this scope")
    report = row.get("report")
    if not nonempty(report) or hashlib.sha256(report.encode("utf-8")).hexdigest() != digest.lower():
        refuse(f"attempt {attempt} report digest does not match")
    if summary is not None:
        sources = summary_sources(summary, evidence["captures"])
        if not sources and row.get("outcome") != OUTCOME[evidence["reported_verdict"]]:
            refuse("delivered attempt outcome does not match the reported verdict")
        verify_reported_outcome(evidence, report, sources)
    else:
        check_full_scope(evidence, report, evidence["verdict"])
    return {"attempt": attempt, "report_sha256": digest.lower(), "delivered_at": row["delivered"]}


def check_full_scope(evidence, source, verdict="PASS"):
    limits = EXPLICIT_SCOPE_LIMIT if verdict == "ITERATE" else LIMITED_SCOPE
    if evidence["scope"] == "full" and limits.search(marker_text(source)):
        refuse("full scope cannot have scope limits")


def verify_reported_outcome(evidence, report, summaries):
    verdict = evidence["reported_verdict"]
    sources = (report, *summaries)
    if not all(affirms_verdict(source, verdict, evidence["round"]) for source in sources):
        refuse("the delivered report and summary must substantiate one unambiguous reported verdict")
    note = " ".join(evidence.get("scope_note", "").split()).casefold()
    scopes = [scope_statements(source) for source in sources]
    normalized = [marker_text(source) for source in sources]
    if evidence["scope"] == "full":
        if any(EXPLICIT_SCOPE_LIMIT.search(source) for source in normalized):
            refuse("full scope cannot have scope limits")
        full = all(any(FULL_SCOPE.fullmatch(clause) for clause in clauses) for clauses in scopes)
        coverage = COVERAGE.match(report.strip()) if not summaries else None
        count = str(len(evidence["captures"]))
        if not (full or coverage and coverage.groups()[1:] == (count, count)) or (note and not FULL_SCOPE.fullmatch(note)):
            refuse("full scope requires affirmative full scope wording and no scope limits in either source")
    elif (not note or FULL_SCOPE.search(marker_text(note)) or any(FULL_SCOPE.search(text) for text in normalized)
          or note in {"narrow review", "narrow scope", "partial review"}
          or not all(any(note == clause.removeprefix("scope:").strip() for clause in clauses) for clauses in scopes)
          or not all(LIMITED_SCOPE.search(source) for source in normalized)):
        refuse("the scope note must match an explicit narrow scope in both the delivered report and summary")


def affirms_verdict(source, verdict, round_no):
    opening = AFFIRMATIVE_VERDICT.match(source.strip())
    if not opening or opening["verdict"].upper() != verdict or opening["round"] not in (None, str(round_no)):
        return False
    text = marker_text(source).replace("did not fake round 1.", "")
    if UNRESOLVED_VERDICT.search(text) or any(label.upper() != verdict for label in VERDICT_LABEL.findall(source)):
        return False
    source = re.sub(r"\breceipt blocked\b", "", source, flags=re.I)
    if verdict == "ITERATE":
        source = CRITERIA.sub(lambda section: CRITERION_VERDICT.sub("", section[0]), source)
    words = [word.upper() for word in VERDICT_WORD.findall(source)]
    return set(words) == {verdict} and (verdict != "PASS" or len(words) == 1)


def marker_text(source):
    return re.sub(r"[\s\-‐‑‒–—]+", " ", source.casefold()).replace("’", "'")


def scope_statements(source):
    statements = set()
    for clause in SCOPE_SEPARATOR.split(source):
        scope = AFFIRMATIVE_VERDICT.sub("", clause.strip(), count=1)
        scope = re.sub(r"^for\s+(?:#\d+\s+)?", "", " ".join(scope.split()).casefold())
        scope = re.sub(r" at [0-9a-f]{40}$", "", scope)
        statements.add(scope)
    return statements
