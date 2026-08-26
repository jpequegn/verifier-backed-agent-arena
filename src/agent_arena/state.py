"""SQLite-backed immutable arena state and verifier-derived leaderboard."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, cast

from pydantic import Field

from agent_arena.canonical import canonical_json, content_id
from agent_arena.contracts import Schedule, SchedulingProblem, StrictModel
from agent_arena.verifier import VerificationVerdict, verify


class StateConflict(ValueError):
    pass


class StateNotFound(LookupError):
    pass


class SolutionRecord(StrictModel):
    solution_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    problem_id: str
    agent_id: str = Field(min_length=2)
    round_number: int = Field(ge=0)
    parent_solution_id: str | None
    schedule: Schedule
    verdict: VerificationVerdict


class DiscussionPost(StrictModel):
    post_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    author_id: str = Field(min_length=2)
    round_number: int = Field(ge=0)
    body: str = Field(min_length=1, max_length=10_000)
    parent_post_id: str | None
    cited_solution_ids: tuple[str, ...]


class LeaderboardEntry(StrictModel):
    rank: int = Field(ge=1)
    solution_id: str
    agent_id: str
    round_number: int
    parent_solution_id: str | None
    scalar_score: int
    makespan: int
    idle_time: int
    load_spread: int


class RoundRecord(StrictModel):
    record_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    run_id: str = Field(min_length=3)
    round_number: int = Field(ge=0)
    state: Literal["opened", "closed"]
    manifest_id: str = Field(pattern=r"^[a-f0-9]{64}$")


def _now() -> str:
    return datetime.now(UTC).isoformat()


class ArenaStore:
    """Own writes to the solution pool, board, rounds, and leaderboard."""

    def __init__(self, path: Path | str) -> None:
        self.connection = sqlite3.connect(str(path))
        self.connection.row_factory = sqlite3.Row
        self.connection.executescript(
            """
            PRAGMA foreign_keys = ON;
            CREATE TABLE IF NOT EXISTS problems (
                problem_id TEXT PRIMARY KEY,
                problem_json TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS solutions (
                solution_id TEXT PRIMARY KEY,
                problem_id TEXT NOT NULL REFERENCES problems(problem_id),
                agent_id TEXT NOT NULL,
                round_number INTEGER NOT NULL,
                parent_solution_id TEXT REFERENCES solutions(solution_id),
                schedule_json TEXT NOT NULL,
                verdict_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS leaderboard_entries (
                solution_id TEXT PRIMARY KEY REFERENCES solutions(solution_id),
                scalar_score INTEGER NOT NULL,
                makespan INTEGER NOT NULL,
                idle_time INTEGER NOT NULL,
                load_spread INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS posts (
                post_id TEXT PRIMARY KEY,
                author_id TEXT NOT NULL,
                round_number INTEGER NOT NULL,
                body TEXT NOT NULL,
                parent_post_id TEXT REFERENCES posts(post_id),
                cited_solution_ids_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS round_records (
                record_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                round_number INTEGER NOT NULL,
                state TEXT NOT NULL,
                manifest_id TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(run_id, round_number, state)
            );
            CREATE TABLE IF NOT EXISTS agent_actions (
                action_id TEXT PRIMARY KEY,
                run_id TEXT NOT NULL,
                round_number INTEGER NOT NULL,
                agent_id TEXT NOT NULL,
                action_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(run_id, round_number, agent_id)
            );
            CREATE TABLE IF NOT EXISTS idempotency (
                idempotency_key TEXT PRIMARY KEY,
                operation TEXT NOT NULL,
                request_hash TEXT NOT NULL,
                entity_id TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit_log (
                sequence INTEGER PRIMARY KEY,
                event_id TEXT UNIQUE NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL,
                event_type TEXT NOT NULL,
                actor_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "ArenaStore":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def add_problem(self, problem: SchedulingProblem) -> bool:
        serialized = canonical_json(problem.model_dump(mode="json"))
        row = self.connection.execute(
            "SELECT problem_json FROM problems WHERE problem_id = ?", (problem.problem_id,)
        ).fetchone()
        if row:
            if row["problem_json"] != serialized:
                raise StateConflict("problem identity already has different content")
            return False
        with self.connection:
            self.connection.execute(
                "INSERT INTO problems VALUES (?, ?)", (problem.problem_id, serialized)
            )
            self._audit("problem.added", "system", {"problem_id": problem.problem_id})
        return True

    def submit_solution(
        self,
        problem: SchedulingProblem,
        schedule: Schedule,
        *,
        agent_id: str,
        round_number: int,
        idempotency_key: str,
        parent_solution_id: str | None = None,
    ) -> SolutionRecord:
        self.add_problem(problem)
        if parent_solution_id is not None:
            parent = self.get_solution(parent_solution_id)
            if parent.problem_id != problem.problem_id:
                raise StateConflict("parent solution belongs to another problem")
        request = {
            "problem_id": problem.problem_id,
            "schedule_id": schedule.schedule_id,
            "agent_id": agent_id,
            "round_number": round_number,
            "parent_solution_id": parent_solution_id,
        }
        request_hash = content_id(request)
        existing = self._idempotent(idempotency_key, "submit_solution", request_hash)
        if existing:
            return self.get_solution(existing)
        verdict = verify(problem, schedule)
        draft = {
            "problem_id": problem.problem_id,
            "agent_id": agent_id,
            "round_number": round_number,
            "parent_solution_id": parent_solution_id,
            "schedule_content_id": verdict.schedule_content_id,
        }
        solution_id = content_id(draft)
        with self.connection:
            self.connection.execute(
                """
                INSERT OR IGNORE INTO solutions VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    solution_id,
                    problem.problem_id,
                    agent_id,
                    round_number,
                    parent_solution_id,
                    canonical_json(schedule.model_dump(mode="json")),
                    canonical_json(verdict.model_dump(mode="json")),
                    _now(),
                ),
            )
            if verdict.score is not None:
                self.connection.execute(
                    "INSERT OR IGNORE INTO leaderboard_entries VALUES (?, ?, ?, ?, ?)",
                    (
                        solution_id,
                        verdict.score.scalar_score,
                        verdict.score.makespan,
                        verdict.score.idle_time,
                        verdict.score.load_spread,
                    ),
                )
            self._remember(idempotency_key, "submit_solution", request_hash, solution_id)
            self._audit(
                "solution.submitted",
                agent_id,
                {
                    "solution_id": solution_id,
                    "problem_id": problem.problem_id,
                    "valid": verdict.valid,
                },
            )
        return self.get_solution(solution_id)

    def get_solution(self, solution_id: str) -> SolutionRecord:
        row = self.connection.execute(
            "SELECT * FROM solutions WHERE solution_id = ?", (solution_id,)
        ).fetchone()
        if not row:
            raise StateNotFound("solution not found")
        return SolutionRecord(
            solution_id=row["solution_id"],
            problem_id=row["problem_id"],
            agent_id=row["agent_id"],
            round_number=row["round_number"],
            parent_solution_id=row["parent_solution_id"],
            schedule=Schedule.model_validate_json(row["schedule_json"]),
            verdict=VerificationVerdict.model_validate_json(row["verdict_json"]),
        )

    def solutions(self, problem_id: str) -> tuple[SolutionRecord, ...]:
        rows = self.connection.execute(
            "SELECT solution_id FROM solutions WHERE problem_id = ? "
            "ORDER BY round_number, solution_id",
            (problem_id,),
        ).fetchall()
        return tuple(self.get_solution(row["solution_id"]) for row in rows)

    def post_message(
        self,
        *,
        author_id: str,
        round_number: int,
        body: str,
        idempotency_key: str,
        parent_post_id: str | None = None,
        cited_solution_ids: tuple[str, ...] = (),
    ) -> DiscussionPost:
        if parent_post_id is not None and not self._exists("posts", "post_id", parent_post_id):
            raise StateNotFound("parent post not found")
        for solution_id in cited_solution_ids:
            self.get_solution(solution_id)
        request = {
            "author_id": author_id,
            "round_number": round_number,
            "body": body,
            "parent_post_id": parent_post_id,
            "cited_solution_ids": cited_solution_ids,
        }
        request_hash = content_id(request)
        existing = self._idempotent(idempotency_key, "post_message", request_hash)
        if existing:
            return self.get_post(existing)
        post_id = content_id(request)
        with self.connection:
            self.connection.execute(
                "INSERT OR IGNORE INTO posts VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    post_id,
                    author_id,
                    round_number,
                    body,
                    parent_post_id,
                    canonical_json(cited_solution_ids),
                    _now(),
                ),
            )
            self._remember(idempotency_key, "post_message", request_hash, post_id)
            self._audit(
                "discussion.posted",
                author_id,
                {"post_id": post_id, "cited_solution_ids": cited_solution_ids},
            )
        return self.get_post(post_id)

    def get_post(self, post_id: str) -> DiscussionPost:
        row = self.connection.execute(
            "SELECT * FROM posts WHERE post_id = ?", (post_id,)
        ).fetchone()
        if not row:
            raise StateNotFound("post not found")
        return DiscussionPost(
            post_id=row["post_id"],
            author_id=row["author_id"],
            round_number=row["round_number"],
            body=row["body"],
            parent_post_id=row["parent_post_id"],
            cited_solution_ids=tuple(json.loads(row["cited_solution_ids_json"])),
        )

    def posts(self, through_round: int | None = None) -> tuple[DiscussionPost, ...]:
        if through_round is None:
            rows = self.connection.execute(
                "SELECT post_id FROM posts ORDER BY round_number, post_id"
            ).fetchall()
        else:
            rows = self.connection.execute(
                "SELECT post_id FROM posts WHERE round_number <= ? ORDER BY round_number, post_id",
                (through_round,),
            ).fetchall()
        return tuple(self.get_post(row["post_id"]) for row in rows)

    def leaderboard(self, problem_id: str, limit: int = 20) -> tuple[LeaderboardEntry, ...]:
        rows = self.connection.execute(
            """
            SELECT s.solution_id, s.agent_id, s.round_number, s.parent_solution_id,
                   l.scalar_score, l.makespan, l.idle_time, l.load_spread
            FROM leaderboard_entries l
            JOIN solutions s ON s.solution_id = l.solution_id
            WHERE s.problem_id = ?
            ORDER BY l.scalar_score DESC, l.makespan ASC, s.solution_id ASC
            LIMIT ?
            """,
            (problem_id, limit),
        ).fetchall()
        return tuple(
            LeaderboardEntry(rank=index, **dict(row)) for index, row in enumerate(rows, start=1)
        )

    def record_round(
        self,
        *,
        run_id: str,
        round_number: int,
        state: Literal["opened", "closed"],
        manifest_id: str,
        idempotency_key: str,
    ) -> RoundRecord:
        request = {
            "run_id": run_id,
            "round_number": round_number,
            "state": state,
            "manifest_id": manifest_id,
        }
        request_hash = content_id(request)
        existing = self._idempotent(idempotency_key, "record_round", request_hash)
        if existing:
            return self.get_round(existing)
        record_id = content_id(request)
        with self.connection:
            self.connection.execute(
                "INSERT INTO round_records VALUES (?, ?, ?, ?, ?, ?)",
                (record_id, run_id, round_number, state, manifest_id, _now()),
            )
            self._remember(idempotency_key, "record_round", request_hash, record_id)
            self._audit(
                f"round.{state}",
                "system",
                {"record_id": record_id, "run_id": run_id, "round_number": round_number},
            )
        return self.get_round(record_id)

    def get_round(self, record_id: str) -> RoundRecord:
        row = self.connection.execute(
            "SELECT * FROM round_records WHERE record_id = ?", (record_id,)
        ).fetchone()
        if not row:
            raise StateNotFound("round record not found")
        return RoundRecord(
            record_id=row["record_id"],
            run_id=row["run_id"],
            round_number=row["round_number"],
            state=row["state"],
            manifest_id=row["manifest_id"],
        )

    def rounds(self, run_id: str) -> tuple[RoundRecord, ...]:
        rows = self.connection.execute(
            "SELECT record_id FROM round_records WHERE run_id = ? ORDER BY round_number, state",
            (run_id,),
        ).fetchall()
        return tuple(self.get_round(row["record_id"]) for row in rows)

    def record_agent_action(
        self,
        *,
        action_id: str,
        run_id: str,
        round_number: int,
        agent_id: str,
        action: dict[str, object],
        idempotency_key: str,
    ) -> str:
        request_hash = content_id(action)
        existing = self._idempotent(idempotency_key, "record_agent_action", request_hash)
        if existing:
            return existing
        if action_id != request_hash:
            raise StateConflict("action ID does not match action content")
        with self.connection:
            self.connection.execute(
                "INSERT INTO agent_actions VALUES (?, ?, ?, ?, ?, ?)",
                (
                    action_id,
                    run_id,
                    round_number,
                    agent_id,
                    canonical_json(action),
                    _now(),
                ),
            )
            self._remember(
                idempotency_key,
                "record_agent_action",
                request_hash,
                action_id,
            )
            self._audit(
                "agent.acted",
                agent_id,
                {
                    "action_id": action_id,
                    "run_id": run_id,
                    "round_number": round_number,
                },
            )
        return action_id

    def agent_actions(self, run_id: str) -> tuple[dict[str, object], ...]:
        rows = self.connection.execute(
            "SELECT action_id, action_json FROM agent_actions WHERE run_id = ? "
            "ORDER BY round_number, action_id",
            (run_id,),
        ).fetchall()
        return tuple(
            {
                **cast(dict[str, object], json.loads(row["action_json"])),
                "action_id": row["action_id"],
            }
            for row in rows
        )

    def audit_events(self) -> tuple[dict[str, object], ...]:
        rows = self.connection.execute("SELECT * FROM audit_log ORDER BY sequence").fetchall()
        return tuple(
            {
                "sequence": row["sequence"],
                "event_id": row["event_id"],
                "previous_hash": row["previous_hash"],
                "event_hash": row["event_hash"],
                "event_type": row["event_type"],
                "actor_id": row["actor_id"],
                "payload": json.loads(row["payload_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        )

    def verify_audit_chain(self) -> bool:
        previous_hash = "0" * 64
        for event in self.audit_events():
            if event["previous_hash"] != previous_hash:
                return False
            payload = {
                key: event[key]
                for key in (
                    "sequence",
                    "event_id",
                    "previous_hash",
                    "event_type",
                    "actor_id",
                    "payload",
                    "created_at",
                )
            }
            if content_id(payload) != event["event_hash"]:
                return False
            previous_hash = str(event["event_hash"])
        return True

    def _idempotent(self, key: str, operation: str, request_hash: str) -> str | None:
        row = self.connection.execute(
            "SELECT operation, request_hash, entity_id FROM idempotency WHERE idempotency_key = ?",
            (key,),
        ).fetchone()
        if not row:
            return None
        if row["operation"] != operation or row["request_hash"] != request_hash:
            raise StateConflict("idempotency key was reused with different content")
        return str(row["entity_id"])

    def _remember(self, key: str, operation: str, request_hash: str, entity_id: str) -> None:
        self.connection.execute(
            "INSERT INTO idempotency VALUES (?, ?, ?, ?)",
            (key, operation, request_hash, entity_id),
        )

    def _exists(self, table: str, column: str, value: str) -> bool:
        if (table, column) != ("posts", "post_id"):
            raise ValueError("unsupported existence query")
        row = self.connection.execute("SELECT 1 FROM posts WHERE post_id = ?", (value,)).fetchone()
        return row is not None

    def _audit(self, event_type: str, actor_id: str, payload: dict[str, object]) -> None:
        row = self.connection.execute(
            "SELECT sequence, event_hash FROM audit_log ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        sequence = 1 if row is None else int(row["sequence"]) + 1
        previous_hash = "0" * 64 if row is None else str(row["event_hash"])
        created_at = _now()
        event_id = content_id(
            {
                "sequence": sequence,
                "event_type": event_type,
                "actor_id": actor_id,
                "payload": payload,
            }
        )
        event = {
            "sequence": sequence,
            "event_id": event_id,
            "previous_hash": previous_hash,
            "event_type": event_type,
            "actor_id": actor_id,
            "payload": payload,
            "created_at": created_at,
        }
        self.connection.execute(
            "INSERT INTO audit_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                sequence,
                event_id,
                previous_hash,
                content_id(event),
                event_type,
                actor_id,
                canonical_json(payload),
                created_at,
            ),
        )
