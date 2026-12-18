"""Evaluator for a CORAL task, written by c3-scaffold. c3 calls `evaluate(version)`.

`config.json`, `common.py`, `original/` (the workspace as `repo/` and the grader package as `grader/`) and `private/`
(the task's `grader.private` files) are beside this file. For each evaluation we copy `original/` to a fresh folder
under the temporary folder, put the submitted `repo` folder over it, copy `private/` to `.coral/private` beside it as
CORAL does, and run the task's grader in a child process with the task's timeout. The child does what CORAL's grader
worker does (coral/grader/subprocess_grader.py): it resolves `grader.entrypoint`, builds `GraderConfig` from the
`grader` section of config.json, sets `private_dir`, and calls `grade` on the overlaid `repo` folder. The score is the
bundle's `aggregated`. The image has CORAL and the grader installed and no `uv`, so the grader runs programs with the
image's Python. The child sends its result over a pipe (common.run_child_with_result). This file imports only the
standard library; the child imports CORAL and the grader. Python 3.12.
"""
import importlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
CHILD_FLAG = "--child"


def _config() -> dict:
    with open(os.path.join(HERE, "config.json"), encoding="utf-8") as handle:
        return json.load(handle)


_COMMON = []


def _common():
    """common.py beside this file, loaded by its path under a name of its own, because c3's runner may already hold
    a module named `common`."""
    if not _COMMON:
        spec = importlib.util.spec_from_file_location(f"c3_scaffold_judge_common_{id(_COMMON)}",
                                                      os.path.join(HERE, "common.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _COMMON.append(module)
    return _COMMON[0]


def evaluate(version: str) -> dict:
    common = _common()
    config = _config()
    work = tempfile.mkdtemp(prefix="c3-judge-")
    try:
        task = os.path.join(work, "task")
        why = common.overlay(version, os.path.join(HERE, "original"), config["editable"], task)
        if why is not None:
            return common.result(None, config, "rejected", why)
        private = os.path.join(work, ".coral", "private")      # CORAL's grader writes eval logs beside it
        if os.path.isdir(os.path.join(HERE, "private")):
            shutil.copytree(os.path.join(HERE, "private"), private, symlinks=True)
        else:
            os.makedirs(private)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": work}
        # The child gets the result descriptor's number as its last argument (run_child_with_result appends it).
        command = [sys.executable, os.path.join(HERE, "entry.py"), CHILD_FLAG, os.path.join(task, "repo"), private]
        run = common.run_child_with_result(command, work, config["timeout_seconds"], env)
        tail = common.output_tail(run.stdout, run.stderr)
        if run.lost:
            return common.result(None, config, "crashed", f"{common.LOST}.\n{tail}")
        if run.timed_out:
            return common.result(None, config, "timeout",
                                 f"the grading ran longer than {config['timeout_seconds']} s and was stopped.\n{tail}")
        if run.code != 0:      # a result is trusted only from a child that finished normally
            return common.result(None, config, "crashed", f"the grader exited with code {run.code}.\n{tail}")
        data = common.first_document(run.result)
        if not (isinstance(data, dict) and "score" in data and isinstance(data.get("feedback"), str)):
            return common.result(None, config, "crashed", f"the grader exited without a result.\n{tail}")
        # common.result gives no objectives for a None score (CORAL's failed evaluation) or anything not a number.
        return common.result(data["score"], config, "valid", data["feedback"])
    finally:
        shutil.rmtree(work, ignore_errors=True)


# --- The child: runs in its own process, imports CORAL and the task's grader ----------------------------------------

def _plain(value):
    """The aggregated score as json can write it: None, a number (NaN included) or the text of anything else."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return str(value)


def _feedback(bundle) -> str:
    lines = [str(bundle.feedback)] if getattr(bundle, "feedback", None) else []
    for name, score in (getattr(bundle, "scores", None) or {}).items():
        explanation = getattr(score, "explanation", None)
        if explanation:
            lines.append(f"{name}: {explanation}")
    return "\n".join(lines)


def _child(repo: str, private: str, result_fd: int) -> None:
    import asyncio
    sys.path[:] = [p for p in sys.path if os.path.abspath(p or ".") != HERE]   # judge files must not shadow modules
    config = _config()
    from coral.config import GraderConfig
    from coral.grader.task_grader import TaskGrader
    from coral.types import Task
    spec = config["grader"]["entrypoint"]
    if ":" not in spec:
        raise ValueError(f"grader.entrypoint must be 'module.path:ClassName', got {spec!r}")
    module_name, class_name = spec.rsplit(":", 1)
    cls = getattr(importlib.import_module(module_name), class_name, None)
    if not isinstance(cls, type) or not issubclass(cls, TaskGrader):
        raise TypeError(f"{spec} must resolve to a TaskGrader subclass, got {cls!r}")
    grader = cls(config=GraderConfig(**config["grader"]))
    grader.private_dir = private
    task = config["task"]
    tasks = [Task(id=task["id"], name=task["name"], description=task["description"],
                  metadata={"budget_class": "real"})]
    bundle = asyncio.run(grader.grade(repo, tasks))
    _common().send_result(result_fd, {"score": _plain(bundle.aggregated), "feedback": _feedback(bundle)})


if __name__ == "__main__" and len(sys.argv) == 5 and sys.argv[1] == CHILD_FLAG:
    # First, before any repo code runs: no process the grader starts may inherit the result descriptor.
    _result_fd = _common().claim_result_fd(sys.argv[4])
    try:
        _child(sys.argv[2], sys.argv[3], _result_fd)
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
