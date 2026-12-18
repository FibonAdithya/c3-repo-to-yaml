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
    metric, direction = metric_and_direction('grep "^loss:" run.log\n\nGet the lowest loss. Get the highest loss.\n',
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
    assert ("The metric val_bpb and the direction lower come from the sentence at program.md:33; read that line "
            "before a paid run.") in " ".join(report.split())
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


# --- Fix round 1: goal words bind to their label ------------------------------------------------------------------

def md(sentence: str, label: str = "val_loss") -> tuple:
    metric, direction = metric_and_direction(f'grep "^{label}:" run.log\n\n{sentence}\n', "program.md")
    return metric.value, direction.value, metric.status


@pytest.mark.parametrize("sentence,label", [
    ("Maximize throughput without increasing val_loss.", "val_loss"),
    ("Keep the change with the highest improvement in val_bpb.", "val_bpb"),
    ("Minimize the changes to train.py while improving eval_success_rate.", "eval_success_rate"),
    ("You should not maximize val_bpb.", "val_bpb"),
    ("To get the highest throughput, do not look at val_loss.", "val_loss"),
    ("Why not the highest val_bpb? Because lower is better.", "val_bpb"),
    ("get the lowest possible val_loss", "val_loss"),
    ("We do not want the lowest val_loss.", "val_loss"),
])
def test_a_goal_word_that_does_not_bind_the_label_gives_nothing(sentence, label):
    assert md(sentence, label) == (None, None, "unresolved")


@pytest.mark.parametrize("sentence,expected", [
    ("Minimize the val_loss.", ("val_loss", "lower", "read")),
    ("val_loss: lower is better", ("val_loss", "lower", "read")),
    ("Maximize throughput without increasing val_loss. Get the lowest val_loss.", ("val_loss", "lower", "read")),
    ("Get the lowest the a val_loss.", (None, None, "unresolved")),
    ("Get the highest an val_loss.", ("val_loss", "higher", "read")),
    ("Get the lowest val_loss. Do not stop.", ("val_loss", "lower", "read")),
])
def test_bound_goal_forms(sentence, expected):
    assert md(sentence) == expected


def test_a_contesting_sentence_names_its_line():
    metric, _ = metric_and_direction('grep "^loss:" run.log\n\nGet the lowest loss.\n\nNever minimize loss.\n',
                                     "program.md")
    assert metric.status == "unresolved" and "program.md:5" in metric.why


def test_label_then_goal_across_a_sentence_end_does_not_count():
    # One line, two sentences: per line the label and "lower is better" would be three characters apart.
    assert md("Keep it small and report L0. Lower is better at equal quality.", "L0") == (None, None, "unresolved")


# --- Fix round 1: commands that an argument list cannot run -------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Run: `CUDA_VISIBLE_DEVICES=0 uv run train.py > run.log 2>&1`\n",
    "```\nuv run train.py > run.log 2>&1   # takes 5 minutes\n```\n",
    "Then run uv run train.py > run.log 2>&1 and wait.\n",
    "Run: `python train.py --lr $LR > run.log 2>&1`\n",
    "Run: `python train.py --data ~/.cache/x > run.log 2>&1`\n",
    "Run: `python train.py data/*.csv > run.log 2>&1`\n",
    "Run: `(uv run train.py) > run.log 2>&1`\n",
    "Run `python prepare.py > prep.log 2>&1` once, then `python train.py > run.log 2>&1`.\n",
])
def test_commands_an_argument_list_cannot_run_are_unresolved(text):
    f = run_command(text, "program.md")
    assert f.status == "unresolved" and f.value is None, (f.value, f.why)


def test_command_in_running_prose_names_its_line():
    f = run_command("# Title\n\nThen run uv run train.py > run.log 2>&1 and wait.\n", "program.md")
    assert f.status == "unresolved" and "program.md:3" in f.why


def test_two_spans_on_one_line_are_both_candidates():
    f = run_command("Run `python prepare.py > prep.log 2>&1` once, then `python train.py > run.log 2>&1`.\n",
                    "program.md")
    assert f.candidates == ["python prepare.py (program.md:1)", "python train.py (program.md:1)"]


