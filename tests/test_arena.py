from pathlib import Path

import pytest

from agent_arena.agents import AgentBudget, DeterministicStrategy, GreedyStrategy, build_request
from agent_arena.arena import (
    AgentSpec,
    ArenaEngine,
    ArenaMode,
    build_manifest,
    classify_attribution,
    default_agent_specs,
)
from agent_arena.fixtures import build_fixtures
from agent_arena.state import ArenaStore


def _manifest(*, mode: ArenaMode = ArenaMode.SHARED, rounds: int = 10):
    problem = build_fixtures()[1][0]
    return build_manifest(
        problem,
        agents=default_agent_specs(token_budget=1_000, action_budget=10),
        rounds=rounds,
        seed=2026,
        mode=mode,
    )


def test_ten_round_arena_and_agent_order_are_deterministic(tmp_path: Path) -> None:
    manifest = _manifest()
    results = []
    for name in ("first.sqlite", "second.sqlite"):
        with ArenaStore(tmp_path / name) as store:
            results.append(ArenaEngine(store).execute(manifest))
    first, second = results
    assert first.result_id == second.result_id
    assert first.run_id == second.run_id == manifest.run_id
    assert first.rounds_completed == 10
    assert len(first.actions) == 40
    first_orders = {
        round_number: tuple(
            action.agent_id for action in first.actions if action.round_number == round_number
        )
        for round_number in range(1, 11)
    }
    second_orders = {
        round_number: tuple(
            action.agent_id for action in second.actions if action.round_number == round_number
        )
        for round_number in range(1, 11)
    }
    assert first_orders == second_orders
    assert len(set(first_orders.values())) > 1


def test_cumulative_agent_budgets_are_never_exceeded(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    spec = AgentSpec(
        agent_id="greedy",
        strategy="greedy",
        token_budget=70,
        action_budget=2,
    )
    manifest = build_manifest(problem, agents=(spec,), rounds=10)
    with ArenaStore(tmp_path / "budget.sqlite") as store:
        result = ArenaEngine(store).execute(manifest)
    responses = [action.response for action in result.actions]
    assert sum(response.tokens_used for response in responses) == spec.token_budget
    assert sum(response.actions_used for response in responses) == spec.action_budget
    assert [response.status for response in responses].count("submitted") == 2
    assert [response.status for response in responses].count("abstained") == 8


def test_engine_rejects_a_strategy_that_overspends(tmp_path: Path) -> None:
    class OverspendingStrategy:
        agent_id = "greedy"

        def propose(self, request):
            larger_request = build_request(
                request.problem,
                round_number=request.round_number,
                seed=request.seed,
                budget=AgentBudget(token_limit=100, action_limit=1),
                view=request.view,
            )
            return GreedyStrategy().propose(larger_request)

    problem = build_fixtures()[1][0]
    spec = AgentSpec(
        agent_id="greedy",
        strategy="greedy",
        token_budget=10,
        action_budget=1,
    )
    manifest = build_manifest(problem, agents=(spec,), rounds=1)
    with (
        ArenaStore(tmp_path / "overspend.sqlite") as store,
        pytest.raises(ValueError, match="token budget"),
    ):
        ArenaEngine(store, strategies={"greedy": OverspendingStrategy()}).execute(manifest)


def test_resume_matches_uninterrupted_final_result(tmp_path: Path) -> None:
    manifest = _manifest()
    with ArenaStore(tmp_path / "continuous.sqlite") as store:
        continuous = ArenaEngine(store).execute(manifest)
    interrupted_path = tmp_path / "resumed.sqlite"
    with ArenaStore(interrupted_path) as store:
        partial = ArenaEngine(store).execute(manifest, max_rounds=4)
        assert partial.rounds_completed == 4
    with ArenaStore(interrupted_path) as store:
        resumed = ArenaEngine(store).execute(manifest)
    assert resumed.run_id == continuous.run_id
    assert resumed.result_id == continuous.result_id
    assert resumed.actions == continuous.actions


def test_shared_and_isolated_modes_control_cross_agent_visibility(tmp_path: Path) -> None:
    shared = _manifest(mode=ArenaMode.SHARED, rounds=2)
    isolated = _manifest(mode=ArenaMode.ISOLATED, rounds=2)
    with ArenaStore(tmp_path / "shared.sqlite") as store:
        shared_result = ArenaEngine(store).execute(shared)
    with ArenaStore(tmp_path / "isolated.sqlite") as store:
        isolated_result = ArenaEngine(store).execute(isolated)

    shared_second_round = [action for action in shared_result.actions if action.round_number == 2]
    isolated_second_round = [
        action for action in isolated_result.actions if action.round_number == 2
    ]
    assert any(
        solution.agent_id != action.agent_id
        for action in shared_second_round
        for solution in action.request.view.solutions
    )
    assert all(
        solution.agent_id == action.agent_id
        for action in isolated_second_round
        for solution in action.request.view.solutions
    )
    assert all(
        action.attribution is None or action.attribution.parent_agent_id in (None, action.agent_id)
        for action in isolated_result.actions
    )


def test_attribution_distinguishes_original_borrowed_and_joint_improvement(
    tmp_path: Path,
) -> None:
    problem = build_fixtures()[1][0]
    request = build_request(
        problem,
        round_number=1,
        seed=1,
        budget=AgentBudget(token_limit=100, action_limit=1),
    )
    baseline = DeterministicStrategy().propose(request).schedule
    improved = GreedyStrategy().propose(request).schedule
    assert baseline is not None
    assert improved is not None
    with ArenaStore(tmp_path / "attribution.sqlite") as store:
        parent = store.submit_solution(
            problem,
            baseline,
            agent_id="deterministic",
            round_number=1,
            idempotency_key="parent",
        )
        borrowed = store.submit_solution(
            problem,
            baseline,
            agent_id="collaborator",
            round_number=2,
            parent_solution_id=parent.solution_id,
            idempotency_key="borrowed",
        )
        joint = store.submit_solution(
            problem,
            improved,
            agent_id="greedy",
            round_number=2,
            parent_solution_id=parent.solution_id,
            idempotency_key="joint",
        )
    assert classify_attribution("deterministic", None, parent).kind == "original"
    assert classify_attribution("collaborator", parent, borrowed).kind == "borrowed"
    joint_attribution = classify_attribution("greedy", parent, joint)
    assert joint_attribution.kind == "jointly_improved"
    assert joint_attribution.score_delta is not None
    assert joint_attribution.score_delta > 0


def test_verifier_feedback_can_be_hidden_without_hiding_shared_solutions(
    tmp_path: Path,
) -> None:
    problem = build_fixtures()[1][0]
    manifest = build_manifest(
        problem,
        agents=default_agent_specs(token_budget=1_000, action_budget=2),
        rounds=2,
        verifier_feedback=False,
    )
    with ArenaStore(tmp_path / "no-feedback.sqlite") as store:
        result = ArenaEngine(store).execute(manifest)
    second_round = [action for action in result.actions if action.round_number == 2]
    assert all(action.request.view.solutions for action in second_round)
    assert all(not action.request.view.leaderboard for action in second_round)
    assert all(
        solution.verdict is None
        for action in second_round
        for solution in action.request.view.solutions
    )
