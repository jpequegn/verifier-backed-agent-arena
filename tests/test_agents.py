import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent_arena.agents import (
    AgentBudget,
    AgentResponse,
    ArenaView,
    CollaboratorStrategy,
    DeterministicStrategy,
    GreedyStrategy,
    LocalSearchStrategy,
    ProviderAgent,
    VisibleSolution,
    build_request,
)
from agent_arena.canonical import content_id
from agent_arena.fixtures import build_fixtures
from agent_arena.state import ArenaStore
from agent_arena.verifier import verify


class StubProvider:
    name = "stub"

    def __init__(self, response: str) -> None:
        self.response = response
        self.request = ""

    def complete(self, request_json: str) -> str:
        self.request = request_json
        return self.response


def test_all_local_strategies_are_deterministic_and_valid() -> None:
    problem = build_fixtures()[1][0]
    request = build_request(
        problem,
        round_number=1,
        seed=42,
        budget=AgentBudget(token_limit=100, action_limit=1),
    )
    for strategy in (
        DeterministicStrategy(),
        GreedyStrategy(),
        LocalSearchStrategy(),
        CollaboratorStrategy(),
    ):
        first = strategy.propose(request)
        assert first == strategy.propose(request)
        assert first.schedule is not None
        assert verify(problem, first.schedule).valid
        assert first.tokens_used <= request.budget.token_limit


def test_strategies_abstain_when_budget_is_insufficient() -> None:
    problem = build_fixtures()[1][0]
    request = build_request(
        problem,
        round_number=1,
        seed=42,
        budget=AgentBudget(token_limit=0, action_limit=0),
    )
    response = GreedyStrategy().propose(request)
    assert response.status == "abstained"
    assert response.schedule is None
    assert response.tokens_used == 0


def test_collaborator_cites_parent_without_mutating_it(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    baseline_request = build_request(
        problem,
        round_number=0,
        seed=1,
        budget=AgentBudget(token_limit=100, action_limit=1),
    )
    baseline_schedule = DeterministicStrategy().propose(baseline_request).schedule
    assert baseline_schedule is not None
    with ArenaStore(tmp_path / "arena.sqlite") as store:
        parent = store.submit_solution(
            problem,
            baseline_schedule,
            agent_id="baseline",
            round_number=0,
            idempotency_key="baseline",
        )
        original_parent = parent.model_copy(deep=True)
        view = ArenaView(
            solutions=tuple(
                VisibleSolution.from_record(item) for item in store.solutions(problem.problem_id)
            ),
            posts=store.posts(),
            leaderboard=store.leaderboard(problem.problem_id),
        )
        request = build_request(
            problem,
            round_number=1,
            seed=2,
            budget=AgentBudget(token_limit=100, action_limit=1),
            view=view,
        )
        response = CollaboratorStrategy().propose(request)
        assert response.parent_solution_id == parent.solution_id
        assert response.cited_solution_ids == (parent.solution_id,)
        assert store.get_solution(parent.solution_id) == original_parent
        assert response.schedule is not None
        assert verify(problem, response.schedule).valid


def test_provider_response_is_validated_and_identity_bound() -> None:
    problem = build_fixtures()[1][0]
    request = build_request(
        problem,
        round_number=1,
        seed=2,
        budget=AgentBudget(token_limit=100, action_limit=1),
    )
    local = GreedyStrategy().propose(request)
    provider = StubProvider(json.dumps(local.model_dump(mode="json")))
    response = ProviderAgent("greedy", provider).propose(request)
    assert response == local
    assert json.loads(provider.request)["request_id"] == request.request_id


def test_malformed_provider_and_invented_citations_fail_closed() -> None:
    problem = build_fixtures()[1][0]
    request = build_request(
        problem,
        round_number=1,
        seed=2,
        budget=AgentBudget(token_limit=100, action_limit=1),
    )
    with pytest.raises(ValidationError):
        ProviderAgent("external", StubProvider("not-json")).propose(request)

    draft = GreedyStrategy().propose(request).model_dump(mode="json", exclude={"response_id"})
    draft["cited_solution_ids"] = ["0" * 64]
    fabricated = AgentResponse.model_validate({**draft, "response_id": content_id(draft)})
    provider = StubProvider(json.dumps(fabricated.model_dump(mode="json")))
    with pytest.raises(ValueError, match="outside its visible state"):
        ProviderAgent("greedy", provider).propose(request)


def test_provider_cannot_exceed_budget_or_change_identity() -> None:
    problem = build_fixtures()[1][0]
    request = build_request(
        problem,
        round_number=1,
        seed=2,
        budget=AgentBudget(token_limit=10, action_limit=1),
    )
    larger_request = build_request(
        problem,
        round_number=1,
        seed=2,
        budget=AgentBudget(token_limit=100, action_limit=1),
    )
    response = GreedyStrategy().propose(larger_request)
    provider = StubProvider(json.dumps(response.model_dump(mode="json")))
    with pytest.raises(ValueError, match="token budget"):
        ProviderAgent("greedy", provider).propose(request)
    with pytest.raises(ValueError, match="identity"):
        ProviderAgent("another-agent", provider).propose(larger_request)
