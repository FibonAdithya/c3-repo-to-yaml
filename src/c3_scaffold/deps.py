"""Python dependencies of a task, and the Dockerfile that installs them. Code is parsed with `ast`, never imported."""
import ast
import json
import posixpath
import re
import shlex
import sys
import tomllib
from pathlib import Path

from c3_scaffold.model import Field
from c3_scaffold.readers import field, parse_python, read_text, rel, unresolved

BASE_IMAGE = "python:3.12-slim-bookworm"
UV_VERSION = "0.11.26"
PROBLEM = "/opt/problem"       # where a Karpathy-style image keeps the project and its environment
HOME = "/opt/home"             # the image's HOME, which holds the prepared data
# CORAL at the commit we read. PyPI's `coral` is not known to be this project, so CORAL is never installed by name.
CORAL_GIT = "git+https://github.com/Human-Agent-Society/CORAL@0123dfb939b35228cf2c1fde224cd0561e727408"
# Import names whose package on PyPI has another name.
PACKAGE_NAMES = {"cv2": "opencv-python", "sklearn": "scikit-learn", "PIL": "pillow", "yaml": "pyyaml",
                 "skimage": "scikit-image"}


def _requirements(path: Path, shown: str) -> Field:
    text, why = read_text(path)
    if text is None:
        return unresolved(why)
    found: list[str] = []
    first = 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = re.split(r"(?:^|\s)#", raw, maxsplit=1)[0].strip()
        if line == "":
            continue
        if line.startswith("-") or "://" in line or line.startswith("git+"):
            return unresolved(f"{shown}:{number} is `{line}`, and we cannot tell what it installs")
        found.append(line)
        first = first or number
    return field(found, "read", f"{shown}:{first or 1}")


def _pyproject(path: Path, shown: str) -> Field | None:
    """`project.dependencies`, or None when the file does not list them."""
    text, why = read_text(path)
    if text is None:
        return unresolved(why)
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError as err:
        return unresolved(f"{path.name} is not valid TOML: {err}")
    project = doc.get("project")
    deps = project.get("dependencies") if isinstance(project, dict) else None
    if deps is None:
        return None
    if not isinstance(deps, list) or not all(isinstance(d, str) for d in deps):
        return unresolved(f"project.dependencies in {path.name} is not a list of strings")
    line, in_project = 1, False
    for number, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        if stripped.startswith("["):
            in_project = stripped == "[project]"
        elif in_project and re.match(r"dependencies\s*=", stripped):
            line = number
            break
    return field(list(deps), "read", f"{shown}:{line}")


def _is_local(name: str, places: list[Path]) -> bool:
    return any((p / f"{name}.py").is_file() or (p / name).is_dir() for p in places)


def _requirement_name(requirement: str) -> str:
    match = re.match(r"[A-Za-z0-9][A-Za-z0-9._-]*", requirement)
    return re.sub(r"[-_.]+", "-", match.group(0)).lower() if match else ""


def _with_openevolve(listed: Field, folder: Path, code: list[Path], root: Path) -> Field:
    """`listed`, with `openevolve` added when the code imports it and the file does not name it."""
    if listed.status == "unresolved" or "openevolve" in [_requirement_name(r) for r in listed.value]:
        return listed
    for p in code:
        full = folder / p
        tree = parse_python(full)[0] if full.suffix == ".py" else None
        if tree is None:
            continue
        line = next((n.lineno for n in ast.walk(tree) if _imports_openevolve(n)), None)
        if line is not None:
            return field([*listed.value, "openevolve"], "inferred", listed.source,
                         f"{listed.source.rsplit(':', 1)[0]} as written, and openevolve because "
                         f"{rel(full, root)}:{line} imports it")
    return listed


def _imports_openevolve(node: ast.AST) -> bool:
    if isinstance(node, ast.Import):
        return any(a.name.split(".")[0] == "openevolve" for a in node.names)
    return isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "openevolve"


