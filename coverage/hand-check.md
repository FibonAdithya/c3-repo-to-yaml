# Hand check of the Karpathy-style values the rules accept

A wrong metric or direction would make a paid run optimise the wrong thing, so we checked by hand every Karpathy-style
candidate for which the rules read both. For each one we read the whole `program.md` at the pinned commit and wrote
down which metric the author wants optimised and in which direction, before comparing it with the reader's value. We
read 12 of the files line by line. The other 9 are near-copies of `karpathy/autoresearch`'s `program.md`, so we read
the original once and then the diff of each copy against it. Our terminal cut lines longer than 250 to 400 characters,
so we then read the rest of each of the 105 lines longer than 250 characters in the 21 files separately; none of them
changed a verdict. We checked the run command and the editable files of the same candidates in the same reading, and
quote the line that each value comes from. The records are those of
`coverage/records.json`, from the run of 2026-12-18 described in `coverage/table.md`.

## Result

| what | accepted by the rules | wrong before | wrong after |
| --- | ---: | ---: | ---: |
| metric and direction | 21 | 0 | 0 |
| run command (`read`) | 18 | 0 | 0 |
| editable files (`read`) | 18 | 0 | 0 |

We found no wrong value, so the hand check led to no change of a rule, and "after" equals "before". Two of the
accepted files are copies of Karpathy's `program.md` in repos that now hold a different task, so the file is left over
from an earlier use of the repo (`haozhu233/flashscenic`, and `umi008/autoresearch-trading`, whose sample names
`old_program.md`). The values are right for the text of those files. However, neither repo holds the `train.py` that the file names, so the editable field is
unresolved in both, and the folder would not be ready.

The two rule fixes made before this run (a pipe into `tee` counts as a run command, and `uv run` must be followed by
Python or a `.py` file) changed one value over the 38 candidates. We compared the readers of commit `eb6beeb` and of
this commit on the same files. In `MisreadableMind/autoresearch-memory` the start-up command
`claude -p ... | tee experiment.log` now counts as a second command beside `uv run prepare.py`, so the run command is
unresolved. The earlier value `uv run prepare.py` was right, so here the `tee` rule turns a right value into an
unresolved one. No candidate in the sample runs `uv run` with a program other than Python.

## Each accepted candidate

### karpathy/autoresearch at `228791fb499a`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:33`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: The goal sentence asks for the lowest val_bpb, the loop keeps a commit when val_bpb improved (lower), and the run is `uv run train.py > run.log 2>&1`; the agent edits only train.py. val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:99`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:14`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### miolini/autoresearch-macos at `537c6e6d0ecf`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:33`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: a copy of karpathy/autoresearch's program.md; the parts that differ (we read them as a diff against the original) do not touch the goal (only the note about committing results.tsv is removed). val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:99`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:14`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### jsegov/autoresearch-win-rtx at `a4123c6e5c62`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:33`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: a copy of karpathy/autoresearch's program.md; the parts that differ (we read them as a diff against the original) do not touch the goal (only the note about committing results.tsv is removed). val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:99`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:14`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### mutable-state-inc/autoresearch-at-home at `d195e2fea7cf`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:35`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: a copy of karpathy/autoresearch's program.md; the parts that differ (we read them as a diff against the original) do not touch the goal; it adds a collaborative mode and greps five labels, and still keeps a commit when val_bpb improved. val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:104`, whose text is "5. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:15`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### mishig25/hf-autoresearch at `864f3542eff0`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:57`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: a copy of karpathy/autoresearch's program.md; the parts that differ (we read them as a diff against the original) do not touch the goal; it runs training on HF Jobs with `... train.py 2>&1 | tee run.log` and adds paper search, and keeps a commit when val_bpb improved (lower). val_bpb, lower.
- Metric and direction: **right**.
- Editable `train.py` from `program.md:50`, whose text is "- Modify `train.py` — this is the only file you edit. Everything is fair game: model architecture, optimizer, hyperparameters, training loop, batch size, model size, etc.": **right**.

### elementalcollision/autoresearch at `2ab680b86d4d`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:74`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: An Apple Silicon port with two training scripts (train.py, train_mlx.py). The goal sentence asks for the lowest val_bpb and the loop keeps a commit when val_bpb improved (lower). val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:132`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything)": **right**.

