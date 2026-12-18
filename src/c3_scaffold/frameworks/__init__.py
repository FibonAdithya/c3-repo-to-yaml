"""The frameworks that c3-scaffold can write a swarm folder for, one module each, and the helpers they share.

`writer`, `check` and `report` look a framework up here by the name that `readers.detect` gave it. The helpers above
the registry import no framework module, so that each framework module can import them.
"""
from dataclasses import dataclass
from typing import Callable

from c3_scaffold.deps import dockerfile
from c3_scaffold.model import Experiment, ExperimentError, Field

UNRESOLVED = "UNRESOLVED"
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
    judge_config: Callable[[Experiment, Callable[[str], bytes | None]], dict]   # keys of judge/config.json of its own
    image: Callable[[Experiment, Callable[[str], bytes | None]], dict[str, bytes]]   # the files of image/
    header: Callable[[Experiment], str]     # lines added to TASK.md's header
    repo_run: Callable[[Experiment], RepoRun]   # check: the container command that prints the repo's own score
    report_notes: Callable[[Experiment], list[str]]     # REPORT.md: the framework's known gaps for this experiment


# The framework modules import the definitions above, so they are imported after them.
from c3_scaffold.frameworks import karpathy, openevolve  # noqa: E402

FRAMEWORKS: dict[str, Framework] = {f.name: f for f in (openevolve.FRAMEWORK, karpathy.FRAMEWORK)}


def get(name: str) -> Framework:
    if name not in FRAMEWORKS:
        raise ExperimentError(f"the {name} framework is not built yet.")
    return FRAMEWORKS[name]
