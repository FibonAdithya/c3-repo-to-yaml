"""Write the swarm folder from an Experiment, and regenerate it from an edited experiment.yaml.

Repo files are copied as bytes and never imported or run. We copy text files only, never follow a symbolic link, and
leave out what c3 itself refuses or drops; every file left out is returned with its reason.
"""
import hashlib
import json
import math
import os
import posixpath
import shutil
import stat
import tempfile
from fnmatch import fnmatchcase
from pathlib import Path

from c3_scaffold import frameworks, report
from c3_scaffold.blocks import BLOCKS, effective_exchange
from c3_scaffold.compiler import compile_loop, default_settings
from c3_scaffold.frameworks import UNRESOLVED
from c3_scaffold.frameworks import value as _value
from c3_scaffold.model import HEADER, Experiment, ExperimentError, Field, load, save
from c3_scaffold.yamlio import dump_all

DEFAULT_IMAGE = "python:3.12"
EXPERIMENT = "experiment.yaml"
PACKAGE = Path(__file__).parent

# What `c3 swarm start` leaves out (c3 docs, "Launch a Swarm"). Names are compared in lower case.
CREDENTIAL_FILES = (".env", ".envrc", ".env.*", ".env-*", ".env~*", "*.env", ".npmrc", ".yarnrc", ".yarnrc.yml",
                    ".pypirc", ".netrc", "_netrc", ".git-credentials", ".pgpass", ".dockercfg", "id_rsa", "id_dsa",
                    "id_ecdsa", "id_ed25519", "*.pem", "*.key", ".c3")
CREDENTIAL_FOLDERS = (".ssh", ".aws", ".gnupg", ".docker", ".kube", ".config", ".c3")
DROPPED_FOLDERS = ("__pycache__", ".git", "node_modules", "target", ".venv", "improved")
DROPPED_SUFFIXES = (".pyc",)

TASK_HEADER = """\
# {name}

This swarm was set up by c3-scaffold from {repo}, task `{task}`. Below the line is the repo's own text, unchanged.
Where it disagrees with this header, follow this header.

## How your work is scored

- Edit {editable}. When you have a change to try, submit it with exactly this command:

      swarm submit {submit} "what you changed"

- Only a submitted change is scored.{scoring}
{runs}- The swarm keeps the results table and reverts changes that are not kept, so skip every step below about git
  (commits, branches, resets) and about `results.tsv`.

---

"""
SWARM_UNRESOLVED = """\
# swarm.yaml is not written yet, because these loop blocks are unresolved:
{blocks}
# Set them in experiment.yaml, then run: c3-scaffold compile {folder}
"""
SWARM_HEADER = "# Written by c3-scaffold from experiment.yaml. Edit experiment.yaml and run `c3-scaffold compile`.\n"
EVALUATOR_HEADER = ("# Written by c3-scaffold. judge/entry.py runs the repo's own evaluator on a clean copy of judge/original/\n"
                    "# with the submitted files on top, and returns c3's objectives, which are always higher-is-better.\n")


def function_timeout(seconds: int) -> str:
    """The evaluator Function's timeout: the task's timeout plus two minutes, rounded up to whole minutes."""
    return f"{math.ceil((seconds + 120) / 60)}m"


def task_header(e: Experiment) -> str:
    editable = e.problem.get("editable")
    paths = _value(editable)
    metric, direction = e.problem.get("metric"), e.problem.get("direction")
    scoring = ""
    if _value(metric) != UNRESOLVED and _value(direction) != UNRESOLVED:
        scoring = f" The evaluator measures `{metric.value}`; {direction.value} is better."
    kind = frameworks.FRAMEWORKS.get(e.framework)
    return TASK_HEADER.format(
        name=e.name, repo=e.source.get("repo", ""), task=e.source.get("task", "."),
        editable=", ".join(f"`{p}`" for p in paths) if isinstance(paths, list) else paths,
        submit=_value(e.problem.get("submit")), scoring=scoring, runs=kind.header(e) if kind else "")


# --- Reading the task folder ----------------------------------------------------------------------------------------

def _folder_reason(name: str) -> str | None:
    low = name.lower()
    if low in CREDENTIAL_FOLDERS:
        return "a credential folder, which c3 does not upload"
    if low in DROPPED_FOLDERS:
        return "a folder that c3 leaves out"
    return None


