# Verifier-Backed Agent Arena

Verifier-Backed Agent Arena is a local laboratory for testing whether shared state, verifier
feedback, and collaboration improve optimization outcomes. Four deterministic agents solve the
same heterogeneous scheduling problem over repeated rounds. Repository-owned code verifies every
schedule and derives every leaderboard score.

Source project: [project-ideas #251](https://github.com/jpequegn/project-ideas/issues/251).

## Quick start

Python 3.12 and [uv](https://docs.astral.sh/uv/) are required. The default demo uses no API keys.

```bash
uv sync --all-groups --no-editable
uv run agent-arena demo --output .arena/demo
uv run agent-arena serve \
  --result .arena/demo/result.json \
  --report .arena/demo/experiment-report.json
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The dashboard shows score components,
verifier traces, parent solutions, citations, cumulative budgets, and controlled ablations.

## What the demo proves

- A seeded ten-round run is deterministic and resumable.
- Invalid schedules cannot enter the verifier-derived leaderboard.
- Agent observations, responses, citations, costs, and verdicts are retained as evidence.
- Shared, isolated, no-board, and no-verifier variants can be compared from one manifest.
- Quality gates can fail even when agents produce more activity.

The built-in strategies are deterministic algorithms, not learned models. The checked-in example
currently reports no shared-state lift over isolation. That is a valid null result and does not
support a claim about emergent intelligence, general reasoning, or real-world multi-agent value.

## Commands

`agent-arena` includes `fixtures`, `verify`, `submit`, `discuss`, `run`, `resume`, `leaderboard`,
`report`, `export`, `serve`, and `demo`. See [Usage](docs/USAGE.md) for complete examples.

Run the full release gate from the repository root:

```bash
uv run agent-arena-release-check
```

It validates formatting, lint, typing, unit/integration/browser tests, the deterministic demo,
wheel construction, and packaged dashboard assets.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Mechanism design](docs/MECHANISM_DESIGN.md)
- [Methodology](docs/METHODOLOGY.md)
- [Security](docs/SECURITY.md)
- [Usage](docs/USAGE.md)
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Typical uses and extensions](docs/PROJECT_GUIDE.md)

Licensed under the MIT License.
