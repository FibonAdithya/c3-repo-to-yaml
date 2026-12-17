"""Shared by every evaluator adapter. c3-scaffold copies this file into the swarm folder's `judge/`, beside `entry.py`.

Standard library only, Python 3.12. A c3 job's root file system can be read-only, so everything this file creates goes
under `tempfile.gettempdir()`.
"""
import math
import os
import posixpath
import shutil
import signal
import subprocess
import tempfile
import time

STATUSES = ("valid", "invalid", "timeout", "crashed", "rejected")
OUTPUT_KEPT = 65536          # bytes of the end of the child's stdout and stderr that are read back
FEEDBACK_LIMIT = 4000        # characters of feedback returned to the swarm


def _bad_path(path: str) -> bool:
    norm = posixpath.normpath(path)
    return posixpath.isabs(norm) or norm == "." or norm == ".." or norm.startswith("../")


def _check(version: str, path: str) -> str | None:
    """None when `version/path` is a regular file or a folder with no symbolic link on the way or inside, else why."""
    if _bad_path(path):
        return f"the editable path {path!r} is not a file or folder inside the task folder"
    current = version
    for part in posixpath.normpath(path).split("/"):
        current = os.path.join(current, part)
        if os.path.islink(current):
            return f"{path} in the submission is or goes through a symbolic link"
        if not os.path.exists(current):
            return f"the submission has no {path}"
    if os.path.isdir(current):
        for folder, dirs, files in os.walk(current):
            for name in dirs + files:
                if os.path.islink(os.path.join(folder, name)):
                    inside = os.path.relpath(os.path.join(folder, name), version)
                    return f"{inside} in the submission is a symbolic link"
        return None
    if not os.path.isfile(current):
        return f"{path} in the submission is not a regular file"
    return None


def overlay(version: str, original: str, editable: list[str], into: str) -> str | None:
    """Copy `original` to `into`, then copy each editable path of `version` over it. Return None, or why the version
    was rejected. Other files in `version` are ignored, so a submission cannot replace the evaluator. An editable
    folder replaces the original folder as a whole."""
    for path in editable:
        why = _check(version, path)
        if why is not None:
            return why
    shutil.copytree(original, into, symlinks=True)
    for path in editable:
        source = os.path.join(version, posixpath.normpath(path))
        target = os.path.join(into, posixpath.normpath(path))
        if os.path.isdir(target) and not os.path.islink(target):
            shutil.rmtree(target)
        elif os.path.lexists(target):
            os.remove(target)
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(source):
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copyfile(source, target)
    return None


def _tail(handle) -> str:
    handle.seek(0, os.SEEK_END)
    size = handle.tell()
    handle.seek(max(0, size - OUTPUT_KEPT))
    return handle.read().decode("utf-8", errors="replace")


def kill_group(child: subprocess.Popen, group: int | None) -> None:
    """SIGKILL the process group `group` of `child`, a child started with start_new_session=True that is not reaped
    yet, so that no other process can hold that group id. A group id that is not greater than 1, or that is our own
    group, is refused, and then only the child itself is signalled, by its pid."""
    if group is not None and group > 1 and group != os.getpgrp():
        try:
            os.killpg(group, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif child.poll() is None:
        child.kill()


def _exited(pid: int) -> bool:
    """True when the child has exited. WNOWAIT leaves it unreaped, so its pid and group id stay reserved."""
    return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def run_child(command: list[str], cwd: str, seconds: int, env: dict) -> tuple[int | None, str, str]:
    """Run `command` in a new session. Return its exit code (None when it ran longer than `seconds`) and the end of its
    stdout and stderr. When the child exits or times out, its process group is killed before the child is reaped, so
    no process it left behind keeps running."""
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        child = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                 start_new_session=True)
        try:
            group: int | None = os.getpgid(child.pid)      # the child is not reaped yet, so the id is its own
        except ProcessLookupError:
            group = None
        deadline = time.monotonic() + seconds
        timed_out = False
        while not _exited(child.pid):
            left = deadline - time.monotonic()
            if left <= 0:
                timed_out = True
                break
            time.sleep(min(0.05, left))
        kill_group(child, group)
        code = child.wait()
        return (None if timed_out else code), _tail(out), _tail(err)


def objective_name(config: dict) -> str:
    return config["metric"] if config["direction"] == "higher" else "neg_" + config["metric"]


def result(score: float | None, config: dict, status: str, feedback: str) -> dict:
    """c3's {objectives, status, feedback, summary}. c3 maximises, so a lower-is-better score is negated and named
    neg_<metric>. With no finite score there are no objectives, and a `valid` status becomes `invalid`."""
    objectives = None
    if score is not None and math.isfinite(score):
        value = float(score) if config["direction"] == "higher" else -float(score)
        objectives = {objective_name(config): value}
    if objectives is None and status == "valid":
        status = "invalid"
    if objectives is not None:
        summary = f"{config['metric']} {float(score):g}"
    else:
        summary = f"{status}: no score"
    return {"objectives": objectives, "status": status, "feedback": feedback[:FEEDBACK_LIMIT], "summary": summary}


def output_tail(stdout: str, stderr: str, limit: int = 2000) -> str:
    """The last lines of the child's output, for feedback."""
    parts = []
    if stdout.strip():
        parts.append("stdout:\n" + stdout[-limit:])
    if stderr.strip():
        parts.append("stderr:\n" + stderr[-limit:])
    return "\n".join(parts)
