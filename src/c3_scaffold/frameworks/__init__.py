"""The frameworks that c3-scaffold can write a swarm folder for, one module each, and the helpers they share.

`writer`, `check` and `report` look a framework up here by the name that `readers.detect` gave it. The helpers above
the registry import no framework module, so that each framework module can import them.
"""
import posixpath
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from c3_scaffold.deps import dockerfile
from c3_scaffold.model import Experiment, ExperimentError, Field

UNRESOLVED = "UNRESOLVED"
# The problem fields that every reader writes; each framework adds its own to Framework.required.
COMMON_REQUIRED = ("editable", "submit", "metric", "direction", "timeout_seconds", "instructions", "dependencies")
KEY = "c3_scaffold_score"       # the key of the JSON line that each `docker run` prints last


def value(f: Field | None):
    return UNRESOLVED if f is None or f.status == "unresolved" else f.value


def problem_value(e: Experiment, name: str):
    f = e.problem.get(name)
    return None if f is None else f.value


def plain_image(e: Experiment, original: Callable[[str], bytes | None]) -> dict[str, bytes]:
    deps = e.problem.get("dependencies")
    if deps is None or deps.status == "unresolved" or not deps.value:
        return {}
    return {"Dockerfile": dockerfile(list(deps.value)).encode()}


class Files:
    """The files of judge/original/: `files(name)` gives the bytes of one by its relative path (None when there is no
    such file), and `files.names()` lists them."""

    def __init__(self, get: Callable[[str], bytes | None], names: Callable[[], list[str]]):
        self._get, self._names = get, names

    def __call__(self, name: str) -> bytes | None:
        return self._get(name)

    def names(self) -> list[str]:
        return sorted(self._names())


def editable_from_original(e: Experiment, out: Path, original: Files) -> dict[str, bytes]:
    """For a framework whose judge/original/ holds the whole task folder: the files of each editable path that
    starter/ of `out` lacks, from judge/original/, by path relative to starter/. compile adds them, so an editable
    path settled by hand reaches the agents."""
    f = e.problem.get("editable")
    if f is None or f.status == "unresolved" or not isinstance(f.value, list):
        return {}
    added: dict[str, bytes] = {}
    for path in f.value:
        norm = posixpath.normpath(str(path))
        if (out / "starter" / norm).exists():
            continue
        for name in original.names():
            data = original(name) if name == norm or name.startswith(norm + "/") else None
            if data is not None:
                added[name] = data
    return added


@dataclass
class RepoRun:
    """The container command that prints the repo's own score on the starter, and how to run it."""
    command: list[str]
    env: dict[str, str]
    c3_home: bool               # run with c3's HOME (/home/job); False keeps the image's own HOME


@dataclass(frozen=True)
class Framework:
    """What the reader, the writer, check and the report do differently for each framework."""
    name: str
    adapter: str                # copied to judge/entry.py
    read: Callable              # (root, candidate, config) -> Experiment
    layout: Callable[[Experiment, dict[str, bytes]], tuple[dict[str, bytes], dict[str, bytes]]]  # original/, starter/
    judge_config: Callable[[Experiment, Files], dict]   # keys of judge/config.json of its own
    image: Callable[[Experiment, Files], dict[str, bytes]]   # the files of image/
    header: Callable[[Experiment], str]     # lines added to TASK.md's header
    repo_run: Callable[[Experiment], RepoRun]   # check: the container command that prints the repo's own score
    report_notes: Callable[[Experiment], list[str]]     # REPORT.md: the framework's known gaps for this experiment
    # Folders outside the task folder whose files the layout also needs, relative to the task folder ("../code"). The
    # writer collects them like the task folder and passes their files under that prefix.
    folders: Callable[[Experiment], list[str]] = lambda e: []
    # Files written under judge/ beside original/ (for example private data), from the collected files.
    judge_files: Callable[[Experiment, dict[str, bytes]], dict[str, bytes]] = lambda e, files: {}
    # Raises ExperimentError when `compile` cannot regenerate the folder `out` from experiment.yaml alone.
    compile_check: Callable[[Experiment, Path], None] = lambda e, out: None
    # Where the files hidden from agents are, for REPORT.md's warning that they are not fully hidden on c3.
    private_folder: str = "judge/original/"
    # compile: files to add to starter/ (by path relative to it) for editable paths that starter/ of the folder lacks.
    starter_files: Callable[[Experiment, Path, Files], dict[str, bytes]] = lambda e, out, original: {}
    # The problem fields that every experiment.yaml of the framework has; model.load refuses a file without one.
    required: tuple[str, ...] = ()


# The framework modules import the definitions above, so they are imported after them.
from c3_scaffold.frameworks import coral, karpathy, openevolve  # noqa: E402

FRAMEWORKS: dict[str, Framework] = {f.name: f for f in (openevolve.FRAMEWORK, karpathy.FRAMEWORK, coral.FRAMEWORK)}


def get(name: str) -> Framework:
    if name not in FRAMEWORKS:
        raise ExperimentError(f"the {name} framework is not built yet.")
    return FRAMEWORKS[name]
