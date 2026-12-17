"""Signals in tests.

Tests marked `signals` need a signal to be delivered. They run only inside a private PID namespace, so that a wrong
group id can reach nothing outside it:

    unshare --user --map-root-user --pid --fork --kill-child --mount-proc uv run pytest -m signals -q

Outside such a namespace no test may send a real signal. The autouse fixture `sent_signals` therefore replaces
`os.killpg` and `os.kill` with a recorder that sends nothing and appends (function name, id, signal) to a list.
Inside a namespace it changes nothing. When a test asks it to SIGKILL or SIGTERM a process that is still running, the
recorder raises instead of returning: a kill that is only recorded would leave the test waiting for that process
forever, so such a test needs a real signal and must carry the `signals` marker. The recorder cannot reach another
process, so a test that runs the judge in a separate process outside a container must carry `signals`.

We tell the two cases apart by the inode of `/proc/self/ns/pid`. The kernel gives the initial PID namespace the fixed
inode PROC_PID_INIT_INO, so any other inode means a private namespace. We do not go by the name of process 1, because
a host's init can have any name (runit, s6, dinit), and on a host taken for a namespace the recorder would be off.

One test carries `signals(sends_nothing=True)`: the test that this check answers "private" inside the namespace. It
sends no signal. It is in the group because it has to run inside the namespace, and it is never skipped by this file.
"""
import os
import signal
from pathlib import Path

import pytest

PID_NAMESPACE = "/proc/self/ns/pid"
PROC_PID_INIT_INO = 0xEFFFFFFC      # 4026531836, the kernel's inode of the initial PID namespace


def _in_private_pid_namespace() -> bool:
    """True when this process is in a PID namespace other than the initial one. When the namespace cannot be read
    the answer is False, so the recorder stays on."""
    try:
        return os.stat(PID_NAMESPACE).st_ino != PROC_PID_INIT_INO
    except OSError:
        return False


KILLING = (signal.SIGKILL, signal.SIGTERM)


def _running(pid: int) -> bool:
    """True when /proc/<pid>/stat exists and the process is not a zombie. The state is the first field after the
    last `)`, because the command name may hold spaces and parentheses."""
    try:
        line = Path(f"/proc/{pid}/stat").read_text()
    except (OSError, ValueError):
        return False
    return line.rsplit(")", 1)[1].split()[0] != "Z"


class Recorder(list):
    """The signals a test asked for, as (function name, id, signal). `active` is False when signals are real."""
    active = False


def pytest_runtest_setup(item: pytest.Item) -> None:
    marker = item.get_closest_marker("signals")
    # `signals(sends_nothing=True)` is for the test of the namespace check itself. It sends no signal and is never
    # skipped here: if the check wrongly said "not private" inside a namespace, a skip would hide that with the rest
    # of the group, so the test has to run and fail.
    if marker is None or marker.kwargs.get("sends_nothing") is True:
        return
    if not _in_private_pid_namespace():
        pytest.skip("sends signals: run inside `unshare --user --map-root-user --pid --fork --kill-child "
                    "--mount-proc uv run pytest -m signals -q`")


@pytest.fixture(autouse=True)
def sent_signals(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    recorder = Recorder()
    if _in_private_pid_namespace():
        return recorder
    recorder.active = True

    def recording(name: str):
        def send_nothing(target: int, signal_number: int) -> None:
            recorder.append((name, target, signal_number))
            # For killpg the id is the group leader's pid. A leader that is gone or a zombie is the normal-exit path.
            if signal_number in KILLING and target > 0 and _running(target):
                raise RuntimeError(f"this test asked os.{name} to stop the running process {target}; it needs a real "
                                   "signal, so it must carry the `signals` marker and run in a private PID namespace")
        return send_nothing

    monkeypatch.setattr(os, "killpg", recording("killpg"))
    monkeypatch.setattr(os, "kill", recording("kill"))
    return recorder
