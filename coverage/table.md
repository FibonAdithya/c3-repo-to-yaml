# Coverage of the rules over real repos

We first ran `uv run c3-scaffold coverage coverage/repos.txt --cache <cache folder> --records coverage/records.json`
on 2026-12-18 with the rules of commit `a11a77e`. The first run, with an empty cache, took 106 s, and a run from the
filled cache took 81 s, most of it on the three repos that hit the 60-second fetch limit.

We ran it again on 2026-12-18 from the same cache, after the final review's fixes (commit `8787c7b`). It took 80 s
(MEASURED with `time`). Two records changed, and the tables below are from that run:

- CORAL's `examples/stanford_covid_vaccine` now has `problem.data` unresolved. Its `seed/data/train.json` is
  11,445,889 bytes, more than the 10 MB that c3 uploads for the whole swarm. We now leave such a file out without
  reading it, so the data rule reports it; before, we copied it, and only the upload check of a written folder would
  have refused it.
- `Imbernoulli/MLS-Bench` was fetched within the 60-second limit this time, so it moved from "failed to fetch" to
  "nothing recognised": its sample path `src/openevolve` is a copy of OpenEvolve's own module, which is not a task.
  That repo is now in the cache, so later runs from the cache give the same record.

We regenerate the tables below without fetching with
`uv run c3-scaffold coverage --from-records coverage/records.json`.

These numbers come from the final rules, so they replace the rough numbers in the spec's "What we measured". Where
they differ we say why at the end of this file.

How to read the tables:

- A group is one kind of list entry: the official examples of a framework, or the third-party repos of a sample.
  "repos listed" counts the lines of `coverage/repos.txt` in the group. A repo that we could not fetch, and a repo in
  which nothing was recognised, stay in that count, so the share of repos that give a candidate is visible.
- A candidate is one task that `detect` found. A repo can give several (the OpenEvolve repo gives 45), and a repo can
  give candidates of another framework (the CORAL repo holds 14 OpenEvolve-style tasks).
- Each field row counts the candidates by the status of that field. We never add the statuses together, because
  `inferred` and `default` values are not values read from the repo. `absent` counts the candidates that do not have
  the field at all, because the reader adds it only in some cases (for example `problem.hardware` only when the code
  mentions `cuda`).
- For third-party entries we count only the candidates in the folder that the sample names (the folder of its
  `program.md` or `evaluator.py`), because the sample was chosen for that file.

## official openevolve

| repos listed | failed to fetch | nothing recognised | candidates | refused by the reader |
| --- | ---: | ---: | ---: | ---: |
| 1 | 0 | 0 | 45 | 0 |

### openevolve: 45 candidates read

Each row counts the candidates read, by the status of one field; `absent` counts the candidates without the field.

| field | read | inferred | default | unresolved | absent |
| --- | ---: | ---: | ---: | ---: | ---: |
| problem.editable | 0 | 42 | 0 | 3 | 0 |
| problem.submit | 0 | 42 | 0 | 3 | 0 |
| problem.evaluator | 45 | 0 | 0 | 0 | 0 |
| problem.metric | 44 | 0 | 0 | 1 | 0 |
| problem.direction | 0 | 0 | 45 | 0 | 0 |
| problem.timeout_seconds | 45 | 0 | 0 | 0 | 0 |
| problem.instructions | 45 | 0 | 0 | 0 | 0 |
| problem.dependencies | 22 | 22 | 0 | 1 | 0 |
| problem.private | 0 | 0 | 45 | 0 | 0 |
| loop.agents | 18 | 27 | 0 | 0 | 0 |
| loop.groups | 45 | 0 | 0 | 0 | 0 |
| loop.conversation | 0 | 0 | 45 | 0 | 0 |
| loop.start_from | 0 | 0 | 45 | 0 | 0 |
| loop.keep | 0 | 0 | 45 | 0 | 0 |
| loop.kept_per | 0 | 0 | 45 | 0 | 0 |
| loop.sees | 0 | 0 | 45 | 0 | 0 |
| loop.after_score | 0 | 0 | 45 | 0 | 0 |
| loop.exchange | 0 | 0 | 45 | 0 | 0 |
| loop.stop_after | 45 | 0 | 0 | 0 | 0 |
| loop.score_when | 0 | 0 | 45 | 0 | 0 |
| settings.model | 12 | 0 | 33 | 0 | 0 |
| settings.usd | 0 | 0 | 45 | 0 | 0 |
| settings.minutes | 0 | 0 | 45 | 0 | 0 |
| settings.turn_minutes | 0 | 0 | 45 | 0 | 0 |
| settings.reflect_minutes | 0 | 0 | 45 | 0 | 0 |
| settings.exploit | 22 | 0 | 23 | 0 | 0 |
| settings.inspirations | 36 | 0 | 9 | 0 | 0 |
| settings.bins | 14 | 0 | 31 | 0 | 0 |
| settings.every | 29 | 0 | 16 | 0 | 0 |
| settings.window | 0 | 0 | 45 | 0 | 0 |
| settings.movers | 0 | 0 | 45 | 0 | 0 |
| settings.pivot_after | 0 | 0 | 45 | 0 | 0 |
| settings.tidy_every | 0 | 0 | 45 | 0 | 0 |
| settings.working_prompt | 0 | 0 | 45 | 0 | 0 |
| settings.reflecting_prompt | 0 | 0 | 45 | 0 | 0 |

