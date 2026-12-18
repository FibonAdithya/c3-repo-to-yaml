"""Everything that c3-scaffold does differently for a Karpathy-style task (a program.md that drives a training run):
the reader, the folder layout, the values of judge/config.json, the image, the TASK.md lines, the command that `check`
runs to get the repo's own score, and the known gaps in REPORT.md."""
import posixpath
import re
import shlex
import tomllib
from typing import Callable

from c3_scaffold.deps import HOME, dockerfile
from c3_scaffold.frameworks import (COMMON_REQUIRED, KEY, UNRESOLVED, Framework, RepoRun, editable_from_original,
                                     plain_image, problem_value, value)
from c3_scaffold.model import Experiment, ExperimentError
from c3_scaffold.readers.karpathy import adapter_command, hand_command_problem, read_karpathy

PRINTED_SCORE_GAP = ("The score is the last `<metric>: <number>` line that the training prints, so it is printed by code "
                     "the agent edits, and an agent could print a false one. That is how the original framework works.")


def _karpathy_layout(e: Experiment, task_files: dict[str, bytes]) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """program.md tells the agent to read the other files, so agents get the whole problem folder too."""
    return dict(task_files), dict(task_files)


def _has_project(original: Callable[[str], bytes | None]) -> bool:
    """A pyproject.toml with a [project] table, which `uv sync` can install."""
    data = original("pyproject.toml")
    try:
        return data is not None and isinstance(tomllib.loads(data.decode("utf-8")).get("project"), dict)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return False


def _prepare_args(e: Experiment, project: bool) -> list[str] | None:
    prepare = e.problem.get("prepare_command")
    if prepare is None or prepare.status == "unresolved":
        return None
    if re.search(r"[\r\n]", str(prepare.value)):
        raise ExperimentError("problem.prepare_command holds a line break; it becomes one RUN line of the Dockerfile, "
                              "so write it on one line.")
    return adapter_command(str(prepare.value), project=project)


def _karpathy_image(e: Experiment, original: Callable[[str], bytes | None]) -> dict[str, bytes]:
    """With a project or a prepare command: the Dockerfile and a copy of every file it copies, so that the image's
    hash covers them. Otherwise the plain pip image."""
    deps = e.problem.get("dependencies")
    if deps is None or deps.status == "unresolved":
        return {}
    project = _has_project(original)
    prepare = _prepare_args(e, project)
    if not project and prepare is None:
        return plain_image(e, original)
    protected = e.problem.get("protected")
    names = (["pyproject.toml", "uv.lock"] if project else []) + \
        (list(protected.value) if protected is not None and protected.status != "unresolved" else [])
    copied = {n: original(n) for n in dict.fromkeys(posixpath.normpath(n) for n in names)}
    copied = {n: data for n, data in copied.items() if data is not None}
    text = dockerfile(list(deps.value), project=project, prepare=shlex.join(prepare) if prepare else None,
                      files=list(copied))
    return {"Dockerfile": text.encode(), **copied}


def _karpathy_config(e: Experiment, original: Callable[[str], bytes | None]) -> dict:
    """The run command as the argument list the adapter runs, and the image's HOME when our Dockerfile sets one."""
    project = _has_project(original)
    command = value(e.problem.get("run_command"))
    args = adapter_command(command, project=project) if command != UNRESOLVED else None
    return {"command": args if args is not None else UNRESOLVED,
            "home": HOME if project or _prepare_args(e, project) is not None else None}


def _karpathy_compile_check(e: Experiment, out) -> None:
    """compile applies the reader's command rules to the run command, which the user may have set by hand."""
    command = e.problem.get("run_command")
    if command is None or command.status == "unresolved":
        return
    problem = hand_command_problem(str(command.value))
    if problem is not None:
        raise ExperimentError(f"problem.run_command is {command.value!r}; the evaluator runs it as an argument list "
                              f"without a shell and reads its output itself, and {problem}. Write the command alone, "
                              "for example `uv run train.py`. Nothing was changed.")


def _karpathy_header(e: Experiment) -> str:
    return (f"- The evaluator runs the training (`{value(e.problem.get('run_command'))}`) on its own machine and reads "
            "the score\n  from its output. Do not run the training command yourself: edit, then submit, and the "
            "evaluator trains\n  and scores your change.\n")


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


def _karpathy_command(e: Experiment) -> RepoRun:
    """The data was prepared under the image's HOME, so this run keeps it; the generated run gets c3's HOME and the
    adapter sets the image's HOME for the training, as on c3."""
    return RepoRun(["sh", "-c", KARPATHY_SCORE, "sh", str(problem_value(e, "run_command")),
                    str(problem_value(e, "metric")),
                    *[posixpath.normpath(str(p)) for p in problem_value(e, "editable")]], dict(KARPATHY_ENV), False)


def _karpathy_notes(e: Experiment) -> list[str]:
    gaps = [PRINTED_SCORE_GAP]
    metric, direction = e.problem.get("metric"), e.problem.get("direction")
    if (metric is not None and direction is not None and metric.status == "read"
            and direction.status == "read" and re.fullmatch(r".+\.md:\d+", metric.source)):
        # The agreement rule cannot tell a primary metric from a secondary one when only the secondary is bound.
        gaps.append(f"The metric {metric.value} and the direction {direction.value} come from the sentence at "
                    f"{metric.source}; read that line before a paid run.")
    return gaps


FRAMEWORK = Framework(
    name="karpathy", adapter="karpathy_entry.py", read=read_karpathy, layout=_karpathy_layout,
    judge_config=_karpathy_config, image=_karpathy_image, header=_karpathy_header, repo_run=_karpathy_command,
    report_notes=_karpathy_notes, compile_check=_karpathy_compile_check,
    starter_files=editable_from_original, required=COMMON_REQUIRED + ("run_command",))
