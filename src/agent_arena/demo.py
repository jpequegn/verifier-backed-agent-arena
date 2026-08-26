"""Deterministic no-key demo artifact generation."""

from pathlib import Path

from pydantic import BaseModel

from agent_arena.arena import ArenaEngine, ArenaMode, RunResult, build_manifest, default_agent_specs
from agent_arena.canonical import canonical_json
from agent_arena.contracts import FixtureSplit, SchedulingProblem
from agent_arena.fixtures import build_fixtures
from agent_arena.metrics import (
    ExperimentReport,
    build_experiment_manifest,
    export_trajectories,
    run_experiment,
    write_experiment_report,
)
from agent_arena.state import ArenaStore


class DemoArtifacts(BaseModel):
    output_directory: Path
    database: Path
    problem: Path
    run_manifest: Path
    result: Path
    report: Path
    trajectories: Path
    summary: Path


def write_artifact(path: Path, artifact: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = canonical_json(artifact.model_dump(mode="json"))
    path.write_text(f"{serialized}\n", encoding="utf-8")


def demo_problem() -> SchedulingProblem:
    return next(
        problem for problem in build_fixtures()[1] if problem.split is FixtureSplit.VALIDATION
    )


def run_demo(output_directory: Path, *, seed: int = 2026) -> DemoArtifacts:
    output_directory.mkdir(parents=True, exist_ok=True)
    artifacts = DemoArtifacts(
        output_directory=output_directory,
        database=output_directory / "arena.sqlite",
        problem=output_directory / "problem.json",
        run_manifest=output_directory / "run-manifest.json",
        result=output_directory / "result.json",
        report=output_directory / "experiment-report.json",
        trajectories=output_directory / "trajectories.jsonl",
        summary=output_directory / "summary.json",
    )
    problem = demo_problem()
    agents = default_agent_specs(token_budget=1_000, action_budget=10)
    manifest = build_manifest(
        problem,
        agents=agents,
        rounds=10,
        seed=seed,
        mode=ArenaMode.SHARED,
    )
    experiment = build_experiment_manifest(
        problem,
        seeds=(seed,),
        rounds=10,
        agents=agents,
    )
    with ArenaStore(artifacts.database) as store:
        result = ArenaEngine(store).execute(manifest)
        report = run_experiment(store, experiment)
    write_artifact(artifacts.problem, problem)
    write_artifact(artifacts.run_manifest, manifest)
    write_artifact(artifacts.result, result)
    write_experiment_report(report, artifacts.report)
    export_trajectories(result, artifacts.trajectories)
    artifacts.summary.write_text(
        f"{canonical_json(_summary(result, report))}\n",
        encoding="utf-8",
    )
    return artifacts


def _summary(result: RunResult, report: ExperimentReport) -> dict[str, object]:
    aggregates = {item.variant: item for item in report.aggregates}
    leader = result.leaderboard[0]
    return {
        "schema_version": 1,
        "run_id": result.run_id,
        "result_id": result.result_id,
        "rounds": result.rounds_completed,
        "agents": sorted({action.agent_id for action in result.actions}),
        "submitted_actions": sum(
            action.response.status == "submitted" for action in result.actions
        ),
        "best": {
            "agent_id": leader.agent_id,
            "solution_id": leader.solution_id,
            "scalar_score": leader.scalar_score,
            "makespan": leader.makespan,
            "idle_time": leader.idle_time,
            "load_spread": leader.load_spread,
        },
        "shared_lift_over_isolated": report.shared_lift_over_isolated,
        "variants": {
            name: {
                "best_score_mean": aggregate.best_score.mean,
                "valid_submission_rate": aggregate.valid_submission_rate_mean,
                "tokens_per_improvement": aggregate.tokens_per_improvement_mean,
            }
            for name, aggregate in aggregates.items()
        },
    }