## official coral

| repos listed | failed to fetch | nothing recognised | candidates | refused by the reader |
| --- | ---: | ---: | ---: | ---: |
| 1 | 0 | 0 | 406 | 0 |

### coral: 392 candidates read

Each row counts the candidates read, by the status of one field; `absent` counts the candidates without the field.

| field | read | inferred | default | unresolved | absent |
| --- | ---: | ---: | ---: | ---: | ---: |
| problem.editable | 389 | 0 | 0 | 3 | 0 |
| problem.submit | 389 | 0 | 0 | 3 | 0 |
| problem.evaluator | 392 | 0 | 0 | 0 | 0 |
| problem.metric | 0 | 0 | 392 | 0 | 0 |
| problem.direction | 392 | 0 | 0 | 0 | 0 |
| problem.timeout_seconds | 392 | 0 | 0 | 0 | 0 |
| problem.instructions | 392 | 0 | 0 | 0 | 0 |
| problem.dependencies | 19 | 2 | 0 | 371 | 0 |
| problem.private | 10 | 0 | 382 | 0 | 0 |
| problem.workspace | 389 | 0 | 0 | 3 | 0 |
| problem.private_applied | 392 | 0 | 0 | 0 | 0 |
| problem.grader_package | 379 | 2 | 0 | 0 | 11 |
| problem.grader_args | 392 | 0 | 0 | 0 | 0 |
| problem.task_name | 392 | 0 | 0 | 0 | 0 |
| problem.data | 0 | 0 | 0 | 8 | 384 |
| problem.hardware | 0 | 0 | 7 | 0 | 385 |
| problem.private_absent | 1 | 0 | 0 | 0 | 391 |
| loop.agents | 390 | 0 | 2 | 0 | 0 |
| loop.groups | 0 | 0 | 392 | 0 | 0 |
| loop.conversation | 0 | 0 | 392 | 0 | 0 |
| loop.start_from | 0 | 0 | 392 | 0 | 0 |
| loop.keep | 0 | 0 | 392 | 0 | 0 |
| loop.kept_per | 0 | 0 | 392 | 0 | 0 |
| loop.sees | 0 | 0 | 392 | 0 | 0 |
| loop.after_score | 1 | 0 | 391 | 0 | 0 |
| loop.exchange | 0 | 0 | 392 | 0 | 0 |
| loop.stop_after | 0 | 0 | 392 | 0 | 0 |
| loop.score_when | 0 | 0 | 392 | 0 | 0 |
| settings.model | 0 | 0 | 392 | 0 | 0 |
| settings.usd | 0 | 0 | 392 | 0 | 0 |
| settings.minutes | 0 | 0 | 392 | 0 | 0 |
| settings.turn_minutes | 0 | 0 | 392 | 0 | 0 |
| settings.reflect_minutes | 0 | 0 | 392 | 0 | 0 |
| settings.exploit | 0 | 0 | 392 | 0 | 0 |
| settings.inspirations | 0 | 0 | 392 | 0 | 0 |
| settings.bins | 0 | 0 | 392 | 0 | 0 |
| settings.every | 0 | 0 | 392 | 0 | 0 |
| settings.window | 0 | 0 | 392 | 0 | 0 |
| settings.movers | 0 | 0 | 392 | 0 | 0 |
| settings.pivot_after | 0 | 0 | 392 | 0 | 0 |
| settings.tidy_every | 1 | 0 | 391 | 0 | 0 |
| settings.working_prompt | 0 | 0 | 392 | 0 | 0 |
| settings.reflecting_prompt | 0 | 0 | 392 | 0 | 0 |

