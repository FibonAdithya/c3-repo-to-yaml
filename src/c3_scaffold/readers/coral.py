"""Read a CORAL task: its `task.yaml`, the workspace (`workspace.repo_path` with `seed/` copied over it), the grader
package and the private files. Files are read as text and YAML with `yaml.safe_load`; nothing is imported or run."""
import os
import posixpath
import re
import shlex
from pathlib import Path
from typing import Any

from c3_scaffold.blocks import conflicts, is_count, row
from c3_scaffold.collect import COMPILED, DROPPED_FOLDER, collect, left_out
from c3_scaffold.compiler import default_settings
from c3_scaffold.deps import _pyproject, _requirement_name
from c3_scaffold.model import RESCAFFOLD, Experiment, Field
from c3_scaffold.readers import (MISSING, Candidate, YamlDoc, experiment_name, experiment_source, field, read_text,
                                 rel, unresolved)

# CORAL's dataclass defaults in coral/config.py at 0123dfb939b35228cf2c1fde224cd0561e727408.
CORAL_DEFAULTS = {
    "agents.count": 1, "islands.count": 1, "islands.migration.every": 50, "islands.migration.rank_window": 20,
    "islands.migration.max_per_cycle": 2, "grader.timeout": 300, "workspace.repo_path": ".",
}
DEFAULT_HEARTBEAT = (("reflect", 1), ("consolidate", 10), ("pivot", 5), ("lint_wiki", 10))   # AgentConfig.heartbeat
HEARTBEAT_BLOCKS = (("reflect", "reflect"), ("pivot", "pivot"), ("consolidate", "tidy"))     # in the row's order
DATA_LISTED = 20                # left-out data files named in the reason; the rest are counted
NO_LIMIT_SECONDS = 1500         # our timeout for CORAL's `grader.timeout: 0`, which means no limit
DIRECTIONS = {"maximize": "higher", "minimize": "lower"}
INSTALLERS = (["pip", "install"], ["pip3", "install"], ["uv", "pip", "install"], ["python", "-m", "pip", "install"])
GRADER = "grader"               # the grader package's folder beside task.yaml
SHELL_OPERATORS = "();<>|&"


class _Reader:
    def __init__(self, root: Path, task_dir: Path, config: Path):
        self.root, self.task_dir = root, task_dir
        self.doc = YamlDoc(root, task_dir, config)
        preset = self.doc.get("preset")
        self.preset = preset if isinstance(preset, str) and preset else None
        self.dropped: list[dict] = []

    def default(self, key: str, value: Any, shown: Any = MISSING) -> Field:
        why = f"{key} is not in task.yaml, so CORAL's default {value if shown is MISSING else shown} applies"
        if self.preset:
            why += f"; task.yaml names the preset {self.preset}, which we do not read and which may set it"
        return field(value, "default", why=why)

    def count(self, key: str) -> Field:
        if self.doc.error:
            return unresolved(self.doc.error)
        v = self.doc.get(key)
        if v is MISSING:
            return self.default(key, CORAL_DEFAULTS[key])
        if not is_count(v):
            return unresolved(f"{key} is {v!r} at {self.doc.source(key)}; expected an integer of at least 1")
        return field(v, "read", self.doc.source(key))

    def drop(self, name: str, value: Any, why: str) -> None:
        self.dropped.append({"name": name, "value": value, "why": why})


# --- Problem --------------------------------------------------------------------------------------------------------

def _timeout(r: _Reader) -> Field:
    if r.doc.error:
        return unresolved(r.doc.error)
    v = r.doc.get("grader.timeout")
    if v is MISSING:                    # tested by the key: a timeout of 0 is a value, and means no limit
        return r.default("grader.timeout", CORAL_DEFAULTS["grader.timeout"])
    if isinstance(v, int) and not isinstance(v, bool) and v == 0:
        return field(NO_LIMIT_SECONDS, "default", r.doc.source("grader.timeout"),
                     f"grader.timeout is 0 at {r.doc.source('grader.timeout')}, which CORAL reads as no limit; c3 needs "
                     f"a limit, so we use {NO_LIMIT_SECONDS} s")
    if not is_count(v):
        return unresolved(f"grader.timeout is {v!r} at {r.doc.source('grader.timeout')}; expected a whole number of "
                          "seconds (0 for no limit)")
    return field(v, "read", r.doc.source("grader.timeout"))


