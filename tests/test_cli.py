"""The command line: choosing a task and a config, cloning, exit codes and messages."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from c3_scaffold.cli import main
from c3_scaffold.model import load

ROOT = Path(__file__).parent / "fixtures" / "repos" / "openevolve"
CP = ROOT / "examples" / "circle_packing"
CP_ARGS = [str(ROOT), "--task", "examples/circle_packing", "--config", "config_phase_1.yaml"]


def one_line(err: str) -> str:
    lines = err.strip().splitlines()
    assert len(lines) == 1, err
    return lines[0]


def test_several_candidates_are_listed(capsys, tmp_path):
    assert main([str(ROOT), "-o", str(tmp_path / "out")]) == 2
    line = one_line(capsys.readouterr().err)
    assert "examples/circle_packing" in line and "examples/rust_adaptive_sort" in line and "--task" in line
    assert not (tmp_path / "out").exists()


def test_several_configs_ask_for_config(capsys, tmp_path):
    assert main([str(ROOT), "--task", "examples/circle_packing", "-o", str(tmp_path / "out")]) == 2
    line = one_line(capsys.readouterr().err)
    assert "--config" in line and "config_phase_2.yaml" in line
    assert not (tmp_path / "out").exists()


def test_unknown_task_or_config_is_refused(capsys, tmp_path):
    assert main([str(ROOT), "--task", "examples/nothing", "-o", str(tmp_path / "out")]) == 2
    assert "examples/circle_packing" in one_line(capsys.readouterr().err)
    assert main([*CP_ARGS[:3], "--config", "nope.yaml", "-o", str(tmp_path / "out")]) == 2
    assert "config_phase_1.yaml" in one_line(capsys.readouterr().err)
    assert not (tmp_path / "out").exists()


def test_not_recognised(capsys, tmp_path):
    (tmp_path / "empty").mkdir()
    assert main([str(tmp_path / "empty"), "-o", str(tmp_path / "out")]) == 2
    assert "not recognised" in one_line(capsys.readouterr().err)
    assert main([str(tmp_path / "missing"), "-o", str(tmp_path / "out")]) == 2
    one_line(capsys.readouterr().err)


def test_override_that_breaks_a_block_rule_is_refused(capsys, tmp_path):
    assert main([*CP_ARGS, "--agents", "1", "-o", str(tmp_path / "out")]) == 2
    line = one_line(capsys.readouterr().err)
    assert "agents is 1" in line and "groups is 4" in line
    assert not (tmp_path / "out").exists()
    assert main([*CP_ARGS, "--usd", "0", "-o", str(tmp_path / "out")]) == 2
    assert "--usd" in one_line(capsys.readouterr().err)


def test_bad_flag_value_gives_exit_2_without_traceback(capsys, tmp_path):
    assert main([*CP_ARGS, "--agents", "many", "-o", str(tmp_path / "out")]) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_output_defaults_to_name_swarm_in_the_current_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(CP_ARGS) == 3
    assert (tmp_path / "circle-packing-swarm" / "swarm.yaml").is_file()


def test_failed_clone_gives_exit_2_and_no_folder(tmp_path, monkeypatch, capsys):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    monkeypatch.chdir(tmp_path)
    assert main(["file:///nowhere.git", "-o", str(tmp_path / "out")]) == 2
    line = one_line(capsys.readouterr().err)
    assert "/nowhere.git" in line and "does not appear to be a git repository" in line   # git's own message
    assert not (tmp_path / "out").exists()
    assert list(scratch.iterdir()) == []                            # the clone's temporary folder is gone
    assert sorted(p.name for p in tmp_path.iterdir()) == ["scratch"]


def test_clone_of_a_local_file_url(tmp_path, capsys):
    src = tmp_path / "src"
    shutil.copytree(CP, src / "examples" / "circle_packing")
    git = ["git", "-C", str(src), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    subprocess.run(["git", "init", "-q", str(src)], check=True, env=env)
    subprocess.run([*git, "add", "examples"], check=True, env=env)
    subprocess.run([*git, "commit", "-q", "-m", "fixture"], check=True, env=env)
    commit = subprocess.run([*git, "rev-parse", "HEAD"], check=True, env=env, capture_output=True,
                            text=True).stdout.strip()
    url = f"file://{src}"
    out = tmp_path / "out"
    assert main([url, "--task", "examples/circle_packing", "--config", "config_phase_1.yaml",
                 "--image-repo", "r", "-o", str(out)]) == 0
    e = load(out / "experiment.yaml")
    assert e.source["repo"] == url and e.source["commit"] == commit
    assert (out / "judge" / "original" / "evaluator.py").read_bytes() == (CP / "evaluator.py").read_bytes()


def test_scaffold_never_runs_repo_code(tmp_path):
    marker = tmp_path / "marker"
    code = f"open({str(marker)!r}, 'w').write('ran')\n"
    repo = tmp_path / "repo"
    (repo / "configs").mkdir(parents=True)
    (repo / "evaluator.py").write_text(code + "def evaluate(program_path):\n    return {'combined_score': 1.0}\n")
    (repo / "initial_program.py").write_text(code + "import numpy\n")
    (repo / "configs" / "config.yaml").write_text("max_iterations: 5\nprompt:\n  system_message: Go.\n")
    (repo / "configs" / "__init__.py").write_text(code)
    (repo / "setup.py").write_text(code)
    (repo / "conftest.py").write_text(code)
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3                    # numpy needs an image, so --image-repo is missing
    assert main(["compile", str(out)]) == 3
    assert not marker.exists()


def test_compile_of_a_folder_without_experiment_yaml(capsys, tmp_path):
    assert main(["compile", str(tmp_path)]) == 2
    one_line(capsys.readouterr().err)


def test_report_is_printed(capsys, tmp_path):
    assert main([*CP_ARGS, "--image-repo", "r", "-o", str(tmp_path / "out")]) == 0
    assert capsys.readouterr().out == (tmp_path / "out" / "REPORT.md").read_text()


def test_unwritable_output_folder_gives_one_line(tmp_path, capsys):
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o555)
    try:
        assert main([*CP_ARGS, "-o", str(locked / "out")]) == 2
    finally:
        locked.chmod(0o755)
    assert "Permission denied" in one_line(capsys.readouterr().err)
    assert list(locked.iterdir()) == []