### openevolve: 14 candidates read

Each row counts the candidates read, by the status of one field; `absent` counts the candidates without the field.

| field | read | inferred | default | unresolved | absent |
| --- | ---: | ---: | ---: | ---: | ---: |
| problem.editable | 0 | 6 | 0 | 8 | 0 |
| problem.submit | 0 | 6 | 0 | 8 | 0 |
| problem.evaluator | 14 | 0 | 0 | 0 | 0 |
| problem.metric | 14 | 0 | 0 | 0 | 0 |
| problem.direction | 0 | 0 | 14 | 0 | 0 |
| problem.timeout_seconds | 0 | 0 | 14 | 0 | 0 |
| problem.instructions | 0 | 0 | 0 | 14 | 0 |
| problem.dependencies | 0 | 14 | 0 | 0 | 0 |
| problem.private | 0 | 0 | 14 | 0 | 0 |
| loop.agents | 0 | 14 | 0 | 0 | 0 |
| loop.groups | 0 | 0 | 14 | 0 | 0 |
| loop.conversation | 0 | 0 | 14 | 0 | 0 |
| loop.start_from | 0 | 0 | 14 | 0 | 0 |
| loop.keep | 0 | 0 | 14 | 0 | 0 |
| loop.kept_per | 0 | 0 | 14 | 0 | 0 |
| loop.sees | 0 | 0 | 14 | 0 | 0 |
| loop.after_score | 0 | 0 | 14 | 0 | 0 |
| loop.exchange | 0 | 0 | 14 | 0 | 0 |
| loop.stop_after | 0 | 0 | 14 | 0 | 0 |
| loop.score_when | 0 | 0 | 14 | 0 | 0 |
| settings.model | 0 | 0 | 14 | 0 | 0 |
| settings.usd | 0 | 0 | 14 | 0 | 0 |
| settings.minutes | 0 | 0 | 14 | 0 | 0 |
| settings.turn_minutes | 0 | 0 | 14 | 0 | 0 |
| settings.reflect_minutes | 0 | 0 | 14 | 0 | 0 |
| settings.exploit | 0 | 0 | 14 | 0 | 0 |
| settings.inspirations | 0 | 0 | 14 | 0 | 0 |
| settings.bins | 0 | 0 | 14 | 0 | 0 |
| settings.every | 0 | 0 | 14 | 0 | 0 |
| settings.window | 0 | 0 | 14 | 0 | 0 |
| settings.movers | 0 | 0 | 14 | 0 | 0 |
| settings.pivot_after | 0 | 0 | 14 | 0 | 0 |
| settings.tidy_every | 0 | 0 | 14 | 0 | 0 |
| settings.working_prompt | 0 | 0 | 14 | 0 | 0 |
| settings.reflecting_prompt | 0 | 0 | 14 | 0 | 0 |

## third-party karpathy

| repos listed | failed to fetch | nothing recognised | candidates | refused by the reader |
| --- | ---: | ---: | ---: | ---: |
| 40 | 0 | 2 | 38 | 0 |

### karpathy: 38 candidates read

Each row counts the candidates read, by the status of one field; `absent` counts the candidates without the field.

