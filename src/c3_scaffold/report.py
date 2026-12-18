"""REPORT.md: what was read, inferred, defaulted, dropped and left unresolved, and the commands to run next."""
from pathlib import Path
from typing import Any

from c3_scaffold import frameworks
from c3_scaffold.blocks import effective_exchange, is_count
from c3_scaffold.collect import MAX_BYTES
from c3_scaffold.model import RESCAFFOLD, SECTIONS, Experiment

UPLOADED = ("swarm.yaml", "evaluator.yaml", "recent.py", "judge", "starter")   # what `c3 swarm start` sends
MAX_FILES = 2000
VALUE_WIDTH = 70

SETTLED = ("Every field is settled, but the folder is not checked yet: run `c3-scaffold check {folder}` to decide "
           "whether it is ready.")
NOT_READY = "Not ready: settle the points under \"To settle\", then run `c3-scaffold compile {folder}`."
NOT_READY_RESCAFFOLD = ("Not ready: settle the points under \"To settle\". For the points that say so, " + RESCAFFOLD
                        + "; for the others, run `c3-scaffold compile {folder}`.")
PRIVATE_GAP = ("On c3, submitted code runs as the same user as the judge and its network is not cut off, so the files "
               "in {folder} are not fully hidden from a submission.")
REGISTRY = ("c3's docs state that a job uses a public image on Docker Hub or ghcr.io unless c3 has registered a "
            "credential for the registry, so push to a public repository there. We have not tested this for the "
            "image of a swarm's Function.")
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


def builds_image(e: Experiment) -> bool:
    """True when the evaluator's image is our own, built from image/ and named under --image-repo, so the user has to
    build and push it. An image the user named is used as given, and python:3.12 is pulled as it is."""
    image = e.problem.get("image")
    return image is not None and image.status == "inferred"


def _next_steps(e: Experiment, out: Path, files_in: Path, ready: bool, rescaffold: bool) -> list[str]:
    """For a folder that is not ready the list ends at settling its points, so it names no command that starts a run:
    c3's dry run accepts placeholder values such as `UNRESOLVED`, so it would not stop the user."""
    steps = ["To change a value, edit experiment.yaml (set its status to read) and run "
             f"`c3-scaffold compile {out}`."]
    if not ready:
        again = f" For a point that says so, {RESCAFFOLD} instead." if rescaffold else ""
        steps.append(f"Settle the points under \"To settle\", then run `c3-scaffold compile {out}`.{again} The new "
                     "REPORT.md then gives the steps up to the run.")
        return [f"{i}. {s}" for i, s in enumerate(steps, 1)]
    image = e.problem.get("image")
    if builds_image(e) and (Path(files_in) / "image" / "Dockerfile").is_file():
        steps.append(f"Build and push the image:\n\n    docker build -t {image.value} {out}/image\n"
                     f"    docker push {image.value}\n\n   {REGISTRY}\n")
    elif image is not None and image.status == "read":
        deps = e.problem.get("dependencies")
        listed = deps.value if deps is not None and deps.status != "unresolved" and isinstance(deps.value, list) else []
        steps.append(f"We use the image {image.value} as given (problem.image) and build nothing. "
                     + (f"It must hold the dependencies listed in problem.dependencies: {', '.join(listed)}."
                        if listed else "It must hold everything the evaluator imports."))
    steps.append("Optionally, take a quick look with c3's dry run. It checks the file's structure only and accepts "
                 "placeholder values, so it is weaker than `c3-scaffold check` in the next step:\n\n"
                 f"    cd {out} && c3 swarm start swarm.yaml --dry-run\n")
    steps.append("Check the folder. This runs c3's dry run, looks up the hardware and the image, and compares the "
                 "starter's score under the generated evaluator with the repo's own (in Docker):\n\n"
                 f"    c3-scaffold check {out}\n")
    steps.append("Store the OpenRouter key once, if it is not stored yet:\n\n    c3 secret set OPENROUTER_API_KEY\n")
    steps.append("Start the run, only once `c3-scaffold check` gave a verdict that begins with \"ready\":\n\n"
                 f"    cd {out} && c3 swarm start swarm.yaml\n")
    return [f"{i}. {s}" for i, s in enumerate(steps, 1)]


def render(e: Experiment, left_out: list[str], out: Path, *, files_in: Path | None = None) -> str:
    """The report for the folder `out`. `files_in` is where its files are now, when they are not in `out` yet."""
    files_in = files_in if files_in is not None else out
    reasons = not_ready(e, files_in)
    unresolved = [getattr(e, section)[key] for section, key in (name.split(".", 1) for name in e.unresolved())]
    rescaffold = any(RESCAFFOLD in f.why for f in unresolved)       # a field that only a new scaffold can settle
    first = SETTLED if not reasons else NOT_READY_RESCAFFOLD if rescaffold else NOT_READY
    lines = [first.format(folder=out), "", f"# {e.name}", "",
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
    kind = frameworks.FRAMEWORKS.get(e.framework)
    gaps = list(kind.report_notes(e)) if kind is not None else []      # a copy: PRIVATE_GAP is appended
    private = e.problem.get("private")
    if private is not None and private.status != "unresolved" and private.value:
        gaps.append(PRIVATE_GAP.format(folder=kind.private_folder if kind is not None else "judge/original/"))
    if gaps:
        lines += ["## Known gaps", "", *(f"- {g}" for g in gaps), ""]
    lines += ["## Next steps", "", *_next_steps(e, out, files_in, not reasons, rescaffold)]
    return "\n".join(lines).rstrip() + "\n"
