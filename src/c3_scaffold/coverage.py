"""`c3-scaffold coverage <list>`: run detect and read over the repos of a list, and count each field's status.

Each line of the list is `<url or path> <commit> [task] [# group]`. We fetch a URL at its pinned commit into a cache
folder (`git init`, `git fetch --depth 1 <url> <commit>`, `git checkout FETCH_HEAD`), eight at a time with a limit of
60 seconds each, and reuse a cached folder whose checked-out commit is the pinned one. A local path has `-` as its commit
and is read in place. We never run or import anything from a fetched repo: detect and read parse files as text, YAML
and `ast`, and git runs only to fetch.

A repo that cannot be fetched, and a repo in which nothing is recognised, each give one record of their own kind, so
that they stay in the denominator of the table. The table counts the four statuses separately and never adds them.
"""
import hashlib
import json
import math
import os
import re
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from c3_scaffold.check import run_command
from c3_scaffold.model import SECTIONS, STATUSES, ExperimentError
from c3_scaffold.readers import detect, git_commit, read

FETCH_SECONDS = 60
PARALLEL = 8
NO_COMMIT = "-"
COMMIT = re.compile(r"[0-9a-f]{40}")
# Fields whose value, source and reason a candidate's record keeps, for the hand check and the metric's reasons. Of
# every other field the record keeps only the status, so that the records of a few hundred candidates stay small.
KEPT = ("problem.editable", "problem.run_command", "problem.metric", "problem.direction", "problem.timeout_seconds")
# The classes of reason for an unresolved Karpathy metric, by a phrase of the reason that the reader gives.
METRIC_REASONS = (("no grep label", "has no grep command"), ("no bound goal sentence", "is bound to a goal word ("),
                  ("contested", "does not state the goal plainly"), ("several labels", "several grep labels"),
                  ("conflicting directions", "disagree on the direction"))


@dataclass
class Entry:
    repo: str
    commit: str
    task: str | None
    group: str
    line: int


def is_url(text: str) -> bool:
    return "://" in text or text.startswith("git@")


def default_cache() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "c3-scaffold" / "coverage"


# --- The list --------------------------------------------------------------------------------------------------------