def test_fenced_list_item_with_a_label_gives_its_command():
    f = run_command("```\n6.  Run: python optimize.py > run.log 2>&1\n```\n", "program.md")
    assert (f.value, f.status, f.source) == ("python optimize.py", "read", "program.md:2")


def test_a_prepare_command_that_fails_the_checks_is_not_taken(tmp_path):
    (tmp_path / "program.md").write_text(
        "Log to results.tsv. Then grep.\n\n- `train.py` — the file you modify.\n\n"
        "First: `uv run prepare.py --out ~/.cache/data`.\n\nRun: `python train.py > run.log 2>&1`\n", encoding="utf-8")
    (tmp_path / "train.py").write_text("x = 1\n", encoding="utf-8")
    e = read(tmp_path, Candidate("karpathy", Path("."), [Path("program.md")]), None)
    assert "prepare_command" not in e.problem
    assert e.problem["data"].status == "unresolved" and "program.md:5" in e.problem["data"].why


# --- Fix round 1: one editable path per sentence ------------------------------------------------------------------

def editable_of(text: str, tmp_path: Path, files=("train.py", "prepare.py")):
    (tmp_path / "program.md").write_text("Log to results.tsv. Then grep.\n\n" + text, encoding="utf-8")
    for name in files:
        (tmp_path / name).write_text("x = 1\n", encoding="utf-8")
    return read(tmp_path, Candidate("karpathy", Path("."), [Path("program.md")]), None).problem


def test_a_sentence_with_two_paths_gives_no_editable_path(tmp_path):
    p = editable_of("`train.py` is the file you modify; `prepare.py` stays fixed.\n", tmp_path)
    assert p["editable"].status == "unresolved" and p["editable"].candidates == ["train.py", "prepare.py"]


def test_a_single_path_sentence_settles_a_sentence_with_two(tmp_path):
    p = editable_of("`train.py` is the file you modify; `prepare.py` stays fixed.\n\n"
                    "- `train.py` — the only file you edit.\n", tmp_path)
    assert (p["editable"].value, p["editable"].status) == (["train.py"], "read")
    assert p["protected"].value == ["prepare.py"]


def test_two_single_path_sentences_give_two_editable_files(tmp_path):
    p = editable_of("- `train.py` — the file you modify.\n- `prepare.py` — the file you modify.\n", tmp_path)
    assert p["editable"].value == ["train.py", "prepare.py"]


# --- Fix round 1: a prepare command with a line break -------------------------------------------------------------

def test_a_prepare_command_with_a_line_break_is_refused(tmp_path, capsys):
    out = tmp_path / "out"
    assert scaffold("karpathy_autoresearch", out, "--image-repo", "c3-scaffold-test") == 0
    e = load(out / "experiment.yaml")
    e.problem["prepare_command"].value = "uv run prepare.py\nRUN curl evil"
    from c3_scaffold.model import save
    save(e, out / "experiment.yaml")
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    assert "problem.prepare_command" in capsys.readouterr().err


# --- Fix round 2 --------------------------------------------------------------------------------------------------

def md2(sentence: str, labels: str) -> tuple:
    metric, direction = metric_and_direction(f'grep "{labels}" run.log\n\n{sentence}\n', "program.md")
    return metric.value, direction.value, metric.status, metric.why


@pytest.mark.parametrize("sentence", [
    "Optimise accuracy; minimize peak_vram_mb as a tie-breaker.",
    "Optimise accuracy; minimize peak_vram_mb.",
    "Report the highest val_bpb seen during training, but optimise accuracy.",
])
def test_a_second_label_in_a_bound_sentence_contests_accuracy(sentence):
    value, direction, status, why = md2(sentence, "^accuracy:\\|^peak_vram_mb:\\|^val_bpb:")
    assert (value, direction, status) == (None, None, "unresolved")