def _direction(r: _Reader) -> Field:
    if r.doc.error:
        return unresolved(r.doc.error)
    v = r.doc.get("grader.direction")
    if v is MISSING:
        return r.default("grader.direction", "higher", "maximize")
    if v not in DIRECTIONS:
        return unresolved(f"grader.direction is {v!r} at {r.doc.source('grader.direction')}; CORAL allows maximize "
                          "and minimize")
    return field(DIRECTIONS[v], "read", r.doc.source("grader.direction"), f"grader.direction {v}")


def _text(r: _Reader, key: str, pattern: str, expected: str) -> Field:
    """A string at `key` that matches `pattern`, as `read`; else unresolved, saying that `expected` was expected."""
    if r.doc.error:
        return unresolved(r.doc.error)
    v = r.doc.get(key)
    if v is MISSING:
        return unresolved(f"task.yaml has no {key}")
    if not isinstance(v, str) or not re.fullmatch(pattern, v):
        return unresolved(f"{key} is {v!r} at {r.doc.source(key)}, not {expected}")
    return field(v, "read", r.doc.source(key))


def _instructions(r: _Reader) -> Field:
    description = _text(r, "task.description", "(?s).+", "text")
    if description.status == "unresolved":
        return description
    tips = r.doc.get("task.tips")
    if tips is MISSING or tips is None or tips == "":
        return description
    if not isinstance(tips, str):
        return unresolved(f"task.tips is {tips!r} at {r.doc.source('task.tips')}, not text")
    separator = "\n" if description.value.endswith("\n") else "\n\n"     # one blank line between the two
    return field(description.value + separator + tips, "read", description.source, "task.description, then task.tips")


def _mapping_or_list(r: _Reader, key: str, kind: type, default: Any) -> Field:
    if r.doc.error:
        return unresolved(r.doc.error)
    v = r.doc.get(key)
    if v is MISSING:
        return r.default(key, default)
    if not isinstance(v, kind) or (kind is list and not all(isinstance(x, str) and x for x in v)):
        return unresolved(f"{key} is {v!r} at {r.doc.source(key)}, not a {'mapping' if kind is dict else 'list of paths'}")
    return field(v, "read", r.doc.source(key))


PRIVATE_FIX = ("Correct grader.private in the repo's task.yaml so that every entry is a file or folder inside the task "
               "folder, "
               f"then {RESCAFFOLD}. Editing experiment.yaml cannot settle this, "
               "because compile has no repo to copy from. Until then the workspace is not written, because we cannot "
               "tell which of its files are private.")


def _inside_task(entry: str) -> bool:
    norm = posixpath.normpath(entry)
    return not (posixpath.isabs(norm) or norm == "." or norm == ".." or norm.startswith("../"))


def _private(r: _Reader) -> Field:
    """The grader.private entries. When unresolved, its candidates are the entries that lie inside the task folder, so
    that the data rule still checks them."""
    if r.doc.error:
        return unresolved(r.doc.error)
    v = r.doc.get("grader.private")
    if v is MISSING:
        return r.default("grader.private", [])
    where = r.doc.source("grader.private")
    texts = [v] if isinstance(v, str) else [x for x in v if isinstance(x, str)] if isinstance(v, list) else []
    inside = [x for x in texts if x and _inside_task(x)]
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        return unresolved(f"grader.private is {v!r} at {where}, not a list of paths. {PRIVATE_FIX}", candidates=inside)
    outside = [x for x in v if not _inside_task(x)]
    if outside:
        return unresolved(f"grader.private names {', '.join(map(repr, outside))} at {where}, which is not inside the "
                          f"task folder; we copy private files only from below it. {PRIVATE_FIX}", candidates=inside)
    missing = [entry for entry in v if not os.path.lexists(r.task_dir / entry)]
    if missing:
        # CORAL skips a missing private path. A misspelling or a pattern names nothing, so the files it was meant to
        # hide would go to the starter.
        return unresolved(f"grader.private names {', '.join(map(repr, missing))} at {where}, which names no file or "
                          "folder in the task folder; a misspelling or a pattern would leave the files it was meant "
                          f"to hide in the starter. {PRIVATE_FIX}", candidates=inside)
    return field(v, "read", where)