def parse_list(text: str, shown: str) -> list[Entry]:
    """The entries of a list file. Blank lines and lines starting with `#` are skipped; ` #` starts the group."""
    entries = []
    for number, raw in enumerate(text.splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        words, _, group = raw.partition(" #")
        parts = words.split()
        where = f"{shown} line {number}"
        if len(parts) not in (2, 3):
            raise ExperimentError(f"{where} must be `<url or path> <commit> [task] [# group]`, not {raw.strip()!r}.")
        repo, commit = parts[0], parts[1]
        if repo.startswith("-"):
            raise ExperimentError(f"{where}: the repo {repo!r} starts with `-`, which git would read as an option.")
        if commit != NO_COMMIT and not COMMIT.fullmatch(commit):
            raise ExperimentError(f"{where}: the commit must be 40 hexadecimal digits or `-`, not {commit!r}.")
        if not is_url(repo) and commit != NO_COMMIT:
            raise ExperimentError(f"{where}: {repo} is a local path, which is read in place, so its commit must be `-`.")
        entries.append(Entry(repo, commit, parts[2] if len(parts) == 3 else None, group.strip(), number))
    return entries


# --- Fetching --------------------------------------------------------------------------------------------------------

def cache_name(url: str, commit: str) -> str:
    """The cache folder of a URL at a commit: a readable form of the URL, a hash of it, and the commit."""
    readable = re.sub(r"[^A-Za-z0-9._-]+", "_", url.split("://", 1)[-1]).strip("._")[-60:]
    return f"{readable}-{hashlib.sha256(url.encode()).hexdigest()[:8]}-{commit[:12]}"


def fetch(url: str, commit: str, into: Path) -> str:
    """Fetch `url` at `commit` into `into`, unless it is already checked out there. "" on success, else the reason."""
    if git_commit(into) == commit:
        return ""
    shutil.rmtree(into, ignore_errors=True)
    into.mkdir(parents=True)
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1"}
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    git = ["git", "-c", "core.hooksPath=/dev/null", "-c", "advice.detachedHead=false", "-C", str(into)]
    deadline = time.monotonic() + FETCH_SECONDS
    for step in (["init", "-q"], ["fetch", "-q", "--depth", "1", url, commit], ["checkout", "-q", "FETCH_HEAD"]):
        left = math.ceil(deadline - time.monotonic())
        why = ""
        if left <= 0:
            why = f"fetching took longer than {FETCH_SECONDS} s"
        else:
            ran = run_command([*git, *step], left, env=env)
            if ran.missing:
                why = "git is not installed"
            elif ran.timed_out:
                why = f"git {step[0]} did not finish within the {FETCH_SECONDS} s limit for one repo"
            elif ran.code != 0:
                why = f"git {step[0]} failed: {' '.join(ran.stderr.split()) or f'exit {ran.code}'}"
        if why:
            shutil.rmtree(into, ignore_errors=True)
            return why
    return ""


# --- Records ---------------------------------------------------------------------------------------------------------

def _record(e: Entry, kind: str, **more) -> dict:
    return {"kind": kind, "line": e.line, "repo": e.repo, "commit": e.commit, "group": e.group, **more}


def _candidate_records(e: Entry, root: Path) -> list[dict]:
    found = detect(root)
    chosen = found if e.task is None else [c for c in found if c.task == Path(os.path.normpath(e.task))]
    if not chosen:
        where = "the repo" if e.task is None else f"the task folder {e.task}"
        elsewhere = f"; detect found only {', '.join(f'{c.task.as_posix()} ({c.framework})' for c in found)}" \
            if found else ""
        return [_record(e, "unrecognised", framework=None, task=e.task,
                        detail=f"nothing in {where} is recognised as a Karpathy-style, OpenEvolve or CORAL task"
                               f"{elsewhere}")]
    rows = []
    for c in chosen:
        config = c.configs[0] if len(c.configs) > 1 else None       # c.configs is sorted
        base = dict(framework=c.framework, task=c.task.as_posix(), configs=len(c.configs),
                    config=config.as_posix() if config is not None else None)
        try:
            x = read(root, c, config)
        except ExperimentError as err:
            rows.append(_record(e, "refused", **base, error=" ".join(str(err).split())))
            continue
        fields = {f"{s}.{name}": f for s in SECTIONS for name, f in getattr(x, s).items()}
        rows.append(_record(
            e, "candidate", **base,
            status={s: {name: f.status for name, f in getattr(x, s).items()} for s in SECTIONS},
            why={k: fields[k].why for k in KEPT if k in fields and fields[k].status == "unresolved"},
            value={k: fields[k].value for k in KEPT if k in fields and fields[k].status != "unresolved"},
            source={k: fields[k].source for k in KEPT if k in fields and fields[k].source}))
    return rows


def run(list_file: Path, cache: Path) -> list[dict]:
    """One record per candidate, per unfetched repo and per repo with nothing recognised, in the order of the list."""
    list_file = Path(list_file)
    try:
        text = list_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        raise ExperimentError(f"cannot read the list {list_file}: {err}") from None
    entries = parse_list(text, str(list_file))
    folders: dict[tuple[str, str], Path] = {}
    for e in entries:
        if is_url(e.repo) and e.commit != NO_COMMIT:
            folders.setdefault((e.repo, e.commit), Path(cache) / cache_name(e.repo, e.commit))
    with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
        errors = dict(zip(folders, pool.map(lambda key: fetch(key[0], key[1], folders[key]), folders)))
    rows: list[dict] = []
    for e in entries:
        if not is_url(e.repo):
            root = list_file.parent / e.repo
            if not root.is_dir():
                rows.append(_record(e, "fetch_failed", framework=None, task=e.task, error=f"{root} is not a folder"))
                continue
        elif e.commit == NO_COMMIT:
            rows.append(_record(e, "fetch_failed", framework=None, task=e.task,
                                error="no commit is pinned (`-`), because git ls-remote found no repo at this URL "
                                      "when the list was written, so we do not fetch it"))
            continue
        else:
            root = folders[(e.repo, e.commit)]
            if errors[(e.repo, e.commit)]:
                rows.append(_record(e, "fetch_failed", framework=None, task=e.task,
                                    error=errors[(e.repo, e.commit)]))
                continue
        rows.extend(_candidate_records(e, root))
    return rows


# --- The table -------------------------------------------------------------------------------------------------------

def _line(cells) -> str:
    return "| " + " | ".join(str(c) for c in cells) + " |"


def _grid(header: list[str], rows: list[list]) -> list[str]:
    return [_line(header), _line(["---"] + ["---:"] * (len(header) - 1)), *(_line(r) for r in rows)]


KINDS = ("candidate", "refused", "unrecognised", "fetch_failed")
NEEDED = {"candidate": ("framework", "task", "status", "why"), "refused": ("framework", "task")}


def check_records(rows, shown: str) -> list[dict]:
    """`rows` if they have the shape that `run` gives and `table` reads, else ExperimentError naming the first fault."""
    if not isinstance(rows, list):
        raise ExperimentError(f"{shown} must hold a JSON list of records, not {type(rows).__name__}.")
    for i, r in enumerate(rows):
        where = f"{shown}: record {i + 1}"
        if not isinstance(r, dict) or r.get("kind") not in KINDS:
            raise ExperimentError(f"{where} must be an object whose kind is one of {', '.join(KINDS)}.")
        missing = [k for k in ("line", "repo", "commit", "group", *NEEDED.get(r["kind"], ())) if k not in r]
        if missing:
            raise ExperimentError(f"{where} ({r['kind']}) has no {', '.join(missing)}.")
        if r["kind"] == "candidate" and not (isinstance(r["status"], dict) and isinstance(r["why"], dict)
                                             and all(isinstance(v, dict) for v in r["status"].values())):
            raise ExperimentError(f"{where} must have status as an object of sections and why as an object.")
    return rows


def metric_reason(why: str) -> str:
    return next((name for name, phrase in METRIC_REASONS if phrase in why), "other reason")


def _field_order(name: str) -> int:
    return SECTIONS.index(name.split(".", 1)[0])


def statuses(row: dict) -> dict[str, str]:
    """A candidate's status per field, by dotted name ("problem.metric")."""
    return {f"{section}.{name}": status for section, fields in row["status"].items() for name, status in fields.items()}


def records_json(rows: list[dict]) -> str:
    """The records as a JSON list with one record per line."""
    return "[\n" + ",\n".join(json.dumps(r, separators=(",", ":")) for r in rows) + "\n]\n"


def table(rows: list[dict]) -> str:
    """The Markdown table: per group, the repos and candidates, then per framework the count of each status per field,
    then for Karpathy-style candidates the reasons an unresolved metric gives."""
    out: list[str] = []
    for group in dict.fromkeys(r["group"] for r in rows):
        mine = [r for r in rows if r["group"] == group]
        kinds = [r["kind"] for r in mine]
        found = [r for r in mine if r["kind"] in ("candidate", "refused")]
        out += [f"## {group or 'ungrouped'}", ""]
        out += _grid(["repos listed", "failed to fetch", "nothing recognised", "candidates", "refused by the reader"],
                     [[len({r["line"] for r in mine}), kinds.count("fetch_failed"), kinds.count("unrecognised"),
                       len(found), kinds.count("refused")]])
        for framework in dict.fromkeys(r["framework"] for r in found):
            read_rows = [r for r in found if r["framework"] == framework and r["kind"] == "candidate"]
            flat = [statuses(r) for r in read_rows]
            names = sorted(dict.fromkeys(k for st in flat for k in st), key=_field_order)
            out += ["", f"### {framework}: {len(read_rows)} candidates read", "",
                    "Each row counts the candidates read, by the status of one field; `absent` counts the candidates "
                    "without the field.", ""]
            out += _grid(["field", *STATUSES, "absent"],
                         [[name, *(sum(st.get(name) == s for st in flat) for s in STATUSES),
                           sum(name not in st for st in flat)] for name in names])
            if framework == "karpathy":
                reasons = [metric_reason(r["why"].get("problem.metric", "")) for r, st in zip(read_rows, flat)
                           if st.get("problem.metric") == "unresolved"]
                both = sum(st.get("problem.metric") == "read" and st.get("problem.direction") == "read" for st in flat)
                classes = [name for name, _ in METRIC_REASONS] + ["other reason"]
                out += ["", "### karpathy: metric and direction", ""]
                out += _grid(["candidates read", "metric and direction both read", *classes],
                             [[len(read_rows), both, *(reasons.count(c) for c in classes)]])
        out.append("")
    return "\n".join(out)
