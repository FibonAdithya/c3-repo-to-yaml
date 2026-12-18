"""`check` refuses a folder whose generated files are not what its experiment.yaml gives: experiment.yaml was edited
after the last `compile`, or a generated file was edited by hand. The command helper is the fake of test_check.py, so
no command runs."""
import shutil
from pathlib import Path

import pytest

from c3_scaffold.check import check
from c3_scaffold.cli import main
from c3_scaffold.model import load, save
from test_check import Fake, install, step

FIXTURES = Path(__file__).parent / "fixtures" / "repos"
IMAGE_REPO = "c3-scaffold-test"
SCAFFOLDS = {
    "openevolve": [str(FIXTURES / "openevolve"), "--task", "examples/circle_packing", "--config", "config_phase_1.yaml"],
    "karpathy": [str(FIXTURES / "karpathy_autoresearch"), "--hardware", "cpu-m8i-4vcpu-16gb"],
    "coral": [str(FIXTURES / "coral"), "--task", "examples/circle_packing"],
}
SCORES = {"openevolve": "combined_score", "karpathy": "neg_val_bpb", "coral": "score"}


@pytest.fixture(scope="module")
def scaffolded(tmp_path_factory) -> dict[str, Path]:
    out = {}
    for name, args in SCAFFOLDS.items():
        folder = tmp_path_factory.mktemp(name) / "out"
        assert main([*args, "-o", str(folder), "--image-repo", IMAGE_REPO]) == 0
        out[name] = folder
    return out


def copy(scaffolded: dict[str, Path], name: str, tmp_path: Path) -> Path:
    out = tmp_path / name
    shutil.copytree(scaffolded[name], out)
    return out


def fake_for(name: str) -> Fake:
    value = -0.25 if name == "karpathy" else 0.25
    return Fake(generated={"objectives": {SCORES[name]: value}, "status": "valid"})


def stale(out: Path, monkeypatch, name: str) -> str:
    """check gives "not ready" at its first step, before any command runs, and names `name` and compile."""
    fake = fake_for("openevolve")
    install(monkeypatch, fake)
    verdict, steps = check(out, local=True)
    assert verdict == "not ready"
    first = steps[0]
    assert first.ok is False and name in first.detail and f"c3-scaffold compile {out}" in first.detail, first.detail
    assert fake.calls == []
    return first.detail


@pytest.mark.parametrize("name", list(SCAFFOLDS))
def test_an_unedited_folder_passes_the_first_step(scaffolded, tmp_path, monkeypatch, name):
    out = copy(scaffolded, name, tmp_path)
    install(monkeypatch, fake_for(name))
    verdict, steps = check(out, local=True)
    assert steps[0].ok is True, steps[0].detail
    assert verdict == "ready, image not pushed", steps


def test_settings_edited_without_compile_are_not_ready(scaffolded, tmp_path, monkeypatch):
    """The reviewer's probe: usd 5 to 50 and another model, no compile; check said "ready, image not pushed"."""
    out = copy(scaffolded, "openevolve", tmp_path)
    e = load(out / "experiment.yaml")
    e.settings["usd"].value, e.settings["model"].value = 50, "anthropic/claude-x"
    save(e, out / "experiment.yaml")
    detail = stale(out, monkeypatch, "swarm.yaml")
    assert "differs" in detail
    assert main(["compile", str(out)]) == 0
    install(monkeypatch, fake_for("openevolve"))
    assert check(out, local=True)[0] == "ready, image not pushed"


def test_a_hand_edit_of_swarm_yaml_is_caught(scaffolded, tmp_path, monkeypatch):
    out = copy(scaffolded, "openevolve", tmp_path)
    text = (out / "swarm.yaml").read_text()
    assert "usd: 5\n" in text
    (out / "swarm.yaml").write_text(text.replace("usd: 5\n", "usd: 500\n"))
    stale(out, monkeypatch, "swarm.yaml")


@pytest.mark.parametrize("framework,name", [
    ("openevolve", "evaluator.yaml"), ("openevolve", "judge/config.json"), ("karpathy", "starter/TASK.md"),
    ("coral", "recent.py"), ("openevolve", "image/Dockerfile"),    # coral's folder has no recent.py: one is added
])
def test_a_hand_edit_of_each_generated_file_is_caught(scaffolded, tmp_path, monkeypatch, framework, name):
    out = copy(scaffolded, framework, tmp_path)
    with open(out / name, "a", encoding="utf-8") as handle:
        handle.write("\n# edited\n")
    stale(out, monkeypatch, name)


def test_a_removed_or_extra_generated_file_is_caught(scaffolded, tmp_path, monkeypatch):
    out = copy(scaffolded, "coral", tmp_path)
    assert not (out / "recent.py").exists()         # one island: no exchange, so no recent.py
    e = load(out / "experiment.yaml")
    e.loop["groups"].value, e.loop["agents"].value = 2, 2
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0 and (out / "recent.py").is_file()
    (out / "recent.py").unlink()
    stale(out, monkeypatch, "recent.py")
    out = copy(scaffolded, "openevolve", tmp_path / "extra")
    (out / "image" / "notes.txt").write_text("x\n")
    stale(out, monkeypatch, "image/notes.txt")


def test_the_image_named_in_evaluator_yaml_is_compared_through_the_whole_file(scaffolded, tmp_path, monkeypatch):
    out = copy(scaffolded, "openevolve", tmp_path)
    image = load(out / "experiment.yaml").problem["image"].value
    text = (out / "evaluator.yaml").read_text()
    (out / "evaluator.yaml").write_text(text.replace(image, "elsewhere/other:1"))
    stale(out, monkeypatch, "evaluator.yaml")