def _private_absent(r: _Reader, private: Field) -> Field | None:
    """The grader.private entries of which judge/private/ will hold nothing, decided by the writer's own walk of the
    task folder (collect.collect): the entry lies below a folder the writer never enters (a dropped or credential
    folder, a symbolic link), or the writer leaves out every file of it. (An entry that names nothing makes `private`
    unresolved, so it never gets here.) compile allows exactly these to be absent from judge/private/. The why names
    the reason for each entry."""
    if private.status == "unresolved" or not private.value:
        return None
    kept, left = collect(r.task_dir, r.root)
    left_paths = [(entry.split("`")[1], entry.split("`: ", 1)[1]) for entry in left]
    reasons = {}
    for entry in private.value:
        norm = posixpath.normpath(entry)
        if any(k == norm or k.startswith(norm + "/") for k in kept):
            continue
        shown = rel(r.task_dir / norm, r.root)
        above = next(((p, why) for p, why in left_paths if shown == p or shown.startswith(p + "/")), None)
        reasons[entry] = (f"it lies at or below {above[0]}, {above[1]}" if above is not None else
                          "every file of it is left out (see Files left out)")
    if not reasons:
        return None
    return field(list(reasons), "read", private.source, "; ".join(f"{k}: {v}" for k, v in reasons.items()))


def _private_applied(private: Field) -> Field:
    """The grader.private entries that the scaffold kept out of starter/ (normalised). Written by c3-scaffold only:
    compile trusts the layout for these entries and checks an entry added by hand against every file of starter/."""
    entries = [posixpath.normpath(p) for p in private.value] if private.status != "unresolved" else []
    return field(entries, "read", private.source,
                 "the grader.private entries that c3-scaffold kept out of starter/; written by the tool, do not edit")


def _workspace(r: _Reader) -> Field:
    """The folders that make the agents' workspace, relative to the task folder, in copy order."""
    if r.doc.error:
        return unresolved(r.doc.error)
    raw = r.doc.get("workspace.repo_path")
    path = CORAL_DEFAULTS["workspace.repo_path"] if raw is MISSING else raw
    if not isinstance(path, str) or not path:
        return unresolved(f"workspace.repo_path is {raw!r} at {r.doc.source('workspace.repo_path')}, not a path")
    root = r.root.resolve()
    source = r.doc.source("workspace.repo_path")
    outside = (f"workspace.repo_path {path} at {source} is {{}}, outside the repo. CORAL would build the workspace "
               "from it with seed/ on top, and we copy files only from inside the repo. Point repo_path at a folder "
               f"inside the repo in task.yaml, then {RESCAFFOLD}.")
    if posixpath.isabs(path) or Path(path).is_absolute():
        return unresolved(outside.format("an absolute path"))
    found, where = None, None
    folder = r.task_dir.resolve()
    while True:     # CORAL resolves repo_path from where `coral start` runs: the task folder or a folder above it
        candidate = (folder / path).resolve()
        if candidate.is_dir() and not candidate.is_relative_to(root):
            return unresolved(outside.format(f"the folder {candidate} from {rel(folder, root)}"))
        if candidate.is_dir():
            found, where = candidate, folder
            break
        if folder == root or not folder.is_relative_to(root):
            break
        folder = folder.parent
    seed = r.task_dir / "seed"
    has_seed = seed.is_dir() and not seed.is_symlink()
    parts: list[str] = []
    if found is not None:
        parts.append(Path(os.path.relpath(found, r.task_dir.resolve())).as_posix())
    if has_seed and "seed" not in parts:
        parts.append("seed")
    if not parts:
        return unresolved(f"workspace.repo_path {path} exists neither in the task folder nor in any folder above it up "
                          "to the repo root, and there is no seed/ folder beside task.yaml")
    if found is not None:
        place = "the task folder" if where == r.task_dir.resolve() else \
            "the repo root" if where == root else f"the folder {rel(where, root)}"
        why = f"workspace.repo_path {path} is the folder {rel(found, root)}, found from {place}"
        if has_seed:
            why += "; CORAL copies seed/ beside task.yaml over it"
    else:
        why = (f"workspace.repo_path {path} exists neither in the task folder nor in any folder above it up to the repo "
               "root, so the workspace is seed/ beside task.yaml, which CORAL copies into the workspace")
    status, source = ("default", "") if raw is MISSING else ("read", source)
    return field(parts, status, source, why)


