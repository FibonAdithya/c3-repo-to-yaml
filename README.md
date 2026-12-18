# c3-scaffold

`c3-scaffold` reads an autoresearch repo and writes a c3 swarm folder for it: `swarm.yaml`, `evaluator.yaml`, an
evaluator that runs the repo's own scoring code, a starter for the agents and a report. It handles three kinds of
repo: OpenEvolve tasks, Karpathy-style `program.md` repos and CORAL tasks.

It uses rules only and calls no LLM, because the question behind it is how far rules alone get. Every value it writes
says where it came from, and a value that the rules cannot settle is marked `unresolved` with the reason, because a
wrong metric or direction would make a paid run optimise the wrong thing.

We wrote this README for people who know c3 and have not seen this tool. It covers what the tool does, how each step
works, what we assumed about c3, what we would like the c3 team to confirm, and what is still open.
`docs/how-it-works.html` shows the same steps with real output for three repos. Open it in a browser from a clone,
because GitHub shows only its source.

Coding agents start at `AGENTS.md` instead. It says what must not be broken and what needs a person, and
`docs/agents/scaffold-a-repo.md` is the procedure for an agent that runs the tool on a repo for someone.

## Status

- We built this on 2026-12-17 and 2026-12-18 against c3 v0.71.2, from the design in
  `docs/ai/specs/2026-12-17-c3-scaffold-design.md`.
- Claude models wrote the code from that design and a written plan, under the owner's direction, with a review after
  each task and one review of the whole branch. Each commit names the model that wrote it.
- The tests pass, and for one task of each framework the generated evaluator gives the starter the same score as the
  repo's own evaluator ([What is tested](#what-is-tested)).
- No swarm has been started from a generated folder. What we know about c3's behaviour at run time comes from c3's dry
  run, `c3 docs` and c3's example files ([What we assume about c3](#what-we-assume-about-c3)).
