"""The `intern` command."""
from collections import Counter
from zoneinfo import ZoneInfo

import typer

from .config import load_config
from .db import connect
from .simplify import SyncError

PT = ZoneInfo("America/Los_Angeles")

app = typer.Typer(help="Internship Autopilot: Summer 2027 internships, Easy apply first.", no_args_is_help=True)
schedule = typer.Typer(help="Manage the launchd background jobs.", no_args_is_help=True)
app.add_typer(schedule, name="schedule")


@app.command()
def serve() -> None:
    """Run the web app at http://localhost:8765."""
    from .server import serve as run_server

    run_server(load_config())


def _by_system(counts: Counter[tuple[str, str]], tier: str) -> str:
    rows = sorted(((n, s) for (t, s), n in counts.items() if t == tier), reverse=True)
    return ", ".join(f"{s} {n:,}" for n, s in rows)


@app.command()
def sync(fetch: bool = typer.Option(True, help="Fast-forward the fork from upstream first.")) -> None:
    """Fast-forward the Simplify fork, load listings.json and update roles."""
    from .sync import run_sync

    cfg = load_config()
    conn = connect(cfg.path("database"))
    from . import notify

    try:
        r = run_sync(cfg, conn, fetch=fetch)
    except SyncError as e:
        typer.secho(f"SYNC FAILED: {e}", fg="red", err=True)
        notify.sync_failed(cfg, str(e))
        raise typer.Exit(1) from e
    from . import autoprep

    prepped = autoprep.after_sync(cfg, conn, r.run_id)
    sent = notify.after_sync(cfg, conn, r, prepped)
    if r.seeded:
        typer.echo(f"First launch: imported seed files ({r.seeded['roles']:,} roles, {r.seeded['companies']} companies)")
    typer.echo(f"Upstream {r.upstream_sha[:9]} ({r.upstream_time.astimezone(PT):%b %d %H:%M %Z})")
    c = r.check
    typer.echo(f"README count {c.readme_count:,} (at {c.readme_sha[:9]}) = computed {c.count_at_readme:,} ✓")
    if c.crossed_stale:
        typer.echo(f"Crossed the 2-month stale line since the README was built: {', '.join(c.crossed_stale)}")
    for w in c.warnings:
        typer.secho(f"Warning: {w}", fg="yellow")
    easy = sum(n for (t, _), n in r.by_system.items() if t == "Easy apply")
    typer.echo(f"Open roles now: {r.computed_count:,}  (Easy apply {easy:,} · Everything else {r.computed_count - easy:,})")
    typer.echo(f"  Easy apply:      {_by_system(r.by_system, 'Easy apply')}")
    typer.echo(f"  Everything else: {_by_system(r.by_system, 'Everything else')}")
    ev = r.events
    typer.echo(f"Events: {ev['new']} new, {ev['closed']} closed, {ev['reopened']} reopened, {ev['changed']} changed")
    typer.echo("Companies: " + ", ".join(f"{k} {v}" for k, v in r.company_status.items()))
    typer.echo(f"Background prep: {len(prepped['done'])} prepared, {prepped['ready']} ready to apply, "
               f"{prepped['waiting']} waiting ({prepped['used_today']}/{prepped['max_per_day']} used today)")
    for e in prepped["errors"]:
        typer.secho(f"Prep failed for {e['role_id']}: {e['error']}", fg="yellow")
    if sent:
        typer.echo(f"Notification sent: {sent['message']}")