| field | read | inferred | default | unresolved | absent |
| --- | ---: | ---: | ---: | ---: | ---: |
| problem.editable | 31 | 0 | 0 | 7 | 0 |
| problem.submit | 31 | 0 | 0 | 7 | 0 |
| problem.run_command | 26 | 0 | 0 | 12 | 0 |
| problem.metric | 21 | 0 | 0 | 17 | 0 |
| problem.direction | 21 | 0 | 0 | 17 | 0 |
| problem.timeout_seconds | 25 | 0 | 13 | 0 | 0 |
| problem.instructions | 38 | 0 | 0 | 0 | 0 |
| problem.dependencies | 24 | 13 | 0 | 1 | 0 |
| problem.protected | 33 | 0 | 0 | 0 | 5 |
| problem.prepare_command | 0 | 15 | 0 | 1 | 22 |
| problem.hardware | 0 | 0 | 18 | 0 | 20 |
| problem.data | 0 | 0 | 0 | 6 | 32 |
| loop.agents | 0 | 0 | 38 | 0 | 0 |
| loop.groups | 0 | 0 | 38 | 0 | 0 |
| loop.conversation | 0 | 0 | 38 | 0 | 0 |
| loop.start_from | 0 | 0 | 38 | 0 | 0 |
| loop.keep | 0 | 0 | 38 | 0 | 0 |
| loop.kept_per | 0 | 0 | 38 | 0 | 0 |
| loop.sees | 0 | 0 | 38 | 0 | 0 |
| loop.after_score | 0 | 0 | 38 | 0 | 0 |
| loop.exchange | 0 | 0 | 38 | 0 | 0 |
| loop.stop_after | 0 | 0 | 38 | 0 | 0 |
| loop.score_when | 0 | 0 | 38 | 0 | 0 |
| settings.model | 0 | 0 | 38 | 0 | 0 |
| settings.usd | 0 | 0 | 38 | 0 | 0 |
| settings.minutes | 0 | 0 | 38 | 0 | 0 |
| settings.turn_minutes | 0 | 0 | 38 | 0 | 0 |
| settings.reflect_minutes | 0 | 0 | 38 | 0 | 0 |
| settings.exploit | 0 | 0 | 38 | 0 | 0 |
| settings.inspirations | 0 | 0 | 38 | 0 | 0 |
| settings.bins | 0 | 0 | 38 | 0 | 0 |
| settings.every | 0 | 0 | 38 | 0 | 0 |
| settings.window | 0 | 0 | 38 | 0 | 0 |
| settings.movers | 0 | 0 | 38 | 0 | 0 |
| settings.pivot_after | 0 | 0 | 38 | 0 | 0 |
| settings.tidy_every | 0 | 0 | 38 | 0 | 0 |
| settings.working_prompt | 0 | 0 | 38 | 0 | 0 |
| settings.reflecting_prompt | 0 | 0 | 38 | 0 | 0 |

### karpathy: metric and direction

| candidates read | metric and direction both read | no grep label | no bound goal sentence | contested | several labels | conflicting directions | other reason |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 38 | 21 | 4 | 13 | 0 | 0 | 0 | 0 |

## third-party openevolve

| repos listed | failed to fetch | nothing recognised | candidates | refused by the reader |
| --- | ---: | ---: | ---: | ---: |
| 21 | 2 | 9 | 10 | 0 |

### openevolve: 10 candidates read

Each row counts the candidates read, by the status of one field; `absent` counts the candidates without the field.

| field | read | inferred | default | unresolved | absent |
| --- | ---: | ---: | ---: | ---: | ---: |
| problem.editable | 0 | 8 | 0 | 2 | 0 |
| problem.submit | 0 | 8 | 0 | 2 | 0 |
| problem.evaluator | 10 | 0 | 0 | 0 | 0 |
| problem.metric | 6 | 0 | 0 | 4 | 0 |
| problem.direction | 0 | 0 | 10 | 0 | 0 |
| problem.timeout_seconds | 8 | 0 | 2 | 0 | 0 |
| problem.instructions | 8 | 0 | 0 | 2 | 0 |
| problem.dependencies | 2 | 7 | 0 | 1 | 0 |
| problem.private | 0 | 0 | 10 | 0 | 0 |
| loop.agents | 6 | 4 | 0 | 0 | 0 |
| loop.groups | 7 | 0 | 3 | 0 | 0 |
| loop.conversation | 0 | 0 | 10 | 0 | 0 |
| loop.start_from | 0 | 0 | 10 | 0 | 0 |
| loop.keep | 0 | 0 | 10 | 0 | 0 |
| loop.kept_per | 0 | 0 | 10 | 0 | 0 |
| loop.sees | 0 | 0 | 10 | 0 | 0 |
| loop.after_score | 0 | 0 | 10 | 0 | 0 |
| loop.exchange | 0 | 0 | 10 | 0 | 0 |
| loop.stop_after | 9 | 0 | 1 | 0 | 0 |
| loop.score_when | 0 | 0 | 10 | 0 | 0 |
| settings.model | 1 | 0 | 9 | 0 | 0 |
| settings.usd | 0 | 0 | 10 | 0 | 0 |
| settings.minutes | 0 | 0 | 10 | 0 | 0 |
| settings.turn_minutes | 0 | 0 | 10 | 0 | 0 |
| settings.reflect_minutes | 0 | 0 | 10 | 0 | 0 |
| settings.exploit | 5 | 0 | 5 | 0 | 0 |
| settings.inspirations | 6 | 0 | 4 | 0 | 0 |
| settings.bins | 1 | 0 | 9 | 0 | 0 |
| settings.every | 3 | 0 | 7 | 0 | 0 |
| settings.window | 0 | 0 | 10 | 0 | 0 |
| settings.movers | 0 | 0 | 10 | 0 | 0 |
| settings.pivot_after | 0 | 0 | 10 | 0 | 0 |
| settings.tidy_every | 0 | 0 | 10 | 0 | 0 |
| settings.working_prompt | 0 | 0 | 10 | 0 | 0 |
| settings.reflecting_prompt | 0 | 0 | 10 | 0 | 0 |

