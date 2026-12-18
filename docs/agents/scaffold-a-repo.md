# Running c3-scaffold on a repo for a user

This is the procedure for a coding agent whose user asks it to turn an autoresearch repo into a c3 swarm folder.
`AGENTS.md` is the general guide, and `README.md` explains what each step of the tool does. Every behaviour described
here was observed by running the commands on 2026-12-18.

The user is about to pay for a run that optimises whatever the folder says. Your job is to get the folder to a
verdict from `check`, to show the user every value that the tool could not settle, and to stop before anything that
spends money or publishes.

## What to ask the user before you start

- Which repo: a local folder or a git URL.
- Where to write the swarm folder. Put it outside the repo.
- A registry namespace for the evaluator's image, for example `ghcr.io/<their account>`, when the task has
  dependencies. Without one, `problem.image` stays unresolved.

Do not ask for the metric or the model up front. The tool reads what the repo states, and you ask only about what it
could not settle.

## Write the folder

Run the tool from its own checkout, or from anywhere with `uv run --project <path to this repo>`:

    uv run c3-scaffold <repo> -o <folder> --image-repo <namespace>

It reads files only. It does not import or run anything from the repo, so this step is safe on a repo you have not
read. It prints `REPORT.md` and exits with one of three codes:

| Exit code | Meaning | What you do |
|---|---|---|
| 0 | the folder is written and every field is settled | go to [Check the folder](#check-the-folder) |
| 3 | the folder is written, and at least one field is unresolved | go to [Settle what is unresolved](#settle-what-is-unresolved) |
| 2 | nothing was written, and one line says why | act on the line, as below |

The lines you will meet with exit code 2:

- "has several tasks; choose one with --task", followed by the task folders. Ask the user which one unless they
  already said, then pass `--task <folder>`. An OpenEvolve task with several configs works the same way with
  `--config <file>`.
- "not recognised as a Karpathy-style, OpenEvolve or CORAL task". Stop and tell the user. The tool supports only these
  three, and it has no fallback.
- "already exists; nothing was changed. Pass --force to replace it." Use `--force` only on a folder that an earlier
  run of the tool wrote and whose `experiment.yaml` the user has not edited, because `--force` discards those edits.
  The tool refuses to replace a folder that it did not write.

## Read the report

`REPORT.md` in the folder is what you show the user. Its first line says whether every field is settled. Then come
"To settle", the values by status ("Read from the repo", "Inferred", "Defaults"), the dropped settings of the repo, the
known gaps for this task, and the next commands.

Before you go on, read the `read` and `inferred` values for the fields that decide what the run optimises: `metric`,
`direction`, `editable`, `timeout_seconds` and, for a Karpathy-style task, `run_command`. Each has a source, which
is a file of the repo and a line number. Open that line and confirm that it says what the field says. The rules are
strict, and in our hand check of 21 Karpathy-style repos they read no metric wrongly, but you are the last reader
before the user pays.

## Settle what is unresolved

Each point under "To settle" names a field, the reason, and often the candidates the tool found. `experiment.yaml` is
the only file you edit. To settle a field, replace its block with the value and the status `read`, and say where the
value comes from:

```yaml
  metric:
    value: usec_per_puzzle
    status: read
    source: src/program.md:108
    why: 'settled with the user: the text greps for usec_per_puzzle'
```

Then write the other files again:

    uv run c3-scaffold compile <folder>

`compile` exits with 0 when every field is settled, with 3 when one is still unresolved, and with 2 when it refuses
the file. A refusal changes nothing and prints one line, for example
`problem.direction is 'smaller'; allowed: higher, lower.`

Which fields you may settle yourself:

- `problem.image`: pass `--image-repo` when you write the folder, or set `source.image_repo` in `experiment.yaml`.
- `problem.dependencies`, `problem.run_command`, `problem.editable`, `problem.timeout_seconds`: settle them when the
  repo's own files state the value plainly, and give the file and line as the source. When the candidates differ in
  ways that change what is run, ask the user.
- `problem.metric` and `problem.direction`: do not settle these from your own reading. Quote the sentence you would
  rely on, with its file and line, and let the user confirm. A wrong direction makes the run optimise the opposite of
  what the user wants, and nothing later catches it, because `check` compares the evaluator with the repo and has no
  way to know the user's goal.
- `problem.data`: the reason says where the task expects its data. Ask the user, because the answer is usually a
  command to run when the image is built, and that command downloads something.
- A reason that says "run c3-scaffold on the repo again with --force": settle it by writing the folder again with
  other flags. An edit of `experiment.yaml` does not settle it.

Do not edit `swarm.yaml`, `evaluator.yaml`, `judge/` or `starter/TASK.md`. `compile` overwrites them, and the first
step of `check` fails when one differs from what `experiment.yaml` gives. Do not edit a field whose reason says that
the tool wrote it, such as `problem.private_applied`.

The user can also change the loop in `experiment.yaml`, for example the number of agents or what the agents see.
Some block values only work together. `compile` then exits with 2 and prints one sentence for each broken rule, for
example `start_from last_kept needs keep if_better, but keep is all.` Change the blocks until it accepts them;
`README.md` lists the blocks and what each value does.

## Check the folder

When the folder has an `image/` folder, build the image with the command that `REPORT.md` prints:

    docker build -t <image> <folder>/image

The build installs the task's dependencies from the network. For a Karpathy-style task with a prepare command it also
runs that command, which is code from the repo, inside the build container. Tell the user before you build an image
for a repo that neither of you has read.

Then:

    uv run c3-scaffold check --local <folder>

`check` needs Docker and a c3 login (`c3 whoami`). It runs the repo's own evaluator twice and the generated one once
on the starter, each in a container with no network and a read-only file system. It prints one line for each of its
five steps and then the verdict:

| Verdict | Exit code | What you do |
|---|---|---|
| `ready, image not pushed` | 0 | the best result this procedure reaches. Go to [Stop and report](#stop-and-report) |
| `ready` | 0 | the image is already in its registry. Report |
| a verdict with `score noisy, please compare` | 0 | the repo's own two runs differ. Show the user all three scores from the `score` line and let them judge |
| a verdict with `score not compared` | 0 | the task needs a GPU and this machine has none. Say that the evaluator was not compared with the repo's |
| `not ready` | 1 | read the step that says `failed`. The steps after it were not run |

What a failed step usually means:

- `unresolved fields`: a field is unresolved, or `experiment.yaml` changed since the last `compile`. Settle the field
  or run `compile`.
- `c3 dry run`: c3 refuses `swarm.yaml`. This should not happen for a folder that `compile` accepted, so report the
  line as a bug in the tool.
- `hardware`: the name is not in `c3 list --all --json`. The line lists the valid classes.
- `image`: the image is not on this machine (with `--local`) or not in its registry. The line gives the command.
- `score`: the generated evaluator does not give the starter the repo's score, or one of them gave no score. Show the
  user the line. Do not change the adapter in the folder to make the scores agree.

`check` exits with 2 when the folder has no `experiment.yaml`, or when the loop blocks in it conflict.

## Stop and report

Stop here. Do not run `docker push`, `c3 secret set` or `c3 swarm start` unless the user tells you to run that command
in so many words. The first publishes the image, the second stores their key, and the third starts a paid run.
`REPORT.md` lists these commands in order under "Next steps" for the user.

Tell the user:

- the folder and the verdict, with the `score` line;
- the metric, the direction, the editable files and the timeout, each with its status and source;
- every field that you or they settled by hand, and what it was before;
- the dropped settings and the known gaps that `REPORT.md` lists for this task;
- any step you did not run, and why.

If the user then asks you to start the run, `check` without `--local` must give a verdict that begins with "ready"
first, because only that run finds the image in its registry.
