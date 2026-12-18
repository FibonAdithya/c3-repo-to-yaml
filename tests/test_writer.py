"""The swarm folder: its files, what is left out, `--force`, `compile`, the image and the c3 dry run."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from c3_scaffold.cli import main
from c3_scaffold.model import load, save
from c3_scaffold.writer import function_timeout
from c3_scaffold.yamlio import load_all
from helpers import assert_safe_group_kills, dangling, entry, normalise

ROOT = Path(__file__).parent / "fixtures" / "repos" / "openevolve"
CP = ROOT / "examples" / "circle_packing"
CP_ARGS = [str(ROOT), "--task", "examples/circle_packing", "--config", "config_phase_1.yaml"]
ADAPTERS = Path(__file__).parents[1] / "src" / "c3_scaffold" / "adapters"


def scaffold(out: Path, *extra: str, args: list[str] = CP_ARGS) -> int:
    return main([*args, "-o", str(out), *extra])


def files(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() or p.is_symlink()}


def snapshot(folder: Path) -> dict[str, bytes]:
    return {name: (folder / name).read_bytes() for name in files(folder)}


def write(base: Path, content: dict[str, str | bytes]) -> Path:
    for name, text in content.items():
        p = base / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            p.write_bytes(text)
        else:
            p.write_text(text, encoding="utf-8")
    return base


def copy_task(tmp_path: Path) -> Path:
    """A repo whose root is a copy of the circle_packing task, with only phase 1's config."""
    repo = tmp_path / "repo"
    shutil.copytree(CP, repo)
    for name in ("config_phase_1_anthropic.yaml", "config_phase_2.yaml", "config_phase_2_anthropic.yaml"):
        (repo / name).unlink()
    return repo


def test_function_timeout():
    assert [function_timeout(s) for s in (60, 61, 600)] == ["3m", "4m", "12m"]
    assert function_timeout(1) == "3m" and function_timeout(180) == "5m"


def test_folder_layout(tmp_path):
    out = tmp_path / "out"
    assert scaffold(out) == 3                        # written, but the image is unresolved without --image-repo
    task_files = {"best_program.py", "config_phase_1.yaml", "config_phase_1_anthropic.yaml", "config_phase_2.yaml",
                  "config_phase_2_anthropic.yaml", "evaluator.py", "initial_program.py", "requirements.txt"}
    assert files(out) == {"experiment.yaml", "REPORT.md", "swarm.yaml", "evaluator.yaml", "judge/entry.py",
                          "judge/common.py", "judge/config.json", "starter/initial_program.py", "starter/TASK.md",
                          "image/Dockerfile", *(f"judge/original/{n}" for n in task_files)}
    for name in task_files:
        assert (out / "judge" / "original" / name).read_bytes() == (CP / name).read_bytes()
    assert (out / "starter" / "initial_program.py").read_bytes() == (CP / "initial_program.py").read_bytes()
    assert (out / "judge" / "entry.py").read_bytes() == (ADAPTERS / "openevolve_entry.py").read_bytes()
    assert (out / "judge" / "common.py").read_bytes() == (ADAPTERS / "common.py").read_bytes()
    config = json.loads((out / "judge" / "config.json").read_text())
    assert config == {"metric": "combined_score", "direction": "higher", "editable": ["initial_program.py"],
                      "timeout_seconds": 60, "evaluator": "evaluator.py", "program": "initial_program.py"}
    [evaluator] = load_all((out / "evaluator.yaml").read_text())
    assert evaluator == {"kind": "Function", "metadata": {"name": "evaluator"}, "spec": {
        "description": evaluator["spec"]["description"], "image": "UNRESOLVED", "workspace": "judge",
        "entrypoint": "entry.py:evaluate", "inputs": {"version": "files"},
        "outputs": {"objectives": "map", "status": "text", "feedback": "text", "summary": "text"}, "timeout": "3m"}}


def test_written_swarm_has_no_dangling_names(tmp_path):
    out = tmp_path / "out"
    scaffold(out, "--image-repo", "c3-scaffold-test")
    docs = load_all((out / "swarm.yaml").read_text())
    assert [d["kind"] for d in docs][-1] == "Swarm"
    assert dangling(docs) == []
    swarm = docs[-1]["spec"]
    assert swarm["parts"] == ["evaluator.yaml"] and swarm["params"]["starter"] == "starter"


