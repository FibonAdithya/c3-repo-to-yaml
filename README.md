# c3-scaffold

`c3-scaffold` reads an autoresearch repo (OpenEvolve, Karpathy-style or CORAL) and writes a c3 swarm folder for it. It
uses rules only and calls no LLM, because the question behind it is how far rules alone get. Every value it writes
says where it came from, and a value that the rules cannot settle is marked `unresolved` with the reason, because a
wrong metric or direction would make a paid run optimise the wrong thing.

We describe every framework as a row of values for the same loop blocks (how many agents and groups, where an attempt
starts from, what is kept, what the agents see, what happens after a score, how groups exchange work, when to stop).
One compiler turns a row into c3's YAML, so a new framework is mostly a new row, and loops that no framework ships can
be written by changing a block in `experiment.yaml`.

The design, with the reasons for each choice, is in `docs/ai/specs/2026-12-17-c3-scaffold-design.md`.

## Install

We use Python 3.12 and `uv`; PyYAML is the only runtime dependency.

```
uv sync
uv run c3-scaffold --help
```

`check` also needs Docker and a c3 login (`c3 whoami`).

## Commands

| Command | What it does | Runs repo code | Exit codes |
|---|---|---|---|
| `c3-scaffold <repo> [-o DIR]` | detect the framework, read the repo, write the swarm folder and print `REPORT.md`. `<repo>` is a folder or a git URL, which we clone at depth 1. `--task` and `--config` choose among several tasks or configs; `--model`, `--usd`, `--minutes`, `--hardware`, `--image`, `--image-repo` and `--agents` override what was read | no | 0 every field is settled, 3 written but not ready, 2 nothing written |
| `c3-scaffold compile <folder>` | write the swarm files again from an edited `experiment.yaml` | no | 0, 3 or 2, as above |
| `c3-scaffold check <folder> [--local]` | decide whether the folder is ready: no unresolved field and every generated file as `experiment.yaml` gives it, c3's dry run, the hardware, the image, and the starter's score under the generated evaluator against the repo's own evaluator | yes, only inside `docker run` | 0 for every "ready" verdict, 1 not ready, 2 not a swarm folder |
| `c3-scaffold coverage <list> [--cache DIR] [--records FILE]` | detect and read every repo of a list and print a table of statuses; `--from-records FILE` prints the table again without fetching | no | 0 table printed, 2 the list or the records cannot be read |

The tool never starts a run, pushes an image or stores a key. It prints those commands for the user, and it calls
`c3 swarm start` only with `--dry-run`.

## Example: OpenEvolve's `circle_packing`

We ran this on 2026-12-18 on OpenEvolve at commit `3bbae63`:

```
uv run c3-scaffold <openevolve checkout> --task examples/circle_packing --config config_phase_1.yaml \
    --image-repo c3-scaffold-test -o circle-packing-swarm
```

It exits 0 and writes:

```
circle-packing-swarm/
  experiment.yaml       problem, loop blocks and settings, each with its status and source
  REPORT.md             what was read, inferred, defaulted, dropped and left out, then the next commands
  swarm.yaml            the Role, AgentSet, Stores, Refs, Rules and Swarm
  evaluator.yaml        the c3 Function
  image/Dockerfile      python:3.12-slim-bookworm with matplotlib and scipy, from requirements.txt
  judge/entry.py        the adapter for OpenEvolve's evaluate(path), with common.py and config.json
  judge/original/       the task folder's files, unchanged (evaluator.py, initial_program.py, the configs, ...)
  starter/              initial_program.py and TASK.md
```

`REPORT.md` starts with the verdict and the fields that were read:

```
Every field is settled, but the folder is not checked yet: run `c3-scaffold check .../circle-packing-swarm` to decide whether it is ready.

# circle-packing

Repo .../oe, commit 3bbae63ca87276e072eef475fbd13a38d9cc3ae0, task `examples/circle_packing`, framework openevolve. ...

## Read from the repo

| field | value | source |
|---|---|---|
| problem.evaluator | evaluator.py | examples/circle_packing/evaluator.py:204 |
| problem.metric | combined_score | examples/circle_packing/evaluator.py:241 |
| problem.timeout_seconds | 60 | examples/circle_packing/config_phase_1.yaml:48 |
```

After `docker build` with the command the report prints, `uv run c3-scaffold check --local circle-packing-swarm`
exits 0 and prints (the `docker` test group printed these lines again on 2026-12-18 at commit `8787c7b`):

