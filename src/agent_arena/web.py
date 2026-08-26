"""Read-only FastAPI dashboard over saved arena artifacts."""

from collections import defaultdict
from importlib.resources import files
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response

from agent_arena.arena import RunResult
from agent_arena.metrics import ExperimentReport, analyze_run
from agent_arena.verifier import verify
from agent_arena.version import __version__


def _asset(name: str) -> str:
    return files("agent_arena").joinpath("web_assets", name).read_text(encoding="utf-8")


def _load_result(path: Path) -> RunResult:
    return RunResult.model_validate_json(path.read_text(encoding="utf-8"))


def _load_report(path: Path | None) -> ExperimentReport | None:
    if path is None:
        return None
    return ExperimentReport.model_validate_json(path.read_text(encoding="utf-8"))


def dashboard_state(result: RunResult, report: ExperimentReport | None) -> dict[str, Any]:
    metrics = analyze_run(result)
    ranks = {entry.solution_id: entry.rank for entry in result.leaderboard}
    agents: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "tokens_used": 0,
            "actions_used": 0,
            "token_budget": 0,
            "action_budget": 0,
            "submissions": 0,
            "citations": 0,
        }
    )
    solutions: list[dict[str, Any]] = []
    traces: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    for action in result.actions:
        agent = agents[action.agent_id]
        agent["tokens_used"] += action.response.tokens_used
        agent["actions_used"] += action.response.actions_used
        agent["token_budget"] = max(agent["token_budget"], action.request.budget.token_limit)
        agent["action_budget"] = max(agent["action_budget"], action.request.budget.action_limit)
        agent["submissions"] += action.response.status == "submitted"
        agent["citations"] += len(action.response.cited_solution_ids)
        if action.response.schedule is None or action.solution_id is None:
            continue
        verdict = verify(action.request.problem, action.response.schedule)
        score = verdict.score
        solution = {
            "rank": ranks.get(action.solution_id),
            "solution_id": action.solution_id,
            "schedule_id": action.response.schedule.schedule_id,
            "agent_id": action.agent_id,
            "round_number": action.round_number,
            "valid": verdict.valid,
            "scalar_score": score.scalar_score if score is not None else None,
            "makespan": score.makespan if score is not None else None,
            "idle_time": score.idle_time if score is not None else None,
            "load_spread": score.load_spread if score is not None else None,
            "rationale": action.response.schedule.rationale,
            "attribution": (
                action.attribution.model_dump(mode="json")
                if action.attribution is not None
                else None
            ),
            "citations": list(action.response.cited_solution_ids),
        }
        solutions.append(solution)
        traces.append(
            {
                **solution,
                "rejection_codes": [item.code for item in verdict.violations],
                "trace": [item.model_dump(mode="json") for item in verdict.trace],
            }
        )
    for round_number in range(1, result.rounds_completed + 1):
        round_solutions = [item for item in solutions if item["round_number"] == round_number]
        scored = [
            int(item["scalar_score"])
            for item in round_solutions
            if item["scalar_score"] is not None
        ]
        rounds.append(
            {
                "round_number": round_number,
                "submissions": len(round_solutions),
                "best_score": max(scored) if scored else None,
            }
        )
    solutions.sort(
        key=lambda item: (
            item["rank"] is None,
            item["rank"] if item["rank"] is not None else 10**9,
            item["solution_id"] or "",
        )
    )
    aggregates = (
        [item.model_dump(mode="json") for item in report.aggregates] if report is not None else []
    )
    return {
        "version": __version__,
        "run": {
            "run_id": result.run_id,
            "result_id": result.result_id,
            "rounds_completed": result.rounds_completed,
            "agent_count": len(agents),
        },
        "metrics": metrics.model_dump(mode="json"),
        "rounds": rounds,
        "agents": [{"agent_id": key, **value} for key, value in sorted(agents.items())],
        "solutions": solutions,
        "traces": traces,
        "collaboration": [
            item
            for item in solutions
            if item["citations"] or (item["attribution"] or {}).get("parent_solution_id")
        ],
        "experiments": aggregates,
        "ablations": (
            [item.model_dump(mode="json") for item in report.ablations]
            if report is not None
            else []
        ),
        "shared_lift_over_isolated": (
            report.shared_lift_over_isolated if report is not None else None
        ),
    }


def create_app(result_path: Path, report_path: Path | None = None) -> FastAPI:
    app = FastAPI(
        title="Verifier-Backed Agent Arena",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
    )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index() -> str:
        return _asset("index.html")

    @app.get("/styles.css", include_in_schema=False)
    def styles() -> Response:
        return Response(_asset("styles.css"), media_type="text/css")

    @app.get("/app.js", include_in_schema=False)
    def script() -> Response:
        return Response(_asset("app.js"), media_type="text/javascript")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/api/state")
    def state() -> dict[str, Any]:
        return dashboard_state(_load_result(result_path), _load_report(report_path))

    return app