def _file_reason(name: str) -> str | None:
    low = name.lower()
    if any(fnmatchcase(low, pattern) for pattern in CREDENTIAL_FILES):
        return "a credential file, which c3 does not upload"
    if low.endswith(DROPPED_SUFFIXES):
        return "compiled Python, which c3 leaves out"
    return None


def _is_text(data: bytes) -> bool:
    if b"\x00" in data:
        return False
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _collect(task_dir: Path, root: Path, skip: Path) -> tuple[dict[str, bytes], list[str]]:
    """The text files of the task folder by path relative to it, and the files left out as "`path`: reason"."""
    kept: dict[str, bytes] = {}
    left: list[str] = []
    skip = skip.resolve()

    def leave(p: Path, reason: str) -> None:
        left.append(f"`{Path(os.path.relpath(p, root)).as_posix()}`: {reason}")

    for folder, dirs, names in os.walk(task_dir):
        here = Path(folder)
        keep_dirs = []
        for d in sorted(dirs):
            p = here / d
            reason = ("a symbolic link, which is never followed" if p.is_symlink() else
                      "the output folder itself" if p.resolve() == skip else _folder_reason(d))
            if reason is None:
                keep_dirs.append(d)
            else:
                leave(p, reason)
        dirs[:] = keep_dirs
        for name in sorted(names):
            p = here / name
            mode = os.lstat(p).st_mode
            reason = ("a symbolic link, which is never followed" if stat.S_ISLNK(mode) else
                      "not a regular file" if not stat.S_ISREG(mode) else _file_reason(name))
            if reason is None:
                data = p.read_bytes()
                if _is_text(data):
                    kept[p.relative_to(task_dir).as_posix()] = data
                    continue
                reason = "not a UTF-8 text file, and c3 uploads text only"
            leave(p, reason)
    return kept, left


# --- Generated files ------------------------------------------------------------------------------------------------

def _image_digest(files: dict[str, bytes]) -> str:
    """SHA-256 over the sorted relative paths and bytes of image/, each with its length, so it is the same each run."""
    digest = hashlib.sha256()
    for name in sorted(files):
        raw = name.encode()
        digest.update(f"{len(raw)}:".encode() + raw + f"{len(files[name])}:".encode() + files[name])
    return digest.hexdigest()


def _image(e: Experiment, files: dict[str, bytes]) -> Field:
    current = e.problem.get("image")
    if current is not None and current.status == "read":
        return current
    deps = e.problem.get("dependencies")
    if deps is None or deps.status == "unresolved":
        return Field(None, "unresolved", why="the dependencies are unresolved, so the image cannot be built; settle "
                                             "problem.dependencies, or set problem.image with status read")
    if not files:
        return Field(DEFAULT_IMAGE, "default", why="the task has no third-party dependencies")
    repo = e.source.get("image_repo", "")
    if repo == "":
        return Field(None, "unresolved", why="the task has dependencies, so its image must be built and pushed; "
                                             "name it with --image-repo R, or set source.image_repo or problem.image "
                                             "(status read) in experiment.yaml")
    return Field(f"{repo}/{e.name}:{_image_digest(files)[:12]}", "inferred",
                 why=f"built from image/ and named by the SHA-256 of its files, under --image-repo {repo}")


def _evaluator_doc(e: Experiment) -> dict:
    timeout = e.problem.get("timeout_seconds")
    spec = {"description": f"Runs the repo's own {e.framework} evaluator on the submitted files.",
            "image": _value(e.problem["image"]), "workspace": "judge", "entrypoint": "entry.py:evaluate",
            "inputs": {"version": "files"},
            "outputs": {"objectives": "map", "status": "text", "feedback": "text", "summary": "text"},
            "timeout": function_timeout(timeout.value) if _value(timeout) != UNRESOLVED else UNRESOLVED}
    if "hardware" in e.problem:
        spec["hardware"] = _value(e.problem["hardware"])
    return {"kind": "Function", "metadata": {"name": "evaluator"}, "spec": spec}


def _judge_config(e: Experiment, original: frameworks.Files) -> dict:
    p = e.problem
    config = {name: _value(p.get(name)) for name in ("metric", "direction", "editable", "timeout_seconds")}
    return {**config, **frameworks.get(e.framework).judge_config(e, original)}


