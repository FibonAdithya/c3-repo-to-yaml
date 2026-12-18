"""The experiment file: every value of a scaffold run, with where it came from."""
import math
import posixpath
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from c3_scaffold.blocks import BLOCKS, check_value, is_count
from c3_scaffold.yamlio import dump_all, load_one

STATUSES = ("read", "inferred", "default", "unresolved")
# The words that a field's reason uses when only scaffolding the repo again can settle it; REPORT.md's first line looks
# for them.
RESCAFFOLD = "run c3-scaffold on the repo again with --force"
PATH_LISTS = ("private", "private_absent")      # problem fields whose settled value is a list of paths
FRAMEWORKS = ("karpathy", "openevolve", "coral")
SECTIONS = ("problem", "loop", "settings")
HEADER = (
    "# experiment.yaml: every value has a status (read, inferred, default, unresolved).\n"
    "# Edit values freely, then run `c3-scaffold compile` to rewrite the swarm files.\n"
)


class ExperimentError(Exception):
    """A problem with experiment.yaml. The message is one line."""


@dataclass
class Field:
    value: Any
    status: str
    source: str = ""            # "path:line"
    why: str = ""
    candidates: list[str] = field(default_factory=list)


@dataclass
class Experiment:
    name: str
    framework: str              # "karpathy" | "openevolve" | "coral"
    source: dict[str, str]      # repo, commit, task
    problem: dict[str, Field]
    loop: dict[str, Field]
    settings: dict[str, Field]
    dropped: list[dict[str, Any]]   # {name, value, why}
    left_out: list[str] = field(default_factory=list)   # repo files the writer did not copy, each with its reason

    def unresolved(self) -> list[str]:
        """Names such as "problem.metric" of every unresolved field, in file order."""
        return [f"{section}.{name}" for section in SECTIONS
                for name, f in getattr(self, section).items() if f.status == "unresolved"]


def _field_to_dict(f: Field) -> dict[str, Any]:
    out: dict[str, Any] = {"value": f.value, "status": f.status}
    if f.source != "":
        out["source"] = f.source
    if f.why != "":
        out["why"] = f.why
    if f.candidates:
        out["candidates"] = list(f.candidates)
    return out


def save(e: Experiment, path: Path) -> None:
    doc = {
        "name": e.name, "framework": e.framework, "source": dict(e.source),
        **{s: {k: _field_to_dict(f) for k, f in getattr(e, s).items()} for s in SECTIONS},
        "dropped": [dict(d) for d in e.dropped],
    }
    if e.left_out:
        doc["left_out"] = list(e.left_out)
    Path(path).write_text(dump_all([doc], header=HEADER), encoding="utf-8")


def _fail(message: str) -> ExperimentError:
    return ExperimentError(" ".join(message.split()))


# --- What each value may be ----------------------------------------------------------------------------------------

def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _text(v: Any) -> bool:
    return isinstance(v, str) and v.strip() != ""


def _relative(v: Any) -> bool:
    """A path inside the task folder: relative, not the folder itself, and never above it."""
    if not _text(v):
        return False
    norm = posixpath.normpath(v)
    return not (posixpath.isabs(norm) or norm == "." or norm == ".." or norm.startswith("../"))


def _requirement(v: Any) -> bool:
    """A requirement for one `pip install` line: text without a control character such as a line break."""
    return _text(v) and re.search(r"[\x00-\x1f\x7f]", v) is None


# Settings: what each must be, as a test and the words of the error. A boolean is never a number.
SETTINGS: dict[str, tuple[Callable[[Any], bool], str]] = {
    "model": (_text, "a non-empty string"),
    "usd": (lambda v: _number(v) and v > 0, "a number above 0"),
    "minutes": (is_count, "an integer of at least 1"),
    "turn_minutes": (is_count, "an integer of at least 1"),
    "reflect_minutes": (is_count, "an integer of at least 1"),
    "exploit": (lambda v: _number(v) and 0 <= v <= 1, "a number from 0 to 1"),
    "inspirations": (lambda v: isinstance(v, int) and not isinstance(v, bool) and v >= 0, "an integer of at least 0"),
    "bins": (is_count, "an integer of at least 1"),
    "every": (is_count, "an integer of at least 1"),
    "window": (is_count, "an integer of at least 1"),
    "movers": (is_count, "an integer of at least 1"),
    "pivot_after": (is_count, "an integer of at least 1"),
    "tidy_every": (is_count, "an integer of at least 1"),
    "working_prompt": (_text, "a non-empty string"),
    "reflecting_prompt": (_text, "a non-empty string"),
}
# Problem fields that later code trusts, where present. Which of them an experiment must have is the framework's
# (frameworks.Framework.required).
PROBLEM: dict[str, tuple[Callable[[Any], bool], str]] = {
    "editable": (lambda v: isinstance(v, list) and v != [] and all(_relative(p) for p in v),
                 "a non-empty list of relative paths inside the task folder, without `..`"),
    "submit": (_relative, "one relative path inside the task folder, without `..`"),
    "dependencies": (lambda v: isinstance(v, list) and all(_requirement(d) for d in v),
                     "a list of requirement strings, none holding a line break or other control character"),
    "direction": (lambda v: v in ("higher", "lower"), "higher, lower"),
    "timeout_seconds": (is_count, "an integer of at least 1"),
    "metric": (_text, "a non-empty string"),
    "evaluator": (_text, "a non-empty string"),
    "run_command": (_text, "a non-empty string"),
    "prepare_command": (_text, "a non-empty string"),
    "task_name": (_text, "a non-empty string"),
    "hardware": (_text, "a non-empty string"),
    "image": (_text, "a non-empty string"),
    "instructions": (lambda v: isinstance(v, str), "a string"),
    "protected": (lambda v: isinstance(v, list) and all(_relative(p) for p in v),
                  "a list of relative paths inside the task folder, without `..`"),
    "workspace": (lambda v: isinstance(v, list) and v != [] and all(_text(p) and not posixpath.isabs(p) for p in v),
                  "a non-empty list of folders relative to the task folder"),
    "grader_args": (lambda v: isinstance(v, dict), "a mapping"),
    **{name: (lambda v: isinstance(v, list) and all(isinstance(p, str) for p in v), "a list of paths")
       for name in PATH_LISTS},
}


