"""Provider-neutral agent protocol and deterministic local strategies."""

from typing import Literal, Protocol, Self

from pydantic import Field, model_validator

from agent_arena.canonical import canonical_json, content_id
from agent_arena.contracts import Assignment, Schedule, SchedulingProblem, StrictModel
from agent_arena.fixtures import duration_on
from agent_arena.state import DiscussionPost, LeaderboardEntry, SolutionRecord
from agent_arena.verifier import VerificationVerdict, verify


class AgentBudget(StrictModel):
    token_limit: int = Field(ge=0)
    action_limit: int = Field(ge=0)


class VisibleSolution(StrictModel):
    solution_id: str
    problem_id: str
    agent_id: str
    round_number: int
    parent_solution_id: str | None
    schedule: Schedule
    verdict: VerificationVerdict | None

    @classmethod
    def from_record(
        cls,
        record: SolutionRecord,
        *,
        include_verdict: bool = True,
    ) -> Self:
        return cls(
            solution_id=record.solution_id,
            problem_id=record.problem_id,
            agent_id=record.agent_id,
            round_number=record.round_number,
            parent_solution_id=record.parent_solution_id,
            schedule=record.schedule,
            verdict=record.verdict if include_verdict else None,
        )


class ArenaView(StrictModel):
    solutions: tuple[VisibleSolution, ...] = ()
    posts: tuple[DiscussionPost, ...] = ()
    leaderboard: tuple[LeaderboardEntry, ...] = ()


class AgentRequest(StrictModel):
    schema_version: Literal[1]
    request_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    problem: SchedulingProblem
    round_number: int = Field(ge=0)
    seed: int = Field(ge=0)
    budget: AgentBudget
    view: ArenaView

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"request_id"})
        if self.request_id != content_id(payload):
            raise ValueError("request_id does not match canonical request content")
        return self


class AgentResponse(StrictModel):
    schema_version: Literal[1]
    response_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    agent_id: str = Field(min_length=2)
    status: Literal["submitted", "abstained"]
    schedule: Schedule | None
    parent_solution_id: str | None
    cited_solution_ids: tuple[str, ...]
    message: str = Field(min_length=3, max_length=2_000)
    tokens_used: int = Field(ge=0)
    actions_used: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_status_and_identity(self) -> Self:
        if self.status == "submitted" and self.schedule is None:
            raise ValueError("submitted response requires a schedule")
        if self.status == "abstained" and self.schedule is not None:
            raise ValueError("abstained response cannot contain a schedule")
        payload = self.model_dump(mode="json", exclude={"response_id"})
        if self.response_id != content_id(payload):
            raise ValueError("response_id does not match canonical response content")
        return self


class AgentStrategy(Protocol):
    agent_id: str

    def propose(self, request: AgentRequest) -> AgentResponse: ...


class AgentProvider(Protocol):
    @property
    def name(self) -> str: ...

    def complete(self, request_json: str) -> str: ...


def build_request(
    problem: SchedulingProblem,
    *,
    round_number: int,
    seed: int,
    budget: AgentBudget,
    view: ArenaView | None = None,
) -> AgentRequest:
    resolved_view = view or ArenaView()
    draft = {
        "schema_version": 1,
        "problem": problem.model_dump(mode="json"),
        "round_number": round_number,
        "seed": seed,
        "budget": budget.model_dump(mode="json"),
        "view": resolved_view.model_dump(mode="json"),
    }
    return AgentRequest.model_validate({**draft, "request_id": content_id(draft)})


def validate_response(request: AgentRequest, response: AgentResponse) -> AgentResponse:
    if response.tokens_used > request.budget.token_limit:
        raise ValueError("agent response exceeds token budget")
    if response.actions_used > request.budget.action_limit:
        raise ValueError("agent response exceeds action budget")
    if response.schedule is not None and response.schedule.problem_id != request.problem.problem_id:
        raise ValueError("agent schedule targets another problem")
    visible_ids = {item.solution_id for item in request.view.solutions}
    cited_ids = set(response.cited_solution_ids)
    if response.parent_solution_id is not None:
        cited_ids.add(response.parent_solution_id)
    if not cited_ids <= visible_ids:
        raise ValueError("agent response cites a solution outside its visible state")
    return response


