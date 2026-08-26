# Architecture

## System boundary

The project has five layers with one-way dependencies:

1. **Contracts and fixtures** define immutable, content-addressed scheduling artifacts.
2. **Verifier** checks feasibility and calculates score components without trusting agent claims.
3. **State and arena engine** journal rounds, actions, solutions, discussion, budgets, and provenance.
4. **Metrics** construct controlled variants, aggregate evidence, export trajectories, and apply gates.
5. **CLI, API, and dashboard** operate on saved artifacts and expose evidence to people and scripts.

The FastAPI application is read-only. It loads a saved `RunResult` and optional
`ExperimentReport`; it does not receive a writable database handle.

## Identity and replay

Problems, schedules, requests, responses, manifests, actions, results, metrics, trajectories, and
reports use canonical JSON SHA-256 identities. Timestamps are stored only in the SQLite audit log
and are excluded from deterministic result identity. Round and action idempotency keys let an
interrupted run continue without duplicating work.

## Persistence

SQLite stores problems, verified solutions, leaderboard components, discussion posts, round
checkpoints, action journals, idempotency records, and a hash-chained audit log. The action journal
is the source for resume and cumulative budget accounting. Saved JSON artifacts are portable read
models for the dashboard and downstream analysis.

## Provider boundary

Built-in strategies implement a provider-neutral `AgentStrategy` protocol. External model adapters
may produce the same strict `AgentResponse`, but the engine independently checks identity,
visibility, token use, action use, problem identity, and citation validity before persistence.
