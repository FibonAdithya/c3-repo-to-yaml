"""REPORT.md: the next steps for a folder that is not ready and for one that is, the image commands, and the known gaps
that each framework's report states."""
import re
from pathlib import Path

from c3_scaffold.cli import main

FIXTURES = Path(__file__).parent / "fixtures" / "repos"
KARPATHY = FIXTURES / "karpathy_autoresearch"
OE = FIXTURES / "openevolve"
CP_ARGS = [str(OE), "--task", "examples/circle_packing", "--config", "config_phase_1.yaml"]
IMAGE_REPO = "c3-scaffold-test"


def next_steps(out: Path) -> str:
    text = (out / "REPORT.md").read_text(encoding="utf-8")
    return text[text.index("## Next steps"):]


def numbered(steps: str) -> list[str]:
    """The items of a numbered list, each with the lines below it."""
    return [m.strip() for m in re.split(r"^\d+\. ", steps, flags=re.M)[1:]]


def test_a_folder_that_is_not_ready_gets_no_command_that_starts_a_run(tmp_path):
    out = tmp_path / "out"
    assert main([str(KARPATHY), "-o", str(out)]) == 3          # no --image-repo: the image is unresolved
    steps = next_steps(out)
    assert "c3 swarm start" not in steps and "Start the run" not in steps
    assert "OPENROUTER_API_KEY" not in steps and "docker build" not in steps
    assert f"c3-scaffold compile {out}" in steps and "To settle" in steps


def test_a_settled_folder_is_checked_before_the_run_starts(tmp_path):
    out = tmp_path / "out"
    assert main([*CP_ARGS, "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    steps = next_steps(out)
    order = [steps.index(text) for text in ("docker build -t", "docker push", "--dry-run", f"c3-scaffold check {out}",
                                            "c3 secret set OPENROUTER_API_KEY", "c3 swarm start swarm.yaml\n")]
    assert order == sorted(order), steps
    items = numbered(steps)
    [dry] = [i for i in items if "--dry-run" in i]
    assert "weaker" in dry and "c3-scaffold check" in dry
    [start] = [i for i in items if "c3 swarm start swarm.yaml\n" in i + "\n" and "--dry-run" not in i]
    assert "verdict" in start and "ready" in start


# --- Issue 8: an image the user named is used as given -------------------------------------------------------------

def test_a_named_image_gets_no_build_or_push_command(tmp_path):
    """The reviewer's probe: --image on circle_packing printed `docker build -t ghcr.io/me/mine:1` and a push."""
    out = tmp_path / "out"
    assert main([*CP_ARGS, "-o", str(out), "--image", "ghcr.io/me/mine:1"]) == 0
    steps = next_steps(out)
    assert "docker build" not in steps and "docker push" not in steps
    [named] = [i for i in numbered(steps) if "ghcr.io/me/mine:1" in i]
    assert "as given" in named and "scipy" in named


def test_check_local_says_image_not_pushed_only_for_an_image_of_our_own(tmp_path, monkeypatch):
    from c3_scaffold.check import check
    from test_check import Fake, install
    named = tmp_path / "named"
    assert main([*CP_ARGS, "-o", str(named), "--image", "ghcr.io/me/mine:1"]) == 0
    install(monkeypatch, Fake())
    assert check(named, local=True)[0] == "ready"
    plain = tmp_path / "plain"
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "evaluator.py").write_text("import math\ndef evaluate(program_path):\n    return {'combined_score': 0.25}\n")
    (repo / "initial_program.py").write_text("x = 1\n")
    (repo / "config.yaml").write_text("max_iterations: 10\nprompt:\n  system_message: Go.\n")
    assert main([str(repo), "-o", str(plain)]) == 0
    install(monkeypatch, Fake())
    assert check(plain, local=True)[0] == "ready"            # python:3.12, which is not ours to push
    built = tmp_path / "built"
    assert main([*CP_ARGS, "-o", str(built), "--image-repo", IMAGE_REPO]) == 0
    install(monkeypatch, Fake())
    assert check(built, local=True)[0] == "ready, image not pushed"


# --- Issue 10: the known gaps each framework's report states -------------------------------------------------------

STAGES = ("def evaluate(program_path):\n    return {'combined_score': 1.0}\n\n"
          "def evaluate_stage1(program_path):\n    return {'combined_score': 0.5}\n")
PLAIN = "def evaluate(program_path):\n    return {'combined_score': 1.0}\n"


def gaps(out: Path) -> str:
    text = (out / "REPORT.md").read_text(encoding="utf-8")
    return " ".join(text[text.index("## Known gaps"):text.index("## Next steps")].split())


def openevolve_task(tmp_path: Path, evaluator: str, config: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    (repo / "evaluator.py").write_text(evaluator)
    (repo / "initial_program.py").write_text("x = 1\n")
    (repo / "config.yaml").write_text("max_iterations: 10\nprompt:\n  system_message: Go.\n" + config)
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 0
    return out


def test_cascade_evaluation_is_named_when_openevolve_would_use_the_stages(tmp_path):
    for case, (evaluator, config, named) in {
            "default": (STAGES, "", True), "true": (STAGES, "evaluator:\n  cascade_evaluation: true\n", True),
            "false": (STAGES, "evaluator:\n  cascade_evaluation: false\n", False), "no stages": (PLAIN, "", False),
            "no stages but true": (PLAIN, "evaluator:\n  cascade_evaluation: true\n", False),
            "no stages and false": (PLAIN, "evaluator:\n  cascade_evaluation: false\n", False)}.items():
        text = gaps(openevolve_task(tmp_path / case.replace(" ", "_"), evaluator, config))
        assert ("evaluate_stage1" in text and "cascade_evaluation" in text) is named, (case, text)


def test_circle_packing_report_names_the_cascade_and_the_same_process_gap(tmp_path):
    out = tmp_path / "out"
    assert main([*CP_ARGS, "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    text = gaps(out)
    assert "evaluate_stage1" in text and "evaluate()" in text
    assert "imports the submitted program" in text and "write the result" in text


def test_coral_report_says_both_runs_use_our_reading_of_task_yaml(tmp_path):
    out = tmp_path / "out"
    assert main([str(FIXTURES / "coral"), "--task", "examples/circle_packing", "-o", str(out),
                 "--image-repo", IMAGE_REPO]) == 0
    text = gaps(out)
    assert "our reading of task.yaml" in text and "both" in text
