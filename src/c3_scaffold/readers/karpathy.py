"""Read a Karpathy-style task, where everything is stated in the prose of a `program.md`.

Each rule is a small function that takes the text and returns a Field. We work on the text only, with regular
expressions and string handling, and never import or run a file of the repo. A metric is accepted only when a `grep`
label and a goal sentence agree, because a wrong metric or direction would make a paid run optimise the wrong thing.
"""
import math
import posixpath
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

from c3_scaffold.blocks import row
from c3_scaffold.compiler import default_settings
from c3_scaffold.deps import python_dependencies
from c3_scaffold.model import Experiment, ExperimentError, Field
from c3_scaffold.readers import (Candidate, experiment_name, experiment_source, field, read_text, rel, submit_path,
                                 unresolved)

DEFAULT_TIMEOUT = 1500
PROJECT_PYTHON = "/opt/problem/.venv/bin/python"     # the image's project environment (deps.dockerfile, project=True)
PLAIN_PYTHON = "python3"
GOAL = re.compile(r"\b(lowest|highest|minimise|minimize|maximise|maximize|lower is better|higher is better)\b", re.I)
GOAL_DIRECTION = {"lowest": "lower", "minimise": "lower", "minimize": "lower", "lower is better": "lower",
                  "highest": "higher", "maximise": "higher", "maximize": "higher", "higher is better": "higher"}
LIST_ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s+")
SENTENCE_END = re.compile(r"(?<!\be\.g)(?<!\bi\.e)[.!?](?=\s|$)")
GREP = re.compile(r"\bgrep\b(?:\s+-[A-Za-z]+)*\s+([\"'])(.*?)\1")
REDIRECT = re.compile(r"(?:&>|\d?>>?)\s*[^\s&|;<>`]+\.log(?=[\s;&|)`]|$)")
STDERR_TO_STDOUT = re.compile(r"\d?>&\d")
SOURCE_PREFIX = re.compile(r"^(?:source|\.)\s+\S+\s*&&\s*")
LINE_LABEL = re.compile(r"^[A-Za-z][A-Za-z ]*:\s+")
TICKS = re.compile(r"`([^`]+)`")
PATH_LIKE = re.compile(r"[\w][\w.\-/]*")
EDITABLE_PHRASE = re.compile(r"the file you modify|the only file you edit", re.I)
TIMEOUT = re.compile(r"\b(?:exceeds|longer than|over)\s+([1-9]\d*)\s+minutes?\b", re.I)
TIMEOUT_CONTEXT = re.compile(r"\b(?:kill|timeout|treat|failure)", re.I)
OPERATORS = (("&&", "&&"), ("|", "|"), (";", ";"), ("$(", "$("), ("`", "`"), (">", ">"), ("<", "<"))
HOME_IN_CODE = re.compile(r"~/\.cache|expanduser\(\s*[\"']~|Path\.home\(\)")


# --- Sentences ------------------------------------------------------------------------------------------------------

@dataclass
class Sentence:
    text: str
    line: int


def _fenced(lines: list[str]) -> list[bool]:
    """Whether each line is inside a fenced code block (the fence lines themselves count as inside)."""
    inside, out = False, []
    for line in lines:
        if line.lstrip().startswith("```"):
            out.append(True)
            inside = not inside
        else:
            out.append(inside)
    return out


def sentences(text: str, *, keep_ticks: bool = False) -> list[Sentence]:
    """The sentences of `text`, each with the line it starts on. A sentence ends at `.`, `!` or `?` before a space or a
    line break, and at the end of a paragraph, a list item, a heading, a table row or a line of a code block. `**` is
    removed first, and backticks too unless `keep_ticks`."""
    lines = text.splitlines()
    units: list[list] = []          # [first line number, [lines]]
    current = None
    for number, (raw, fenced) in enumerate(zip(lines, _fenced(lines)), 1):
        line = raw.replace("**", "")
        if not keep_ticks:
            line = line.replace("`", "")
        if fenced:
            if not raw.lstrip().startswith("```"):
                units.append([number, [line]])
            current = None
            continue
        line = re.sub(r"^\s*(?:>\s?)+", "", line)       # a block quote is ordinary text
        if not line.strip():
            current = None
        elif line.lstrip().startswith(("#", "|")):
            units.append([number, [line]])
            current = None
        elif current is None or LIST_ITEM.match(line):
            current = [number, [line]]
            units.append(current)
        else:
            current[1].append(line)
    out: list[Sentence] = []
    for start, unit in units:
        joined = "\n".join(unit)
        pos = 0
        for end in [m.end() for m in SENTENCE_END.finditer(joined)] + [len(joined)]:
            chunk = joined[pos:end]
            if chunk.strip():
                lead = len(chunk) - len(chunk.lstrip())
                out.append(Sentence(" ".join(chunk.split()), start + joined.count("\n", 0, pos + lead)))
            pos = end
    return out


