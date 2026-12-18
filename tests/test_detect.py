from pathlib import Path

import pytest

from c3_scaffold.model import ExperimentError
from c3_scaffold.readers import Candidate, detect, read, read_text

OE_ROOT = Path(__file__).parent / "fixtures" / "repos" / "openevolve"
CP = Path("examples/circle_packing")

EVALUATOR = "def evaluate(program_path):\n    return {'combined_score': 1.0}\n"
CORAL_TASK = "task:\n  name: demo\n  description: do it\ngrader:\n  entrypoint: grader:Grader\n"
KARPATHY = "Log to results.tsv.\nUse grep to read the metric.\nLOOP FOREVER.\n"


def write(base: Path, files: dict[str, str | bytes]) -> Path:
    for name, content in files.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            p.write_bytes(content)
        else:
            p.write_text(content, encoding="utf-8")
    return base


def test_detects_circle_packing_with_four_configs():
    found = [c for c in detect(OE_ROOT) if c.task == CP]
    assert len(found) == 1
    assert found[0].framework == "openevolve"
    assert len(found[0].configs) == 4
    assert found[0].configs == sorted(found[0].configs)
    assert Path("config_phase_1.yaml") in found[0].configs


def test_fixture_repo_gives_both_tasks_sorted():
    assert [(c.framework, c.task) for c in detect(OE_ROOT)] == [
        ("openevolve", CP), ("openevolve", Path("examples/rust_adaptive_sort"))]


def test_plain_evaluator_without_openevolve_is_not_detected(tmp_path):
    # An evaluate() function alone is common outside OpenEvolve: without a config holding max_iterations or an
    # openevolve import it is not enough.
    write(tmp_path, {"evaluator.py": EVALUATOR, "initial_program.py": "x = 1\n", "config.yaml": "llm:\n  a: 1\n"})
    assert detect(tmp_path) == []


def test_empty_repo_gives_no_candidate(tmp_path):
    assert detect(tmp_path) == []


def test_openevolve_import_is_enough(tmp_path):
    write(tmp_path, {"evaluator.py": "from openevolve.evaluation_result import EvaluationResult\n" + EVALUATOR})
    assert detect(tmp_path) == [Candidate("openevolve", Path("."), [])]


def test_configs_folder_counts(tmp_path):
    write(tmp_path, {"t/evaluator.py": EVALUATOR, "t/configs/a.yaml": "max_iterations: 3\n"})
    assert detect(tmp_path) == [Candidate("openevolve", Path("t"), [Path("configs/a.yaml")])]


def test_evaluate_with_two_required_arguments_is_not_openevolve(tmp_path):
    write(tmp_path, {"evaluator.py": "def evaluate(a, b):\n    pass\n", "config.yaml": "max_iterations: 3\n"})
    assert detect(tmp_path) == []


def test_coral_task_yaml(tmp_path):
    write(tmp_path, {"a/task.yaml": CORAL_TASK, "b/task.yaml": "task:\n  name: x\ngrader:\n  timeout: 3\n"})
    assert detect(tmp_path) == [Candidate("coral", Path("a"), [Path("task.yaml")])]


@pytest.mark.parametrize("name", ["program.md", "old_program.md", "PROGRAM.MD"])
def test_karpathy_program_with_two_markers(tmp_path, name):
    write(tmp_path, {name: KARPATHY})
    assert detect(tmp_path) == [Candidate("karpathy", Path("."), [Path(name)])]


def test_karpathy_program_with_one_marker_is_not_detected(tmp_path):
    write(tmp_path, {"program.md": "Write every result to results.tsv and stop.\n", "notes.md": KARPATHY})
    assert detect(tmp_path) == []


@pytest.mark.parametrize("content", [b"task: [\n", b"task: \xff\xfe\ngrader:\n  entrypoint: g\n",
                                     b"task: x\ndate: 2001-13-45\ngrader:\n  entrypoint: g\n",
                                     b"task: &x [*x]\ngrader:\n  entrypoint: g\n"])
def test_broken_task_yaml_is_skipped(tmp_path, content):
    write(tmp_path, {"bad/task.yaml": content, "good/task.yaml": CORAL_TASK})
    assert detect(tmp_path) == [Candidate("coral", Path("good"), [Path("task.yaml")])]


@pytest.mark.parametrize("folder", [".git", ".venv", "node_modules", "target"])
def test_skipped_folders_are_not_searched(tmp_path, folder):
    write(tmp_path, {f"{folder}/program.md": KARPATHY, f"{folder}/x/task.yaml": CORAL_TASK})
    assert detect(tmp_path) == []


def test_several_tasks_are_sorted(tmp_path):
    write(tmp_path, {"z/task.yaml": CORAL_TASK, "a/program.md": KARPATHY, "m/task.yaml": CORAL_TASK})
    assert [(c.framework, str(c.task)) for c in detect(tmp_path)] == [
        ("karpathy", "a"), ("coral", "m"), ("coral", "z")]


def test_unknown_framework_raises(tmp_path):
    with pytest.raises(ExperimentError, match="unknown framework 'made-up'"):
        read(tmp_path, Candidate("made-up", Path("."), []), None)


def test_read_text_reports_missing_and_non_utf8(tmp_path):
    (tmp_path / "bad.txt").write_bytes(b"\xff\xfe")
    text, why = read_text(tmp_path / "bad.txt")
    assert text is None and "not UTF-8" in why
    text, why = read_text(tmp_path / "missing.txt")
    assert text is None and "cannot read" in why


def test_parsing_repo_code_prints_no_syntax_warning(tmp_path):
    # Python warns about an invalid escape sequence while it parses; a repo's code is data, so its warnings are not ours.
    import warnings
    from c3_scaffold.readers import parse_python
    (tmp_path / "train.py").write_text('PATTERN = "\\d+ \\ "\n', encoding="utf-8")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        tree, why = parse_python(tmp_path / "train.py")
    assert tree is not None and why == ""
