"""Tests marked `signals` send signals to process groups. They run only inside a private PID namespace, so that a
wrong group id can reach nothing outside it:

    unshare --user --map-root-user --pid --fork --kill-child --mount-proc uv run pytest -m signals -q
"""
from pathlib import Path

import pytest

HOST_INIT_NAMES = ("systemd", "init")


def _in_private_pid_namespace() -> bool:
    try:
        first = Path("/proc/1/comm").read_text().strip()
    except OSError:
        return False
    return first not in HOST_INIT_NAMES


def pytest_runtest_setup(item: pytest.Item) -> None:
    if item.get_closest_marker("signals") is not None and not _in_private_pid_namespace():
        pytest.skip("sends signals: run inside `unshare --user --map-root-user --pid --fork --kill-child "
                    "--mount-proc uv run pytest -m signals -q`")
