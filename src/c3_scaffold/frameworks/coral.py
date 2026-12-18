"""Everything that c3-scaffold does differently for a CORAL task: the reader, the folder layout (the workspace as one
folder `repo`, the grader package, the private files), the values of judge/config.json, the image that installs CORAL
and the grader, the TASK.md lines, the command that `check` runs to get the repo's own score, and the known gaps."""
import json
import posixpath

from c3_scaffold.deps import dockerfile
from c3_scaffold.frameworks import KEY, UNRESOLVED, Files, Framework, RepoRun, problem_value, value
from c3_scaffold.model import Experiment
from c3_scaffold.readers.coral import GRADER, read_coral

DIRECTIONS = {"higher": "maximize", "lower": "minimize"}


def _list(e: Experiment, name: str) -> list[str]:
    f = e.problem.get(name)
    return [posixpath.normpath(str(p)) for p in f.value] if f is not None and f.status != "unresolved" \
        and isinstance(f.value, list) else []


def _inside(path: str, folder: str) -> bool:
    return folder == "." or path == folder or path.startswith(folder + "/")


def _under(files: dict[str, bytes], folder: str, private: list[str]) -> dict[str, bytes]:
    """The files below `folder` (relative to the task folder), by path relative to it, without private files."""
    prefix = "" if folder == "." else folder + "/"
    return {k[len(prefix):]: v for k, v in files.items()
            if k.startswith(prefix) and not any(_inside(k, p) for p in private)}


def _repo(e: Experiment, files: dict[str, bytes]) -> dict[str, bytes]:
    """The workspace as CORAL builds it: the first folder, then each later one (seed/) copied over it, where a folder
    of the later one replaces the folder of the same name and a file replaces the file (coral/workspace/repo.py)."""
    private = _list(e, "private")
    repo: dict[str, bytes] = {}
    for i, folder in enumerate(_list(e, "workspace")):
        layer = _under(files, folder, private)
        replaced = {k.split("/")[0] for k in layer if "/" in k}
        if i > 0:
            repo = {k: v for k, v in repo.items() if k.split("/")[0] not in replaced}
        repo.update(layer)
    return repo


def _package(e: Experiment) -> bool:
    f = e.problem.get("grader_package")
    return f is not None and f.status != "unresolved" and f.value == GRADER


def _coral_layout(e: Experiment, task_files: dict[str, bytes]) -> tuple[dict[str, bytes], dict[str, bytes]]:
    repo = {f"repo/{k}": v for k, v in _repo(e, task_files).items()}
    grader = {f"{GRADER}/{k}": v for k, v in _under(task_files, GRADER, _list(e, "private")).items()} \
        if _package(e) else {}
    return {**repo, **grader}, dict(repo)


def _coral_private(e: Experiment, task_files: dict[str, bytes]) -> dict[str, bytes]:
    """Each grader.private entry under judge/private/<its name>, as CORAL copies it to .coral/private/."""
    out: dict[str, bytes] = {}
    for entry in _list(e, "private"):
        name = posixpath.basename(entry)
        for k, v in task_files.items():
            if k == entry:
                out[f"private/{name}"] = v
            elif k.startswith(entry + "/"):
                out[f"private/{name}/{k[len(entry) + 1:]}"] = v
    return out


def _coral_folders(e: Experiment) -> list[str]:
    return [f for f in _list(e, "workspace") if f == ".." or f.startswith("../")]


def grader_section(e: Experiment) -> dict:
    """The `grader` keys that build CORAL's GraderConfig in the adapter and in check's own run."""
    direction = value(e.problem.get("direction"))
    return {"entrypoint": value(e.problem.get("evaluator")), "timeout": value(e.problem.get("timeout_seconds")),
            "args": value(e.problem.get("grader_args")), "private": _list(e, "private"),
            "direction": DIRECTIONS.get(direction, UNRESOLVED)}


def task_section(e: Experiment) -> dict:
    """CORAL's Task: id and name are task.name, as CORAL's grader daemon sets them. The description is our
    instructions (task.description and task.tips)."""
    name = value(e.problem.get("task_name"))
    return {"id": name, "name": name, "description": value(e.problem.get("instructions"))}


def _coral_config(e: Experiment, original: Files) -> dict:
    return {"grader": grader_section(e), "task": task_section(e)}


