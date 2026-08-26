import json
from pathlib import Path

from agent_arena.arena import AgentSpec, ArenaEngine, build_manifest, default_agent_specs
from agent_arena.contracts import FixtureSplit
from agent_arena.fixtures import build_fixtures
from agent_arena.metrics import (
    RegressionThresholds,
    analyze_run,
    build_experiment_manifest,
    evaluate_regression_gate,
    export_trajectories,
    run_experiment,
    write_experiment_report,
)
from agent_arena.state import ArenaStore


def test_metric_edge_cases_for_an_all_abstention_run(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    spec = AgentSpec(
        agent_id="greedy",
        strategy="greedy",
        token_budget=0,
        action_budget=0,
    )
    manifest = build_manifest(problem, agents=(spec,), rounds=2)
    with ArenaStore(tmp_path / "abstain.sqlite") as store:
        result = ArenaEngine(store).execute(manifest)
    metrics = analyze_run(result)
    assert metrics.best_score is None
    assert metrics.valid_submission_rate == 0
    assert metrics.tokens_per_improvement is None
    assert metrics.borrowing_rate == 0
    assert metrics.citation_rate == 0
    assert metrics.diversity_rate == 0
    assert metrics.time_to_best_round is None
    assert metrics.total_actions == 2


def test_multi_seed_comparison_and_ablations_are_reproducible(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    experiment = build_experiment_manifest(
        problem,
        seeds=(11, 29),
        rounds=2,
        agents=default_agent_specs(token_budget=200, action_budget=2),
    )
    reports = []
    for name in ("experiment-a.sqlite", "experiment-b.sqlite"):
        with ArenaStore(tmp_path / name) as store:
            reports.append(run_experiment(store, experiment))
    first, second = reports
    assert first.report_id == second.report_id
    assert first == second
    assert len(first.runs) == 8
    assert {item.variant for item in first.aggregates} == {
        "shared",
        "isolated",
        "no_board",
        "no_verifier",
    }
    assert all(item.best_score.sample_count == 2 for item in first.aggregates)
    assert {item.variant for item in first.ablations} == {"no_board", "no_verifier"}
    assert all(run.result.actions for run in first.runs)
    assert all(run.metrics.metrics_id for run in first.runs)
    report_path = tmp_path / "reports" / "experiment.json"
    write_experiment_report(first, report_path)
    persisted = json.loads(report_path.read_text(encoding="utf-8"))
    assert persisted["report_id"] == first.report_id
    assert len(persisted["runs"]) == 8


def test_trajectory_export_contains_observation_response_and_verdict_without_answers(
    tmp_path: Path,
) -> None:
    problem = next(item for item in build_fixtures()[1] if item.split is FixtureSplit.HOLDOUT)
    spec = AgentSpec(
        agent_id="greedy",
        strategy="greedy",
        token_budget=100,
        action_budget=1,
    )
    manifest = build_manifest(problem, agents=(spec,), rounds=1)
    with ArenaStore(tmp_path / "trajectory.sqlite") as store:
        result = ArenaEngine(store).execute(manifest)
    path = tmp_path / "exports" / "trajectory.jsonl"
    steps = export_trajectories(result, path)
    payload = path.read_text(encoding="utf-8")
    rows = [json.loads(line) for line in payload.splitlines()]
    assert len(rows) == len(steps) == 1
    assert rows[0]["observation"]["problem"]["split"] == "holdout"
    assert rows[0]["response"]["status"] == "submitted"
    assert rows[0]["verifier_verdict"]["valid"] is True
    assert "reference_makespan" not in payload
    assert "reference_schedule" not in payload
    assert "optimal_schedule" not in payload


def test_regression_gate_fails_on_quality_despite_high_activity(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    experiment = build_experiment_manifest(
        problem,
        seeds=(7,),
        rounds=2,
        agents=default_agent_specs(token_budget=200, action_budget=2),
    )
    with ArenaStore(tmp_path / "gates.sqlite") as store:
        report = run_experiment(store, experiment)
    shared = next(item for item in report.aggregates if item.variant == "shared")
    passing = evaluate_regression_gate(
        report,
        RegressionThresholds(
            min_valid_submission_rate=shared.valid_submission_rate_mean,
            max_tokens_per_improvement=shared.tokens_per_improvement_mean,
            min_best_score=shared.best_score.mean,
            min_shared_lift=report.shared_lift_over_isolated,
        ),
    )
    failing = evaluate_regression_gate(
        report,
        RegressionThresholds(min_best_score=shared.best_score.mean + 1),
    )
    assert passing.passed
    assert not passing.failures
    assert not failing.passed
    assert failing.observed_actions == shared.total_actions
    assert failing.observed_actions > 0
    assert failing.failures == ("best verified score is below threshold",)
