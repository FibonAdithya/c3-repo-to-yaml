"""Once per job: the judge binary is in the image, prebuilt (image/judge.main.rs at /opt/tig/judge); work out the
baselines of the instances this run judges into the state folder."""
import os, shutil, subprocess
state = os.environ["AR_STATE_DIR"]
shutil.copy("/opt/tig/judge/target/release/judge", os.path.join(state, "judge"))

# Greedy and sota makespans of every instance it judges, for feedback only (evaluate_solution recomputes them itself):
# the first instances_per_scenario seeds of the dataset it is given, as evaluate.py takes them.
import json
from concurrent.futures import ThreadPoolExecutor
seeds = json.load(open(os.path.join(os.environ["AR_DATA_DIR"], "seeds.json")))["seeds"]
seeds = seeds[:int(json.loads(os.environ["AR_PARAMETERS"])["instances_per_scenario"])]
if not seeds:
    raise SystemExit("no seeds in the dataset")
SCENARIOS = ["flow_shop", "hybrid_flow_shop", "job_shop", "fjsp_medium", "fjsp_high"]
jobs = [(sc, i, seed) for sc in SCENARIOS for i, seed in enumerate(seeds)]
judge = os.path.join(state, "judge")
with ThreadPoolExecutor(max(1, int(float(os.environ.get("AR_CPU_CORES", "1"))))) as pool:
    found = list(pool.map(lambda j: json.loads(subprocess.run([judge, "base", j[2], j[0]], capture_output=True, text=True,
                                                                     check=True).stdout), jobs))
json.dump({f"{sc}/{i}": base for (sc, i, _), base in zip(jobs, found)}, open(os.path.join(state, "baselines.json"), "w"))
json.dump({"tig_commit": "ae569dcb7efb04b6f071f4e3e8828a2db84dcffd", "instances": len(jobs)}, open(os.path.join(os.environ["AR_OUTPUT_DIR"], "worker.json"), "w"))
