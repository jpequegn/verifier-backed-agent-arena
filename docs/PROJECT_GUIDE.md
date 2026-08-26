# Project Guide

## What it can do

- Run deterministic multi-agent scheduling experiments without credentials.
- Enforce feasibility, identity, visibility, citation, and budget constraints.
- Resume interrupted rounds from an immutable action journal.
- Compare shared state with isolated, no-board, and no-verifier controls.
- Export verifier-labeled trajectories for analysis or model training research.
- Fail releases on quality regressions even when activity grows.

## Typical usage patterns

Use the default demo to validate installation and inspect the dashboard. Use `run` for a single
seeded experiment, `report` for multi-seed controlled comparisons, and `export` when another tool
needs row-oriented trajectories. Preserve the manifest, result, report, database, and code revision
together when results must be audited.

For external model research, implement the provider protocol while leaving verifier and persistence
ownership unchanged. Start with tight budgets and train fixtures, choose thresholds before reading
holdout outcomes, then compare against deterministic and isolated baselines.

## Extensions

1. Add provider adapters for several model families and compare cost-normalized improvement.
2. Replace scheduling with theorem checking, program repair, configuration search, or workflow
   planning where a deterministic verifier can own truth.
3. Add adversarial agents that attempt score spoofing, citation fabrication, collusion, or denial of
   budget to test mechanism resilience.
4. Learn a policy from exported trajectories, then evaluate it on untouched fixture versions.
5. Allocate budgets dynamically based on marginal verified improvement rather than fixed quotas.
6. Use graph-aware attribution to estimate which parent lineages create durable gains.
7. Add signed artifact bundles and remote append-only audit storage for cross-team experiments.

## Innovative uses

Treat the arena as a market-design simulator: vary what agents can observe, what evidence earns
credit, and how budgets replenish, then measure whether incentives improve objective outcomes. It
can also serve as a data factory for process-supervision research because each proposal is paired
with its exact visible context and an execution-owned verdict rather than a self-evaluation.