def _has_label(label: str, text: str) -> bool:
    """`label` as a whole word, with its case."""
    return re.search(rf"(?<!\w){re.escape(label)}(?!\w)", text) is not None


# --- Metric and direction -------------------------------------------------------------------------------------------

def grep_labels(text: str) -> list[tuple[str, int]]:
    """Each label of a quoted `grep` pattern, split on `\\|` and `|`, without `^` and `:`, with the line of its first
    grep."""
    found: dict[str, int] = {}
    for number, line in enumerate(text.splitlines(), 1):
        for match in GREP.finditer(line):
            for part in re.split(r"\\?\|", match.group(2)):
                label = part.replace("^", "").replace(":", "").strip()
                if re.search(r"\w", label):
                    found.setdefault(label, number)
    return list(found.items())


def metric_and_direction(text: str, name: str) -> tuple[Field, Field]:
    """The agreement rule: exactly one grep label appears in sentences that state the goal, and they agree on it."""
    labels = grep_labels(text)
    candidates = [f"{label} ({name}:{line})" for label, line in labels]
    if not labels:
        why = f"{name} has no grep command with a quoted pattern, so there is no metric label to check"
        return unresolved(why), unresolved(why)
    named: dict[str, list[tuple[str, Sentence]]] = {}
    for s in sentences(text):
        directions = sorted({GOAL_DIRECTION[w.lower()] for w in GOAL.findall(s.text)})
        if not directions:
            continue
        for label, _ in labels:
            if _has_label(label, s.text):
                named.setdefault(label, []).extend((d, s) for d in directions)
    if not named:
        why = (f"no grep label of {name} appears in a sentence that states the goal (lowest, highest, minimise, "
               "maximise, lower is better, higher is better); choose the metric and its direction")
        return unresolved(why, candidates), unresolved(why, candidates)
    if len(named) > 1:
        why = f"several grep labels appear in goal sentences ({', '.join(named)}); choose the metric"
        return unresolved(why, candidates), unresolved(why, candidates)
    [(label, uses)] = named.items()
    directions = sorted({d for d, _ in uses})
    if len(directions) > 1:
        said = "; ".join(f"{name}:{s.line} says {d}" for d, s in uses)
        why = f"the goal sentences that name {label} disagree on the direction ({said})"
        return unresolved(why, candidates), unresolved(why, candidates)
    first = uses[0][1]
    source = f"{name}:{first.line}"
    why = f"the grep label {label} is the only one named in a sentence that states the goal: \"{first.text}\""
    return field(label, "read", source, why), field(directions[0], "read", source, why)


# --- The run command ------------------------------------------------------------------------------------------------

def _clean_command(command: str) -> str:
    command = SOURCE_PREFIX.sub("", command.strip())
    command = REDIRECT.sub(" ", command)
    command = STDERR_TO_STDOUT.sub(" ", command)
    return " ".join(command.split())


def run_commands(text: str) -> list[tuple[str, int]]:
    """Every command whose output goes to a `.log` file, without a leading `source … &&` and the redirection, with
    its line, in order and without repeats."""
    found: dict[str, int] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        if not REDIRECT.search(raw):
            continue
        command = next((span for span in TICKS.findall(raw) if REDIRECT.search(span)), None)
        if command is None:
            command = LINE_LABEL.sub("", LIST_ITEM.sub("", raw, count=1), count=1)
        command = _clean_command(command)
        if command:
            found.setdefault(command, number)
    return list(found.items())


def _operator(command: str) -> str | None:
    for token, shown in OPERATORS:
        if token in command:
            return shown
    if command.rstrip().endswith("&"):
        return "&"
    return None


def adapter_command(command: str, *, project: bool) -> list[str] | None:
    """The argument list the adapter runs: `uv run` stripped, and `python` or `python3` (or a bare `.py` file after
    `uv run`) run with the image's Python. None when the command cannot be run that way."""
    try:
        args = shlex.split(command)
    except ValueError:
        return None
    python = PROJECT_PYTHON if project else PLAIN_PYTHON
    if args[:2] == ["uv", "run"]:
        args = args[2:]
        if not args or args[0].startswith("-"):
            return None
        if args[0].endswith(".py"):
            return [python, *args]
    if args and args[0] in ("python", "python3"):
        return [python, *args[1:]]
    return args or None


def _program_file(command: str) -> str | None:
    """The file a command runs: after `python`, `python3`, `uv run` (and `uv run python`), `bash` or `sh`."""
    try:
        args = shlex.split(SOURCE_PREFIX.sub("", command.strip()))
    except ValueError:
        return None
    if args[:2] == ["uv", "run"]:
        args = args[2:]
        if args and args[0].endswith(".py"):
            return args[0]
    if len(args) >= 2 and args[0] in ("python", "python3", "bash", "sh") and not args[1].startswith("-"):
        return args[1]
    return None