def _response(
    agent_id: str,
    *,
    status: Literal["submitted", "abstained"],
    schedule: Schedule | None,
    message: str,
    tokens_used: int,
    actions_used: int,
    parent_solution_id: str | None = None,
    cited_solution_ids: tuple[str, ...] = (),
) -> AgentResponse:
    draft = {
        "schema_version": 1,
        "agent_id": agent_id,
        "status": status,
        "schedule": schedule.model_dump(mode="json") if schedule is not None else None,
        "parent_solution_id": parent_solution_id,
        "cited_solution_ids": cited_solution_ids,
        "message": message,
        "tokens_used": tokens_used,
        "actions_used": actions_used,
    }
    return AgentResponse.model_validate({**draft, "response_id": content_id(draft)})


def _schedule(
    problem: SchedulingProblem,
    *,
    longest_first: bool,
    prefer_earliest_finish: bool,
    preferred_machines: dict[str, str] | None = None,
    rationale: str,
) -> Schedule:
    unscheduled = {job.job_id: job for job in problem.jobs}
    machine_available = {machine.machine_id: 0 for machine in problem.machines}
    job_ends: dict[str, int] = {}
    assignments = []
    while unscheduled:
        ready = [job for job in unscheduled.values() if set(job.predecessors) <= job_ends.keys()]
        job = min(
            ready,
            key=(
                (lambda item: (-item.base_duration, item.job_id))
                if longest_first
                else (lambda item: item.job_id)
            ),
        )
        eligible = [
            machine
            for machine in problem.machines
            if job.required_capability in machine.capabilities
        ]
        predecessor_end = max((job_ends[item] for item in job.predecessors), default=0)

        preferred = (preferred_machines or {}).get(job.job_id)
        if preferred is not None and preferred in {item.machine_id for item in eligible}:
            machine = next(item for item in eligible if item.machine_id == preferred)
        elif prefer_earliest_finish:
            machine = min(
                (
                    max(machine_available[item.machine_id], job.release_time, predecessor_end)
                    + duration_on(job, item),
                    item.machine_id,
                    item,
                )
                for item in eligible
            )[2]
        else:
            machine = min(eligible, key=lambda item: item.machine_id)
        start = max(machine_available[machine.machine_id], job.release_time, predecessor_end)
        end = start + duration_on(job, machine)
        assignments.append(
            Assignment(job_id=job.job_id, machine_id=machine.machine_id, start=start, end=end)
        )
        machine_available[machine.machine_id] = end
        job_ends[job.job_id] = end
        del unscheduled[job.job_id]
    draft = {
        "schema_version": 1,
        "problem_id": problem.problem_id,
        "assignments": [item.model_dump(mode="json") for item in assignments],
        "claimed_score": None,
        "rationale": rationale,
    }
    return Schedule.model_validate({**draft, "schedule_id": content_id(draft)})


def _best_visible(request: AgentRequest) -> VisibleSolution | None:
    if not request.view.leaderboard:
        return None
    best_id = request.view.leaderboard[0].solution_id
    return next((item for item in request.view.solutions if item.solution_id == best_id), None)


class DeterministicStrategy:
    agent_id = "deterministic"
    token_cost = 20

    def propose(self, request: AgentRequest) -> AgentResponse:
        if request.budget.token_limit < self.token_cost or request.budget.action_limit < 1:
            return _response(
                self.agent_id,
                status="abstained",
                schedule=None,
                message="Budget is insufficient for a schedule submission.",
                tokens_used=0,
                actions_used=0,
            )
        response = self._propose(request)
        return validate_response(request, response)

    def _propose(self, request: AgentRequest) -> AgentResponse:
        schedule = _schedule(
            request.problem,
            longest_first=False,
            prefer_earliest_finish=False,
            rationale="Fixed-order deterministic baseline.",
        )
        return _response(
            self.agent_id,
            status="submitted",
            schedule=schedule,
            message="Submitted fixed-order baseline schedule.",
            tokens_used=self.token_cost,
            actions_used=1,
        )


