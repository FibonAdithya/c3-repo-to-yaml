"""Everything that c3-scaffold does differently for a CORAL task: the reader, the folder layout (the workspace as one
folder `repo`, the grader package, the private files), the values of judge/config.json, the image that installs CORAL
and the grader, the TASK.md lines, the command that `check` runs to get the repo's own score, and the known gaps."""
import json
import posixpath
from pathlib import Path

from c3_scaffold.deps import dockerfile
from c3_scaffold.frameworks import (COMMON_REQUIRED, KEY, UNRESOLVED, Files, Framework, RepoRun, problem_value,
                                     value)
from c3_scaffold.model import RESCAFFOLD, Experiment, ExperimentError
from c3_scaffold.readers.coral import GRADER, read_coral

DIRECTIONS = {"higher": "maximize", "lower": "minimize"}


def _list(e: Experiment, name: str) -> list[str]:
    f = e.problem.get(name)
    return [posixpath.normpath(str(p)) for p in f.value] if f is not None and f.status != "unresolved" \
        and isinstance(f.value, list) else []


def _inside(path: str, folder: str) -> bool:
    return folder == "." or path == folder or path.startswith(folder + "/")


def _from_root(e: Experiment, path: str) -> str:
    """A path relative to the task folder (which may start with ../), as a path from the repo root."""
    return posixpath.normpath(posixpath.join(e.source.get("task", "."), path))


def _private_roots(e: Experiment) -> list[str]:
    """Every grader.private entry as a path from the repo root: the one form that private paths are compared in."""
    return [_from_root(e, p) for p in _list(e, "private")]


def _private_unresolved(e: Experiment) -> bool:
    f = e.problem.get("private")
    return f is not None and f.status == "unresolved"


def _is_private(e: Experiment, key: str, roots: list[str]) -> bool:
    return any(_inside(_from_root(e, key), p) for p in roots)


def _under(e: Experiment, files: dict[str, bytes], folder: str) -> dict[str, tuple[str, bytes]]:
    """The files below `folder` (relative to the task folder), by path relative to it, with the key they came from,
    without private files."""
    prefix = "" if folder == "." else folder + "/"
    roots = _private_roots(e)
    return {k[len(prefix):]: (k, v) for k, v in files.items()
            if k.startswith(prefix) and not _is_private(e, k, roots)}


def _repo(e: Experiment, files: dict[str, bytes]) -> dict[str, tuple[str, bytes]]:
    """The workspace as CORAL builds it: the first folder, then each later one (seed/) copied over it, where a folder
    of the later one replaces the folder of the same name and a file replaces the file (coral/workspace/repo.py)."""
    repo: dict[str, tuple[str, bytes]] = {}
    for i, folder in enumerate(_list(e, "workspace")):
        layer = _under(e, files, folder)
        replaced = {k.split("/")[0] for k in layer if "/" in k}
        if i > 0:
            repo = {k: v for k, v in repo.items() if k.split("/")[0] not in replaced}
        repo.update(layer)
    return repo


def _check_starter(e: Experiment, sources: dict[str, str]) -> None:
    """The last check before writing: no file chosen for starter/ (by its path there, with the key it came from) may
    come from inside a private entry."""
    roots = _private_roots(e)
    for name, key in sources.items():
        if _is_private(e, key, roots):
            raise ExperimentError(f"the private file {_from_root(e, key)} would be written to starter/{name}; "
                                  "nothing was written. This is a bug in c3-scaffold's CORAL layout.")


def _package(e: Experiment) -> bool:
    f = e.problem.get("grader_package")
    return f is not None and f.status != "unresolved" and f.value == GRADER


def _coral_layout(e: Experiment, task_files: dict[str, bytes]) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """While grader.private is unresolved we cannot tell which files are private, so nothing of the repo is written."""
    if _private_unresolved(e):
        return {}, {}
    chosen = {f"repo/{k}": kv for k, kv in _repo(e, task_files).items()}
    _check_starter(e, {name: key for name, (key, _) in chosen.items()})
    repo = {name: data for name, (_, data) in chosen.items()}
    grader = {f"{GRADER}/{k}": data for k, (_, data) in _under(e, task_files, GRADER).items()} if _package(e) else {}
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


def _coral_compile_check(e: Experiment, out: Path) -> None:
    """compile copies and moves no repo files. The scaffold kept the entries of problem.private_applied out of starter/
    with the exact layer of every file, so compile trusts them. An entry added by hand is tested against every file
    under starter/repo/ and judge/original/repo/ through every workspace layer (the folder does not record a file's
    layer, so any layer that maps it inside the entry refuses). Every private entry must be in judge/private/ unless
    the scaffold recorded it in problem.private_absent."""
    applied_field = e.problem.get("private_applied")
    if applied_field is None or applied_field.status == "unresolved" or not isinstance(applied_field.value, list) \
            or not all(isinstance(p, str) for p in applied_field.value):
        raise ExperimentError(f"experiment.yaml has no list problem.private_applied, which c3-scaffold writes; "
                              f"{RESCAFFOLD}. Nothing was changed.")
    applied = {posixpath.normpath(p) for p in applied_field.value}
    roots = [_from_root(e, p) for p in _list(e, "private") if p not in applied]
    layers = _list(e, "workspace")
    for where in ("starter/repo", "judge/original/repo"):
        base = out / where
        files = sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()) if base.is_dir() else []
        for name in files:
            if any(_is_private(e, posixpath.join(layer, name), roots) for layer in layers):
                raise ExperimentError(f"{where}/{name} lies inside an entry of problem.private, and compile cannot move "
                                      f"files; {RESCAFFOLD}. Nothing was changed.")
    absent = e.problem.get("private_absent")
    allowed = {posixpath.normpath(p) for p in absent.value} if absent is not None and absent.status != "unresolved" \
        else set()
    for entry in sorted(set(_list(e, "private")) | applied):
        if entry not in allowed and not (out / "judge" / "private" / posixpath.basename(entry)).exists():
            raise ExperimentError(f"problem.private or problem.private_applied names {entry}, but judge/private/ of "
                                  f"{out} does not hold it; compile copies no repo files, so correct grader.private in "
                                  f"the repo's task.yaml and {RESCAFFOLD}. Nothing was changed.")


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


READING_GAP = ("Both runs of `check` build CORAL's grader section from our reading of task.yaml, so an error in that "
               "reading would change both scores, and the comparison would not show it.")


def _coral_notes(e: Experiment) -> list[str]:
    notes = [READING_GAP]
    private = _list(e, "private")
    if private:
        absent = e.problem.get("private_absent")
        shown = [p for p in _list(e, "private_absent") if p in private]
        copied = [p for p in private if p not in shown]
        if copied:
            notes.append(f"grader.private ({', '.join(copied)}) is copied to judge/private/ and not given to agents.")
        if shown:
            notes.append(f"judge/private/ holds nothing of {', '.join(shown)} ({absent.why}), so the grader may fail "
                         "without it; agents do not get those files either.")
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
    folders=_coral_folders, judge_files=_coral_private, compile_check=_coral_compile_check,
    private_folder="judge/private/",
    required=COMMON_REQUIRED + ("evaluator", "private", "workspace", "private_applied", "grader_args", "task_name"))
