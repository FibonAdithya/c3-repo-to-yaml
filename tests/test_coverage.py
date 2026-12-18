"""`c3-scaffold coverage`: detect and read over the repos of a list, and the table of statuses.

Every repo here is a small git repo made in `tmp_path` and fetched over a `file://` URL, so no test reaches the network
or a fetch timeout (a timeout would ask the signal recorder of conftest.py to kill a running process).
"""
import json
import subprocess
from pathlib import Path

import pytest

from c3_scaffold import coverage
from c3_scaffold.cli import main
from c3_scaffold.model import ExperimentError

NOWHERE = "file:///nowhere.git"
SOME_COMMIT = "0123456789abcdef0123456789abcdef01234567"

# A Karpathy-style program.md whose metric and direction are read: one grep label, bound to "lowest".
PROGRAM_READ = """# Program

Log each run to results.tsv, then grep the log.

- `train.py` — the file you modify.

Run: `uv run train.py > run.log 2>&1`

Read the result with `grep "^val_bpb:" run.log`.

The goal is simple: get the lowest val_bpb.
"""
# The same without the goal sentence, so metric and direction are unresolved (no bound goal sentence).
PROGRAM_UNBOUND = PROGRAM_READ.replace("The goal is simple: get the lowest val_bpb.\n", "Try things.\n")
EVALUATOR = "def evaluate(program_path):\n    return {'combined_score': 1.0}\n"
CONFIG = "max_iterations: 10\n"


def git(*args: str, cwd: Path) -> str:
    done = subprocess.run(["git", "-c", "user.email=t@example.com", "-c", "user.name=t", *args], cwd=cwd,
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


def make_repo(where: Path, files: dict[str, str]) -> tuple[str, str]:
    """A git repo holding `files`, committed once; its file:// URL and its commit."""
    where.mkdir(parents=True)
    for name, text in files.items():
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(text, encoding="utf-8")
    git("init", "-q", cwd=where)
    git("add", *files, cwd=where)
    git("commit", "-qm", "files", cwd=where)
    return where.as_uri(), git("rev-parse", "HEAD", cwd=where)


def openevolve_task(folder: str, configs=("config.yaml",)) -> dict[str, str]:
    files = {f"{folder}/evaluator.py": EVALUATOR, f"{folder}/initial_program.py": "x = 1\n"}
    files.update({f"{folder}/{c}": CONFIG for c in configs})
    return files


def write_list(tmp_path: Path, lines: list[str]) -> Path:
    listed = tmp_path / "repos.txt"
    listed.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return listed


def row_of(table: str, first_cell: str) -> str:
    [line] = [line for line in table.splitlines() if line.startswith(f"| {first_cell} |")]
    return line


def summary(group: str) -> str:
    """The one data row of a group's summary table: repos listed, failed to fetch, nothing recognised, candidates,
    refused by the reader."""
    lines = group.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| repos listed |"))
    return lines[start + 2]


def section(table: str, heading: str) -> str:
    """The text of the table from `heading` up to the next heading of the same or a higher level."""
    level = heading.split(" ")[0]
    lines = table.splitlines()
    start = lines.index(heading)
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("#") and len(lines[i].split(" ")[0]) <= len(level)), len(lines))
    return "\n".join(lines[start:end])


# --- The list file ---------------------------------------------------------------------------------------------------

def test_list_file_format(tmp_path):
    text = ("# comment line\n\n"
            f"https://github.com/a/b {SOME_COMMIT}   # official openevolve\n"
            "https://github.com/c/d - sub/dir # third-party karpathy\n"
            "   \n"
            "./local - . \n"
            f"https://github.com/e/f {SOME_COMMIT} task#1\n")
    entries = coverage.parse_list(text, "repos.txt")
    assert [(e.repo, e.commit, e.task, e.group, e.line) for e in entries] == [
        ("https://github.com/a/b", SOME_COMMIT, None, "official openevolve", 3),
        ("https://github.com/c/d", "-", "sub/dir", "third-party karpathy", 4),
        ("./local", "-", ".", "", 6),
        ("https://github.com/e/f", SOME_COMMIT, "task#1", "", 7)]


@pytest.mark.parametrize("line,words", [
    ("https://github.com/a/b abc123", "line 1"),                       # not a full commit
    ("https://github.com/a/b", "line 1"),                              # no commit
    (f"./local {SOME_COMMIT}", "local path"),                          # a local path is read in place
    (f"https://github.com/a/b {SOME_COMMIT} task extra", "line 1"),    # too many words
    (f"-x {SOME_COMMIT}", "line 1"),                                   # would be read by git as an option
])
def test_list_file_errors_name_the_line(line, words):
    with pytest.raises(ExperimentError, match=words):
        coverage.parse_list(line + "\n", "repos.txt")


