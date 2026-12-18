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



def windows_requirement(nodeid):
    path, _, test = nodeid.partition("::")
    file = path.rsplit("/", 1)[-1]
    return next((reason for prefix, reason in WINDOWS_CAPABILITIES.items()
                 if f"{file}::{test}".startswith(prefix)), None)
