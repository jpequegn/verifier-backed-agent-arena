"""Reproducible experiment metrics, ablations, trajectories, and gates."""

import math
import statistics
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, model_validator

from agent_arena.agents import AgentRequest, AgentResponse
from agent_arena.arena import (
    AgentSpec,
    ArenaEngine,
    ArenaMode,
    Attribution,
    RunResult,
    build_manifest,
)
from agent_arena.canonical import canonical_json, content_id
from agent_arena.contracts import SchedulingProblem, StrictModel
from agent_arena.state import ArenaStore
from agent_arena.verifier import VerificationVerdict, verify

VariantName = Literal["shared", "isolated", "no_board", "no_verifier"]
AblationName = Literal["no_board", "no_verifier"]


class ExperimentManifest(StrictModel):
    schema_version: Literal[1]
    experiment_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    problem: SchedulingProblem
    seeds: tuple[int, ...] = Field(min_length=1)
    rounds: int = Field(ge=1)
    agents: tuple[AgentSpec, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if len(self.seeds) != len(set(self.seeds)):
            raise ValueError("experiment seeds must be unique")
        payload = self.model_dump(mode="json", exclude={"experiment_id"})
        if self.experiment_id != content_id(payload):
            raise ValueError("experiment_id does not match canonical experiment content")
        return self


class RoundScore(StrictModel):
    round_number: int = Field(ge=1)
    best_score: int | None


class RunMetrics(StrictModel):
    metrics_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    run_id: str
    best_score: int | None
    best_score_progression: tuple[RoundScore, ...]
    valid_submission_rate: float = Field(ge=0, le=1)
    tokens_per_improvement: float | None = Field(default=None, ge=0)
    borrowing_rate: float = Field(ge=0, le=1)
    citation_rate: float = Field(ge=0, le=1)
    diversity_rate: float = Field(ge=0, le=1)
    time_to_best_round: int | None = Field(default=None, ge=1)
    verified_improvements: int = Field(ge=0)
    submitted: int = Field(ge=0)
    total_actions: int = Field(ge=0)
    total_tokens: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"metrics_id"})
        if self.metrics_id != content_id(payload):
            raise ValueError("metrics_id does not match canonical metric content")
        return self


class TrajectoryStep(StrictModel):
    trajectory_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    run_id: str
    round_number: int
    agent_id: str
    observation: AgentRequest
    response: AgentResponse
    attribution: Attribution | None
    verifier_verdict: VerificationVerdict | None

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"trajectory_id"})
        if self.trajectory_id != content_id(payload):
            raise ValueError("trajectory_id does not match canonical trajectory content")
        return self


class ConfidenceInterval(StrictModel):
    mean: float
    lower: float
    upper: float
    sample_count: int = Field(ge=1)


class VariantAggregate(StrictModel):
    variant: VariantName
    run_count: int = Field(ge=1)
    best_score: ConfidenceInterval
    valid_submission_rate_mean: float = Field(ge=0, le=1)
    tokens_per_improvement_mean: float | None = Field(default=None, ge=0)
    borrowing_rate_mean: float = Field(ge=0, le=1)
    diversity_rate_mean: float = Field(ge=0, le=1)
    total_actions: int = Field(ge=0)


class VariantRun(StrictModel):
    variant: VariantName
    seed: int
    result: RunResult
    metrics: RunMetrics


class AblationResult(StrictModel):
    variant: AblationName
    best_score_delta_from_shared: float
    valid_rate_delta_from_shared: float


class ExperimentReport(StrictModel):
    schema_version: Literal[1]
    report_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    experiment_id: str
    runs: tuple[VariantRun, ...]
    aggregates: tuple[VariantAggregate, ...]
    shared_lift_over_isolated: float
    ablations: tuple[AblationResult, ...]

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"report_id"})
        if self.report_id != content_id(payload):
            raise ValueError("report_id does not match canonical report content")
        return self


class RegressionThresholds(StrictModel):
    min_valid_submission_rate: float | None = Field(default=None, ge=0, le=1)
    max_tokens_per_improvement: float | None = Field(default=None, ge=0)
    min_best_score: float | None = None
    min_shared_lift: float | None = None


class GateResult(StrictModel):
    passed: bool
    failures: tuple[str, ...]
    observed_actions: int = Field(ge=0)


