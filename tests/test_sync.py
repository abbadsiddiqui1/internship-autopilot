import json
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from internship_autopilot.config import CONFIG_PATH
from internship_autopilot.simplify import SyncError, read_rules
from internship_autopilot.sync import run_sync

from .conftest import EARLIEST, NOW, listing


def events(conn, run_id):
    return {(r["role_id"], r["event"]) for r in conn.execute("SELECT * FROM role_events WHERE run_id = ?", (run_id,))}


def role(conn, rid):
    return conn.execute("SELECT * FROM roles WHERE id = ?", (rid,)).fetchone()


def test_two_snapshots_produce_new_closed_reopened_changed(upstream, project, conn):
    a, b, c, d = listing("a"), listing("b"), listing("c"), listing("d", active=False)
    upstream.publish([a, b, c, d], readme_count=3)
    r1 = run_sync(project, conn, now=NOW)
    assert r1.computed_count == 3
    assert events(conn, r1.run_id) == {("a", "new"), ("b", "new"), ("c", "new")}

    # Snapshot B: b goes inactive, c is retitled, d becomes active, e is added.
    e = listing("e", company="Beta", url="https://acme.wd5.myworkdayjobs.com/en-US/careers/job/1")
    b2, c2, d2 = {**b, "active": False}, {**c, "title": "Software Engineer Intern (Backend)"}, {**d, "active": True}
    upstream.publish([a, b2, c2, d2, e], readme_count=4)
    r2 = run_sync(project, conn, now=NOW)
    assert events(conn, r2.run_id) == {("b", "closed"), ("c", "changed"), ("d", "new"), ("e", "new")}
    assert role(conn, "b")["is_open"] == 0 and role(conn, "b")["closed_at"]
    detail = conn.execute("SELECT detail FROM role_events WHERE run_id = ? AND event = 'changed'", (r2.run_id,)).fetchone()
    assert json.loads(detail[0]) == {"title": ["Software Engineer Intern", "Software Engineer Intern (Backend)"]}
    closed = conn.execute("SELECT detail FROM role_events WHERE run_id = ? AND event = 'closed'", (r2.run_id,)).fetchone()
    assert json.loads(closed[0]) == {"reason": "marked inactive"}
    assert (role(conn, "e")["system"], role(conn, "e")["tier"]) == ("Workday", "Everything else")
    assert (role(conn, "a")["system"], role(conn, "a")["tier"]) == ("Greenhouse", "Easy apply")

    # Back to snapshot A: b reopens, c's title reverts, d and e close (e removed from the file).
    upstream.publish([a, b, c, d], readme_count=3)
    r3 = run_sync(project, conn, now=NOW)
    assert events(conn, r3.run_id) == {("b", "reopened"), ("c", "changed"), ("d", "closed"), ("e", "closed")}
    assert role(conn, "b")["is_open"] == 1 and role(conn, "b")["closed_at"] is None
    reasons = dict(conn.execute(
        "SELECT role_id, json_extract(detail, '$.reason') FROM role_events WHERE run_id = ? AND event = 'closed'",
        (r3.run_id,)).fetchall())
    assert reasons == {"d": "marked inactive", "e": "removed from listings.json"}

    # Nothing changed upstream: zero events.
    r4 = run_sync(project, conn, now=NOW)
    assert events(conn, r4.run_id) == set()
    assert conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 5  # closed roles stay in the database


def test_readme_count_mismatch_stops_the_sync(upstream, project, conn):
    upstream.publish([listing("a"), listing("b")], readme_count=3)
    with pytest.raises(SyncError, match="Count mismatch: README.md .* says 3 open roles, computed 2"):
        run_sync(project, conn, now=NOW)
    run = conn.execute("SELECT ok, notes FROM runs ORDER BY id DESC").fetchone()
    assert run["ok"] == 0 and "Count mismatch" in run["notes"]
    assert conn.execute("SELECT COUNT(*) FROM roles").fetchone()[0] == 0


def test_listings_update_without_readme_rebuild_warns(upstream, project, conn):
    upstream.publish([listing("a")], readme_count=1)
    upstream.publish([listing("a"), listing("b")])  # README rebuild hasn't landed
    r = run_sync(project, conn, now=NOW)
    assert r.check.readme_count == 1 and r.computed_count == 2
    assert any("README rebuild hasn't landed" in w for w in r.check.warnings)


def test_roles_crossing_the_stale_line_are_listed(upstream, project, conn):
    # Open when the README was built (59.9 days old), stale by the time we sync two days later.
    upstream.set_earliest(1777618800)
    old = listing("old", days_ago=59.9)
    upstream.publish([old, listing("fresh")], readme_count=2)
    r = run_sync(project, conn, now=NOW + timedelta(days=2))
    assert r.check.crossed_stale == ["old"]
    assert r.computed_count == 1


def test_filter_matches_upstream_rules(upstream, project, conn):
    upstream.publish([
        listing("ok"),
        listing("hidden", visible=False),
        listing("fall", terms=("Fall 2026",)),
        listing("too-early", date_posted=EARLIEST, date_updated=EARLIEST),  # must be strictly after
        listing("just-in", date_posted=EARLIEST + 1, date_updated=EARLIEST + 1),
        listing("blocked", company_url="https://simplify.jobs/c/jerry"),
        listing("other-source-stale", source="someone", days_ago=61),
        listing("summer-in-list", terms=("Spring 2027", "Summer 2027")),
    ], readme_count=3)
    r = run_sync(project, conn, now=NOW)
    assert {x[0] for x in conn.execute("SELECT id FROM roles WHERE is_open = 1")} == {"ok", "just-in", "summer-in-list"}
    assert r.computed_count == 3