class GreedyStrategy(DeterministicStrategy):
    agent_id = "greedy"
    token_cost = 35

    def _propose(self, request: AgentRequest) -> AgentResponse:
        schedule = _schedule(
            request.problem,
            longest_first=True,
            prefer_earliest_finish=True,
            rationale="Longest-ready-job, earliest-finish greedy schedule.",
        )
        return _response(
            self.agent_id,
            status="submitted",
            schedule=schedule,
            message="Prioritized long ready jobs and earliest finishing eligible machines.",
            tokens_used=self.token_cost,
            actions_used=1,
        )


class LocalSearchStrategy(DeterministicStrategy):
    agent_id = "local-search"
    token_cost = 55

    def _propose(self, request: AgentRequest) -> AgentResponse:
        parent = _best_visible(request)
        baseline = (
            parent.schedule
            if parent is not None
            else _schedule(
                request.problem,
                longest_first=True,
                prefer_earliest_finish=True,
                rationale="Local-search starting schedule.",
            )
        )
        candidates = [baseline]
        preferred = {item.job_id: item.machine_id for item in baseline.assignments}
        jobs = {item.job_id: item for item in request.problem.jobs}
        for assignment in baseline.assignments:
            job = jobs[assignment.job_id]
            alternatives = [
                machine.machine_id
                for machine in request.problem.machines
                if job.required_capability in machine.capabilities
                and machine.machine_id != assignment.machine_id
            ]
            for machine_id in alternatives:
                candidate_preferences = {**preferred, assignment.job_id: machine_id}
                candidates.append(
                    _schedule(
                        request.problem,
                        longest_first=True,
                        prefer_earliest_finish=True,
                        preferred_machines=candidate_preferences,
                        rationale=f"Local search moved {assignment.job_id} to {machine_id}.",
                    )
                )
        scored = []
        for candidate in candidates:
            verdict = verify(request.problem, candidate)
            if verdict.valid:
                scored.append((verdict.score, candidate))
        best_score, best = max(
            scored,
            key=lambda item: (
                item[0].scalar_score if item[0] is not None else -(10**18),
                item[1].schedule_id,
            ),
        )
        assert best_score is not None
        parent_id = parent.solution_id if parent is not None else None
        citations = (parent_id,) if parent_id is not None else ()
        return _response(
            self.agent_id,
            status="submitted",
            schedule=best,
            parent_solution_id=parent_id,
            cited_solution_ids=citations,
            message=(
                "Searched single-machine reassignment neighbors and retained "
                "the best verified score."
            ),
            tokens_used=self.token_cost,
            actions_used=1,
        )


class CollaboratorStrategy(LocalSearchStrategy):
    agent_id = "collaborator"
    token_cost = 65

    def _propose(self, request: AgentRequest) -> AgentResponse:
        response = super()._propose(request)
        return _response(
            self.agent_id,
            status=response.status,
            schedule=response.schedule,
            parent_solution_id=response.parent_solution_id,
            cited_solution_ids=response.cited_solution_ids,
            message=(
                "Borrowed the leading verified schedule and tested attributable machine changes."
            ),
            tokens_used=self.token_cost,
            actions_used=1,
        )


class ProviderAgent:
    def __init__(self, agent_id: str, provider: AgentProvider) -> None:
        self.agent_id = agent_id
        self.provider = provider

    def propose(self, request: AgentRequest) -> AgentResponse:
        response = AgentResponse.model_validate_json(
            self.provider.complete(canonical_json(request.model_dump(mode="json")))
        )
        if response.agent_id != self.agent_id:
            raise ValueError("provider response agent identity does not match adapter")
        return validate_response(request, response)
