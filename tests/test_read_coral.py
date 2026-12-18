"""The CORAL reader, its swarm folder and its Dockerfile, on CORAL's own examples (tests/fixtures/repos/coral, copied
from the pinned commit) and on small made-up task.yaml files in tmp_path."""
import re
import shlex
import shutil
from pathlib import Path

import pytest
import yaml

from c3_scaffold.cli import main
from c3_scaffold.deps import CORAL_GIT, dockerfile
from c3_scaffold.model import HEADER, load
from c3_scaffold.readers import Candidate
from c3_scaffold.readers.coral import read_coral
from c3_scaffold.yamlio import load_all
from helpers import dangling

ROOT = Path(__file__).parent / "fixtures" / "repos" / "coral"
CP = Path("examples/circle_packing")
MNIST = Path("examples/mnist")
IMAGE_REPO = "c3-scaffold-test"
BASE = ("task:\n  name: demo\n  description: Do it.\n"
        "grader:\n  entrypoint: demo_grader.grader:Grader\n")


def fixture(task: Path):
    return read_coral(ROOT, Candidate("coral", task, [Path("task.yaml")]), None)


def make_task(tmp_path: Path, text: str, files: dict[str, str | bytes] | None = None):
    """A repo in tmp_path/repo with the task in `task/`, a seed program, and `files` (paths from the task folder)."""
    root = tmp_path / "repo"
    task = root / "task"
    task.mkdir(parents=True)
    (task / "task.yaml").write_text(text, encoding="utf-8")
    for name, data in {"seed/program.py": "VALUE = 1\n", **(files or {})}.items():
        (task / name).parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            (task / name).write_bytes(data)
        else:
            (task / name).write_text(data, encoding="utf-8")
    return root, read_coral(root, Candidate("coral", Path("task"), [Path("task.yaml")]), None)


def dropped_names(e) -> list[str]:
    return [d["name"] for d in e.dropped]


# --- CORAL's examples -----------------------------------------------------------------------------------------------

def test_mnist():
    e = fixture(MNIST)
    assert (e.loop["agents"].value, e.loop["agents"].status) == (4, "read")
    assert e.loop["agents"].source == "examples/mnist/task.yaml:47"
    assert (e.problem["timeout_seconds"].value, e.problem["timeout_seconds"].status) == (300, "read")
    assert (e.problem["direction"].value, e.problem["direction"].status) == ("higher", "read")
    # The fixture has no taskdata/ (its files are binary in the real repo), so the entry names nothing here and
    # private is unresolved; test_coral_private.py covers it.
    assert (e.problem["private"].status, e.problem["private"].candidates) == ("unresolved", ["taskdata"])
    assert {"agents.model", "agents.runtime", "run.session", "workspace.results_dir"} <= set(dropped_names(e))
    # ./mnist/repo exists nowhere, so the workspace is seed/ alone
    workspace = e.problem["workspace"]
    assert workspace.value == ["seed"] and workspace.status == "read"
    assert "./mnist/repo" in workspace.why and "seed/" in workspace.why
    assert (e.problem["editable"].value, e.problem["submit"].value) == (["repo"], "repo")
    assert e.problem["evaluator"].value == "mnist_grader.grader:Grader"
    assert (e.problem["metric"].value, e.problem["metric"].status) == ("score", "default")
    assert e.problem["dependencies"].value == ["numpy", "scikit-learn"]
    assert (e.problem["grader_package"].value, e.problem["grader_package"].status) == ("grader", "read")
    assert e.problem["grader_args"].value == {"program_file": "solution.py", "train_file": "data/train.npz",
                                               "test_file": "data/test.npz"}


def test_circle_packing_uses_the_preset_rule():
    e = fixture(CP)
    package = e.problem["grader_package"]
    assert (package.value, package.status) == ("grader", "inferred")
    assert "docker-opencode" in package.why
    deps = e.problem["dependencies"]
    assert deps.value == ["numpy", "scipy"] and deps.status == "inferred"
    assert "coral" not in deps.value
    # ./examples/circle_packing/seed does not exist below the task folder; it resolves from the repo root
    workspace = e.problem["workspace"]
    assert workspace.value == ["seed"] and workspace.status == "read"
    assert workspace.source == "examples/circle_packing/task.yaml:50"
    assert workspace.why.startswith("workspace.repo_path ./examples/circle_packing/seed is the folder "
                                    "examples/circle_packing/seed, found from the repo root")
    # missing keys take CORAL's defaults, and their why names the preset that may set them
    agents = e.loop["agents"]
    assert (agents.value, agents.status) == (1, "default")
    assert "CORAL's default" in agents.why and "docker-opencode" in agents.why
    assert (e.problem["timeout_seconds"].value, e.problem["timeout_seconds"].status) == (600, "read")
    assert "preset" in dropped_names(e)


# --- Loop and settings ----------------------------------------------------------------------------------------------

