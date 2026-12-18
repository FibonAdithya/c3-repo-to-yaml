"""The command line. Exit codes: 0 every field is settled, 3 written but not ready, 2 nothing written.
`check` exits 0 for every "ready..." verdict, 1 for "not ready" and 2 when the folder is not a swarm folder.
`coverage` exits 0 when it prints the table and 2 when it cannot read the list or the records.

`c3-scaffold <repo> [options]` scaffolds a repo; `c3-scaffold <command> ...` runs one of COMMANDS. To add a command,
write its function and add one entry to COMMANDS.
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable

from c3_scaffold import coverage, report
from c3_scaffold.check import check, format_steps
from c3_scaffold.blocks import is_count
from c3_scaffold.model import Experiment, ExperimentError, Field
from c3_scaffold.readers import Candidate, detect, git_commit, read
from c3_scaffold.writer import compile_folder, write_folder

PROG = "c3-scaffold"
CLONE_SECONDS = 600


# --- Choosing the task ----------------------------------------------------------------------------------------------

def _is_url(text: str) -> bool:
    return "://" in text or text.startswith("git@")


def _clone(url: str, into: Path) -> Path:
    """`git clone --depth 1` into a folder named after the repo, with no prompt for a password."""
    name = re.sub(r"[^A-Za-z0-9._-]", "-", re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git"))
    target = into / (name if name.strip(".") else "repo")
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    try:
        done = subprocess.run(["git", "clone", "--depth", "1", "--quiet", "--", url, str(target)], env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=CLONE_SECONDS)
    except FileNotFoundError:
        raise ExperimentError("git is not installed, so a URL cannot be cloned.") from None
    except subprocess.TimeoutExpired:
        raise ExperimentError(f"git clone {url} took longer than {CLONE_SECONDS} s.") from None
    if done.returncode != 0:
        raise ExperimentError(f"git clone {url} failed: {' '.join(done.stderr.split()) or f'exit {done.returncode}'}")
    return target


def _describe(c: Candidate) -> str:
    return f"{c.task.as_posix()} ({c.framework})"


def _choose(root: Path, task: str | None, shown: str) -> Candidate:
    found = detect(root)
    if not found:
        raise ExperimentError(f"{shown}: not recognised as a Karpathy-style, OpenEvolve or CORAL task.")
    if task is not None:
        matching = [c for c in found if c.task == Path(os.path.normpath(task))]
        if not matching:
            raise ExperimentError(f"--task {task} is not a task in {shown}; the tasks are: "
                                  f"{', '.join(_describe(c) for c in found)}.")
        found = matching
    if len(found) > 1:
        raise ExperimentError(f"{shown} has several tasks; choose one with --task: "
                              f"{', '.join(_describe(c) for c in found)}.")
    return found[0]


def _config(c: Candidate, config: str | None) -> Path | None:
    if config is None:
        return None
    chosen = Path(os.path.normpath(config))
    if chosen not in c.configs and chosen not in c.broken:      # a broken one is read, so that its error is shown
        listed = ", ".join(p.as_posix() for p in c.configs) or "none"
        raise ExperimentError(f"--config {config} is not a config of {c.task.as_posix()}; its configs are: {listed}.")
    return chosen


# --- Overrides ------------------------------------------------------------------------------------------------------

def _count(flag: str, text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if not is_count(value):
        raise ExperimentError(f"{flag} must be an integer of at least 1, not {text!r}.")
    return value


def _amount(flag: str, text: str) -> int | float:
    try:
        value = float(text)
    except ValueError:
        value = math.nan
    if not (math.isfinite(value) and value > 0):
        raise ExperimentError(f"{flag} must be a number more than 0, not {text!r}.")
    return int(value) if value.is_integer() else value


def _override(e: Experiment, args: argparse.Namespace) -> None:
    """Values given on the command line replace what was read; each has status `read` and its flag as source."""
    def put(section: dict, key: str, value, flag: str) -> None:
        section[key] = Field(value, "read", flag)

    if args.model is not None:
        put(e.settings, "model", args.model, "--model")
    if args.usd is not None:
        put(e.settings, "usd", _amount("--usd", args.usd), "--usd")
    if args.minutes is not None:
        put(e.settings, "minutes", _count("--minutes", args.minutes), "--minutes")
    if args.agents is not None:
        put(e.loop, "agents", _count("--agents", args.agents), "--agents")
    if args.hardware is not None:
        put(e.problem, "hardware", args.hardware, "--hardware")
    if args.image is not None:
        put(e.problem, "image", args.image, "--image")
    if args.image_repo is not None:
        e.source["image_repo"] = args.image_repo.rstrip("/")


# --- Commands -------------------------------------------------------------------------------------------------------

def _finish(e: Experiment, out: Path) -> int:
    print((out / "REPORT.md").read_text(encoding="utf-8"), end="")
    return 3 if report.not_ready(e, out) else 0


def _scaffold_from(root: Path, args: argparse.Namespace, url: str | None) -> int:
    c = _choose(root, args.task, url or args.repo)
    e = read(root, c, _config(c, args.config))
    if url is not None:
        e.source["repo"], e.source["commit"] = url, git_commit(root)
    _override(e, args)
    out = Path(args.output if args.output is not None else f"{e.name}-swarm").absolute()
    write_folder(e, root, out, force=args.force)
    return _finish(e, out)


def scaffold(args: argparse.Namespace) -> int:
    if _is_url(args.repo):
        scratch = tempfile.mkdtemp(prefix="c3-scaffold-clone-")
        try:
            return _scaffold_from(_clone(args.repo, Path(scratch)), args, args.repo)
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
    root = Path(args.repo)
    if not root.is_dir():
        raise ExperimentError(f"{args.repo} is not a folder or a git URL.")
    return _scaffold_from(root, args, None)


def compile_command(args: argparse.Namespace) -> int:
    out = Path(args.folder).absolute()
    return _finish(compile_folder(out), out)


def check_command(args: argparse.Namespace) -> int:
    verdict, steps = check(Path(args.folder), local=args.local)
    print(format_steps(steps, verdict))
    return 0 if verdict.startswith("ready") else 1


def coverage_command(args: argparse.Namespace) -> int:
    if (args.list is None) == (args.from_records is None):
        raise ExperimentError("coverage takes either a list file or --from-records, and not both.")
    if args.from_records is not None:
        try:
            rows = json.loads(Path(args.from_records).read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as err:
            raise ExperimentError(f"{args.from_records} is not a JSON file of records: {err}") from None
        rows = coverage.check_records(rows, args.from_records)
    else:
        rows = coverage.run(Path(args.list), Path(args.cache) if args.cache else coverage.default_cache())
        if args.records is not None:
            Path(args.records).write_text(coverage.records_json(rows), encoding="utf-8")
    print(coverage.table(rows), end="")
    return 0


def _coverage_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("list", nargs="?", help="a file with one `<url or path> <commit> [task] [# group]` per line")
    p.add_argument("--cache", help="the folder that keeps fetched repos (default: $XDG_CACHE_HOME/c3-scaffold/coverage, "
                                   "else ~/.cache/c3-scaffold/coverage)")
    p.add_argument("--records", help="also write every record as JSON to this file")
    p.add_argument("--from-records", help="print the table from a JSON file written by --records, without fetching")


def _check_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("folder", help="a folder written by c3-scaffold")
    p.add_argument("--local", action="store_true",
                   help="use the image built on this machine instead of looking for it in its registry")


# name -> (help, function, adds the command's arguments to its parser)
COMMANDS: dict[str, tuple[str, Callable[[argparse.Namespace], int], Callable[[argparse.ArgumentParser], None]]] = {
    "compile": ("regenerate a swarm folder from its edited experiment.yaml", compile_command,
                lambda p: p.add_argument("folder", help="a folder written by c3-scaffold")),
    "check": ("decide whether a swarm folder is ready: c3's dry run, the hardware, the image, and the starter's score "
              "under the generated evaluator against the repo's own (runs repo code, in Docker only)",
              check_command, _check_arguments),
    "coverage": ("run detect and read over the repos of a list, and print how many fields each status has (never "
                 "runs repo code)", coverage_command, _coverage_arguments),
}


def _scaffold_parser() -> argparse.ArgumentParser:
    commands = "; ".join(f"`{PROG} {name} ...` to {text}" for name, (text, _, _) in COMMANDS.items())
    p = argparse.ArgumentParser(prog=PROG, description="Read an autoresearch repo and write a c3 swarm folder.",
                                epilog=f"Other commands: {commands}.")
    p.add_argument("repo", help="a local folder or a git URL (cloned at depth 1)")
    p.add_argument("-o", "--output", help="the folder to write (default: <name>-swarm in the current folder)")
    p.add_argument("--task", help="the task folder, relative to the repo, when the repo has several")
    p.add_argument("--config", help="the config file, relative to the task folder, when the task has several")
    p.add_argument("--model", help="the agents' model, as OpenRouter names it")
    p.add_argument("--usd", help="the run's spending cap in US dollars")
    p.add_argument("--minutes", help="the run's time limit in minutes")
    p.add_argument("--hardware", help="the machine the evaluator runs on, for example l40")
    p.add_argument("--image", help="the evaluator's image, used as given")
    p.add_argument("--image-repo", help="the registry and namespace under which the built image is named")
    p.add_argument("--agents", help="the number of agents")
    p.add_argument("--force", action="store_true", help="replace the output folder if it already exists")
    p.set_defaults(run=scaffold)
    return p


def _commands_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog=PROG)
    sub = p.add_subparsers(required=True)
    for name, (text, run, arguments) in COMMANDS.items():
        command = sub.add_parser(name, help=text, description=text)
        arguments(command)
        command.set_defaults(run=run)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = _commands_parser() if argv and argv[0] in COMMANDS else _scaffold_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:          # --help, or a usage error that argparse has already printed
        return stop.code if isinstance(stop.code, int) else 0
    try:
        return args.run(args)
    except ExperimentError as err:
        print(f"{PROG}: {' '.join(str(err).split())}", file=sys.stderr)
        return 2
    except OSError as err:              # a folder that cannot be read or written: the user's paths, not our code
        print(f"{PROG}: {' '.join(str(err).split())}", file=sys.stderr)
        return 2
