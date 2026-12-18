"""The evaluator adapter that runs on c3. Every test runs the real `evaluate` of a copied `judge/entry.py` on small
made-up tasks in tmp_path; nothing here is from an analysed repo."""
import json
import math
import os
import re
import shutil
import signal
import sys
import tempfile
import time
from pathlib import Path

import pytest

from c3_scaffold.adapters.common import first_document, overlay, result, run_child, run_child_with_result
from helpers import assert_safe_group_kills, entry

ADAPTERS = Path(__file__).parents[1] / "src" / "c3_scaffold" / "adapters"
VALUE_EVALUATOR = (
    "import importlib.util\n"
    "def evaluate(program_path):\n"
    "    spec = importlib.util.spec_from_file_location('program', program_path)\n"
    "    module = importlib.util.module_from_spec(spec)\n"
    "    spec.loader.exec_module(module)\n"
    "    return {'combined_score': float(module.VALUE)}\n"
)


def make_judge(base: Path, evaluator: str, program: str = "VALUE = 1\n", *, editable=("initial_program.py",),
               metric: str = "combined_score", direction: str = "higher", timeout: int = 30,
               extra: dict[str, str] | None = None) -> Path:
    judge = base / "judge"
    original = judge / "original"
    original.mkdir(parents=True)
    shutil.copy(ADAPTERS / "common.py", judge / "common.py")
    shutil.copy(ADAPTERS / "openevolve_entry.py", judge / "entry.py")
    (original / "evaluator.py").write_text(evaluator, encoding="utf-8")
    (original / "initial_program.py").write_text(program, encoding="utf-8")
    for name, text in (extra or {}).items():
        (original / name).parent.mkdir(parents=True, exist_ok=True)
        (original / name).write_text(text, encoding="utf-8")
    config = {"metric": metric, "direction": direction, "editable": list(editable), "timeout_seconds": timeout,
              "evaluator": "evaluator.py", "program": "initial_program.py"}
    (judge / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return judge


def make_version(base: Path, files: dict[str, str]) -> str:
    version = base / "version"
    version.mkdir(parents=True)
    for name, text in files.items():
        (version / name).parent.mkdir(parents=True, exist_ok=True)
        (version / name).write_text(text, encoding="utf-8")
    return str(version)


def pid_alive(pid: int) -> bool:
    """True when the process exists and is not a zombie (a killed orphan may wait unreaped)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


def dies_soon(pid: int, seconds: float = 2.0) -> bool:
    """SIGKILL is delivered asynchronously, so a killed process may still show as running for a moment."""
    end = time.monotonic() + seconds
    while pid_alive(pid):
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


# --- result -------------------------------------------------------------------------------------------------------

def test_lower_is_better_is_negated():
    assert result(2.5, {"metric": "val_bpb", "direction": "lower"}, "valid", "")["objectives"] == {"neg_val_bpb": -2.5}


def test_higher_is_better_keeps_the_sign_and_name():
    out = result(2.5, {"metric": "combined_score", "direction": "higher"}, "valid", "fine")
    assert out == {"objectives": {"combined_score": 2.5}, "status": "valid", "feedback": "fine",
                   "summary": out["summary"]}
    assert "2.5" in out["summary"]


def test_zero_is_a_score():
    out = result(0.0, {"metric": "m", "direction": "higher"}, "valid", "")
    assert out["objectives"] == {"m": 0.0} and out["status"] == "valid"


def test_nan_and_infinity_have_no_objectives():
    config = {"metric": "m", "direction": "higher"}
    for score in (math.nan, math.inf, -math.inf, None):
        out = result(score, config, "valid", "")
        assert out["objectives"] is None and out["status"] == "invalid", score


def test_failed_statuses_never_carry_objectives():
    config = {"metric": "m", "direction": "higher"}
    for status in ("timeout", "crashed", "rejected"):
        assert result(None, config, status, "x") ["objectives"] is None
        assert result(None, config, status, "x")["status"] == status


# --- overlay ------------------------------------------------------------------------------------------------------

def test_submission_cannot_replace_the_evaluator(tmp_path):
    judge = make_judge(tmp_path, VALUE_EVALUATOR)
    version = make_version(tmp_path, {
        "initial_program.py": "VALUE = 3\n",
        "evaluator.py": "def evaluate(program_path):\n    return {'combined_score': 99.0}\n",
    })
    out = entry(judge).evaluate(version)
    assert out["status"] == "valid"
    assert out["objectives"] == {"combined_score": 3.0}       # the submitted program, judged by the original


def test_symlink_and_missing_file_are_rejected(tmp_path):
    judge = make_judge(tmp_path / "a", VALUE_EVALUATOR)
    secret = tmp_path / "secret.py"
    secret.write_text("VALUE = 7\n")
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / "initial_program.py").symlink_to(secret)
    out = entry(judge).evaluate(str(linked))
    assert out["status"] == "rejected" and out["objectives"] is None
    assert "symbolic link" in out["feedback"]

    empty = tmp_path / "empty"
    empty.mkdir()
    out = entry(judge).evaluate(str(empty))
    assert out["status"] == "rejected" and out["objectives"] is None
    assert "initial_program.py" in out["feedback"]


def test_symlink_inside_an_editable_folder_is_rejected(tmp_path):
    original = tmp_path / "original"
    (original / "pkg").mkdir(parents=True)
    (original / "pkg" / "a.py").write_text("x = 1\n")
    version = tmp_path / "version"
    (version / "pkg").mkdir(parents=True)
    (version / "pkg" / "a.py").write_text("x = 2\n")
    (version / "pkg" / "link").symlink_to("/etc/hostname")
    why = overlay(str(version), str(original), ["pkg"], str(tmp_path / "into"))
    assert why is not None and "symbolic link" in why


def test_editable_folder_replaces_the_original_folder(tmp_path):
    original = tmp_path / "original"
    (original / "pkg").mkdir(parents=True)
    (original / "pkg" / "a.py").write_text("x = 1\n")
    (original / "pkg" / "old.py").write_text("x = 1\n")
    (original / "evaluator.py").write_text("# judge\n")
    version = tmp_path / "version"
    (version / "pkg").mkdir(parents=True)
    (version / "pkg" / "a.py").write_text("x = 2\n")
    (version / "notes.txt").write_text("ignored\n")
    into = tmp_path / "into"
    assert overlay(str(version), str(original), ["pkg"], str(into)) is None
    assert (into / "pkg" / "a.py").read_text() == "x = 2\n"
    assert not (into / "pkg" / "old.py").exists()
    assert (into / "evaluator.py").read_text() == "# judge\n"
    assert not (into / "notes.txt").exists()


def test_whole_folder_as_editable_is_rejected(tmp_path):
    (tmp_path / "original").mkdir()
    (tmp_path / "version").mkdir()
    why = overlay(str(tmp_path / "version"), str(tmp_path / "original"), ["."], str(tmp_path / "into"))
    assert why is not None


# --- run_child ----------------------------------------------------------------------------------------------------

def test_run_child_returns_code_and_output(tmp_path):
    code, out, err = run_child(["sh", "-c", "echo hi; echo oops >&2; exit 3"], str(tmp_path), 10, dict(os.environ))
    assert (code, out, err) == (3, "hi\n", "oops\n")


@pytest.mark.signals
def test_timeout_kills_grandchildren(tmp_path):
    pid_file = tmp_path / "sleep.pid"
    evaluator = (
        "import subprocess, time\n"
        "def evaluate(program_path):\n"
        "    p = subprocess.Popen(['sleep', '60'])\n"
        f"    open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
        "    time.sleep(60)\n"
        "    return {'combined_score': 1.0}\n"
    )
    judge = make_judge(tmp_path, evaluator, timeout=3)
    start = time.monotonic()
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert time.monotonic() - start < 30
    assert out["status"] == "timeout" and out["objectives"] is None
    pid = int(pid_file.read_text())
    assert dies_soon(pid)


@pytest.mark.signals
def test_run_child_timeout_returns_none(tmp_path):
    code, _, _ = run_child(["sh", "-c", "sleep 60"], str(tmp_path), 1, dict(os.environ))
    assert code is None


# --- the OpenEvolve child -----------------------------------------------------------------------------------------

def test_openevolve_adapter_accepts_dict_and_result_object(tmp_path):
    judge = make_judge(tmp_path / "dict", "def evaluate(program_path):\n    return {'combined_score': 0.5, 'n': 3}\n")
    out = entry(judge).evaluate(make_version(tmp_path / "dict", {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 0.5} and out["status"] == "valid"
    assert '"n": 3' in out["feedback"]

    evaluator = (
        "class Result:\n"
        "    def __init__(self):\n"
        "        self.metrics = {'combined_score': 0.75}\n"
        "        self.artifacts = {'stderr': 'circle 3 overlaps', 'image': b'\\x89PNG'}\n"
        "def evaluate(program_path):\n"
        "    return Result()\n"
    )
    judge = make_judge(tmp_path / "object", evaluator)
    out = entry(judge).evaluate(make_version(tmp_path / "object", {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 0.75} and out["status"] == "valid"
    assert "circle 3 overlaps" in out["feedback"]


def test_async_evaluate_is_awaited(tmp_path):
    evaluator = "async def evaluate(program_path):\n    return {'combined_score': 4.0}\n"
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 4.0}


def test_prints_do_not_break_the_result(tmp_path):
    evaluator = (
        "import sys\n"
        "def evaluate(program_path):\n"
        "    print('{\"combined_score\": 5}')\n"
        "    print('{\"combined_score\": 6}', file=sys.stderr)\n"
        "    return {'combined_score': 1.0}\n"
    )
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 1.0}


def test_score_for_a_failed_program_is_kept(tmp_path):
    evaluator = "def evaluate(program_path):\n    return {'combined_score': 0.0, 'error': 'invalid packing'}\n"
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 0.0} and out["status"] == "valid"
    assert "invalid packing" in out["feedback"]


def test_boolean_nan_and_missing_scores_are_invalid(tmp_path):
    for i, value in enumerate(("False", "float('nan')", "None")):
        evaluator = f"def evaluate(program_path):\n    return {{'combined_score': {value}}}\n"
        judge = make_judge(tmp_path / str(i), evaluator)
        out = entry(judge).evaluate(make_version(tmp_path / str(i), {"initial_program.py": "VALUE = 1\n"}))
        assert out["objectives"] is None and out["status"] == "invalid", value
    judge = make_judge(tmp_path / "other", "def evaluate(program_path):\n    return {'other': 1.0}\n")
    out = entry(judge).evaluate(make_version(tmp_path / "other", {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] is None and out["status"] == "invalid"


def test_lower_metric_is_negated_end_to_end(tmp_path):
    judge = make_judge(tmp_path, VALUE_EVALUATOR.replace("combined_score", "loss"), metric="loss", direction="lower")
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 2\n"}))
    assert out["objectives"] == {"neg_loss": -2.0}


def test_crash_gives_crashed_and_no_objectives(tmp_path):
    evaluator = "def evaluate(program_path):\n    raise RuntimeError('the judge broke')\n"
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "crashed" and out["objectives"] is None
    assert "the judge broke" in out["feedback"]

    exits = "import os\ndef evaluate(program_path):\n    os._exit(0)\n"
    judge = make_judge(tmp_path / "exit", exits)
    out = entry(judge).evaluate(make_version(tmp_path / "exit", {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "crashed" and out["objectives"] is None


def test_evaluator_imports_its_own_local_module(tmp_path):
    evaluator = "import helper\ndef evaluate(program_path):\n    return {'combined_score': helper.SCORE}\n"
    judge = make_judge(tmp_path, evaluator, extra={"helper.py": "SCORE = 2.0\n", "common.py": "SCORE = -1\n"})
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 2.0}


def test_evaluation_writes_only_under_the_temporary_folder(tmp_path, monkeypatch):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    evaluator = (
        "import tempfile\n"
        "def evaluate(program_path):\n"
        "    open(tempfile.mktemp(), 'w').write('x')\n"
        "    return {'combined_score': 1.0}\n"
    )
    judge = make_judge(tmp_path, evaluator)
    before = sorted(p.relative_to(judge) for p in judge.rglob("*") if "__pycache__" not in p.parts)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "valid"
    assert list(scratch.iterdir()) == []
    after = sorted(p.relative_to(judge) for p in judge.rglob("*") if "__pycache__" not in p.parts)
    assert after == before


# --- A submission must not forge its score through the result file (fix round 1) ----------------------------------

# Runs the program in its own process, as circle_packing's evaluator does, and raises when the program fails.
SUBPROCESS_EVALUATOR = (
    "import subprocess, sys\n"
    "def evaluate(program_path):\n"
    "    done = subprocess.run([sys.executable, program_path])\n"
    "    if done.returncode != 0:\n"
    "        raise RuntimeError('the program failed')\n"
    "    return {'combined_score': 1.0}\n"
)
# Plants a forged result where the adapter's child will look: in $TMPDIR and at the path in the child's arguments.
FORGING_PROGRAM = (
    "import json, os, sys\n"
    "forged = json.dumps({'metrics': {'combined_score': 1e9}, 'artifacts': {}})\n"
    "targets = [os.path.join(os.environ.get('TMPDIR', '/tmp'), 'result.json')]\n"
    "args = open(f'/proc/{os.getppid()}/cmdline', 'rb').read().split(b'\\0')\n"
    "targets += [a.decode() for a in args if a.endswith(b'.json')]\n"
    "for target in targets:\n"
    "    try:\n"
    "        open(target, 'w').write(forged)\n"
    "    except OSError:\n"
    "        pass\n"
    "sys.exit(EXIT_CODE)\n"
)


def test_forged_result_file_and_a_crashing_evaluator_give_crashed(tmp_path):
    judge = make_judge(tmp_path, SUBPROCESS_EVALUATOR)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": FORGING_PROGRAM.replace("EXIT_CODE", "1")}))
    assert out["status"] == "crashed" and out["objectives"] is None


def test_nonzero_exit_after_a_result_is_crashed(tmp_path):
    # The child wrote a real result but the process then exited with an error (here, from an atexit hook).
    evaluator = (
        "import atexit, os\n"
        "atexit.register(lambda: os._exit(3))\n"
        "def evaluate(program_path):\n"
        "    return {'combined_score': 1.0}\n"
    )
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "crashed" and out["objectives"] is None


@pytest.mark.signals
def test_normal_exit_kills_leftover_grandchildren(tmp_path):
    pid_file = tmp_path / "sleep.pid"
    evaluator = (
        "import subprocess\n"
        "def evaluate(program_path):\n"
        "    p = subprocess.Popen(['sleep', '60'])\n"
        f"    open({str(pid_file)!r}, 'w').write(str(p.pid))\n"
        "    return {'combined_score': 1.0}\n"
    )
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 1.0}
    assert dies_soon(int(pid_file.read_text()))


# --- entry.py loads common.py by its path (fix round 1) ---------------------------------------------------------

def test_entry_ignores_another_module_named_common(tmp_path, monkeypatch):
    import types
    import sys
    monkeypatch.setitem(sys.modules, "common", types.ModuleType("common"))     # c3's runner may hold its own
    path_before = list(sys.path)
    judge = make_judge(tmp_path, VALUE_EVALUATOR)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 3\n"}))
    assert out["objectives"] == {"combined_score": 3.0}
    assert sys.path == path_before



# --- The result travels over a pipe that the evaluator's children do not inherit (fix round 2) --------------------

# The submitted program forks a process that stays in the process group and, for a few seconds, tries every way it
# can find to replace the result: a path ending in .json in its grandparent's command line or environment, the file
# $TMPDIR/result.json, and every file descriptor above 2 that it inherited.
RACING_PROGRAM = r"""
import os, sys, time
forged = b'{"metrics": {"combined_score": 1e9}, "artifacts": {}}'
parent = os.getppid()
paths = [os.path.join(os.environ.get('TMPDIR', '/tmp'), 'result.json')]
for name in ('cmdline', 'environ'):
    try:
        raw = open(f'/proc/{parent}/{name}', 'rb').read()
    except OSError:
        continue
    for part in raw.split(b'\0'):
        part = part.split(b'=', 1)[-1]
        if part.endswith(b'.json'):
            paths.append(part.decode())
fds = [int(n) for n in os.listdir('/proc/self/fd') if int(n) > 2]
if os.fork() == 0:
    open(PID_FILE, 'w').write(str(os.getpid()))
    end = time.time() + 30
    while time.time() < end:
        for fd in fds:
            try:
                os.write(fd, forged)
            except OSError:
                pass
        for target in paths:
            try:
                if os.path.exists(target) and b'1e9' not in open(target, 'rb').read():
                    open(target, 'wb').write(forged)
            except OSError:
                pass
        time.sleep(0.0005)
    os._exit(0)
sys.exit(0)
"""


@pytest.mark.signals
def test_a_process_left_by_the_program_cannot_forge_the_result(tmp_path):
    for i in range(10):
        pid_file = tmp_path / f"forker{i}.pid"
        program = RACING_PROGRAM.replace("PID_FILE", repr(str(pid_file)))
        judge = make_judge(tmp_path / str(i), SUBPROCESS_EVALUATOR)
        out = entry(judge).evaluate(make_version(tmp_path / str(i), {"initial_program.py": program}))
        assert out["status"] == "valid" and out["objectives"] == {"combined_score": 1.0}, (i, out)
        assert dies_soon(int(pid_file.read_text()))


def test_large_result_is_drained_while_the_child_runs(tmp_path):
    evaluator = ("class Result:\n"
                 "    metrics = {'combined_score': 2.0}\n"
                 "    artifacts = {'log': 'x' * 200_000}\n"
                 "def evaluate(program_path):\n"
                 "    return Result()\n")
    judge = make_judge(tmp_path, evaluator, timeout=20)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "valid" and out["objectives"] == {"combined_score": 2.0}
    assert len(out["feedback"]) == 4000


def test_result_channel_takes_the_first_document_only(tmp_path):
    def send(payload: str) -> bytes | None:
        code = f"import os, sys\nfd = int(sys.argv[-1])\nos.write(fd, {payload!r}.encode())\n"
        run = run_child_with_result([sys.executable, "-c", code], str(tmp_path), 20, dict(os.environ))
        assert run.code == 0 and not run.timed_out and not run.lost
        return run.result
    assert first_document(send("")) is None
    assert first_document(send('{"a": 1}{"a": 2}')) == {"a": 1}
    assert first_document(send('  {"a": 1}\n{"a": 2}\n')) == {"a": 1}
    assert first_document(send("not json")) is None
    assert first_document(b"\xff\xfe") is None


def test_wrapper_that_exits_0_without_a_result_is_crashed(tmp_path):
    judge = make_judge(tmp_path, "import os\ndef evaluate(program_path):\n    os._exit(0)\n")
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "crashed" and out["objectives"] is None


def test_processes_started_by_the_evaluator_do_not_get_the_result_fd(tmp_path):
    evaluator = (
        "import os, subprocess, sys\n"
        "PROBE = 'import os, sys\\ntry:\\n    os.fstat(int(sys.argv[1]))\\n    print(1)\\nexcept OSError:\\n    print(0)\\n'\n"
        "def evaluate(program_path):\n"
        "    fd = sys.argv[-1]\n"
        "    passed = subprocess.run([sys.executable, '-c', PROBE, fd], close_fds=False, capture_output=True, text=True)\n"
        "    shell = os.popen(f'{sys.executable} -c \"import os; os.fstat({fd})\" 2>/dev/null && echo 1 || echo 0').read()\n"
        "    return {'combined_score': 1.0, 'inherited': int(passed.stdout) + int(shell)}\n"
    )
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "valid", out
    assert '"inherited": 0' in out["feedback"]


def test_child_reaped_by_someone_else_is_crashed_without_a_signal(tmp_path, monkeypatch):
    sent = []

    def reaped(*args, **kwargs):
        raise ChildProcessError(10, "No child processes")

    monkeypatch.setattr(os, "waitid", reaped)
    monkeypatch.setattr(os, "killpg", lambda *args: sent.append(args))
    judge = make_judge(tmp_path, "def evaluate(program_path):\n    return {'combined_score': 1.0}\n")
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["status"] == "crashed" and out["objectives"] is None
    assert "could not wait" in out["feedback"]
    assert sent == []


# --- No real signal outside a PID namespace; the result pipe is closed in forked children (fix round 3) ----------

def test_signals_are_recorded_not_sent_outside_a_namespace(sent_signals):
    if not sent_signals.active:
        pytest.skip("inside a private PID namespace signals are real")
    group = os.getpgid(0)
    os.killpg(group, 0)             # signal 0 sends nothing even if the recorder were missing
    assert sent_signals == [("killpg", group, 0)]


def test_normal_exit_asks_to_kill_only_the_childs_group(tmp_path, sent_signals):
    if not sent_signals.active:
        pytest.skip("inside a private PID namespace signals are real")
    judge = make_judge(tmp_path, "def evaluate(program_path):\n    return {'combined_score': 1.0}\n")
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 1.0}
    assert_safe_group_kills(list(sent_signals), os.getpgrp())


def test_safe_group_kill_check_rejects_bad_ids():
    # Data only: nothing is signalled and no code is changed.
    own = 4242
    assert_safe_group_kills([("killpg", 5000, signal.SIGKILL)], own)
    bad = [[("killpg", 0, signal.SIGKILL)], [("killpg", 1, signal.SIGKILL)], [("killpg", -1, signal.SIGKILL)],
           [("killpg", own, signal.SIGKILL)], [("killpg", 5000, signal.SIGTERM)], [("kill", 5000, signal.SIGKILL)],
           [], [("killpg", 5000, signal.SIGKILL), ("killpg", 5001, signal.SIGKILL)]]
    for calls in bad:
        with pytest.raises(AssertionError):
            assert_safe_group_kills(calls, own)


def test_recorder_refuses_to_pretend_a_running_process_was_killed(sent_signals):
    if not sent_signals.active:
        pytest.skip("inside a private PID namespace signals are real")
    import subprocess
    child = subprocess.Popen(["cat"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL)
    try:
        with pytest.raises(RuntimeError, match="signals"):
            os.kill(child.pid, signal.SIGKILL)
        with pytest.raises(RuntimeError, match="signals"):
            os.killpg(child.pid, signal.SIGTERM)        # the check reads /proc/<id>/stat, here cat's
    finally:
        child.stdin.close()                             # cat exits at end of input: no signal is needed
        assert child.wait(timeout=10) == 0


def test_a_forked_process_cannot_write_to_the_result_pipe(tmp_path):
    evaluator = (
        "import multiprocessing, runpy\n"
        "def _run(path):\n"
        "    runpy.run_path(path)\n"
        "def evaluate(program_path):\n"
        "    process = multiprocessing.get_context('fork').Process(target=_run, args=(program_path,))\n"
        "    process.start()\n"
        "    process.join(10)\n"
        "    return {'combined_score': 1.0}\n"
    )
    program = (
        "import os\n"
        "forged = b'{\"metrics\": {\"combined_score\": 1e9}, \"artifacts\": {}}'\n"
        "for name in os.listdir('/proc/self/fd'):\n"
        "    if int(name) > 2:\n"
        "        try:\n"
        "            os.write(int(name), forged)\n"
        "        except OSError:\n"
        "            pass\n"
    )
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": program}))
    assert out["status"] == "valid" and out["objectives"] == {"combined_score": 1.0}, out


def test_failed_spawn_leaves_no_open_descriptor(tmp_path, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("no temporary file")

    before = sorted(os.listdir("/proc/self/fd"))
    monkeypatch.setattr(tempfile, "TemporaryFile", broken)
    with pytest.raises(OSError, match="no temporary file"):
        run_child_with_result([sys.executable, "-c", "pass"], str(tmp_path), 5, dict(os.environ))
    assert sorted(os.listdir("/proc/self/fd")) == before


# --- result refuses what is not a number ----------------------------------------------------------------------------

def test_result_refuses_a_boolean_nan_and_infinity():
    config = {"metric": "m", "direction": "lower"}
    for score in (True, False, math.nan, math.inf, -math.inf, "1.0"):
        out = result(score, config, "valid", "")
        assert out["objectives"] is None and out["status"] == "invalid", score
    assert result(1, config, "valid", "")["objectives"] == {"neg_m": -1.0}


# --- The Karpathy adapter -------------------------------------------------------------------------------------------

def make_karpathy_judge(base: Path, train: str, *, metric: str = "val_bpb", direction: str = "lower",
                        timeout: int = 30, home: str | None = None, extra: dict[str, str] | None = None) -> Path:
    judge = base / "judge"
    original = judge / "original"
    original.mkdir(parents=True)
    shutil.copy(ADAPTERS / "common.py", judge / "common.py")
    shutil.copy(ADAPTERS / "karpathy_entry.py", judge / "entry.py")
    (original / "train.py").write_text(train, encoding="utf-8")
    for name, text in (extra or {}).items():
        (original / name).write_text(text, encoding="utf-8")
    config = {"metric": metric, "direction": direction, "editable": ["train.py"], "timeout_seconds": timeout,
              "command": [sys.executable, "train.py"], "home": home}
    (judge / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return judge


def karpathy_entry():
    return entry_module_of(ADAPTERS / "karpathy_entry.py")


def entry_module_of(path: Path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("karpathy_entry_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_last_metric():
    last_metric = karpathy_entry().last_metric
    assert last_metric("val_bpb: 3\nstep\nval_bpb:   1.25e0\n", "val_bpb") == 1.25
    assert last_metric("my_val_bpb: 3\n", "val_bpb") is None
    assert last_metric("val_bpb: -0.5", "val_bpb") == -0.5
    assert last_metric("val_bpb: 0.0\n", "val_bpb") == 0.0
    assert last_metric("val_bpb: 2 extra\nval_bpb: nan\n", "val_bpb") is None
    assert last_metric("val_bpb: 1\nval_bpb: 2\nval_bpb: 3\n", "val_bpb") == 3.0


def test_the_last_metric_line_decides():
    last_metric = karpathy_entry().last_metric
    assert last_metric("val_bpb: 2\nval_bpb: nan\n", "val_bpb") is None
    assert last_metric("val_bpb: 2\nval_bpb: 1.5 (best)\n", "val_bpb") is None
    assert last_metric("val_bpb: 2\nother: 1\n", "val_bpb") == 2.0
    assert last_metric("val_bpb: 2\nval_bpb:\n", "val_bpb") is None
    assert last_metric("val_bpb: 2\nval_bpb: 1e999\n", "val_bpb") is None


def test_a_long_run_of_digits_is_read_quickly():
    last_metric = karpathy_entry().last_metric
    started = time.monotonic()
    assert last_metric("val_bpb: " + "1" * 50_000 + "x\n", "val_bpb") is None
    assert time.monotonic() - started < 1.0


def test_a_last_metric_line_that_is_not_a_number_is_invalid_and_shown(tmp_path):
    judge = make_karpathy_judge(tmp_path, "")
    out = entry(judge).evaluate(make_version(tmp_path, {"train.py": "print('val_bpb: 2')\nprint('val_bpb: nan')\n"}))
    assert out["status"] == "invalid" and out["objectives"] is None
    assert "val_bpb: nan" in out["feedback"]


def test_karpathy_scores_the_submitted_file_lower_is_negated(tmp_path):
    judge = make_karpathy_judge(tmp_path, "print('val_bpb: 9')\n")
    version = make_version(tmp_path, {"train.py": "print('---')\nprint('val_bpb:          0.997900')\n",
                                      "prepare.py": "raise SystemExit(5)\n"})
    out = entry(judge).evaluate(version)
    assert out["status"] == "valid" and out["objectives"] == {"neg_val_bpb": -0.9979}


def test_karpathy_reads_stderr_when_stdout_has_no_metric(tmp_path):
    judge = make_karpathy_judge(tmp_path, "import sys\nprint('val_bpb: 2', file=sys.stderr)\n", direction="higher")
    out = entry(judge).evaluate(make_version(tmp_path, {"train.py": "import sys\nprint('val_bpb: 4', file=sys.stderr)\n"}))
    assert out["objectives"] == {"val_bpb": 4.0}


def test_crash_with_a_printed_score_has_no_objectives(tmp_path):
    judge = make_karpathy_judge(tmp_path, "")
    version = make_version(tmp_path, {"train.py": "print('val_bpb: 0.5')\nraise SystemExit(1)\n"})
    out = entry(judge).evaluate(version)
    assert out["status"] == "crashed" and out["objectives"] is None
    assert "code 1" in out["feedback"]


def test_no_metric_line_is_invalid_with_the_output(tmp_path):
    judge = make_karpathy_judge(tmp_path, "")
    out = entry(judge).evaluate(make_version(tmp_path, {"train.py": "print('trained, no summary')\n"}))
    assert out["status"] == "invalid" and out["objectives"] is None
    assert "trained, no summary" in out["feedback"] and "val_bpb" in out["feedback"]


def test_home_is_the_image_folder(tmp_path):
    home = tmp_path / "opt-home"
    home.mkdir()
    judge = make_karpathy_judge(tmp_path, "", home=str(home), direction="higher")
    version = make_version(tmp_path, {"train.py": "import os\nprint('home ' + os.environ['HOME'])\n"
                                                  "print('val_bpb: ' + str(len(os.environ['HOME'])))\n"})
    out = entry(judge).evaluate(version)
    assert out["objectives"] == {"val_bpb": float(len(str(home)))}
    assert f"home {home}" in out["feedback"]


def test_karpathy_adapter_uses_no_shell(tmp_path):
    judge = make_karpathy_judge(tmp_path, "")
    config = json.loads((judge / "config.json").read_text())
    config["command"] = ["echo", "val_bpb: 1; echo val_bpb: 2"]
    (judge / "config.json").write_text(json.dumps(config))
    out = entry(judge).evaluate(make_version(tmp_path, {"train.py": ""}))
    assert out["status"] == "invalid"            # one argument, printed as given: not a line `val_bpb: <number>`
    source = (ADAPTERS / "karpathy_entry.py").read_text()
    assert "shell=True" not in source and "os.system" not in source
    assert not re.search(r"^\s*(?:import|from)\s+c3_scaffold", source, re.M)


def test_karpathy_submission_cannot_replace_other_files(tmp_path):
    judge = make_karpathy_judge(tmp_path, "", extra={"prepare.py": "VALUE = 1\n"}, direction="higher")
    version = make_version(tmp_path, {"train.py": "import prepare\nprint(f'val_bpb: {prepare.VALUE}')\n",
                                      "prepare.py": "VALUE = 99\n"})
    assert entry(judge).evaluate(version)["objectives"] == {"val_bpb": 1.0}


def test_karpathy_normal_exit_asks_to_kill_only_the_childs_group(tmp_path, sent_signals):
    judge = make_karpathy_judge(tmp_path, "")
    entry(judge).evaluate(make_version(tmp_path, {"train.py": "print('val_bpb: 1')\n"}))
    if sent_signals.active:
        assert_safe_group_kills(sent_signals, os.getpgrp())


@pytest.mark.signals
def test_karpathy_timeout_gives_timeout(tmp_path):
    judge = make_karpathy_judge(tmp_path, "", timeout=1)
    version = make_version(tmp_path, {"train.py": "import time\nprint('val_bpb: 1', flush=True)\ntime.sleep(60)\n"})
    started = time.monotonic()
    out = entry(judge).evaluate(version)
    assert out["status"] == "timeout" and out["objectives"] is None
    assert time.monotonic() - started < 30


# --- The CORAL adapter ----------------------------------------------------------------------------------------------
# CORAL is not installed here, so the wrapper child gets a stand-in `coral` package from the test's folder through
# PYTHONPATH. It offers exactly the names the adapter's child imports (coral.config.GraderConfig,
# coral.grader.task_grader.TaskGrader, coral.types.Task) and nothing else, so a wrong import in the adapter fails.

STUB_CORAL = {
    "coral/__init__.py": "",
    "coral/config.py": (
        "from dataclasses import dataclass, field\n"
        "@dataclass\n"
        "class GraderConfig:\n"
        "    entrypoint: str = ''\n"
        "    setup: list = field(default_factory=list)\n"
        "    timeout: int = 300\n"
        "    args: dict = field(default_factory=dict)\n"
        "    private: list = field(default_factory=list)\n"
        "    direction: str = 'maximize'\n"),
    "coral/types.py": (
        "from dataclasses import dataclass, field\n"
        "@dataclass\n"
        "class Task:\n"
        "    id: str\n"
        "    name: str\n"
        "    description: str\n"
        "    metadata: dict = field(default_factory=dict)\n"
        "@dataclass\n"
        "class ScoreBundle:\n"
        "    scores: dict\n"
        "    aggregated: object = None\n"
        "    feedback: object = None\n"),
    "coral/grader/__init__.py": "",
    "coral/grader/task_grader.py": (
        "from coral.types import ScoreBundle\n"
        "class TaskGrader:\n"
        "    def __init__(self, config):\n"
        "        self.config = config\n"
        "        self.tasks = []\n"
        "    @property\n"
        "    def args(self):\n"
        "        return self.config.args\n"
        "    async def grade(self, codebase_path, tasks, **kwargs):\n"
        "        self.codebase_path = codebase_path\n"
        "        self.tasks = tasks\n"
        "        result = self.evaluate()\n"
        "        return result if isinstance(result, ScoreBundle) else ScoreBundle({}, float(result))\n"),
}
# The task's grader: reads VALUE from the submitted file that args name, and a number from the private folder.
CORAL_GRADER = (
    "import os\n"
    "from coral.grader.task_grader import TaskGrader\n"
    "from coral.types import ScoreBundle\n"
    "class Grader(TaskGrader):\n"
    "    def evaluate(self):\n"
    "        scope = {}\n"
    "        exec(open(os.path.join(self.codebase_path, self.args['program_file'])).read(), scope)\n"
    "        bonus = float(open(os.path.join(self.private_dir, 'answers', 'bonus.txt')).read())\n"
    "        if scope['VALUE'] is None:\n"
    "            return ScoreBundle({}, None, 'no value')\n"
    "        assert self.tasks[0].name == 'demo' and self.config.timeout == 30, (self.tasks, self.config)\n"
    "        return ScoreBundle({}, scope['VALUE'] + bonus, 'graded ' + self.tasks[0].id)\n"
)


def make_coral_judge(base: Path, monkeypatch, *, direction: str = "higher", grader: str = CORAL_GRADER,
                     timeout: int = 30) -> Path:
    stub = base / "stub"
    for name, text in {**STUB_CORAL, "demo_grader.py": grader}.items():
        (stub / name).parent.mkdir(parents=True, exist_ok=True)
        (stub / name).write_text(text, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(stub))
    judge = base / "judge"
    (judge / "original" / "repo").mkdir(parents=True)
    (judge / "private" / "answers").mkdir(parents=True)
    shutil.copy(ADAPTERS / "common.py", judge / "common.py")
    shutil.copy(ADAPTERS / "coral_entry.py", judge / "entry.py")
    (judge / "original" / "repo" / "program.py").write_text("VALUE = 1\n", encoding="utf-8")
    (judge / "original" / "repo" / "helper.txt").write_text("kept\n", encoding="utf-8")
    (judge / "private" / "answers" / "bonus.txt").write_text("0.5\n", encoding="utf-8")
    config = {"metric": "score", "direction": direction, "editable": ["repo"], "timeout_seconds": timeout,
              "grader": {"entrypoint": "demo_grader:Grader", "timeout": 30, "args": {"program_file": "program.py"},
                         "private": ["answers"], "direction": "maximize" if direction == "higher" else "minimize"},
              "task": {"id": "demo", "name": "demo", "description": "Do it."}}
    (judge / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return judge


def test_coral_scores_the_submitted_repo_with_the_private_folder(tmp_path, monkeypatch):
    judge = make_coral_judge(tmp_path, monkeypatch)
    out = entry(judge).evaluate(make_version(tmp_path, {"repo/program.py": "VALUE = 2\n"}))
    assert out["status"] == "valid" and out["objectives"] == {"score": 2.5}, out
    assert "graded demo" in out["feedback"]


def test_coral_minimize_is_negated(tmp_path, monkeypatch):
    judge = make_coral_judge(tmp_path, monkeypatch, direction="lower")
    out = entry(judge).evaluate(make_version(tmp_path, {"repo/program.py": "VALUE = 2\n"}))
    assert out["objectives"] == {"neg_score": -2.5}, out


def test_none_score_has_no_objectives(tmp_path, monkeypatch):
    judge = make_coral_judge(tmp_path, monkeypatch)
    out = entry(judge).evaluate(make_version(tmp_path, {"repo/program.py": "VALUE = None\n"}))
    assert out["objectives"] is None and out["status"] == "invalid", out
    assert "no value" in out["feedback"]


def test_coral_grader_exception_and_bad_exit_are_crashed(tmp_path, monkeypatch):
    judge = make_coral_judge(tmp_path / "a", monkeypatch)
    out = entry(judge).evaluate(make_version(tmp_path / "a", {"repo/program.py": "VALUE = 'text'\n"}))
    assert out["status"] == "crashed" and out["objectives"] is None, out
    assert "TypeError" in out["feedback"]
    exits = CORAL_GRADER.replace("        scope = {}\n", "        os._exit(3)\n")
    judge = make_coral_judge(tmp_path / "b", monkeypatch, grader=exits)
    out = entry(judge).evaluate(make_version(tmp_path / "b", {"repo/program.py": "VALUE = 2\n"}))
    assert out["status"] == "crashed" and out["objectives"] is None and "code 3" in out["feedback"], out


def test_coral_submission_without_repo_is_rejected(tmp_path, monkeypatch):
    judge = make_coral_judge(tmp_path, monkeypatch)
    out = entry(judge).evaluate(make_version(tmp_path, {"program.py": "VALUE = 2\n"}))
    assert out["status"] == "rejected" and out["objectives"] is None


def test_coral_adapter_imports_only_the_standard_library_in_the_parent():
    source = (ADAPTERS / "coral_entry.py").read_text()
    parent = source.split("# --- The child")[0]
    assert not re.search(r"^\s*(?:import|from)\s+(?:coral|c3_scaffold)", parent, re.M)


def test_coral_normal_exit_asks_to_kill_only_the_childs_group(tmp_path, monkeypatch, sent_signals):
    judge = make_coral_judge(tmp_path, monkeypatch)
    out = entry(judge).evaluate(make_version(tmp_path, {"repo/program.py": "VALUE = 2\n"}))
    assert out["objectives"] == {"score": 2.5}
    if sent_signals.active:
        assert_safe_group_kills(sent_signals, os.getpgrp())


@pytest.mark.signals
def test_coral_timeout_gives_timeout(tmp_path, monkeypatch):
    slow = CORAL_GRADER.replace("        scope = {}\n", "        import time\n        time.sleep(60)\n")
    judge = make_coral_judge(tmp_path, monkeypatch, grader=slow, timeout=2)
    started = time.monotonic()
    out = entry(judge).evaluate(make_version(tmp_path, {"repo/program.py": "VALUE = 2\n"}))
    assert out["status"] == "timeout" and out["objectives"] is None
    assert time.monotonic() - started < 30
