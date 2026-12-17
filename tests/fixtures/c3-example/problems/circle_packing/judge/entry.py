"""circle_packing's evaluator: runs the version's initial_program.py and scores the sum of radii of a valid packing."""
import os

import judge_program

SUBMISSION = "initial_program.py"


def evaluate(version: str) -> dict:
    program = os.path.join(version, SUBMISSION)
    if not os.path.isfile(program):
        return judge_program.missing(version, SUBMISSION)
    return judge_program.run(program, evaluate="python3 evaluate.py")
