"""Deterministic multi-agent round engine with resumable execution."""

import random
from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator

from agent_arena.agents import (
    AgentBudget,
    AgentRequest,
    AgentResponse,
    AgentStrategy,
    ArenaView,
    CollaboratorStrategy,
    DeterministicStrategy,
    GreedyStrategy,
    LocalSearchStrategy,
    VisibleSolution,
    build_request,
    validate_response,
)
from agent_arena.canonical import content_id
from agent_arena.contracts import SchedulingProblem, StrictModel
from agent_arena.state import (
    ArenaStore,
    LeaderboardEntry,
    SolutionRecord,
)


class ArenaMode(StrEnum):
    SHARED = "shared"
    ISOLATED = "isolated"


StrategyName = Literal["deterministic", "greedy", "local-search", "collaborator"]
AttributionKind = Literal["original", "self_improved", "borrowed", "jointly_improved"]


class AgentSpec(StrictModel):
    agent_id: str = Field(min_length=2)
    strategy: StrategyName
    token_budget: int = Field(ge=0)
    action_budget: int = Field(ge=0)


class RunManifest(StrictModel):
    schema_version: Literal[1]
    manifest_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    run_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    problem: SchedulingProblem
    rounds: int = Field(ge=1, le=10_000)
    seed: int = Field(ge=0)
    mode: ArenaMode
    board_access: bool
    verifier_feedback: bool
    agents: tuple[AgentSpec, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_identity_and_agents(self) -> Self:
        agent_ids = [agent.agent_id for agent in self.agents]
        if len(agent_ids) != len(set(agent_ids)):
            raise ValueError("manifest agent IDs must be unique")
        for agent in self.agents:
            if agent.agent_id != agent.strategy:
                raise ValueError("built-in agent ID must match its strategy")
        payload = self.model_dump(mode="json", exclude={"manifest_id", "run_id"})
        if self.manifest_id != content_id(payload):
            raise ValueError("manifest_id does not match canonical manifest content")
        if self.run_id != content_id({"manifest_id": self.manifest_id}):
            raise ValueError("run_id does not match manifest identity")
        return self


class Attribution(StrictModel):
    kind: AttributionKind
    parent_solution_id: str | None
    parent_agent_id: str | None
    score_delta: int | None


class AgentAction(StrictModel):
    schema_version: Literal[1]
    action_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    run_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    round_number: int = Field(ge=1)
    order_index: int = Field(ge=0)
    agent_id: str = Field(min_length=2)
    request: AgentRequest
    response: AgentResponse
    solution_id: str | None
    post_id: str
    attribution: Attribution | None

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        if self.agent_id != self.response.agent_id:
            raise ValueError("action and response agent identities differ")
        if self.response.status == "submitted" and self.solution_id is None:
            raise ValueError("submitted action requires a solution ID")
        if self.response.status == "abstained" and self.solution_id is not None:
            raise ValueError("abstained action cannot have a solution ID")
        payload = self.model_dump(mode="json", exclude={"action_id"})
        if self.action_id != content_id(payload):
            raise ValueError("action_id does not match canonical action content")
        return self


class RunResult(StrictModel):
    schema_version: Literal[1]
    result_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    run_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    manifest_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    rounds_completed: int = Field(ge=0)
    actions: tuple[AgentAction, ...]
    leaderboard: tuple[LeaderboardEntry, ...]

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"result_id"})
        if self.result_id != content_id(payload):
            raise ValueError("result_id does not match canonical result content")
        return self


def build_manifest(
    problem: SchedulingProblem,
    *,
    agents: tuple[AgentSpec, ...],
    rounds: int = 10,
    seed: int = 0,
    mode: ArenaMode = ArenaMode.SHARED,
    board_access: bool = True,
    verifier_feedback: bool = True,
) -> RunManifest:
    draft = {
        "schema_version": 1,
        "problem": problem.model_dump(mode="json"),
        "rounds": rounds,
        "seed": seed,
        "mode": mode,
        "board_access": board_access,
        "verifier_feedback": verifier_feedback,
        "agents": [agent.model_dump(mode="json") for agent in agents],
    }
    manifest_id = content_id(draft)
    return RunManifest.model_validate(
        {
            **draft,
            "manifest_id": manifest_id,
            "run_id": content_id({"manifest_id": manifest_id}),
        }
    )


def default_agent_specs(
    *, token_budget: int = 1_000, action_budget: int = 10
) -> tuple[AgentSpec, ...]:
    strategies: tuple[StrategyName, ...] = (
        "deterministic",
        "greedy",
        "local-search",
        "collaborator",
    )
    return tuple(
        AgentSpec(
            agent_id=strategy,
            strategy=strategy,
            token_budget=token_budget,
            action_budget=action_budget,
        )
        for strategy in strategies
    )