### artificialguybr/autoresearch-agents at `0c0e90455acc`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:33`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: Identical to karpathy/autoresearch's program.md. val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:99`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:14`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### trevin-creator/autoresearch-mlx at `766a25ff22af`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:35`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: a copy of karpathy/autoresearch's program.md; the parts that differ (we read them as a diff against the original) do not touch the goal; an MLX port with a 15-minute limit. val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:100`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:16`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### Hamza-Mos/praxlab at `d691c03857b6`

- Reader: metric `val_bpb`, direction `lower`, source `pretrain/program.md:55`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: A port to Modal: runs are `modal run modal_run.py > run.log 2>&1`. The goal sentence asks for the lowest val_bpb, and the best-practice list calls BPB the primary metric. val_bpb, lower.
- Metric and direction: **right**.
- Editable `train.py` from `pretrain/program.md:29`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### haozhu233/flashscenic at `e78d19b00e6d`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:33`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: Identical to karpathy/autoresearch's program.md, apart from the final newline. The repo itself holds a different project and no train.py, so the file is a copy that the repo's code does not use. As the file states it: val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:99`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right as the file states it (the repo holds no train.py)**.

### hwchase17/autoresearch-agents at `552fd6a1bd60`

- Reader: metric `overall_score`, direction `higher`, source `program.md:39`.
- That line: "**The goal is simple: get the highest `overall_score`.** Since the evaluation is fixed, you don't need to worry about the eval pipeline — it's always the same. Everything in `agent.py` is fair game. The only constraint is that the code runs without crashing and the agent returns valid responses matching the contract expected by `run_eval.py`."
- Our reading of the whole file: Improves an agent in agent.py against a LangSmith evaluation. The goal sentence asks for the highest overall_score and the loop keeps a commit when overall_score improved (higher). overall_score, higher.
- Metric and direction: **right**.
- Run command `python run_eval.py` from `program.md:28`, whose text is "Each experiment runs the agent against a fixed evaluation dataset using LangSmith. You launch it simply as: `python run_eval.py > eval.log 2>&1`.": **right**.
- Editable `agent.py` from `program.md:13`, whose text is "- `agent.py` — the file you modify. The agent implementation.": **right**.

### jellyheadandrew/autoresearch-robotics at `ff30cc481af9`

- Reader: metric `eval_success_rate`, direction `higher`, source `program.md:50`.
- That line: "**The goal is simple: get the highest eval_success_rate.** Since the time budget is fixed, you don't need to worry about training time — it's always 10 seconds. Everything in `train.py` is fair game."
- Our reading of the whole file: Robot learning with MuJoCo. The goal sentence asks for the highest eval_success_rate, and the DECIDE step keeps a commit when it is higher than the previous best. eval_success_rate, higher.
- Metric and direction: **right**.
- Run command `uv run train.py --headless` from `program.md:153`, whose text is "- Run: `uv run train.py --headless > run.log 2>&1`": **right**.
- Editable `train.py` from `program.md:19`, whose text is "- `train.py` — the file you modify. Policy architecture, SAC algorithm, hyperparameters, HER config.": **right**.

### marketcalls/emacrossover-autoresearch at `36dde14b7de6`

- Reader: metric `score`, direction `lower`, source `program.md:43`.
- That line: "The composite `score` (lower is better) combines distance from all three targets. Score = 0.0 means all targets met."
- Our reading of the whole file: A trading strategy with three targets; the composite `score` combines the distance from them, lower is better, 0.0 means all targets met, and the loop keeps a commit when score improved (lower). score, lower.
- Metric and direction: **right**.
- Run command `python prepare.py` from `program.md:130`, whose text is "4. Run the experiment: `source ../../venv/bin/activate && python prepare.py > run.log 2>&1`": **right**.
- Editable `strategy.py` from `program.md:14`, whose text is "- `strategy.py` — the file you modify. Indicators, entry/exit logic, filters, parameters.": **right**.

### meridian-online/finetype at `7e4eb8e32618`

- Reader: metric `val_accuracy`, direction `higher`, source `research/program.md:58`.
- That line: "**The goal is simple: get the highest val_accuracy.** Since the time budget is fixed at 10 minutes, you don't need to worry about training time — it's always 10 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: A column-type classifier. The goal sentence asks for the highest val_accuracy and the loop keeps a commit when val_accuracy improved (higher). val_accuracy, higher.
- Metric and direction: **right**.
- Run command `uv run train.py` from `research/program.md:123`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context).": **right**.
- Editable `train.py` from `research/program.md:13`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop, hyperparameters.": **right**.

