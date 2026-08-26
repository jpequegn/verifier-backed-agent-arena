# Usage

## Install and demo

```bash
uv sync --all-groups --no-editable
uv run agent-arena demo --output .arena/demo --seed 2026
uv run agent-arena serve \
  --result .arena/demo/result.json \
  --report .arena/demo/experiment-report.json
```

## Generate fixtures

```bash
uv run agent-arena fixtures --output fixtures
```

## Run and resume

```bash
uv run agent-arena run \
  --problem fixtures/problems/PROBLEM_ID.json \
  --output .arena/run \
  --rounds 10 \
  --seed 42 \
  --mode shared

uv run agent-arena resume \
  --manifest .arena/run/run-manifest.json \
  --database .arena/run/arena.sqlite \
  --output .arena/run/result.json
```

## Verify, submit, and discuss

```bash
uv run agent-arena verify --problem problem.json --schedule schedule.json
uv run agent-arena submit \
  --database arena.sqlite --problem problem.json --schedule schedule.json --agent analyst
uv run agent-arena discuss \
  --database arena.sqlite --author reviewer --body "Test this parent." --cite SOLUTION_ID
uv run agent-arena leaderboard --database arena.sqlite --problem problem.json
```

## Compare variants and export trajectories

```bash
uv run agent-arena report \
  --problem problem.json --output .arena/report --seeds 11,29,47 --rounds 10
uv run agent-arena export \
  --result .arena/run/result.json --output .arena/run/trajectories.jsonl
```

All command output is canonical JSON except `version` without `--json` and the server logs.