- One defect is open: `compile` accepts the evaluator itself as an editable path
  ([Known gaps and open work](#known-gaps-and-open-work)).
- The repo is private, because it holds c3's example files and files from third-party repos whose licences are not
  settled ([Licence](#licence)).

## Try it

We use Python 3.12 and `uv`, and PyYAML is the only runtime dependency. `check` also needs Docker and a c3 login
(`c3 whoami`).

```
uv sync
uv run c3-scaffold tests/fixtures/repos/openevolve --task examples/circle_packing \
    --config config_phase_1.yaml --image-repo <registry namespace> -o circle-packing-swarm
```

The repo keeps a copy of OpenEvolve's `circle_packing` example as a test fixture, so this command fetches nothing.
`<repo>` can also be any other folder or a git URL, which we clone at depth 1. The command prints `REPORT.md`, exits
0 and writes:

```
circle-packing-swarm/
  experiment.yaml       every value with its status and source; the only file to edit
  REPORT.md             what was read, inferred, defaulted, dropped and left out, then the next commands
  swarm.yaml            the Role, AgentSet, Stores, Refs, Functions, Rules and the Swarm
  evaluator.yaml        the Function that c3 calls to score a submission
  image/Dockerfile      python:3.12-slim-bookworm with matplotlib and scipy, from requirements.txt
  judge/entry.py        the adapter for OpenEvolve's evaluate(path), with common.py and config.json
  judge/original/       the task folder's files, unchanged
  starter/              initial_program.py and TASK.md
```

`REPORT.md` prints the `docker build` command with the image's tag. After that build,
`uv run c3-scaffold check --local circle-packing-swarm` exits 0 and prints (we ran this on 2026-12-18 with
`--image-repo c3-scaffold-test`):

```
unresolved fields ok      every field is settled and the generated files are current
c3 dry run        ok      accepted
hardware          skipped no hardware is set, so c3 runs the evaluator on its default machine
image             ok      c3-scaffold-test/circle-packing:391619d17b46 is on this machine; it still has to be pushed
score             ok      match: repo's evaluator 0.36423689449571406, 0.36423689449571406; generated 0.36423689449571406
verdict: ready, image not pushed
```

### Commands

| Command | What it does | Runs repo code | Exit codes |
|---|---|---|---|
| `c3-scaffold <repo> [-o DIR]` | find the task, read the repo, write the swarm folder and print `REPORT.md`. `--task` and `--config` choose among several tasks or configs. `--model`, `--usd`, `--minutes`, `--hardware`, `--image`, `--image-repo` and `--agents` override what was read | no | 0 every field is settled, 3 written but not ready, 2 nothing written |
| `c3-scaffold compile <folder>` | write the swarm files again from an edited `experiment.yaml` | no | 0, 3 or 2, as above |
| `c3-scaffold check <folder> [--local]` | decide whether the folder is ready ([step 7](#7-check-the-folder-before-a-run)) | only inside `docker run` | 0 for every "ready" verdict, 1 not ready, 2 not a swarm folder |
| `c3-scaffold coverage <list>` | read every repo of a list and print a table of field statuses. `--from-records FILE` prints the table again without fetching | no | 0 table printed, 2 the list or the records cannot be read |

### From a folder to a run

The tool never starts a run, pushes an image or stores a key. It calls `c3 swarm start` only with `--dry-run`, and
`REPORT.md` prints the other commands for the user:

1. Settle every point under "To settle" in `experiment.yaml` (set the field's status to `read`), then run
   `c3-scaffold compile <folder>`.
2. `docker build -t <image> <folder>/image`, when the folder has an image of its own.
3. `c3-scaffold check --local <folder>`, which compares the scores with the image on this machine.
4. `docker push <image>`.
5. `c3-scaffold check <folder>`, which also finds the image in its registry. Only a verdict that begins with "ready"
   means the folder can run.
6. `c3 secret set OPENROUTER_API_KEY`, once.
7. `cd <folder> && c3 swarm start swarm.yaml`.

## How it works

### 1. Find the task

The tool walks the repo and recognises a task by the files in a folder. It never imports or runs a file of the repo:
it parses Python with `ast`, loads YAML with `yaml.safe_load`, and reads everything else as text.

| Framework | A folder is a task when it holds |
|---|---|
| OpenEvolve | an `evaluator.py` whose top-level `evaluate` takes at most one required argument, with either a YAML config that states `max_iterations` or a Python file that imports `openevolve` |
| Karpathy-style | a file whose name ends in `program.md` and that contains at least two of `results.tsv`, `grep`, `git reset` and `LOOP FOREVER` |
| CORAL | a `task.yaml` with a `task` section and a `grader` section that has an `entrypoint` |

A repo can hold several tasks (OpenEvolve's own repo holds 45), so `--task` chooses one. A repo with no recognised
task gives "not recognised" and exit code 2.

### 2. Read each field, with its source

Each framework has its own reader. All three write the same three sections of `experiment.yaml` (`problem`, `loop`
and `settings`), and each field holds a value, a status, a source (`file:line`) and a reason:

| Status | Meaning |
|---|---|
| `read` | the repo states the value, at the file and line given |
| `inferred` | the repo implies the value, and the reason gives the evidence |
| `default` | the repo does not say, so the framework's own default or ours applies |
| `unresolved` | the rules cannot settle the value; the folder is not ready until the user settles it |

For Karpathy's `autoresearch`, for example, the reader writes:

```yaml
metric:
  value: val_bpb
  status: read
  source: program.md:33
  why: 'the grep label val_bpb is the only one bound to a goal word: "The goal is simple: get the lowest val_bpb."'
```

What each reader reads:

- The OpenEvolve reader reads `evaluator.py` (the `evaluate` function and the `combined_score` it returns), the
  `initial_program.*` starter and one YAML config: the timeout, the system prompt, `max_iterations`, the islands, the
  parallel evaluations and the heaviest model. Dependencies come from `requirements.txt`, or from the imports when
  there is none.
- A Karpathy-style repo states everything in the prose of `program.md`, so each rule is a regular expression over its
  sentences, list items and code spans. The reader accepts a metric only when two things agree: a label that the text
  greps for, and a goal word bound to that label in a sentence ("lowest val_bpb", "val_loss: lower is better"). When
  such a sentence also holds a negation, a contrast, a question or a second grep label, or when two labels are bound
  to goal words, metric and direction stay unresolved. The run command is the one command whose output goes to a
  `.log` file, and a command with a shell operator stays unresolved, because the adapter runs an argument list and
  never a shell.
- The CORAL reader reads `task.yaml`: the grader's entrypoint, direction, timeout and arguments, the task text, and
  the agents, islands and heartbeat actions. The workspace is `workspace.repo_path` with `seed/` copied over it, as
  CORAL builds it. The files that `grader.private` names go to `judge/private/` and never to the starter.

A value of the repo that c3 has no place for is listed under `dropped` with the reason (for example OpenEvolve's
`llm.temperature`, or its second model, because c3 runs one model per agent set). A repo file that the folder cannot
hold is listed under `left_out` with the reason (not text, a credential file, a symbolic link, or more than c3
uploads).

### 3. Describe the loop as blocks

The search loops of the three frameworks differ in a small number of choices. We therefore describe each framework as
a row of values for the same eleven blocks. The reader starts from the framework's row and replaces a value where the
repo states its own.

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

### 4. Compile the blocks to c3's documents

One compiler (`compiler.py`) turns a row into c3's documents. Block values, never framework names, choose each piece,
so a loop that no framework ships is written by changing a block in `experiment.yaml`. With the three rows, the output
equals c3's own `autoresearch`, `openevolve` and `coral` examples once params are resolved, and a test compares them
with a copy of `c3 swarm example`.

| Block value | What the compiler writes |
|---|---|
| `start_from: archive_sample` | a Role `mutator` whose first state `picking` calls `map-elites.sample` and copies the sampled parent to the workspace. Every other value gives a Role `researcher` that starts in `working` |
| `keep: if_better` | a Ref `last-kept`. The scoring state keeps a version when `dominates(event.value, ref('last-kept'))`, copies the workspace to the ref, and otherwise restores the workspace from the ref |
| `keep: all` | the evaluator call records every result in the `scores` Store |
| `keep: best_per_niche` | a Store `archive` (a collection per island), a Ref `starter` and a Function `map-elites` with `insert` and `sample`. The niches are code length and score |
| `kept_per: agent` or `group` | `per:` on the Ref `last-kept` (for `group`, only when the agents are spread over groups) |
| `groups` above 1 | `spread` on the AgentSet, by the label `island` with `best_per_niche` and `group` otherwise |
| `conversation: fresh` | `conversation: fresh` in the AgentSet's template |
| `sees: scores`, `notes`, `skills` | a Store of type `log` and the tool `read:<store>` (the `scores` Store is always written). Agents also get `post:skills`, and `post:notes` when there is no `reflect` |
| `sees: parent`, `inspirations` | context values that the `picking` state sets from the sample |
| `after_score: reflect` | a Role state `reflecting`, without a workspace, that posts one note |
| `after_score: pivot` | a `tell` to try a different approach when `since_best('scores', ...)` reaches `pivot_after` |
| `after_score: tidy` | a Rule `tidy-notes` that fires every `tidy_every` scores |
| `exchange: copy_best_to_next` | a Function `ring-migrants` and a Rule `copy-best-to-next-island` |
| `exchange: move_agents_to_weakest` | a Function `best-recent` (c3's `recent.py`) and a Rule `move-to-weakest-group` |
| `stop_after: N` | `stop.when: size(store('scores')) >= params.attempts` on the Swarm, with `store_all` when the scores are kept per group |
| `score_when: submit` | `after: {submit: scoring, otherwise: <start>}` on the work state |
| `score_when: turn_ends` | `after: {done: <start>, error: <start>, otherwise: scoring}`, so a submit and a timeout are both scored |

Some values only work together (`archive_sample` needs `best_per_niche`, `reflect` needs `notes`, and so on), so
`compile` refuses a conflicting set and prints one sentence for each broken rule. With fewer than two groups an
exchange has nothing to move, so the compiler leaves its Function and Rule out. The tests also confirm that a
compiled loop defines each Store, Ref and Function that it names, because c3's dry run accepts a missing one.

### 5. Write the swarm folder

The folder holds files for four readers:

| Reader | Files |
|---|---|
| the user | `experiment.yaml` and `REPORT.md` |
| c3 | `swarm.yaml`, `evaluator.yaml`, `image/`, and `recent.py` when the exchange needs it |
| the evaluator | `judge/entry.py`, `judge/common.py`, `judge/config.json`, `judge/original/` (the task's files, unchanged) and for CORAL `judge/private/` |
| the agents | `starter/`: the editable files and `TASK.md`, which says how work is scored and then gives the repo's own instructions |

`experiment.yaml` is the only file to edit, because `compile` writes the others again from it. The image is named by
the SHA-256 of the files under `image/`, so a changed dependency gives a new tag. `REPORT.md` starts with one line
that says whether every field is settled. It never calls the folder ready, because only `check` decides that.

A Karpathy-style task folder is uploaded twice, once as `judge/original/` and once as `starter/`, because the agents
read the other files that `program.md` names. Both copies count towards c3's upload limit, and `REPORT.md` says so
when the folder exceeds it.

### 6. Score a submission

`evaluator.yaml` is a Function with `workspace: judge`, `entrypoint: entry.py:evaluate` and `inputs: {version: files}`,
like the evaluator of c3's `circle_packing` example. `entry.py` is an adapter that runs the repo's own evaluator, so
that a score means what it meant in the original framework:

1. It copies `judge/original/` to a fresh folder under the temporary folder and copies only the editable paths of the
   submission over it. It ignores every other submitted file, so a submission cannot replace the evaluator, and it
   rejects a submission whose editable path is missing or is a symbolic link.
2. It runs the repo's evaluation in a child process with its own session and the task's timeout. For OpenEvolve the
   child imports `evaluator.py` and calls `evaluate(program_path)`. For a Karpathy-style task it runs the training
   command as an argument list, with `HOME` set to the image's home folder, where the image keeps the prepared data.
   For CORAL it creates the task's grader class with CORAL's `GraderConfig` and calls `grade()`.
3. When the time runs out, it kills the child's whole process group and returns the status `timeout`.
4. The OpenEvolve and CORAL children send the result as one JSON document over a pipe that the processes they start do
   not inherit, because evaluators print freely and a result file could be overwritten. The Karpathy score is the
   number on the last output line that starts with `<metric>:`. The adapter trusts a result only from a child that
   exits with code 0.
5. It returns `objectives`, `status`, `feedback` and `summary`. c3 maximises, so a lower-is-better score is negated
   and named `neg_<metric>`. A value that is not a finite number gives no objectives and the status `invalid`. The
   other statuses are `valid`, `timeout`, `crashed` and `rejected`.

The adapters use the standard library only and write only under `tempfile.gettempdir()`.

### 7. Check the folder before a run

`check` runs five steps in order and stops at the first that fails:

1. No field is unresolved, and every generated file is what `experiment.yaml` gives.
2. c3's dry run accepts `swarm.yaml`.
3. The hardware name, when one is set, is in `c3 list --all --json`.
4. The image is in its registry (`docker manifest inspect`), or on this machine with `--local`.
5. The starter gets the same score from the generated evaluator as from the repo's own evaluator. `check` runs the
   repo's evaluator twice and the generated one once, each in a `docker run` with no network and a read-only file
   system, and compares the scores with a relative tolerance of 1e-6. This is the only place where code from the repo
   runs.

The verdict is "not ready" or "ready". A ready verdict can carry "image not pushed" (with `--local`), "score noisy,
please compare" (the repo's two runs differ) or "score not compared" (the task needs a GPU and this machine has none).

## What we assume about c3

We have not started a swarm from a generated folder, so each row below is a point where the tool can be wrong about
c3. We checked them on 2026-12-17 with c3 v0.71.2.

| What we assume | How we know | What depends on it |
|---|---|---|
| A turn ends with `submit`, `done`, `timeout` or `error` | the dry run lists these four and `otherwise` when `after` holds another name | `score_when`. In c3's `autoresearch` example `done` and `error` go back to `working` without a score, so every prompt and every `TASK.md` tells the agent to run `swarm submit` |
| `swarm submit` takes one path and a note, and the evaluator finds that path at the same place inside `version` | c3's `circle_packing` and `tig_job_scheduling` starters | `problem.submit` and the adapter's overlay |
| Every objective is higher-is-better, and a Function has no `direction` field | a comment in c3's `circle_packing` evaluator; the dry run rejects `direction` | the adapter negates a lower-is-better score and names it `neg_<metric>` |
| c3 supplies `functions/map_elites.py` and `functions/islands.py` | c3's `openevolve` example has no such files, and the dry run accepts our folder without them | every loop with `keep: best_per_niche` |
| The runner provides `Scores` to `recent.py` | the docstring of c3's `coral/parts/recent.py`, which we copy unchanged | `exchange: move_agents_to_weakest` |
| A Function may set `hardware`, and `c3 list --all --json` lists the valid names | the dry run accepts the field; the list has classes such as `l40` | an OpenEvolve or Karpathy-style task whose code mentions `cuda` gets `hardware: l40`, and `check` looks the name up |
| A job has `HOME=/home/job`, and its root file system can be read-only | `c3 docs`; a comment in c3's `judge_program.py` about the L40S machines | the adapter writes only under the temporary folder, and the Karpathy adapter sets `HOME` itself |
| A job's image is a public Docker Hub or `ghcr.io` image unless c3 has registered a credential for the registry | `c3 docs`, which say this for jobs | the push step in `REPORT.md` |
| `c3 swarm start` uploads text files only, at most 2,000 files and 10 MB together, and leaves out credential files | `c3 docs`, "Launch a Swarm" | which repo files the folder holds, and the `left_out` list |
| The dry run checks names and structure only | it accepts `hardware: nonsense`, `model: TODO` and an image that does not exist | `check` has its own hardware and image steps |
| PyYAML reads the key `on:` as a boolean, and c3 then rejects the file | the dry run | we read and write c3's YAML with our own loader (`yamlio.py`) |

## Questions for the c3 team

1. Does c3 supply `functions/map_elites.py` and `functions/islands.py` at run time for any swarm that names them, or
   only for its own `openevolve` example? Our OpenEvolve-shaped loop declares the Functions `map-elites` and
   `ring-migrants` exactly as that example does and ships no such files.
2. With `after: {done: ..., error: ..., otherwise: scoring}`, is a turn that times out scored, and does the evaluator
   then receive the agent's workspace as `version`?
3. c3's `circle_packing` judge runs the submitted program as an unprivileged user (`run_program.py`). Our adapters run
   the repo's own evaluator, and with it the submitted code, as the judge's user, because an OpenEvolve evaluator
   imports the program and a Karpathy score is printed by the edited code. A submission can therefore read the
   evaluator's folder and CORAL's private files, and its network is not cut off. Is there a supported way for a
   Function to run a child as the unprivileged user and without network? The adapters could then run the whole repo
   evaluator that way and keep only the result pipe.
4. Does a swarm Function's `image` follow the same rule as a job's image (public Docker Hub or `ghcr.io`, or a
   registered credential)? And can a c3 machine pull a large CUDA image within its limits? We tested neither.
5. Is a hardware class name such as `l40` the right value for a Function's `hardware`?
6. Is there a supported way to declare that an objective is lower-is-better, in place of our `neg_<metric>`?
7. How should task data that does not fit the upload reach the evaluator? For a Karpathy-style task we run the repo's
   prepare command when the image is built, so the data is in the image. For a CORAL task whose data is binary or
   larger than 10 MB we mark `problem.data` unresolved.
8. A Karpathy-style task folder is uploaded twice (`judge/original/` and `starter/`). Can the starter and the
   evaluator share files?
9. Is there a command that checks a model name? The dry run accepts any name, and for OpenEvolve we pass the config's
   model name through unchanged.
10. Under which licence may we keep c3's example files? `tests/fixtures/c3-example/` is a copy of `c3 swarm example`,
    and `src/c3_scaffold/recent.py` is a byte copy of c3's `coral/parts/recent.py`, which goes into generated folders.

## What is tested

We ran these on 2026-12-18 at commit `a7c6427`. The later commits change documents only.

| Command | Result | What it covers |
|---|---|---|
| `uv run pytest -q` | 758 passed, 15 deselected | readers, compiler, writer, adapters, report, `check` with stubbed commands; no network, no Docker, no c3 |
| `unshare --user --map-root-user --pid --fork --kill-child --mount-proc uv run pytest -m signals -q` | 7 passed | the adapter's real process-group kills |
| `uv run pytest -m c3 -q -rP` | 8 passed | `c3 swarm start --dry-run` on the three rows and on 534 mixed loops (each row with every pair of its blocks set to every allowed value; all 534 pass), and the five Docker tests below |
| `uv run pytest -m docker -q -rP` | part of the `c3` group | builds the images and runs `check --local` end to end |

The Docker tests printed these scores, each the same from the repo's evaluator twice and the generated evaluator once,
with the verdict "ready, image not pushed":

| Task | Score |
|---|---|
| OpenEvolve `circle_packing` | 0.36423689449571406 |
| a small Karpathy-style repo written for the test | 0.375 |
| CORAL `circle_packing` | 0.36410189352798084 |

The `signals` group kills process groups, so we run it inside a private PID namespace, where a wrong process id can
reach only the processes of the test. Outside such a namespace `tests/conftest.py` replaces `os.kill` and `os.killpg`
with a recorder that sends nothing.

## Coverage over real repos

`c3-scaffold coverage coverage/repos.txt` reads every repo of a list at a pinned commit and counts each field by
status. We ran it on 2026-12-18. The full tables are in `coverage/table.md`, the records in `coverage/records.json`,
and `uv run c3-scaffold coverage --from-records coverage/records.json` prints the tables again without fetching.

| Group | Repos listed | Failed to fetch | Nothing recognised | Tasks found |
|---|---:|---:|---:|---:|
| OpenEvolve's own repo | 1 | 0 | 0 | 45 |
| CORAL's own repo | 1 | 0 | 0 | 406 (392 CORAL tasks, 14 OpenEvolve-style) |
| third-party Karpathy-style repos | 40 | 0 | 2 | 38 |
| third-party OpenEvolve repos | 21 | 2 | 9 | 10 |

- For the 38 Karpathy-style tasks the rules read the editable file in 31, the run command in 26, and metric and
  direction in 21. In the other 17 the metric is unresolved: 4 files have no `grep` command with a quoted pattern, and
  in 13 no grep label is bound to a goal sentence.
- For OpenEvolve's own 45 examples the rules read the evaluator, the timeout and the prompt in all 45 and the metric
  in 44.
- For CORAL's 392 tasks the rules read the grader, direction, timeout and instructions in all of them. However,
  `problem.dependencies` is unresolved in 371, because their setup runs commands such as `uv sync` or
  `uv pip install git+https://...`, which do not say which packages they install. Those tasks come out not ready
  until the user lists the dependencies in `experiment.yaml`.

We read the whole `program.md` of each of the 21 Karpathy-style tasks whose metric was read and compared our reading
with the reader's value. All 21 metrics and directions are right, and so are the run commands and editable files that
were read for them. `coverage/hand-check.md` quotes the line behind each value and lists ten unresolved tasks whose
goal a person can read but the rules miss.

The samples are easier for the rules than typical repos. The frameworks' own examples are written more uniformly than
users' repos, and we found many of the Karpathy-style repos by searching GitHub for the phrase "the file you modify",
which is the phrase our editable-file rule looks for.

## Known gaps and open work

One defect is open:

- `compile` copies any path that the user names in `problem.editable` from `judge/original/` into `starter/`. A user
  who names `evaluator.py`, or a module it imports, gets exit code 0, agents that are told to edit it and a
  submission that can replace the evaluator, and `check` still says ready. The fix is to refuse an editable path that
  equals, contains or lies under `problem.evaluator` (`frameworks/__init__.py`, `editable_from_original`).

Gaps that come from the design:

- A Karpathy-style score is printed by the code the agent edits, so an agent could print a false one. The original
  framework works the same way, and the report says so.
- Submitted code runs as the same user as the evaluator (question 3). A process that calls `setsid` survives the
  evaluation's timeout, and a process of the same user can reach the result pipe through `/proc`.
- OpenEvolve's `cascade_evaluation` defaults to true, and OpenEvolve then scores a program through `evaluate_stage1`
  and the later stages when the evaluator defines them. Our adapter and both runs of `check` call `evaluate()`, so a
  score can differ from OpenEvolve's own. The report names this when the evaluator defines `evaluate_stage1` and the
  config does not turn the cascade off.
- For CORAL, `check` builds the grader section for both runs from our own reading of `task.yaml`. An error in that
  reading would change both scores, and the comparison would not show it.
- `check` skips the score comparison for a task that needs a GPU when this machine has none ("score not compared").
  We have never compared scores for such a task.
- ShinkaEvolve and repos with no recognised framework are out of scope.

Decisions we left open:

- Whether to loosen the Karpathy metric rule. It reads 21 of 38 metrics and none wrongly; `coverage/hand-check.md`
  lists phrasings it misses.
- Whether to teach the CORAL reader the setup lines `uv sync` and `uv pip install git+...`.
- Whether "ready, score noisy" should be stricter. Today one repo run without a score and any generated score give
  that verdict.

Smaller behaviours that we know of and have not fixed:

- After `compile`, a folder written by an older version keeps its old `judge/common.py`.
- A conflicting loop-block edit makes `check` exit with code 2 where "not ready" and code 1 would fit.
- An empty `--hardware ""`, `--image ""` or `--model ""` writes a folder that `compile` then refuses.
- A YAML file that does not load, beside a good OpenEvolve config, leaves the config's values unresolved until
  `--config` names the good one.
- `REPORT.md` warns that private files are not fully hidden even when `judge/private/` is empty.

## Repo layout

```
src/c3_scaffold/
  cli.py            the four commands
  readers/          detection, and one reader per framework
  model.py          experiment.yaml: fields, statuses, loading and saving
  blocks.py         the loop blocks, the three rows and the rules between blocks
  compiler.py       blocks and settings to c3's documents
  frameworks/       what the writer, check and the report do differently per framework
  adapters/         the evaluator adapters, copied into judge/ of a generated folder
  writer.py         the swarm folder; collect.py decides which repo files it may hold
  deps.py           dependencies and the Dockerfile
  report.py         REPORT.md
  check.py          the check command
  coverage.py       the coverage command
  recent.py         a byte copy of c3's coral/parts/recent.py
tests/              the tests; fixtures/c3-example is a copy of `c3 swarm example`, and
                    fixtures/repos holds task files from the three frameworks (SOURCES.md lists them)
coverage/           the repo list with pinned commits, the records, the tables and the hand check
docs/how-it-works.html                              the steps above with real output
docs/ai/specs/2026-12-17-c3-scaffold-design.md      the design, with the reason for each choice
docs/ai/plans/2026-12-17-c3-scaffold.md             the build plan
AGENTS.md                                           the guide for coding agents (CLAUDE.md points to it)
docs/agents/scaffold-a-repo.md                      how an agent runs the tool on a repo for a user
```

A new framework needs a detection rule, a reader, an adapter, one `Framework` record in `frameworks/` and, when its
loop differs from the three we have, a row in `blocks.py`. The compiler stays as it is unless the loop needs a new
block value.

The files under `docs/ai/` are working notes. Where they disagree with the code or with this README, the code is
right. The plan has one known error: its Task 7 expects CORAL's heartbeat actions without `reflect`, but CORAL's code
keeps `reflect`, and so does the reader.

## Licence

We have not chosen a licence for our own code. The repo also holds other people's files, which is why it is private:

- `tests/fixtures/c3-example/` and `src/c3_scaffold/recent.py` are c3's, and they carry no licence text.
- `tests/fixtures/repos/` holds unchanged files from nine public repos, listed with their commits in
  `tests/fixtures/repos/SOURCES.md`. On 2026-12-18 GitHub reported these licences:

| Repo | Licence |
|---|---|
| `algorithmicsuperintelligence/openevolve` | Apache-2.0 |
| `Human-Agent-Society/CORAL` | Apache-2.0 |
| `karpathy/autoresearch` | none found |
| `marketcalls/emacrossover-autoresearch` | MIT |
| `jellyheadandrew/autoresearch-robotics` | none found |
| `pmocz/gs_autoresearch` | none found |
| `alif-munim/autosae` | MIT |
| `ethanhe42/nanoRL` | MIT |
| `Rkcr7/autoresearch-sudoku` | MIT |

A repo without a licence grants no right to copy its files, so the three such fixtures would have to be replaced or
cleared with their authors before the repo is made public.
