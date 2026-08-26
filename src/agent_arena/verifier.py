"""Pure deterministic schedule verification and scoring."""

from enum import StrEnum
from itertools import pairwise
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from agent_arena.canonical import content_id
from agent_arena.contracts import Assignment, Schedule, SchedulingProblem, StrictModel
from agent_arena.fixtures import duration_on

VERIFIER_VERSION = "1.0.0"


class RejectionCode(StrEnum):
    PROBLEM_MISMATCH = "problem_mismatch"
    MISSING_JOB = "missing_job"
    DUPLICATE_JOB = "duplicate_job"
    UNKNOWN_JOB = "unknown_job"
    UNKNOWN_MACHINE = "unknown_machine"
    INELIGIBLE_MACHINE = "ineligible_machine"
    RELEASE_TIME = "release_time"
    DURATION_MISMATCH = "duration_mismatch"
    PRECEDENCE = "precedence"
    OVERLAP = "overlap"


class Violation(StrictModel):
    code: RejectionCode
    message: str = Field(min_length=5)
    evidence: dict[str, str | int]


class TraceEvent(StrictModel):
    sequence: int = Field(ge=1)
    check: str
    status: Literal["passed", "failed"]
    details: dict[str, Any]


class ScoreComponents(StrictModel):
    makespan: int = Field(ge=1)
    idle_time: int = Field(ge=0)
    load_spread: int = Field(ge=0)
    scalar_score: int


class VerificationVerdict(StrictModel):
    schema_version: Literal[1]
    verdict_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    verifier_version: Literal["1.0.0"]
    problem_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    schedule_content_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    valid: bool
    score: ScoreComponents | None
    violations: tuple[Violation, ...]
    trace: tuple[TraceEvent, ...]

    @model_validator(mode="after")
    def validate_outcome_and_identity(self) -> Self:
        if self.valid != (not self.violations):
            raise ValueError("validity must agree with violations")
        if self.valid != (self.score is not None):
            raise ValueError("only valid schedules can have scores")
        payload = self.model_dump(mode="json", exclude={"verdict_id"})
        if self.verdict_id != content_id(payload):
            raise ValueError("verdict_id does not match canonical verdict content")
        return self


def _violation(
    violations: list[Violation],
    code: RejectionCode,
    message: str,
    **evidence: str | int,
) -> None:
    violations.append(Violation(code=code, message=message, evidence=evidence))


