"""`c3-scaffold check`: the score comparison, the steps and their order, the verdicts, and the command helper.

The default group replaces check.py's one command helper, `run_command`, with a fake that records each command and
answers from a table, so no command runs. The Docker group (`-m docker`, which also needs a c3 login) builds the image
for circle_packing and runs the real check with `--local`.
"""
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from c3_scaffold import check as check_module
from c3_scaffold.check import KEY, Ran, Step, check, compare, last_json, run_command
from c3_scaffold.cli import main
from c3_scaffold.frameworks import karpathy as karpathy_framework
from c3_scaffold.model import load, save

ROOT = Path(__file__).parent / "fixtures" / "repos" / "openevolve"
CP_ARGS = [str(ROOT), "--task", "examples/circle_packing", "--config", "config_phase_1.yaml"]
C3_LIST = (Path(__file__).parent / "fixtures" / "c3-list.json").read_text(encoding="utf-8")
IMAGE_REPO = "c3-scaffold-test"


# --- compare --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("original,generated,verdict", [
    ([1.0, 1.0], 1.0, "match"), ([1.0, 1.0], 1.0 + 5e-7, "match"), ([1.0, 1.0], 1.0 + 5e-6, "differs"),
    ([0.0, 0.0], 0.0, "match"), ([0.0, 0.0], 0.1, "differs"), ([1.0, 1.1], 1.05, "noisy"),
    ([-2.5, -2.5], 2.5, "differs"), ([None, None], None, "differs"), ([1.0, 1.0], None, "differs"),
    ([1.0, None], 1.0, "noisy"),
    # The tolerance is relative: these two tell it apart from an absolute 1e-6.
    ([1000.0, 1000.0], 1000.0005, "match"), ([1e-9, 1e-9], 2e-9, "differs"),
    ([math.nan, math.nan], math.nan, "differs"),
    # A generated evaluator that gives no score is broken, however noisy the repo's own runs are.
    ([1.0, None], None, "differs"), ([None, 1.0], None, "differs"), ([1.0, 1.1], None, "differs"),
])
def test_compare(original, generated, verdict):
    assert compare(original, generated)[0] == verdict


def test_compare_text_shows_every_score_and_says_why_no_score_differs():
    verdict, text = compare([None, None], None)
    assert verdict == "differs" and "shows nothing about the adapter" in text
    verdict, text = compare([1.0, 1.1], 1.05)
    assert verdict == "noisy" and "1.0" in text and "1.1" in text and "1.05" in text
    verdict, text = compare([1.0, 1.1], None)
    assert verdict == "differs" and "generated evaluator gave the starter no score" in text
    verdict, text = compare([1.0, None], None)
    assert verdict == "differs" and "generated evaluator gave the starter no score" in text


# --- last_json ------------------------------------------------------------------------------------------------------

def test_the_json_line_is_found_among_other_printed_lines():
    stdout = "\n".join(["loading", json.dumps({KEY: 0.1}), "{not json", json.dumps({"other": 2}), "[1, 2]",
                        json.dumps({KEY: 0.5}), "done, sum 2.6", ""])
    assert last_json(stdout) == (True, 0.5)
    assert last_json("no json here\n") == (False, None)
    assert last_json(json.dumps({KEY: 0.0})) == (True, 0.0)
    assert last_json(json.dumps({KEY: None})) == (True, None)


# --- run_command ----------------------------------------------------------------------------------------------------

class FakePopen:
    """Stands in for subprocess.Popen: no process is started and no signal is sent."""
    instances: list["FakePopen"] = []

    def __init__(self, command, **kwargs):
        self.command, self.kwargs, self.killed, self.calls = command, kwargs, False, []
        self.returncode = None
        FakePopen.instances.append(self)

    def communicate(self, timeout=None):
        self.calls.append(timeout)
        if len(self.calls) == 1:
            raise subprocess.TimeoutExpired(self.command, timeout)
        self.returncode = -9
        return "partial out", "partial err"

    def kill(self):
        self.killed = True


def test_run_command_reports_a_timeout_without_hanging(monkeypatch):
    FakePopen.instances.clear()
    monkeypatch.setattr(check_module.subprocess, "Popen", FakePopen)
    ran = run_command(["docker", "run", "x"], seconds=7)
    p = FakePopen.instances[0]
    assert p.killed and p.calls == [7, None]        # kill first, then the second communicate collects what is left
    assert ran.timed_out and ran.code is None and ran.stdout == "partial out" and not ran.missing


