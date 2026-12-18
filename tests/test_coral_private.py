"""CORAL's grader.private: an entry that names nothing makes `private` unresolved, and the report says "copied to
judge/private/" only for an entry of which something was copied."""
from pathlib import Path

from c3_scaffold.cli import main
from c3_scaffold.model import RESCAFFOLD, load
from test_read_coral import BASE, IMAGE_REPO, MNIST, fixture, mnist_copy


def files(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_an_entry_that_names_nothing_withholds_the_workspace(tmp_path):
    """The reviewer's probe: `private: [Answers]` with a folder answers/ and the default workspace `.`."""
    root = tmp_path / "repo"
    task = root / "task"
    (task / "answers").mkdir(parents=True)
    (task / "task.yaml").write_text(BASE + "  private:\n    - Answers\n")
    (task / "program.py").write_text("VALUE = 1\n")
    (task / "answers" / "key.txt").write_text("the answer\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    private = load(out / "experiment.yaml").problem["private"]
    assert private.status == "unresolved"
    assert "'Answers'" in private.why and "names no file or folder" in private.why and RESCAFFOLD in private.why
    assert not [f for f in files(out) if "key.txt" in f], files(out)
    assert files(out / "starter") == ["TASK.md"]
    report = (out / "REPORT.md").read_text()
    assert "copied to judge/private/" not in report
    assert report.splitlines()[0].startswith("Not ready") and RESCAFFOLD in report.splitlines()[0]


def test_the_bare_mnist_fixture_has_no_taskdata_so_private_is_unresolved():
    # The fixture leaves out taskdata/, whose files are binary in the real repo, so its entry names nothing here.
    private = fixture(MNIST).problem["private"]
    assert (private.value, private.status, private.candidates) == (None, "unresolved", ["taskdata"])
    assert "'taskdata'" in private.why and "names no file or folder" in private.why


def test_mnist_with_only_binary_private_files_does_not_claim_they_are_copied(tmp_path):
    root = mnist_copy(tmp_path)
    (root / MNIST / "taskdata" / "answers" / "README.txt").unlink()        # only the binary answer key is left
    out = tmp_path / "out"
    assert main([str(root), "--task", str(MNIST), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    assert not (out / "judge" / "private").exists()
    report = " ".join((out / "REPORT.md").read_text().split())
    assert "is copied to judge/private/" not in report
    assert "judge/private/ holds nothing of taskdata" in report


def test_mnist_with_a_text_private_file_says_it_is_copied(tmp_path):
    root = mnist_copy(tmp_path)
    out = tmp_path / "out"
    assert main([str(root), "--task", str(MNIST), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    assert (out / "judge" / "private" / "taskdata" / "answers" / "README.txt").is_file()
    report = " ".join((out / "REPORT.md").read_text().split())
    assert "grader.private (taskdata) is copied to judge/private/" in report
    assert "holds nothing of taskdata" not in report


# --- Issue 5: a workspace.repo_path outside the repo ---------------------------------------------------------------

def repo_with_seed(tmp_path: Path, repo_path: str) -> tuple[Path, Path]:
    root = tmp_path / "repo"
    task = root / "task"
    (task / "seed").mkdir(parents=True)
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "task.yaml").write_text(BASE + f"workspace:\n  repo_path: {repo_path}\n")
    return root, tmp_path / "out"


def outside_folder(tmp_path: Path) -> Path:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "big_project.py").write_text("PROJECT = 1\n")
    return elsewhere


def test_an_absolute_repo_path_outside_the_repo_is_unresolved(tmp_path):
    """The reviewer's probe: CORAL would use that folder with seed/ on top; we wrote seed/ alone, with status read."""
    elsewhere = outside_folder(tmp_path)
    root, out = repo_with_seed(tmp_path, str(elsewhere))
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    workspace = load(out / "experiment.yaml").problem["workspace"]
    assert workspace.status == "unresolved" and "outside the repo" in workspace.why and RESCAFFOLD in workspace.why
    assert files(out / "starter") == ["TASK.md"]


def test_an_absolute_repo_path_that_does_not_exist_is_unresolved(tmp_path):
    root, out = repo_with_seed(tmp_path, "/no/such/folder")
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    workspace = load(out / "experiment.yaml").problem["workspace"]
    assert workspace.status == "unresolved" and "outside the repo" in workspace.why


def test_a_relative_repo_path_that_leaves_the_repo_is_unresolved(tmp_path):
    outside_folder(tmp_path)
    root, out = repo_with_seed(tmp_path, "../../elsewhere")         # from repo/task: tmp_path/elsewhere
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    workspace = load(out / "experiment.yaml").problem["workspace"]
    assert workspace.status == "unresolved" and "outside the repo" in workspace.why
    assert files(out / "starter") == ["TASK.md"]


def test_a_relative_repo_path_that_exists_nowhere_falls_back_to_seed(tmp_path):
    root, out = repo_with_seed(tmp_path, "./no/such/folder")
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    workspace = load(out / "experiment.yaml").problem["workspace"]
    assert (workspace.value, workspace.status) == (["seed"], "read")
    assert files(out / "starter") == ["TASK.md", "repo/program.py"]
