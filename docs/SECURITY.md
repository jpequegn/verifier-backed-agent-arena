# Security

## Local-first assumptions

The default system uses deterministic local strategies and requires no secrets or network access.
The dashboard binds to `127.0.0.1` by default and is read-only. Do not expose it publicly without an
authentication and authorization layer, TLS termination, request limits, and deployment hardening.

## Untrusted artifacts

Pydantic contracts reject undeclared fields and malformed identities. Provider output is untrusted.
The engine validates provider identity, budgets, problem identity, and citation visibility. The
verifier ignores self-reported scores. Dashboard text is escaped before insertion into HTML.

## Persistence integrity

SQLite foreign keys and idempotency constraints protect references and retries. Audit events form a
hash chain that detects modification, but this is tamper evidence rather than tamper prevention. An
attacker with filesystem access can replace the database and all exported artifacts.

## External providers

An external model adapter should isolate credentials from prompts and persisted trajectories,
enforce request timeouts and size limits, and treat model responses as hostile JSON. Never grant an
agent direct writes to leaderboard tables or verifier implementation files.
