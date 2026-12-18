"""Find which framework a repo uses, and the helpers that every reader shares.

Nothing here imports or runs code from the analysed repo: Python files are parsed with `ast`, YAML with
`yaml.safe_load` and `yaml.compose`, and everything else is read as text.
"""
import ast
import dataclasses
import os
import posixpath
import re
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from c3_scaffold.model import Experiment, ExperimentError, Field

SKIPPED_FOLDERS = frozenset({".git", ".venv", "node_modules", "target"})
KARPATHY_MARKERS = ("results.tsv", "grep", "git reset", "LOOP FOREVER")
# Top-level sections of an OpenEvolve config; a YAML mapping with one of them is listed as a config.
OPENEVOLVE_KEYS = ("max_iterations", "llm", "prompt", "database", "evaluator")
MISSING = object()


@dataclass
class Candidate:
    framework: str
    task: Path              # relative to the repo root; Path(".") for the root itself
    configs: list[Path]     # relative to the task folder
    # YAML files beside the configs that do not load, relative to the task folder. Any of them may be the task's
    # config, so the reader names them rather than take defaults.
    broken: list[Path] = dataclasses.field(default_factory=list)


# --- Reading files safely ------------------------------------------------------------------------------------------

def read_text(path: Path) -> tuple[str | None, str]:
    """The text of a file, or None and the reason it cannot be read."""
    try:
        data = Path(path).read_bytes()
    except OSError as err:
        return None, f"cannot read {Path(path).name}: {err.strerror or err}"
    try:
        return data.decode("utf-8"), ""
    except UnicodeDecodeError as err:
        return None, f"{Path(path).name} is not UTF-8 ({err.reason} at byte {err.start})"


def parse_python(path: Path) -> tuple[ast.Module | None, str]:
    """The syntax tree of a Python file, or None and the reason. The file is parsed, never imported."""
    text, why = read_text(path)
    if text is None:
        return None, why
    try:
        with warnings.catch_warnings():       # an invalid escape in the repo's code is the repo's, not ours to print
            warnings.simplefilter("ignore", SyntaxWarning)
            return ast.parse(text, filename=str(path)), ""
    except (SyntaxError, ValueError) as err:
        line = f" at line {err.lineno}" if isinstance(err, SyntaxError) and err.lineno is not None else ""
        return None, f"{Path(path).name} does not parse as Python{line}: {getattr(err, 'msg', err)}"


def yaml_lines(text: str) -> dict[str, int]:
    """The 1-based line of every key, by dotted name ("llm.primary_model", "llm.models.1.name").

    Raises ValueError for an alias that refers to a node containing it, because such a document has no finite form."""
    lines: dict[str, int] = {}
    seen: set[int] = set()

    def walk(node: yaml.Node, prefix: str, path: frozenset[int]) -> None:
        if not isinstance(node, (yaml.MappingNode, yaml.SequenceNode)):
            return
        if id(node) in path:
            raise ValueError(f"a recursive alias at line {node.start_mark.line + 1}")
        if id(node) in seen:            # an alias to a node already walked: its keys have their lines already
            return
        seen.add(id(node))
        path = path | {id(node)}
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                name = f"{prefix}{key.value}" if isinstance(key, yaml.ScalarNode) else f"{prefix}?"
                lines[name] = key.start_mark.line + 1
                walk(value, name + ".", path)
        else:
            for i, item in enumerate(node.value):
                lines[f"{prefix}{i}"] = item.start_mark.line + 1
                walk(item, f"{prefix}{i}.", path)

    root = yaml.compose(text, Loader=yaml.SafeLoader)
    if root is not None:
        walk(root, "", frozenset())
    return lines


def load_yaml(path: Path) -> tuple[Any, dict[str, int], str]:
    """The document, the line of each key, and "" — or MISSING, {} and the reason it cannot be read."""
    text, why = read_text(path)
    if text is None:
        return MISSING, {}, why
    try:
        lines = yaml_lines(text)        # first, so that a recursive alias is refused before it is constructed
        return yaml.safe_load(text), lines, ""
    except Exception as err:            # PyYAML also raises ValueError (a date such as 2001-13-45) and others
        return MISSING, {}, f"{Path(path).name} is not valid YAML: {' '.join(str(err).split())}"


def rel(path: Path, root: Path) -> str:
    """`path` relative to `root`, with forward slashes."""
    return Path(os.path.relpath(path, root)).as_posix()


def field(value: Any, status: str, source: str = "", why: str = "", candidates: list[str] | None = None) -> Field:
    return Field(value, status, source, why, list(candidates or []))


