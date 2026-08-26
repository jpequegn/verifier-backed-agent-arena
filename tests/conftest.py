from pathlib import Path

import pytest

from agent_arena.demo import DemoArtifacts, run_demo


@pytest.fixture(scope="session")
def demo_artifacts(tmp_path_factory: pytest.TempPathFactory) -> DemoArtifacts:
    return run_demo(Path(tmp_path_factory.mktemp("complete-demo")), seed=2026)