@app.command("prep")
def prep_cmd(role_id: str, note: str = typer.Option("", help="Extra instruction, e.g. 'mention my robotics project'.")) -> None:
    """Fetch a role's questions and draft answers (SPEC §10). Never submits anything."""
    import asyncio

    from . import llm, prep, roles

    cfg = load_config()
    conn = connect(cfg.path("database"))
    role = roles.get_role(conn, role_id)
    if role is None:
        typer.secho(f"No role {role_id}", fg="red", err=True)
        raise typer.Exit(1)
    model = llm.ClaudePrep(cfg) if llm.available(cfg) else None
    if model is None:
        typer.secho("No ANTHROPIC_API_KEY in .env: copying standard answers only, no drafts.", fg="yellow")
    r = asyncio.run(prep.prepare(cfg, conn, role, model, note=note))
    typer.echo(f"{r['company']}: {r['title']} ({r['source']}{'; ' + r['note'] if r['note'] else ''})")
    for f in r["facts"]:
        typer.echo(f"  fact: {f['fact']}  [{f['source']}]")
    for a in r["answers"]:
        val = a.get("draft") if a.get("draft") is not None else a.get("value") or a.get("status")
        tag = f"[REVIEW] " if a.get("draft") else ""
        typer.echo(f"\n- {a['label']} ({a['kind']}{', required' if a['required'] else ''})\n  {tag}{val}")
        if a.get("draft"):
            typer.echo(f"  {a['chars']}/{a['limit']} chars; saved answer: {a.get('used_answer_key') or '-'}; "
                       f"facts: {len(a['used_facts'])}" + (f"; SIMILAR to {a['similar']['company']}" if a.get("similar") else ""))
    if r["resume_bullets"]:
        typer.echo("\nResume bullets for this job:\n  " + "\n  ".join(r["resume_bullets"]))
    if r["missing_keywords"]:
        typer.echo("Keywords from the posting not in your profile: " + ", ".join(r["missing_keywords"]))
    if r["missing"]:
        typer.echo("Needs your input: " + "; ".join(r["missing"]))


@app.command()
def backup() -> None:
    """Back up the database to data/backups/ (keeps the newest 30)."""
    from .backup import backup as run_backup

    typer.echo(f"Backed up to {run_backup(load_config())}")


@app.command()
def seed() -> None:
    """Import the seed files in data/ into an empty database (sync does this on first launch)."""
    from .seed import import_seed

    cfg = load_config()
    try:
        n = import_seed(cfg, connect(cfg.path("database")))
    except SyncError as e:
        typer.secho(f"SEED FAILED: {e}", fg="red", err=True)
        raise typer.Exit(1) from e
    typer.echo(f"Imported {n['roles']:,} roles and {n['companies']} companies")


@app.command("verify-easy")
def verify_easy(
    limit: int = typer.Option(None, help="Only check the first N companies (for testing)."),
    no_llm: bool = typer.Option(False, "--no-llm", help="Skip the Claude web-search step."),
) -> None:
    """Re-check every easy-application company link and find replacements."""
    import asyncio

    from .verify import run_verify

    cfg = load_config()
    conn = connect(cfg.path("database"))
    if not conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]:
        typer.secho("No companies yet; run `intern sync` first (it imports the seed).", fg="red", err=True)
        raise typer.Exit(1)

    def progress(done: int, total: int, name: str, status: str) -> None:
        if done % 25 == 0 or done == total:
            typer.echo(f"  {done}/{total} checked (last: {name}: {status})")

    try:
        s = asyncio.run(run_verify(cfg, conn, limit=limit, use_llm=False if no_llm else None, progress=progress))
    except SyncError as e:
        typer.secho(f"VERIFY FAILED: {e}", fg="red", err=True)
        raise typer.Exit(1) from e
    typer.echo(f"Checked {s['companies']} companies: {s['http_requests']} HTTP requests, "
               f"{s['cache_hits']} cached results reused, {s['llm_calls']} Claude web searches")
    typer.echo("Verdicts: " + ", ".join(f"{k} {v}" for k, v in s["verdicts"].items()))
    typer.echo("Link status: " + ", ".join(f"{k} {v}" for k, v in s["link_status"].items()))
    if s["blocked"]:
        typer.echo(f"Blocked automated checks (check by hand, {len(s['blocked'])}): " + ", ".join(s["blocked"]))
    typer.echo(f"Rows that differ from the seed file: {s['report']}")


@schedule.command()
def install() -> None:
    """Install the LaunchAgents (server always on; sync, weekly verify and daily backup on a schedule)."""
    from . import schedule as sched

    for label in sched.install(load_config()):
        typer.echo(f"Installed {label}")
    typer.echo("The app is at http://localhost:8765")


@schedule.command()
def uninstall() -> None:
    """Remove the LaunchAgents."""
    from . import schedule as sched

    for label in sched.uninstall(load_config()) or ["(none installed)"]:
        typer.echo(f"Removed {label}")


@schedule.command()
def status() -> None:
    """Show the LaunchAgents' state."""
    from . import schedule as sched

    for s in sched.status(load_config()):
        typer.echo(f"{s['label']:38} loaded={s['loaded']:3} state={s['state'] or '-':12} "
                   f"pid={s['pid'] or '-':7} last exit={s['last exit'] or '-'}")
