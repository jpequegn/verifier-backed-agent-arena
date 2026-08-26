import json
from pathlib import Path

from typer.testing import CliRunner

from agent_arena.arena import RunResult
from agent_arena.cli import app
from agent_arena.demo import write_artifact
from agent_arena.fixtures import build_fixtures, reference_schedule


def test_cli_exposes_the_complete_command_contract() -> None:
    output = CliRunner().invoke(app, ["--help"]).stdout
    for command in (
        "fixtures",
        "verify",
        "submit",
        "discuss",
        "run",
        "resume",
        "leaderboard",
        "report",
        "export",
        "serve",
        "demo",
    ):
        assert command in output


def test_fixture_verify_submit_and_discuss_commands(tmp_path: Path) -> None:
    runner = CliRunner()
    fixture_dir = tmp_path / "fixtures"
    fixture_result = runner.invoke(app, ["fixtures", "--output", str(fixture_dir)])
    assert fixture_result.exit_code == 0
    assert (fixture_dir / "manifest.json").exists()

    problem = build_fixtures()[1][0]
    schedule = reference_schedule(problem)
    problem_path = tmp_path / "problem.json"
    schedule_path = tmp_path / "schedule.json"
    database = tmp_path / "manual.sqlite"
    write_artifact(problem_path, problem)
    write_artifact(schedule_path, schedule)
    verified = runner.invoke(
        app,
        ["verify", "--problem", str(problem_path), "--schedule", str(schedule_path)],
    )
    assert verified.exit_code == 0
    assert json.loads(verified.stdout)["valid"] is True
    submitted = runner.invoke(
        app,
        [
            "submit",
            "--database",
            str(database),
            "--problem",
            str(problem_path),
            "--schedule",
            str(schedule_path),
            "--agent",
            "manual-agent",
        ],
    )
    assert submitted.exit_code == 0
    solution_id = json.loads(submitted.stdout)["solution_id"]
    discussed = runner.invoke(
        app,
        [
            "discuss",
            "--database",
            str(database),
            "--author",
            "reviewer",
            "--body",
            "This result is independently verifiable.",
            "--cite",
            solution_id,
        ],
    )
    assert discussed.exit_code == 0
    assert json.loads(discussed.stdout)["cited_solution_ids"] == [solution_id]


def test_run_resume_leaderboard_report_and_export_commands(tmp_path: Path) -> None:
    runner = CliRunner()
    problem = build_fixtures()[1][0]
    problem_path = tmp_path / "problem.json"
    write_artifact(problem_path, problem)
    run_dir = tmp_path / "run"
    run = runner.invoke(
        app,
        [
            "run",
            "--problem",
            str(problem_path),
            "--output",
            str(run_dir),
            "--rounds",
            "2",
            "--seed",
            "9",
        ],
    )
    assert run.exit_code == 0, run.stdout
    first = RunResult.model_validate_json((run_dir / "result.json").read_text())
    resumed_path = run_dir / "resumed.json"
    resumed = runner.invoke(
        app,
        [
            "resume",
            "--manifest",
            str(run_dir / "run-manifest.json"),
            "--database",
            str(run_dir / "arena.sqlite"),
            "--output",
            str(resumed_path),
        ],
    )
    assert resumed.exit_code == 0
    assert RunResult.model_validate_json(resumed_path.read_text()).result_id == first.result_id
    board = runner.invoke(
        app,
        [
            "leaderboard",
            "--database",
            str(run_dir / "arena.sqlite"),
            "--problem",
            str(problem_path),
        ],
    )
    assert board.exit_code == 0
    assert json.loads(board.stdout)[0]["rank"] == 1
    trajectory = tmp_path / "trajectory.jsonl"
    exported = runner.invoke(
        app,
        ["export", "--result", str(run_dir / "result.json"), "--output", str(trajectory)],
    )
    assert exported.exit_code == 0
    assert len(trajectory.read_text().splitlines()) == 8

    report_dir = tmp_path / "report"
    reported = runner.invoke(
        app,
        [
            "report",
            "--problem",
            str(problem_path),
            "--output",
            str(report_dir),
            "--seeds",
            "3",
            "--rounds",
            "1",
        ],
    )
    assert reported.exit_code == 0
    payload = json.loads((report_dir / "experiment-report.json").read_text())
    assert {item["variant"] for item in payload["aggregates"]} == {
        "shared",
        "isolated",
        "no_board",
        "no_verifier",
    }