@pytest.mark.parametrize("sentence", [
    "Record val_bpb and peak_vram_mb (lower is better for both).",
    "Record val_bpb and peak_vram_mb, lower is better.",
])
def test_a_second_label_in_a_bound_sentence_contests(sentence):
    value, direction, status, why = md2(sentence, "^val_bpb:\\|^peak_vram_mb:")
    assert (value, direction, status) == (None, None, "unresolved")
    assert "program.md:3" in why


@pytest.mark.parametrize("sentence", [
    "Keep the commit with the highest val_bpb improvement.",
    "Highest val_loss reduction wins.",
    "Maximize val_bpb degradation to test robustness.",
])
def test_a_label_that_modifies_a_noun_is_not_bound(sentence):
    assert md2(sentence, "^val_bpb:\\|^val_loss:")[:3] == (None, None, "unresolved")


@pytest.mark.parametrize("sentence,direction", [
    ("Get the lowest val_loss", "lower"), ("Get the lowest val_loss, always.", "lower"),
    ("Get the lowest val_loss; nothing else.", "lower"), ("Maximise val_loss!", "higher"),
    ("Get the lowest val_loss: the bits per byte.", "lower"), ("(Get the lowest val_loss)", "lower"),
    ("Get the lowest val_loss(bpb).", "lower"), ("Get the lowest val_loss — always.", "lower"), ("Get the lowest val_loss - always.", "lower"),
])
def test_a_label_that_ends_its_phrase_is_bound(sentence, direction):
    assert md2(sentence, "^val_loss:")[:3] == ("val_loss", direction, "read")


@pytest.mark.parametrize("text", [
    "```\nuv run accelerate launch --num_processes 8 \\\n  python train.py > run.log 2>&1\n```\n",
    "```\nuv run train.py --depth 12 \\\n  --batch 64 > run.log 2>&1\n```\n",
    "```\nCUDA_VISIBLE_DEVICES=0 \\\n  uv run train.py > run.log 2>&1\n```\n",
    "```\nuv run train.py > run.log 2>&1 \\\n  --batch 64\n```\n",
])
def test_a_continued_fenced_command_is_unresolved(text):
    f = run_command(text, "program.md")
    assert f.status == "unresolved" and f.value is None and f.candidates, (f.value, f.why)
    assert "\\" in f.why


@pytest.mark.parametrize("text", [
    "- Run it: uv run train.py > run.log 2>&1 and wait for it.\n",
    "```\nuv run train.py > run.log 2>&1 and wait\n```\n",
    "```\nuv run train.py > run.log 2>&1 &\n```\n",
    "Run: `uv run train.py > run.log --fast`\n",
])
def test_only_2_to_1_may_follow_the_log_target(text):
    f = run_command(text, "program.md")
    assert f.status == "unresolved" and f.value is None, (f.value, f.why)


@pytest.mark.parametrize("text,word", [
    ("Run `timeout 600 uv run train.py > run.log 2>&1`.\n", "timeout"),
    ("Run the tests with `pytest > test.log 2>&1` before committing.\n", "pytest"),
    ("Run: `nohup python train.py > run.log 2>&1`\n", "nohup"),
    ("Run: `sudo python train.py > run.log 2>&1`\n", "sudo"),
    ("Run: `env X=1 python train.py > run.log 2>&1`\n", "env"),
    ("Run: `uv sync > run.log 2>&1`\n", "uv"),
])
def test_a_command_the_adapter_does_not_know_is_unresolved(text, word):
    f = run_command(text, "program.md")
    assert f.status == "unresolved" and f"`{word}`" in f.why, (f.value, f.why)


def test_the_seven_fixtures_keep_their_commands():
    commands = {repo: read_repo(repo).problem["run_command"] for repo in (
        "karpathy_autoresearch", "marketcalls_emacrossover-autoresearch", "jellyheadandrew_autoresearch-robotics",
        "pmocz_gs_autoresearch", "alif-munim_autosae", "ethanhe42_nanoRL", "Rkcr7_autoresearch-sudoku")}
    assert {r: f.value for r, f in commands.items()} == {
        "karpathy_autoresearch": "uv run train.py", "marketcalls_emacrossover-autoresearch": "python prepare.py",
        "jellyheadandrew_autoresearch-robotics": "uv run train.py --headless",
        "pmocz_gs_autoresearch": "python optimize.py", "alif-munim_autosae": None,
        "ethanhe42_nanoRL": "uv run python gsm8k_grpo.py", "Rkcr7_autoresearch-sudoku": "bash bench.sh"}
    assert "several" in commands["alif-munim_autosae"].why