def test_islands_and_heartbeat_are_read(tmp_path):
    text = BASE + ("islands:\n  count: 3\n  migration:\n    every: 60\n    rank_window: 15\n    max_per_cycle: 1\n"
                   "agents:\n  heartbeat:\n    - name: pivot\n      every: 5\n      trigger: plateau\n"
                   "    - name: consolidate\n      every: 12\n      global: true\n")
    _, e = make_task(tmp_path, text)
    assert (e.loop["groups"].value, e.loop["groups"].status) == (3, "read")
    agents = e.loop["agents"]
    assert (agents.value, agents.status) == (3, "inferred")
    assert "1" in agents.why and "3" in agents.why
    for key, value in (("every", 60), ("window", 15), ("movers", 1), ("pivot_after", 5), ("tidy_every", 12)):
        assert (e.settings[key].value, e.settings[key].status) == (value, "read"), key
    # CORAL adds each default action that the list does not name (coral/config.py, _preprocess), so reflect stays
    after = e.loop["after_score"]
    assert after.value == ["reflect", "pivot", "tidy"] and after.status == "read"
    assert "reflect" in after.why and "adds" in after.why


def test_no_heartbeat_key_gives_corals_three_actions(tmp_path):
    _, e = make_task(tmp_path, BASE)
    after = e.loop["after_score"]
    assert (after.value, after.status) == (["reflect", "pivot", "tidy"], "default")
    assert (e.settings["pivot_after"].value, e.settings["pivot_after"].status) == (5, "default")
    assert (e.settings["tidy_every"].value, e.settings["tidy_every"].status) == (10, "default")
    assert (e.settings["every"].value, e.settings["window"].value, e.settings["movers"].value) == (50, 20, 2)
    assert "agents.heartbeat.lint_wiki" in dropped_names(e)


def test_reflect_at_another_interval_is_dropped(tmp_path):
    text = BASE + "agents:\n  heartbeat:\n    - name: reflect\n      every: 3\n"
    _, e = make_task(tmp_path, text)
    assert "reflect" in e.loop["after_score"].value
    assert any(d["name"] == "agents.heartbeat.reflect.every" and d["value"] == 3 for d in e.dropped), e.dropped


def test_heartbeat_that_is_not_a_list_is_unresolved(tmp_path):
    _, e = make_task(tmp_path, BASE + "agents:\n  heartbeat: often\n")
    assert e.loop["after_score"].status == "unresolved"
    assert e.settings["pivot_after"].status == "unresolved" and e.settings["tidy_every"].status == "unresolved"


def test_assignments_sum_their_counts(tmp_path):
    text = BASE + ("agents:\n  count: 9\n  assignments:\n    - runtime: codex\n      count: 2\n"
                   "    - runtime: claude_code\n")
    _, e = make_task(tmp_path, text)
    assert (e.loop["agents"].value, e.loop["agents"].status) == (3, "read")


def test_empty_assignments_keep_the_count(tmp_path):
    _, e = make_task(tmp_path, BASE + "agents:\n  count: 2\n  assignments: []\n")
    assert (e.loop["agents"].value, e.loop["agents"].status) == (2, "read")


def test_missing_timeout_is_300_and_zero_is_1500(tmp_path):
    _, e = make_task(tmp_path / "a", BASE)
    assert (e.problem["timeout_seconds"].value, e.problem["timeout_seconds"].status) == (300, "default")
    _, e = make_task(tmp_path / "b", BASE + "  timeout: 0\n")
    timeout = e.problem["timeout_seconds"]
    assert (timeout.value, timeout.status) == (1500, "default")
    assert "no limit" in timeout.why
    _, e = make_task(tmp_path / "c", BASE + "  timeout: 450\n")
    assert (e.problem["timeout_seconds"].value, e.problem["timeout_seconds"].status) == (450, "read")


def test_stop_after_max_real_attempts(tmp_path):
    _, e = make_task(tmp_path / "a", BASE + "run:\n  stop:\n    max_real_attempts: 40\n")
    assert (e.loop["stop_after"].value, e.loop["stop_after"].status) == (40, "read")
    _, e = make_task(tmp_path / "b", BASE)
    assert (e.loop["stop_after"].value, e.loop["stop_after"].status) == (None, "default")


def test_minimize_is_lower(tmp_path):
    _, e = make_task(tmp_path / "a", BASE + "  direction: minimize\n")
    assert (e.problem["direction"].value, e.problem["direction"].status) == ("lower", "read")
    _, e = make_task(tmp_path / "b", BASE)
    assert (e.problem["direction"].value, e.problem["direction"].status) == ("higher", "default")
    _, e = make_task(tmp_path / "c", BASE + "  direction: sideways\n")
    assert e.problem["direction"].status == "unresolved"