def _data(r: _Reader, workspace: Field, private: Field) -> Field | None:
    """Unresolved when the writer's rules (collect.left_out) leave out a file of the workspace or of a grader.private
    entry: c3 uploads text files only, so the task would run without it. None when every such file is copied. Folders
    and compiled Python that c3 always drops (.git, __pycache__, .pyc) are not task data."""
    entries = private.candidates if private.status == "unresolved" else private.value
    folders = list(workspace.value or []) + list(entries or [])
    found = [path for folder in folders for path, reason in left_out(r.task_dir / folder, r.root)
             if reason not in (DROPPED_FOLDER, COMPILED)]
    paths = list(dict.fromkeys(found))
    if not paths:
        return None
    listed = paths[:DATA_LISTED] + ([f"and {len(paths) - DATA_LISTED} more"] if len(paths) > DATA_LISTED else [])
    return unresolved(f"c3 uploads text files only, so {len(paths)} file(s) of the task's workspace or grader.private "
                      "were left out (binary, not UTF-8, a symbolic link or a credential name). Put them into the image "
                      "(edit image/Dockerfile) or into a c3 data resource, then set problem.data with status read in "
                      "experiment.yaml and run c3-scaffold compile.", candidates=listed)


def _setup_line(line: str) -> tuple[list[str], bool] | None:
    """The requirements of a `pip install` line and whether it installs ./grader, or None for any other command."""
    if re.search(r"[$`\n]", line):
        return None
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        words = list(lexer)
    except ValueError:
        return None
    if any(w and set(w) <= set(SHELL_OPERATORS) for w in words):    # `;`, `&&`, `|`, a redirection outside quotes
        return None
    rest = next((words[len(p):] for p in INSTALLERS if words[:len(p)] == p), None)
    if rest is None:
        return None
    found, package, i = [], False, 0
    while i < len(rest):
        word = rest[i]
        if word in ("-e", "--editable") and i + 1 < len(rest) and posixpath.normpath(rest[i + 1]) == GRADER:
            package, i = True, i + 2
            continue
        if word.startswith("-") or "://" in word or word.startswith(("git+", ".", "/")):
            return None
        if _requirement_name(word) != "coral":      # CORAL itself comes from its git commit, never by name
            found.append(word)
        i += 1
    return found, package


def _grader_requirements(r: _Reader) -> Field:
    path = r.task_dir / GRADER / "pyproject.toml"
    if not path.is_file():
        return unresolved(f"the grader package is installed, but {rel(path, r.root)} does not exist")
    listed = _pyproject(path, rel(path, r.root))
    if listed is None:                  # the file lists no dependencies
        return field([], "read", rel(path, r.root) + ":1")
    if listed.status != "unresolved":
        listed.value = [d for d in listed.value if _requirement_name(d) != "coral"]
    return listed


