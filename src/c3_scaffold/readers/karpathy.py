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
GOAL_DIRECTION = {"lowest": "lower", "minimise": "lower", "minimize": "lower", "lower is better": "lower",
                  "highest": "higher", "maximise": "higher", "maximize": "higher", "higher is better": "higher"}
# A goal word binds a label only right before it (one article may stand between, and the label must then end the
# sentence or be followed by punctuation or a dash) or right after it (at most three spaces or punctuation marks
# between). Goal words and articles match without case; the label keeps its case.
GOAL_BEFORE = (r"\b(?i:(lowest|highest|minimi[sz]e|maximi[sz]e))\s+(?:(?i:the|a|an)\s+)?(?<!\w){label}"
               r"(?=\s*$|[.,;:!)(]|\s+[-–—])")  # the label ends its phrase: not a modifier of a following noun
# A dash counts only after whitespace: a hyphen attached to the label makes a compound word (val_bpb-based).
GOAL_AFTER = r"(?<!\w){label}(?!\w)[^\w]{{0,3}}(?i:(lower is better|higher is better))\b"
# A bound sentence that also holds one of these does not state the goal plainly, so it contests the label.
CONTESTING = re.compile(r"\bnot\b|n't\b|\bnever\b|\bwithout\b|\bwhile\b|\binstead\b|\brather than\b|\?", re.I)
LIST_ITEM = re.compile(r"\s*(?:[-*+]|\d+[.)])\s+")
SENTENCE_END = re.compile(r"(?<!\be\.g)(?<!\bi\.e)[.!?](?=\s|$)")
GREP = re.compile(r"\bgrep\b(?:\s+-[A-Za-z]+)*\s+([\"'])(.*?)\1")
REDIRECT = re.compile(r"(?:&>|\d?>>?)\s*[^\s&|;<>`]+\.log(?=[\s;&|)`]|$)")
# Output sent to a .log file through a pipe into `tee`. We collect such a command like a redirecting one and keep the
# pipe in its text, so that it is unresolved: an argument list cannot hold a pipe.
TEE_LOG = re.compile(r"\|\s*tee\s+(?:(?:-a|--append)\s+)?[^\s&|;<>`]+\.log(?=[\s;&|)`]|$)")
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


def bound_directions(label: str, sentence: str) -> list[str]:
    """The directions of the goal words that bind `label` in `sentence`, in a bound form only."""
    return [GOAL_DIRECTION[match.group(1).lower()] for form in (GOAL_BEFORE, GOAL_AFTER)
            for match in re.finditer(form.format(label=re.escape(label)), sentence)]


def metric_and_direction(text: str, name: str) -> tuple[Field, Field]:
    """The agreement rule: exactly one grep label is bound to a goal word, in sentences that agree on the direction,
    and no bound sentence contests it (a negation, `without`, `while`, `instead`, `rather than`, a question, or
    another grep label named in the same sentence).
    A sentence that names a label with a goal word that does not bind it is ignored."""
    labels = grep_labels(text)
    candidates = [f"{label} ({name}:{line})" for label, line in labels]
    if not labels:
        why = f"{name} has no grep command with a quoted pattern, so there is no metric label to check"
        return unresolved(why), unresolved(why)
    support: dict[str, list[tuple[str, Sentence]]] = {}
    contested: list[tuple[str, Sentence]] = []
    for s in sentences(text):
        for label, _ in labels:
            directions = bound_directions(label, s.text)
            if not directions:
                continue
            others = [o for o, _ in labels if o != label and _has_label(o, s.text)]
            if CONTESTING.search(s.text) or others:
                contested.append((label, s))
            else:
                support.setdefault(label, []).extend((d, s) for d in directions)
    if contested:
        said = "; ".join(f"{name}:{s.line} (\"{s.text}\")" for _, s in contested)
        why = (f"a sentence that binds a goal word to {', '.join(dict.fromkeys(l for l, _ in contested))} also holds "
               f"a negation, a contrast, a question or another grep label, so it does not state the goal plainly: "
               f"{said}")
        return unresolved(why, candidates), unresolved(why, candidates)
    if not support:
        why = (f"no grep label of {name} is bound to a goal word (\"lowest <label>\", \"minimise the <label>\", "
               "\"<label>: lower is better\" and the like); choose the metric and its direction")
        return unresolved(why, candidates), unresolved(why, candidates)
    if len(support) > 1:
        why = f"several grep labels are bound to goal words ({', '.join(support)}); choose the metric"
        return unresolved(why, candidates), unresolved(why, candidates)
    [(label, uses)] = support.items()
    directions = sorted({d for d, _ in uses})
    if len(directions) > 1:
        said = "; ".join(f"{name}:{s.line} says {d}" for d, s in uses)
        why = f"the goal sentences for {label} disagree on the direction ({said})"
        return unresolved(why, candidates), unresolved(why, candidates)
    first = uses[0][1]
    source = f"{name}:{first.line}"
    why = f"the grep label {label} is the only one bound to a goal word: \"{first.text}\""
    return field(label, "read", source, why), field(directions[0], "read", source, why)


