from typer.testing import CliRunner

from internship_autopilot.cli import app
from internship_autopilot.config import load_config


def test_cli_help_lists_commands():
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in ("serve", "sync", "verify-easy", "schedule"):
        assert cmd in result.output


def test_config_loads_and_sections_are_disjoint():
    cfg = load_config()
    assert cfg.path("simplify_repo").name == "Summer2027-Internships"
    assert cfg.path("easy_repo").name == "easy-application"
    assert cfg.raw["server"] == {"host": "127.0.0.1", "port": 8765}
    assert {"Greenhouse", "Lever", "Ashby"} <= cfg.easy_systems
    assert "Workday" not in cfg.easy_systems