def unresolved(why: str, candidates: list[str] | None = None) -> Field:
    return Field(None, "unresolved", "", why, list(candidates or []))


class YamlDoc:
    """One YAML config of a task (an OpenEvolve config, a CORAL task.yaml): values by dotted name, the line of each
    key, and which keys we used."""

    def __init__(self, root: Path, task_dir: Path, config: Path | None):
        self.doc: dict = {}
        self.lines: dict[str, int] = {}
        self.error = ""
        self.shown = ""
        self.used: set[str] = set()
        if config is None:
            return
        self.shown = rel(task_dir / config, root)
        doc, lines, why = load_yaml(task_dir / config)
        if why:
            self.error = f"cannot read the config {self.shown}: {why}"
        elif not isinstance(doc, dict):
            self.error = f"the config {self.shown} does not hold a mapping at the top level"
        else:
            self.doc, self.lines = doc, lines

    def get(self, dotted: str) -> Any:
        """The value at a dotted name, or MISSING. Marks the name as used."""
        node: Any = self.doc
        for part in dotted.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
            else:
                return MISSING
        self.used.add(dotted)
        return node

    def source(self, dotted: str) -> str:
        return f"{self.shown}:{self.lines.get(dotted, 1)}"

    def leaves(self) -> list[tuple[str, Any]]:
        """Every leaf by dotted name. Lists are leaves unless every item is a mapping."""
        out: list[tuple[str, Any]] = []

        def walk(value: Any, name: str) -> None:
            if isinstance(value, dict) and value:
                for k, v in value.items():
                    walk(v, f"{name}.{k}" if name else str(k))
            elif isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
                for i, v in enumerate(value):
                    walk(v, f"{name}.{i}")
            else:
                out.append((name, value))

        walk(self.doc, "")
        return out

    def unused(self) -> list[tuple[str, Any]]:
        def covered(name: str) -> bool:
            parts = name.split(".")
            return any(".".join(parts[:n]) in self.used for n in range(1, len(parts) + 1))
        return [(name, value) for name, value in self.leaves() if not covered(name)]


# --- Naming and provenance -----------------------------------------------------------------------------------------

def experiment_name(root: Path, task: Path) -> str:
    """The task folder's name, or the repo's when the task is the root, in a form Docker accepts in an image name."""
    base = Path(root).resolve().name if task == Path(".") else task.name
    name = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")
    return name or "task"


def _git_dir(root: Path) -> Path | None:
    dot_git = root / ".git"
    if dot_git.is_dir():
        return dot_git
    text, _ = read_text(dot_git)
    if text is not None and text.startswith("gitdir:"):
        target = Path(text[len("gitdir:"):].strip())
        return target if target.is_absolute() else root / target
    return None


def git_commit(root: Path) -> str:
    """The commit that HEAD names, read from `.git` as text without running git, or "" when it cannot be found."""
    git_dir = _git_dir(Path(root))
    if git_dir is None:
        return ""
    head, _ = read_text(git_dir / "HEAD")
    if head is None:
        return ""
    head = head.strip()
    if re.fullmatch(r"[0-9a-f]{40}", head):
        return head
    if not head.startswith("ref:"):
        return ""
    ref = head[len("ref:"):].strip()
    common_text, _ = read_text(git_dir / "commondir")
    dirs = [git_dir] + ([git_dir / common_text.strip()] if common_text else [])
    for d in dirs:
        text, _ = read_text(d / ref)
        if text is not None and re.fullmatch(r"[0-9a-f]{40}", text.strip()):
            return text.strip()
        packed, _ = read_text(d / "packed-refs")
        for line in (packed or "").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[1] == ref and re.fullmatch(r"[0-9a-f]{40}", parts[0]):
                return parts[0]
    return ""


def experiment_source(root: Path, task: Path) -> dict[str, str]:
    return {"repo": str(root), "commit": git_commit(root), "task": task.as_posix()}


def submit_path(editable: Field) -> Field:
    """The one path given to `swarm submit`: the editable path, or the deepest folder that holds all of them."""
    if editable.status == "unresolved" or not isinstance(editable.value, list) or not editable.value:
        detail = f": {editable.why}" if editable.why else ""
        return unresolved(f"editable is unresolved, so the path to submit is unknown{detail}")
    paths = sorted({posixpath.normpath(str(p)) for p in editable.value})
    if len(paths) == 1:
        return field(paths[0], editable.status, editable.source, "the one editable path")
    common = posixpath.commonpath(paths)
    if common in ("", "."):
        return unresolved("swarm submit takes one path, and the editable files share no folder below the task "
                          "folder; `swarm submit .` is untested", candidates=paths)
    return field(common, "inferred", editable.source, f"the deepest folder that holds all editable paths: {', '.join(paths)}")