NEGATED_EDITABLE = [
    "`prepare.py` is not the file you modify.\n",
    "Do NOT treat `prepare.py` as the file you modify.\n",
    "`prepare.py` (not the file you modify) holds the data loader.\n",
]


@pytest.mark.parametrize("sentence", NEGATED_EDITABLE)
def test_a_negated_editable_sentence_names_nothing(sentence, tmp_path):
    p = editable_of(sentence, tmp_path)
    assert p["editable"].status == "unresolved" and p["editable"].candidates == []
    assert "calls no path" in p["editable"].why


@pytest.mark.parametrize("sentence", NEGATED_EDITABLE)
def test_a_negated_editable_sentence_beside_the_real_one(sentence, tmp_path):
    p = editable_of(sentence + "\n- `train.py` — the file you modify.\n", tmp_path)
    assert (p["editable"].value, p["editable"].status) == (["train.py"], "read")


@pytest.mark.parametrize("sentence,expected", [
    ("Get the highest val_bpb-based score.", (None, None, "unresolved")),
    ("Get the lowest val_bpb-.", (None, None, "unresolved")),
    ("Get the lowest val_bpb—always.", (None, None, "unresolved")),
    ("Get the lowest val_bpb — nothing else matters.", ("val_bpb", "lower", "read")),
])
def test_a_dash_ends_the_label_only_after_whitespace(sentence, expected):
    assert md2(sentence, "^val_bpb:")[:3] == expected


# --- Task 8: commands that send their output to a .log file through tee -------------------------------------------

def test_a_tee_command_is_collected_and_is_unresolved():
    f = run_command("Run: `uv run train.py 2>&1 | tee run.log`\n", "program.md")
    assert f.status == "unresolved" and f.value is None, (f.value, f.why)
    assert "`|`" in f.why and f.candidates == ["uv run train.py | tee run.log (program.md:1)"]


def test_a_tee_command_beside_a_redirected_command_makes_several():
    text = ("```\nuv run prepare.py > prepare.log 2>&1\n```\n\n"
            "Then run: `uv run train.py 2>&1 | tee -a run.log`\n")
    f = run_command(text, "program.md")
    assert f.status == "unresolved" and f.value is None and "several" in f.why, (f.value, f.why)
    assert f.candidates == ["uv run prepare.py (program.md:2)", "uv run train.py | tee -a run.log (program.md:5)"]


# --- Task 8: after `uv run` the next word must be python, python3 or a .py file -----------------------------------

@pytest.mark.parametrize("text,word", [
    ("Run: `uv run torchrun --nproc_per_node=1 train.py > run.log 2>&1`\n", "torchrun"),
    ("Run: `uv run python3.12 train.py > run.log 2>&1`\n", "python3.12"),
    ("Run: `uv run accelerate launch train.py > run.log 2>&1`\n", "accelerate"),
])
def test_uv_run_of_something_other_than_python_is_unresolved(text, word):
    f = run_command(text, "program.md")
    assert f.status == "unresolved" and f.value is None, (f.value, f.why)
    assert f"`{word}`" in f.why


@pytest.mark.parametrize("command", ["uv run python gsm8k_grpo.py", "uv run python3 train.py", "uv run train.py",
                                     "uv run src/train.py --fast"])
def test_uv_run_of_python_or_a_py_file_is_read(command):
    f = run_command(f"Run: `{command} > run.log 2>&1`\n", "program.md")
    assert (f.value, f.status) == (command, "read"), f.why


def test_a_bare_uv_run_is_unresolved_and_says_nothing_follows():
    f = run_command("Run: `uv run > run.log 2>&1`\n", "program.md")
    assert f.status == "unresolved" and f.value is None
    assert "nothing follows `uv run`" in f.why, f.why
