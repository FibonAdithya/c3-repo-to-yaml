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
