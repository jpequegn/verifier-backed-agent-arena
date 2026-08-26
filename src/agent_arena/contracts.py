"""Immutable scheduling problem and artifact contracts."""

from enum import StrEnum
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agent_arena.canonical import content_id


class StrictModel(BaseModel):
    """Reject undeclared fields in durable arena artifacts."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class FixtureSplit(StrEnum):
    TRAIN = "train"
    VALIDATION = "validation"
    HOLDOUT = "holdout"


class Machine(StrictModel):
    machine_id: str = Field(pattern=r"^m-[a-z0-9-]+$")
    capabilities: tuple[str, ...] = Field(min_length=1)
    speed_percent: int = Field(ge=50, le=400)

    @model_validator(mode="after")
    def unique_capabilities(self) -> Self:
        if len(self.capabilities) != len(set(self.capabilities)):
            raise ValueError("machine capabilities must be unique")
        return self


class Job(StrictModel):
    job_id: str = Field(pattern=r"^j-[0-9]{2}$")
    base_duration: int = Field(ge=1, le=10_000)
    required_capability: str = Field(min_length=2)
    release_time: int = Field(default=0, ge=0)
    predecessors: tuple[str, ...] = ()

    @model_validator(mode="after")
    def unique_predecessors(self) -> Self:
        if len(self.predecessors) != len(set(self.predecessors)):
            raise ValueError("job predecessors must be unique")
        if self.job_id in self.predecessors:
            raise ValueError("a job cannot depend on itself")
        return self


class SchedulingProblem(StrictModel):
    schema_version: Literal[1]
    problem_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    generator_version: Literal["1.0.0"]
    split: FixtureSplit
    seed: int = Field(ge=0)
    title: str = Field(min_length=3, max_length=120)
    machines: tuple[Machine, ...] = Field(min_length=1)
    jobs: tuple[Job, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_graph_eligibility_and_identity(self) -> Self:
        machine_ids = [machine.machine_id for machine in self.machines]
        job_ids = [job.job_id for job in self.jobs]
        if len(machine_ids) != len(set(machine_ids)):
            raise ValueError("machine IDs must be unique")
        if len(job_ids) != len(set(job_ids)):
            raise ValueError("job IDs must be unique")
        known_jobs = set(job_ids)
        capabilities = {item for machine in self.machines for item in machine.capabilities}
        for job in self.jobs:
            unknown = set(job.predecessors) - known_jobs
            if unknown:
                raise ValueError(f"job {job.job_id} has unknown predecessors")
            if job.required_capability not in capabilities:
                raise ValueError(f"job {job.job_id} has no eligible machine")
        self._reject_cycles()
        payload = self.model_dump(mode="json", exclude={"problem_id"})
        if self.problem_id != content_id(payload):
            raise ValueError("problem_id does not match canonical problem content")
        return self

    def _reject_cycles(self) -> None:
        graph = {job.job_id: job.predecessors for job in self.jobs}
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(job_id: str) -> None:
            if job_id in visiting:
                raise ValueError("job dependency graph contains a cycle")
            if job_id in visited:
                return
            visiting.add(job_id)
            for predecessor in graph[job_id]:
                visit(predecessor)
            visiting.remove(job_id)
            visited.add(job_id)

        for job_id in graph:
            visit(job_id)


class Assignment(StrictModel):
    job_id: str = Field(pattern=r"^j-[0-9]{2}$")
    machine_id: str = Field(pattern=r"^m-[a-z0-9-]+$")
    start: int = Field(ge=0)
    end: int = Field(gt=0)

    @model_validator(mode="after")
    def end_after_start(self) -> Self:
        if self.end <= self.start:
            raise ValueError("assignment end must be greater than start")
        return self


class Schedule(StrictModel):
    schema_version: Literal[1]
    schedule_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    problem_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    assignments: tuple[Assignment, ...] = Field(min_length=1)
    claimed_score: int | None = Field(default=None, ge=0)
    rationale: str = Field(default="No rationale supplied.", min_length=3, max_length=2_000)

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        payload = self.model_dump(mode="json", exclude={"schedule_id"})
        if self.schedule_id != content_id(payload):
            raise ValueError("schedule_id does not match canonical schedule content")
        return self


class FixtureEntry(StrictModel):
    problem_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    split: FixtureSplit
    seed: int
    filename: str = Field(pattern=r"^[a-f0-9]{64}\.json$")
    reference_makespan: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def protect_holdout(self) -> Self:
        if self.split is FixtureSplit.HOLDOUT and self.reference_makespan is not None:
            raise ValueError("holdout fixtures cannot expose a reference makespan")
        if self.split is not FixtureSplit.HOLDOUT and self.reference_makespan is None:
            raise ValueError("non-holdout fixtures require a reference makespan")
        return self


class FixtureManifest(StrictModel):
    schema_version: Literal[1]
    manifest_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    generator_version: Literal["1.0.0"]
    entries: tuple[FixtureEntry, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_identity(self) -> Self:
        ids = [entry.problem_id for entry in self.entries]
        if len(ids) != len(set(ids)):
            raise ValueError("fixture problem IDs must be unique")
        payload = self.model_dump(mode="json", exclude={"manifest_id"})
        if self.manifest_id != content_id(payload):
            raise ValueError("manifest_id does not match canonical fixture content")
        return self