def classify_attribution(
    agent_id: str,
    parent: SolutionRecord | None,
    child: SolutionRecord,
) -> Attribution:
    if parent is None:
        return Attribution(
            kind="original",
            parent_solution_id=None,
            parent_agent_id=None,
            score_delta=None,
        )
    parent_score = parent.verdict.score
    child_score = child.verdict.score
    score_delta = (
        child_score.scalar_score - parent_score.scalar_score
        if parent_score is not None and child_score is not None
        else None
    )
    if parent.agent_id == agent_id:
        kind: AttributionKind = "self_improved"
    elif score_delta is not None and score_delta > 0:
        kind = "jointly_improved"
    else:
        kind = "borrowed"
    return Attribution(
        kind=kind,
        parent_solution_id=parent.solution_id,
        parent_agent_id=parent.agent_id,
        score_delta=score_delta,
    )


def _leaderboard(solutions: tuple[SolutionRecord, ...]) -> tuple[LeaderboardEntry, ...]:
    valid = [solution for solution in solutions if solution.verdict.score is not None]
    valid.sort(
        key=lambda solution: (
            -solution.verdict.score.scalar_score,  # type: ignore[union-attr]
            solution.verdict.score.makespan,  # type: ignore[union-attr]
            solution.solution_id,
        )
    )
    return tuple(
        LeaderboardEntry(
            rank=rank,
            solution_id=solution.solution_id,
            agent_id=solution.agent_id,
            round_number=solution.round_number,
            parent_solution_id=solution.parent_solution_id,
            scalar_score=solution.verdict.score.scalar_score,  # type: ignore[union-attr]
            makespan=solution.verdict.score.makespan,  # type: ignore[union-attr]
            idle_time=solution.verdict.score.idle_time,  # type: ignore[union-attr]
            load_spread=solution.verdict.score.load_spread,  # type: ignore[union-attr]
        )
        for rank, solution in enumerate(valid, start=1)
    )


