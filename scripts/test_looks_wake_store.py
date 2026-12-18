from test_looks_wake import WAKE_PREFIX, home, looks_api, wake_file  # noqa: F401


def test_wake_uses_flowstate_override_before_legacy_store(home, monkeypatch):
    wake_file(home, "demo-app", WAKE_PREFIX + "legacy")
    override = home / "override" / "wake"
    override.mkdir(parents=True)
    (override / "demo-app.url").write_text(WAKE_PREFIX + "selected", encoding="utf-8")
    monkeypatch.setenv("FLOWSTATE_DIR", str(override.parent))

    assert looks_api.wake_url("demo-app") == WAKE_PREFIX + "selected"
