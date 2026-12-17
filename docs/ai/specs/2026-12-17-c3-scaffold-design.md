# c3-scaffold: from an autoresearch repo to a c3 swarm, using rules only

Status: approved by the owner on 2026-12-17.

## Intent

C3 describes an autoresearch swarm in declarative YAML. Most autoresearch repos already contain the same information in another
form, so we want a program that reads a repo and writes the c3 experiment for the user, filling in most or all of it.

The owner wants to see how far this goes with rules alone, without an LLM. Their idea is that every autoresearch framework is
built from the same blocks and differs only in how the blocks fit together. The reference is MARS (arXiv 2612.15488), where an
agent is a model plus a harness, and the harness decides what enters the context and whether a proposal is accepted. We therefore
describe a framework as values for a fixed set of blocks, and compile the blocks into c3 YAML.

## Goals

- `c3-scaffold <repo>` writes a folder that `c3 swarm start <folder>/swarm.yaml --dry-run` accepts, for Karpathy-style, OpenEvolve
  and CORAL repos.
- Every value says where it came from, and everything the rules could not settle is listed with the reason.
- The generated evaluator gives the starter the same score as the repo's own evaluator.
- We can report coverage over real repos, because "how far do rules get" is the question.
- Loops that no framework ships can be expressed, such as Karpathy's loop with four groups.

## Non-goals

- No LLM call anywhere in the tool.
- ShinkaEvolve comes after this version. It needs new c3 Functions (its parent sampling and its novelty rejection).
- Repos with no recognised framework. We report "not recognised" and exit. Guessing is not attempted.
- Starting paid runs, pushing images, or storing keys. We print those commands for the user to run.
- Reproducing every framework setting. We list the settings that c3 has no equivalent for.

## Anti-goals

- **A wrong value that looks right.** A wrong metric or direction would make a paid run optimise the wrong thing. An unresolved
  field is always better than a guess.
- Running code from the repo without being asked. `c3-scaffold <repo>` only reads files. Only `check` runs repo code.
- One emitter per framework. If adding a framework means writing new YAML text by hand, the block idea has failed.

## What we measured

MEASURED on 2026-12-17 with c3 v0.71.2, using throwaway scripts in the session scratch folder.

| Claim | Value | How |
|---|---|---|
| OpenEvolve's own examples: evaluator, loop settings, timeout, prompt found | 45 of 45 | static parse |
| OpenEvolve's own examples: dependency file, or standard library only | 31 of 45 | static parse |
| Third-party repos that import OpenEvolve: standard evaluator / loop settings beside it / dependency file | 13 / 10 / 3 of 21 | static parse of the evaluator's folder only |
| CORAL's task families: grader, direction, timeout, prompt, starter, setup found | 22 of 22 | first task of each family |
| Karpathy-style repos: editable file / logged run command / metric and direction confirmed by two places | 35 / 32 / 25 of 39 | regular expressions on `program.md` |
| The dry run accepts `hardware: nonsense`, `model: TODO` and an image that does not exist | accepted | dry run |
| `direction` is not a field of a c3 Function | rejected | dry run |
| Karpathy's loop with 4 agents in 2 groups, with the kept version held per group or per agent | accepted | dry run |
| c3 finds `functions/map_elites.py` and `functions/islands.py` in its own shared folder | accepted without local files | dry run |
| OpenEvolve's own configs with fewer parallel evaluations than islands | 37 of 61 | static parse, with OpenEvolve's defaults |
| A c3 job has `HOME=/home/job`, not the image's home folder | documented | `c3 docs` |
| PyYAML reads the key `on:` as `True`, and c3 then rejects the file | rejected | dry run |

The samples flatter the rules. The frameworks' own examples are tidier than users' repos, and we found many of the Karpathy repos
by searching for the phrase "the file you modify". We checked only some of the 25 metrics against the text by hand.

## Approaches considered

1. **Fill in c3's example files.** We would copy the example for the detected framework and set its params. This is the quickest to
   build, but it can only produce loops that c3 already ships, so it cannot express Shinka or a mixed loop.
2. **Blocks and a compiler (chosen by the owner).** A framework is a row of block values, the repo's settings override them, and
   one compiler writes the YAML. This costs more at the start, and in return a new framework is mostly a new row.
3. **An LLM, alone or for the gaps.** This would cover prose better. The owner ruled it out for this version, because the point is
   to measure rules alone.

## How it works

```
repo ──detect──> framework ──read──> experiment.yaml ──compile──> swarm folder ──check──> ready or not
                              (problem + blocks + provenance)
```

