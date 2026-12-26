"""Validate the full runner's evidence against the platform skip ledger."""

from pathlib import Path
import xml.etree.ElementTree as ET

from platform_ci.skip_ledger import POSIX_CAPABILITIES, windows_requirement

REPORT_DIR = "FLOWSTATE_CI_REPORTS"

REQUIRED_SUITES = {
    "scripts/test_git_land.sh", "git-hooks/test_pre_push.sh", "testsched",
    "shared/scripts/test_ticket_metrics.py", "shared/scripts/test_usage_by_session.py",
    "scripts/test_job_drift.py", "scripts/test_job_local_xml.py", "scripts/test_work_roots.py",
    "scripts/test_jobs_dashboard.py", "scripts/test_jobs_dashboard_store.py",
    "scripts/test_guard_status.py", "scripts/test_guard_box.py", "scripts/test_guard_watch.py",
    "scripts/test_egress_guard.py", "scripts/test_install_portable.py", "scripts/test_folder_links.py",
    "scripts/test_land.py", "shared/skills/testing/scripts/test_process_tree.py",
}


def log_path(directory, suite):
    return Path(directory, suite + ".log")


def xml_path(directory, suite):
    return Path(directory, suite + ".xml")


def read_suite(directory, suite, pytest_suite):
    log = log_path(directory, suite)
    if not log.is_file():
        raise ValueError(f"missing suite log: {suite}")
    lines = log.read_text(encoding="utf-8").splitlines()
    if not lines:
        raise ValueError(f"empty suite log: {suite}")
    status, *output = lines
    if not pytest_suite and status != "passed":
        return [{"suite": suite, "name": suite, "outcome": "failure", "reason": status}]
    if suite.endswith(".sh"):
        cases = [{"suite": suite, "name": line.split(None, 1)[1], "outcome": "passed"}
                 for line in output if line.startswith("PASS ")]
        if not cases:
            raise ValueError(f"no shell checks reported: {suite}")
        return cases
    if not pytest_suite:
        return [{"suite": suite, "name": suite, "outcome": status}]
    xml = xml_path(directory, suite)
    if not xml.is_file():
        raise ValueError(f"missing pytest report: {suite}")
    cases = ET.parse(xml).findall(".//testcase")
    if not cases:
        raise ValueError(f"no test cases: {suite}")
    rows = [case_result(suite, case) for case in cases]
    if all(row["outcome"] == "skipped" for row in rows):
        raise ValueError(f"all test cases skipped: {suite}")
    return rows


def case_result(suite, case):
    row = {"suite": suite, "name": case.attrib["name"], "class": case.get("classname", ""),
           "outcome": "passed"}
    for outcome in ("error", "failure", "skipped"):
        marker = case.find(outcome)
        if marker is not None:
            row.update(outcome=outcome, reason=marker.get("message", ""))
            break
    return row


def expected_skip(row, platform):
    suite, name, reason = (row[key] for key in ("suite", "name", "reason"))
    if platform == "win32":
        return reason == POSIX_CAPABILITIES.get(f"{suite}::{name}")
    if platform not in {"darwin", "linux"}:
        return False
    if suite == "scripts/test_install_portable.py" and name.startswith(
        "test_windows_shim_checks_and_captures_with_python_exit_status["
    ):
        return reason == "got empty parameter set for (shell)"
    if suite == "shared/skills/testing/scripts/test_mutate_lock.py":
        return (reason == "SIGBREAK exists on Windows only"
                and name == "test_sigbreak_is_trapped_during_a_run_and_restored_after")
    if not suite.startswith("scripts/"):
        return False
    group = row.get("class", "").split(".")[-1]
    test = f"{group}::{name}" if group == "TestWindowsSharing" else name
    return reason == windows_requirement(f"{suite}::{test}")


def verify_skips(rows, platform):
    for row in rows:
        if row["outcome"] == "skipped" and not expected_skip(row, platform):
            raise ValueError(f"unexpected skip: {row['suite']}::{row['name']}: {row['reason']}")
