"""US only (SPEC §6.1): roles outside the US are hidden everywhere: Roles, Today, background prep."""
import pytest

from internship_autopilot import autoprep, notify, roles
from internship_autopilot.sync import run_sync

from .conftest import NOW, api_client, listing


@pytest.mark.parametrize("loc, us", [
    ("Austin, TX", True), ("NYC", True), ("SF", True), ("South SF", True), ("Remote in USA", True), ("Washington", True),
    ("Washington, DC", True), ("United States", True), ("Remote", True), ("Iowa", True),
    ("Toronto, ON, Canada", False), ("London, UK", False), ("Remote in UK", False), ("Singapore", False),
    ("Amsterdam, Netherlands", False), ("Canada", False), ("Vancouver, BC, Canada", False),
])
def test_location_in_us(loc, us):
    assert roles.location_in_us(loc) is us


def test_a_role_is_us_if_any_location_is_and_unlisted_counts_as_us():
    assert roles.in_us(["London, UK", "NYC"]) and not roles.in_us(["London, UK", "Toronto, ON, Canada"])
    assert roles.in_us([])


def test_us_only_is_on_by_default_for_today_and_background_prep(upstream, project, conn):
    upstream.publish([listing("old")], readme_count=1)
    run_sync(project, conn, now=NOW)
    upstream.publish([listing("old"), listing("us", company="US Co", locations=["Austin, TX"]),
                      listing("ca", company="CA Co", locations=["Toronto, ON, Canada"])], readme_count=3)
    from datetime import timedelta
    result = run_sync(project, conn, now=NOW + timedelta(minutes=5))
    assert notify.saved_filters(conn).us_only is True
    assert autoprep.enqueue_new(conn, result.run_id, now=NOW + timedelta(minutes=5)) == 1
    # A Canadian role already queued or prepared (before US only) isn't prepared or offered either.
    conn.execute("INSERT INTO prep_queue (role_id, queued_at, status) VALUES ('ca', 'now', 'queued')")
    conn.execute("INSERT INTO prep (role_id, created_at) VALUES ('ca', 'now')")
    assert [r["id"] for r in autoprep.waiting(conn)] == ["us"]
    assert "ca" not in [r["id"] for r in autoprep.ready(conn)]
    c = api_client(project)
    rs = {r["id"]: r for r in c.get("/api/roles").json()["roles"]}
    assert rs["ca"]["in_us"] is False and rs["us"]["in_us"] is True
    # Turning it off in the Roles tab brings them back.
    notify.set_setting(conn, notify.FILTERS_KEY, {"usOnly": False})
    assert {r["id"] for r in autoprep.waiting(conn)} == {"us", "ca"}


def test_changing_my_categories_drops_queued_and_ready_roles_outside_them(upstream, project, conn):
    upstream.publish([listing("sw", company="S", category="Software"), listing("hw", company="H", category="Hardware")],
                     readme_count=2)
    run_sync(project, conn, now=NOW)
    for rid in ("sw", "hw"):
        conn.execute("INSERT INTO prep_queue (role_id, queued_at, status) VALUES (?, 'now', 'queued')", (rid,))
        conn.execute("INSERT INTO prep (role_id, created_at) VALUES (?, 'now')", (rid,))
    assert {r["id"] for r in autoprep.waiting(conn)} == {"sw", "hw"}
    notify.set_setting(conn, notify.FILTERS_KEY, {"categories": ["Software Engineering"]})
    assert [r["id"] for r in autoprep.waiting(conn)] == ["sw"]
    assert [r["id"] for r in autoprep.ready(conn)] == ["sw"]
