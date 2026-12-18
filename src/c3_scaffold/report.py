"""REPORT.md: what was read, inferred, defaulted, dropped and left unresolved, and the commands to run next."""
import re
from pathlib import Path
from typing import Any

from c3_scaffold.blocks import effective_exchange, is_count
from c3_scaffold.model import SECTIONS, Experiment

UPLOADED = ("swarm.yaml", "evaluator.yaml", "recent.py", "judge", "starter")   # what `c3 swarm start` sends
MAX_FILES = 2000
MAX_BYTES = 10_000_000
VALUE_WIDTH = 70

SETTLED = ("Every field is settled, but the folder is not checked yet: run `c3-scaffold check {folder}` to decide "
           "whether it is ready.")
NOT_READY = "Not ready: settle the points under \"To settle\", then run `c3-scaffold compile {folder}`."
PRIVATE_GAP = ("On c3, submitted code runs as the same user as the judge and its network is not cut off, so the files "
               "in judge/original/ are not fully hidden from a submission.")
PRINTED_SCORE_GAP = ("The score is the last `<metric>: <number>` line that the training prints, so it is printed by code "
                     "the agent edits, and an agent could print a false one. That is how the original framework works.")
FRAMEWORK_GAPS = {"karpathy": (PRINTED_SCORE_GAP,)}
SECTION_TITLES = {"read": ("Read from the repo", "source"), "inferred": ("Inferred", "evidence"),
                  "default": ("Defaults", "why")}


def upload_problems(out: Path) -> list[str]:
    """c3's upload limits, checked over the files that `c3 swarm start` would send."""
    count, size = 0, 0
    for name in UPLOADED:
        p = Path(out) / name
        paths = [p] if p.is_file() else [q for q in p.rglob("*") if q.is_file()] if p.is_dir() else []
        count += len(paths)
        size += sum(q.stat().st_size for q in paths)
    problems = []
    if count > MAX_FILES:
        problems.append(f"c3 uploads at most 2,000 files, and the swarm sends {count:,}.")
    if size > MAX_BYTES:
        problems.append(f"c3 uploads at most 10 MB of text, and the swarm sends {size:,} bytes.")
    return problems


def not_ready(e: Experiment, out: Path) -> list[str]:
    """Every reason the folder cannot run yet: unresolved fields and broken upload limits (of the files in `out`)."""
    reasons = []
    for name in e.unresolved():
        section, key = name.split(".", 1)
        f = getattr(e, section)[key]
        line = f"`{name}` is unresolved: {f.why or 'no reason given'}"
        if f.candidates:
            line += f" Candidates: {', '.join(f.candidates)}."
        reasons.append(line)
    return reasons + upload_problems(out)


def loop_differences(e: Experiment) -> list[str]:
    """Where the compiled loop does not do what a block says."""
    loop = {k: f.value for k, f in e.loop.items()}
    groups = loop.get("groups")
    found = []
    if not is_count(groups):
        return found
    if loop.get("exchange", "none") != "none" and effective_exchange(loop) == "none":
        found.append(f"exchange {loop['exchange']} is dropped: with one group there is nothing to exchange between.")
    if loop.get("kept_per") == "group" and loop.get("keep") != "best_per_niche" and groups < 2:
        found.append("kept_per group with one group compiles like kept_per run: all agents share one kept version.")
    return found


def _short(value: Any) -> str:
    if isinstance(value, list):
        text = ", ".join(str(v) for v in value) if value else "(none)"
    else:
        text = str(value)
    first = text.strip().splitlines()[0] if text.strip() else text
    if first != text.strip() or len(first) > VALUE_WIDTH:
        first = first[:VALUE_WIDTH].rstrip() + " …"
    return first.replace("|", "\\|")


def _table(rows: list[tuple[str, str, str]], header: tuple[str, str, str]) -> list[str]:
    lines = [f"| {header[0]} | {header[1]} | {header[2]} |", "|---|---|---|"]
    lines += ["| " + " | ".join((a, b, c.replace("|", "\\|"))) + " |" for a, b, c in rows]
    return lines


def _next_steps(e: Experiment, out: Path, files_in: Path) -> list[str]:
    steps = ["To change a value, edit experiment.yaml (set its status to read) and run "
             f"`c3-scaffold compile {out}`."]
    image = e.problem.get("image")
    if (Path(files_in) / "image" / "Dockerfile").is_file() and image is not None and image.status != "unresolved":
        steps.append(f"Build and push the image:\n\n    docker build -t {image.value} {out}/image\n"
                     f"    docker push {image.value}\n")
    steps.append(f"Check the folder with c3:\n\n    cd {out} && c3 swarm start swarm.yaml --dry-run\n")
    steps.append("Store the OpenRouter key once, if it is not stored yet:\n\n    c3 secret set OPENROUTER_API_KEY\n")
    steps.append(f"Start the run:\n\n    cd {out} && c3 swarm start swarm.yaml\n")
    return [f"{i}. {s}" for i, s in enumerate(steps, 1)]


def render(e: Experiment, left_out: list[str], out: Path, *, files_in: Path | None = None) -> str:
    """The report for the folder `out`. `files_in` is where its files are now, when they are not in `out` yet."""
    files_in = files_in if files_in is not None else out
    reasons = not_ready(e, files_in)
    lines = [(NOT_READY if reasons else SETTLED).format(folder=out), "", f"# {e.name}", "",
             f"Repo {e.source.get('repo', '')}, commit {e.source.get('commit') or 'unknown'}, "
             f"task `{e.source.get('task', '.')}`, framework {e.framework}. Folder {out}.", ""]
    if reasons:
        lines += ["## To settle", "", *(f"- {r}" for r in reasons), ""]
    for status, (title, column) in SECTION_TITLES.items():
        rows = [(f"{section}.{name}", _short(f.value), f.source if status == "read" else f.why or f.source)
                for section in SECTIONS for name, f in getattr(e, section).items() if f.status == status]
        if rows:
            lines += [f"## {title}", "", *_table(rows, ("field", "value", column)), ""]
    if e.dropped:
        rows = [(str(d.get("name", "")), _short(d.get("value", "")), str(d.get("why", ""))) for d in e.dropped]
        lines += ["## Dropped settings", "", "Read from the repo, with no c3 equivalent.", "",
                  *_table(rows, ("setting", "value", "why")), ""]
    differences = loop_differences(e)
    if differences:
        lines += ["## Where the compiled loop differs from the blocks", "", *(f"- {d}" for d in differences), ""]
    if left_out:
        lines += ["## Files left out", "", *(f"- {entry}" for entry in left_out), ""]
    gaps = list(FRAMEWORK_GAPS.get(e.framework, ()))
    metric, direction = e.problem.get("metric"), e.problem.get("direction")
    if (e.framework == "karpathy" and metric is not None and direction is not None and metric.status == "read"
            and direction.status == "read" and re.fullmatch(r".+\.md:\d+", metric.source)):
        # The agreement rule cannot tell a primary metric from a secondary one when only the secondary is bound.
        gaps.append(f"The metric {metric.value} and the direction {direction.value} come from the sentence at "
                    f"{metric.source}; read that line before a paid run.")
    private = e.problem.get("private")
    if private is not None and private.status != "unresolved" and private.value:
        gaps.append(PRIVATE_GAP)
    if gaps:
        lines += ["## Known gaps", "", *(f"- {g}" for g in gaps), ""]
    lines += ["## Next steps", "", *_next_steps(e, out, files_in)]
    return "\n".join(lines).rstrip() + "\n"