def python_dependencies(folder: Path, code: list[Path], *, root: Path | None = None) -> Field:
    """The requirement strings of the task in `folder`. `code` paths are relative to `folder`; sources are relative
    to `root` (default `folder`)."""
    folder = Path(folder)
    root = Path(root) if root is not None else folder
    listed: Field | None = None
    if (folder / "requirements.txt").is_file():
        listed = _requirements(folder / "requirements.txt", rel(folder / "requirements.txt", root))
    elif (folder / "pyproject.toml").is_file():
        listed = _pyproject(folder / "pyproject.toml", rel(folder / "pyproject.toml", root))
    if listed is not None:
        return _with_openevolve(listed, folder, code, root)
    names: dict[str, str] = {}          # package name -> first place it is imported
    for p in code:
        full = folder / p
        if full.suffix != ".py":
            continue
        tree, why = parse_python(full)
        if tree is None:
            return unresolved(f"cannot read the imports: {why}")
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                tops = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                tops = [node.module.split(".")[0]]
            else:
                continue
            for top in tops:
                if top in sys.stdlib_module_names or _is_local(top, [full.parent, folder]):
                    continue
                names.setdefault(PACKAGE_NAMES.get(top, top), f"{rel(full, root)}:{node.lineno} ({top})")
    if not names:
        return field([], "inferred", why="no third-party imports in the code and no requirements file")
    packages = sorted(names)
    return field(packages, "inferred", names[packages[0]],
                 "third-party imports, as there is no requirements file: " + ", ".join(names[n] for n in packages))


def dockerfile(deps: list[str], *, coral: bool = False, project: bool = False, prepare: str | None = None,
               files: list[str] = ()) -> str | None:
    """A Dockerfile for the evaluator's image, or None when the plain base image is enough.

    Without `project`, `deps` are installed with pip. With `project`, the files (`pyproject.toml`, `uv.lock` when
    present, and the protected files) are copied to /opt/problem and `uv sync` builds the environment there. `prepare`
    is the preparation command, already rewritten to run with the image's Python; it runs in /opt/problem with
    HOME=/opt/home, so the data it writes is in the image, and the adapter sets the same HOME.

    With `coral`, CORAL is installed from its git commit first (pip needs git for that), then `deps`, then each folder
    in `files` (a local grader package, copied into image/) with `--no-deps`, because its own list names `coral`."""
    if coral:
        return _coral_dockerfile(deps, files)
    if not (deps or project or prepare is not None):
        return None
    if not (project or prepare is not None):
        return f"FROM {BASE_IMAGE}\nRUN pip install --no-cache-dir {' '.join(shlex.quote(d) for d in deps)}\n"
    lines = [f"FROM {BASE_IMAGE}"]
    if project:
        lines += [f"RUN pip install --no-cache-dir uv=={UV_VERSION}",
                  f"ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT={PROBLEM}/.venv"]
    elif deps:
        lines.append(f"RUN pip install --no-cache-dir {' '.join(shlex.quote(d) for d in deps)}")
    lines.append(f"WORKDIR {PROBLEM}")
    lines += [f"COPY {json.dumps([name, posixpath.join(PROBLEM, name)])}" for name in files]
    if project:
        frozen = " --frozen" if "uv.lock" in files else ""
        lines.append(f"RUN uv sync --no-install-project{frozen} && uv cache clean")
    lines += [f"ENV HOME={HOME}", f"RUN mkdir -p {HOME}"]
    if prepare is not None:
        lines.append(f"RUN {prepare}")
    lines.append(f"RUN chmod -R a+rX {HOME} {PROBLEM}")
    return "\n".join(lines) + "\n"


def _coral_dockerfile(deps: list[str], packages: list[str]) -> str:
    lines = [f"FROM {BASE_IMAGE}",
             "RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*",
             f"RUN pip install --no-cache-dir {CORAL_GIT}"]
    if deps:
        lines.append(f"RUN pip install --no-cache-dir {' '.join(shlex.quote(d) for d in deps)}")
    for name in packages:
        target = posixpath.join("/opt", name)
        lines += [f"COPY {json.dumps([name, target])}", f"RUN pip install --no-cache-dir --no-deps {target}"]
    # CORAL's TaskGrader.get_python_command runs a program with `uv run` when uv is on the PATH and the codebase has a
    # pyproject.toml; without uv it uses the image's Python, which has the dependencies. The build fails if any
    # package brought uv in.
    lines.append("RUN ! command -v uv")
    return "\n".join(lines) + "\n"
