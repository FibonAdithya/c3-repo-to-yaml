# Agent guide

Read this first, then follow the links. This file is a router: it says which document is authoritative, what must not
be broken, and what needs a human. It restates as little as possible, because a second copy of a fact is a copy that
goes stale.

This file and `docs/agents/` are written for coding agents. `README.md` and `docs/how-it-works.html` are written for
people, and the README is also the reference for everything this file does not repeat.

## What this project is

`c3-scaffold` is a Python command-line tool that reads an autoresearch repo (OpenEvolve, Karpathy-style or CORAL) and
writes a c3 swarm folder for it: `swarm.yaml`, `evaluator.yaml`, an evaluator adapter that runs the repo's own scoring
code, a starter for the agents and a report. A person then checks the folder and starts a paid c3 run from it. Success
therefore means that every value the tool writes is right, or is marked `unresolved` with the reason. A wrong metric
marked `read` is the worst outcome, and an unresolved one is an acceptable outcome.

The readers are rules by design, and the tool calls no LLM, because the question behind the project is how far rules
alone get. The tool does not start runs, push images or store keys.

## Source of truth, in order

When two documents disagree, the one higher in this list wins.

1. **The code** in `src/c3_scaffold/`. If a document describes behaviour the code does not have, the document is
   wrong.
2. **`README.md`**: what the tool does, how each of its seven steps works, the commands and their exit codes, what we
   assume about c3, what is tested, and what is open.
3. **`docs/agents/scaffold-a-repo.md`**: the procedure for an agent that runs the tool on a repo for a user.
4. **`tests/fixtures/repos/SOURCES.md`** and **`coverage/repos.txt`**: where each fixture and each coverage repo
   comes from, with its pinned commit.
5. **`docs/how-it-works.html`**: *a snapshot*. It shows the steps with example output from 2026-12-18 and is not
   updated by any command (invariant 8).
6. **`docs/ai/`**: *not authoritative*. Design specs and plans written by agents during development, kept for the
   reasoning behind decisions. They are not updated as the code changes. See `docs/ai/README.md`. Agents writing a
   new design spec put it in `docs/ai/specs/`; implementation plans go in `docs/ai/plans/`; nowhere else.

## Invariants

These are silent until violated. Most of them are not caught by the default test group, and each is easy to break
while believing you are making progress.

1. **Never pass 0, 1, -1 or your own process group to `os.kill` or `os.killpg`, and never mutate code so that it
   does.** The adapters kill a child's process group when an evaluation times out, and a wrong id there signals every
   process the user owns. `src/c3_scaffold/adapters/common.py::kill_group` refuses those ids. The tests that send
   real signals carry the `signals` marker and run only inside a private PID namespace, with the command under
   "What done means" below. Outside a namespace `tests/conftest.py` replaces both calls with a recorder. Do not
   weaken the guard or the recorder to make a test pass, and do not check a test by removing the guard.
2. **Scaffolding, `compile` and `coverage` never import or run code from the analysed repo.** They parse Python with
   `ast`, load YAML with `yaml.safe_load` and read everything else as text. Only `check` runs repo code, and only
   inside `docker run` with no network and a read-only file system (`src/c3_scaffold/check.py::docker_run`). A reader
   rule that imports an evaluator to find its metric breaks this while looking like an improvement.
3. **A status says how a value was obtained, and `read` means that the repo states it at the cited line.** A rule
   that cannot be sure writes `unresolved` with the reason. Loosening a rule so that more fields come out `read`
   raises the coverage numbers and can put a wrong metric into a paid run, and no test fails. After any change to a
   reader rule, run the coverage command again (`README.md#coverage-over-real-repos`) and compare every value that
   changed with the text it came from, as `coverage/hand-check.md` does.
4. **The files in `src/c3_scaffold/adapters/` run inside the task's image, where this package and PyYAML are
   absent.** They use the standard library only, target Python 3.12, load `common.py` by its path, and write only
   under `tempfile.gettempdir()`, because the root file system of a c3 job can be read-only. The default tests run
   them in this environment, where an extra import works. Only the Docker tests run them in an image.
5. **The tool never starts a run, pushes an image or stores a key.** It calls `c3 swarm start` only with `--dry-run`
   and prints the other commands in `REPORT.md`. Code that runs one of them for convenience spends the user's money
   without their decision.
6. **`experiment.yaml` is the only input of `compile`.** Every other file of a swarm folder must come out the same
   from it, because the first step of `check` compares them, and the analysed repo may be gone by then. A writer
   change that needs the repo at compile time, or writes a file that depends on anything else, breaks existing
   folders (`src/c3_scaffold/writer.py::compile_folder`).
7. **The fixtures are unchanged copies of other people's files.** `tests/fixtures/c3-example/` is a copy of
   `c3 swarm example`, `src/c3_scaffold/recent.py` is a byte copy of c3's `recent.py`, and `tests/fixtures/repos/`
   holds files of public repos at the commits in `tests/fixtures/repos/SOURCES.md`. The tests cite their line numbers
   and compare the compiler's output with c3's example. Do not edit or reformat a fixture to make a test pass. When
   c3's example changes, replace the whole copy from `c3 swarm example` and change the compiler.