# --- The run command ------------------------------------------------------------------------------------------------

def _clean_command(command: str) -> str:
    command = SOURCE_PREFIX.sub("", command.strip())
    command = REDIRECT.sub(" ", command)
    command = STDERR_TO_STDOUT.sub(" ", command)
    return " ".join(command.split())


def _to_log(text: str) -> re.Match | None:
    """The first redirection or pipe into `tee` that sends output to a `.log` file, or None."""
    matches = [m for m in (REDIRECT.search(text), TEE_LOG.search(text)) if m is not None]
    return min(matches, key=lambda m: m.start()) if matches else None


def _after_log(span: str) -> str | None:
    """Why the text after the `.log` target is not a plain redirection, or None. Only `2>&1` may follow it."""
    match = _to_log(span)
    after = span[match.end():].strip() if match else ""
    if after in ("", "2>&1"):
        return None
    return f"`{after}` follows the .log target, and only `2>&1` may"


def run_commands(text: str) -> list[tuple[str, int, str | None]]:
    """Every command whose output goes to a `.log` file (by a redirection or a pipe into `tee`), without a leading
    `source … &&` and the redirection (a pipe into `tee` stays, so the command is unresolved), with
    its line and why it cannot be taken as written (None when it can), in order and without repeats.

    A command is taken from an inline backtick span (every span of the line that redirects), from a line of a fenced
    block, or from a list item `<label>: <command>`. In running prose we cannot tell where the command ends; a fenced
    line continued with a backslash is only part of the command; and only `2>&1` may follow the `.log` target."""
    found: dict[str, tuple[int, str | None]] = {}
    lines = text.splitlines()
    chain: list[str] = []           # the fenced lines before this one that end with a backslash
    for number, (raw, fenced) in enumerate(zip(lines, _fenced(lines)), 1):
        continued = fenced and bool(chain)
        chain = chain + [raw.strip()] if fenced and raw.rstrip().endswith("\\") else []
        if _to_log(raw) is None:
            continue
        entries: list[tuple[str, str | None]] = []
        spans = [span for span in TICKS.findall(raw) if _to_log(span) is not None]
        item = LIST_ITEM.match(raw)
        if spans:
            entries = [(span, _after_log(span)) for span in spans]
        elif item is not None and LINE_LABEL.match(raw[item.end():]) is not None:
            span = LINE_LABEL.sub("", raw[item.end():], count=1)
            entries = [(span, _after_log(span))]
        elif fenced and (continued or raw.rstrip().endswith("\\")):
            whole = " ".join(chain if raw.rstrip().endswith("\\") else [*chain_before(lines, number), raw.strip()])
            entries = [(whole, "the command is continued over several lines with `\\`, so this line is only part of it")]
        elif fenced:
            entries = [(raw, _after_log(raw))]
        else:
            entries = [(raw, "it stands in running prose, where we cannot tell where the command starts and ends; "
                             "write the command in backticks")]
        for span, problem in entries:
            command = _clean_command(span)
            if command and command not in found:
                found[command] = (number, problem)
    return [(command, line, problem) for command, (line, problem) in found.items()]


def chain_before(lines: list[str], number: int) -> list[str]:
    """The lines ending with a backslash right before line `number` (1-based), in order."""
    before: list[str] = []
    i = number - 2
    while i >= 0 and lines[i].rstrip().endswith("\\"):
        before.insert(0, lines[i].strip())
        i -= 1
    return before


def _operator(command: str) -> str | None:
    for token, shown in OPERATORS:
        if token in command:
            return shown
    if command.rstrip().endswith("&"):
        return "&"
    return None


