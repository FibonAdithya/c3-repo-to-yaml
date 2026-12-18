"""The CORAL reader, its swarm folder and its Dockerfile, on CORAL's own examples (tests/fixtures/repos/coral, copied
from the pinned commit) and on small made-up task.yaml files in tmp_path."""
import re
import shlex
import shutil
from pathlib import Path

import yaml

from c3_scaffold.cli import main
from c3_scaffold.deps import CORAL_GIT, dockerfile
from c3_scaffold.model import load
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
    assert (e.problem["private"].value, e.problem["private"].status) == (["taskdata"], "read")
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
    assert main([str(root), "--task", str(MNIST), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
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