def _dependencies(r: _Reader) -> tuple[Field, Field | None]:
    """The requirements, and the grader package field (None when the grader is not a local package)."""
    if r.doc.error:
        return unresolved(r.doc.error), None
    found: list[str] = []
    others: list[str] = []
    package: Field | None = None
    sources: list[str] = []
    present: list[str] = []
    for key in ("workspace.setup", "grader.setup"):
        lines = r.doc.get(key)
        if lines is MISSING:
            continue
        present.append(key)
        if not isinstance(lines, list) or not all(isinstance(x, str) for x in lines):
            return unresolved(f"{key} at {r.doc.source(key)} is not a list of commands"), None
        sources.append(r.doc.source(key))
        for line in lines:
            parsed = _setup_line(line)
            if parsed is None:
                others.append(line)
                continue
            found += parsed[0]
            if parsed[1]:
                package = field(GRADER, "read", r.doc.source(key), f"`{line}` installs the grader package")
    status = "read" if sources else "default"
    if package is None and r.preset and r.doc.get("grader.setup") is MISSING and \
            (r.task_dir / GRADER / "pyproject.toml").is_file():
        package = field(GRADER, "inferred", why=f"task.yaml names the preset {r.preset} and has no grader.setup; "
                                                "CORAL's presets install the grader with `uv pip install -e ./grader`, "
                                                "so we install grader/pyproject.toml")
        status = "inferred"
    if package is not None:
        listed = _grader_requirements(r)
        if listed.status == "unresolved":
            return listed, package
        found += listed.value
    if others:
        return unresolved("setup commands that are not `pip install` lines, so we cannot tell what they install: "
                          + "; ".join(f"`{o}`" for o in others), candidates=others), package
    why = "the pip install lines of " + (" and ".join(present) or "no setup command")
    if package is not None:
        why += ", and the dependencies of grader/pyproject.toml except coral"
    return field(list(dict.fromkeys(found)), status, sources[0] if sources else "", why), package


def _hardware(r: _Reader, folders: list[str]) -> Field | None:
    for folder in folders:
        for p in sorted((r.task_dir / folder).rglob("*.py")):
            if p.is_symlink():
                continue
            text, _ = read_text(p)
            for number, line in enumerate((text or "").splitlines(), 1):
                if re.search("cuda", line, re.IGNORECASE):
                    return field("l40", "default", why=f"`cuda` appears at {rel(p, r.root)}:{number}, so the task "
                                                        "needs a GPU; l40 is our default GPU")
    return None


# --- Loop -----------------------------------------------------------------------------------------------------------

def _agents(r: _Reader) -> Field:
    if r.doc.error:
        return unresolved(r.doc.error)
    assignments = r.doc.get("agents.assignments")
    r.doc.used.discard("agents.assignments")        # their runtime and model are listed as dropped
    if assignments is MISSING or assignments == []:
        return r.count("agents.count")
    if not isinstance(assignments, list) or not all(isinstance(a, dict) for a in assignments):
        return unresolved(f"agents.assignments at {r.doc.source('agents.assignments')} is not a list of mappings")
    counts = []
    for i, a in enumerate(assignments):
        r.doc.used.add(f"agents.assignments.{i}.count")
        counts.append(a.get("count", 1))
        if not is_count(counts[-1]):
            return unresolved(f"agents.assignments.{i}.count is {counts[-1]!r}; expected an integer of at least 1")
    r.doc.used.add("agents.count")
    return field(sum(counts), "read", r.doc.source("agents.assignments"),
                 f"the sum of the counts of agents.assignments ({' + '.join(map(str, counts))}); CORAL then ignores "
                 "agents.count")