class ArenaEngine:
    def __init__(
        self,
        store: ArenaStore,
        strategies: dict[str, AgentStrategy] | None = None,
    ) -> None:
        self.store = store
        self.strategies = strategies or {
            "deterministic": DeterministicStrategy(),
            "greedy": GreedyStrategy(),
            "local-search": LocalSearchStrategy(),
            "collaborator": CollaboratorStrategy(),
        }

    def execute(self, manifest: RunManifest, *, max_rounds: int | None = None) -> RunResult:
        self.store.add_problem(manifest.problem)
        stop_at = manifest.rounds if max_rounds is None else min(max_rounds, manifest.rounds)
        for round_number in range(1, stop_at + 1):
            self._execute_round(manifest, round_number)
        return self._result(manifest)

    def _execute_round(self, manifest: RunManifest, round_number: int) -> None:
        if round_number in self._closed_rounds(manifest.run_id):
            return
        self.store.record_round(
            run_id=manifest.run_id,
            round_number=round_number,
            state="opened",
            manifest_id=manifest.manifest_id,
            idempotency_key=f"{manifest.run_id}:{round_number}:opened",
        )
        prior_actions = tuple(
            action
            for action in self._actions(manifest.run_id)
            if action.round_number < round_number
        )
        existing_agents = {
            action.agent_id
            for action in self._actions(manifest.run_id)
            if action.round_number == round_number
        }
        ordered_specs = self._agent_order(manifest, round_number)
        for order_index, spec in enumerate(ordered_specs):
            if spec.agent_id in existing_agents:
                continue
            self._execute_agent(
                manifest,
                spec,
                round_number=round_number,
                order_index=order_index,
                prior_actions=prior_actions,
            )
        self.store.record_round(
            run_id=manifest.run_id,
            round_number=round_number,
            state="closed",
            manifest_id=manifest.manifest_id,
            idempotency_key=f"{manifest.run_id}:{round_number}:closed",
        )

    def _execute_agent(
        self,
        manifest: RunManifest,
        spec: AgentSpec,
        *,
        round_number: int,
        order_index: int,
        prior_actions: tuple[AgentAction, ...],
    ) -> None:
        strategy = self.strategies[spec.strategy]
        if strategy.agent_id != spec.agent_id:
            raise ValueError("strategy identity does not match manifest agent")
        visible_actions = (
            prior_actions
            if manifest.mode is ArenaMode.SHARED
            else tuple(action for action in prior_actions if action.agent_id == spec.agent_id)
        )
        view = self._view(manifest, visible_actions)
        consumed = [action.response for action in prior_actions if action.agent_id == spec.agent_id]
        remaining = AgentBudget(
            token_limit=max(0, spec.token_budget - sum(item.tokens_used for item in consumed)),
            action_limit=max(0, spec.action_budget - sum(item.actions_used for item in consumed)),
        )
        request_seed = int(
            content_id(
                {
                    "run_id": manifest.run_id,
                    "round_number": round_number,
                    "agent_id": spec.agent_id,
                    "seed": manifest.seed,
                }
            )[:16],
            16,
        )
        request = build_request(
            manifest.problem,
            round_number=round_number,
            seed=request_seed,
            budget=remaining,
            view=view,
        )
        response = strategy.propose(request)
        if response.agent_id != spec.agent_id:
            raise ValueError("response identity does not match manifest agent")
        validate_response(request, response)
        solution = self._submit_solution(manifest, round_number, response)
        post = self.store.post_message(
            author_id=spec.agent_id,
            round_number=round_number,
            body=response.message,
            cited_solution_ids=response.cited_solution_ids,
            idempotency_key=f"{manifest.run_id}:{round_number}:{spec.agent_id}:post",
        )
        parent = (
            self.store.get_solution(response.parent_solution_id)
            if response.parent_solution_id is not None
            else None
        )
        attribution = (
            classify_attribution(spec.agent_id, parent, solution) if solution is not None else None
        )
        draft = {
            "schema_version": 1,
            "run_id": manifest.run_id,
            "round_number": round_number,
            "order_index": order_index,
            "agent_id": spec.agent_id,
            "request": request.model_dump(mode="json"),
            "response": response.model_dump(mode="json"),
            "solution_id": solution.solution_id if solution is not None else None,
            "post_id": post.post_id,
            "attribution": attribution.model_dump(mode="json") if attribution else None,
        }
        action_id = content_id(draft)
        self.store.record_agent_action(
            action_id=action_id,
            run_id=manifest.run_id,
            round_number=round_number,
            agent_id=spec.agent_id,
            action=draft,
            idempotency_key=f"{manifest.run_id}:{round_number}:{spec.agent_id}:action",
        )

    def _submit_solution(
        self,
        manifest: RunManifest,
        round_number: int,
        response: AgentResponse,
    ) -> SolutionRecord | None:
        if response.schedule is None:
            return None
        return self.store.submit_solution(
            manifest.problem,
            response.schedule,
            agent_id=response.agent_id,
            round_number=round_number,
            parent_solution_id=response.parent_solution_id,
            idempotency_key=(f"{manifest.run_id}:{round_number}:{response.agent_id}:solution"),
        )

    def _view(
        self,
        manifest: RunManifest,
        actions: tuple[AgentAction, ...],
    ) -> ArenaView:
        if not manifest.board_access:
            return ArenaView()
        solution_records = tuple(
            self.store.get_solution(action.solution_id)
            for action in actions
            if action.solution_id is not None
        )
        solutions = tuple(
            VisibleSolution.from_record(
                record,
                include_verdict=manifest.verifier_feedback,
            )
            for record in solution_records
        )
        posts = tuple(self.store.get_post(action.post_id) for action in actions)
        leaderboard = _leaderboard(solution_records) if manifest.verifier_feedback else ()
        return ArenaView(solutions=solutions, posts=posts, leaderboard=leaderboard)

    def _actions(self, run_id: str) -> tuple[AgentAction, ...]:
        actions = tuple(
            AgentAction.model_validate(payload) for payload in self.store.agent_actions(run_id)
        )
        return tuple(sorted(actions, key=lambda item: (item.round_number, item.order_index)))

    def _closed_rounds(self, run_id: str) -> set[int]:
        return {
            record.round_number for record in self.store.rounds(run_id) if record.state == "closed"
        }

    @staticmethod
    def _agent_order(manifest: RunManifest, round_number: int) -> tuple[AgentSpec, ...]:
        specs = list(manifest.agents)
        order_seed = int(
            content_id(
                {
                    "seed": manifest.seed,
                    "round_number": round_number,
                    "manifest_id": manifest.manifest_id,
                }
            )[:16],
            16,
        )
        random.Random(order_seed).shuffle(specs)
        return tuple(specs)

    def _result(self, manifest: RunManifest) -> RunResult:
        actions = self._actions(manifest.run_id)
        solutions = tuple(
            self.store.get_solution(action.solution_id)
            for action in actions
            if action.solution_id is not None
        )
        draft = {
            "schema_version": 1,
            "run_id": manifest.run_id,
            "manifest_id": manifest.manifest_id,
            "rounds_completed": len(self._closed_rounds(manifest.run_id)),
            "actions": [action.model_dump(mode="json") for action in actions],
            "leaderboard": [item.model_dump(mode="json") for item in _leaderboard(solutions)],
        }
        return RunResult.model_validate({**draft, "result_id": content_id(draft)})