def build_experiment_manifest(
    problem: SchedulingProblem,
    *,
    seeds: tuple[int, ...],
    rounds: int,
    agents: tuple[AgentSpec, ...],
) -> ExperimentManifest:
    draft = {
        "schema_version": 1,
        "problem": problem.model_dump(mode="json"),
        "seeds": seeds,
        "rounds": rounds,
        "agents": [agent.model_dump(mode="json") for agent in agents],
    }
    return ExperimentManifest.model_validate({**draft, "experiment_id": content_id(draft)})


def analyze_run(result: RunResult) -> RunMetrics:
    scored_actions: list[tuple[int, int, str]] = []
    valid_submissions = 0
    schedule_content_ids: set[str] = set()
    submitted = 0
    for action in result.actions:
        if action.response.schedule is None:
            continue
        submitted += 1
        verdict = verify(action.request.problem, action.response.schedule)
        if not verdict.valid or verdict.score is None:
            continue
        valid_submissions += 1
        schedule_content_ids.add(verdict.schedule_content_id)
        scored_actions.append((action.round_number, verdict.score.scalar_score, action.action_id))

    best_so_far: int | None = None
    improvements = 0
    progression = []
    for round_number in range(1, result.rounds_completed + 1):
        round_scores = [
            score for round_value, score, _ in scored_actions if round_value == round_number
        ]
        if round_scores:
            round_best = max(round_scores)
            if best_so_far is None or round_best > best_so_far:
                best_so_far = round_best
                improvements += 1
        progression.append(RoundScore(round_number=round_number, best_score=best_so_far))

    total_tokens = sum(action.response.tokens_used for action in result.actions)
    borrowed = sum(
        action.attribution is not None
        and action.attribution.kind in ("borrowed", "jointly_improved")
        for action in result.actions
    )
    cited = sum(bool(action.response.cited_solution_ids) for action in result.actions)
    final_best = max((score for _, score, _ in scored_actions), default=None)
    time_to_best = (
        min(round_number for round_number, score, _ in scored_actions if score == final_best)
        if final_best is not None
        else None
    )
    draft = {
        "run_id": result.run_id,
        "best_score": final_best,
        "best_score_progression": [item.model_dump(mode="json") for item in progression],
        "valid_submission_rate": valid_submissions / submitted if submitted else 0.0,
        "tokens_per_improvement": total_tokens / improvements if improvements else None,
        "borrowing_rate": borrowed / submitted if submitted else 0.0,
        "citation_rate": cited / submitted if submitted else 0.0,
        "diversity_rate": len(schedule_content_ids) / submitted if submitted else 0.0,
        "time_to_best_round": time_to_best,
        "verified_improvements": improvements,
        "submitted": submitted,
        "total_actions": len(result.actions),
        "total_tokens": total_tokens,
    }
    return RunMetrics.model_validate({**draft, "metrics_id": content_id(draft)})


def trajectory_steps(result: RunResult) -> tuple[TrajectoryStep, ...]:
    steps = []
    for action in result.actions:
        verdict = (
            verify(action.request.problem, action.response.schedule)
            if action.response.schedule is not None
            else None
        )
        draft = {
            "run_id": result.run_id,
            "round_number": action.round_number,
            "agent_id": action.agent_id,
            "observation": action.request.model_dump(mode="json"),
            "response": action.response.model_dump(mode="json"),
            "attribution": (
                action.attribution.model_dump(mode="json")
                if action.attribution is not None
                else None
            ),
            "verifier_verdict": verdict.model_dump(mode="json") if verdict is not None else None,
        }
        steps.append(TrajectoryStep.model_validate({**draft, "trajectory_id": content_id(draft)}))
    return tuple(steps)


def export_trajectories(result: RunResult, path: Path) -> tuple[TrajectoryStep, ...]:
    steps = trajectory_steps(result)
    serialized = "".join(f"{canonical_json(step.model_dump(mode='json'))}\n" for step in steps)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(serialized, encoding="utf-8")
    return steps


