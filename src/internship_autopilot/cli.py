"""The `intern` command."""
import typer

app = typer.Typer(help="Internship Autopilot: Summer 2027 internships, Easy apply first.", no_args_is_help=True)
schedule = typer.Typer(help="Manage the launchd background jobs.", no_args_is_help=True)
app.add_typer(schedule, name="schedule")


def _not_built(phase: int) -> None:
    typer.echo(f"Not built yet (SPEC §12 Phase {phase}).", err=True)
    raise typer.Exit(1)


@app.command()
def serve() -> None:
    """Run the web app at http://localhost:8765."""
    _not_built(2)


@app.command()
def sync() -> None:
    """Fast-forward the Simplify fork, load listings.json and update roles."""
    _not_built(1)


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