### MisreadableMind/autoresearch-memory at `b015344242bf`

- Reader: metric `memory_score`, direction `higher`, source `program.md:47`.
- That line: "**The goal is simple: get the highest memory_score.** The metric is a 0-10 weighted average of relevance, correctness, completeness, and noise (inverted). Higher is better."
- Our reading of the whole file: A memory system judged by an LLM. The goal sentence asks for the highest memory_score, a 0-10 average where higher is better. memory_score, higher.
- Metric and direction: **right**.
- Editable `memory_system.py` from `program.md:28`, whose text is "- `memory_system.py` — the file you modify.": **right**.

### ottogin/auto-log-research at `85c69e659d1a`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:46`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time -- it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size."
- Our reading of the whole file: Karpathy's loop with extra analysis steps. The goal sentence asks for the lowest val_bpb and the current-best rule keeps lower val_bpb. val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:32`, whose text is "uv run train.py > run.log 2>&1": **right**.
- Editable `train.py` from `program.md:14`, whose text is "- `train.py` -- the file you modify. Model architecture, optimizer, training loop.": **right**.

### pmocz/gs_autoresearch at `2de1fd0e002e`

- Reader: metric `max_force`, direction `lower`, source `program.md:100`.
- That line: "The **primary metric is `max_force`** — lower is better."
- Our reading of the whole file: Tokamak coil design: minimise the maximum force on any coil while the plasma stays inside the wall. The primary metric is max_force, lower is better; wall_status must be ok, which is a condition and not the metric. max_force, lower.
- Metric and direction: **right**.
- Run command `python optimize.py` from `program.md:72`, whose text is "python optimize.py > run.log 2>&1": **right**.
- Editable `optimize.py` from `program.md:17`, whose text is "- `optimize.py` — the file you modify.": **right**.

### tonitangpotato/autoresearch-engram at `024f75ad434d`

- Reader: metric `val_bpb`, direction `lower`, source `program.md:33`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: a copy of karpathy/autoresearch's program.md; the parts that differ (we read them as a diff against the original) do not touch the goal (it records the baseline without re-running it). val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:99`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:14`, whose text is "- `train.py` — the file you modify. Model architecture, optimizer, training loop.": **right**.

### Tuesdayyy/autoresearch-yolo at `48fde7b01def`

- Reader: metric `mAP50-95`, direction `higher`, source `program.md:33`.
- That line: "**The goal is simple: get the highest mAP50-95.** Since the time budget is fixed, you don't need to worry about training time — it's always 10 minutes. Everything is fair game: change the model configuration, the optimizer, the hyperparameters, the batch size, the data augmentation. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: YOLO training. The goal sentence asks for the highest mAP50-95 and the loop keeps a commit when mAP50-95 improved (higher). mAP50-95, higher.
- Metric and direction: **right**.
- Run command `uv run train.py` from `program.md:107`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.py` from `program.md:14`, whose text is "- `train.py` — the file you modify. Model configuration, optimizer, training loop.": **right**.

### umi008/autoresearch-trading at `83223acba8df`

- Reader: metric `val_bpb`, direction `lower`, source `old_program.md:33`.
- That line: "**The goal is simple: get the lowest val_bpb.** Since the time budget is fixed, you don't need to worry about training time — it's always 5 minutes. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size. The only constraint is that the code runs without crashing and finishes within the time budget."
- Our reading of the whole file: old_program.md is identical to karpathy/autoresearch's program.md. The repo's current program.md is a trading task (maximise sharpe_wfv in strategy.py) and the repo holds no train.py, so old_program.md is left over from the repo's earlier task. The sample names old_program.md, and as that file states it: val_bpb, lower.
- Metric and direction: **right**.
- Run command `uv run train.py` from `old_program.md:99`, whose text is "4. Run the experiment: `uv run train.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right as the file states it (the repo holds no train.py)**.

### vivekvkashyap/autoresearch-rl at `e65002c3a743`

- Reader: metric `eval_score`, direction `higher`, source `program.md:34`.
- That line: "**The goal is simple: get the highest eval_score.** The eval_score is the average pass@1 across all evaluation environments (GSM8K, Hendrycks MATH). Higher is better. Since the time budget is fixed (10 minutes), everything is fair game."
- Our reading of the whole file: RL post-training configured in train.toml and run by `uv run run.py`. The goal sentence asks for the highest eval_score (average pass@1), higher is better. eval_score, higher.
- Metric and direction: **right**.
- Run command `uv run run.py` from `program.md:140`, whose text is "4. Run the experiment: `uv run run.py > run.log 2>&1` (redirect everything — do NOT use tee or let output flood your context)": **right**.
- Editable `train.toml` from `program.md:15`, whose text is "- `train.toml` — the file you modify. RL training configuration.": **right**.