def command_problem(command: str) -> str | None:
    """Why an argument list cannot reproduce `command` as a shell would run it, or None."""
    operator = _operator(command)
    if operator is not None:
        return f"it holds the shell operator `{operator}`"
    try:
        args = shlex.split(command)
    except ValueError as err:
        return f"it does not split into arguments ({err})"
    if not args:
        return "it is empty"
    if "=" in args[0]:
        return f"it starts with the variable assignment `{args[0]}`"
    for arg in args:
        bad = next((c for c in "#$~*?()" if c in arg), None)
        if bad is not None:
            return f"its argument `{arg}` holds `{bad}`, which a shell would expand or treat as a comment"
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


RUNNABLE = ("python", "python3", "bash", "sh")    # and `uv run`: the starts the adapter knows how to run


def _start_problem(command: str) -> str | None:
    args = shlex.split(command)
    if args[:2] == ["uv", "run"]:
        # The adapter runs the image's Python in place of `uv run`, so only Python itself or a .py file may follow.
        # A word starting with "-" is an option to uv run, which adapter_command refuses.
        if len(args) == 2:
            return "nothing follows `uv run`, so there is no program to run"
        after = args[2]
        if after in ("python", "python3") or after.endswith(".py") or after.startswith("-"):
            return None
        return (f"`uv run` is followed by `{after}`, and the adapter runs only `uv run python`, `uv run python3` or "
                "`uv run <file>.py` (it calls the image's Python in place of uv run, so another program would not "
                "be on its path)")
    if args[0] in RUNNABLE:
        return None
    return (f"it starts with `{args[0]}`, and the adapter does not know how to run that (it runs commands that start "
            "with python, python3, uv run, bash or sh)")


def hand_command_problem(command: str) -> str | None:
    """Why the evaluator cannot run a run command set by hand in experiment.yaml, by the reader's own rules, or None."""
    problem = command_problem(command) or _start_problem(command)
    if problem is None and adapter_command(command, project=True) is None:
        problem = "it passes options to uv run"
    return problem


def run_command(text: str, name: str) -> Field:
    found = run_commands(text)
    candidates = [f"{command} ({name}:{line})" for command, line, _ in found]
    if not found:
        return unresolved(f"{name} names no command whose output goes to a .log file")
    if len(found) > 1:
        return unresolved(f"{name} names several run commands whose output goes to a .log file; choose one", candidates)
    [(command, line, problem)] = found
    problem = problem or command_problem(command) or _start_problem(command)
    if problem is None and adapter_command(command, project=True) is None:
        problem = "it passes options to uv run"
    if problem is not None:
        return unresolved(f"the run command `{command}` at {name}:{line} cannot be run as an argument list, which is "
                          f"how the evaluator runs it without a shell: {problem}", candidates)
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


def editable_paths(text: str) -> tuple[list[tuple[str, int]], list[tuple[list[str], int]]]:
    """Paths in backticks that a sentence calls the file you modify or the only file you edit, and the sentences
    that do so with several paths, which we cannot split.

    A sentence with the phrase and exactly one path gives that path; repeats count once, and several such sentences
    give several editable files. A sentence with a negation, a contrast or a question names nothing (`prepare.py`
    is not the file you modify). A sentence with the phrase and several paths gives none: it is set aside, and the
    caller ignores it when a single-path sentence names one of its paths, and is unresolved otherwise."""
    found: dict[str, int] = {}
    mixed: list[tuple[list[str], int]] = []
    for s in sentences(text, keep_ticks=True):
        if EDITABLE_PHRASE.search(s.text) and not CONTESTING.search(s.text):
            spans = list(dict.fromkeys(posixpath.normpath(span) for span in TICKS.findall(s.text)
                                       if PATH_LIKE.fullmatch(span) and ("." in span or "/" in span)))
            if len(spans) == 1:
                found.setdefault(spans[0], s.line)
            elif spans:
                mixed.append((spans, s.line))
    return list(found.items()), [(spans, line) for spans, line in mixed if not any(sp in found for sp in spans)]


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
            if program is None or posixpath.normpath(program) in run_files or command_problem(command) is not None:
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
    paths, mixed = editable_paths(text)
    folders = list(dict.fromkeys([program.parent, root]))
    task_dir = folders[0]
    if mixed:
        spans, line = mixed[0]
        editable = unresolved(f"{name}:{line} calls several paths at once the file you modify, so we cannot tell which "
                              "one is editable", list(dict.fromkeys([*spans, *(p for p, _ in paths)])))
    elif not paths:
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
    run_files = {posixpath.normpath(f) for f in (_program_file(cmd) for cmd, _, _ in run_commands(text)) if f}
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
