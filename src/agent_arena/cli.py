"""Command-line entry point."""

from pathlib import Path
from typing import Annotated

import typer

from agent_arena.canonical import canonical_json
from agent_arena.contracts import Schedule, SchedulingProblem
from agent_arena.verifier import verify as verify_schedule
from agent_arena.version import __version__

app = typer.Typer(
    name="agent-arena",
    help="Run deterministic verifier-backed agent optimization experiments.",
    no_args_is_help=True,
)


@app.callback()
def main() -> None:
    """Inspect and run local arena workflows."""


@app.command()
def version(
    json_output: Annotated[
        bool, typer.Option("--json", help="Emit machine-readable output.")
    ] = False,
) -> None:
    """Print the package version."""
    if json_output:
        typer.echo(canonical_json({"version": __version__}))
    else:
        typer.echo(__version__)


@app.command()
def verify(
    problem: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    schedule: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
) -> None:
    """Verify and score one schedule artifact."""
    problem_artifact = SchedulingProblem.model_validate_json(problem.read_text())
    schedule_artifact = Schedule.model_validate_json(schedule.read_text())
    verdict = verify_schedule(problem_artifact, schedule_artifact)
    typer.echo(canonical_json(verdict.model_dump(mode="json")))
    if not verdict.valid:
        raise typer.Exit(2)
