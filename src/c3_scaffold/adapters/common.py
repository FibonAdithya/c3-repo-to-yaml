"""Shared by every evaluator adapter. c3-scaffold copies this file into the swarm folder's `judge/`, beside `entry.py`.

Standard library only, Python 3.12. A c3 job's root file system can be read-only, so everything this file creates goes
under `tempfile.gettempdir()`.
"""
import json
import math
import os
import posixpath
import select
import shutil
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass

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
    folder replaces the original folder as a whole. An `editable` that is not a non-empty list is refused: with no
    editable path every submission would be scored as the original."""
    if not isinstance(editable, list) or not editable or not all(isinstance(p, str) for p in editable):
        return f"the judge's editable list {editable!r} is not a non-empty list of paths; correct judge/config.json"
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


RESULT_LIMIT = 4 * 1024 * 1024  # bytes of the result channel that are kept; the rest is read and dropped
DRAIN_AFTER_KILL = 3.0          # seconds to wait for the end of the result channel after the group kill
POLL_SECONDS = 0.01             # how often to check for the child's exit when pidfd_open is not available
LOST = "the judge process could not wait for its child, because something else reaped it"


@dataclass
class ChildRun:
    code: int | None        # the exit code; None after a timeout or when the child was lost
    stdout: str
    stderr: str
    timed_out: bool
    lost: bool              # something else reaped the child, so its exit code and result are unknown
    result: bytes | None    # what the child sent on its result channel; None without a channel


def _exited(pid: int) -> bool:
    """True when the child has exited. WNOWAIT leaves it unreaped, so its pid and group id stay reserved."""
    return os.waitid(os.P_PID, pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


def _pidfd(pid: int) -> int | None:
    """A descriptor that becomes readable when the child exits (Linux 5.3 and later), or None."""
    try:
        return os.pidfd_open(pid)
    except (AttributeError, OSError):
        return None


def _read(fd: int, kept: bytearray) -> bool:
    """Read what is ready on `fd` into `kept` (up to RESULT_LIMIT). True at end of file."""
    block = os.read(fd, 65536)
    if block and len(kept) < RESULT_LIMIT:
        kept.extend(block[:RESULT_LIMIT - len(kept)])
    return not block


def _run(command: list[str], cwd: str, seconds: int, env: dict, channel: bool) -> ChildRun:
    read_fd = write_fd = None
    if channel:
        # The result travels over a pipe, not a file, so there is no path that a process the evaluator starts could
        # find and overwrite, and the child stops its write end from being inherited. A process of the same user can
        # still open /proc/<pid>/fd/<n> or attach with ptrace: that is the spec's known gap (submitted code runs as
        # the same user as the judge), and we do not defend against it.
        read_fd, write_fd = os.pipe()
        command = [*command, str(write_fd)]
    kept = bytearray()
    at_end = not channel
    timed_out = lost = False
    code: int | None = None
    try:
        with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            try:
                child = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out,
                                         stderr=err, start_new_session=True, pass_fds=() if write_fd is None else (write_fd,))
            finally:
                if write_fd is not None:
                    os.close(write_fd)          # the child holds the only write end
                    write_fd = None
            try:
                group: int | None = os.getpgid(child.pid)  # the child is not reaped yet, so the id is its own
            except ProcessLookupError:
                group = None
            pidfd = _pidfd(child.pid)
            deadline = time.monotonic() + seconds
            try:
                while True:
                    try:
                        if _exited(child.pid):
                            break
                    except ChildProcessError:
                        lost = True
                        break
                    left = deadline - time.monotonic()
                    if left <= 0:
                        timed_out = True
                        break
                    watch = ([] if pidfd is None else [pidfd]) + ([] if at_end else [read_fd])
                    wait = left if pidfd is not None else min(left, POLL_SECONDS)
                    if not watch:
                        time.sleep(wait)
                        continue
                    ready, _, _ = select.select(watch, [], [], wait)
                    if read_fd is not None and read_fd in ready:
                        at_end = _read(read_fd, kept)
            finally:
                # On exit, timeout or any exception: kill what the child left behind, then reap the child. When the
                # child was lost its group id is no longer reserved, so no signal is sent.
                if pidfd is not None:
                    os.close(pidfd)
                if not lost:
                    kill_group(child, group)
                    code = child.wait()
            if not lost:
                end = time.monotonic() + DRAIN_AFTER_KILL
                while not at_end and time.monotonic() < end:
                    ready, _, _ = select.select([read_fd], [], [], max(0.0, end - time.monotonic()))
                    if ready:
                        at_end = _read(read_fd, kept)
            stderr = _tail(err) + (f"\n{LOST}\n" if lost else "")
            return ChildRun(None if timed_out or lost else code, _tail(out), stderr, timed_out, lost,
                            bytes(kept) if channel and not lost else (b"" if channel else None))
    finally:
        for fd in (read_fd, write_fd):        # write_fd is still open only when the spawn did not happen
            if fd is not None:
                os.close(fd)


def run_child(command: list[str], cwd: str, seconds: int, env: dict) -> tuple[int | None, str, str]:
    """Run `command` in a new session. Return its exit code (None when it ran longer than `seconds`, or was reaped by
    something else) and the end of its stdout and stderr. When the child exits or times out, its process group is
    killed before the child is reaped, so no process it left behind keeps running."""
    run = _run(command, cwd, seconds, env, channel=False)
    return run.code, run.stdout, run.stderr


def run_child_with_result(command: list[str], cwd: str, seconds: int, env: dict) -> ChildRun:
    """`run_child` with a result channel: the child gets the write end of a pipe, whose number is appended to
    `command`, and sends one JSON document on it with `send_result`. Use the result only when `code` is 0."""
    return _run(command, cwd, seconds, env, channel=True)


_UNSENT: list[int] = []      # the result descriptor while no result has been sent on it


def _close_in_forked_child() -> None:
    while _UNSENT:
        try:
            os.close(_UNSENT.pop())
        except OSError:
            pass


def claim_result_fd(text: str) -> int:
    """In the child, before any repo code runs: the result descriptor, made non-inheritable so that no process the
    evaluator starts with exec gets it. A process forked without exec (multiprocessing's fork start method, os.fork)
    keeps every descriptor whatever that flag says, so a fork hook closes the descriptor in the forked process while
    the result is unsent. A process of the same user that opens /proc/<pid>/fd/<n> is still the known gap."""
    fd = int(text)
    os.set_inheritable(fd, False)
    _UNSENT.append(fd)
    os.register_at_fork(after_in_child=_close_in_forked_child)
    return fd


def send_result(fd: int, document) -> None:
    """In the child: send one JSON document on the result descriptor and close it."""
    data = memoryview(json.dumps(document).encode("utf-8"))
    try:
        while data:
            data = data[os.write(fd, data):]
    finally:
        if fd in _UNSENT:
            _UNSENT.remove(fd)              # after this the number can be reused, so the fork hook leaves it alone
        os.close(fd)


def first_document(data: bytes | None):
    """The first JSON document in `data`, or None when there is none."""
    try:
        text = (data or b"").decode("utf-8").lstrip()
        return json.JSONDecoder().raw_decode(text)[0] if text else None
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None


def objective_name(config: dict) -> str:
    return config["metric"] if config["direction"] == "higher" else "neg_" + config["metric"]


def is_score(value) -> bool:
    """A finite int or float. A boolean is a flag, not a score, and NaN and infinity cannot be ranked."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def result(score, config: dict, status: str, feedback: str) -> dict:
    """c3's {objectives, status, feedback, summary}. c3 maximises, so a lower-is-better score is negated and named
    neg_<metric>. With no score (None, a boolean, NaN, infinity or anything that is not a number) there are no
    objectives, and a `valid` status becomes `invalid`."""
    objectives = None
    if is_score(score):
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
