from pathlib import Path

import pytest

from agent_arena.canonical import content_id
from agent_arena.contracts import Schedule
from agent_arena.fixtures import build_fixtures, reference_schedule
from agent_arena.state import ArenaStore, StateConflict, StateNotFound


def _changed_claim(schedule: Schedule, claim: int) -> Schedule:
    draft = schedule.model_dump(mode="json", exclude={"schedule_id"})
    draft["claimed_score"] = claim
    return Schedule.model_validate({**draft, "schedule_id": content_id(draft)})


def test_solution_pool_and_leaderboard_persist_across_restart(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    schedule = reference_schedule(problem)
    path = tmp_path / "arena.sqlite"
    with ArenaStore(path) as store:
        solution = store.submit_solution(
            problem,
            schedule,
            agent_id="greedy",
            round_number=1,
            idempotency_key="solution-001",
        )
        assert store.leaderboard(problem.problem_id)[0].solution_id == solution.solution_id
    with ArenaStore(path) as reopened:
        assert reopened.get_solution(solution.solution_id) == solution
        assert reopened.leaderboard(problem.problem_id)[0].agent_id == "greedy"
        assert reopened.verify_audit_chain()


def test_idempotency_replay_and_conflict(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    schedule = reference_schedule(problem)
    with ArenaStore(tmp_path / "arena.sqlite") as store:
        first = store.submit_solution(
            problem,
            schedule,
            agent_id="baseline",
            round_number=0,
            idempotency_key="stable-key",
        )
        second = store.submit_solution(
            problem,
            schedule,
            agent_id="baseline",
            round_number=0,
            idempotency_key="stable-key",
        )
        assert first == second
        with pytest.raises(StateConflict, match="different content"):
            store.submit_solution(
                problem,
                schedule,
                agent_id="other-agent",
                round_number=0,
                idempotency_key="stable-key",
            )


def test_leaderboard_ignores_claimed_scores_and_invalid_schedules(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    schedule = reference_schedule(problem)
    invalid_draft = schedule.model_dump(mode="json", exclude={"schedule_id"})
    invalid_draft["assignments"] = invalid_draft["assignments"][:-1]
    invalid = Schedule.model_validate({**invalid_draft, "schedule_id": content_id(invalid_draft)})
    with ArenaStore(tmp_path / "arena.sqlite") as store:
        low = store.submit_solution(
            problem,
            _changed_claim(schedule, 1),
            agent_id="low-claim",
            round_number=1,
            idempotency_key="low",
        )
        high = store.submit_solution(
            problem,
            _changed_claim(schedule, 999_999_999),
            agent_id="high-claim",
            round_number=1,
            idempotency_key="high",
        )
        rejected = store.submit_solution(
            problem,
            invalid,
            agent_id="invalid",
            round_number=1,
            idempotency_key="invalid",
        )
        leaderboard = store.leaderboard(problem.problem_id)
        assert low.verdict == high.verdict
        assert {item.solution_id for item in leaderboard} == {low.solution_id, high.solution_id}
        assert rejected.solution_id not in {item.solution_id for item in leaderboard}


def test_discussion_requires_immutable_targets_and_supports_threads(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    with ArenaStore(tmp_path / "arena.sqlite") as store:
        solution = store.submit_solution(
            problem,
            reference_schedule(problem),
            agent_id="greedy",
            round_number=1,
            idempotency_key="solution",
        )
        root = store.post_message(
            author_id="collaborator",
            round_number=1,
            body="This schedule leaves accelerator capacity unused.",
            cited_solution_ids=(solution.solution_id,),
            idempotency_key="post-root",
        )
        reply = store.post_message(
            author_id="greedy",
            round_number=2,
            body="I will test that suggestion in the next round.",
            parent_post_id=root.post_id,
            cited_solution_ids=(solution.solution_id,),
            idempotency_key="post-reply",
        )
        assert reply.parent_post_id == root.post_id
        assert reply.cited_solution_ids == (solution.solution_id,)
        with pytest.raises(StateNotFound, match="solution not found"):
            store.post_message(
                author_id="other",
                round_number=1,
                body="Fabricated citation.",
                cited_solution_ids=("0" * 64,),
                idempotency_key="bad-citation",
            )


def test_round_records_are_content_addressed_and_idempotent(tmp_path: Path) -> None:
    manifest_id = "a" * 64
    with ArenaStore(tmp_path / "arena.sqlite") as store:
        first = store.record_round(
            run_id="run-test",
            round_number=1,
            state="opened",
            manifest_id=manifest_id,
            idempotency_key="round-open",
        )
        second = store.record_round(
            run_id="run-test",
            round_number=1,
            state="opened",
            manifest_id=manifest_id,
            idempotency_key="round-open",
        )
        assert first == second
        assert store.get_round(first.record_id) == first


def test_audit_chain_detects_tampering(tmp_path: Path) -> None:
    problem = build_fixtures()[1][0]
    with ArenaStore(tmp_path / "arena.sqlite") as store:
        store.submit_solution(
            problem,
            reference_schedule(problem),
            agent_id="baseline",
            round_number=0,
            idempotency_key="solution",
        )
        assert store.verify_audit_chain()
        store.connection.execute(
            "UPDATE audit_log SET payload_json = ? WHERE sequence = 1", ('{"tampered":true}',)
        )
        assert not store.verify_audit_chain()