def _blocking(e: Experiment) -> list[str]:
    """Unresolved values that the compiler cannot do without: loop blocks, and settings with no value."""
    names = [f"loop.{k}" for k in BLOCKS if k not in e.loop or e.loop[k].status == "unresolved"]
    return names + [f"settings.{k}" for k, f in e.settings.items() if f.status == "unresolved" and f.value is None]


def _swarm_text(e: Experiment, folder: Path) -> str:
    blocking = _blocking(e)
    if blocking:
        return SWARM_UNRESOLVED.format(blocks="\n".join(f"#   {name}" for name in blocking), folder=folder)
    loop = {k: f.value for k, f in e.loop.items()}
    settings = {k: f.value for k, f in e.settings.items()}
    if "working_prompt" in e.settings and e.settings["working_prompt"].status == "default":
        settings["working_prompt"] = default_settings(loop)["working_prompt"]    # our text follows the blocks
    docs = compile_loop(e.name, loop, settings, "starter", ["evaluator.yaml"])
    return dump_all(docs, header=SWARM_HEADER)


def _generate(e: Experiment, folder: Path, original: frameworks.Files) \
        -> tuple[dict[str, bytes | None], dict[str, bytes]]:
    """The regenerated files (None: the file must not exist) and the files of image/. Sets e.problem["image"].
    `original` gives the bytes of a file of judge/original/ by its relative path, or None."""
    if e.framework not in frameworks.FRAMEWORKS:
        raise ExperimentError(f"writing a swarm folder for {e.framework} is not built yet.")
    image_files = frameworks.get(e.framework).image(e, original)
    e.problem["image"] = _image(e, image_files)
    swarm = _swarm_text(e, folder)
    recent = None
    if not _blocking(e) and effective_exchange({k: f.value for k, f in e.loop.items()}) == "move_agents_to_weakest":
        recent = (PACKAGE / "recent.py").read_bytes()
    files = {
        "swarm.yaml": swarm.encode(),
        "evaluator.yaml": dump_all([_evaluator_doc(e)], header=EVALUATOR_HEADER).encode(),
        "judge/config.json": (json.dumps(_judge_config(e, original), indent=2) + "\n").encode(),
        "recent.py": recent,
        "starter/TASK.md": (task_header(e) + str(_value(e.problem.get("instructions")))).encode(),
    }
    return files, image_files


def _write(folder: Path, files: dict[str, bytes]) -> None:
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def _check_target(out: Path, root: Path, force: bool) -> None:
    if not out.parent.is_dir():
        raise ExperimentError(f"the folder {out.parent} does not exist, so {out} cannot be written.")
    target, repo = out.resolve(), Path(root).resolve()
    if target == repo or target in repo.parents:
        raise ExperimentError(f"{out} is the repo or a folder that holds it; choose another output folder with -o.")
    if not (out.exists() or out.is_symlink()):
        return
    if not force:
        raise ExperimentError(f"{out} already exists; nothing was changed. Pass --force to replace it.")
    if out.is_symlink() or not out.is_dir():
        raise ExperimentError(f"{out} is not a folder, so --force does not replace it.")
    if not any(out.iterdir()):
        return
    ours = out / EXPERIMENT
    try:
        text = ours.read_text(encoding="utf-8") if ours.is_file() and not ours.is_symlink() else ""
    except (OSError, UnicodeDecodeError):
        text = ""
    if not text.startswith(HEADER):
        raise ExperimentError(f"{out} was not written by c3-scaffold (it has no {EXPERIMENT} of ours), so --force "
                              "does not replace it.")
    try:
        load(ours)
    except ExperimentError as err:
        raise ExperimentError(f"{out} holds an {EXPERIMENT} of ours that does not load ({err}), so --force does not "
                              "replace it; remove the folder by hand if you want it replaced.") from None


