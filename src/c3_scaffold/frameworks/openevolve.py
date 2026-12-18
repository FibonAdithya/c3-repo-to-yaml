"""Everything that c3-scaffold does differently for an OpenEvolve task: the reader, the folder layout, the values of
judge/config.json, the image, and the command that `check` runs to get the repo's own score."""
import posixpath
from typing import Callable

from c3_scaffold.frameworks import (COMMON_REQUIRED, KEY, Framework, RepoRun, editable_from_original, plain_image,
                                     problem_value, value)
from c3_scaffold.model import Experiment
from c3_scaffold.readers.openevolve import CASCADE, CASCADE_WHY, read_openevolve


def _openevolve_layout(e: Experiment, task_files: dict[str, bytes]) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """`private` is ["."]: the whole task folder is the judge's, and agents get only the editable files."""
    editable = e.problem["editable"]
    paths = [posixpath.normpath(p) for p in editable.value] if editable.status != "unresolved" else []
    starter = {k: v for k, v in task_files.items() if any(k == p or k.startswith(p + "/") for p in paths)}
    return dict(task_files), starter


def _openevolve_config(e: Experiment, original: Callable[[str], bytes | None]) -> dict:
    return {"evaluator": value(e.problem.get("evaluator")), "program": value(e.problem.get("submit"))}


# The repo's own OpenEvolve evaluator, from a pristine copy of judge/original/, on the program in a copy of starter/:
# the program the agents start from, which the generated evaluator scores too.
OPENEVOLVE_SCORE = """\
import asyncio, importlib, inspect, json, math, os, shutil, sys
evaluator, program, metric = sys.argv[1:4]
shutil.copytree("/swarm/judge/original", "/home/job/original")
shutil.copytree("/swarm/starter", "/home/job/starter")
os.chdir("/home/job/original")
sys.path.insert(0, os.path.dirname(evaluator))
module = importlib.import_module(os.path.splitext(os.path.basename(evaluator))[0])
returned = module.evaluate(program)
if inspect.isawaitable(returned):
    async def wait(awaitable):
        return await awaitable
    returned = asyncio.run(wait(returned))
metrics = returned if isinstance(returned, dict) else getattr(returned, "metrics", {})
value = metrics.get(metric)
try:
    score = None if isinstance(value, bool) else float(value)
except (TypeError, ValueError):
    score = None
print(json.dumps({"%s": score}))
""" % KEY


SAME_PROCESS_GAP = ("On c3, submitted code runs as the same user as the judge, so an evaluator that imports the "
                    "submitted program in its own process lets that program write the result.")
CASCADE_GAP = ("The evaluator defines evaluate_stage1 and the config does not set evaluator.cascade_evaluation to "
               "false, so OpenEvolve would score a program through evaluate_stage1 and its later stages, while the "
               "generated evaluator and both runs of `check` call evaluate(). Compare evaluate() with the stages "
               "before a paid run.")


def _openevolve_notes(e: Experiment) -> list[str]:
    # The reader records the cascade with its own why; a cascade_evaluation set without stages is dropped otherwise.
    cascade = any(d.get("name") == CASCADE and str(d.get("why", "")).startswith(CASCADE_WHY) for d in e.dropped)
    return [SAME_PROCESS_GAP, *([CASCADE_GAP] if cascade else [])]


def _openevolve_command(e: Experiment) -> RepoRun:
    return RepoRun(["python", "-c", OPENEVOLVE_SCORE,
                    posixpath.join("/home/job/original", str(problem_value(e, "evaluator"))),
                    posixpath.join("/home/job/starter", str(problem_value(e, "submit"))),
                    str(problem_value(e, "metric"))], {}, True)


FRAMEWORK = Framework(
    name="openevolve", adapter="openevolve_entry.py", read=read_openevolve, layout=_openevolve_layout,
    judge_config=_openevolve_config, image=plain_image, header=lambda e: "", repo_run=_openevolve_command,
    report_notes=_openevolve_notes,
    starter_files=editable_from_original, required=COMMON_REQUIRED + ("evaluator", "private"))