```
unresolved fields ok      every field is settled and the generated files are current
c3 dry run        ok      accepted
hardware          skipped no hardware is set, so c3 runs the evaluator on its default machine
image             ok      c3-scaffold-test/circle-packing:391619d17b46 is on this machine; it still has to be pushed
score             ok      match: repo's evaluator 0.36423689449571406, 0.36423689449571406; generated 0.36423689449571406
verdict: ready, image not pushed
```

The repo's own evaluator gave the starter the same score twice, and the generated evaluator gave the same score, so
the adapter reproduces the repo's scoring for this task.

## First run

`REPORT.md` lists the next commands for its folder. For a first run the order is:

1. `c3-scaffold <repo> -o <folder> --image-repo <registry/namespace>`, then settle every point under "To settle" in
   `experiment.yaml` and run `c3-scaffold compile <folder>`.
2. `docker build -t <image> <folder>/image`, when the folder has an image of its own (the report prints the command).
3. `c3-scaffold check --local <folder>`, which compares the scores with the image on this machine.
4. `docker push <image>`. c3's docs state that a job uses a public image on Docker Hub or `ghcr.io` unless c3 has
   registered a credential for the registry, so we push to a public repository there. We have not tested this for the
   image of a swarm's Function.
5. `c3-scaffold check <folder>`, which also finds the image in its registry. Only a verdict that begins with "ready"
   means the folder can run.
6. `c3 secret set OPENROUTER_API_KEY`, once.
7. `cd <folder> && c3 swarm start swarm.yaml`.

A Karpathy-style task folder is uploaded twice, once as `judge/original/` and once as `starter/`, because the agents
read the other files that `program.md` names. Both copies count towards c3's upload limit of 10 MB and 2,000 files.

## The loop blocks

| Block | Values | Karpathy | OpenEvolve | CORAL |
|---|---|---|---|---|
| `agents` | a number | 1 | `parallel_evaluations`, at least one per island | `agents.count` |
| `groups` | a number | 1 | `num_islands` | `islands.count` |
| `conversation` | `continue`, `fresh` | continue | fresh | continue |
| `start_from` | `last_kept`, `own_code`, `archive_sample` | last_kept | archive_sample | own_code |
| `keep` | `if_better`, `all`, `best_per_niche` | if_better | best_per_niche | all |
| `kept_per` | `run`, `group`, `agent`, or not used | run | group | not used |
| `sees` | any of `scores`, `parent`, `inspirations`, `notes`, `skills` | scores | parent, inspirations | scores, notes, skills |
| `after_score` | any of `reflect`, `pivot`, `tidy` | none | none | all three |
| `exchange` | `none`, `copy_best_to_next`, `move_agents_to_weakest` | none | copy_best_to_next | move_agents_to_weakest |
| `stop_after` | a number of scored attempts, or none | none | `max_iterations` | `run.stop.max_real_attempts` |
| `score_when` | `submit`, `turn_ends` | turn_ends | submit | submit |

The compiler refuses a combination that breaks a dependency between blocks (for example `archive_sample` without
`best_per_niche`) and names the blocks that conflict.

## Coverage over real repos

We ran `uv run c3-scaffold coverage coverage/repos.txt` on 2026-12-18 with the rules of commit `a11a77e`, and again
from the same cache on 2026-12-18 after the final review's fixes (commit `8787c7b`). The second run changed two
records, so the table below is from it, and `coverage/table.md` says which records changed and why. The full tables
are in `coverage/table.md`, the records in `coverage/records.json` and the list with its pinned commits in
`coverage/repos.txt`. A repo that we could not fetch,
or in which nothing was recognised, stays in the count of listed repos.

| group | repos listed | failed to fetch | nothing recognised | candidates |
|---|---:|---:|---:|---:|
| OpenEvolve's own repo | 1 | 0 | 0 | 45 |
| CORAL's own repo | 1 | 0 | 0 | 406 (392 CORAL tasks, 14 OpenEvolve-style) |
| third-party Karpathy-style repos | 40 | 0 | 2 | 38 |
| third-party OpenEvolve repos | 21 | 2 | 9 | 10 |

