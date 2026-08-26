import zipfile
from pathlib import Path

import pytest

from agent_arena.release import REQUIRED_WHEEL_FILES, verify_wheel


def test_wheel_content_verification_fails_closed(tmp_path: Path) -> None:
    complete = tmp_path / "complete.whl"
    with zipfile.ZipFile(complete, "w") as archive:
        for name in REQUIRED_WHEEL_FILES:
            archive.writestr(name, "content")
    verify_wheel(complete)

    incomplete = tmp_path / "incomplete.whl"
    with zipfile.ZipFile(incomplete, "w") as archive:
        archive.writestr("agent_arena/__init__.py", "")
    with pytest.raises(RuntimeError, match="missing required files"):
        verify_wheel(incomplete)