def test_run_command_reports_a_missing_program(monkeypatch):
    def missing(command, **kwargs):
        raise FileNotFoundError(2, "No such file or directory", command[0])
    monkeypatch.setattr(check_module.subprocess, "Popen", missing)
    ran = run_command(["c3", "whoami"], seconds=5)
    assert ran.missing and ran.code is None and not ran.timed_out


def test_run_command_passes_the_environment():
    import os
    ran = run_command(["sh", "-c", "echo $C3_SCAFFOLD_X"], seconds=30, env={**os.environ, "C3_SCAFFOLD_X": "given"})
    assert (ran.code, ran.stdout) == (0, "given\n")


def test_run_command_returns_the_exit_code_and_output():
    ran = run_command(["sh", "-c", "echo out; echo err >&2; exit 3"], seconds=30)
    assert (ran.code, ran.stdout, ran.stderr, ran.timed_out, ran.missing) == (3, "out\n", "err\n", False, False)


# --- check, with the command helper replaced ------------------------------------------------------------------------

def scaffold(out: Path, *extra: str) -> Path:
    main([*CP_ARGS, "-o", str(out), *extra])
    return out


@pytest.fixture
def folder(tmp_path) -> Path:
    out = scaffold(tmp_path / "out", "--image-repo", IMAGE_REPO)
    assert load(out / "experiment.yaml").unresolved() == []
    return out


def image_of(out: Path) -> str:
    return load(out / "experiment.yaml").problem["image"].value


class Fake:
    """check.py's command helper. It answers from `answers` (given by the test) and then from a table of defaults, each
    keyed by command prefix, the longest prefix first. Without an answer for it, a `docker run` prints a score."""

    def __init__(self, originals=(0.25, 0.25), generated=None, **answers: Ran):
        self.calls: list[list[str]] = []
        self.originals = list(originals)
        self.generated = {"objectives": {"combined_score": 0.25}, "status": "valid"} if generated is None else generated
        self.answers = {tuple(prefix.split()): ran for prefix, ran in answers.items()}
        self.defaults: dict[tuple[str, ...], Ran] = {
            ("c3", "whoami"): Ran(0, "someone\n", ""),
            ("c3", "swarm", "start"): Ran(0, json.dumps({"errors": [], "warnings": []}), ""),
            ("c3", "list", "--all", "--json"): Ran(0, C3_LIST, ""),
            ("docker", "version"): Ran(0, "29.1.3\n", ""),
            ("docker", "image", "inspect"): Ran(0, "[]", ""),
            ("docker", "manifest", "inspect"): Ran(0, "{}", ""),
            ("nvidia-smi",): Ran(None, "", "", missing=True),
        }

    @staticmethod
    def _find(table: dict, command: list[str]) -> Ran | None:
        for n in range(len(command), 0, -1):
            if tuple(command[:n]) in table:
                return table[tuple(command[:n])]
        return None

    def __call__(self, command: list[str], seconds: int, cwd=None) -> Ran:
        command = list(command)
        assert seconds > 0
        self.calls.append(command)
        answer = self._find(self.answers, command)
        if answer is not None:
            return answer
        if command[:2] == ["docker", "run"]:
            if check_module.GENERATED_SCORE in command:
                return Ran(0, "evaluating\n" + json.dumps({KEY: self.generated}) + "\n", "")
            value = self.originals.pop(0)
            return Ran(0, "sum of radii ...\n" + json.dumps({KEY: value}) + "\nbye\n", "")
        answer = self._find(self.defaults, command)
        if answer is None:
            raise AssertionError(f"unexpected command {command}")
        return answer

    def ran(self, *prefix: str) -> list[list[str]]:
        return [c for c in self.calls if c[:len(prefix)] == list(prefix)]


def install(monkeypatch, fake) -> None:
    monkeypatch.setattr(check_module, "run_command", fake)


def step(steps: list[Step], name: str) -> Step:
    return next(s for s in steps if s.name == name)


def test_unresolved_stops_before_any_command(monkeypatch, tmp_path):
    def refuse(*args, **kwargs):
        raise AssertionError("no command may run when a field is unresolved")
    install(monkeypatch, refuse)
    out = scaffold(tmp_path / "out")                    # no --image-repo: the image is unresolved
    verdict, steps = check(out, local=True)
    assert verdict == "not ready"
    assert steps[0].ok is False and "problem.image" in steps[0].detail
    assert [s.ok for s in steps[1:]] == [None] * (len(steps) - 1) and len(steps) == 5