`experiment.yaml` is our own intermediate file. It is written into the output folder, the user can edit it, and
`c3-scaffold compile <folder>` regenerates the rest from it. This is how a user fills a gap or changes a block.

### Commands

| Command | What it does | Runs repo code |
|---|---|---|
| `c3-scaffold <repo> [-o DIR]` | detect, read, compile, print the report. `<repo>` is a local folder or a GitHub URL, which we clone at depth 1 | no |
| `c3-scaffold compile <folder>` | regenerate from an edited `experiment.yaml` | no |
| `c3-scaffold check <folder>` | validate with c3, then compare scores on the starter | yes, in Docker |
| `c3-scaffold coverage <list>` | run detect and read over many repos and print the table of fields found | no |

A repo with several tasks, such as OpenEvolve's `examples/`, gives several candidates. We list them and ask for `--task <path>`.
If a task has several config files, as `circle_packing` does, we ask for `--config <file>` in the same way. Flags `--model`, `--usd`, `--minutes`, `--hardware`, `--image` and `--agents` override what was read.

### Problem fields

| Field | Karpathy-style | OpenEvolve | CORAL |
|---|---|---|---|
| Editable files | the file `program.md` says the agent modifies | the one `initial_program.*` | `workspace.repo_path`, whole folder |
| Evaluator | run the logged command, read the metric line | `evaluate(path)` in `evaluator.py` | `grader.entrypoint` |
| Metric | see the agreement rule | `combined_score` | the grader's score |
| Direction | see the agreement rule | higher | `grader.direction` |
| Timeout | "exceeds N minutes" in `program.md` | `evaluator.timeout` | `grader.timeout` |
| Instructions | `program.md`, unchanged | `prompt.system_message` | `task.description` and `task.tips` |
| Dependencies | `pyproject.toml` or `requirements.txt` | the same, else imports | `workspace.setup` and `grader.setup` |
| Private files | none | evaluator's folder | `grader.private` |
| Hardware | `cuda` in the editable or protected code gives `l40`, marked as a default | same | same |

**The agreement rule.** In a Karpathy-style repo the metric is only in prose. We accept a metric only when a label from a `grep`
command also appears in a sentence that states the goal (lowest, highest, minimise, maximise, lower is better, higher is better),
exactly one label does so, and the sentences that name it agree on the direction. Otherwise metric and direction are unresolved, and
the report shows the candidates with their line numbers.

### Loop blocks

| Block | Values in this version | Karpathy | OpenEvolve | CORAL |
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

`usd` and `minutes` are limits that c3 always needs. They default to 5 and 30, which are the values in c3's examples.

Blocks with numbers of their own carry them as settings in `experiment.yaml`, with c3's example values as defaults:

| Setting | Belongs to | Read from |
|---|---|---|
| `exploit`, `inspirations`, `bins` | `best_per_niche` | OpenEvolve's `exploitation_ratio`, `num_inspirations` (else `num_diverse_programs`), `feature_bins` |
| `every`, `window`, `movers` | `exchange` | see below |
| `pivot_after`, `tidy_every` | `after_score` | CORAL's heartbeat actions |
| `turn_minutes` | every loop | no framework states it, so it is a default |
| `working_prompt`, `reflecting_prompt` | every loop | fixed texts of ours that point to `TASK.md` |

The niches are always code length and score, as in c3's example. OpenEvolve's `complexity` maps to code length. Other feature
dimensions and `migration_rate` are listed as dropped.

Some values need others. The compiler refuses a combination that breaks one of these rules, and names the blocks that conflict:

- `archive_sample` and `best_per_niche` need each other, and `parent` and `inspirations` need both.
- `last_kept` and `if_better` need each other.
- `own_code` needs `all`, and `all` leaves `kept_per` unused.
- `copy_best_to_next` needs `best_per_niche`. `best_per_niche` needs `kept_per: group`.
- `reflect` and `tidy` need `notes`. `pivot` needs `scores`.

An exchange also needs at least two groups. With one group we drop it and say so in the report.

**Islands without an agent.** OpenEvolve picks an island for each iteration, while c3 ties an agent to one island. With fewer agents
than islands, some islands would never be worked on. We therefore raise `agents` to the number of islands, mark it `inferred`, and
report that more evaluations will run at once than the repo asked for.

