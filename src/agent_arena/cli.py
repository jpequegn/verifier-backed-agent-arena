"""Command-line entry point."""

from typing import Annotated

import typer

from agent_arena.canonical import canonical_json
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
