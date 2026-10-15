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


def _not_built(phase: int) -> None:
    typer.echo(f"Not built yet (SPEC §12 Phase {phase}).", err=True)
    raise typer.Exit(1)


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
    try:
        r = run_sync(cfg, conn, fetch=fetch)
    except SyncError as e:
        typer.secho(f"SYNC FAILED: {e}", fg="red", err=True)
        raise typer.Exit(1) from e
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
def verify_easy() -> None:
    """Re-check every easy-application company link and find replacements."""
    _not_built(4)


@schedule.command()
def install() -> None:
    """Install the LaunchAgents."""
    _not_built(5)


@schedule.command()
def uninstall() -> None:
    """Remove the LaunchAgents."""
    _not_built(5)


@schedule.command()
def status() -> None:
    """Show the LaunchAgents' state."""
    _not_built(5)
