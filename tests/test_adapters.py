"""The evaluator adapter that runs on c3. Every test runs the real `evaluate` of a copied `judge/entry.py` on small
made-up tasks in tmp_path; nothing here is from an analysed repo."""
import importlib.util
import json
import math
import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path

import pytest

from c3_scaffold.adapters.common import overlay, result, run_child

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


def entry(judge: Path):
    """Import the copied entry.py the way c3 does: by its file, with its folder as the working place."""
    spec = importlib.util.spec_from_file_location(f"entry_{uuid.uuid4().hex}", judge / "entry.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def pid_alive(pid: int) -> bool:
    """True when the process exists and is not a zombie (a killed orphan may wait unreaped)."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
    except OSError:
        return False
    return stat.rsplit(")", 1)[1].split()[0] != "Z"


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
    assert not pid_alive(pid)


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


def test_forged_result_file_loses_to_the_real_score(tmp_path):
    judge = make_judge(tmp_path, SUBPROCESS_EVALUATOR)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": FORGING_PROGRAM.replace("EXIT_CODE", "0")}))
    assert out["status"] == "valid" and out["objectives"] == {"combined_score": 1.0}


def test_result_file_is_outside_the_tmpdir_of_the_child(tmp_path):
    evaluator = (
        "import os, sys\n"
        "def evaluate(program_path):\n"
        "    inside = os.path.realpath(sys.argv[-1]).startswith(os.path.realpath(os.environ['TMPDIR']) + os.sep)\n"
        "    return {'combined_score': 0.0 if inside else 1.0}\n"
    )
    judge = make_judge(tmp_path, evaluator)
    out = entry(judge).evaluate(make_version(tmp_path, {"initial_program.py": "VALUE = 1\n"}))
    assert out["objectives"] == {"combined_score": 1.0}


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
    assert not pid_alive(int(pid_file.read_text()))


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