For the 38 Karpathy-style candidates, the rules read the editable file in 31, the run command in 26, and metric and
direction in 21. In the other 17 the metric is unresolved: in 4 the file has no `grep` command with a quoted pattern,
and in 13 no `grep` label is bound to a goal sentence. For OpenEvolve's own 45 examples we read the evaluator, metric
(44), timeout and prompt, and for CORAL's 392 tasks the grader, direction, timeout and instructions. However,
`problem.dependencies` is unresolved in 371 of the 392 CORAL tasks, because their setup runs commands such as
`uv pip install git+https://...` or `uv sync`, which do not say which packages they install. Those official tasks
therefore come out not ready until the user lists the dependencies in `experiment.yaml`.

These numbers are lower than the rough ones in the spec. For the Karpathy-style repos the reason is that the rules were
tightened after review. For the third-party OpenEvolve repos two repos could not be fetched within 60 seconds, and
in nine the sample's folder holds nothing that `detect` recognises as an OpenEvolve task. The end of
`coverage/table.md` gives the reasons in full.

The samples are easier for the rules than typical repos. The frameworks' own examples are written more uniformly than
users' repos, and we found many of the Karpathy-style repos by searching GitHub for the phrase "the file you modify",
which is the phrase our editable-file rule looks for, so the sample contains more repos that use it than a random
sample would.

**Hand check.** We read the whole `program.md` of each of the 21 candidates whose metric and direction were read, and
compared our reading with the reader's value. All 21 metrics and directions are right, and so are the 18 run commands
and the 18 editable files that were read for them. We therefore found no wrong value and changed no rule. Two of the
21 files are copies of Karpathy's original in repos that now hold a different task, so the file is left over from an
earlier use of the repo; their values are right for the file, but the folder would not be ready.
`coverage/hand-check.md` quotes the line behind each value, says how we read the files, and lists ten unresolved
candidates whose goal a person can read but the rules miss.

## Known gaps

- A Karpathy-style score is printed by the code the agent edits, so an agent could print a false score. The original
  framework works the same way, and the report warns about it.
- On c3, submitted code runs as the same user as the judge and its network is not cut off. Private files are therefore
  not fully hidden, and an evaluator that imports the submitted program lets that program write the result.
- `check` skips the score comparison for a problem that needs a GPU when this machine has none, and says so in the
  verdict ("ready, score not compared").
- OpenEvolve's `cascade_evaluation` defaults to true, and OpenEvolve then scores a program through `evaluate_stage1`
  and the later stages when the evaluator defines them. Our adapter and both runs of `check` call `evaluate()`, so a
  score can differ from OpenEvolve's own. The report names this when the evaluator defines `evaluate_stage1` (found
  with `ast`) and the config does not set `cascade_evaluation: false`.
- c3's docs state that a job uses a public image on Docker Hub or `ghcr.io` unless c3 has registered a credential for
  the registry. We have not tested this for the image of a swarm's Function.
- For CORAL, `check` builds the grader section for both runs from our own reading of `task.yaml`. An error in that
  reading would therefore change both scores, and the comparison would not show it.
- c3's dry run checks names and structure only. It does not check that the hardware exists or that the image can be
  pulled, so `check` has its own steps for these, and nothing checks that the model name exists on OpenRouter.
- We have not tested whether a c3 machine can pull a large CUDA image within its limits.
- ShinkaEvolve, and repos with no recognised framework, are out of scope. A repo with no recognised task gives
  "not recognised" and exit 2.

## Tests

```
uv run pytest -q                                   # the default group: no network, no Docker, no c3, no signals
unshare --user --map-root-user --pid --fork --kill-child --mount-proc uv run pytest -m signals -q
uv run pytest -m c3 -q                             # needs a c3 login; calls `c3 swarm start --dry-run`
uv run pytest -m docker -q -rP                     # needs Docker; builds images and runs `check --local`
```

On 2026-12-18 the `c3` group printed `8 passed, 765 deselected in 234.67s` (MEASURED at commit `8787c7b`, with
Docker's images already built and a coverage run using the machine for part of that time). The five Docker tests
also carry the `c3` marker, so the `c3` group runs them too.

The `signals` group kills process groups, so we run it inside a private PID namespace, where a wrong process id can
reach only the processes of the test. Outside such a namespace `tests/conftest.py` replaces `os.kill` and `os.killpg`
with a recorder that sends nothing.

## Licence

This repo holds c3's example files and files from third-party repos as test fixtures, and their licences are not
settled, so the repo stays private.