def test_header_gives_the_submit_command(tmp_path):
    out = tmp_path / "out"
    scaffold(out)
    task = (out / "starter" / "TASK.md").read_text()
    assert 'swarm submit initial_program.py "' in task
    assert "end your turn" not in task.lower()
    assert "results.tsv" in task and "git" in task


def test_task_md_keeps_the_repo_text_unchanged(tmp_path):
    out = tmp_path / "out"
    scaffold(out)
    message = yaml.safe_load((CP / "config_phase_1.yaml").read_text())["prompt"]["system_message"]
    task = (out / "starter" / "TASK.md").read_text(encoding="utf-8")
    assert task.endswith(message) and len(task) > len(message)


def test_secret_symlink_and_binary_files_are_left_out(tmp_path):
    repo = copy_task(tmp_path)
    write(repo, {".env": "KEY=1\n", "id_rsa": "-----BEGIN\n", "server.pem": "x\n", "data/.envrc": "x\n",
                 ".ssh/config": "Host x\n", "__pycache__/evaluator.cpython-312.pyc": b"\x00\x01",
                 "plot.png": b"\x89PNG\r\n\x1a\n\x00\x00", "latin.txt": "caf\xe9".encode("latin-1"),
                 "notes.md": "kept\n", "sub/kept.py": "x = 1\n", "node_modules/a.js": "x\n"})
    (repo / "link.py").symlink_to(repo / "evaluator.py")
    (repo / "linked_dir").symlink_to(repo / "sub")
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    written = files(out)
    assert "judge/original/notes.md" in written and "judge/original/sub/kept.py" in written
    left = [".env", "id_rsa", "server.pem", "data/.envrc", ".ssh", "__pycache__", "plot.png", "latin.txt",
            "link.py", "linked_dir", "node_modules"]
    for name in left:
        assert not any(w.endswith("/" + name) or f"/{name}/" in w for w in written), name
    assert not any(os.path.islink(out / w) for w in written)
    report = (out / "REPORT.md").read_text()
    for name in left:
        assert f"`{name}`" in report, name


def test_left_out_files_survive_compile(tmp_path):
    repo = copy_task(tmp_path)
    write(repo, {".env": "KEY=1\n"})
    out = tmp_path / "out"
    main([str(repo), "-o", str(out)])
    assert "`.env`" in (out / "REPORT.md").read_text()
    assert main(["compile", str(out)]) == 3
    assert "`.env`" in (out / "REPORT.md").read_text()


def test_existing_folder_is_not_touched(tmp_path, capsys):
    out = tmp_path / "out"
    scaffold(out)
    with open(out / "experiment.yaml", "a", encoding="utf-8") as handle:
        handle.write("# my edit\n")
    before = snapshot(out)
    capsys.readouterr()
    assert scaffold(out) == 2
    assert "--force" in capsys.readouterr().err
    assert snapshot(out) == before
    assert scaffold(out, "--force") == 3
    assert "# my edit" not in (out / "experiment.yaml").read_text()


def test_force_never_replaces_a_folder_that_is_not_a_swarm_folder(tmp_path):
    out = tmp_path / "mine"
    write(out, {"thesis.tex": "important\n"})
    assert scaffold(out, "--force") == 2
    assert files(out) == {"thesis.tex"}


def test_compile_uses_the_edited_experiment(tmp_path):
    out = tmp_path / "out"
    scaffold(out, "--image-repo", "c3-scaffold-test")
    keep = {name: (out / name).read_bytes() for name in ("judge/entry.py", "starter/TASK.md", "judge/original/evaluator.py")}
    e = load(out / "experiment.yaml")
    e.loop["groups"].value = 2
    save(e, out / "experiment.yaml")
    edited = (out / "experiment.yaml").read_bytes()
    assert main(["compile", str(out)]) == 0
    docs = normalise(load_all((out / "swarm.yaml").read_text()))
    assert docs[("AgentSet", "mutator")]["spec"]["spread"]["count"] == 2
    assert (out / "experiment.yaml").read_bytes() == edited
    assert all((out / name).read_bytes() == data for name, data in keep.items())