def test_a_ready_folder_runs_every_step_in_order(monkeypatch, folder):
    fake = Fake()
    install(monkeypatch, fake)
    verdict, steps = check(folder)
    assert verdict == "ready"
    assert [s.name for s in steps] == ["unresolved fields", "c3 dry run", "hardware", "image", "score"]
    assert [s.ok for s in steps] == [True, True, None, True, True]     # circle_packing names no hardware
    assert fake.ran("c3", "swarm", "start") == [["c3", "swarm", "start", "swarm.yaml", "--dry-run", "--json"]]
    assert fake.ran("docker", "manifest", "inspect") == [["docker", "manifest", "inspect", image_of(folder)]]
    assert fake.ran("docker", "image") == []
    runs = fake.ran("docker", "run")
    assert len(runs) == 3 and sum(check_module.GENERATED_SCORE in c for c in runs) == 1
    for c in runs:
        assert c[c.index("--network") + 1] == "none" and "--read-only" in c and "--rm" in c
        assert c[c.index("-e") + 1] == "HOME=/home/job"
        assert f"type=bind,source={folder},target=/swarm,readonly" in c
        assert "/home/job:rw,exec" in c and "/tmp:rw,exec" in c
        at = c.index(image_of(folder))
        assert c[at + 1] == "timeout" and int(c[at + 4]) > 60     # timeout -k 10 <seconds> python -c ...
        assert "--pull" not in c and "--gpus" not in c


@pytest.mark.parametrize("local,fake_args,verdict", [
    (True, {}, "ready, image not pushed"),
    (False, {"originals": (0.0, 0.0), "generated": {"objectives": {"combined_score": 0.0}}}, "ready"),
    (True, {"originals": (1.0, 1.1)}, "ready, image not pushed, score noisy, please compare"),
    (False, {"originals": (1.0, 1.1)}, "ready, score noisy, please compare"),
])
def test_verdicts(monkeypatch, folder, local, fake_args, verdict):
    install(monkeypatch, Fake(**fake_args))
    assert check(folder, local=local)[0] == verdict


def test_local_uses_the_image_on_this_machine(monkeypatch, folder):
    fake = Fake()
    install(monkeypatch, fake)
    assert check(folder, local=True)[0] == "ready, image not pushed"
    assert fake.ran("docker", "image", "inspect") == [["docker", "image", "inspect", image_of(folder)]]
    assert fake.ran("docker", "manifest") == []
    assert all(c[c.index("--pull") + 1] == "never" for c in fake.ran("docker", "run"))


def test_gpu_problem_without_gpu_is_not_compared(monkeypatch, tmp_path):
    out = scaffold(tmp_path / "out", "--image-repo", IMAGE_REPO, "--hardware", "l40")
    fake = Fake()
    install(monkeypatch, fake)
    verdict, steps = check(out, local=True)
    assert verdict == "ready, image not pushed, score not compared"
    assert step(steps, "hardware").ok is True and step(steps, "score").ok is None
    assert "nvidia-smi" in step(steps, "score").detail and fake.ran("docker", "run") == []
    install(monkeypatch, Fake())
    assert check(out)[0] == "ready, score not compared"


def test_cpu_hardware_is_compared_without_a_gpu(monkeypatch, tmp_path):
    out = scaffold(tmp_path / "out", "--image-repo", IMAGE_REPO, "--hardware", "cpu-m8i-4vcpu-16gb")
    fake = Fake()
    install(monkeypatch, fake)
    assert check(out, local=True)[0] == "ready, image not pushed"
    assert len(fake.ran("docker", "run")) == 3


def test_unknown_hardware_is_not_ready(monkeypatch, tmp_path):
    out = scaffold(tmp_path / "out", "--image-repo", IMAGE_REPO, "--hardware", "nonsense")
    fake = Fake()
    install(monkeypatch, fake)
    verdict, steps = check(out, local=True)
    assert verdict == "not ready"
    assert step(steps, "hardware").ok is False and "nonsense" in step(steps, "hardware").detail
    assert step(steps, "image").ok is None and step(steps, "score").ok is None
    assert fake.ran("docker") == []