## Unresolved candidates whose goal is clear to a human

These candidates have metric and direction unresolved, although a person reading the file can tell what the author
wants. They show what the rules miss. We list them without changing the rules, because each would need a looser
rule, and the owner decides whether to loosen it.

| repo | line | the sentence | metric and direction as we read them | why the rule misses it |
| --- | --- | --- | --- | --- |
| GuillaumeErhard/autoresearch-cifar10 | `program.md:33` | "**The goal is simple: get the highest test accuracy (best_test_acc).** Since the training time budget is fixed and the validation time is removed focus only on getting the best hyperparameters and training code setup. The first constraint is that the code runs without crashing and finishes within the time budget. The second is not to run the validation more than once per epoch" | best_test_acc, higher | the label follows in parentheses after "test accuracy", so the goal word binds "test" |
| joshuaisaact/auto-claude | `examples/lru-cache/program.md:33` | "**The goal: minimize METRIC (total ms for 20 iterations across all workloads).** Lower is better." | METRIC, lower | there is no grep command with a quoted pattern, so there is no label to bind |
| lee101/stock-prediction | `src/autoresearch_binance/program.md:48` | "**The goal: get the highest robust_score on holdout evaluation.**" | robust_score, higher | the label is followed by "on holdout evaluation", so it does not end its phrase |
| lfiaschi/bayesian-autoresearcher | `program.md:43` | "**The goal: maximize ELPD (via PSIS-LOO)** as the primary metric. ELPD doesn't need a validation split, uses all training data, and naturally penalizes complexity. Use \|dELPD\| > 2*dSE for significance testing. ATE HDI width serves as tiebreaker for equivalent models. The model must also pass convergence checks (r_hat < 1.01, ESS > 400, no divergences)." | elpd, higher | the sentence writes ELPD in capitals while the grep label is elpd, and a space stands between the label and the parenthesis after it |
| nikogamulin/enf-autoresearch | `program.md:40` | "**The goal: get the highest MRR (Mean Reciprocal Rank).** MRR = 1.0 means the correct date is always ranked #1 for every recording. Since the recordings are heavily compressed with low SNR, even MRR = 0.3 would be remarkable." | MRR (printed as METRIC), higher | the goal names MRR and the grep label is METRIC |
| paraschopra/autoresearch-sample-efficiency-macos | `program.md:34` | "**The goal is simple: get the lowest val_bpb given a fixed 10M token budget.** Every experiment sees the same 10M tokens in the same order (deterministic, first tokens from the dataset). The agent focuses on model/optimizer/regularization, not data selection. Everything is fair game: change the architecture, the optimizer, the hyperparameters, the batch size, the model size, the regularization. The only constraint is that the code runs without crashing and consumes exactly TOKEN_BUDGET tokens." | val_bpb, lower | the label is followed by "given a fixed 10M token budget", so it does not end its phrase |
| RittikaJ/autoresearch-experiments | `xml-generator/program.md:25` | "**The goal: get the highest score (closest to 1.0).**" | score, higher | a space stands between the label and the parenthesis that follows it |
| Jud/kokoro-coreml | `research/program.md:32` | "**The goal is simple: get the lowest p99.9 while keeping Corr >= 0.99.** p99.9 is the 99.9th percentile of \|CoreML - PyTorch\| sample differences — it measures the severity of the worst recurring artifacts. Correlation measures waveform shape. A change that improves one bucket but regresses another is not acceptable." | p99.9, lower, with Corr >= 0.99 as a condition | the grep pattern is WORST, which is not the metric's name |
| kannaka-labs/kannaka-memory | `research/program.md:51` | "**fitness** (LOWER IS BETTER) — composite of component scores, each 0-1 (higher=better)," | fitness, lower | there is no grep command with a quoted pattern |
| rungalileo/autoresearch-for-agents | `program.md:3` | "You are an autonomous prompt engineer. Your job is to iteratively improve a support agent's system prompt to maximize its evaluation score on a fixed test suite of tool-call scenarios." | overall_score ("its evaluation score"), higher | the goal sentence does not name the grep label overall_score |