def test_schema_change_stops_the_sync(upstream, project, conn):
    upstream.publish([listing("a", new_field=1)], readme_count=1)
    with pytest.raises(SyncError, match=r"keys changed \(missing \[\], new \['new_field'\]\)"):
        run_sync(project, conn, now=NOW)


def test_wrong_type_stops_the_sync(upstream, project, conn):
    upstream.publish([{**listing("a"), "date_posted": "2026-10-01"}], readme_count=1)
    with pytest.raises(SyncError, match="date_posted is str"):
        run_sync(project, conn, now=NOW)


def test_unknown_category_stops_the_sync(upstream, project, conn):
    upstream.publish([listing("a", category="Other")], readme_count=1)
    with pytest.raises(SyncError, match="unknown category"):
        run_sync(project, conn, now=NOW)


def test_fast_forward_failure_is_reported_not_forced(upstream, project, conn):
    clone = project.path("simplify_repo")
    subprocess.run(["git", "-C", str(clone), "commit", "-q", "--allow-empty", "-m", "local change"], check=True)
    upstream.publish([listing("a")], readme_count=1)
    with pytest.raises(SyncError, match="Fast-forward to upstream/dev failed; not forcing"):
        run_sync(project, conn, now=NOW)


def test_easy_list_companies_get_counts_and_role_flag(upstream, project, conn):
    conn.execute("INSERT INTO companies (name, watch) VALUES ('Acme Inc.', 0), ('Slack', 0), ('Seamless', 0)")
    upstream.publish([
        listing("acme1", company="Acme"),
        listing("acme2", company="Acme", url="https://acme.wd1.myworkdayjobs.com/x"),
        listing("sf", company="Salesforce"),
        listing("sai", company="Seamless.AI"),  # same name, different company (successors.yaml)
    ], readme_count=4)
    run_sync(project, conn, now=NOW)
    co = {r["name"]: r for r in conn.execute("SELECT * FROM companies")}
    assert (co["Acme Inc."]["summer2027_open"], co["Acme Inc."]["summer2027_easy_apply"]) == (2, 1)
    assert co["Acme Inc."]["hiring_status"] == "Hiring - Summer 2027 open"
    assert co["Slack"]["hiring_status"] == "Acquired/renamed - successor hiring Summer 2027"
    assert co["Slack"]["successor_summer2027_open"] == 1
    assert co["Seamless"]["summer2027_open"] == 0
    flagged = {r[0] for r in conn.execute("SELECT id FROM roles WHERE on_easy_list = 1")}
    assert flagged == {"acme1", "acme2"}


@pytest.mark.skipif(not (CONFIG_PATH.parent / "sources/Summer2027-Internships/list_updater").exists(),
                    reason="real Simplify clone not present")
def test_rules_read_from_real_upstream():
    rules = read_rules(CONFIG_PATH.parent / "sources/Summer2027-Internships")
    assert rules.earliest == 1777618800
    assert "https://simplify.jobs/c/jerry" in rules.blocked
    assert (rules.stale_months_simplify, rules.stale_months_other) == (2, 2)
    assert rules.category_map["AI/ML/Data"] == "Data Science, AI & Machine Learning"


def test_fetch_is_retried_once(upstream, project, conn, monkeypatch):
    from internship_autopilot import simplify

    real_git, calls = simplify.git, []

    def flaky(repo, *args):
        if args[:1] == ("fetch",):
            calls.append(args)
            if len(calls) == 1:
                raise SyncError("git fetch failed: RPC failed; curl 56 Recv failure: Connection reset by peer")
        return real_git(repo, *args)

    monkeypatch.setattr(simplify, "git", flaky)
    monkeypatch.setattr(simplify, "FETCH_RETRY_SECONDS", 0)
    upstream.publish([listing("a")], readme_count=1)
    assert run_sync(project, conn, now=NOW).computed_count == 1
    assert len(calls) == 2


def test_stale_cutoff_uses_upstreams_pacific_wall_clock_across_daylight_saving():
    """Nov 15, 2026: two onsemi roles posted Sep 17 01:07 UTC (PDT) were 60 days 0:24 old in real time
    but 59 days 23:24 on upstream's Pacific wall clock (PST), so the README still listed them."""
    from zoneinfo import ZoneInfo

    from internship_autopilot.simplify import Rules, is_stale

    rules = Rules(frozenset(), 0, 2, 2, {}, ZoneInfo("America/Los_Angeles"))
    posted = int(datetime(2026, 9, 17, 1, 7, 33, tzinfo=UTC).timestamp())
    built = datetime(2026, 11, 16, 1, 32, 9, tzinfo=UTC)
    role = {"date_posted": posted, "source": "Simplify"}
    assert not is_stale(role, rules, built)
    assert is_stale(role, rules, built + timedelta(minutes=40))
    assert is_stale(role, Rules(frozenset(), 0, 2, 2, {}, ZoneInfo("UTC")), built)  # the old, UTC reading


def test_sync_stops_if_upstream_builds_in_another_time_zone():
    from zoneinfo import ZoneInfo

    from internship_autopilot.simplify import Rules, SyncError, check_clock

    rules = Rules(frozenset(), 0, 2, 2, {}, ZoneInfo("America/Los_Angeles"))
    at = datetime(2026, 11, 16, 1, 32, 9, tzinfo=UTC)
    check_clock("Updating READMEs at November 15, 2026 17:32:09", at, rules)
    check_clock("Auto commit: update README", at, rules)  # upstream's fallback message has no time
    with pytest.raises(SyncError, match="clock changed.*UTC\\+0"):
        check_clock("Updating READMEs at November 16, 2026 01:32:09", at, rules)