def verify(problem: SchedulingProblem, schedule: Schedule) -> VerificationVerdict:
    """Verify and score a schedule without trusting any agent-authored metadata."""
    violations: list[Violation] = []
    trace: list[TraceEvent] = []
    problem_jobs = {job.job_id: job for job in problem.jobs}
    machines = {machine.machine_id: machine for machine in problem.machines}

    if schedule.problem_id != problem.problem_id:
        _violation(
            violations,
            RejectionCode.PROBLEM_MISMATCH,
            "Schedule targets a different problem.",
            expected=problem.problem_id,
            actual=schedule.problem_id,
        )

    assignments_by_job: dict[str, list[Assignment]] = {}
    for assignment in schedule.assignments:
        assignments_by_job.setdefault(assignment.job_id, []).append(assignment)
        job = problem_jobs.get(assignment.job_id)
        machine = machines.get(assignment.machine_id)
        if job is None:
            _violation(
                violations,
                RejectionCode.UNKNOWN_JOB,
                "Assignment references an unknown job.",
                job_id=assignment.job_id,
            )
            continue
        if machine is None:
            _violation(
                violations,
                RejectionCode.UNKNOWN_MACHINE,
                "Assignment references an unknown machine.",
                job_id=assignment.job_id,
                machine_id=assignment.machine_id,
            )
            continue
        if job.required_capability not in machine.capabilities:
            _violation(
                violations,
                RejectionCode.INELIGIBLE_MACHINE,
                "Machine lacks the required capability.",
                job_id=job.job_id,
                machine_id=machine.machine_id,
                required_capability=job.required_capability,
            )
        if assignment.start < job.release_time:
            _violation(
                violations,
                RejectionCode.RELEASE_TIME,
                "Assignment starts before the job release time.",
                job_id=job.job_id,
                start=assignment.start,
                release_time=job.release_time,
            )
        expected_duration = duration_on(job, machine)
        actual_duration = assignment.end - assignment.start
        if actual_duration != expected_duration:
            _violation(
                violations,
                RejectionCode.DURATION_MISMATCH,
                "Assignment duration does not match deterministic execution time.",
                job_id=job.job_id,
                expected_duration=expected_duration,
                actual_duration=actual_duration,
            )

    for job_id in sorted(problem_jobs):
        count = len(assignments_by_job.get(job_id, []))
        if count == 0:
            _violation(
                violations,
                RejectionCode.MISSING_JOB,
                "Required job has no assignment.",
                job_id=job_id,
            )
        elif count > 1:
            _violation(
                violations,
                RejectionCode.DUPLICATE_JOB,
                "Job appears in more than one assignment.",
                job_id=job_id,
                assignment_count=count,
            )

    unique_assignments = {
        job_id: items[0] for job_id, items in assignments_by_job.items() if len(items) == 1
    }
    for job in problem.jobs:
        job_assignment = unique_assignments.get(job.job_id)
        if job_assignment is None:
            continue
        for predecessor_id in job.predecessors:
            predecessor = unique_assignments.get(predecessor_id)
            if predecessor is not None and job_assignment.start < predecessor.end:
                _violation(
                    violations,
                    RejectionCode.PRECEDENCE,
                    "Job starts before its predecessor completes.",
                    job_id=job.job_id,
                    predecessor_id=predecessor_id,
                    start=job_assignment.start,
                    predecessor_end=predecessor.end,
                )

    for machine_id in sorted(machines):
        machine_assignments = sorted(
            (item for item in schedule.assignments if item.machine_id == machine_id),
            key=lambda item: (item.start, item.end, item.job_id),
        )
        for previous, current in pairwise(machine_assignments):
            if current.start < previous.end:
                _violation(
                    violations,
                    RejectionCode.OVERLAP,
                    "Machine assignments overlap.",
                    machine_id=machine_id,
                    first_job_id=previous.job_id,
                    second_job_id=current.job_id,
                    first_end=previous.end,
                    second_start=current.start,
                )

    for sequence, code in enumerate(RejectionCode, start=1):
        failures = [item for item in violations if item.code is code]
        trace.append(
            TraceEvent(
                sequence=sequence,
                check=code.value,
                status="failed" if failures else "passed",
                details={"failure_count": len(failures)},
            )
        )

    score = None
    if not violations:
        makespan = max(item.end for item in schedule.assignments)
        loads = {
            machine_id: sum(
                item.end - item.start
                for item in schedule.assignments
                if item.machine_id == machine_id
            )
            for machine_id in machines
        }
        occupied = sum(loads.values())
        idle_time = makespan * len(machines) - occupied
        load_spread = max(loads.values()) - min(loads.values())
        score = ScoreComponents(
            makespan=makespan,
            idle_time=idle_time,
            load_spread=load_spread,
            scalar_score=1_000_000 - makespan * 10_000 - idle_time * 100 - load_spread,
        )

    objective_schedule = {
        "problem_id": schedule.problem_id,
        "assignments": [item.model_dump(mode="json") for item in schedule.assignments],
    }
    schedule_content_id = content_id(objective_schedule)
    draft = {
        "schema_version": 1,
        "verifier_version": VERIFIER_VERSION,
        "problem_id": problem.problem_id,
        "schedule_content_id": schedule_content_id,
        "valid": not violations,
        "score": score.model_dump(mode="json") if score is not None else None,
        "violations": [item.model_dump(mode="json") for item in violations],
        "trace": [item.model_dump(mode="json") for item in trace],
    }
    return VerificationVerdict.model_validate({**draft, "verdict_id": content_id(draft)})
