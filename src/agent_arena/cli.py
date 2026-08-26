"""Command-line entry point."""

from pathlib import Path
from typing import Annotated

import typer

from agent_arena.arena import (
    ArenaEngine,
    ArenaMode,
    RunManifest,
    RunResult,
    build_manifest,
    default_agent_specs,
)
from agent_arena.canonical import canonical_json, content_id
from agent_arena.contracts import Schedule, SchedulingProblem
from agent_arena.demo import run_demo, write_artifact
from agent_arena.fixtures import write_fixtures
from agent_arena.metrics import (
    build_experiment_manifest,
    export_trajectories,
    run_experiment,
    write_experiment_report,
)
from agent_arena.state import ArenaStore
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


def _problem(path: Path) -> SchedulingProblem:
    return SchedulingProblem.model_validate_json(path.read_text(encoding="utf-8"))


def _manifest(path: Path) -> RunManifest:
    return RunManifest.model_validate_json(path.read_text(encoding="utf-8"))


def _result(path: Path) -> RunResult:
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))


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


@app.command("fixtures")
def fixtures_command(
    output: Annotated[Path, typer.Option(help="Fixture output directory.")] = Path("fixtures"),
) -> None:
    """Generate the versioned deterministic fixture set."""
    write_fixtures(output)
    typer.echo(canonical_json({"manifest": str(output / "manifest.json")}))


@app.command()
def verify(
    problem: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    schedule: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
) -> None:
    """Verify and score one schedule artifact."""
    verdict = verify_schedule(_problem(problem), Schedule.model_validate_json(schedule.read_text()))
    typer.echo(canonical_json(verdict.model_dump(mode="json")))
    if not verdict.valid:
        raise typer.Exit(2)


@app.command()
def submit(
    database: Annotated[Path, typer.Option(help="Arena SQLite database.")],
    problem: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    schedule: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    agent: Annotated[str, typer.Option(help="Submitting agent identity.")],
    round_number: Annotated[int, typer.Option("--round", min=0)] = 0,
    parent: Annotated[str | None, typer.Option(help="Optional parent solution ID.")] = None,
) -> None:
    """Submit and verify a schedule in durable arena state."""
    problem_artifact = _problem(problem)
    schedule_artifact = Schedule.model_validate_json(schedule.read_text(encoding="utf-8"))
    key = content_id(
        {
            "command": "submit",
            "agent": agent,
            "round": round_number,
            "schedule_id": schedule_artifact.schedule_id,
            "parent": parent,
        }
    )
    with ArenaStore(database) as store:
        record = store.submit_solution(
            problem_artifact,
            schedule_artifact,
            agent_id=agent,
            round_number=round_number,
            parent_solution_id=parent,
            idempotency_key=key,
        )
    typer.echo(canonical_json(record.model_dump(mode="json")))


@app.command()
def discuss(
    database: Annotated[Path, typer.Option(help="Arena SQLite database.")],
    author: Annotated[str, typer.Option(help="Post author identity.")],
    body: Annotated[str, typer.Option(help="Discussion message.")],
    round_number: Annotated[int, typer.Option("--round", min=0)] = 0,
    citations: Annotated[
        list[str] | None, typer.Option("--cite", help="Cited solution ID; repeatable.")
    ] = None,
) -> None:
    """Publish an immutable discussion post with verified citations."""
    cited = tuple(citations or ())
    key = content_id(
        {
            "command": "discuss",
            "author": author,
            "round": round_number,
            "body": body,
            "citations": cited,
        }
    )
    with ArenaStore(database) as store:
        post = store.post_message(
            author_id=author,
            round_number=round_number,
            body=body,
            cited_solution_ids=cited,
            idempotency_key=key,
        )
    typer.echo(canonical_json(post.model_dump(mode="json")))