def test_compile_refuses_an_invalid_edit_and_changes_nothing(tmp_path, capsys):
    out = tmp_path / "out"
    scaffold(out)
    text = (out / "experiment.yaml").read_text().replace("value: fresh", "value: frsh")
    (out / "experiment.yaml").write_text(text)
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err
    assert "loop.conversation" in err and "continue, fresh" in err and len(err.strip().splitlines()) == 1
    assert snapshot(out) == before


def test_unresolved_field_gives_exit_3_and_not_ready(tmp_path):
    repo = write(tmp_path / "repo", {
        "evaluator.py": "def evaluate(program_path):\n    return {'accuracy': 1.0, 'speed': 2.0}\n",
        "initial_program.py": "x = 1\n", "config.yaml": "max_iterations: 10\nprompt:\n  system_message: Go.\n"})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    report = (out / "REPORT.md").read_text()
    assert report.startswith("Not ready") and "problem.metric" in report
    assert json.loads((out / "judge" / "config.json").read_text())["metric"] == "UNRESOLVED"
    assert [d["kind"] for d in load_all((out / "swarm.yaml").read_text())][-1] == "Swarm"


def test_unresolved_loop_block_leaves_only_a_comment_in_swarm_yaml(tmp_path):
    repo = write(tmp_path / "repo", {
        "evaluator.py": "def evaluate(program_path):\n    return {'combined_score': 1.0}\n",
        "initial_program.py": "x = 1\n",
        "config.yaml": "max_iterations: 10\ndatabase:\n  num_islands: 0\nprompt:\n  system_message: Go.\n"})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 3
    text = (out / "swarm.yaml").read_text()
    assert load_all(text) == []                     # only comments
    assert "loop.groups" in text and "c3-scaffold compile" in text
    assert (out / "REPORT.md").read_text().startswith("Not ready")


def test_report_says_when_the_compiled_loop_differs_from_the_blocks(tmp_path):
    repo = write(tmp_path / "repo", {
        "evaluator.py": "def evaluate(program_path):\n    return {'combined_score': 1.0}\n",
        "initial_program.py": "x = 1\n",
        "config.yaml": "max_iterations: 10\ndatabase:\n  num_islands: 1\nprompt:\n  system_message: Go.\n"})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 0
    assert "exchange copy_best_to_next is dropped" in (out / "REPORT.md").read_text()
    e = load(out / "experiment.yaml")
    for block, value in {"start_from": "last_kept", "keep": "if_better", "kept_per": "group", "sees": ["scores"],
                         "exchange": "none"}.items():
        e.loop[block].value = value
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    assert "kept_per group with one group" in (out / "REPORT.md").read_text()


def test_image_from_dependencies_is_named_by_the_folder_hash(tmp_path):
    out = tmp_path / "out"
    assert scaffold(out, "--image-repo", "c3-scaffold-test") == 0
    digest = hashlib.sha256()
    for p in sorted((out / "image").rglob("*")):
        name = p.relative_to(out / "image").as_posix().encode()
        data = p.read_bytes()
        digest.update(f"{len(name)}:".encode() + name + f"{len(data)}:".encode() + data)
    image = f"c3-scaffold-test/circle-packing:{digest.hexdigest()[:12]}"
    [evaluator] = load_all((out / "evaluator.yaml").read_text())
    assert evaluator["spec"]["image"] == image
    assert load(out / "experiment.yaml").problem["image"].status == "inferred"
    report = (out / "REPORT.md").read_text()
    assert f"docker build -t {image} {out}/image" in report and f"docker push {image}" in report
    assert scaffold(tmp_path / "again", "--image-repo", "c3-scaffold-test") == 0
    assert load_all((tmp_path / "again" / "evaluator.yaml").read_text())[0]["spec"]["image"] == image


def test_image_without_dependencies_or_repo(tmp_path):
    repo = write(tmp_path / "repo", {
        "evaluator.py": "import math\ndef evaluate(program_path):\n    return {'combined_score': 1.0}\n",
        "initial_program.py": "x = 1\n", "config.yaml": "max_iterations: 10\nprompt:\n  system_message: Go.\n"})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 0
    assert load_all((out / "evaluator.yaml").read_text())[0]["spec"]["image"] == "python:3.12"
    assert not (out / "image").exists()
    e = load(out / "experiment.yaml")
    assert (e.problem["image"].value, e.problem["image"].status) == ("python:3.12", "default")

    out = tmp_path / "cp"
    assert scaffold(out) == 3
    image = load(out / "experiment.yaml").problem["image"]
    assert image.status == "unresolved" and "--image-repo" in image.why


