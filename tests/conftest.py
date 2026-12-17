"""Signals in tests.

Tests marked `signals` need a signal to be delivered. They run only inside a private PID namespace, so that a wrong
group id can reach nothing outside it:

    unshare --user --map-root-user --pid --fork --kill-child --mount-proc uv run pytest -m signals -q

Outside such a namespace no test may send a real signal. The autouse fixture `sent_signals` therefore replaces
`os.killpg` and `os.kill` with a recorder that sends nothing and appends (function name, id, signal) to a list.
Inside a namespace it changes nothing. When a test asks it to SIGKILL or SIGTERM a process that is still running, the
recorder raises instead of returning: a kill that is only recorded would leave the test waiting for that process
forever, so such a test needs a real signal and must carry the `signals` marker.
"""
import os
import signal
from pathlib import Path

import pytest

HOST_INIT_NAMES = ("systemd", "init")


def _in_private_pid_namespace() -> bool:
    try:
        first = Path("/proc/1/comm").read_text().strip()
    except OSError:
        return False
    return first not in HOST_INIT_NAMES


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
    if item.get_closest_marker("signals") is not None and not _in_private_pid_namespace():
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
