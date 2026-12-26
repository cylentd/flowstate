"""Invented snapshot feeds for the Timetable's tests and captures. No row here describes real work.

Run: python -m pytest scripts/test_looks_timetable_feeds.py
"""
from datetime import datetime, timezone
from itertools import cycle

import looks_snapshot
from test_looks_snapshot import EPOCH, STAMP, entry, home, write  # noqa: F401

MINUTE, HOUR = 60, 3600
HOURS = 24           # the feed's drawn day
PROJECTS = ("orchard", "harbor", "atlas", "lantern")
THINGS = ("Seed catalogue search", "Tide table export", "Map tiles at night", "Greenhouse alarm sounds",
          "Ferry booking receipt", "Compass drift on older phones", "Harvest calendar reminders",
          "Lamp dimming schedule", "Crate label printer", "Route planner for steep hills")
LONG_TITLE = "Choose which harbour photographs lead the visitor page before the spring opening"


def row(item_id, state, at, title="Seed catalogue search", scope="orchard", filed=None, **more):
    return {"id": item_id, "title": title, "scope": scope, "state": state, "at": at, "filed": filed, **more}


def ask(item_id, at, title, scope="orchard", **more):
    return row(item_id, "needs-david", at, title, scope, asked=at, updated=at, **more)


def run(item_id, stage, started, ended=None, local=True):
    return {"id": item_id, "stage": stage, "started": started, "ended": ended, "delivered": ended, "scope": None,
            "local": local}


def feed(now, items=(), workers=(), quota=None):
    return {"at": now, "hours": HOURS, "items": list(items), "workers": list(workers), "machines": {}, "quota": quota}


def quota(now):
    return {"at": now - MINUTE, "windows": [[62, now + 2 * HOUR, 300]]}


def light(now):  # shape: allow a table of invented rows, shared with the page tests and captures
    """Nine open items: every state, a few worker runs, some landings."""
    def ago(hours):
        return int(now - hours * HOUR)
    items = [
        ask(12, ago(5.5), LONG_TITLE, "harbor", filed=ago(20)),
        ask(31, ago(1.2), "Pick the lamp colour", "lantern", filed=ago(9)),
        row(14, "blocked", ago(9), "Tide table export", "harbor", ago(22)),
        row(18, "running", ago(6), "Greenhouse alarm sounds", "orchard", ago(17), quiet="silent"),
        row(22, "running", ago(2), "Crate label printer", "orchard", ago(12)),
        row(25, "running", ago(0.8), "Map tiles at night", "atlas", ago(14)),
        row(27, "running", ago(0.4), "Ferry booking receipt", "harbor", ago(7)),
        row(40, "queued", ago(3), "Route planner for steep hills", "atlas", ago(3)),
        row(41, "queued", ago(10), "Harvest calendar reminders", "orchard", ago(10)),
        *(row(60 + n, "landed", ago(1.5 + 3.1 * n), THINGS[n], PROJECTS[n % 4]) for n in range(6)),
    ]
    workers = [run(12, "design", ago(15), ago(11)), run(12, "review", ago(9.5), ago(8.2)),
               run(31, "build", ago(6.5), ago(3.4)), run(14, "build", ago(19), ago(12.5)),
               run(18, "build", ago(13), ago(8)), run(25, "build", ago(1.1)),
               run(27, "build", ago(5), ago(3)), run(27, "review", ago(0.5)),
               run(60, "build", ago(7), ago(3)), run(61, "qa", ago(9), ago(5.5)), run(62, "build", ago(18), ago(10))]
    return feed(now, items, workers, quota(now))


def busy(now):  # shape: allow a table of invented rows, shared with the page tests and captures
    """49 open items inside two days, four older ones, thirty landings and a day of worker runs."""
    names, places = cycle(THINGS), cycle(PROJECTS)

    def many(first, count, state, step, **more):
        return [row(first + n, state, int(now - (0.3 + step * n) * HOUR), next(names), next(places),
                    int(now - (6 + step * n) * HOUR), **more) for n in range(count)]
    asks = [ask(101 + n, int(now - (1.5 + 4 * n) * HOUR), title, scope, filed=int(now - (9 + 4 * n) * HOUR))
            for n, (title, scope) in enumerate([("Pick the lamp colour", "lantern"), (LONG_TITLE, "harbor"),
                                                ("Name the night map", "atlas")])]
    open_items = [*asks, *many(200, 9, "blocked", 3), *many(300, 4, "running", 4, quiet="silent"),
                  *many(320, 2, "running", 5, quiet="no-owner"), *many(400, 11, "running", 0.9),
                  *many(500, 6, "running", 0.4), *many(600, 14, "queued", 3)]
    aside = [row(700 + n, "blocked", now - (60 + n) * HOUR, next(names), next(places)) for n in range(4)]
    landed = [row(800 + n, "landed", int(now - (0.2 + 0.78 * n) * HOUR), next(names), next(places)) for n in range(30)]
    live = [run(500 + n, stage, int(now - (0.3 + 0.35 * n) * HOUR)) for n, stage in
            enumerate(("build", "review", "build", "qa", "design", "build"))]
    past = [run(item["id"], stage, int(now - (2 + 1.1 * n) * HOUR), int(now - (0.9 + 0.95 * n) * HOUR))
            for n, (item, stage) in enumerate(zip([*asks, *landed[:17]], cycle(("build", "review", "qa"))))]
    return feed(now, [*open_items, *aside, *landed], [*live, *past], quota(now))


def test_the_busy_feed_is_the_load_the_timetable_was_approved_at():
    fresh = [item for item in busy(EPOCH)["items"] if item["state"] != "landed" and item["at"] > EPOCH - 48 * HOUR]
    assert len(fresh) == 49


def test_an_invented_feed_has_the_fields_the_server_sends(home):  # noqa: F811
    write(home, [entry(1, "needs-david", asked_at=STAMP), entry(2, owner="lead")],
          {"a": {"item": 2, "outcome": "open", "started": STAMP}})
    real = looks_snapshot.build_snapshot(datetime.fromtimestamp(EPOCH, timezone.utc))
    made = feed(EPOCH, [ask(1, EPOCH, "A"), row(2, "running", EPOCH)], [run(2, "build", EPOCH)])
    assert set(real) == set(made)
    assert [set(item) for item in real["items"]] == [set(item) for item in made["items"]]
    assert set(real["workers"][0]) == set(made["workers"][0])