OpenEvolve migrates when an island has advanced by `migration_interval` generations, while c3's rule counts posted scores over all
islands. We therefore set c3's count to `migration_interval` times `num_islands`. For CORAL, `islands.migration.every`,
`rank_window` and `max_per_cycle` become `move_every`, `recent_attempts` and `movers`, and the `pivot` and `consolidate`
heartbeat actions become `pivot_after` and `tidy_every`.

### Where a value came from

Each value in `experiment.yaml` carries one status, and the report groups the fields by it:

- `read`: taken from the repo, with file and line.
- `inferred`: from a rule that can be wrong, such as dependencies from imports, with the evidence.
- `default`: ours or the framework's, because the repo does not say.
- `unresolved`: the reason and any candidates. The compiler writes the files, but marks the result **not ready**.

Settings that were read and have no c3 equivalent, such as `temperature` or a second model, are listed as `dropped`.

**Model.** We use the repo's model only when its `api_base` is OpenRouter, because c3 calls models through OpenRouter. With several
weighted models we take the heaviest and list the others as dropped. Otherwise we use `openai/gpt-6-luna`, as a default.

### What gets written

```
<name>-swarm/
  experiment.yaml      problem, blocks and provenance
  REPORT.md            what was read, inferred, defaulted, dropped and unresolved, then the next commands
  swarm.yaml           Role, AgentSet, Stores, Refs, Rules, Swarm
  evaluator.yaml       the Function
  recent.py            only with move_agents_to_weakest: the function from c3's CORAL example
  judge/entry.py       adapter for the framework's evaluator
  judge/original/      the repo's evaluator files, unchanged
  starter/             editable files, files they need, and TASK.md
  image/Dockerfile     only when there are dependencies
```

- **Evaluator adapter.** There is one per framework. It puts the submitted editable files over a clean copy of the original files,
  so a submission cannot change the evaluator. It runs the evaluation in a subprocess with the timeout, and returns c3's
  `{objectives, status, feedback, summary}`. C3 always maximises, so a lower-is-better metric is returned negated and named
  `neg_<metric>`. A crash or a timeout returns no objectives. If the repo's evaluator returns a score for a failed program, such as
  OpenEvolve's 0.0, we keep that score.
- **The agent's instructions.** `TASK.md` holds the repo's own text unchanged, below a short fixed header. The header names the files
  to submit and says that the swarm keeps the results table and reverts changes, so the agent skips steps about git and
  `results.tsv`. This lets us use `program.md` without rewriting it.
- **Who trains.** In a Karpathy-style repo the evaluator runs the training, on the machine named in `hardware`. The examples give
  agents no GPU setting, so the header tells the agent not to run the training command itself, and to edit and then end its turn.
  This differs from c3's example, where the run happens in the agent's turn, and it avoids paying for each run twice. `minutes`
  then defaults to ten times the evaluator's timeout if that is more than 30. `usd` still caps the run.
- **Image.** With no third-party dependencies we use `python:3.12`. Otherwise we write a Dockerfile and name the image by a hash of
  its folder under `--image-repo`. Without `--image-repo` the image is unresolved. The report prints the build and push commands.
- **Data.** When a Karpathy-style repo names a preparation command such as `uv run prepare.py`, we run it in the Dockerfile, so the
  data is in the image. This is `inferred`. A c3 job gets a different `HOME`, so the Dockerfile fixes the folder that holds the
  data and the adapter sets `HOME` to it for the evaluation. `uv run` would try to write to that folder, so the adapter calls the
  image's Python directly. Code that reads `~/.cache` or an absolute path with no such command makes data
  unresolved.
- **c3's limits.** The upload allows only text files, 2,000 files and 10 MB. We check these and report the files that break them.
- **YAML.** The writer must quote or otherwise protect the key `on`, and a test covers it.

### Deciding that it is ready

The dry run accepts a placeholder model, a wrong hardware name and an image that does not exist, so it is not enough. `check` runs:

1. No field is unresolved.
2. `c3 swarm start --dry-run` accepts the folder.
3. The hardware is in `c3 list`, and the image exists in its registry. With `--local` we skip the registry and use the image built on
   this machine, and the result says that the image still has to be pushed.
4. The starter's score matches. In the image, without a network and with c3's `HOME`, we run the repo's own evaluator twice and the
   generated one once. If the two runs agree within a relative 1e-6, the generated score must agree with them as closely, after
   its sign is restored.

If the repo's own two runs differ, one more run cannot show whether the adapter is right. We then print all three scores and the
result is "ready, score noisy, please compare". If the problem needs a GPU and this machine has none, step 4 is skipped and the
result is "ready, score not compared". Only a match gives plain "ready".

## Tests that decide whether it works