8. **`docs/how-it-works.html` holds a JavaScript copy of `src/c3_scaffold/blocks.py::conflicts` and of the document
   list of `src/c3_scaffold/compiler.py::compile_loop`, and fixed example output.** Nothing connects the page to the
   code. After a change to the blocks, the compiler or what a command prints, the page is wrong until someone edits
   it. If you do not update it, say in your report that it is out of date.

## What "done" means

Run from the repo root, after `uv sync`:

    uv run pytest -q
    unshare --user --map-root-user --pid --fork --kill-child --mount-proc uv run pytest -m signals -q

Both must pass. The first is the default group and needs no network, no Docker and no c3 login. The second sends real
signals, so run it exactly as written (invariant 1).

A change to the blocks, the compiler, the writer, `check` or an adapter also needs the group that talks to c3 and
Docker:

    uv run pytest -m c3 -q -rP

It needs a c3 login (`c3 whoami`) and a running Docker daemon. It calls `c3 swarm start` only with `--dry-run`, builds
three small images, and took about a minute and a half on 2026-12-18 with the images already built.

A change to a reader rule also needs the coverage step of invariant 3.

There is no CI and no Makefile, so these commands are the gate. If you could not run a group, name it in your
report and do not call the change tested. `README.md#what-is-tested` has the last measured results.

## What requires a human

Do not decide these yourself. Raise them and stop.

- Starting a run, pushing an image or storing a key: `c3 swarm start` without `--dry-run`, `docker push`,
  `c3 secret set`. They spend money or publish something.
- Settling `problem.metric` or `problem.direction` in a user's `experiment.yaml` from your own reading. Show the user
  the sentence you rely on and let them confirm it (`docs/agents/scaffold-a-repo.md#settle-what-is-unresolved`).
- The open decisions in `README.md#known-gaps-and-open-work`: loosening the Karpathy metric rule, teaching the CORAL
  reader more setup lines, and making the "score noisy" verdict stricter.
- Changing what a status or a verdict means, the tolerance of the score comparison, or which steps `check` runs.
- Anything that weakens how the adapter confines a submission: the overlay of the editable paths, the result pipe and
  the kill on a timeout (`src/c3_scaffold/adapters/common.py::overlay`).
- Making the repo public, adding a licence, or copying fixture files somewhere else. The licences of the fixtures are
  not settled (`README.md#licence`).
- Changing a pinned commit in `coverage/repos.txt` or `tests/fixtures/repos/SOURCES.md`, because the coverage numbers
  and the line numbers in the tests are tied to those commits.
- Adding a runtime dependency or an LLM call.

To report a bug in this project, file an issue on its GitHub repo:

    gh issue create --title "..." --body "..."

Say what you ran, what it printed and what you expected.

## Where to look

| Task | Start here |
|---|---|
| Learn what the tool does and how each step works | `README.md#how-it-works` |
| Run the tool on a repo for a user | `docs/agents/scaffold-a-repo.md` |
| Commands and exit codes | `README.md#commands` |
| Find a task in a repo (detection) | `src/c3_scaffold/readers/__init__.py::detect`, `tests/test_detect.py` |
| Change a reader rule | `src/c3_scaffold/readers/`, with one test file per reader: `tests/test_read_openevolve.py`, `tests/test_read_karpathy.py`, `tests/test_read_coral.py` |
| The Karpathy metric rule | `src/c3_scaffold/readers/karpathy.py::metric_and_direction` |
| Fields, statuses and what `experiment.yaml` may hold | `src/c3_scaffold/model.py::load` |
| Loop blocks and the rules between them | `src/c3_scaffold/blocks.py::conflicts`, `README.md#3-describe-the-loop-as-blocks` |
| What the compiler writes for a block value | `src/c3_scaffold/compiler.py::compile_loop`, `README.md#4-compile-the-blocks-to-c3s-documents`, `tests/test_compiler.py`, `tests/test_compiler_c3.py` |
| What a swarm folder holds and which repo files it may copy | `src/c3_scaffold/writer.py::write_folder`, `src/c3_scaffold/collect.py::collect` |
| What differs per framework, and adding a framework | `src/c3_scaffold/frameworks/__init__.py::Framework`, `README.md#repo-layout` |
| The evaluator adapters | `src/c3_scaffold/adapters/`, `README.md#6-score-a-submission`, `tests/test_adapters.py` |
| The `check` command | `src/c3_scaffold/check.py::check`, `README.md#7-check-the-folder-before-a-run`, `tests/test_check.py` |
| What we assume about c3, and what is unconfirmed | `README.md#what-we-assume-about-c3`, `README.md#questions-for-the-c3-team` |
| Known defects and open decisions | `README.md#known-gaps-and-open-work` |
| Where a fixture or a coverage repo comes from | `tests/fixtures/repos/SOURCES.md`, `coverage/repos.txt` |
| Why a decision was made (non-authoritative) | `docs/ai/specs/` |
