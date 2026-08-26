import json
from pathlib import Path

from agent_arena.demo import DemoArtifacts


def test_complete_demo_generates_ten_round_comparative_evidence(
    demo_artifacts: DemoArtifacts,
) -> None:
    summary = json.loads(demo_artifacts.summary.read_text(encoding="utf-8"))
    assert summary["rounds"] == 10
    assert summary["submitted_actions"] == 40
    assert summary["agents"] == [
        "collaborator",
        "deterministic",
        "greedy",
        "local-search",
    ]
    assert set(summary["variants"]) == {
        "shared",
        "isolated",
        "no_board",
        "no_verifier",
    }
    assert demo_artifacts.database.stat().st_size > 0
    assert len(demo_artifacts.trajectories.read_text().splitlines()) == 40
    expected = json.loads((Path("examples/demo/expected-summary.json")).read_text(encoding="utf-8"))
    assert summary == expected