- **The three rows reproduce c3's files.** We compile the Karpathy, OpenEvolve and CORAL rows and compare them with c3's own
  `autoresearch`, `openevolve` and `coral` examples, stored as fixtures. Before comparing, we remove comments and descriptions, merge
  an experiment's files, and replace `params.x` with its value. The compiler uses c3's own names for roles and labels. The prompts, limits,
  turn lengths and evaluator inputs come from the fixture, as settings. After that the documents must be equal, and changing any
  used block value must make the comparison fail. A further difference may only be allowed by adding it to a list in the test, with
  the reason.
- **Mixed loops are valid.** Every allowed pair of block values passes the c3 dry run. This needs a c3 login, so it is a separate
  test group.
- **Known repos.** Fixtures from real repos with hand-checked answers. They include ones the simple rules got wrong:
  `alif-munim/autosae` (`tag`), `ethanhe42/nanoRL` (`peak_gb`) and `Rkcr7/autoresearch-sudoku` (the goal and the `grep` name
  different metrics). These must come out unresolved. `marketcalls/emacrossover-autoresearch` must come out as `score`, lower.
- **End to end.** OpenEvolve's `circle_packing` with `config_phase_1.yaml` passes `check --local`, including the score comparison.
- **Coverage.** The table above, regenerated by `coverage` at pinned commits. For accepted Karpathy metrics we check all of them by
  hand once and report how many are wrong. The target is zero wrong.

## Known gaps

- A Karpathy-style score is printed by code the agent edits, so an agent could print a false one. That is how the original framework
  works. The report warns about it.
- On c3, submitted code runs as the same user as the judge, and its network is not cut off. The owner's `c3-autoresearch` measured
  the first on 2026-12-16. Private files are therefore not fully hidden, and the report says so when a repo has some.
- We have not tested whether a c3 machine can pull a large CUDA image within its limits. The first GPU run will show this.

## Constraints

Python, managed with `uv`, with PyYAML as the only required dependency. The tool never sends repo contents anywhere except through
`c3`, and only in `check`. Files from the analysed repo are data: we parse them with `ast`, and never import them outside Docker.

## Order of work

1. `experiment.yaml`, the compiler and the three rows, tested against c3's examples.
2. The OpenEvolve reader and evaluator adapter, through to the score comparison.
3. The Karpathy reader, with the agreement rule.
4. The CORAL reader.
5. The coverage report over the sample repos.

## Decisions made while writing

The owner chose rules only, the block idea and the order OpenEvolve, Karpathy and CORAL first, then Shinka. The rest are our calls:

- Unresolved fields are left blank and block "ready".
- The metric needs two places that agree, which leaves more fields blank and gives fewer wrong ones.
- The evaluator does the training in Karpathy-style repos, not the agent.
- Agents are raised to the number of islands.
- The user builds and pushes the image. The tool only writes the Dockerfile and prints the commands.
- Defaults: $5, 30 minutes and `openai/gpt-6-luna`, as in c3's examples.

## Left to the builder

Module layout, the exact format of `experiment.yaml`, how the report looks, how the adapters share code, and the wording of the
`TASK.md` header.

## Corrections from the plan audit (2026-12-17)

We checked the plan against c3 v0.71.2 and the pinned OpenEvolve and CORAL commits before building. Three statements above are
wrong or incomplete, and the plan now follows the corrected versions.

- **"Edit and then end its turn" (Who trains).** MEASURED: c3's turn outcomes are `submit`, `done`, `timeout` and `error`, and in
  c3's `autoresearch` example `done` goes back to `working` without a score. An agent that only ends its turn would therefore
  never be scored. The header and the prompts tell the agent to edit and then run `swarm submit`. `score_when: turn_ends` keeps its
  name and its YAML, and means that a `submit` and a `timeout` are both scored.
- **"The header names the files to submit" (The agent's instructions).** MEASURED from c3's starter files: `swarm submit` takes one
  path. We add a problem field `submit` for that path. Several editable files give their common folder, and when that folder is the
  whole workspace the field is unresolved, because `swarm submit .` is untested.
- **CORAL's editable files are "`workspace.repo_path`, whole folder" (Problem fields).** MEASURED in `coral/workspace/project.py`:
  CORAL also copies the folder `seed/` beside `task.yaml` over the workspace, and `examples/mnist` names a `repo_path` that does
  not exist. The workspace is therefore `repo_path` with `seed/` on top, or `seed/` alone. We write it to `starter/repo/`, so that
  the submission is the one folder `repo`.