def test_instructions_are_description_then_tips(tmp_path):
    _, e = make_task(tmp_path / "a", "task:\n  name: demo\n  description: |\n    Do it.\n  tips: |\n    Fast.\n"
                                      "grader:\n  entrypoint: g:G\n")
    assert e.problem["instructions"].value == "Do it.\n\nFast.\n"
    _, e = make_task(tmp_path / "b", BASE)
    assert e.problem["instructions"].value == "Do it."


# --- Dependencies ---------------------------------------------------------------------------------------------------

def test_unknown_setup_command_is_unresolved(tmp_path):
    text = BASE + "  direction: minimize\nworkspace:\n  setup:\n    - \"apt-get install -y foo\"\n"
    _, e = make_task(tmp_path, text)
    deps = e.problem["dependencies"]
    assert deps.status == "unresolved" and "apt-get install -y foo" in deps.why
    assert e.problem["direction"].status == "read"          # the other fields are still read


def test_setup_lines_and_the_grader_package(tmp_path):
    text = BASE + ("  setup:\n    - \"uv pip install -e ./grader\"\n"
                   "workspace:\n  setup:\n    - \"pip install numpy 'scipy>=1.10'\"\n")
    pyproject = '[project]\nname = "g"\nversion = "0"\ndependencies = ["coral", "pandas"]\n'
    _, e = make_task(tmp_path, text, {"grader/pyproject.toml": pyproject})
    assert e.problem["dependencies"].value == ["numpy", "scipy>=1.10", "pandas"]
    assert e.problem["dependencies"].status == "read"
    assert (e.problem["grader_package"].value, e.problem["grader_package"].status) == ("grader", "read")