def _coral_image(e: Experiment, original: Files) -> dict[str, bytes]:
    """Always a Dockerfile, because every CORAL grader imports coral; with a local grader package, a copy of it."""
    deps = e.problem.get("dependencies")
    if deps is None or deps.status == "unresolved":
        return {}
    copied: dict[str, bytes] = {}
    if _package(e):
        for name in original.names():
            data = original(name)
            if name.startswith(GRADER + "/") and data is not None:
                copied[name] = data
    text = dockerfile(list(deps.value), coral=True, files=[GRADER] if copied else [])
    return {"Dockerfile": text.encode(), **copied}


def _coral_header(e: Experiment) -> str:
    return ("- Your code is the folder `repo/`, and the paths in the task text below are relative to `repo/`. Submit\n"
            "  the whole folder. The evaluator runs the task's CORAL grader on it; where the text below says to run\n"
            "  `coral eval`, submit with the command above instead.\n")


# The repo's own CORAL grading, as CORAL's grader daemon runs it: SubprocessGrader starts CORAL's worker script with the
# image's Python, on a copy of the starter's repo, with the private files where CORAL keeps them (.coral/private).
# Arguments: the grader section and the task, as JSON.
CORAL_SCORE = """\
import asyncio, json, os, shutil, sys
from coral.config import GraderConfig
from coral.grader.subprocess_grader import SubprocessGrader
from coral.types import Task
grader, task = json.loads(sys.argv[1]), json.loads(sys.argv[2])
shutil.copytree("/swarm/starter/repo", "/home/job/repo")
private = "/home/job/.coral/private"
if os.path.isdir("/swarm/judge/private"):
    shutil.copytree("/swarm/judge/private", private)
else:
    os.makedirs(private)
os.chdir("/home/job")
runner = SubprocessGrader(grader["entrypoint"], sys.executable, GraderConfig(**grader), private)
tasks = [Task(task["id"], task["name"], task["description"], {"budget_class": "real"})]
bundle = asyncio.run(runner.grade("/home/job/repo", tasks))
print(json.dumps({"%s": bundle.aggregated}))
""" % KEY


def _coral_command(e: Experiment) -> RepoRun:
    return RepoRun(["python", "-c", CORAL_SCORE, json.dumps(grader_section(e)), json.dumps(task_section(e))], {}, True)


def _lost(e: Experiment, folders: list[str]) -> list[str]:
    """Files under `folders` (relative to the task folder) that the writer left out."""
    task = e.source.get("task", ".")
    prefixes = [posixpath.normpath(posixpath.join(task, f)) for f in folders]
    lost = []
    for entry in e.left_out:
        path = entry.split("`")[1] if entry.count("`") >= 2 else ""
        if path and any(_inside(path, p) for p in prefixes):
            lost.append(f"`{path}`")
    return lost


def _coral_notes(e: Experiment) -> list[str]:
    notes = []
    private = _list(e, "private")
    if private:
        notes.append(f"grader.private ({', '.join(private)}) is copied to judge/private/ and not given to agents. On c3, "
                     "submitted code runs as the same user as the judge, so these files are not fully hidden from a "
                     "submission.")
        missing = e.problem["private"].candidates
        if missing:
            notes.append(f"grader.private names {', '.join(missing)}, which is not in the repo; CORAL skips a "
                         "missing private path, so the grader may fail without it.")
    workspace, secret = _lost(e, _list(e, "workspace")), _lost(e, private)
    if workspace:
        notes.append(f"Files of the workspace were left out: {', '.join(workspace)}. Agents and the evaluator do not "
                     "get them, so the task may not run without them.")
    if secret:
        notes.append(f"Files of grader.private were left out: {', '.join(secret)}. The grader does not get them, so it "
                     "may not run without them.")
    preset = next((d["value"] for d in e.dropped if d.get("name") == "preset"), None)
    if preset is not None:
        notes.append(f"task.yaml names the preset {preset}. We do not read CORAL's preset files, so a value that the "
                     "preset sets is CORAL's default here; compare the defaults above with the preset.")
    return notes


FRAMEWORK = Framework(
    name="coral", adapter="coral_entry.py", read=read_coral, layout=_coral_layout, judge_config=_coral_config,
    image=_coral_image, header=_coral_header, repo_run=_coral_command, report_notes=_coral_notes,
    folders=_coral_folders, judge_files=_coral_private)