@pytest.mark.parametrize("name", ["a100-80gb-pcie", "l40", "l40s-a-16x64", "h100", "cpu"])
def test_hardware_profile_names_are_accepted(monkeypatch, tmp_path, name):
    out = scaffold(tmp_path / "out", "--image-repo", IMAGE_REPO, "--hardware", name)
    install(monkeypatch, Fake())
    assert step(check(out, local=True)[1], "hardware").ok is True


def test_missing_docker_is_named(monkeypatch, folder):
    install(monkeypatch, Fake(**{"docker": Ran(None, "", "", missing=True)}))
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready"
    assert step(steps, "image").ok is False and "docker is not installed" in step(steps, "image").detail
    install(monkeypatch, Fake(**{"docker version": Ran(1, "", "Cannot connect to the Docker daemon")}))
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready" and "Docker daemon" in step(steps, "image").detail


def test_missing_c3_and_a_rejected_login_are_named(monkeypatch, folder):
    fake = Fake(**{"c3": Ran(None, "", "", missing=True)})
    install(monkeypatch, fake)
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready" and "c3 is not installed" in step(steps, "c3 dry run").detail
    fake = Fake(**{"c3 whoami": Ran(1, "", "not logged in")})
    install(monkeypatch, fake)
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready" and "c3 login" in step(steps, "c3 dry run").detail
    assert fake.ran("c3", "swarm") == []


def test_dry_run_errors_are_shown(monkeypatch, folder):
    bad = Ran(1, json.dumps({"errors": ["unknown field 'timeoutz'"], "warnings": []}), "")
    install(monkeypatch, Fake(**{"c3 swarm start": bad}))
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready" and "unknown field 'timeoutz'" in step(steps, "c3 dry run").detail


def test_missing_image_says_how_to_build_it(monkeypatch, folder):
    install(monkeypatch, Fake(**{"docker image inspect": Ran(1, "[]", "No such image")}))
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready"
    assert f"docker build -t {image_of(folder)} {folder}/image" in step(steps, "image").detail
    install(monkeypatch, Fake(**{"docker manifest inspect": Ran(1, "", "no such manifest")}))
    verdict, steps = check(folder)
    assert verdict == "not ready" and "no such manifest" in step(steps, "image").detail


def test_image_in_evaluator_yaml_must_match_experiment_yaml(monkeypatch, folder):
    fake = Fake()
    install(monkeypatch, fake)
    text = (folder / "evaluator.yaml").read_text()
    (folder / "evaluator.yaml").write_text(text.replace(image_of(folder), "elsewhere/other:1"))
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready"
    # The first step compares every generated file with what experiment.yaml gives, so it catches this.
    assert "evaluator.yaml" in steps[0].detail and f"c3-scaffold compile {folder}" in steps[0].detail
    assert fake.ran("docker") == []


def test_wrong_direction_in_the_adapter_is_not_ready(monkeypatch, folder):
    generated = {"objectives": {"neg_combined_score": -0.25}, "status": "valid"}
    install(monkeypatch, Fake(generated=generated))
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready"
    assert step(steps, "score").ok is False and "neg_combined_score" in step(steps, "score").detail


def test_a_lower_metric_is_read_as_neg_and_its_sign_restored(monkeypatch, folder):
    e = load(folder / "experiment.yaml")
    e.problem["direction"].value, e.problem["direction"].status = "lower", "read"
    save(e, folder / "experiment.yaml")
    assert main(["compile", str(folder)]) == 0
    install(monkeypatch, Fake(originals=(0.25, 0.25), generated={"objectives": {"neg_combined_score": -0.25}}))
    assert check(folder, local=True)[0] == "ready, image not pushed"
    install(monkeypatch, Fake(originals=(0.25, 0.25), generated={"objectives": {"neg_combined_score": 0.25}}))
    assert check(folder, local=True)[0] == "not ready"


def test_a_failed_docker_run_gives_no_score(monkeypatch, folder):
    install(monkeypatch, Fake(**{"docker run": Ran(124, "", "Traceback ...")}))
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready" and "no score" in step(steps, "score").detail


