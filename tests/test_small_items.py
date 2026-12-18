"""Small items of the final review: the TASK.md sentence about reverting follows the loop blocks, a hand-set
Karpathy-style run command passes the reader's command rules, the registry note beside the push command, and the
clone skips Git LFS files."""
from pathlib import Path

import pytest

from c3_scaffold import cli
from c3_scaffold.cli import main
from c3_scaffold.model import load, save

FIXTURES = Path(__file__).parent / "fixtures" / "repos"
SCAFFOLDS = {
    "openevolve": [str(FIXTURES / "openevolve"), "--task", "examples/circle_packing", "--config", "config_phase_1.yaml"],
    "karpathy": [str(FIXTURES / "karpathy_autoresearch")],
    "coral": [str(FIXTURES / "coral"), "--task", "examples/circle_packing"],
}
IMAGE_REPO = "c3-scaffold-test"


def scaffold(tmp_path: Path, name: str) -> Path:
    out = tmp_path / name
    assert main([*SCAFFOLDS[name], "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    return out


def header(out: Path) -> str:
    text = (out / "starter" / "TASK.md").read_text(encoding="utf-8")
    return " ".join(text[:text.index("\n---\n")].split())


# --- 11: what the swarm does with a change that is not kept ---------------------------------------------------------

@pytest.mark.parametrize("name,says,never", [
    ("karpathy", "reverts changes that are not kept", "nothing is reverted"),
    ("coral", "nothing is reverted", "reverts changes"),
    ("openevolve", "replaced by a program sampled", "reverts changes"),
])
def test_the_task_header_says_what_happens_to_a_change(tmp_path, name, says, never):
    text = header(scaffold(tmp_path, name))
    assert says in text and never not in text, text
    assert "results.tsv" in text and "git" in text


def test_the_sentence_follows_the_blocks_after_compile(tmp_path):
    out = scaffold(tmp_path, "openevolve")
    e = load(out / "experiment.yaml")
    for block, value in {"start_from": "own_code", "keep": "all", "kept_per": None, "sees": ["scores"],
                         "exchange": "none"}.items():
        e.loop[block].value = value
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    assert "nothing is reverted" in header(out)


# --- 12: a hand-set run command ---------------------------------------------------------------------------------------

def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("command,word", [
    ("uv run train.py > run.log 2>&1", ">"), ("uv run train.py | tee run.log", "|"), ("make train", "make"),
    ("uv run --with x train.py", "options"),
])
def test_compile_refuses_a_hand_set_run_command_the_adapter_cannot_run(tmp_path, capsys, command, word):
    out = scaffold(tmp_path, "karpathy")
    e = load(out / "experiment.yaml")
    e.problem["run_command"].value = command
    save(e, out / "experiment.yaml")
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err.strip()
    assert "problem.run_command" in err and word in err and len(err.splitlines()) == 1, err
    assert snapshot(out) == before


def test_compile_accepts_a_hand_set_run_command_the_adapter_can_run(tmp_path):
    out = scaffold(tmp_path, "karpathy")
    e = load(out / "experiment.yaml")
    e.problem["run_command"].value = "uv run python train.py --steps 3"
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0


# --- 13: where the image may live -----------------------------------------------------------------------------------

def test_the_push_command_carries_the_registry_note(tmp_path):
    out = scaffold(tmp_path, "openevolve")
    text = " ".join((out / "REPORT.md").read_text().split())
    at = text.index("docker push")
    note = text[at:at + 600]
    assert "Docker Hub" in note and "ghcr.io" in note and "not tested" in note, note


# --- 21: the clone skips Git LFS files --------------------------------------------------------------------------------

def test_the_clone_sets_git_lfs_skip_smudge(tmp_path, monkeypatch):
    seen = {}

    def fake(command, seconds, cwd=None, env=None):
        from c3_scaffold.check import Ran
        seen.update(command=command, env=env)
        return Ran(0, "", "")
    monkeypatch.setattr(cli, "run_command", fake)
    cli._clone("https://example.com/owner/repo.git", tmp_path)
    assert seen["env"]["GIT_LFS_SKIP_SMUDGE"] == "1" and seen["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert seen["command"][:4] == ["git", "clone", "--depth", "1"]
