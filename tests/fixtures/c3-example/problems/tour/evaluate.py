"""Scores a tour: the closed path through 200 fixed cities, visited in the order solution.py gives. The score is the
number of cities per unit of distance travelled (200 / the tour's length), so a shorter tour scores higher."""
import json
import math
import random
import subprocess
import sys
import time

N, SECONDS = 200, 5
rng = random.Random(7)
CITIES = [[rng.random(), rng.random()] for _ in range(N)]
NUMBER = {str(i): i for i in range(N)}  # each city's number, as it is printed
# Run beside the submitted solution.py: prints the order tour() gives, as one line of city numbers.
RUN = """
import json, sys
from solution import tour
print(*map(int, tour(json.load(sys.stdin))))
"""


def no_score(status, feedback):
    """A tour that could not be measured has no objectives: no penalty value."""
    return {"objectives": None, "status": status, "feedback": feedback}


def evaluate(version):
    """`version` is a folder holding what the agent submitted, at its paths in the agent's workspace."""
    # `timeout -s KILL` ends tour() after SECONDS, whatever it is doing. The submission gets no environment variables of
    # the job.
    started = time.monotonic()
    run = subprocess.run(["timeout", "-s", "KILL", str(SECONDS), sys.executable, "-c", RUN], cwd=version,
                         input=json.dumps(CITIES), env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True,
                         errors="replace")
    if time.monotonic() - started >= SECONDS:
        return no_score("timeout", f"tour() did not finish within {SECONDS} s.")
    if run.returncode != 0:
        return no_score("invalid", "tour() did not give a tour:\n" + run.stderr[-2000:])
    # The submission's own process printed the order, so it is checked here before it is measured.
    lines = run.stdout.splitlines()
    order = [NUMBER.get(word) for word in lines[-1].split()] if lines else []
    if len(order) != N or set(order) != set(range(N)):
        return no_score("invalid", f"tour() must return each of the {N} cities exactly once, as its number.")
    length = sum(math.dist(CITIES[a], CITIES[b]) for a, b in zip(order, order[1:] + order[:1]))
    score = round(N / length, 6)
    return {"objectives": {"cities_per_distance": score}, "status": "valid", "feedback": f"tour length {length:.6f}"}
