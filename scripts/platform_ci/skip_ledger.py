"""Native-only integrations shared by pytest and the CI evidence check."""

WINDOWS_CAPABILITIES = {
    "test_egress_guard.py::test_a_real_lookup_of_a_rule_that_does_not_exist_needs_no_admin":
        "Windows NetSecurity firewall query",
    "test_guard_status.py::test_the_real_rule_check_is_what_runs_when_nothing_replaces_it":
        "Windows NetSecurity firewall query",
    "test_guard_watch.py::test_the_real_script_prints_what_the_parser_expects":
        "Windows NetSecurity firewall query",
    "test_flowstate_regression.py::TestWindowsSharing::":
        "Win32 file-sharing mode",
}


# Tests that need POSIX, keyed by the exact node ID: the only skips allowed on Windows.
# A plain literal: run_suites reads this module to decide whether the suites that import it may share a process.
POSIX_CAPABILITIES = {
    "shared/skills/bug-bounty/scripts/test_history_server.py::test_a_server_that_dies_after_the_first_answer_is_not_trusted":
        "needs POSIX process groups",
    "shared/skills/bug-bounty/scripts/test_history_server.py::test_stopping_a_group_the_os_refuses_to_signal_does_not_raise":
        "needs POSIX process groups",
}


def windows_requirement(nodeid):
    path, _, test = nodeid.partition("::")
    file = path.rsplit("/", 1)[-1]
    return next((reason for prefix, reason in WINDOWS_CAPABILITIES.items()
                 if f"{file}::{test}".startswith(prefix)), None)
