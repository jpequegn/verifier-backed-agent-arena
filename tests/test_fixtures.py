from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError

from agent_arena.contracts import FixtureManifest, FixtureSplit, SchedulingProblem
from agent_arena.fixtures import build_fixtures, reference_schedule

FIXTURE_ROOT = Path(__file__).parents[1] / "fixtures"


def test_fixture_generation_is_deterministic_and_split() -> None:
    first_manifest, first_problems = build_fixtures()
    second_manifest, second_problems = build_fixtures()
    assert first_manifest == second_manifest
    assert first_problems == second_problems
    assert len(first_problems) == 12
    assert Counter(problem.split for problem in first_problems) == {
        FixtureSplit.TRAIN: 6,
        FixtureSplit.VALIDATION: 3,
        FixtureSplit.HOLDOUT: 3,
    }
    assert len({problem.problem_id for problem in first_problems}) == 12


def test_checked_in_fixture_manifest_matches_generator() -> None:
    manifest = FixtureManifest.model_validate_json((FIXTURE_ROOT / "manifest.json").read_text())
    generated, problems = build_fixtures()
    assert manifest == generated
    for problem in problems:
        path = FIXTURE_ROOT / "problems" / f"{problem.problem_id}.json"
        assert SchedulingProblem.model_validate_json(path.read_text()) == problem


def test_holdout_never_exposes_reference_makespan() -> None:
    manifest, _ = build_fixtures()
    for entry in manifest.entries:
        if entry.split is FixtureSplit.HOLDOUT:
            assert entry.reference_makespan is None
        else:
            assert entry.reference_makespan is not None


def test_reference_schedules_are_complete_and_stable() -> None:
    _, problems = build_fixtures()
    for problem in problems:
        first = reference_schedule(problem)
        assert first == reference_schedule(problem)
        assert {item.job_id for item in first.assignments} == {item.job_id for item in problem.jobs}


def test_rejects_duplicate_ids_cycles_and_impossible_requirements() -> None:
    _, problems = build_fixtures()
    payload = problems[0].model_dump(mode="json")
    payload["machines"][1]["machine_id"] = payload["machines"][0]["machine_id"]
    with pytest.raises(ValidationError, match="machine IDs must be unique"):
        SchedulingProblem.model_validate(payload)

    payload = problems[0].model_dump(mode="json")
    payload["jobs"][0]["predecessors"] = [payload["jobs"][1]["job_id"]]
    payload["jobs"][1]["predecessors"] = [payload["jobs"][0]["job_id"]]
    with pytest.raises(ValidationError, match="contains a cycle"):
        SchedulingProblem.model_validate(payload)

    payload = problems[0].model_dump(mode="json")
    payload["jobs"][0]["required_capability"] = "quantum"
    with pytest.raises(ValidationError, match="no eligible machine"):
        SchedulingProblem.model_validate(payload)


def test_rejects_tampered_problem_identity() -> None:
    _, problems = build_fixtures()
    payload = problems[0].model_dump(mode="json")
    payload["title"] = "Tampered fixture title"
    with pytest.raises(ValidationError, match="problem_id"):
        SchedulingProblem.model_validate(payload)
