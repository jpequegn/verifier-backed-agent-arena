"""Single-command local release verification."""

import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REQUIRED_WHEEL_FILES = {
    "agent_arena/agents.py",
    "agent_arena/arena.py",
    "agent_arena/cli.py",
    "agent_arena/metrics.py",
    "agent_arena/web.py",
    "agent_arena/web_assets/index.html",
    "agent_arena/web_assets/styles.css",
    "agent_arena/web_assets/app.js",
    "agent_arena/py.typed",
}


def verify_wheel(path: Path) -> None:
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
    missing = REQUIRED_WHEEL_FILES - names
    if missing:
        raise RuntimeError(f"wheel is missing required files: {sorted(missing)}")


def _run(arguments: list[str], *, cwd: Path) -> None:
    print(f"+ {' '.join(arguments)}", flush=True)
    subprocess.run(arguments, cwd=cwd, check=True)


def main() -> None:
    root = Path.cwd()
    if not (root / "pyproject.toml").exists():
        raise SystemExit("run agent-arena-release-check from the repository root")
    python = sys.executable
    _run([python, "-m", "ruff", "format", "--check", "."], cwd=root)
    _run([python, "-m", "ruff", "check", "."], cwd=root)
    _run([python, "-m", "mypy"], cwd=root)
    _run([python, "-m", "pytest", "--cov", "--cov-report=term-missing"], cwd=root)
    with tempfile.TemporaryDirectory(prefix="agent-arena-release-") as temporary:
        work = Path(temporary)
        demo = work / "demo"
        distribution = work / "dist"
        _run(
            [python, "-m", "agent_arena", "demo", "--output", str(demo), "--seed", "2026"],
            cwd=root,
        )
        summary = json.loads((demo / "summary.json").read_text(encoding="utf-8"))
        if summary["rounds"] != 10 or len(summary["agents"]) != 4:
            raise RuntimeError(
                "demo did not complete ten rounds with baseline plus three strategies"
            )
        _run(["uv", "build", "--out-dir", str(distribution)], cwd=root)
        wheel = next(distribution.glob("*.whl"))
        verify_wheel(wheel)
    print("release check passed", flush=True)
