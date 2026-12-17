"""Runs this folder's judge program on a submission, for the evaluator's entrypoint (entry.py). The same file is in
every problem's judge/ folder (tests/test_problems.py keeps the copies equal).

The program is the problem's own: `evaluate` (and once per worker, `prepare`) run as commands in this folder, reading
the submission, parameters and data from AR_* variables and writing out/result.json:
{status, objectives, feedback, summary}. Submitted code runs through `as-untrusted`, which on a c3 job is the same
user with a clean environment: a known gap (docs/c3-functions.md).
"""
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
# The job's root file system may be read-only (c3's L40S machines): temporary files go where TMPDIR says, for the
# submission too.
TOOLS = {"as-untrusted": '#!/bin/sh\nT="${TMPDIR:-/tmp}"\nexec env -i PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin '
                         'HOME="$T" TMPDIR="$T" LANG=C.UTF-8 "$@"\n',
         "kill-untrusted": "#!/bin/sh\ntrue\n"}


def _tools() -> str:
    folder = os.path.join(tempfile.gettempdir(), "judge-tools")
    os.makedirs(folder, exist_ok=True)
    for name, body in TOOLS.items():
        path = os.path.join(folder, name)
        if not os.path.exists(path):
            with open(path, "w") as fh:
                fh.write(body)
            os.chmod(path, 0o755)
    return folder


def _env(work: str, state: str, parameters: dict, data_dir: str | None, data_name: str) -> dict:
    env = {**os.environ, "PATH": _tools() + ":" + os.environ.get("PATH", "/usr/bin:/bin"),
           "AR_SUBMISSION_DIR": os.path.join(work, "submission"), "AR_OUTPUT_DIR": os.path.join(work, "out"),
           "AR_SCRATCH_DIR": os.path.join(work, "scratch"), "AR_STATE_DIR": state, "AR_EVALUATION_ID": os.path.basename(work),
           "AR_SEED": "0", "AR_CONFIRMATION": "0", "AR_UNTRUSTED_USER": "", "AR_GPU": "",
           "AR_CPU_CORES": str(os.cpu_count() or 1), "AR_MEMORY_MIB": "0", "AR_DATA": data_name,
           "AR_PARAMETERS": json.dumps(parameters, sort_keys=True), "TMPDIR": tempfile.gettempdir()}
    if data_dir:
        env["AR_DATA_DIR"] = data_dir
    return env


def run(submission: str, *, evaluate: str, parameters: dict | None = None, data_dir: str | None = None,
        data_name: str = "", prepare: str | None = None, prepare_seconds: float = 1200) -> dict:
    """Judge the submission (a file or a folder) and return {status, objectives, feedback, summary}: objectives is null
    unless the submission was scored."""
    parameters = dict(parameters or {})
    key = hashlib.sha256(json.dumps([parameters, data_dir, data_name], sort_keys=True).encode()).hexdigest()[:16]
    state = os.path.join(tempfile.gettempdir(), "judge-state", key)
    os.makedirs(state, exist_ok=True)
    if prepare:              # once per worker and inputs, whichever worker process gets there first
        with open(state + ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not os.path.exists(os.path.join(state, ".prepared")):
                work = tempfile.mkdtemp(prefix="prepare-")
                for d in ("out", "scratch", "submission"):
                    os.makedirs(os.path.join(work, d))
                done = subprocess.run(["sh", "-c", prepare], cwd=HERE, env=_env(work, state, parameters, data_dir, data_name),
                                      capture_output=True, text=True, timeout=prepare_seconds)
                shutil.rmtree(work, ignore_errors=True)
                if done.returncode != 0:
                    raise RuntimeError(f"the judge's prepare step failed (exit {done.returncode}): {done.stderr[-600:]}")
                open(os.path.join(state, ".prepared"), "w").close()
    work = tempfile.mkdtemp(prefix="judge-")
    try:
        for d in ("out", "scratch"):
            os.makedirs(os.path.join(work, d))
        target = os.path.join(work, "submission")
        if os.path.isdir(submission):
            shutil.copytree(submission, target, ignore=shutil.ignore_patterns("target", "__pycache__"))
        else:
            os.makedirs(target)
            shutil.copy(submission, target)
        done = subprocess.run(["sh", "-c", evaluate], cwd=HERE, env=_env(work, state, parameters, data_dir, data_name),
                              capture_output=True, text=True)
        try:
            with open(os.path.join(work, "out", "result.json")) as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            raise RuntimeError(f"the judge wrote no result (exit {done.returncode}): {done.stderr[-600:]}") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)
    objectives = raw.get("objectives") or None
    return {"status": str(raw.get("status") or ("valid" if objectives else "invalid")), "objectives": objectives,
            "feedback": raw.get("feedback") if isinstance(raw.get("feedback"), str) else json.dumps(raw.get("feedback")),
            "summary": str(raw.get("summary") or "")}


def missing(version: str, path: str) -> dict:
    """The answer when what was submitted does not hold the submission."""
    return {"status": "rejected", "objectives": None, "summary": f"no {path}",
            "feedback": f"What you submitted holds no {path}. Submit it: swarm submit {path} \"what you changed\"."}