def test_overrides_are_read_with_the_flag_as_source(tmp_path):
    out = tmp_path / "out"
    assert scaffold(out, "--image", "me/img:1", "--model", "x/y", "--usd", "0.5", "--minutes", "10",
                    "--hardware", "l40", "--agents", "8") == 0
    e = load(out / "experiment.yaml")
    got = {name: (f.value, f.status, f.source) for name, f in
           [("image", e.problem["image"]), ("hardware", e.problem["hardware"]), ("model", e.settings["model"]),
            ("usd", e.settings["usd"]), ("minutes", e.settings["minutes"]), ("agents", e.loop["agents"])]}
    assert got == {"image": ("me/img:1", "read", "--image"), "hardware": ("l40", "read", "--hardware"),
                   "model": ("x/y", "read", "--model"), "usd": (0.5, "read", "--usd"),
                   "minutes": (10, "read", "--minutes"), "agents": (8, "read", "--agents")}
    [evaluator] = load_all((out / "evaluator.yaml").read_text())
    assert evaluator["spec"]["image"] == "me/img:1" and evaluator["spec"]["hardware"] == "l40"
    swarm = load_all((out / "swarm.yaml").read_text())[-1]["spec"]
    assert swarm["limits"] == {"usd": 0.5, "minutes": 10} and swarm["params"]["agents"] == 8


def test_upload_limits_are_checked(tmp_path):
    repo = copy_task(tmp_path)
    write(repo, {f"many/f{i}.txt": "x\n" for i in range(2001)})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out), "--image-repo", "r"]) == 3
    report = (out / "REPORT.md").read_text()
    assert report.startswith("Not ready") and "2,000 files" in report


def test_generated_evaluator_scores_the_fixture_starter(tmp_path, sent_signals):
    # A made-up task whose evaluator needs the standard library only, so this test always runs.
    repo = write(tmp_path / "repo", {
        "evaluator.py": ("import importlib.util, statistics\n"
                         "def evaluate(program_path):\n"
                         "    spec = importlib.util.spec_from_file_location('p', program_path)\n"
                         "    m = importlib.util.module_from_spec(spec)\n"
                         "    spec.loader.exec_module(m)\n"
                         "    return {'combined_score': statistics.fmean(m.run()), 'n': len(m.run())}\n"),
        "initial_program.py": "def run():\n    return [1.5, 2.25, 4.0]\n",
        "config.yaml": "max_iterations: 10\nprompt:\n  system_message: Make the mean large.\n"})
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out)]) == 0
    own = subprocess.run([sys.executable, "-c",
                          "import json, sys; sys.path.insert(0, sys.argv[1]); import evaluator; "
                          "print(json.dumps(evaluator.evaluate(sys.argv[2])))",
                          str(repo), str(repo / "initial_program.py")], capture_output=True, text=True, check=True)
    expected = json.loads(own.stdout)["combined_score"]
    # The generated evaluate kills its child's process group, so it runs in the test process, where the recorder of
    # conftest.py applies. The repo's own evaluate above sends no signal, so it may run in another interpreter.
    got = entry(out / "judge").evaluate(str(out / "starter"))
    assert got["status"] == "valid" and got["objectives"] == {"combined_score": expected}
    if sent_signals.active:         # inside a private PID namespace the signal is real and nothing is recorded
        assert_safe_group_kills(list(sent_signals), os.getpgrp())


@pytest.mark.c3
def test_circle_packing_passes_the_dry_run(tmp_path):
    def dry_run(folder: Path) -> tuple[int, list]:
        done = subprocess.run(["c3", "swarm", "start", "swarm.yaml", "--dry-run", "--json"], cwd=folder,
                              capture_output=True, text=True, timeout=300)
        try:
            return done.returncode, json.loads(done.stdout).get("errors") or []
        except json.JSONDecodeError:
            return done.returncode, [f"no JSON on stdout: {done.stdout[-300:]!r} {done.stderr[-300:]!r}"]

    out = tmp_path / "out"
    assert scaffold(out, "--image-repo", "c3-scaffold-test") == 0
    bad = tmp_path / "bad"
    shutil.copytree(out, bad)
    (bad / "evaluator.yaml").write_text((bad / "evaluator.yaml").read_text().replace("timeout:", "timeoutz:"))
    code, errors = dry_run(bad)
    assert code != 0 and errors != []
    assert dry_run(out) == (0, [])


