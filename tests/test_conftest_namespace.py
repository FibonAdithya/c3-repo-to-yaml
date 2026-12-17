"""How tests/conftest.py decides whether signals are real: by the inode of the PID namespace. No test here sends a
signal or calls `os.kill` or `os.killpg`. The inode is written out here, not imported from conftest, so that a wrong
constant there fails these tests."""
import os
import types

import pytest

import conftest

NAMESPACE_FILE = "/proc/self/ns/pid"
INITIAL_INODE = 0xEFFFFFFC                      # the kernel's PROC_PID_INIT_INO
INITIAL_LINK = "pid:[4026531836]"               # the same inode, as readlink gives it
REAL_KILL, REAL_KILLPG = os.kill, os.killpg     # read at import, before any fixture replaces them


def in_initial_namespace() -> bool:
    """Decided without the function under test: readlink gives the namespace as text, and `os.stat` is not used."""
    return os.readlink(NAMESPACE_FILE) == INITIAL_LINK


def answer_with(monkeypatch: pytest.MonkeyPatch, outcome) -> list[str]:
    """Make `os.stat` give `outcome` for the namespace file only: an inode to return or an exception to raise. Every
    other path goes to the real `os.stat`. Return the list that collects the calls for the namespace file."""
    real, asked = os.stat, []

    def stat(path, *args, **kwargs):
        if not (isinstance(path, str) and path == NAMESPACE_FILE):
            return real(path, *args, **kwargs)
        asked.append(path)
        if isinstance(outcome, BaseException):
            raise outcome
        return types.SimpleNamespace(st_ino=outcome)

    monkeypatch.setattr(os, "stat", stat)
    return asked


@pytest.mark.parametrize(("inode", "private"), [
    (INITIAL_INODE, False),
    (INITIAL_INODE - 1, True),          # the inode just below and the one just above, so `<` or `>` would fail
    (INITIAL_INODE + 1, True),
    (4026534001, True),                 # MEASURED on 2026-12-17 inside the unshare command of conftest.py
    (0, True),
])
def test_private_exactly_when_the_inode_is_not_the_initial_one(monkeypatch, inode, private):
    asked = answer_with(monkeypatch, inode)
    assert conftest._in_private_pid_namespace() is private
    assert asked == [NAMESPACE_FILE]


@pytest.mark.parametrize("error", [FileNotFoundError(2, "No such file or directory"),
                                   PermissionError(13, "Permission denied"), OSError("no /proc")])
def test_namespace_that_cannot_be_read_is_not_private(monkeypatch, error):
    asked = answer_with(monkeypatch, error)
    assert conftest._in_private_pid_namespace() is False
    assert asked == [NAMESPACE_FILE]


def test_in_the_initial_namespace_the_recorder_is_on(sent_signals):
    if not in_initial_namespace():
        pytest.skip("this process is in a private PID namespace")
    assert conftest._in_private_pid_namespace() is False
    assert sent_signals.active is True
    assert os.killpg is not REAL_KILLPG and os.kill is not REAL_KILL


@pytest.mark.signals(sends_nothing=True)        # never skipped by conftest.py, so a wrong "not private" fails here
def test_in_a_private_namespace_signals_are_real(sent_signals):
    if in_initial_namespace():
        pytest.skip("this process is in the initial PID namespace")
    assert conftest._in_private_pid_namespace() is True
    assert sent_signals.active is False and sent_signals == []
    assert os.killpg is REAL_KILLPG and os.kill is REAL_KILL
