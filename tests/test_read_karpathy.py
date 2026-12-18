"""The Karpathy-style reader: everything is in the prose of program.md, so the metric is accepted only when a `grep`
label and a goal sentence agree. The expected values were read by hand from each program.md on 2026-12-17."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from c3_scaffold.cli import main
from c3_scaffold.model import load
from c3_scaffold.readers import Candidate, detect, read
from c3_scaffold.readers.karpathy import adapter_command, metric_and_direction, run_command
from c3_scaffold.yamlio import load_all
from helpers import dangling

REPOS = Path(__file__).parent / "fixtures" / "repos"


def read_repo(repo: str):
    root = REPOS / repo
    [c] = [c for c in detect(root) if c.framework == "karpathy"]
    return read(root, c, None)


def scaffold(repo: str, out: Path, *extra: str) -> int:
    return main([str(REPOS / repo), "-o", str(out), *extra])


@pytest.mark.parametrize("repo,editable,metric,direction,command,seconds", [
    ("karpathy_autoresearch", "train.py", "val_bpb", "lower", "uv run train.py", 600),
    ("marketcalls_emacrossover-autoresearch", "strategy.py", "score", "lower", "python prepare.py", 1500),
    ("jellyheadandrew_autoresearch-robotics", "train.py", "eval_success_rate", "higher",
     "uv run train.py --headless", 3600),
    ("pmocz_gs_autoresearch", "optimize.py", "max_force", "lower", "python optimize.py", 300),
])
def test_known_repos(repo, editable, metric, direction, command, seconds):
    e = read_repo(repo)
    p = e.problem
    assert e.framework == "karpathy"
    assert (p["editable"].value, p["editable"].status) == ([editable], "read")
    assert (p["submit"].value, p["metric"].value, p["metric"].status) == (editable, metric, "read")
    assert (p["direction"].value, p["direction"].status) == (direction, "read")
    assert (p["run_command"].value, p["run_command"].status) == (command, "read")
    assert p["timeout_seconds"].value == seconds
    assert p["timeout_seconds"].status == ("default" if seconds == 1500 else "read")
    assert p["metric"].source.startswith("program.md:") and p["direction"].source == p["metric"].source
    assert [k for k in e.unresolved() if k != "problem.image"] == []


@pytest.mark.parametrize("repo,candidate", [
    ("alif-munim_autosae", "tag (program.md:163)"),
    ("ethanhe42_nanoRL", "peak_gb (program.md:102)"),
    ("Rkcr7_autoresearch-sudoku", "usec_per_puzzle (src/program.md:108)")])
def test_metric_stays_unresolved(repo, candidate):
    p = read_repo(repo).problem
    assert p["metric"].status == "unresolved" and p["metric"].value is None
    assert p["direction"].status == "unresolved" and p["direction"].value is None
    assert candidate in p["metric"].candidates


def test_several_run_commands_are_unresolved():
    f = read_repo("alif-munim_autosae").problem["run_command"]
    assert f.status == "unresolved" and f.value is None
    assert "several" in f.why
    assert "python train_sae.py --gpu 0 --k 32 --tag k32 & (program.md:306)" in f.candidates
    assert "python train_sae_exp1.py --gpu 0 --tag gated & (program.md:356)" in f.candidates
    assert len(f.candidates) == len(set(f.candidates)) > 2


def test_run_command_with_a_pipe_is_unresolved():
    f = run_command("Run it: `python train.py | tee out.txt > run.log 2>&1`\n", "program.md")
    assert f.status == "unresolved" and "`|`" in f.why
    assert run_command("Run it: `python train.py > run.log 2>&1`\n", "program.md").value == "python train.py"


def test_run_command_drops_source_and_the_redirection():
    f = run_command("4. Run: `source ../venv/bin/activate && python prepare.py > run.log 2>&1`\n", "program.md")
    assert (f.value, f.status, f.source) == ("python prepare.py", "read", "program.md:1")
    f = run_command("6.  Run: python optimize.py > run.log 2>&1\n", "program.md")
    assert f.value == "python optimize.py"


def test_conflicting_directions_are_unresolved():
    metric, direction = metric_and_direction('grep "^loss:" run.log\n\nGet the lowest loss. The highest loss wins.\n',
                                             "program.md")
    assert metric.status == direction.status == "unresolved"
    assert metric.candidates == ["loss (program.md:1)"]


def test_agreeing_sentences_give_the_metric():
    metric, direction = metric_and_direction('grep "^loss:" run.log\n\nGet the lowest loss.\nThe loss: lower is better.\n',
                                             "program.md")
    assert (metric.value, direction.value, metric.status, metric.source) == ("loss", "lower", "read", "program.md:3")


def test_prepare_is_not_the_run_command():
    p = read_repo("karpathy_autoresearch").problem
    assert (p["prepare_command"].value, p["prepare_command"].status) == ("uv run prepare.py", "inferred")
    assert p["prepare_command"].source == "program.md:15"


def test_marketcalls_has_no_prepare_command():
    assert "prepare_command" not in read_repo("marketcalls_emacrossover-autoresearch").problem


def test_bare_file_name_is_not_a_prepare_command():
    text = (REPOS / "jellyheadandrew_autoresearch-robotics" / "program.md").read_text()
    assert "`prepare.py`" in text
    assert "prepare_command" not in read_repo("jellyheadandrew_autoresearch-robotics").problem


def test_two_labels_with_goals_are_unresolved():
    metric, direction = metric_and_direction('grep "^a:\\|^b:" run.log\n\nGet the lowest a. Get the highest b.\n',
                                             "program.md")
    assert metric.status == direction.status == "unresolved"
    assert metric.candidates == ["a (program.md:1)", "b (program.md:1)"]


def test_label_is_a_whole_word():
    metric, _ = metric_and_direction('grep "^loss:" run.log\n\nGet the lowest val_loss.\n', "program.md")
    assert metric.status == "unresolved"
    metric, _ = metric_and_direction('grep "^loss:" run.log\n\nGet the lowest Loss.\n', "program.md")
    assert metric.status == "unresolved"             # with its case


def test_goal_in_the_next_sentence_does_not_count():
    line = (REPOS / "alif-munim_autosae" / "program.md").read_text().splitlines()[125]
    assert line.endswith("L0 must not exceed 200. Lower is better at equal quality.")
    metric, direction = metric_and_direction(f'grep "^L0:" run.log\n\n{line}\n', "program.md")
    assert metric.status == direction.status == "unresolved"


def test_lower_alone_is_not_a_goal_word():
    for sentence in ("If loss improved (lower), keep it.", "Aim for the maximum loss.", "Keep loss lower."):
        metric, _ = metric_and_direction(f'grep "^loss:" run.log\n\n{sentence}\n', "program.md")
        assert metric.status == "unresolved", sentence


def test_goal_sentence_runs_over_a_line_break_inside_a_paragraph():
    metric, direction = metric_and_direction('grep "^force:" run.log\n\nWe want to minimize\nthe force.\n',
                                             "program.md")
    assert (metric.value, direction.value) == ("force", "lower")


def test_problem_folder_can_be_the_repo_root():
    e = read_repo("Rkcr7_autoresearch-sudoku")
    assert (e.problem["editable"].value, e.source["task"]) == (["src/solver.rs"], ".")
    assert e.problem["run_command"].value == "bash bench.sh"


def test_minutes_follow_the_timeout():
    minutes = read_repo("karpathy_autoresearch").settings["minutes"]
    assert (minutes.value, minutes.status) == (100, "default")
    assert "ten times" in minutes.why
    assert read_repo("pmocz_gs_autoresearch").settings["minutes"].value == 50


def test_sudoku_takes_the_default_timeout():
    f = read_repo("Rkcr7_autoresearch-sudoku").problem["timeout_seconds"]
    assert (f.value, f.status) == (1500, "default")


@pytest.mark.parametrize("repo,where", [("alif-munim_autosae", "program.md:16"), ("ethanhe42_nanoRL", "program.md:21")])
def test_data_is_unresolved_without_a_prepare_command(repo, where):
    f = read_repo(repo).problem["data"]
    assert f.status == "unresolved" and where in f.why


def test_data_is_absent_with_a_prepare_command():
    assert "data" not in read_repo("karpathy_autoresearch").problem


def test_data_from_a_home_path_in_code(tmp_path):
    (tmp_path / "program.md").write_text(
        "Log to results.tsv. Then grep.\n- `train.py` — the file you modify.\n"
        "Run: `python train.py > run.log 2>&1`\n", encoding="utf-8")
    (tmp_path / "train.py").write_text("from pathlib import Path\nDATA = Path.home() / 'data'\n", encoding="utf-8")
    e = read(tmp_path, Candidate("karpathy", Path("."), [Path("program.md")]), None)
    assert e.problem["data"].status == "unresolved" and "train.py:2" in e.problem["data"].why


def test_hardware_follows_cuda():
    assert read_repo("karpathy_autoresearch").problem["hardware"].value == "l40"
    assert read_repo("karpathy_autoresearch").problem["hardware"].status == "default"
    assert "hardware" not in read_repo("pmocz_gs_autoresearch").problem


def test_adapter_command_rewrites_python():
    assert adapter_command("uv run train.py", project=True) == ["/opt/problem/.venv/bin/python", "train.py"]
    assert adapter_command("uv run python x.py --a 1", project=True) == ["/opt/problem/.venv/bin/python", "x.py",
                                                                          "--a", "1"]
    assert adapter_command("python prepare.py", project=False) == ["python3", "prepare.py"]
    assert adapter_command("bash bench.sh", project=False) == ["bash", "bench.sh"]


def test_reading_never_runs_repo_code(tmp_path):
    marker = tmp_path / "ran"
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "program.md").write_text((REPOS / "karpathy_autoresearch" / "program.md").read_text(), encoding="utf-8")
    for name in ("train.py", "prepare.py"):
        (repo / name).write_text(f"open({str(marker)!r}, 'w').write('x')\nimport torch\nx = 'cuda'\n",
                                 encoding="utf-8")
    assert main([str(repo), "-o", str(tmp_path / "out"), "--image-repo", "r"]) == 0
    assert not marker.exists()


# --- Scaffolding ----------------------------------------------------------------------------------------------------

def test_scaffold_karpathy_writes_task_md_and_swarm(tmp_path, capsys):
    out = tmp_path / "out"
    assert scaffold("karpathy_autoresearch", out) == 3
    e = load(out / "experiment.yaml")
    assert e.unresolved() == ["problem.image"]
    task = (out / "starter" / "TASK.md").read_text(encoding="utf-8")
    program = (REPOS / "karpathy_autoresearch" / "program.md").read_text(encoding="utf-8")
    assert task.endswith(program)
    header = task[:-len(program)]
    assert 'swarm submit train.py "' in header
    assert "uv run train.py" in header and "end your turn" not in header.lower()
    assert dangling(load_all((out / "swarm.yaml").read_text(encoding="utf-8"))) == []
    assert (out / "starter" / "train.py").is_file() and (out / "judge" / "original" / "prepare.py").is_file()
    report = (out / "REPORT.md").read_text(encoding="utf-8")
    assert "printed by code the agent edits" in report
    assert "end your turn" not in report.lower()


def test_scaffold_karpathy_with_an_image_repo_is_settled(tmp_path):
    out = tmp_path / "out"
    assert scaffold("karpathy_autoresearch", out, "--image-repo", "c3-scaffold-test") == 0
    config = json.loads((out / "judge" / "config.json").read_text())
    assert config["command"] == ["/opt/problem/.venv/bin/python", "train.py"]
    assert config["home"] == "/opt/home" and config["metric"] == "val_bpb" and config["direction"] == "lower"
    docker = (out / "image" / "Dockerfile").read_text()
    assert "uv sync" in docker and "ENV HOME=/opt/home" in docker
    assert (out / "image" / "pyproject.toml").read_bytes() == (REPOS / "karpathy_autoresearch" / "pyproject.toml").read_bytes()
    assert (out / "image" / "prepare.py").is_file()


def test_scaffold_autosae_is_not_ready(tmp_path):
    out = tmp_path / "out"
    assert scaffold("alif-munim_autosae", out) == 3
    unresolved = load(out / "experiment.yaml").unresolved()
    for name in ("problem.metric", "problem.direction", "problem.run_command", "problem.data"):
        assert name in unresolved
    config = json.loads((out / "judge" / "config.json").read_text())
    assert config["metric"] == config["direction"] == config["command"] == "UNRESOLVED"
    assert "UNRESOLVED" in (out / "starter" / "TASK.md").read_text().split("---")[0]


def test_compile_regenerates_a_karpathy_folder(tmp_path):
    out = tmp_path / "out"
    assert scaffold("karpathy_autoresearch", out, "--image-repo", "c3-scaffold-test") == 0
    before = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert main(["compile", str(out)]) == 0
    after = {p: p.read_bytes() for p in out.rglob("*") if p.is_file()}
    assert before == after


@pytest.mark.c3
def test_karpathy_folder_passes_the_dry_run(tmp_path):
    def dry_run(folder: Path) -> tuple[int, list]:
        done = subprocess.run(["c3", "swarm", "start", "swarm.yaml", "--dry-run", "--json"], cwd=folder,
                              capture_output=True, text=True, timeout=300)
        try:
            return done.returncode, json.loads(done.stdout).get("errors") or []
        except json.JSONDecodeError:
            return done.returncode, [f"no JSON on stdout: {done.stdout[-300:]!r} {done.stderr[-300:]!r}"]

    out = tmp_path / "out"
    assert scaffold("karpathy_autoresearch", out, "--image-repo", "c3-scaffold-test") == 0
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    (bad / "evaluator.yaml").write_text((bad / "evaluator.yaml").read_text().replace("hardware:", "hardwarez:"))
    code, errors = dry_run(bad)
    assert code != 0 and errors != []
    assert dry_run(out) == (0, [])


def test_a_zero_minute_limit_is_not_a_timeout():
    from c3_scaffold.readers.karpathy import timeout
    f = timeout("If a run exceeds 0 minutes, kill it.\n", "program.md")
    assert (f.value, f.status) == (1500, "default")
    f = timeout("If a run exceeds 7 minutes, kill it.\n", "program.md")
    assert (f.value, f.status, f.source) == (420, "read", "program.md:1")