def test_the_command_prints_one_line_per_step_and_the_verdict(monkeypatch, folder, capsys):
    install(monkeypatch, Fake())
    assert main(["check", "--local", str(folder)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 6 and lines[-1] == "verdict: ready, image not pushed"
    assert lines[0].startswith("unresolved fields") and " ok " in lines[0]
    assert lines[2].startswith("hardware") and " skipped " in lines[2]
    install(monkeypatch, Fake(**{"c3 whoami": Ran(1, "", "")}))
    assert main(["check", str(folder)]) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1] == "verdict: not ready"


def test_a_folder_that_is_not_a_swarm_folder_exits_2(monkeypatch, tmp_path, capsys):
    install(monkeypatch, Fake())
    assert main(["check", str(tmp_path)]) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "experiment.yaml" in err[0]


def test_repo_runs_that_time_out_and_no_generated_score_are_not_ready(monkeypatch, folder):
    fake = Fake(**{"docker run": Ran(None, "", "", timed_out=True)})
    install(monkeypatch, fake)
    verdict, steps = check(folder, local=True)
    assert verdict == "not ready" and step(steps, "score").ok is False
    assert len(fake.ran("docker", "run")) == 3


def test_one_repo_run_without_a_score_is_noisy_and_named(monkeypatch, folder):
    fake = Fake(originals=(0.25,))
    real = fake.__call__

    def second_repo_run_times_out(command, seconds, cwd=None):
        if command[:2] == ["docker", "run"] and check_module.GENERATED_SCORE not in command and not fake.originals:
            fake.calls.append(list(command))
            return Ran(None, "", "", timed_out=True)
        return real(command, seconds, cwd)
    install(monkeypatch, second_repo_run_times_out)
    verdict, steps = check(folder, local=True)
    assert verdict == "ready, image not pushed, score noisy, please compare"
    assert "repo's run 2 gave no score (timed out" in step(steps, "score").detail


@pytest.mark.parametrize("ran,ok", [
    (Ran(0, "{}", ""), False),
    (Ran(0, json.dumps({"errors": None}), ""), False),
    (Ran(0, json.dumps({"errors": [], "warnings": []}), ""), True),
    (Ran(1, json.dumps({"errors": []}), ""), False),
    (Ran(0, "[]", ""), False),
])
def test_dry_run_needs_exit_0_and_an_empty_errors_list(monkeypatch, folder, ran, ok):
    install(monkeypatch, Fake(**{"c3 swarm start": ran}))
    dry = step(check(folder, local=True)[1], "c3 dry run")
    assert dry.ok is ok, dry.detail
    if ran.stdout == "{}":
        assert "no errors list" in dry.detail


def test_both_sides_score_the_starter(monkeypatch, folder):
    fake = Fake()
    install(monkeypatch, fake)
    check(folder, local=True)
    repo_runs = [c for c in fake.ran("docker", "run") if check_module.GENERATED_SCORE not in c]
    assert len(repo_runs) == 2
    for c in repo_runs:
        script, evaluator, program, metric = c[c.index("-c") + 1:]
        assert evaluator == "/home/job/original/evaluator.py"
        assert program == "/home/job/starter/initial_program.py" and metric == "combined_score"
        assert 'shutil.copytree("/swarm/judge/original", "/home/job/original")' in script
        assert 'shutil.copytree("/swarm/starter", "/home/job/starter")' in script


KARPATHY = Path(__file__).parent / "fixtures" / "repos" / "karpathy_autoresearch"


def env_of(command: list[str]) -> dict[str, str]:
    return dict(command[i + 1].split("=", 1) for i, a in enumerate(command) if a == "-e")


def test_karpathy_repo_runs_keep_the_image_home_and_the_generated_run_gets_c3s(monkeypatch, tmp_path):
    out = tmp_path / "out"
    assert main([str(KARPATHY), "-o", str(out), "--image-repo", IMAGE_REPO, "--hardware", "cpu-m8i-4vcpu-16gb"]) == 0
    fake = Fake(originals=(0.9979, 0.9979), generated={"objectives": {"neg_val_bpb": -0.9979}, "status": "valid"})
    install(monkeypatch, fake)
    verdict, steps = check(out, local=True)
    assert verdict == "ready, image not pushed", steps
    runs = fake.ran("docker", "run")
    repo_runs = [c for c in runs if check_module.GENERATED_SCORE not in c]
    [generated] = [c for c in runs if check_module.GENERATED_SCORE in c]
    assert len(repo_runs) == 2
    for c in repo_runs:
        assert "HOME" not in env_of(c)
        assert env_of(c) == {"UV_OFFLINE": "1", "UV_FROZEN": "1", "UV_NO_SYNC": "1",
                             "UV_PROJECT_ENVIRONMENT": "/opt/problem/.venv", "UV_CACHE_DIR": "/tmp/uv-cache"}
        script_at = c.index(karpathy_framework.KARPATHY_SCORE)
        assert c[script_at - 2:script_at] == ["sh", "-c"]
        assert c[script_at + 1:] == ["sh", "uv run train.py", "val_bpb", "train.py"]     # as program.md writes it
    assert env_of(generated) == {"HOME": "/home/job"}


def test_karpathy_score_is_read_with_grep_and_tail():
    script = karpathy_framework.KARPATHY_SCORE
    assert 'grep "^$metric:"' in script and "tail -n 1" in script and 'sh -c "$run"' in script
    assert "last_metric" not in script


# --- Docker: the real check on circle_packing -----------------------------------------------------------------------

@pytest.fixture(scope="session")
def built(tmp_path_factory) -> Path:
    """circle_packing scaffolded with phase 1's config, and its image built with the command REPORT.md prints."""
    out = scaffold(tmp_path_factory.mktemp("cp") / "out", "--image-repo", IMAGE_REPO)
    command = re.search(r"^\s*(docker build -t \S+ \S+)$", (out / "REPORT.md").read_text(), re.M).group(1)
    ran = run_command(command.split(), seconds=1800)
    assert ran.code == 0, ran.stderr[-2000:]
    return out


def copy_of(built: Path, tmp_path: Path) -> Path:
    # The copy keeps the image name: it is set from the files of image/, which are copied unchanged.
    out = tmp_path / "out"
    shutil.copytree(built, out)
    return out


@pytest.mark.docker
@pytest.mark.c3
def test_circle_packing_end_to_end(built, tmp_path, capsys):
    out = copy_of(built, tmp_path)
    assert main(["check", "--local", str(out)]) == 0
    printed = capsys.readouterr().out
    print(printed)                  # kept for the report: `pytest -rP` shows it
    assert printed.strip().splitlines()[-1] == "verdict: ready, image not pushed"
    assert re.search(r"^score +ok +match", printed, re.M), printed


@pytest.mark.docker
@pytest.mark.c3
def test_wrong_adapter_is_caught(built, tmp_path):
    out = copy_of(built, tmp_path)
    # judge/config.json is a generated file, which check's first step compares, so the adapter's code is broken
    # instead: it reads every metric as lower-is-better.
    common = (out / "judge" / "common.py").read_text()
    assert common.count('config["direction"] == "higher"') == 2
    (out / "judge" / "common.py").write_text(common.replace('config["direction"] == "higher"',
                                                            'config["direction"] == "lower"'))
    verdict, steps = check(out, local=True)
    detail = step(steps, "score").detail
    print(detail)
    assert verdict == "not ready" and step(steps, "score").ok is False
    found = re.findall(r"\d+\.\d+", detail)
    assert len(found) >= 3 and "neg_combined_score" in detail, detail   # both repo scores and the generated one


@pytest.mark.docker
@pytest.mark.c3
def test_both_sides_read_the_edited_starter(built, tmp_path, capsys):
    out = copy_of(built, tmp_path)
    program = out / "starter" / "initial_program.py"
    text = program.read_text()
    assert text.count("radii = compute_max_radii(centers)\n") == 1
    smaller = text.replace("radii = compute_max_radii(centers)\n", "radii = compute_max_radii(centers) * 0.5\n")
    program.write_text(smaller)
    verdict, steps = check(out, local=True)
    detail = step(steps, "score").detail
    print(detail)
    assert verdict == "ready, image not pushed", detail
    scores = [float(x) for x in re.findall(r"\d+\.\d+", detail)]
    assert len(scores) == 3 and len(set(scores)) == 1, detail
    assert not math.isclose(scores[0], 0.36423689449571406, rel_tol=1e-6), detail


# --- Docker: the real check on a small made-up Karpathy-style repo --------------------------------------------------

TINY = {
    "program.md": (
        "# tiny autoresearch\n\n"
        "1. Prepare the data once: `uv run prepare.py`.\n"
        "2. Read the in-scope files:\n"
        "   - `prepare.py` — writes the data to ~/.cache/tiny. Do not modify.\n"
        "   - `train.py` — the file you modify.\n\n"
        "Run the experiment: `uv run train.py > run.log 2>&1`\n\n"
        "Read out the result: `grep \"^val_loss:\" run.log`\n\n"
        "The goal is simple: get the lowest val_loss.\n\n"
        "If a run exceeds 2 minutes, kill it and treat it as a failure.\n\n"
        "Log every run to results.tsv. LOOP FOREVER.\n"),
    "pyproject.toml": '[project]\nname = "tiny"\nversion = "0.1.0"\nrequires-python = ">=3.10"\ndependencies = []\n',
    "prepare.py": ("import os\n"
                   "folder = os.path.join(os.path.expanduser('~'), '.cache', 'tiny')\n"
                   "os.makedirs(folder, exist_ok=True)\n"
                   "open(os.path.join(folder, 'data.txt'), 'w').write('0.125')\n"),
    "train.py": ("import os\n"
                 "data = open(os.path.join(os.path.expanduser('~'), '.cache', 'tiny', 'data.txt')).read()\n"
                 "print('training on', data)\n"
                 "print('---')\n"
                 "print(f'val_loss:          {float(data) * 3:.6f}')\n"),
}


@pytest.mark.docker
@pytest.mark.c3
def test_small_karpathy_repo_end_to_end(tmp_path, capsys):
    repo = tmp_path / "tiny"
    repo.mkdir()
    for name, text in TINY.items():
        (repo / name).write_text(text, encoding="utf-8")
    out = tmp_path / "out"
    assert main([str(repo), "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    capsys.readouterr()
    command = re.search(r"^\s*(docker build -t \S+ \S+)$", (out / "REPORT.md").read_text(), re.M).group(1)
    ran = run_command(command.split(), seconds=1800)
    assert ran.code == 0, ran.stderr[-2000:]
    assert main(["check", "--local", str(out)]) == 0
    printed = capsys.readouterr().out
    print(printed)                  # kept for the report: `pytest -rP` shows it
    verdict = printed.strip().splitlines()[-1].removeprefix("verdict: ")
    assert verdict == "ready, image not pushed"
    assert re.search(r"^score +ok +match: repo's evaluator 0.375, 0.375; generated 0.375", printed, re.M), printed


# --- CORAL ----------------------------------------------------------------------------------------------------------

CORAL = Path(__file__).parent / "fixtures" / "repos" / "coral"
CORAL_ARGS = [str(CORAL), "--task", "examples/circle_packing"]


def test_coral_repo_run_is_corals_own_subprocess_grader(monkeypatch, tmp_path):
    from c3_scaffold.frameworks import coral as coral_framework
    out = tmp_path / "out"
    assert main([*CORAL_ARGS, "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    run = coral_framework.FRAMEWORK.repo_run(load(out / "experiment.yaml"))
    script = run.command[run.command.index("-c") + 1]
    assert "SubprocessGrader(" in script and "/swarm/starter/repo" in script and "/swarm/judge/private" in script
    assert "entry.py" not in script and "common.py" not in script and "coral_entry" not in script
    grader = json.loads(run.command[-2])
    assert grader == {"entrypoint": "circle_packing_grader.grader:Grader", "timeout": 600,
                      "args": {"program_file": "initial_program.py"}, "private": [], "direction": "maximize"}
    assert json.loads((out / "judge" / "config.json").read_text())["grader"] == grader
    fake = Fake(generated={"objectives": {"score": 0.25}, "status": "valid"})
    install(monkeypatch, fake)
    verdict, steps = check(out, local=True)
    assert verdict == "ready, image not pushed", steps
    runs = fake.ran("docker", "run")
    assert len(runs) == 3 and sum(script in c for c in runs) == 2


@pytest.mark.docker
@pytest.mark.c3
def test_coral_circle_packing_end_to_end(tmp_path, capsys):
    out = tmp_path / "out"
    assert main([*CORAL_ARGS, "-o", str(out), "--image-repo", IMAGE_REPO]) == 0
    capsys.readouterr()
    command = re.search(r"^\s*(docker build -t \S+ \S+)$", (out / "REPORT.md").read_text(), re.M).group(1)
    ran = run_command(command.split(), seconds=3600)
    assert ran.code == 0, ran.stderr[-2000:]
    assert main(["check", "--local", str(out)]) == 0
    printed = capsys.readouterr().out
    print(printed)                  # kept for the report: `pytest -rP` shows it
    assert printed.strip().splitlines()[-1] == "verdict: ready, image not pushed"
    assert re.search(r"^score +ok +match", printed, re.M), printed
