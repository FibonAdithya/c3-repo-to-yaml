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
import os
import re
import shutil
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"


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


def last_metric(output: str, metric: str) -> float | None:
    """The number of the last line that is exactly `<metric>: <number>` (spaces after the colon allowed), or None."""
    pattern = re.compile(rf"^{re.escape(metric)}:[ \t]*({NUMBER})[ \t]*$", re.MULTILINE)
    found = pattern.findall(output.replace("\r\n", "\n"))
    return float(found[-1]) if found else None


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
        value = last_metric(stdout, config["metric"])
        if value is None:
            value = last_metric(stderr, config["metric"])
        if value is None:
            return common.result(None, config, "invalid",
                                 f"the training printed no line `{config['metric']}: <number>`.\n{tail}")
        return common.result(value, config, "valid", tail)
    finally:
        shutil.rmtree(work, ignore_errors=True)
