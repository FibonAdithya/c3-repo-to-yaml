"""An OpenEvolve task whose config does not load: detection keeps the file, the reader names it, and no field that a
config sets falls back to OpenEvolve's or c3's defaults. Tested at the command line, because the gap was at the seam
between detection and the reader."""
from pathlib import Path

import pytest

from c3_scaffold.cli import main
from c3_scaffold.model import load

EVALUATOR = "def evaluate(program_path):\n    return {'combined_score': 1.0}\n"
# A tab in the indentation is a YAML error; the rest states values that OpenEvolve's defaults would replace.
BROKEN = ("max_iterations: 50\nevaluator:\n  timeout: 30\ndatabase:\n\tnum_islands: 2\n"
          "prompt:\n  system_message: Go.\n")
GOOD = "max_iterations: 7\ndatabase:\n  num_islands: 1\nprompt:\n  system_message: Go.\n"
FROM_CONFIG = {"problem": ["timeout_seconds", "instructions"], "loop": ["groups", "agents", "stop_after"],
               "settings": ["exploit", "inspirations", "bins", "every", "model"]}


def task(tmp_path: Path, files: dict[str, str], evaluator: str = EVALUATOR) -> Path:
    repo = tmp_path / "repo"
    for name, text in {"evaluator.py": evaluator, "initial_program.py": "x = 1\n", **files}.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8")
    return repo


def assert_config_fields_unresolved(out: Path, name: str) -> None:
    e = load(out / "experiment.yaml")
    for section, keys in FROM_CONFIG.items():
        for key in keys:
            f = getattr(e, section)[key]
            assert f.status == "unresolved", (section, key, f)
            assert name in f.why and "YAML" in f.why, (section, key, f.why)
    report = (out / "REPORT.md").read_text()
    assert "which has no config" not in report and name in report


@pytest.mark.parametrize("evaluator", ["import openevolve\n" + EVALUATOR, EVALUATOR])
def test_the_only_config_is_broken(tmp_path, evaluator):
    """The reviewer's probe gave timeout 300, groups 5 and stop_after 10000, each `default`. Without an import of
    openevolve, the `max_iterations:` line of the broken file is what makes it an OpenEvolve task."""
    repo = task(tmp_path, {"config.yaml": BROKEN}, evaluator)
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    assert_config_fields_unresolved(out, "config.yaml")


def test_a_broken_config_is_accepted_for_config(tmp_path):
    repo = task(tmp_path, {"config.yaml": BROKEN})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out), "--config", "config.yaml"]) == 3
    assert_config_fields_unresolved(out, "config.yaml")


def test_a_broken_file_in_configs_counts(tmp_path):
    repo = task(tmp_path, {"configs/run.yaml": BROKEN}, "import openevolve\n" + EVALUATOR)
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    assert_config_fields_unresolved(out, "configs/run.yaml")


def test_a_broken_file_beside_a_good_config_needs_a_choice(tmp_path, capsys):
    repo = task(tmp_path, {"config.yaml": GOOD, "other.yaml": BROKEN})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    assert_config_fields_unresolved(out, "other.yaml")
    assert "--config" in load(out / "experiment.yaml").problem["timeout_seconds"].why
    again = tmp_path / "again"
    assert main([str(repo), "-o", str(again), "--config", "config.yaml"]) == 0
    e = load(again / "experiment.yaml")
    assert (e.loop["stop_after"].value, e.loop["stop_after"].status) == (7, "read")
