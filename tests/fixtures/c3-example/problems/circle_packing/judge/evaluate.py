"""Judge for n=26 circle packing. Validity rules copied from OpenEvolve examples/circle_packing/evaluator.py."""
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import time

N, TOL, TARGET, PROGRAM_SECONDS = 26, 1e-6, 2.635, 120
scratch, out = os.environ["AR_SCRATCH_DIR"], os.environ["AR_OUTPUT_DIR"]


def finish(sum_of_radii, status, summary, feedback, private=None):
    """The result: the one objective when the packing was measured, none when the program failed (no penalty value)."""
    result = {"status": status, "summary": summary, "feedback": feedback, "private": private or {}}
    if sum_of_radii is not None:
        result["objectives"] = {"sum_of_radii": sum_of_radii}
    with open(os.path.join(out, "result.json"), "w") as handle:
        json.dump(result, handle)
    sys.exit(0)


def check(centers, radii):
    """None if valid, else the reason (OpenEvolve's validate_packing plus the shape check)."""
    if len(centers) != N or len(radii) != N or any(len(c) != 2 for c in centers):
        return f"expected centers of shape ({N}, 2) and radii of shape ({N},)"
    if any(not math.isfinite(v) for c in centers for v in c) or any(not math.isfinite(r) for r in radii):
        return "NaN or infinite values in centers or radii"
    for i, r in enumerate(radii):
        if r < 0:
            return f"circle {i} has negative radius {r}"
    for i, ((x, y), r) in enumerate(zip(centers, radii)):
        if x - r < -TOL or x + r > 1 + TOL or y - r < -TOL or y + r > 1 + TOL:
            return f"circle {i} at ({x:.6f}, {y:.6f}) with radius {r:.6f} is outside the unit square"
    for i in range(N):
        for j in range(i + 1, N):
            d = math.dist(centers[i], centers[j])
            if d < radii[i] + radii[j] - TOL:
                return f"circles {i} and {j} overlap: dist={d:.6f}, r1+r2={radii[i] + radii[j]:.6f}"
    return None


programs = glob.glob(os.path.join(os.environ["AR_SUBMISSION_DIR"], "*.py"))
if len(programs) != 1:
    finish(None, "invalid", "no program", {"error": "Submit exactly one .py file defining run_packing()."})
program = shutil.copy(programs[0], os.path.join(scratch, "program.py"))
runner = shutil.copy("run_program.py", os.path.join(scratch, "run_program.py"))
result_path = os.path.join(scratch, "packing.json")
for path in (program, runner):
    os.chmod(path, 0o644)

start = time.time()
try:
    run = subprocess.run(["as-untrusted", "python3", runner, program, result_path], cwd=scratch,
                         capture_output=True, text=True, timeout=PROGRAM_SECONDS)
except subprocess.TimeoutExpired:
    subprocess.run(["kill-untrusted"])
    finish(None, "timeout", "timed out", {"error": f"run_packing() did not finish within {PROGRAM_SECONDS} s."})
seconds = round(time.time() - start, 2)
if run.returncode != 0:
    finish(None, "crashed", "program failed", {"error": "Your program raised an error.", "stderr_tail": run.stderr[-2000:],
                                               "seconds": seconds})
try:
    if os.path.getsize(result_path) > 1_000_000:
        raise ValueError("result too large")
    data = json.load(open(result_path))
    centers, radii = data["centers"], data["radii"]
    centers = [[float(v) for v in c] for c in centers]
    radii = [float(r) for r in radii]
    reported = float(data["sum_radii"])
except Exception as exc:
    finish(None, "invalid", "unreadable output", {"error": f"run_packing() must return (centers, radii, sum_radii) "
                                                          f"convertible to float arrays: {type(exc).__name__}: {exc}"})

problem = check(centers, radii)
if problem:
    finish(None, "invalid", "invalid packing", {"error": f"Invalid packing: {problem}. An invalid packing has no score.",
                                                "tolerance": TOL, "seconds": seconds})
total = sum(radii)
feedback = {"sum_radii": round(total, 6), "target_ratio": round(total / TARGET, 6), "valid": True, "seconds": seconds,
            "reference": "AlphaEvolve reports 2.635 for n=26"}
if abs(total - reported) > 1e-6:
    feedback["warning"] = f"reported sum_radii {reported:.6f} differs from sum(radii) {total:.6f}; the judge uses sum(radii)"
finish(round(total, 6), "valid", f"sum of radii {total:.6f}", feedback, {"stdout_tail": run.stdout[-1000:]})
