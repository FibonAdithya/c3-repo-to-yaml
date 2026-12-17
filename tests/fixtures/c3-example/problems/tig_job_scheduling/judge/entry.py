"""tig_job_scheduling's evaluator: scores the `solver` folder of a version on the first `instances_per_scenario` seeds
of the seeds it is given (a folder holding seeds.json) x 5 scenarios."""
import os

import judge_program

SUBMISSION = "solver"


def evaluate(version: str, instances_per_scenario: int, data: dict) -> dict:
    solver = os.path.join(version, SUBMISSION)
    if not os.path.isdir(solver):
        return judge_program.missing(version, SUBMISSION)
    return judge_program.run(solver, evaluate="python3 evaluate.py", prepare="python3 prepare.py", prepare_seconds=600,
                             parameters={"instances_per_scenario": int(instances_per_scenario)},
                             data_dir=data["seeds"], data_name="seeds")