@app.command("run")
def run_command(
    problem: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option(help="Run artifact directory.")] = Path(".arena/run"),
    rounds: Annotated[int, typer.Option(min=1, max=10_000)] = 10,
    seed: Annotated[int, typer.Option(min=0)] = 2026,
    mode: Annotated[ArenaMode, typer.Option()] = ArenaMode.SHARED,
) -> None:
    """Execute a new content-addressed arena run."""
    output.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(
        _problem(problem),
        agents=default_agent_specs(action_budget=rounds),
        rounds=rounds,
        seed=seed,
        mode=mode,
    )
    with ArenaStore(output / "arena.sqlite") as store:
        result = ArenaEngine(store).execute(manifest)
    write_artifact(output / "run-manifest.json", manifest)
    write_artifact(output / "result.json", result)
    typer.echo(
        canonical_json(
            {
                "run_id": result.run_id,
                "result": str(output / "result.json"),
                "database": str(output / "arena.sqlite"),
            }
        )
    )


@app.command()
def resume(
    manifest: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    database: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option(help="Updated result path")],
) -> None:
    """Resume a saved run from durable round and action checkpoints."""
    run_manifest = _manifest(manifest)
    with ArenaStore(database) as store:
        result = ArenaEngine(store).execute(run_manifest)
    write_artifact(output, result)
    typer.echo(canonical_json({"run_id": result.run_id, "result": str(output)}))


@app.command()
def leaderboard(
    database: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    problem: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    limit: Annotated[int, typer.Option(min=1, max=1_000)] = 20,
) -> None:
    """Print the verifier-derived leaderboard."""
    with ArenaStore(database) as store:
        entries = store.leaderboard(_problem(problem).problem_id, limit=limit)
    typer.echo(canonical_json([entry.model_dump(mode="json") for entry in entries]))


@app.command()
def report(
    problem: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option(help="Experiment artifact directory.")] = Path(
        ".arena/report"
    ),
    seeds: Annotated[str, typer.Option(help="Comma-separated integer seeds.")] = "11,29,47",
    rounds: Annotated[int, typer.Option(min=1, max=10_000)] = 10,
) -> None:
    """Run shared, isolated, and ablation experiments across seeds."""
    parsed_seeds = tuple(int(item.strip()) for item in seeds.split(",") if item.strip())
    experiment = build_experiment_manifest(
        _problem(problem),
        seeds=parsed_seeds,
        rounds=rounds,
        agents=default_agent_specs(action_budget=rounds),
    )
    output.mkdir(parents=True, exist_ok=True)
    with ArenaStore(output / "arena.sqlite") as store:
        experiment_report = run_experiment(store, experiment)
    write_experiment_report(experiment_report, output / "experiment-report.json")
    typer.echo(
        canonical_json(
            {
                "experiment_id": experiment.experiment_id,
                "report": str(output / "experiment-report.json"),
            }
        )
    )


@app.command("export")
def export_command(
    result: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    output: Annotated[Path, typer.Option(help="JSONL trajectory path.")],
) -> None:
    """Export visible observations, responses, and verifier verdicts."""
    steps = export_trajectories(_result(result), output)
    typer.echo(canonical_json({"output": str(output), "steps": len(steps)}))


@app.command()
def serve(
    result: Annotated[Path, typer.Option(exists=True, dir_okay=False)],
    report: Annotated[Path | None, typer.Option(exists=True, dir_okay=False)] = None,
    host: Annotated[str, typer.Option()] = "127.0.0.1",
    port: Annotated[int, typer.Option(min=1, max=65_535)] = 8000,
) -> None:
    """Serve the read-only local arena dashboard."""
    import uvicorn

    from agent_arena.web import create_app

    uvicorn.run(create_app(result, report), host=host, port=port)


@app.command()
def demo(
    output: Annotated[Path, typer.Option(help="Demo artifact directory.")] = Path(".arena/demo"),
    seed: Annotated[int, typer.Option(min=0)] = 2026,
) -> None:
    """Run the complete ten-round, no-key arena and baseline comparison."""
    artifacts = run_demo(output, seed=seed)
    typer.echo(
        canonical_json(
            {
                "summary": str(artifacts.summary),
                "result": str(artifacts.result),
                "report": str(artifacts.report),
                "serve": (
                    f"agent-arena serve --result {artifacts.result} --report {artifacts.report}"
                ),
            }
        )
    )
