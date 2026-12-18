"""One test per framework across the seams: scaffold a repo in which one field starts unresolved, settle it the way
REPORT.md says, compile, then check with check.py's command helper replaced by the fake of test_check.py."""
import json
from pathlib import Path

from c3_scaffold.check import check
from c3_scaffold.cli import main
from c3_scaffold.model import load, save
from c3_scaffold.yamlio import load_all
from test_check import Fake, install

FIXTURES = Path(__file__).parent / "fixtures" / "repos"
IMAGE_REPO = "c3-scaffold-test"


def to_settle(out: Path) -> str:
    text = (out / "REPORT.md").read_text(encoding="utf-8")
    assert text.startswith("Not ready")
    return text[text.index("## To settle"):text.index("\n## ", text.index("## To settle") + 1)]


def test_openevolve_metric_settled_by_hand(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "evaluator.py").write_text("def evaluate(program_path):\n    return {'accuracy': 0.25, 'speed': 2.0}\n")
    (repo / "initial_program.py").write_text("x = 1\n")
    (repo / "config.yaml").write_text("max_iterations: 10\nprompt:\n  system_message: Go.\n")
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    settle = to_settle(out)
    assert "`problem.metric` is unresolved" in settle and "accuracy, speed" in settle
    e = load(out / "experiment.yaml")
    e.problem["metric"].value, e.problem["metric"].status = "accuracy", "read"
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    assert json.loads((out / "judge" / "config.json").read_text())["metric"] == "accuracy"
    assert "`accuracy`" in (out / "starter" / "TASK.md").read_text()
    install(monkeypatch, Fake(generated={"objectives": {"accuracy": 0.25}, "status": "valid"}))
    assert check(out, local=True)[0] == "ready"                 # python:3.12: no image of our own to push
    install(monkeypatch, Fake(generated={"objectives": {"accuracy": 0.25}, "status": "valid"}))
    assert main(["check", "--local", str(out)]) == 0


def test_karpathy_image_repo_settled_by_hand(tmp_path, monkeypatch):
    out = tmp_path / "out"
    assert main([str(FIXTURES / "karpathy_autoresearch"), "-o", str(out), "--hardware", "cpu-m8i-4vcpu-16gb"]) == 3
    settle = to_settle(out)
    assert "`problem.image` is unresolved" in settle and "source.image_repo" in settle
    e = load(out / "experiment.yaml")
    e.source["image_repo"] = IMAGE_REPO
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    image = load(out / "experiment.yaml").problem["image"]
    assert image.status == "inferred" and image.value.startswith(f"{IMAGE_REPO}/karpathy-autoresearch:")
    assert load_all((out / "evaluator.yaml").read_text())[0]["spec"]["image"] == image.value
    install(monkeypatch, Fake(generated={"objectives": {"neg_val_bpb": -0.25}, "status": "valid"}))
    assert check(out, local=True)[0] == "ready, image not pushed"
    install(monkeypatch, Fake(generated={"objectives": {"neg_val_bpb": -0.25}, "status": "valid"}))
    assert main(["check", "--local", str(out)]) == 0


def test_coral_direction_settled_by_hand(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    task = root / "task"
    (task / "seed").mkdir(parents=True)
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "task.yaml").write_text("task:\n  name: demo\n  description: Do it.\n"
                                    "grader:\n  entrypoint: demo_grader.grader:Grader\n  direction: maximise\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    settle = to_settle(out)
    assert "`problem.direction` is unresolved" in settle and "maximise" in settle
    e = load(out / "experiment.yaml")
    e.problem["direction"].value, e.problem["direction"].status = "higher", "read"
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    assert json.loads((out / "judge" / "config.json").read_text())["grader"]["direction"] == "maximize"
    install(monkeypatch, Fake(generated={"objectives": {"score": 0.25}, "status": "valid"}))
    assert check(out, local=True)[0] == "ready, image not pushed"
    install(monkeypatch, Fake(generated={"objectives": {"score": 0.25}, "status": "valid"}))
    assert main(["check", "--local", str(out)]) == 0