def _heartbeat(r: _Reader) -> tuple[Field, dict[str, Field]]:
    """after_score, and the settings pivot_after and tidy_every."""
    if r.doc.error:
        return unresolved(r.doc.error), {k: unresolved(r.doc.error) for k in ("pivot_after", "tidy_every")}
    raw = r.doc.get("agents.heartbeat")
    r.doc.used.discard("agents.heartbeat")
    actions: dict[str, tuple[int, str]] = {}        # name -> (every, source); source "" for CORAL's default
    if raw is not MISSING:
        where = r.doc.source("agents.heartbeat")
        good = isinstance(raw, list) and all(isinstance(a, dict) and isinstance(a.get("name"), str)
                                             and is_count(a.get("every")) for a in raw)
        if not good:
            why = f"agents.heartbeat at {where} is not a list of actions with a name and an every of at least 1"
            return unresolved(why), {k: unresolved(why) for k in ("pivot_after", "tidy_every")}
        for i, a in enumerate(raw):
            r.doc.used.update({f"agents.heartbeat.{i}.name", f"agents.heartbeat.{i}.every"})
            actions.setdefault(a["name"], (a["every"], r.doc.source(f"agents.heartbeat.{i}.name")))
    added = [name for name, _ in DEFAULT_HEARTBEAT if name not in actions]
    for name, every in DEFAULT_HEARTBEAT:          # CORAL adds each default action the list does not name
        actions.setdefault(name, (every, ""))
    blocks = [block for name, block in HEARTBEAT_BLOCKS if name in actions]
    if raw is MISSING:
        after = r.default("agents.heartbeat", blocks, "reflect every 1, consolidate every 10, pivot every 5, "
                                                      "lint_wiki every 10")
    else:
        why = "the heartbeat actions reflect, pivot and consolidate"
        if added:
            why += f"; CORAL adds each of its default actions that the list does not name ({', '.join(added)})"
        after = field(blocks, "read", r.doc.source("agents.heartbeat"), why)
    settings = {}
    for name, key in (("pivot", "pivot_after"), ("consolidate", "tidy_every")):
        every, source = actions[name]
        settings[key] = field(every, "read", source, f"heartbeat action {name}, every {every}") if source else \
            r.default(f"agents.heartbeat {name}", every, f"every {every}")
    reflect_every, reflect_source = actions["reflect"]
    if reflect_every != 1:
        r.drop("agents.heartbeat.reflect.every", reflect_every,
               "c3 reflects after every scored attempt; it has no setting for reflecting less often")
    for name, (every, source) in actions.items():
        if name not in dict(HEARTBEAT_BLOCKS):
            r.drop(f"agents.heartbeat.{name}", {"every": every},
                   "no c3 equivalent" + ("" if source else " (CORAL's default action)"))
    return after, settings


def _model(r: _Reader, default: str) -> Field:
    model = r.doc.get("agents.model")
    if model is not MISSING:
        r.drop("agents.model", model, "c3 calls models through OpenRouter; CORAL's agents.model names a model of "
                                      "its agent runtime")
    return field(default, "default", why="our default")


