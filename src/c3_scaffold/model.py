"""The experiment file: every value of a scaffold run, with where it came from."""
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
    if section == "problem" and f.status != "unresolved":
        if name == "direction" and f.value not in ("higher", "lower"):
            raise _fail(f"{where} is {f.value!r}; allowed: higher, lower.")
        if name == "timeout_seconds" and not is_count(f.value):
            raise _fail(f"{where} is {f.value!r}; allowed: an integer of at least 1.")
        if name in PATH_LISTS and not (isinstance(f.value, list) and all(isinstance(v, str) for v in f.value)):
            raise _fail(f"{where} is {f.value!r}; allowed: a list of paths.")
    return f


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
    dropped = doc.get("dropped") or []
    if not isinstance(dropped, list) or not all(isinstance(d, dict) for d in dropped):
        raise _fail("dropped must be a list of mappings.")
    left_out = doc.get("left_out") or []
    if not isinstance(left_out, list):
        raise _fail("left_out must be a list.")
    return Experiment(str(doc["name"]), doc["framework"], {str(k): str(v) for k, v in doc["source"].items()},
                      sections["problem"], sections["loop"], sections["settings"], dropped, [str(x) for x in left_out])