def run_command(text: str, name: str) -> Field:
    found = run_commands(text)
    if not found:
        return unresolved(f"{name} names no command whose output goes to a .log file")
    if len(found) > 1:
        return unresolved(f"{name} names several run commands whose output goes to a .log file; choose one",
                          [f"{command} ({name}:{line})" for command, line in found])
    [(command, line)] = found
    operator = _operator(command)
    if operator is not None:
        return unresolved(f"the run command `{command}` at {name}:{line} still holds the shell operator "
                          f"`{operator}` after the redirection is dropped, and the evaluator runs an argument list, "
                          "never a shell", [f"{command} ({name}:{line})"])
    if adapter_command(command, project=True) is None:
        return unresolved(f"the run command `{command}` at {name}:{line} cannot be split into an argument list "
                          "(or passes options to uv run)", [f"{command} ({name}:{line})"])
    return field(command, "read", f"{name}:{line}", "the one command whose output goes to a .log file")


# --- Other fields ---------------------------------------------------------------------------------------------------

def timeout(text: str, name: str) -> Field:
    """The N of "exceeds N minutes", "longer than N minutes" or "over N minutes" in a sentence that also says kill,
    timeout, treat or failure, in seconds; else our default."""
    found: dict[int, int] = {}
    for s in sentences(text):
        if TIMEOUT_CONTEXT.search(s.text):
            for minutes in TIMEOUT.findall(s.text):
                found.setdefault(int(minutes) * 60, s.line)
    if not found:
        return field(DEFAULT_TIMEOUT, "default",
                     why=f"{name} states no run time limit in minutes, so we use {DEFAULT_TIMEOUT} seconds")
    if len(found) > 1:
        return unresolved(f"{name} states several run time limits", [f"{s} s ({name}:{line})" for s, line in found.items()])
    [(seconds, line)] = found.items()
    return field(seconds, "read", f"{name}:{line}", "the run time limit after which program.md says to kill the run")


def editable_paths(text: str) -> list[tuple[str, int]]:
    """Paths in backticks in a sentence that calls them the file you modify or the only file you edit."""
    found: dict[str, int] = {}
    for s in sentences(text, keep_ticks=True):
        if EDITABLE_PHRASE.search(s.text):
            for span in TICKS.findall(s.text):
                if PATH_LIKE.fullmatch(span) and ("." in span or "/" in span):
                    found.setdefault(posixpath.normpath(span), s.line)
    return list(found.items())


def named_paths(text: str) -> list[str]:
    """Every path-like span in backticks, in order and without repeats."""
    spans = (span for span in TICKS.findall(text) if PATH_LIKE.fullmatch(span) and ("." in span or "/" in span))
    return list(dict.fromkeys(posixpath.normpath(s) for s in spans))


def _inside(path: str) -> bool:
    return not (posixpath.isabs(path) or path == ".." or path.startswith("../"))


def prepare_command(text: str, name: str, run_files: set[str]) -> Field | None:
    """A command in backticks that starts with python, python3, uv run, bash or sh and runs a file other than the run
    command's, whose name starts with `prepare` or `download`. None when there is none."""
    lines = text.splitlines()
    found: dict[str, int] = {}
    for number, (raw, fenced) in enumerate(zip(lines, _fenced(lines)), 1):
        if fenced:
            continue
        for span in TICKS.findall(raw):
            command = SOURCE_PREFIX.sub("", span.strip())
            if not re.match(r"(?:python3?|uv\s+run|bash|sh)\s", command):
                continue
            program = _program_file(command)
            if program is None or posixpath.normpath(program) in run_files:
                continue
            if posixpath.basename(program).startswith(("prepare", "download")):
                found.setdefault(command, number)
    if not found:
        return None
    if len(found) > 1:
        return unresolved(f"{name} names several commands that prepare data; choose one",
                          [f"{c} ({name}:{line})" for c, line in found.items()])
    [(command, line)] = found.items()
    if adapter_command(command, project=True) is None:
        return unresolved(f"the prepare command `{command}` at {name}:{line} cannot be split into an argument list "
                          "(or passes options to uv run)", [f"{command} ({name}:{line})"])
    return field(command, "inferred", f"{name}:{line}",
                 "a command that runs a file named prepare… or download… other than the run command's; we run it "
                 "when the image is built, so the data is in the image")


def _mentions_home(path: Path, shown: str) -> str | None:
    text, _ = read_text(path)
    for number, line in enumerate((text or "").splitlines(), 1):
        if HOME_IN_CODE.search(line) if path.suffix == ".py" else "~/.cache" in line:
            return f"{shown}:{number}"
    return None