def read_coral(root: Path, c: Candidate, config: Path | None) -> Experiment:
    root = Path(root)
    task_dir = root / c.task
    r = _Reader(root, task_dir, config or Path("task.yaml"))
    if r.preset:
        r.drop("preset", r.preset, "we do not read CORAL's preset files; values it sets are CORAL's defaults here, "
                                   "or inferred")

    # --- Problem
    workspace = _workspace(r)
    editable = (unresolved(f"the workspace is unknown: {workspace.why}") if workspace.status == "unresolved" else
                field(["repo"], workspace.status, workspace.source,
                      "the workspace (problem.workspace) is written to starter/repo/ and submitted as one folder"))
    dependencies, package = _dependencies(r)
    problem: dict[str, Field] = {
        "editable": editable,
        "submit": field("repo", editable.status, editable.source, "the one editable folder")
        if editable.status != "unresolved" else unresolved(editable.why),
        "evaluator": _text(r, "grader.entrypoint", r"[\w.]+:\w+", "module.path:ClassName"),
        "metric": field("score", "default", why="CORAL's grader returns one aggregated score"),
        "direction": _direction(r),
        "timeout_seconds": _timeout(r),
        "instructions": _instructions(r),
        "dependencies": dependencies,
        "private": _private(r),
        "workspace": workspace,
    }
    problem["private_applied"] = _private_applied(problem["private"])
    absent = _private_absent(r, problem["private"])
    if absent is not None:
        problem["private_absent"] = absent
    data = _data(r, workspace, problem["private"])
    if data is not None:
        problem["data"] = data
    if package is not None:
        problem["grader_package"] = package
    problem["grader_args"] = _mapping_or_list(r, "grader.args", dict, {})
    name = r.doc.get("task.name") if not r.doc.error else MISSING
    problem["task_name"] = field(name, "read", r.doc.source("task.name")) if isinstance(name, str) and name else \
        field(experiment_name(root, c.task), "default", why="task.yaml has no task.name; CORAL passes it to the grader")
    hardware = _hardware(r, (workspace.value or []) + ([GRADER] if package is not None else []))
    if hardware is not None:
        problem["hardware"] = hardware

    # --- Loop
    loop = {k: field(v, "default", why="CORAL's loop") for k, v in row("coral").items()}
    groups, agents = r.count("islands.count"), _agents(r)
    loop["groups"] = groups
    if agents.status != "unresolved" and groups.status != "unresolved" and agents.value < groups.value:
        agents = field(groups.value, "inferred", groups.source,
                       f"agents is {agents.value} but islands.count is {groups.value}; c3 ties each agent to one "
                       f"group, so we raise agents to {groups.value}, and more agents run than the repo asked for")
    loop["agents"] = agents
    enabled = r.doc.get("islands.migration.enabled") if not r.doc.error else MISSING
    if enabled is not MISSING:          # CORAL does not migrate when it is false (coral/agent/migration.py)
        where = r.doc.source("islands.migration.enabled")
        loop["exchange"] = (field("none", "read", where, "islands.migration.enabled is false, so CORAL never moves "
                                  "agents between islands") if enabled is False else
                            field(loop["exchange"].value, "read", where, "islands.migration.enabled is true")
                            if enabled is True else
                            unresolved(f"islands.migration.enabled is {enabled!r} at {where}; expected true or false"))
    stop = r.doc.get("run.stop.max_real_attempts") if not r.doc.error else MISSING
    if r.doc.error:
        loop["stop_after"] = unresolved(r.doc.error)
    elif stop is MISSING or stop is None:
        loop["stop_after"] = r.default("run.stop.max_real_attempts", None, "none (no limit)")
    elif is_count(stop):
        loop["stop_after"] = field(stop, "read", r.doc.source("run.stop.max_real_attempts"))
    else:
        loop["stop_after"] = unresolved(f"run.stop.max_real_attempts is {stop!r}; expected an integer of at least 1")
    loop["after_score"], heartbeat = _heartbeat(r)
    values = {k: f.value for k, f in loop.items()}
    if loop["after_score"].status != "unresolved" and conflicts(values):
        loop["after_score"] = unresolved(" ".join(conflicts(values)))

    # --- Settings
    settings = {k: field(v, "default", why="our default" if k in ("model", "usd", "minutes")
                         else "our fixed text" if k.endswith("_prompt") else "the value in c3's examples")
                for k, v in default_settings(values).items()}
    for key, setting in (("islands.migration.every", "every"), ("islands.migration.rank_window", "window"),
                         ("islands.migration.max_per_cycle", "movers")):
        f = r.count(key)
        settings[setting] = f if f.status != "unresolved" else field(settings[setting].value, "unresolved", why=f.why)
    for key, f in heartbeat.items():
        settings[key] = f if f.status != "unresolved" else field(settings[key].value, "unresolved", why=f.why)
    settings["model"] = _model(r, settings["model"].value)

    named = {d["name"] for d in r.dropped}
    for key, value in r.doc.unused():
        if key not in named:
            r.drop(key, value, "no c3 equivalent")
    return Experiment(experiment_name(root, c.task), "coral", experiment_source(root, c.task), problem, loop,
                      settings, r.dropped)
