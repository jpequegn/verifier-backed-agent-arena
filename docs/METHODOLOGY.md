# Methodology

## Experimental unit

One run binds a scheduling problem, agent set, budgets, mode, verifier-feedback policy, round count,
and seed in a versioned content-addressed manifest. Agent order changes deterministically by round.
Observations include only state available before that round, so agents in the same round do not
observe one another prematurely.

## Measures

The report retains best verified score over time, valid-submission rate, tokens per verified
improvement, borrowing rate, citation rate, schedule diversity, time to best score, total actions,
and 95 percent confidence intervals across seeds. Raw requests, responses, attribution, and verifier
verdicts remain available in run results and JSONL trajectory exports.

## Leakage control

Holdout fixtures omit reference makespans. Trajectories contain the problem, visible state, agent
response, and resulting verifier verdict. They do not contain reference schedules, hidden targets,
or optimal answers. The no-verifier variant also strips verdicts from visible solution records.

## Interpretation

The built-in strategies are deterministic baselines that exercise the protocol. Equal scores across
variants are evidence that the harness can report a null result. They are not evidence that shared
state is useless for learned agents. A real study should add multiple model families, repeated API
sampling, stronger tasks, preregistered thresholds, uncertainty analysis, and independent holdouts.

## Regression policy

Gates evaluate verified quality and efficiency, not message or action volume. A run can fail for low
validity, excessive cost per improvement, low best score, or inadequate shared lift even when it
produces more actions.