## Differences from the spec's rough numbers

The spec measured these samples on 2026-12-17 with throwaway scripts, before the rules were reviewed. The numbers
above replace them.

- **Karpathy-style repos.** The spec found editable file / logged run command / metric and direction in 35 / 32 / 25
  of 39 repos. We now read them in 31 / 26 / 21 of 38 candidates, from 40 listed repos. The metric count fell because
  the agreement rule was tightened after review: a goal word must stand right next to the label, the label must end
  its phrase, and a sentence that also holds a negation, a contrast, a question or a second grep label contests the
  label. The run command count fell because we now accept only a command that the evaluator can run as an argument
  list: no shell operators, nothing but `2>&1` after the `.log` target, a start the adapter knows (`python`, `bash`,
  `uv run` followed by Python or a `.py` file), and a pipe into `tee` makes the command unresolved. The editable count
  fell because a sentence must name exactly one path and the file must exist in the repo. The denominators also
  differ. The sample file `coverage/samples/karpathy.txt` has 40 distinct lines while the spec counts 39 repos, and we
  do not know why the spec counts one fewer. At the commits we pinned, two of the 40 repos have no `program.md` that
  `detect` recognises (`kousun12/darwin-derby` has none at its root, and `shivam2003-dev/cv-road-lane` has none of the
  markers `results.tsv`, `grep`, `git reset` and `LOOP FOREVER`).
- **Third-party OpenEvolve repos.** The spec found a standard evaluator / loop settings beside it / a dependency file
  in 13 / 10 / 3 of 21 repos. We now get a candidate in 10 of 21; of those 10, 9 have an OpenEvolve config in the task
  folder or its `configs/` folder, and 2 have `problem.dependencies` read from a dependency file. We get a candidate
  in only 10 of 21 because two repos did not fetch within 60 seconds, and in nine the sample's folder holds nothing
  that `detect` recognises. `detect` needs a file named `evaluator.py` with a top-level `evaluate` that takes at most
  one argument, and beside it a config with `max_iterations` or a Python file that imports OpenEvolve. Five of the
  nine sample paths are OpenEvolve's own module `openevolve/evaluator.py` (the framework's `Evaluator` class) inside
  a copy of the framework, which is not a task. Two put `evaluate` in a file with another name, and the other two hold
  no top-level `evaluate`.
- **OpenEvolve's own examples.** The spec found the evaluator, loop settings, timeout and prompt in 45 of 45. We read
  the evaluator, timeout, prompt and `stop_after` in all 45 candidates as before. The spec's "dependency file, or
  standard library only" in 31 of 45 measured something else from our `problem.dependencies`, which is `read` from a
  requirements file in 22 candidates and `inferred` from imports in 22, so the two cannot be compared.
- **CORAL.** The spec checked the first task of each of the 22 task families. `detect` now finds every `task.yaml`
  with a grader, which gives 392 CORAL tasks in those 22 families. We read the grader, direction, timeout and
  instructions in all of them. `problem.dependencies` is unresolved in most, because their setup runs commands such
  as `uv pip install git+https://...` or `uv sync`, which do not say which packages they install.
