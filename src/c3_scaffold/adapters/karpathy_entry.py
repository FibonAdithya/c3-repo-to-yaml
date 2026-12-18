"""Evaluator for a Karpathy-style task, written by c3-scaffold. c3 calls `evaluate(version)`.

`config.json`, `common.py` and `original/` (the task folder as it was in the repo) are beside this file. For each
evaluation we copy `original/` to a fresh folder under the temporary folder, put the submitted editable files over it,
and run the task's training command there as an argument list, never through a shell, with the task's timeout and
with HOME set to the image's home folder, where the image keeps the prepared data. The score is the last line
`<metric>: <number>` that the training prints. That line comes from code the agent edits, so an agent could print a
false one; this is how the original framework works, and REPORT.md says so. Standard library only, Python 3.12.
"""
import importlib.util
import json
import math
import os
import re
import shutil
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NUMBER = re.compile(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?")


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


def last_metric_line(output: str, metric: str) -> str | None:
    """The last line that starts with `<metric>:`, or None."""
    lines = [line.rstrip("\r") for line in output.splitlines() if line.startswith(metric + ":")]
    return lines[-1] if lines else None


def last_metric(output: str, metric: str) -> float | None:
    """The number on the last line that starts with `<metric>:`, as the repo's own `grep | tail -n 1` reads it. That
    line decides: when the rest of it is not exactly one finite number (spaces allowed), there is no score."""
    line = last_metric_line(output, metric)
    if line is None:
        return None
    rest = line[len(metric) + 1:].strip(" \t")
    if NUMBER.fullmatch(rest) is None:
        return None
    value = float(rest)
    return value if math.isfinite(value) else None


def evaluate(version: str) -> dict:
    common = _common()
    config = _config()
    command = config["command"]
    if not (isinstance(command, list) and command and all(isinstance(a, str) for a in command)):
        return common.result(None, config, "crashed", f"the run command in config.json is {command!r}, not an "
                                                      "argument list; settle problem.run_command and compile again")
    work = tempfile.mkdtemp(prefix="c3-judge-")
    try:
        task = os.path.join(work, "task")
        why = common.overlay(version, os.path.join(HERE, "original"), config["editable"], task)
        if why is not None:
            return common.result(None, config, "rejected", why)
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "TMPDIR": work}
        if config.get("home"):
            env["HOME"] = config["home"]
        try:
            code, stdout, stderr = common.run_child(command, task, config["timeout_seconds"], env)
        except OSError as err:          # the program of the command does not exist or cannot be run
            return common.result(None, config, "crashed", f"cannot start {command[0]}: {err}")
        tail = common.output_tail(stdout, stderr)
        if code is None and common.LOST in stderr:
            return common.result(None, config, "crashed", f"{common.LOST}.\n{tail}")
        if code is None:
            return common.result(None, config, "timeout",
                                 f"the training ran longer than {config['timeout_seconds']} s and was stopped.\n{tail}")
        if code != 0:          # a printed score is trusted only from a run that finished normally
            return common.result(None, config, "crashed", f"the training exited with code {code}.\n{tail}")
        output = stdout if last_metric_line(stdout, config["metric"]) is not None else stderr
        line = last_metric_line(output, config["metric"])
        if line is None:
            return common.result(None, config, "invalid",
                                 f"the training printed no line `{config['metric']}: <number>`.\n{tail}")
        value = last_metric(output, config["metric"])
        if value is None:
            return common.result(None, config, "invalid",
                                 f"the last line that starts with `{config['metric']}:` is {line!r}, which does not "
                                 f"end in one finite number.\n{tail}")
        return common.result(value, config, "valid", tail)
    finally:
        shutil.rmtree(work, ignore_errors=True)
