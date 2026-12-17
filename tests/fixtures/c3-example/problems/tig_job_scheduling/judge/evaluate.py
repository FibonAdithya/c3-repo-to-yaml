"""The problem evaluator of TIG job_scheduling. Compiles the submitted solver as the unprivileged user against prebuilt
dependencies, runs it on the first `instances_per_scenario` (a parameter) seeds of the dataset it is given x 5
scenarios, and scores each instance with TIG's evaluate_solution."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

SCENARIOS = ["flow_shop", "hybrid_flow_shop", "job_shop", "fjsp_medium", "fjsp_high"]
INSTANCE_SECONDS, COMPILE_SECONDS = 10.0, 150
PARAMETERS = json.loads(os.environ.get("AR_PARAMETERS") or "{}")
seeds = json.load(open(os.path.join(os.environ["AR_DATA_DIR"], "seeds.json")))["seeds"]
seeds = seeds[:int(PARAMETERS["instances_per_scenario"])]
if not seeds:
    sys.exit("no seeds in the dataset")
scratch, out, state = os.environ["AR_SCRATCH_DIR"], os.environ["AR_OUTPUT_DIR"], os.environ["AR_STATE_DIR"]
judge = os.path.join(state, "judge")
build = os.path.join(scratch, "build")
baselines = json.load(open(os.path.join(state, "baselines.json")))
untrusted_env = ["env", f"CARGO_HOME={scratch}/cargo-home", "PATH=/opt/rust/bin:/usr/local/bin:/usr/bin:/bin"]


def finish(quality, status, summary, feedback, private=None):
    """The result: the one objective when every instance was valid, none otherwise (no penalty value)."""
    result = {"status": status, "summary": summary, "feedback": feedback, "private": private or {}}
    if quality is not None:
        result["objectives"] = {"quality": quality}
    with open(os.path.join(out, "result.json"), "w") as handle:
        json.dump(result, handle)
    sys.exit(0)


# 1. Build: a fresh copy of the prebuilt runner crate, the harness main.rs, and the submitted solver module.
start = time.time()
harness = shutil.copy("runner_main.rs", os.path.join(scratch, "runner_main.rs"))
os.chmod(harness, 0o644)
script = (f"cp -R --preserve=timestamps,links /opt/tig/runner {build} && cp {harness} {build}/src/main.rs && rm -rf {build}/src/solver && "
          f"cp -r {os.environ['AR_SUBMISSION_DIR']} {build}/src/solver && cd {build} && "
          f"cargo build --release --offline --locked --message-format short 2>&1")
try:
    compiled = subprocess.run(["as-untrusted", *untrusted_env, "sh", "-c", script], cwd=scratch, capture_output=True,
                              text=True, timeout=COMPILE_SECONDS)
    ok = compiled.returncode == 0
    log = compiled.stdout
    log = log[log.find("Compiling runner"):] if "Compiling runner" in log else log  # drop warnings replayed for tig-challenges
    log = log[-3000:]
except subprocess.TimeoutExpired:
    ok, log = False, f"compilation did not finish within {COMPILE_SECONDS} s"
compile_seconds = round(time.time() - start, 1)
binary = os.path.join(build, "target", "release", "runner")
if not ok or not os.path.exists(binary):
    finish(None, "compile_error", "did not compile", {"error": "Your solver did not compile, so it has no score.",
                                                       "compiler_output_tail": log})

# 2. Run every instance: the solver sees only the instance; the judge verifies with TIG's own code.
subprocess.run(["kill-untrusted"])
inbox = tempfile.mkdtemp(prefix="tig-in-")  # root-owned and world-readable: the solver can read its instance, not swap it
os.chmod(inbox, 0o755)
results = []
for scenario in SCENARIOS:
    for index, seed in enumerate(seeds):
        instance = os.path.join(inbox, "instance.json")
        solution = os.path.join(scratch, "solution.json")
        for path in (instance, solution):
            if os.path.exists(path):
                os.remove(path)
        with open(instance, "w") as handle:
            handle.write(subprocess.run([judge, "gen", seed, scenario], capture_output=True, text=True, check=True).stdout)
        os.chmod(instance, 0o644)
        row = {"scenario": scenario, "instance": index}
        began = time.time()
        try:
            run = subprocess.run(["as-untrusted", binary, instance, solution], cwd=scratch, capture_output=True, text=True,
                                 timeout=INSTANCE_SECONDS)
            row["seconds"] = round(time.time() - began, 2)
            if run.returncode != 0:
                row["error"] = f"exit code {run.returncode}: {run.stderr.strip()[-300:]}"
        except subprocess.TimeoutExpired:
            row["seconds"], row["error"] = round(time.time() - began, 2), f"timed out after {INSTANCE_SECONDS:g} s"
        subprocess.run(["kill-untrusted"])
        if os.path.exists(instance):
            os.remove(instance)
        if "error" not in row:
            kept = os.path.join(out, f"sol-{scenario}-{index}.json")
            try:  # a root-owned copy, read without following links, kept for verification after all solver runs
                fd = os.open(solution, os.O_RDONLY | os.O_NOFOLLOW)
                with os.fdopen(fd, "rb") as src:
                    data = src.read(5_000_001)
                if len(data) > 5_000_000:
                    raise ValueError
                with open(kept, "wb") as dst:
                    dst.write(data)
                row["_solution"] = kept
            except Exception:
                row["error"] = "no solution written"
        row.update(baselines.get(f"{scenario}/{index}", {}))
        results.append(row)


def verify(row):
    seed = seeds[row["instance"]]
    verdict = json.loads(subprocess.run([judge, "eval", seed, row["scenario"], row.pop("_solution")], capture_output=True,
                                        text=True, check=True).stdout)
    if "makespan" in verdict:
        row["makespan"] = verdict["makespan"]
    if "quality" in verdict:
        row["quality"] = round(verdict["quality"], 6)
    else:
        row["error"] = verdict["error"]


with ThreadPoolExecutor(max(1, int(float(os.environ.get("AR_CPU_CORES", "1"))))) as pool:
    list(pool.map(verify, [r for r in results if "_solution" in r]))
# 3. The objective: mean quality over the instances, only when every one of them is valid. A solver with an
# invalid instance has no score at all, rather than a penalty; the feedback still has its quality where it was valid.
def mean(values):
    return round(sum(values) / len(values), 6) if values else None


invalid = [r for r in results if "error" in r]
valid = [r["quality"] for r in results if "quality" in r]
quality = None if invalid else mean(valid)
by_scenario = {}
for scenario in SCENARIOS:
    rows = [r for r in results if r["scenario"] == scenario]
    by_scenario[scenario] = {"mean_quality_of_valid": mean([r["quality"] for r in rows if "quality" in r]),
                             "invalid": sum("error" in r for r in rows),
                             "max_seconds": max(r.get("seconds", 0) for r in rows)}
feedback = {
    "quality": quality,
    "meaning": f"mean over the {len(results)} instances of (sota_makespan - your_makespan) / sota_makespan; with any "
               "invalid instance the solver has no score",
    "mean_quality_of_valid": mean(valid),
    "compile_seconds": compile_seconds,
    "by_scenario": by_scenario,
    "instances": results,
}
status = "valid" if not invalid else ("invalid" if len(invalid) == len(results) else "partly_invalid")
summary = (f"quality {quality:.4f}" if quality is not None else "no score") + f"; {len(results) - len(invalid)}/{len(results)} valid"
finish(quality, status, summary, feedback)