def write_experiment_report(report: ExperimentReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = canonical_json(report.model_dump(mode="json"))
    path.write_text(f"{serialized}\n", encoding="utf-8")


def _confidence(values: list[float]) -> ConfidenceInterval:
    mean = statistics.fmean(values)
    margin = 1.96 * statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else 0.0
    return ConfidenceInterval(
        mean=mean,
        lower=mean - margin,
        upper=mean + margin,
        sample_count=len(values),
    )


def _aggregate(variant: VariantName, runs: list[VariantRun]) -> VariantAggregate:
    best_scores = [float(run.metrics.best_score or 0) for run in runs]
    costs = [
        run.metrics.tokens_per_improvement
        for run in runs
        if run.metrics.tokens_per_improvement is not None
    ]
    return VariantAggregate(
        variant=variant,
        run_count=len(runs),
        best_score=_confidence(best_scores),
        valid_submission_rate_mean=statistics.fmean(
            run.metrics.valid_submission_rate for run in runs
        ),
        tokens_per_improvement_mean=statistics.fmean(costs) if costs else None,
        borrowing_rate_mean=statistics.fmean(run.metrics.borrowing_rate for run in runs),
        diversity_rate_mean=statistics.fmean(run.metrics.diversity_rate for run in runs),
        total_actions=sum(run.metrics.total_actions for run in runs),
    )


def run_experiment(store: ArenaStore, manifest: ExperimentManifest) -> ExperimentReport:
    variants: tuple[VariantName, ...] = (
        "shared",
        "isolated",
        "no_board",
        "no_verifier",
    )
    runs = []
    for variant in variants:
        for seed in manifest.seeds:
            run_manifest = build_manifest(
                manifest.problem,
                agents=manifest.agents,
                rounds=manifest.rounds,
                seed=seed,
                mode=ArenaMode.ISOLATED if variant == "isolated" else ArenaMode.SHARED,
                board_access=variant != "no_board",
                verifier_feedback=variant != "no_verifier",
            )
            result = ArenaEngine(store).execute(run_manifest)
            runs.append(
                VariantRun(
                    variant=variant,
                    seed=seed,
                    result=result,
                    metrics=analyze_run(result),
                )
            )
    aggregates = tuple(
        _aggregate(variant, [run for run in runs if run.variant == variant]) for variant in variants
    )
    by_variant = {aggregate.variant: aggregate for aggregate in aggregates}
    shared = by_variant["shared"]
    isolated = by_variant["isolated"]
    ablation_variants: tuple[AblationName, ...] = ("no_board", "no_verifier")
    ablations = tuple(
        AblationResult(
            variant=variant,
            best_score_delta_from_shared=(
                by_variant[variant].best_score.mean - shared.best_score.mean
            ),
            valid_rate_delta_from_shared=(
                by_variant[variant].valid_submission_rate_mean - shared.valid_submission_rate_mean
            ),
        )
        for variant in ablation_variants
    )
    draft = {
        "schema_version": 1,
        "experiment_id": manifest.experiment_id,
        "runs": [run.model_dump(mode="json") for run in runs],
        "aggregates": [aggregate.model_dump(mode="json") for aggregate in aggregates],
        "shared_lift_over_isolated": shared.best_score.mean - isolated.best_score.mean,
        "ablations": [ablation.model_dump(mode="json") for ablation in ablations],
    }
    return ExperimentReport.model_validate({**draft, "report_id": content_id(draft)})


def evaluate_regression_gate(
    report: ExperimentReport,
    thresholds: RegressionThresholds,
) -> GateResult:
    shared = next(item for item in report.aggregates if item.variant == "shared")
    failures = []
    if (
        thresholds.min_valid_submission_rate is not None
        and shared.valid_submission_rate_mean < thresholds.min_valid_submission_rate
    ):
        failures.append("valid submission rate is below threshold")
    if thresholds.max_tokens_per_improvement is not None:
        cost = shared.tokens_per_improvement_mean
        if cost is None or cost > thresholds.max_tokens_per_improvement:
            failures.append("tokens per verified improvement exceed threshold")
    if thresholds.min_best_score is not None and shared.best_score.mean < thresholds.min_best_score:
        failures.append("best verified score is below threshold")
    if (
        thresholds.min_shared_lift is not None
        and report.shared_lift_over_isolated < thresholds.min_shared_lift
    ):
        failures.append("shared lift over isolated is below threshold")
    return GateResult(
        passed=not failures,
        failures=tuple(failures),
        observed_actions=shared.total_actions,
    )