def test_coral_is_installed_from_git_only(tmp_path):
    text = dockerfile(["numpy", "scipy"], coral=True, files=["grader"])
    out = tmp_path / "out"
    assert main([str(ROOT), "--task", str(CP), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    written = (out / "image" / "Dockerfile").read_text()
    for name, content in (("dockerfile()", text), ("image/Dockerfile", written)):
        installs = [shlex.split(line[4:]) for line in content.splitlines()
                    if line.startswith("RUN ") and "pip install" in line]
        assert installs, name
        for words in installs:
            for word in words:
                assert not re.match(r"coral\b", word, re.IGNORECASE), (name, word)
        assert any(words[-1] == CORAL_GIT for words in installs), name
        assert "--no-deps" in content, name
    assert CORAL_GIT == "git+https://github.com/Human-Agent-Society/CORAL@0123dfb939b35228cf2c1fde224cd0561e727408"
    assert (out / "image" / "grader" / "pyproject.toml").is_file()


# --- The swarm folder -----------------------------------------------------------------------------------------------

def test_circle_packing_folder(tmp_path):
    out = tmp_path / "out"
    assert main([str(ROOT), "--task", str(CP), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    assert (out / "starter" / "repo" / "initial_program.py").is_file()
    assert (out / "judge" / "original" / "repo" / "initial_program.py").is_file()
    assert (out / "judge" / "original" / "grader" / "pyproject.toml").is_file()
    task = yaml.safe_load((ROOT / CP / "task.yaml").read_text())["task"]
    text = (out / "starter" / "TASK.md").read_text()
    assert text.endswith(task["description"] + "\n" + task["tips"])
    header = text[:-len(task["description"] + "\n" + task["tips"])]
    assert 'swarm submit repo "' in header and "`repo/`" in header
    docs = load_all((out / "swarm.yaml").read_text())
    assert dangling(docs + load_all((out / "evaluator.yaml").read_text())) == []
    rules = [d["metadata"]["name"] for d in docs if d["kind"] == "Rule"]
    assert "move-to-weakest-group" not in rules and "tidy-notes" in rules


def test_one_island_drops_the_exchange_and_says_so(tmp_path):
    out = tmp_path / "out"
    assert main([str(ROOT), "--task", str(CP), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    e = load(out / "experiment.yaml")
    assert (e.loop["groups"].value, e.loop["exchange"].value) == (1, "move_agents_to_weakest")
    assert "exchange move_agents_to_weakest is dropped" in (out / "REPORT.md").read_text()
    assert not (out / "recent.py").exists()


def mnist_copy(tmp_path: Path) -> Path:
    root = tmp_path / "coral"
    shutil.copytree(ROOT / MNIST, root / MNIST)
    for name in ("seed/data/train.npz", "seed/data/test.npz", "taskdata/answers/test_labels.npz"):
        (root / MNIST / name).parent.mkdir(parents=True, exist_ok=True)
        (root / MNIST / name).write_bytes(b"PK\x03\x04\x00\x00binary")
    (root / MNIST / "taskdata" / "answers" / "README.txt").write_text("the answer key\n")
    return root


def test_mnist_folder_leaves_binaries_out_and_keeps_taskdata_private(tmp_path):
    root = mnist_copy(tmp_path)
    out = tmp_path / "out"
    assert main([str(root), "--task", str(MNIST), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    data = load(out / "experiment.yaml").problem["data"]
    assert data.status == "unresolved" and set(data.candidates) == {
        f"examples/mnist/{name}" for name in ("seed/data/train.npz", "seed/data/test.npz",
                                              "taskdata/answers/test_labels.npz")}
    files = [p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()]
    assert not [f for f in files if f.endswith(".npz")]
    assert not [f for f in files if f.startswith("starter/") and "taskdata" in f]
    assert not [f for f in files if f.startswith("starter/") and "README.txt" in f]
    assert "judge/private/taskdata/answers/README.txt" in files
    assert (out / "starter" / "repo" / "solution.py").is_file()
    report = (out / "REPORT.md").read_text()
    for name in ("seed/data/train.npz", "seed/data/test.npz", "taskdata/answers/test_labels.npz"):
        assert f"examples/mnist/{name}" in report, name
    assert "may not run without them" in report
    assert "not fully hidden" in report


def test_private_files_are_not_in_the_starter(tmp_path):
    # No seed/ and repo_path ".": the workspace is the task folder itself, which holds the private files
    text = BASE + "  private:\n    - answers\n    - key.txt\n"
    root = tmp_path / "repo"
    (root / "task" / "answers").mkdir(parents=True)
    (root / "task" / "task.yaml").write_text(text)
    (root / "task" / "program.py").write_text("VALUE = 1\n")
    (root / "task" / "answers" / "labels.txt").write_text("1 2 3\n")
    (root / "task" / "key.txt").write_text("secret answer\n")
    out = tmp_path / "out"
    main([str(root), "-o", str(out)])
    starter = [p.relative_to(out / "starter").as_posix() for p in (out / "starter").rglob("*") if p.is_file()]
    assert "repo/program.py" in starter
    assert not [f for f in starter if "answers" in f or "key.txt" in f], starter
    assert (out / "judge" / "private" / "answers" / "labels.txt").read_text() == "1 2 3\n"
    assert (out / "judge" / "private" / "key.txt").read_text() == "secret answer\n"
    assert not [p for p in (out / "judge" / "original").rglob("*") if "answers" in p.parts or p.name == "key.txt"]
    assert "not fully hidden" in (out / "REPORT.md").read_text()


def test_workspace_outside_the_task_folder(tmp_path):
    root = tmp_path / "repo"
    (root / "code").mkdir(parents=True)
    (root / "code" / "main.py").write_text("VALUE = 1\n")
    (root / "tasks" / "t").mkdir(parents=True)
    (root / "tasks" / "t" / "task.yaml").write_text(BASE + "workspace:\n  repo_path: ./code\n")
    out = tmp_path / "out"
    main([str(root), "-o", str(out)])
    assert (out / "starter" / "repo" / "main.py").read_text() == "VALUE = 1\n"
    assert load(out / "experiment.yaml").problem["workspace"].value == ["../../code"]


def test_no_workspace_is_unresolved(tmp_path):
    root = tmp_path / "repo"
    (root / "task").mkdir(parents=True)
    (root / "task" / "task.yaml").write_text(BASE + "workspace:\n  repo_path: ./nowhere\n")
    e = read_coral(root, Candidate("coral", Path("task"), [Path("task.yaml")]), None)
    assert e.problem["editable"].status == "unresolved" and "./nowhere" in e.problem["editable"].why


def test_broken_yaml_gives_unresolved_fields_and_no_crash(tmp_path):
    for name, data in (("broken", b"task: [unclosed\n  grader: {\n"), ("latin1", b"task:\n  name: caf\xe9\n")):
        root = tmp_path / name
        (root / "task").mkdir(parents=True)
        (root / "task" / "task.yaml").write_bytes(data)
        e = read_coral(root, Candidate("coral", Path("task"), [Path("task.yaml")]), None)
        for key in ("evaluator", "direction", "timeout_seconds", "instructions", "dependencies", "editable"):
            assert e.problem[key].status == "unresolved", (name, key)
        assert e.loop["agents"].status == "unresolved", name


def test_reading_never_imports_or_runs_repo_code(tmp_path):
    marker = tmp_path / "marker"
    code = f"open({str(marker)!r}, 'w').write('ran')\n"
    text = BASE.replace("demo_grader.grader:Grader", "pkg.grader:Grader") + \
        "  setup:\n    - \"uv pip install -e ./grader\"\n"
    root, _ = make_task(tmp_path, text, {
        "grader/pyproject.toml": '[project]\nname = "pkg"\nversion = "0"\ndependencies = []\n',
        "grader/src/pkg/__init__.py": code, "grader/src/pkg/grader.py": code, "seed/program.py": code,
        "setup.py": code, "conftest.py": code})
    out = tmp_path / "out"
    main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO])
    main(["compile", str(out)])
    assert not marker.exists()


def test_grader_package_without_dependencies_or_pyproject(tmp_path):
    text = BASE + "  setup:\n    - \"uv pip install -e ./grader\"\n"
    _, e = make_task(tmp_path / "a", text, {"grader/pyproject.toml": '[project]\nname = "g"\nversion = "0"\n'})
    assert (e.problem["dependencies"].value, e.problem["dependencies"].status) == ([], "read")
    _, e = make_task(tmp_path / "b", text)
    assert e.problem["dependencies"].status == "unresolved" and "does not exist" in e.problem["dependencies"].why


# --- Task data that c3 cannot upload --------------------------------------------------------------------------------

def data_task(tmp_path: Path, binary: bool) -> Path:
    """A CORAL task with a file in seed/ and one in a private folder, binary or text."""
    root = tmp_path / "repo"
    task = root / "task"
    (task / "seed" / "data").mkdir(parents=True)
    (task / "answers").mkdir()
    # repo_path is seed/, so the workspace does not hold answers/ and only the private rule finds labels.npz
    (task / "task.yaml").write_text(BASE + "  private:\n    - answers\nworkspace:\n  repo_path: ./seed\n")
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    if binary:
        (task / "seed" / "data" / "train.npz").write_bytes(b"PK\x03\x04\x00\x00binary")
        (task / "answers" / "labels.npz").write_bytes(b"PK\x03\x04\x00\x00labels")
    else:
        (task / "seed" / "data" / "train.csv").write_text("1,2\n")
        (task / "answers" / "labels.csv").write_text("3\n")
    return root


def test_task_data_that_c3_cannot_upload_is_unresolved(tmp_path):
    root = data_task(tmp_path, binary=True)
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    e = load(out / "experiment.yaml")
    assert e.problem["workspace"].value == ["seed"]
    data = e.problem["data"]
    assert data.status == "unresolved"
    assert {"task/seed/data/train.npz", "task/answers/labels.npz"} <= set(data.candidates)
    assert "text files only" in data.why and "image/Dockerfile" in data.why and "problem.data" in data.why
    assert (out / "REPORT.md").read_text().startswith("Not ready")
    assert not [p for p in out.rglob("*") if p.suffix == ".npz"]


def test_text_task_data_has_no_data_field(tmp_path):
    root = data_task(tmp_path, binary=False)
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    assert "data" not in load(out / "experiment.yaml").problem


def test_setting_data_by_hand_settles_the_folder(tmp_path):
    root = data_task(tmp_path, binary=True)
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    doc = yaml.safe_load((out / "experiment.yaml").read_text())
    doc["problem"]["data"] = {"value": "in the image", "status": "read"}
    (out / "experiment.yaml").write_text(HEADER + yaml.safe_dump(doc, sort_keys=False))
    assert main(["compile", str(out)]) == 0
    assert not (out / "REPORT.md").read_text().startswith("Not ready")


def test_many_left_out_files_list_twenty_and_a_count(tmp_path):
    root = data_task(tmp_path, binary=True)
    for i in range(25):
        (root / "task" / "seed" / "data" / f"part{i:02}.bin").write_bytes(b"\x00\x01")
    e = read_coral(root, Candidate("coral", Path("task"), [Path("task.yaml")]), None)
    candidates = e.problem["data"].candidates
    assert len(candidates) == 21 and candidates[-1] == "and 7 more"


def test_circle_packing_has_no_data_field():
    assert "data" not in fixture(CP).problem


def test_folders_and_compiled_python_that_c3_always_drops_are_not_task_data(tmp_path):
    root = data_task(tmp_path, binary=False)
    (root / "task" / "seed" / "__pycache__").mkdir()
    (root / "task" / "seed" / "__pycache__" / "program.cpython-312.pyc").write_bytes(b"\x00\x01")
    (root / "task" / "seed" / "old.pyc").write_bytes(b"\x00\x01")
    e = read_coral(root, Candidate("coral", Path("task"), [Path("task.yaml")]), None)
    assert "data" not in e.problem


def test_mnist_fixture_has_no_binary_data_and_no_data_field():
    assert not list((ROOT / MNIST).rglob("*.npz"))
    assert "data" not in fixture(MNIST).problem


# --- Fix round 1: private files are compared from the repo root -----------------------------------------------------

def under(out: Path, where: str) -> list[str]:
    base = out / where
    return [p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()] if base.is_dir() else []


PRIVATE_CASES = {
    # name: (task folder, repo_path, private entries, private files relative to the task folder, files that stay)
    "one level up": ("proj/coral_task", "..", ["answers"], ["answers/key.txt"], ["main.py"]),
    "two levels up": ("proj/a/b/coral_task", "../..", ["answers"], ["answers/key.txt"], ["main.py"]),
    "repo root above a sub-folder": ("tasks/t", "../..", ["answers"], ["answers/key.txt"], ["main.py"]),
    "a single private file": ("proj/coral_task", "..", ["key.txt"], ["key.txt"], ["main.py"]),
    "a name that prefixes another": ("proj/coral_task", "..", ["answers"], ["answers/key.txt"],
                                     ["coral_task/answers_public/open.txt"]),
}


@pytest.mark.parametrize("case", list(PRIVATE_CASES))
def test_private_files_never_reach_the_starter_from_a_workspace_above(tmp_path, case):
    task_folder, repo_path, private, secret, kept = PRIVATE_CASES[case]
    root = tmp_path / "repo"
    task = root / task_folder
    task.mkdir(parents=True)
    (task / repo_path / "main.py").write_text("VALUE = 1\n")      # in the workspace folder
    (task / "task.yaml").write_text(BASE + "  private:\n" + "".join(f"    - {p}\n" for p in private)
                                    + f"workspace:\n  repo_path: {repo_path}\n")
    (task / "answers_public").mkdir()
    (task / "answers_public" / "open.txt").write_text("public\n")
    for name in secret:
        (task / name).parent.mkdir(parents=True, exist_ok=True)
        (task / name).write_text("the answer\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    for where in ("starter", "judge/original"):
        files = under(out, where)
        assert not [f for f in files if (out / where / f).read_text() == "the answer\n"], (where, files)
    for name in secret:
        assert (out / "judge" / "private" / name).read_text() == "the answer\n"
    starter = under(out, "starter/repo")
    for name in kept:
        assert any(f.endswith(name) for f in starter), (name, starter)


def test_the_layout_refuses_a_private_file_that_reaches_the_starter():
    from c3_scaffold.frameworks import coral as coral_framework
    from c3_scaffold.model import ExperimentError
    from c3_scaffold.model import Field
    e = fixture(MNIST)
    e.problem["workspace"].value = ["."]
    e.problem["private"] = Field(["taskdata"], "read")      # the bare fixture has no taskdata/, so it is set here
    with pytest.raises(ExperimentError, match="taskdata/answers.txt"):
        coral_framework._check_starter(e, {"repo/taskdata/answers.txt": "taskdata/answers.txt"})


# --- Fix round 1: an unresolved private list withholds the workspace ------------------------------------------------

@pytest.mark.parametrize("private", ["\n    - answers\n    - /etc/hostname\n", " answers\n"])
def test_unresolved_private_withholds_the_workspace(tmp_path, private):
    root = tmp_path / "repo"
    task = root / "task"
    (task / "seed").mkdir(parents=True)
    (task / "answers").mkdir()
    (task / "answers" / "key.txt").write_text("the answer\n")
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "task.yaml").write_text(BASE + "  private:" + private)
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    assert under(out, "starter/repo") == [] and under(out, "judge/original") == [] and under(out, "judge/private") == []
    why = load(out / "experiment.yaml").problem["private"].why
    for text in ("task.yaml", "inside the task folder", "--force", "compile"):
        assert text in why, (text, why)
    report = (out / "REPORT.md").read_text()
    assert report.startswith("Not ready") and "--force" in report.split("## Read")[0]


def test_hand_settled_private_is_refused_by_compile(tmp_path, capsys):
    root = tmp_path / "repo"
    task = root / "task"
    (task / "seed").mkdir(parents=True)
    (task / "answers").mkdir()
    (task / "answers" / "key.txt").write_text("the answer\n")
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "task.yaml").write_text(BASE + "  private: answers\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    doc = yaml.safe_load((out / "experiment.yaml").read_text())
    doc["problem"]["private"] = {"value": ["answers"], "status": "read"}
    (out / "experiment.yaml").write_text(HEADER + yaml.safe_dump(doc, sort_keys=False))
    before = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err
    assert "judge/private/" in err and "run c3-scaffold on the repo again" in err
    assert {p: p.read_bytes() for p in out.rglob("*") if p.is_file()} == before


def test_data_checks_private_entries_while_private_is_unresolved(tmp_path):
    root = tmp_path / "repo"
    task = root / "task"
    (task / "seed").mkdir(parents=True)
    (task / "answers").mkdir()
    (task / "answers" / "key.npz").write_bytes(b"\x00binary")
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "task.yaml").write_text(BASE + "  private:\n    - answers\n    - /etc/hostname\n"
                                    "workspace:\n  repo_path: ./seed\n")
    e = read_coral(root, Candidate("coral", Path("task"), [Path("task.yaml")]), None)
    assert e.problem["private"].status == "unresolved"
    assert e.problem["data"].candidates == ["task/answers/key.npz"]


# --- Fix round 1: islands.migration.enabled -------------------------------------------------------------------------

@pytest.mark.parametrize("text,exchange,status", [
    ("    enabled: false\n", "none", "read"),
    ("    enabled: true\n", "move_agents_to_weakest", "read"),
    ("    every: 30\n", "move_agents_to_weakest", "default"),
    ("    enabled: maybe\n", None, "unresolved"),
])
def test_migration_enabled_sets_the_exchange(tmp_path, text, exchange, status):
    from c3_scaffold.blocks import conflicts
    _, e = make_task(tmp_path, BASE + "islands:\n  count: 3\n  migration:\n" + text)
    f = e.loop["exchange"]
    assert (f.value, f.status) == (exchange, status)
    if status == "read":
        assert f.source.endswith("task.yaml:9")
        assert "islands.migration.enabled" not in dropped_names(e)
    if status != "unresolved":
        assert conflicts({k: v.value for k, v in e.loop.items()}) == []
        assert (e.settings["every"].value, e.settings["window"].value) == (30 if "every" in text else 50, 20)


# --- Fix round 1: one private warning, naming the right folder ------------------------------------------------------

def test_coral_report_has_one_private_warning_naming_judge_private(tmp_path):
    root = mnist_copy(tmp_path)
    out = tmp_path / "out"
    main([str(root), "--task", str(MNIST), "-o", str(out), "--image-repo", IMAGE_REPO])
    report = (out / "REPORT.md").read_text()
    warnings = [line for line in report.splitlines() if "not fully hidden" in line]
    assert len(warnings) == 1 and "judge/private/" in warnings[0] and "judge/original/" not in warnings[0], warnings


# --- Fix round 2: compile refuses a folder whose starter holds a private file --------------------------------------

def addpriv(tmp_path: Path, binary: bool) -> Path:
    """The reviewer's probe: workspace is the task folder (with seed/), private answers/, and a folder hidden/ with a
    text file and, when `binary`, a binary one. Scaffolded; returns the output folder."""
    root = tmp_path / "repo"
    task = root / "t"
    for name in ("seed", "answers", "hidden"):
        (task / name).mkdir(parents=True)
    (task / "task.yaml").write_text(BASE + "  private:\n    - answers\nworkspace:\n  repo_path: .\n")
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "answers" / "key.txt").write_text("the answer\n")
    (task / "hidden" / "h.txt").write_text("a secret\n")
    if binary:
        (task / "hidden" / "blob.npz").write_bytes(b"\x00binary")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == (3 if binary else 0)
    return out


def edit_problem(out: Path, **fields) -> None:
    doc = yaml.safe_load((out / "experiment.yaml").read_text())
    for name, change in fields.items():
        doc["problem"][name] = change(doc["problem"].get(name))
    (out / "experiment.yaml").write_text(HEADER + yaml.safe_dump(doc, sort_keys=False))


def snapshot(out: Path) -> dict:
    return {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}


@pytest.mark.parametrize("binary", [True, False])
def test_compile_refuses_a_private_entry_whose_files_are_in_the_starter(tmp_path, capsys, binary):
    out = addpriv(tmp_path, binary)
    changes = {"private": lambda f: {**f, "value": f["value"] + ["hidden"]}}
    if binary:
        changes["data"] = lambda f: {"value": "in the image", "status": "read"}
    edit_problem(out, **changes)
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err
    assert "repo/hidden/h.txt" in err and "--force" in err, err
    assert snapshot(out) == before


def test_hand_settled_private_keeping_old_candidates_gets_the_private_message(tmp_path, capsys):
    root = tmp_path / "repo"
    task = root / "task"
    (task / "seed").mkdir(parents=True)
    (task / "answers").mkdir()
    (task / "answers" / "key.txt").write_text("the answer\n")
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "task.yaml").write_text(BASE + "  private: answers\nworkspace:\n  repo_path: ./seed\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    edit_problem(out, private=lambda f: {**f, "value": ["answers"], "status": "read"})
    assert yaml.safe_load((out / "experiment.yaml").read_text())["problem"]["private"]["candidates"] == ["answers"]
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err
    assert "judge/private/" in err and "editable path" not in err, err


def test_a_private_entry_the_repo_does_not_have_is_unresolved(tmp_path):
    # Final review, issue 6: an entry that names nothing may be a misspelling of what it was meant to hide.
    root, _ = make_task(tmp_path, BASE + "  private:\n    - nothere\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    private = load(out / "experiment.yaml").problem["private"]
    assert private.status == "unresolved" and "'nothere'" in private.why
    assert under(out, "starter/repo") == []


def test_first_report_line_names_the_rescaffold_only_when_a_point_needs_it(tmp_path):
    root = tmp_path / "repo"
    (root / "task" / "seed").mkdir(parents=True)
    (root / "task" / "seed" / "program.py").write_text("VALUE = 1\n")
    (root / "task" / "task.yaml").write_text(BASE + "  private: answers\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 3
    first = (out / "REPORT.md").read_text().splitlines()[0]
    assert "c3-scaffold on the repo again with --force" in first, first
    root2, _ = make_task(tmp_path / "b", BASE)
    out2 = tmp_path / "out2"
    assert main([str(root2), "-o", str(out2)]) == 3              # no --image-repo: the image is unresolved
    first = (out2 / "REPORT.md").read_text().splitlines()[0]
    assert "c3-scaffold compile" in first and "--force" not in first, first


# --- Fix round 3: compile trusts the scaffold's private entries and checks only added ones -------------------------

def limit_layout(tmp_path: Path) -> Path:
    """Workspace `.` (CORAL's default) plus seed/answers/x.txt, which is public, and a private answers/ folder."""
    root = tmp_path / "repo"
    task = root / "t"
    (task / "seed" / "answers").mkdir(parents=True)
    (task / "answers").mkdir()
    (task / "task.yaml").write_text(BASE + "  private:\n    - answers\n")
    (task / "seed" / "answers" / "x.txt").write_text("public\n")
    (task / "answers" / "key.txt").write_text("the answer\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    assert (out / "starter" / "repo" / "answers" / "x.txt").read_text() == "public\n"
    return out


def test_compile_trusts_the_private_entries_the_scaffold_applied(tmp_path):
    out = limit_layout(tmp_path)
    applied = load(out / "experiment.yaml").problem["private_applied"]
    assert (applied.value, applied.status) == (["answers"], "read")
    assert main(["compile", str(out)]) == 0
    doc = yaml.safe_load((out / "experiment.yaml").read_text())
    doc["settings"]["usd"] = {"value": 7, "status": "read"}
    (out / "experiment.yaml").write_text(HEADER + yaml.safe_dump(doc, sort_keys=False))
    assert main(["compile", str(out)]) == 0


@pytest.mark.parametrize("spelling", ["./hidden", "hidden/", "hidden/../hidden"])
def test_an_added_entry_in_any_spelling_is_checked(tmp_path, capsys, spelling):
    out = addpriv(tmp_path, binary=False)
    edit_problem(out, private=lambda f: {**f, "value": f["value"] + [spelling]})
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    assert "repo/hidden/h.txt" in capsys.readouterr().err
    assert snapshot(out) == before


def test_removing_an_applied_entry_compiles_and_the_report_follows(tmp_path):
    out = addpriv(tmp_path, binary=False)
    assert "grader.private (answers)" in (out / "REPORT.md").read_text()
    edit_problem(out, private=lambda f: {**f, "value": []})
    assert main(["compile", str(out)]) == 0
    report = (out / "REPORT.md").read_text()
    assert "grader.private (" not in report and "not fully hidden" not in report


def test_an_applied_entry_that_nothing_accounts_for_is_refused(tmp_path, capsys):
    # Chosen: compile refuses an entry of the recorded list that neither judge/private/ nor private_absent accounts for.
    out = addpriv(tmp_path, binary=False)
    edit_problem(out, private=lambda f: {**f, "value": f["value"] + ["hidden"]},
                 private_applied=lambda f: {**f, "value": f["value"] + ["hidden"]})
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    assert "hidden" in capsys.readouterr().err
    assert snapshot(out) == before


@pytest.mark.parametrize("change", [lambda f: None, lambda f: {"value": "answers", "status": "read"}])
def test_a_missing_or_broken_applied_record_is_refused(tmp_path, capsys, change):
    out = addpriv(tmp_path, binary=False)
    doc = yaml.safe_load((out / "experiment.yaml").read_text())
    new = change(doc["problem"]["private_applied"])
    if new is None:
        del doc["problem"]["private_applied"]
    else:
        doc["problem"]["private_applied"] = new
    (out / "experiment.yaml").write_text(HEADER + yaml.safe_dump(doc, sort_keys=False))
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    assert "--force" in capsys.readouterr().err


def test_a_private_entry_below_a_dropped_folder_is_recorded_as_absent(tmp_path):
    root = tmp_path / "repo"
    task = root / "t"
    (task / "seed").mkdir(parents=True)
    (task / "target" / "answers").mkdir(parents=True)
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "target" / "answers" / "key.txt").write_text("the answer\n")
    (task / "task.yaml").write_text(BASE + "  private:\n    - target/answers\nworkspace:\n  repo_path: ./seed\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    assert load(out / "experiment.yaml").problem["private_absent"].value == ["target/answers"]
    assert "judge/private/ holds nothing of target/answers" in (out / "REPORT.md").read_text()
    assert main(["compile", str(out)]) == 0


def test_a_private_entry_below_a_symbolic_link_is_recorded_as_absent(tmp_path):
    root = tmp_path / "repo"
    task = root / "t"
    (task / "seed").mkdir(parents=True)
    (task / "real" / "answers").mkdir(parents=True)
    (task / "seed" / "program.py").write_text("VALUE = 1\n")
    (task / "real" / "answers" / "key.txt").write_text("the answer\n")
    (task / "link").symlink_to(task / "real")
    (task / "task.yaml").write_text(BASE + "  private:\n    - link/answers\nworkspace:\n  repo_path: ./seed\n")
    out = tmp_path / "out"
    assert main([str(root), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    assert load(out / "experiment.yaml").problem["private_absent"].value == ["link/answers"]
    report = (out / "REPORT.md").read_text()
    assert "judge/private/ holds nothing of link/answers" in report and "symbolic link" in report
    assert main(["compile", str(out)]) == 0
