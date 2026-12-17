"""Signals in tests.

Tests marked `signals` need a signal to be delivered. They run only inside a private PID namespace, so that a wrong
group id can reach nothing outside it:

    unshare --user --map-root-user --pid --fork --kill-child --mount-proc uv run pytest -m signals -q

Outside such a namespace no test may send a real signal. The autouse fixture `sent_signals` therefore replaces
`os.killpg` and `os.kill` with a recorder that sends nothing and appends (function name, id, signal) to a list.
Inside a namespace it changes nothing.
"""
import os
from pathlib import Path

import pytest

HOST_INIT_NAMES = ("systemd", "init")


def _in_private_pid_namespace() -> bool:
    try:
        first = Path("/proc/1/comm").read_text().strip()
    except OSError:
        return False
    return first not in HOST_INIT_NAMES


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
        return send_nothing

    monkeypatch.setattr(os, "killpg", recording("killpg"))
    monkeypatch.setattr(os, "kill", recording("kill"))
    return recorder
