"""Deterministic heterogeneous scheduling fixtures."""

import argparse
import math
import random
from pathlib import Path

from agent_arena.canonical import canonical_json, content_id
from agent_arena.contracts import (
    Assignment,
    FixtureEntry,
    FixtureManifest,
    FixtureSplit,
    Job,
    Machine,
    Schedule,
    SchedulingProblem,
)

GENERATOR_VERSION = "1.0.0"
FIXTURE_LAYOUT = (
    *((seed, FixtureSplit.TRAIN) for seed in range(100, 106)),
    *((seed, FixtureSplit.VALIDATION) for seed in range(200, 203)),
    *((seed, FixtureSplit.HOLDOUT) for seed in range(300, 303)),
)


def duration_on(job: Job, machine: Machine) -> int:
    """Return deterministic integer execution time for a job-machine pair."""
    return math.ceil(job.base_duration * 100 / machine.speed_percent)


def generate_problem(seed: int, split: FixtureSplit) -> SchedulingProblem:
    randomizer = random.Random(seed)
    machines = (
        Machine(machine_id="m-general", capabilities=("compute", "io"), speed_percent=100),
        Machine(machine_id="m-vector", capabilities=("compute", "vector"), speed_percent=150),
        Machine(machine_id="m-accelerator", capabilities=("vector", "gpu"), speed_percent=200),
    )
    capabilities = ("compute", "io", "vector", "gpu")
    jobs = []
    job_count = 8 + seed % 3
    for index in range(job_count):
        job_id = f"j-{index + 1:02d}"
        predecessors: tuple[str, ...] = ()
        if index > 0 and randomizer.random() < 0.65:
            candidates = [f"j-{item + 1:02d}" for item in range(index)]
            count = 1 if index < 3 or randomizer.random() < 0.8 else 2
            predecessors = tuple(sorted(randomizer.sample(candidates, min(count, len(candidates)))))
        jobs.append(
            Job(
                job_id=job_id,
                base_duration=randomizer.randint(5, 18),
                required_capability=randomizer.choice(capabilities),
                release_time=randomizer.randint(0, 5),
                predecessors=predecessors,
            )
        )
    draft = {
        "schema_version": 1,
        "generator_version": GENERATOR_VERSION,
        "split": split.value,
        "seed": seed,
        "title": f"Heterogeneous scheduling fixture {split.value}-{seed}",
        "machines": [machine.model_dump(mode="json") for machine in machines],
        "jobs": [job.model_dump(mode="json") for job in jobs],
    }
    return SchedulingProblem.model_validate({**draft, "problem_id": content_id(draft)})


def reference_schedule(problem: SchedulingProblem) -> Schedule:
    """Build a deterministic feasible upper bound without solving the optimum."""
    machine_available = {machine.machine_id: 0 for machine in problem.machines}
    job_ends: dict[str, int] = {}
    assignments = []
    for job in problem.jobs:
        eligible = [
            machine
            for machine in problem.machines
            if job.required_capability in machine.capabilities
        ]
        machine = min(
            eligible,
            key=lambda item: (
                max(machine_available[item.machine_id], job.release_time) + duration_on(job, item),
                item.machine_id,
            ),
        )
        predecessor_end = max((job_ends[item] for item in job.predecessors), default=0)
        start = max(machine_available[machine.machine_id], job.release_time, predecessor_end)
        end = start + duration_on(job, machine)
        assignments.append(
            Assignment(job_id=job.job_id, machine_id=machine.machine_id, start=start, end=end)
        )
        machine_available[machine.machine_id] = end
        job_ends[job.job_id] = end
    draft = {
        "schema_version": 1,
        "problem_id": problem.problem_id,
        "assignments": [item.model_dump(mode="json") for item in assignments],
        "claimed_score": None,
        "rationale": "Deterministic earliest-finish reference schedule.",
    }
    return Schedule.model_validate({**draft, "schedule_id": content_id(draft)})


def build_fixtures() -> tuple[FixtureManifest, tuple[SchedulingProblem, ...]]:
    problems = tuple(generate_problem(seed, split) for seed, split in FIXTURE_LAYOUT)
    entries = []
    for problem in problems:
        reference = reference_schedule(problem)
        entries.append(
            FixtureEntry(
                problem_id=problem.problem_id,
                split=problem.split,
                seed=problem.seed,
                filename=f"{problem.problem_id}.json",
                reference_makespan=(
                    None
                    if problem.split is FixtureSplit.HOLDOUT
                    else max(item.end for item in reference.assignments)
                ),
            )
        )
    draft = {
        "schema_version": 1,
        "generator_version": GENERATOR_VERSION,
        "entries": [entry.model_dump(mode="json") for entry in entries],
    }
    manifest = FixtureManifest.model_validate({**draft, "manifest_id": content_id(draft)})
    return manifest, problems


def write_fixtures(directory: Path) -> None:
    manifest, problems = build_fixtures()
    problem_directory = directory / "problems"
    problem_directory.mkdir(parents=True, exist_ok=True)
    for problem in problems:
        payload = canonical_json(problem.model_dump(mode="json"))
        (problem_directory / f"{problem.problem_id}.json").write_text(f"{payload}\n")
    manifest_payload = canonical_json(manifest.model_dump(mode="json"))
    (directory / "manifest.json").write_text(f"{manifest_payload}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate deterministic scheduling fixtures.")
    parser.add_argument("--output", type=Path, default=Path("fixtures"))
    arguments = parser.parse_args()
    write_fixtures(arguments.output)


if __name__ == "__main__":
    main()
