from importlib.metadata import version

from typer.testing import CliRunner

from agent_arena import __version__
from agent_arena.canonical import canonical_json, content_id
from agent_arena.cli import app


def test_package_version_and_metadata_agree() -> None:
    assert __version__ == "0.1.0"
    assert version("verifier-backed-agent-arena") == __version__


def test_cli_version() -> None:
    runner = CliRunner()
    assert runner.invoke(app, ["version"]).stdout == "0.1.0\n"
    assert runner.invoke(app, ["version", "--json"]).stdout == '{"version":"0.1.0"}\n'


def test_content_identity_is_stable() -> None:
    left = {"round": 1, "agents": ["greedy", "baseline"]}
    right = {"agents": ["greedy", "baseline"], "round": 1}
    assert canonical_json(left) == canonical_json(right)
    assert content_id(left) == content_id(right)
