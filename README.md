# Verifier-Backed Agent Arena

Verifier-Backed Agent Arena is a local experiment for studying agent environment design. Agents
share scheduling solutions and discussion, compete on an execution-verified leaderboard, and receive
deterministic feedback between rounds.

Source project: [project-ideas #251](https://github.com/jpequegn/project-ideas/issues/251).

## Scoring boundary

Agents may propose schedules, explanations, citations, and self-reported estimates. None of those
claims affect rank. Repository-owned verifier code checks every schedule and calculates every score.
Invalid submissions receive reason-coded rejections and cannot enter the competitive leaderboard.

The default experiment uses deterministic local strategies and requires no API keys. Optional model
adapters will remain outside the verifier boundary.

## Development

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required.

```bash
uv sync --all-groups --no-editable
uv run --no-sync ruff format --check .
uv run --no-sync ruff check .
uv run --no-sync mypy
uv run --no-sync pytest --cov --cov-report=term-missing
uv build
```

When source changes under a workspace path containing spaces, rebuild the non-editable package with
`uv sync --all-groups --no-editable --reinstall-package verifier-backed-agent-arena`.

Licensed under the MIT License.