def _minutes(seconds: Field) -> Field:
    if seconds.status == "unresolved":
        return field(30, "default", why="our default, because the timeout is unresolved")
    minutes = max(30, math.ceil(10 * seconds.value / 60))
    return field(minutes, "default", why=f"the larger of 30 and ten times the timeout ({seconds.value} s), because "
                                         "the evaluator runs the training and an agent waits for each run")


# --- The reader -----------------------------------------------------------------------------------------------------

def read_karpathy(root: Path, c: Candidate, config: Path | None) -> Experiment:
    root = Path(root)
    if config is None and not c.configs:
        raise ExperimentError(f"{c.task.as_posix()} has no program file.")
    if config is None and len(c.configs) > 1:
        raise ExperimentError(f"{c.task.as_posix()} has several program files "
                              f"({', '.join(p.as_posix() for p in c.configs)}); choose one with --config.")
    program = root / c.task / (config if config is not None else c.configs[0])
    name = rel(program, root)
    text, why = read_text(program)
    if text is None:
        raise ExperimentError(f"cannot read {name}: {why}")

    # The problem folder: program.md's folder, else the repo root, whichever holds every editable path.
    paths = editable_paths(text)
    folders = list(dict.fromkeys([program.parent, root]))
    task_dir = folders[0]
    if not paths:
        editable = unresolved(f"{name} calls no path in backticks \"the file you modify\" or \"the only file you edit\"")
    elif not all(_inside(p) for p, _ in paths):
        editable = unresolved(f"{name} names an editable path outside the repo", [p for p, _ in paths])
    else:
        holding = next((f for f in folders if all((f / p).exists() for p, _ in paths)), None)
        if holding is None:
            editable = unresolved(f"{name} names {', '.join(p for p, _ in paths)} as the file to modify, but neither "
                                  f"its own folder nor the repo root holds {'it' if len(paths) == 1 else 'all of them'}",
                                  [p for p, _ in paths])
        else:
            task_dir = holding
            editable = field([p for p, _ in paths], "read", f"{name}:{paths[0][1]}",
                             "described in program.md as the file you modify")
    task = Path(rel(task_dir, root)) if task_dir != root else Path(".")
    editable_list = editable.value if editable.status != "unresolved" else []
    protected = [p for p in named_paths(text) if _inside(p) and p not in editable_list
                 and (task_dir / p).is_file() and (task_dir / p).resolve() != program.resolve()]

    metric, direction = metric_and_direction(text, name)
    command = run_command(text, name)
    seconds = timeout(text, name)
    problem: dict[str, Field] = {
        "editable": editable,
        "submit": submit_path(editable),
        "run_command": command,
        "metric": metric,
        "direction": direction,
        "timeout_seconds": seconds,
        "instructions": field(text, "read", f"{name}:1", "program.md, unchanged"),
    }
    python_code = [Path(p) for p in [*editable_list, *protected] if p.endswith(".py") and (task_dir / p).is_file()]
    problem["dependencies"] = python_dependencies(task_dir, python_code, root=root)
    if protected:
        problem["protected"] = field(protected, "read", f"{name}:1",
                                     "files that program.md names and the agent does not edit; the image gets them "
                                     "for the prepare command")
    run_files = {posixpath.normpath(f) for f in (_program_file(cmd) for cmd, _ in run_commands(text)) if f}
    prepare = prepare_command(text, name, run_files)
    if prepare is not None:
        problem["prepare_command"] = prepare
    else:
        home = _mentions_home(program, name)
        code = sorted({*python_code, *(p.relative_to(task_dir) for p in task_dir.glob("*.py") if p.is_file())})
        for p in code:
            home = home or _mentions_home(task_dir / p, rel(task_dir / p, root))
        if home is not None:
            problem["data"] = unresolved(
                f"{home} refers to a folder under the home folder (~/.cache or the home path), and {name} names no "
                "command that prepares the data; a c3 job has another HOME, so put the data in the image (set "
                "problem.prepare_command) or settle where it comes from")
    for p in python_code:
        body, _ = read_text(task_dir / p)
        hit = next((n for n, line in enumerate((body or "").splitlines(), 1) if "cuda" in line.lower()), None)
        if hit is not None:
            problem["hardware"] = field("l40", "default", why=f"`cuda` appears at {rel(task_dir / p, root)}:{hit}, so "
                                                              "the task needs a GPU; l40 is our default GPU")
            break

    loop = {k: field(v, "default", why="the Karpathy-style loop") for k, v in row("karpathy").items()}
    settings = {k: field(v, "default", why="our default" if k in ("model", "usd")
                         else "our fixed text" if k.endswith("_prompt") else "the value in c3's examples")
                for k, v in default_settings({k: f.value for k, f in loop.items()}).items()}
    settings["minutes"] = _minutes(seconds)
    return Experiment(experiment_name(root, task), "karpathy", experiment_source(root, task),
                      problem, loop, settings, [])