# --- Detection -----------------------------------------------------------------------------------------------------

def _is_coral(task_yaml: Path) -> bool:
    doc, _, why = load_yaml(task_yaml)
    if why or not isinstance(doc, dict) or "task" not in doc:
        return False
    grader = doc.get("grader")
    return isinstance(grader, dict) and "entrypoint" in grader


def _is_karpathy(program: Path) -> bool:
    text, _ = read_text(program)
    return text is not None and sum(marker in text for marker in KARPATHY_MARKERS) >= 2


def _has_evaluate(evaluator: Path) -> bool:
    """A top-level `evaluate` with at most one required argument."""
    tree, _ = parse_python(evaluator)
    if tree is None:
        return False
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "evaluate":
            a = node.args
            positional = len(a.posonlyargs) + len(a.args) - len(a.defaults)
            keyword_only = sum(d is None for d in a.kw_defaults)
            return positional + keyword_only <= 1
    return False


def imports_openevolve(tree: ast.Module) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(n.name.split(".")[0] == "openevolve" for n in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "openevolve":
            return True
    return False


def openevolve_configs(folder: Path) -> list[tuple[Path, dict]]:
    """YAML files in `folder` and `folder/configs` whose top level holds an OpenEvolve section, sorted."""
    found = []
    for where in (folder, folder / "configs"):
        if not where.is_dir():
            continue
        for p in sorted(where.iterdir()):
            if p.suffix in (".yaml", ".yml") and p.is_file():
                doc, _, why = load_yaml(p)
                if not why and isinstance(doc, dict) and any(k in doc for k in OPENEVOLVE_KEYS):
                    found.append((p.relative_to(folder), doc))
    return sorted(found, key=lambda pair: pair[0].as_posix())


def broken_yaml(folder: Path) -> list[Path]:
    """YAML files in `folder` and `folder/configs` that do not load, relative to `folder`, sorted."""
    found = []
    for where in (folder, folder / "configs"):
        if where.is_dir():
            found += [p.relative_to(folder) for p in sorted(where.iterdir())
                      if p.suffix in (".yaml", ".yml") and p.is_file() and load_yaml(p)[2]]
    return sorted(found, key=lambda p: p.as_posix())


def _states_max_iterations(path: Path) -> bool:
    """A line of the file starts with `max_iterations:`, read as text (for a file that does not load as YAML)."""
    text, _ = read_text(path)
    return text is not None and re.search(r"^max_iterations\s*:", text, re.M) is not None


def _openevolve(folder: Path) -> Candidate | None:
    if not (folder / "evaluator.py").is_file() or not _has_evaluate(folder / "evaluator.py"):
        return None
    configs = openevolve_configs(folder)
    broken = broken_yaml(folder)
    if not any("max_iterations" in doc for _, doc in configs) and \
            not any(_states_max_iterations(folder / p) for p in broken):
        trees = (parse_python(p)[0] for p in sorted(folder.glob("*.py")) if p.is_file())
        if not any(t is not None and imports_openevolve(t) for t in trees):
            return None
    return Candidate("openevolve", Path("."), [p for p, _ in configs], broken)


def detect(root: Path) -> list[Candidate]:
    """Every task in the repo, sorted by task folder and then framework."""
    root = Path(root)
    found: list[Candidate] = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_FOLDERS)
        here = Path(folder)
        task = Path(os.path.relpath(here, root))
        if "task.yaml" in files and _is_coral(here / "task.yaml"):
            found.append(Candidate("coral", task, [Path("task.yaml")]))
        oe = _openevolve(here)
        if oe is not None:
            found.append(Candidate("openevolve", task, oe.configs, oe.broken))
        programs = sorted(f for f in files if f.lower().endswith("program.md") and _is_karpathy(here / f))
        if programs:
            found.append(Candidate("karpathy", task, [Path(f) for f in programs]))
    return sorted(found, key=lambda c: (c.task.as_posix(), c.framework))


def read(root: Path, c: Candidate, config: Path | None) -> Experiment:
    from c3_scaffold.frameworks import FRAMEWORKS     # imported here: the framework modules import this package
    if c.framework in FRAMEWORKS:
        return FRAMEWORKS[c.framework].read(root, c, config)
    raise ExperimentError(f"unknown framework {c.framework!r}.")