# --- Records and the table -------------------------------------------------------------------------------------------

def test_counts_by_status(tmp_path):
    url_a, commit_a = make_repo(tmp_path / "a", {"program.md": PROGRAM_READ, "train.py": "device = 'cuda'\n"})
    url_b, commit_b = make_repo(tmp_path / "b", {"program.md": PROGRAM_UNBOUND, "train.py": "x = 1\n"})
    listed = write_list(tmp_path, [f"{url_a} {commit_a} . # third-party karpathy",
                                   f"{url_b} {commit_b} . # third-party karpathy"])
    rows = coverage.run(listed, tmp_path / "cache")
    assert [(r["kind"], r["framework"], r["task"]) for r in rows] == [("candidate", "karpathy", ".")] * 2
    assert rows[0]["status"]["problem"]["metric"] == "read" and rows[1]["status"]["problem"]["metric"] == "unresolved"
    assert rows[1]["why"]["problem.metric"].startswith("no grep label of program.md is bound to a goal word")
    assert rows[0]["value"]["problem.metric"] == "val_bpb" and rows[0]["source"]["problem.metric"] == "program.md:11"
    table = coverage.table(rows)
    group = section(table, "## third-party karpathy")
    assert summary(group) == "| 2 | 0 | 0 | 2 | 0 |"
    assert row_of(group, "problem.metric") == "| problem.metric | 1 | 0 | 0 | 1 | 0 |"
    assert row_of(group, "problem.direction") == "| problem.direction | 1 | 0 | 0 | 1 | 0 |"
    assert row_of(group, "problem.run_command") == "| problem.run_command | 2 | 0 | 0 | 0 | 0 |"
    assert row_of(group, "problem.timeout_seconds") == "| problem.timeout_seconds | 0 | 0 | 2 | 0 | 0 |"
    assert row_of(group, "problem.hardware") == "| problem.hardware | 0 | 0 | 1 | 0 | 1 |"    # only a's code says cuda
    assert row_of(group, "loop.agents") == "| loop.agents | 0 | 0 | 2 | 0 | 0 |"
    # The Karpathy breakdown: one with both read, one without a bound goal sentence.
    karpathy = section(table, "### karpathy: metric and direction")
    assert karpathy.splitlines()[-1] == "| 2 | 1 | 0 | 1 | 0 | 0 | 0 | 0 |"


def test_the_table_never_adds_statuses_together():
    rows = [{"kind": "candidate", "line": 1, "repo": "r", "commit": "-", "group": "g", "framework": "coral",
             "task": ".", "config": None, "configs": 1, "why": {}, "value": {}, "source": {},
             "status": {"problem": {"metric": status}}} for status in ("read", "inferred", "inferred", "default",
                                                                    "unresolved", "unresolved", "unresolved")]
    table = coverage.table(rows)
    assert row_of(table, "problem.metric") == "| problem.metric | 1 | 2 | 1 | 3 | 0 |"
    assert "found" not in table.lower()
    header = row_of(table, "field")
    assert header == "| field | read | inferred | default | unresolved | absent |"


def test_unrecognised_repo_stays_in_the_denominator(tmp_path):
    url_a, commit_a = make_repo(tmp_path / "a", {"program.md": PROGRAM_READ, "train.py": "x = 1\n"})
    url_b, commit_b = make_repo(tmp_path / "b", {"README.md": "# nothing to see\n"})
    listed = write_list(tmp_path, [f"{url_a} {commit_a} # third-party karpathy",
                                   f"{url_b} {commit_b} # third-party karpathy"])
    rows = coverage.run(listed, tmp_path / "cache")
    assert [r["kind"] for r in rows] == ["candidate", "unrecognised"]
    assert rows[1]["repo"] == url_b and rows[1]["commit"] == commit_b
    group = section(coverage.table(rows), "## third-party karpathy")
    assert summary(group) == "| 2 | 0 | 1 | 1 | 0 |"


def test_failed_clone_is_a_row_not_a_crash(tmp_path):
    url_a, commit_a = make_repo(tmp_path / "a", {"program.md": PROGRAM_READ, "train.py": "x = 1\n"})
    listed = write_list(tmp_path, [f"{url_a} {commit_a} # third-party karpathy",
                                   f"{NOWHERE} {SOME_COMMIT} # third-party karpathy"])
    rows = coverage.run(listed, tmp_path / "cache")
    assert [r["kind"] for r in rows] == ["candidate", "fetch_failed"]
    assert "does not appear to be a git repository" in rows[1]["error"]
    group = section(coverage.table(rows), "## third-party karpathy")
    assert summary(group) == "| 2 | 1 | 0 | 1 | 0 |"
    assert not (tmp_path / "cache" / coverage.cache_name(NOWHERE, SOME_COMMIT)).exists()