def test_compile_keeps_the_image_name_in_experiment_yaml_current(tmp_path):
    out = tmp_path / "out"
    assert scaffold(out, "--image-repo", "c3-scaffold-test") == 0
    before = load(out / "experiment.yaml").problem["image"].value
    e = load(out / "experiment.yaml")
    e.problem["dependencies"].value = ["scipy"]
    save(e, out / "experiment.yaml")
    edited = load(out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    after = load(out / "experiment.yaml")
    image = load_all((out / "evaluator.yaml").read_text())[0]["spec"]["image"]
    assert after.problem["image"].value == image and image != before
    assert after.problem["image"].status == "inferred"
    del after.problem["image"], edited.problem["image"]
    assert after == edited


def test_compile_that_changes_nothing_keeps_experiment_yaml_bytes(tmp_path):
    out = tmp_path / "out"
    assert scaffold(out, "--image-repo", "c3-scaffold-test") == 0
    with open(out / "experiment.yaml", "a", encoding="utf-8") as handle:
        handle.write("# my note: a save would drop this comment\n")
    before = (out / "experiment.yaml").read_bytes()
    assert main(["compile", str(out)]) == 0
    assert (out / "experiment.yaml").read_bytes() == before


def test_failed_report_leaves_no_folder(tmp_path, monkeypatch):
    from c3_scaffold import report

    def broken(*args, **kwargs):
        raise RuntimeError("report failed")

    monkeypatch.setattr(report, "render", broken)
    out = tmp_path / "out"
    with pytest.raises(RuntimeError, match="report failed"):
        scaffold(out, "--image-repo", "c3-scaffold-test")
    assert list(tmp_path.iterdir()) == []


def test_settled_report_does_not_claim_ready(tmp_path, capsys):
    out = tmp_path / "out"
    assert scaffold(out, "--image-repo", "c3-scaffold-test") == 0
    text = (out / "REPORT.md").read_text()
    assert not text.startswith("Ready") and text.splitlines()[0].startswith("Every field is settled")
    assert f"c3-scaffold check {out}" in text.splitlines()[0]
    assert capsys.readouterr().out == text


# --- --force replaces only our own folders (fix round 1) ----------------------------------------------------------

def test_force_never_replaces_a_folder_with_someone_elses_experiment_yaml(tmp_path, capsys):
    out = write(tmp_path / "myproject", {"experiment.yaml": "lr: 0.1\n", "src/thesis.tex": "important\n"})
    before = snapshot(out)
    assert scaffold(out, "--force") == 2
    assert "was not written by c3-scaffold" in capsys.readouterr().err
    assert snapshot(out) == before


def test_force_never_replaces_our_folder_with_a_broken_experiment_yaml(tmp_path, capsys):
    out = tmp_path / "out"
    scaffold(out)
    text = (out / "experiment.yaml").read_text().replace("framework: openevolve", "framework: nope")
    (out / "experiment.yaml").write_text(text)
    before = snapshot(out)
    capsys.readouterr()
    assert scaffold(out, "--force") == 2
    assert "by hand" in capsys.readouterr().err
    assert snapshot(out) == before


def _repo_with_our_experiment_yaml(tmp_path: Path) -> Path:
    """A repo that also holds a valid experiment.yaml of ours, so only the check on the repo's own path refuses."""
    repo = copy_task(tmp_path / "parent")
    scaffold(tmp_path / "earlier")
    shutil.copy(tmp_path / "earlier" / "experiment.yaml", repo / "experiment.yaml")
    shutil.copy(tmp_path / "earlier" / "experiment.yaml", tmp_path / "parent" / "experiment.yaml")
    return repo


def test_force_never_replaces_the_repo_itself(tmp_path, capsys):
    repo = _repo_with_our_experiment_yaml(tmp_path)
    before = snapshot(tmp_path / "parent")
    capsys.readouterr()
    assert main([str(repo), "-o", str(repo), "--force"]) == 2
    assert "repo" in capsys.readouterr().err
    assert snapshot(tmp_path / "parent") == before
    (tmp_path / "parent" / "other").mkdir()                    # the same folder, spelled with `..`
    assert main([str(repo), "-o", str(tmp_path / "parent" / "other" / ".." / "repo"), "--force"]) == 2
    assert snapshot(tmp_path / "parent") == before


def test_force_never_replaces_a_folder_that_holds_the_repo(tmp_path):
    repo = _repo_with_our_experiment_yaml(tmp_path)
    before = snapshot(tmp_path / "parent")
    assert main([str(repo), "-o", str(tmp_path / "parent"), "--force"]) == 2
    assert snapshot(tmp_path / "parent") == before


# --- compile regenerates TASK.md (fix round 1) --------------------------------------------------------------------

def test_compile_regenerates_task_md(tmp_path):
    out = tmp_path / "out"
    scaffold(out, "--image-repo", "c3-scaffold-test")
    e = load(out / "experiment.yaml")
    e.problem["metric"].value = "sum_radii"
    e.problem["instructions"].value = "Pack the circles tighter."
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    task = (out / "starter" / "TASK.md").read_text()
    assert task.endswith("Pack the circles tighter.") and "`sum_radii`" in task


def test_compile_fills_an_unresolved_submit(tmp_path):
    out = tmp_path / "out"
    scaffold(out, "--image-repo", "c3-scaffold-test")
    e = load(out / "experiment.yaml")
    e.problem["submit"].value, e.problem["submit"].status = None, "unresolved"
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 3
    assert "swarm submit UNRESOLVED" in (out / "starter" / "TASK.md").read_text()
    e.problem["submit"].value, e.problem["submit"].status = "initial_program.py", "read"
    save(e, out / "experiment.yaml")
    assert main(["compile", str(out)]) == 0
    task = (out / "starter" / "TASK.md").read_text()
    assert 'swarm submit initial_program.py "' in task and "UNRESOLVED" not in task


def test_compile_refuses_an_editable_path_that_the_folder_lacks(tmp_path, capsys):
    out = tmp_path / "out"
    scaffold(out, "--image-repo", "c3-scaffold-test")
    e = load(out / "experiment.yaml")
    e.problem["editable"].value = ["initial_program.py", "solver.py"]
    save(e, out / "experiment.yaml")
    before = snapshot(out)
    capsys.readouterr()
    assert main(["compile", str(out)]) == 2
    err = capsys.readouterr().err
    assert "solver.py" in err and "c3-scaffold" in err
    assert snapshot(out) == before


def test_karpathy_report_points_to_the_metric_sentence_only_when_it_was_read(tmp_path):
    from c3_scaffold.model import Field
    repo = Path(__file__).parent / "fixtures" / "repos" / "karpathy_autoresearch"
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out), "--image-repo", "c3-scaffold-test"]) == 0
    report = " ".join((out / "REPORT.md").read_text().split())
    assert "come from the sentence at program.md:33; read that line before a paid run." in report
    e = load(out / "experiment.yaml")
    e.problem["metric"] = Field("val_bpb", "read", "experiment.yaml")       # set by the user, not from a sentence
    e.problem["direction"] = Field("lower", "read", "experiment.yaml")
    save(e, out / "experiment.yaml")
    main(["compile", str(out)])
    assert "read that line before a paid run" not in " ".join((out / "REPORT.md").read_text().split())
    e.problem["metric"] = Field(None, "unresolved", why="x")
    save(e, out / "experiment.yaml")
    main(["compile", str(out)])
    assert "read that line before a paid run" not in " ".join((out / "REPORT.md").read_text().split())
    circle = tmp_path / "cp"
    scaffold(circle)
    assert "read that line before a paid run" not in (circle / "REPORT.md").read_text()


def test_openevolve_report_has_one_private_warning_naming_judge_original(tmp_path):
    out = tmp_path / "out"
    scaffold(out)
    warnings = [line for line in (out / "REPORT.md").read_text().splitlines() if "not fully hidden" in line]
    assert len(warnings) == 1 and "judge/original/" in warnings[0], warnings
