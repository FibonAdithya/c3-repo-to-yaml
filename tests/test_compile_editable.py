"""compile settles an editable path that the scaffold left unresolved: for a framework whose judge/original/ holds the
whole task folder it copies the newly named path from judge/original/ into starter/."""
from pathlib import Path

from c3_scaffold.cli import main
from c3_scaffold.model import load, save

EVALUATOR = "import math\ndef evaluate(program_path):\n    return {'combined_score': 1.0}\n"
CONFIG = "max_iterations: 10\nprompt:\n  system_message: Go.\n"


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def two_starters(tmp_path: Path) -> Path:
    """The reviewer's probe: initial_program.py and initial_program.cpp, so editable is unresolved."""
    repo = tmp_path / "repo"
    repo.mkdir()
    for name, text in {"evaluator.py": EVALUATOR, "config.yaml": CONFIG, "initial_program.py": "x = 1\n",
                       "initial_program.cpp": "int main() { return 0; }\n"}.items():
        (repo / name).write_text(text)
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    e = load(out / "experiment.yaml")
    assert e.problem["editable"].status == "unresolved"
    assert sorted(p.name for p in (out / "starter").iterdir()) == ["TASK.md"]
    return out


def settle(out: Path, path: str) -> None:
    e = load(out / "experiment.yaml")
    for name, value in (("editable", [path]), ("submit", path)):
        e.problem[name].value, e.problem[name].status = value, "read"
    save(e, out / "experiment.yaml")


def test_compile_copies_a_newly_named_editable_file_into_the_starter(tmp_path):
    out = two_starters(tmp_path)
    settle(out, "initial_program.py")
    assert main(["compile", str(out)]) == 0
    assert (out / "starter" / "initial_program.py").read_text() == "x = 1\n"
    assert not (out / "starter" / "initial_program.cpp").exists()
    assert 'swarm submit initial_program.py "' in (out / "starter" / "TASK.md").read_text()
    assert main(["compile", str(out)]) == 0                  # a second compile keeps it


def test_compile_refuses_an_editable_path_that_judge_original_lacks(tmp_path, capsys):
    out = two_starters(tmp_path)
    settle(out, "solver.py")
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err
    assert "solver.py" in err and "judge/original/" in err and len(err.strip().splitlines()) == 1
    assert snapshot(out) == before