def write_folder(e: Experiment, root: Path, out: Path, *, force: bool = False) -> list[str]:
    """Write the swarm folder for `e`, read from the repo at `root`. Return the repo files left out, with reasons."""
    root, out = Path(root), Path(out).absolute()
    _check_target(out, root, force)
    if e.framework not in frameworks.FRAMEWORKS:
        raise ExperimentError(f"writing a swarm folder for {e.framework} is not built yet.")
    kind = frameworks.get(e.framework)
    task_dir = root / e.source.get("task", ".")
    task_files, left_out = _collect(task_dir, root, out)
    for folder in kind.folders(e):
        if not (task_dir / folder).resolve().is_relative_to(root.resolve()):
            raise ExperimentError(f"the folder {folder} (from the task folder) is outside the repo, so it is not copied.")
        extra, left = _collect(task_dir / folder, root, out)
        task_files.update({posixpath.join(folder, k): v for k, v in extra.items()})
        left_out += left
    e.left_out = left_out
    original, starter = kind.layout(e, task_files)
    generated, image_files = _generate(e, out, frameworks.Files(original.get, lambda: list(original)))  # raises before writing
    files: dict[str, bytes] = {
        **{f"judge/original/{k}": v for k, v in original.items()},
        **{f"judge/{k}": v for k, v in kind.judge_files(e, task_files).items()},
        **{f"starter/{k}": v for k, v in starter.items()},
        "judge/entry.py": (PACKAGE / "adapters" / kind.adapter).read_bytes(),
        "judge/common.py": (PACKAGE / "adapters" / "common.py").read_bytes(),
        **{k: v for k, v in generated.items() if v is not None},
        **{f"image/{k}": v for k, v in image_files.items()},
    }
    build = Path(tempfile.mkdtemp(prefix=f".{out.name}-", dir=out.parent))
    try:
        build.chmod(0o755)                               # mkdtemp makes the folder private to the user
        _write(build, files)
        save(e, build / EXPERIMENT)
        # Written here, so that the output folder appears complete or not at all. The report names the final folder.
        (build / "REPORT.md").write_text(report.render(e, left_out, out, files_in=build), encoding="utf-8")
        if out.exists():
            shutil.rmtree(out)
        build.rename(out)
    except BaseException:
        shutil.rmtree(build, ignore_errors=True)
        raise
    return left_out


def _check_editable_present(e: Experiment, out: Path) -> None:
    """compile copies no repo files, so every editable path must already be in starter/ and in judge/original/."""
    editable = e.problem.get("editable")
    if editable is None or editable.status == "unresolved" or not isinstance(editable.value, list):
        return
    for path in editable.value:
        norm = posixpath.normpath(str(path))
        missing = [where for where in ("starter", "judge/original") if not (out / where / norm).exists()]
        if missing:
            raise ExperimentError(f"the editable path {path} is not in {' or '.join(f'{m}/' for m in missing)} of "
                                  f"{out}; compile copies no repo files, so run c3-scaffold on the repo again. "
                                  "Nothing was changed.")


def _read_original(out: Path, name: str) -> bytes | None:
    """A regular file of judge/original/, as compile finds it, or None."""
    p = out / "judge" / "original" / posixpath.normpath(name)
    return p.read_bytes() if p.is_file() and not p.is_symlink() else None


def _original_names(out: Path) -> list[str]:
    """The regular files of judge/original/, by path relative to it."""
    base = out / "judge" / "original"
    return [p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file() and not p.is_symlink()]


def compile_folder(out: Path) -> Experiment:
    """Regenerate swarm.yaml, evaluator.yaml, judge/config.json, recent.py, image/, starter/TASK.md and REPORT.md from
    the folder's experiment.yaml. judge/original/, judge/entry.py and the rest of starter/ are left as they are. experiment.yaml is saved again
    only when the image's name or status changed, with that one field updated."""
    out = Path(out).absolute()
    e = load(out / EXPERIMENT)
    _check_editable_present(e, out)
    stored = e.problem.get("image")
    original = frameworks.Files(lambda name: _read_original(out, name), lambda: _original_names(out))
    generated, image_files = _generate(e, out, original)   # raises before writing
    image = e.problem["image"]
    if stored is None or (stored.value, stored.status) != (image.value, image.status):
        save(e, out / EXPERIMENT)                       # _generate changes no other field of e
    for name, data in generated.items():
        if data is None:
            (out / name).unlink(missing_ok=True)
        else:
            _write(out, {name: data})
    if (out / "image").exists():
        shutil.rmtree(out / "image")
    _write(out / "image", image_files)
    (out / "REPORT.md").write_text(report.render(e, e.left_out, out), encoding="utf-8")
    return e
