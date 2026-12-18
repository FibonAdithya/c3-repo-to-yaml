"""`c3-scaffold check <folder>`: decide whether a swarm folder is ready to run.

The steps run in order, and a failed step stops the later ones: no field is unresolved; c3's dry run accepts the
folder; the hardware is one that `c3 list --all` names; the image exists; the generated evaluator gives the starter the
score that the repo's own evaluator gives it. This is the only command that runs repo code, and it runs it only inside
`docker run`, with no network, a read-only root file system and c3's HOME (a Karpathy-style repo's own run keeps
the image's HOME, where its data was prepared).

Every external command goes through `run_command`. It never uses `subprocess.run(timeout=...)`: on a timeout it kills
the one process it started and collects what is left. Each `docker run` also has its own time limit inside the
container, so a stuck evaluation ends without a signal from this side.
"""
import json
import math
import posixpath
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

from c3_scaffold import report
from c3_scaffold.model import Experiment, ExperimentError, load
from c3_scaffold.yamlio import load_all

EXPERIMENT = "experiment.yaml"
STEPS = ("unresolved fields", "c3 dry run", "hardware", "image", "score")
RELATIVE = 1e-6                 # the relative tolerance of a score comparison
KEY = "c3_scaffold_score"       # the key of the JSON line that each `docker run` prints last
C3_SECONDS = 300                # a c3 command: whoami, the dry run, list
DOCKER_SECONDS = 120            # a docker command that runs no repo code
CONTAINER_EXTRA = 60            # seconds a container may run beyond the task's timeout
HOST_EXTRA = 600                # seconds `docker run` may take beyond the container's own limit (start, a pull)


@dataclass
class Step:
    name: str
    ok: bool | None             # None means skipped
    detail: str


@dataclass
class Ran:
    code: int | None            # None when the command timed out or is not installed
    stdout: str
    stderr: str
    timed_out: bool = False
    missing: bool = False       # the program is not on the PATH


def run_command(command: list[str], seconds: int, cwd: Path | None = None) -> Ran:
    """Run `command` with no input and return its exit code and output. After `seconds` it is killed and reported as
    timed out."""
    try:
        proc = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return Ran(None, "", "", missing=True)
    try:
        out, err = proc.communicate(timeout=seconds)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
        return Ran(None, out or "", err or "", timed_out=True)
    return Ran(proc.returncode, out, err)


def _tail(ran: Ran, limit: int = 300) -> str:
    text = " ".join((ran.stderr.strip() or ran.stdout.strip()).split())
    return text[-limit:] if text else f"exit {ran.code}"


def _failure(name: str, ran: Ran, seconds: int) -> str:
    if ran.missing:
        return f"{name} is not installed (not on the PATH)"
    if ran.timed_out:
        return f"`{name}` did not finish within {seconds} s and was stopped"
    return f"`{name}` failed: {_tail(ran)}"


def last_json(stdout: str) -> tuple[bool, object]:
    """(True, value) for the last line that is a JSON object with the key KEY, else (False, None)."""
    for line in reversed(stdout.splitlines()):
        try:
            doc = json.loads(line)
        except ValueError:
            continue
        if isinstance(doc, dict) and KEY in doc:
            return True, doc[KEY]
    return False, None


def _finite(x) -> float | None:
    if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
        return None
    return float(x)


def _shown(x) -> str:
    return "no score" if _finite(x) is None else repr(float(x))


def compare(original: list[float | None], generated: float | None) -> tuple[str, str]:
    """"match", "differs" or "noisy", and a text with every score. The tolerance is relative, RELATIVE."""
    runs, gen = [_finite(x) for x in original], _finite(generated)
    text = f"repo's evaluator {', '.join(_shown(x) for x in original)}; generated {_shown(generated)}"
    if all(x is None for x in runs):
        return "differs", (f"{text}. The repo's evaluator gave the starter no score, which shows nothing about the "
                           "adapter.")
    if gen is None:
        return "differs", f"{text}. The generated evaluator gave the starter no score, so the adapter is broken."
    if any(x is None for x in runs) or not all(math.isclose(x, runs[0], rel_tol=RELATIVE, abs_tol=0.0) for x in runs):
        return "noisy", f"{text}. The repo's own runs differ, so compare the scores by hand."
    if gen is not None and all(math.isclose(gen, x, rel_tol=RELATIVE, abs_tol=0.0) for x in runs):
        return "match", text
    return "differs", f"{text}. The generated evaluator does not reproduce the repo's score."