def test_a_url_without_a_commit_is_a_failed_fetch_and_is_not_fetched(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(coverage, "run_command", lambda *a, **k: calls.append(a))
    listed = write_list(tmp_path, ["https://github.com/gone/repo - # third-party karpathy"])
    rows = coverage.run(listed, tmp_path / "cache")
    assert [r["kind"] for r in rows] == ["fetch_failed"] and calls == []
    assert "no commit is pinned" in rows[0]["error"]


def test_several_tasks_in_one_repo_are_each_counted(tmp_path):
    url, commit = make_repo(tmp_path / "a", {**openevolve_task("examples/one"), **openevolve_task("examples/two")})
    rows = coverage.run(write_list(tmp_path, [f"{url} {commit} # official openevolve"]), tmp_path / "cache")
    assert [(r["kind"], r["framework"], r["task"]) for r in rows] == [
        ("candidate", "openevolve", "examples/one"), ("candidate", "openevolve", "examples/two")]
    group = section(coverage.table(rows), "## official openevolve")
    assert summary(group) == "| 1 | 0 | 0 | 2 | 0 |"


def test_a_task_counts_only_the_candidates_in_that_folder(tmp_path):
    url, commit = make_repo(tmp_path / "a", {**openevolve_task("examples/one"), **openevolve_task("examples/two")})
    rows = coverage.run(write_list(tmp_path, [f"{url} {commit} examples/two # third-party openevolve"]),
                        tmp_path / "cache")
    assert [(r["kind"], r["task"]) for r in rows] == [("candidate", "examples/two")]


def test_a_task_with_no_candidate_is_unrecognised_and_names_what_was_found(tmp_path):
    url, commit = make_repo(tmp_path / "a", openevolve_task("examples/one"))
    rows = coverage.run(write_list(tmp_path, [f"{url} {commit} examples/other # third-party openevolve"]),
                        tmp_path / "cache")
    assert [r["kind"] for r in rows] == ["unrecognised"]
    assert "examples/other" in rows[0]["detail"] and "examples/one (openevolve)" in rows[0]["detail"]


def test_a_task_with_several_configs_is_read_with_the_first(tmp_path):
    url, commit = make_repo(tmp_path / "a", openevolve_task("t", configs=("b.yaml", "a.yaml", "configs/c.yaml")))
    [row] = coverage.run(write_list(tmp_path, [f"{url} {commit}"]), tmp_path / "cache")
    assert (row["kind"], row["configs"], row["config"]) == ("candidate", 3, "a.yaml")
    assert row["status"]["problem"]["metric"] == "read"


def test_a_reader_that_refuses_gives_a_record(tmp_path, monkeypatch):
    url, commit = make_repo(tmp_path / "a", {**openevolve_task("one"), **openevolve_task("two")})
    real_read = coverage.read

    def read(root, c, config):
        if c.task == Path("one"):
            raise ExperimentError("one cannot be read.")
        return real_read(root, c, config)

    monkeypatch.setattr(coverage, "read", read)
    rows = coverage.run(write_list(tmp_path, [f"{url} {commit} # official openevolve"]), tmp_path / "cache")
    assert [(r["kind"], r["task"]) for r in rows] == [("refused", "one"), ("candidate", "two")]
    assert rows[0]["error"] == "one cannot be read." and rows[0]["framework"] == "openevolve"
    group = section(coverage.table(rows), "## official openevolve")
    assert summary(group) == "| 1 | 0 | 0 | 2 | 1 |"


def test_the_cache_is_reused(tmp_path, monkeypatch):
    url, commit = make_repo(tmp_path / "a", openevolve_task("t"))
    listed = write_list(tmp_path, [f"{url} {commit}"])
    calls = []
    real = coverage.run_command

    def counting(command, seconds, **kwargs):
        calls.append(command)
        return real(command, seconds, **kwargs)

    monkeypatch.setattr(coverage, "run_command", counting)
    first = coverage.run(listed, tmp_path / "cache")
    assert [c[c.index("-C") + 2] for c in calls] == ["init", "fetch", "checkout"]
    calls.clear()
    second = coverage.run(listed, tmp_path / "cache")
    assert calls == [] and second == first


def test_a_cached_folder_at_another_commit_is_fetched_again(tmp_path, monkeypatch):
    url, commit = make_repo(tmp_path / "a", openevolve_task("t"))
    stale = tmp_path / "cache" / coverage.cache_name(url, commit)
    (stale / ".git").mkdir(parents=True)
    (stale / ".git" / "HEAD").write_text(SOME_COMMIT + "\n", encoding="utf-8")
    (stale / "left-over.txt").write_text("x\n", encoding="utf-8")
    [row] = coverage.run(write_list(tmp_path, [f"{url} {commit}"]), tmp_path / "cache")
    assert row["kind"] == "candidate" and not (stale / "left-over.txt").exists()


def test_a_local_path_is_read_in_place(tmp_path):
    repo = tmp_path / "local"
    (repo / "t").mkdir(parents=True)
    for name, text in openevolve_task("t").items():
        (repo / name).write_text(text, encoding="utf-8")
    [row] = coverage.run(write_list(tmp_path, ["local - # official openevolve"]), tmp_path / "cache")
    assert (row["kind"], row["repo"], row["task"]) == ("candidate", "local", "t")
    assert not (tmp_path / "cache").exists()


def test_coverage_never_runs_repo_code(tmp_path):
    marker = tmp_path / "ran"
    plant = f"open({str(marker)!r}, 'w').write('ran')\n"
    files = {**openevolve_task("t"), "program.md": PROGRAM_READ, "train.py": plant, "setup.py": plant,
             "conftest.py": plant}
    files["t/evaluator.py"] = plant + EVALUATOR
    files["t/initial_program.py"] = plant
    url, commit = make_repo(tmp_path / "a", files)
    rows = coverage.run(write_list(tmp_path, [f"{url} {commit}"]), tmp_path / "cache")
    assert sorted(r["framework"] for r in rows) == ["karpathy", "openevolve"]
    assert not marker.exists()


# --- The command -----------------------------------------------------------------------------------------------------

def test_coverage_command_prints_the_table_and_keeps_the_records(tmp_path, capsys):
    url, commit = make_repo(tmp_path / "a", {"program.md": PROGRAM_READ, "train.py": "x = 1\n"})
    listed = write_list(tmp_path, [f"{url} {commit} # third-party karpathy", f"{NOWHERE} {SOME_COMMIT}"])
    records = tmp_path / "records.json"
    assert main(["coverage", str(listed), "--cache", str(tmp_path / "cache"), "--records", str(records)]) == 0
    printed = capsys.readouterr().out
    rows = json.loads(records.read_text(encoding="utf-8"))
    assert printed == coverage.table(rows) and "## third-party karpathy" in printed
    assert main(["coverage", "--from-records", str(records)]) == 0
    assert capsys.readouterr().out == printed


def test_coverage_command_refuses_a_bad_list(tmp_path, capsys):
    listed = write_list(tmp_path, ["https://github.com/a/b abc"])
    assert main(["coverage", str(listed), "--cache", str(tmp_path / "cache")]) == 2
    assert "line 1" in capsys.readouterr().err


def test_default_cache_follows_xdg(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    assert coverage.default_cache() == tmp_path / "c3-scaffold" / "coverage"
    monkeypatch.delenv("XDG_CACHE_HOME")
    assert coverage.default_cache() == Path.home() / ".cache" / "c3-scaffold" / "coverage"


# --- Fix round 1 -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,reason", [
    ("Try things.\n", "no grep label"),
    ('grep "^loss:" run.log\n\nTry things.\n', "no bound goal sentence"),
    ('grep "^loss:" run.log\n\nDo not get the lowest loss.\n', "contested"),
    ('grep "^a:\\|^b:" run.log\n\nGet the lowest a.\n\nGet the highest b.\n', "several labels"),
    ('grep "^loss:" run.log\n\nGet the lowest loss.\n\nGet the highest loss.\n', "conflicting directions"),
])
def test_each_metric_reason_class_matches_the_readers_text(text, reason):
    from c3_scaffold.readers.karpathy import metric_and_direction
    metric, _ = metric_and_direction(text, "program.md")
    assert metric.status == "unresolved"
    assert coverage.metric_reason(metric.why) == reason, metric.why


@pytest.mark.parametrize("content", ['[{"kind": "candidate"}]', "{}", "[1]", '[{"kind": "elsewhere", "line": 1}]',
                                     '[{"kind": "candidate", "line": 1, "repo": "r", "commit": "-", "group": "g", '
                                     '"framework": "karpathy", "task": ".", "status": [], "why": {}}]'])
def test_records_of_the_wrong_shape_are_refused(tmp_path, capsys, content):
    records = tmp_path / "records.json"
    records.write_text(content, encoding="utf-8")
    assert main(["coverage", "--from-records", str(records)]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and len(captured.err.strip().splitlines()) == 1 and "records.json" in captured.err
