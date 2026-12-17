"""Evaluator for an OpenEvolve task, written by c3-scaffold. c3 calls `evaluate(version)`.

`config.json`, `common.py` and `original/` (the task folder as it was in the repo) are beside this file. For each
evaluation we copy `original/` to a fresh folder under the temporary folder, put the submitted program over it, and run
the task's own `evaluate(program_path)` in a child process with the task's timeout. The child sends its result as one
JSON document over a pipe that the evaluator's own processes do not get (common.run_child_with_result), because
evaluators print freely and a file could be overwritten. Standard library only, Python 3.12.
"""
import asyncio
import importlib.util
import inspect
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


def _score(value) -> float | None:
    """The metric as OpenEvolve's get_fitness_score reads combined_score: a boolean is a flag, not a score."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _feedback(metrics: dict, artifacts: dict) -> str:
    lines = ["metrics: " + json.dumps(metrics, sort_keys=True)]
    for name, text in artifacts.items():
        lines.append(f"{name}:\n{text}")
    return "\n".join(lines)


def evaluate(version: str) -> dict:
    common = _common()
    config = _config()
    work = tempfile.mkdtemp(prefix="c3-judge-")
    try:
        task = os.path.join(work, "task")
        why = common.overlay(version, os.path.join(HERE, "original"), config["editable"], task)
        if why is not None:
            return common.result(None, config, "rejected", why)
        program = os.path.join(task, config["program"])
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": work}
        # The child gets the result descriptor's number as its last argument (run_child_with_result appends it).
        command = [sys.executable, os.path.join(HERE, "entry.py"), CHILD_FLAG, task, config["evaluator"], program]
        run = common.run_child_with_result(command, task, config["timeout_seconds"], env)
        tail = common.output_tail(run.stdout, run.stderr)
        if run.lost:
            return common.result(None, config, "crashed", f"{common.LOST}.\n{tail}")
        if run.timed_out:
            return common.result(None, config, "timeout",
                                 f"the evaluation ran longer than {config['timeout_seconds']} s and was stopped.\n{tail}")
        if run.code != 0:      # a result is trusted only from a child that finished normally
            return common.result(None, config, "crashed", f"the evaluator exited with code {run.code}.\n{tail}")
        data = common.first_document(run.result)
        if not (isinstance(data, dict) and isinstance(data.get("metrics"), dict)
                and isinstance(data.get("artifacts"), dict)):
            return common.result(None, config, "crashed", f"the evaluator exited without a result.\n{tail}")
        metrics, artifacts = data["metrics"], data["artifacts"]
        return common.result(_score(metrics.get(config["metric"])), config, "valid", _feedback(metrics, artifacts))
    finally:
        shutil.rmtree(work, ignore_errors=True)


# --- The child: runs in its own process, in the overlaid task folder ------------------------------------------------

def _plain(value):
    """A value that json can write. Numbers stay numbers (NaN included); anything else becomes its text."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return str(value)


def _child(task: str, evaluator: str, program: str, result_fd: int) -> None:
    sys.path[0] = task              # replaces this file's folder, as OpenEvolve puts the evaluator's folder first
    spec = importlib.util.spec_from_file_location("evaluation_module", os.path.join(task, evaluator))
    module = importlib.util.module_from_spec(spec)
    sys.modules["evaluation_module"] = module
    spec.loader.exec_module(module)
    returned = module.evaluate(program)
    if inspect.isawaitable(returned):
        async def wait(awaitable):
            return await awaitable
        returned = asyncio.run(wait(returned))
    if isinstance(returned, dict):
        metrics, artifacts = returned, {}
    elif hasattr(returned, "metrics"):
        metrics, artifacts = returned.metrics, getattr(returned, "artifacts", None) or {}
    else:
        raise TypeError(f"evaluate returned {type(returned).__name__}, not a dictionary or an EvaluationResult")
    data = {"metrics": {str(k): _plain(v) for k, v in dict(metrics).items()},
            "artifacts": {str(k): v for k, v in dict(artifacts).items() if isinstance(v, str)}}
    _common().send_result(result_fd, data)


if __name__ == "__main__" and len(sys.argv) == 6 and sys.argv[1] == CHILD_FLAG:
    # First, before any repo code runs: no process the evaluator starts may inherit the result descriptor.
    _result_fd = _common().claim_result_fd(sys.argv[5])
    try:
        _child(sys.argv[2], sys.argv[3], sys.argv[4], _result_fd)
    except BaseException:
        traceback.print_exc()
        sys.exit(1)