# --- Reading the folder ---------------------------------------------------------------------------------------------

def _evaluator_spec(folder: Path) -> dict:
    try:
        docs = load_all((folder / "evaluator.yaml").read_text(encoding="utf-8"))
        spec = docs[0]["spec"]
        if not isinstance(spec, dict):
            raise TypeError
        return spec
    except (OSError, UnicodeDecodeError, yaml.YAMLError, IndexError, KeyError, TypeError):
        raise ExperimentError(f"{folder}/evaluator.yaml is missing or does not load; run "
                              f"`c3-scaffold compile {folder}`.") from None


def _value(e: Experiment, name: str):
    f = e.problem.get(name)
    return None if f is None else f.value


def _stale(what: str, written, wanted, folder: Path) -> str:
    return (f"evaluator.yaml names the {what} {written!r} but experiment.yaml says {wanted!r}; run "
            f"`c3-scaffold compile {folder}`")


# --- The steps ------------------------------------------------------------------------------------------------------

def _unresolved(e: Experiment, folder: Path) -> Step:
    reasons = report.not_ready(e, folder)
    if reasons:
        return Step(STEPS[0], False, "; ".join(r.replace("`", "") for r in reasons))
    return Step(STEPS[0], True, "every field is settled")


def _dry_run(folder: Path) -> Step:
    who = run_command(["c3", "whoami"], C3_SECONDS)
    if who.missing:
        return Step(STEPS[1], False, "c3 is not installed (not on the PATH)")
    if who.code != 0:
        return Step(STEPS[1], False, f"`c3 whoami` failed, so there is no valid c3 login; run `c3 login` "
                                     f"({_tail(who) if not who.timed_out else 'timed out'})")
    ran = run_command(["c3", "swarm", "start", "swarm.yaml", "--dry-run", "--json"], C3_SECONDS, cwd=folder)
    try:
        doc = json.loads(ran.stdout)
    except ValueError:
        doc = None
    if not isinstance(doc, dict):
        return Step(STEPS[1], False, _failure("c3 swarm start --dry-run", ran, C3_SECONDS))
    errors, warnings = doc.get("errors"), doc.get("warnings")
    if not isinstance(errors, list):
        return Step(STEPS[1], False, f"c3's answer to the dry run has no errors list: {_tail(ran)}")
    if ran.code != 0 or errors:
        return Step(STEPS[1], False, "; ".join(str(x) for x in errors) or _failure("c3 swarm start", ran, C3_SECONDS))
    warnings = warnings if isinstance(warnings, list) else []
    return Step(STEPS[1], True, "accepted" + (f"; warnings: {'; '.join(str(w) for w in warnings)}" if warnings else ""))