def _parse_field(section: str, name: str, raw: Any) -> Field:
    where = f"{section}.{name}"
    if not isinstance(raw, dict) or "value" not in raw or "status" not in raw:
        raise _fail(f"{where} must be a mapping with `value` and `status`.")
    if raw["status"] not in STATUSES:
        raise _fail(f"{where} has status {raw['status']!r}; allowed: {', '.join(STATUSES)}.")
    candidates = raw.get("candidates", [])
    if not isinstance(candidates, list):
        raise _fail(f"{where}.candidates must be a list.")
    f = Field(raw["value"], raw["status"], str(raw.get("source", "")), str(raw.get("why", "")),
              [str(c) for c in candidates])
    if section == "loop":
        if name not in BLOCKS:
            raise _fail(f"{where} is not a loop block; allowed: {', '.join(BLOCKS)}.")
        if not (f.status == "unresolved" and f.value is None):
            problem = check_value(name, f.value)
            if problem:
                raise _fail(f"{where} is {f.value!r}; allowed: {problem}.")
    if section == "settings" and name not in SETTINGS:
        raise _fail(f"{where} is not a setting; allowed: {', '.join(SETTINGS)}.")
    rules = SETTINGS if section == "settings" else PROBLEM if section == "problem" else {}
    if f.status != "unresolved" and name in rules:
        valid, allowed = rules[name]
        if not valid(f.value):
            raise _fail(f"{where} is {f.value!r}; allowed: {allowed}.")
    return f


def _required(framework: str) -> dict[str, tuple[str, ...]]:
    """The fields every experiment.yaml of `framework` must have, by section."""
    from c3_scaffold import frameworks        # imported here: the framework modules import this one
    kind = frameworks.FRAMEWORKS.get(framework)
    return {"problem": kind.required if kind is not None else (), "loop": tuple(BLOCKS), "settings": tuple(SETTINGS)}


def load(path: Path) -> Experiment:
    path = Path(path)
    try:
        doc = load_one(path.read_text(encoding="utf-8"))
    except OSError as err:
        raise _fail(f"cannot read {path}: {err.strerror or err}") from None
    except (yaml.YAMLError, UnicodeDecodeError) as err:
        raise _fail(f"{path} is not valid YAML: {err}") from None
    if not isinstance(doc, dict):
        raise _fail(f"{path} must hold a mapping at the top level.")
    for key in ("name", "framework", "source", *SECTIONS):
        if key not in doc:
            raise _fail(f"{path} has no `{key}`.")
    if doc["framework"] not in FRAMEWORKS:
        raise _fail(f"framework is {doc['framework']!r}; allowed: {', '.join(FRAMEWORKS)}.")
    if not isinstance(doc["source"], dict):
        raise _fail("source must be a mapping.")
    sections: dict[str, dict[str, Field]] = {}
    for section in SECTIONS:
        if not isinstance(doc[section], dict):
            raise _fail(f"{section} must be a mapping.")
        sections[section] = {str(k): _parse_field(section, str(k), v) for k, v in doc[section].items()}
    for section, names in _required(doc["framework"]).items():
        for name in names:
            if name not in sections[section]:
                raise _fail(f"{section}.{name} is missing; every {doc['framework']} experiment.yaml has it, as a "
                            "mapping with `value` and `status` (status unresolved when the value is not known); "
                            f"put it back, or {RESCAFFOLD}.")
    dropped = doc.get("dropped") or []
    if not isinstance(dropped, list) or not all(isinstance(d, dict) for d in dropped):
        raise _fail("dropped must be a list of mappings.")
    left_out = doc.get("left_out") or []
    if not isinstance(left_out, list):
        raise _fail("left_out must be a list.")
    return Experiment(str(doc["name"]), doc["framework"], {str(k): str(v) for k, v in doc["source"].items()},
                      sections["problem"], sections["loop"], sections["settings"], dropped, [str(x) for x in left_out])