def _hardware(e: Experiment, spec: dict, folder: Path) -> tuple[Step, bool]:
    """The step, and whether the hardware needs a GPU."""
    name, wanted = spec.get("hardware"), _value(e, "hardware")
    if name != wanted:
        return Step(STEPS[2], False, _stale("hardware", name, wanted, folder)), False
    if name is None:
        return Step(STEPS[2], None, "no hardware is set, so c3 runs the evaluator on its default machine"), False
    ran = run_command(["c3", "list", "--all", "--json"], C3_SECONDS)
    try:
        classes = json.loads(ran.stdout)["hardware"]
        kinds = {str(p.get(key)): str(p.get("hardware_kind"))
                 for c in classes for p in [c, *c.get("profiles", [])]
                 for key in ("hardware_class", "hardware_profile", "gpu_profile") if p.get(key)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return Step(STEPS[2], False, _failure("c3 list --all --json", ran, C3_SECONDS)), False
    if ran.code != 0:
        return Step(STEPS[2], False, _failure("c3 list --all --json", ran, C3_SECONDS)), False
    if str(name) not in kinds:
        known = ", ".join(sorted({str(c.get("hardware_class")) for c in classes}))
        return Step(STEPS[2], False, f"{name!r} is not a hardware name in `c3 list --all`; its classes are {known}, "
                                     "and each class lists its profiles"), False
    return Step(STEPS[2], True, f"{name} ({kinds[str(name)]})"), kinds[str(name)] != "cpu"


def _image(e: Experiment, spec: dict, folder: Path, local: bool) -> Step:
    image, wanted = spec.get("image"), _value(e, "image")
    if image != wanted:
        return Step(STEPS[3], False, _stale("image", image, wanted, folder))
    daemon = run_command(["docker", "version", "--format", "{{.Server.Version}}"], DOCKER_SECONDS)
    if daemon.missing:
        return Step(STEPS[3], False, "docker is not installed (not on the PATH)")
    if daemon.code != 0:
        return Step(STEPS[3], False, f"the Docker daemon does not answer: {_tail(daemon)}")
    if local:
        ran = run_command(["docker", "image", "inspect", str(image)], DOCKER_SECONDS)
        if ran.code == 0:
            return Step(STEPS[3], True, f"{image} is on this machine; it still has to be pushed")
        how = (f"docker build -t {image} {folder}/image" if (folder / "image" / "Dockerfile").is_file()
               else f"docker pull {image}")
        return Step(STEPS[3], False, f"{image} is not on this machine; get it with `{how}`")
    ran = run_command(["docker", "manifest", "inspect", str(image)], DOCKER_SECONDS)
    if ran.code == 0:
        return Step(STEPS[3], True, f"{image} is in its registry")
    why = _failure("docker manifest inspect", ran, DOCKER_SECONDS)
    return Step(STEPS[3], False, f"{image} is not in its registry ({why}); build and push it as REPORT.md says")


# --- The score ------------------------------------------------------------------------------------------------------

# The repo's own OpenEvolve evaluator, from a pristine copy of judge/original/, on the program in a copy of starter/:
# the program the agents start from, which the generated evaluator scores too.
OPENEVOLVE_SCORE = """\
import asyncio, importlib, inspect, json, math, os, shutil, sys
evaluator, program, metric = sys.argv[1:4]
shutil.copytree("/swarm/judge/original", "/home/job/original")
shutil.copytree("/swarm/starter", "/home/job/starter")
os.chdir("/home/job/original")
sys.path.insert(0, os.path.dirname(evaluator))
module = importlib.import_module(os.path.splitext(os.path.basename(evaluator))[0])
returned = module.evaluate(program)
if inspect.isawaitable(returned):
    async def wait(awaitable):
        return await awaitable
    returned = asyncio.run(wait(returned))
metrics = returned if isinstance(returned, dict) else getattr(returned, "metrics", {})
value = metrics.get(metric)
try:
    score = None if isinstance(value, bool) else float(value)
except (TypeError, ValueError):
    score = None
print(json.dumps({"%s": score}))
""" % KEY

# The generated evaluator, loaded as c3 loads it, on a copy of starter/.
GENERATED_SCORE = """\
import importlib.util, json, os, shutil
shutil.copytree("/swarm/judge", "/home/job/judge")
shutil.copytree("/swarm/starter", "/home/job/starter")
os.chdir("/home/job/judge")
spec = importlib.util.spec_from_file_location("entry", "/home/job/judge/entry.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(json.dumps({"%s": module.evaluate("/home/job/starter")}))
""" % KEY


# The repo's own Karpathy-style run, as program.md writes it, through the shell: in a writable copy of judge/original/
# with the starter's editable files over it. The metric is read as program.md reads it, with grep and tail -n 1, and
# printed as our JSON line. Arguments: the run command, the metric, then the editable paths.
KARPATHY_SCORE = """\
set -u
run=$1; metric=$2; shift 2
mkdir -p /home/job/work
cp -R /swarm/judge/original/. /home/job/work/
for p in "$@"; do
  rm -rf "/home/job/work/$p"
  mkdir -p "$(dirname "/home/job/work/$p")"
  cp -R "/swarm/starter/$p" "/home/job/work/$p"
done
cd /home/job/work
sh -c "$run" > /home/job/run.log 2>&1
echo "the run exited with code $?; its last lines:" >&2
tail -n 20 /home/job/run.log >&2
value=$(grep "^$metric:" /home/job/run.log | tail -n 1 | sed "s/^[^:]*:[[:space:]]*//")
printf '{"%%s": %%s}\\n' "%s" "${value:-null}"
""" % KEY
# The repo's command may be `uv run ...`. The run has no network, so uv must use the image's environment as it is.
KARPATHY_ENV = {"UV_OFFLINE": "1", "UV_FROZEN": "1", "UV_NO_SYNC": "1",
                "UV_PROJECT_ENVIRONMENT": "/opt/problem/.venv", "UV_CACHE_DIR": "/tmp/uv-cache"}


@dataclass
class RepoRun:
    """The container command that prints the repo's own score on the starter, and how to run it."""
    command: list[str]
    env: dict[str, str]
    c3_home: bool               # run with c3's HOME (/home/job); False keeps the image's own HOME


def _openevolve_command(e: Experiment) -> RepoRun:
    return RepoRun(["python", "-c", OPENEVOLVE_SCORE,
                    posixpath.join("/home/job/original", str(_value(e, "evaluator"))),
                    posixpath.join("/home/job/starter", str(_value(e, "submit"))), str(_value(e, "metric"))], {}, True)


def _karpathy_command(e: Experiment) -> RepoRun:
    """The data was prepared under the image's HOME, so this run keeps it; the generated run gets c3's HOME and the
    adapter sets the image's HOME for the training, as on c3."""
    return RepoRun(["sh", "-c", KARPATHY_SCORE, "sh", str(_value(e, "run_command")), str(_value(e, "metric")),
                    *[posixpath.normpath(str(p)) for p in _value(e, "editable")]], dict(KARPATHY_ENV), False)


# framework -> the repo's own run. CORAL comes later.
REPO_SCORE = {"openevolve": _openevolve_command, "karpathy": _karpathy_command}


def docker_run(folder: Path, image: str, command: list[str], seconds: int, local: bool, gpu: bool, *,
               env: dict[str, str] | None = None, c3_home: bool = True) -> list[str]:
    variables = {**({"HOME": "/home/job"} if c3_home else {}), **(env or {})}
    return ["docker", "run", "--rm", "--init", "--network", "none", "--read-only",
            "--tmpfs", "/tmp:rw,exec", "--tmpfs", "/home/job:rw,exec",
            *[a for name, value in variables.items() for a in ("-e", f"{name}={value}")],
            "--mount", f"type=bind,source={folder},target=/swarm,readonly",
            *(["--pull", "never"] if local else []), *(["--gpus", "all"] if gpu else []),
            image, "timeout", "-k", "10", str(seconds), *command]


def _score_of(ran: Ran, label: str) -> tuple[object, str]:
    """The value of the last KEY line, and a note that names the run `label` when it gave none."""
    found, value = last_json(ran.stdout)
    if ran.code == 0 and found:
        return value, ""
    why = "timed out" if ran.timed_out else f"exit {ran.code}" if ran.code != 0 else "printed no result"
    return None, f"{label} gave no score ({why}: {_tail(ran, 200)})"


def _score(e: Experiment, spec: dict, folder: Path, local: bool, gpu: bool) -> tuple[Step, str]:
    """The step, and the verdict's qualifier ("" for none)."""
    if e.framework not in REPO_SCORE:
        return Step(STEPS[4], False, f"comparing scores for {e.framework} is not built yet"), ""
    if gpu:
        smi = run_command(["nvidia-smi"], DOCKER_SECONDS)
        if smi.code != 0:
            why = "is not installed" if smi.missing else "failed"
            return Step(STEPS[4], None, f"the hardware needs a GPU and nvidia-smi {why} here, so the scores were not "
                                        "compared"), "score not compared"
    inside = int(_value(e, "timeout_seconds")) + CONTAINER_EXTRA

    def run(command: list[str], env: dict[str, str] | None = None, c3_home: bool = True) -> Ran:
        return run_command(docker_run(folder, spec["image"], command, inside, local, gpu, env=env, c3_home=c3_home),
                           inside + HOST_EXTRA)

    repo = REPO_SCORE[e.framework](e)
    originals = [_score_of(run(repo.command, repo.env, repo.c3_home), f"repo's run {i}") for i in (1, 2)]
    generated, note = _score_of(run(["python", "-c", GENERATED_SCORE]), "the generated run")
    metric, lower = str(_value(e, "metric")), _value(e, "direction") == "lower"
    name = "neg_" + metric if lower else metric
    objectives = generated.get("objectives") if isinstance(generated, dict) else None
    raw = objectives.get(name) if isinstance(objectives, dict) else None
    value = -raw if lower and _finite(raw) is not None else raw
    verdict, text = compare([v for v, _ in originals], value)
    if _finite(value) is None:
        text += f" The generated evaluator returned no {name}: objectives {json.dumps(objectives)}"
        if isinstance(generated, dict):
            text += f", status {generated.get('status')!r}"
    notes = "; ".join(n for n in [*(n for _, n in originals), note] if n)
    detail = f"{verdict}: {text}" + (f" ({notes})" if notes else "")
    if verdict == "match":
        return Step(STEPS[4], True, detail), ""
    if verdict == "noisy":
        return Step(STEPS[4], True, detail), "score noisy, please compare"
    return Step(STEPS[4], False, detail), ""


# --- The command ----------------------------------------------------------------------------------------------------

def _run_steps(e: Experiment, spec: dict, folder: Path, local: bool) -> tuple[list[Step], list[str]]:
    """The steps up to and including the first that fails, and the verdict's qualifiers."""
    qualifiers = ["image not pushed"] if local else []
    steps = [_unresolved(e, folder)]
    if steps[-1].ok is False:
        return steps, qualifiers
    steps.append(_dry_run(folder))
    if steps[-1].ok is False:
        return steps, qualifiers
    hardware, gpu = _hardware(e, spec, folder)
    steps.append(hardware)
    if hardware.ok is False:
        return steps, qualifiers
    steps.append(_image(e, spec, folder, local))
    if steps[-1].ok is False:
        return steps, qualifiers
    score, qualifier = _score(e, spec, folder, local, gpu)
    steps.append(score)
    return steps, qualifiers + ([qualifier] if qualifier else [])


def check(folder: Path, *, local: bool = False) -> tuple[str, list[Step]]:
    """The verdict and the steps. Raises ExperimentError when `folder` is not a swarm folder."""
    folder = Path(folder).absolute()
    if not (folder / EXPERIMENT).is_file():
        raise ExperimentError(f"{folder} is not a swarm folder: it has no {EXPERIMENT}.")
    e = load(folder / EXPERIMENT)
    spec = _evaluator_spec(folder)
    steps, qualifiers = _run_steps(e, spec, folder, local)
    steps += [Step(name, None, "not run, because an earlier step failed") for name in STEPS[len(steps):]]
    if any(s.ok is False for s in steps):
        return "not ready", steps
    return ", ".join(["ready", *qualifiers]), steps


def format_steps(steps: list[Step], verdict: str) -> str:
    states = {True: "ok", False: "failed", None: "skipped"}
    width = max(len(name) for name in STEPS)
    lines = [f"{s.name:<{width}} {states[s.ok]:<7} {' '.join(s.detail.split())}" for s in steps]
    return "\n".join([*lines, f"verdict: {verdict}"])

