# Sources of the repo fixtures

Each folder under `tests/fixtures/repos/<repo>/` keeps the repo's own layout, so that folder stands for the repo root.
The files are copied unchanged, so line numbers in tests match the originals.

## openevolve

- Repo: https://github.com/algorithmicsuperintelligence/openevolve
- Commit: `3bbae63ca87276e072eef475fbd13a38d9cc3ae0`
- Copied paths:
  - `examples/circle_packing/best_program.py`
  - `examples/circle_packing/config_phase_1.yaml`
  - `examples/circle_packing/config_phase_1_anthropic.yaml`
  - `examples/circle_packing/config_phase_2.yaml`
  - `examples/circle_packing/config_phase_2_anthropic.yaml`
  - `examples/circle_packing/evaluator.py`
  - `examples/circle_packing/initial_program.py`
  - `examples/circle_packing/requirements.txt`
  - `examples/rust_adaptive_sort/config.yaml`
  - `examples/rust_adaptive_sort/evaluator.py`
  - `examples/rust_adaptive_sort/initial_program.rs`
  - `examples/rust_adaptive_sort/requirements.txt`

## Karpathy-style repos

Each folder is named `<owner>_<repo>` and keeps that repo's layout. It holds `program.md` and the files that the
reader's rules need to exist or to read: the editable files, the protected Python files (for the `cuda` and `data`
rules) and `pyproject.toml` where there is one. `uv.lock` is left out everywhere. Every file was fetched from
`https://raw.githubusercontent.com/<owner>/<repo>/<commit>/<path>` and is unchanged; no file is a stand-in.

| Folder | Repo | Commit | Copied paths |
|---|---|---|---|
| `karpathy_autoresearch` | https://github.com/karpathy/autoresearch | `228791fb499afffb54b46200aca536f79142f117` | `program.md`, `train.py`, `prepare.py`, `pyproject.toml` |
| `marketcalls_emacrossover-autoresearch` | https://github.com/marketcalls/emacrossover-autoresearch | `36dde14b7de61138066b6701c5339c7cfdc2ccda` | `program.md`, `strategy.py`, `prepare.py` |
| `jellyheadandrew_autoresearch-robotics` | https://github.com/jellyheadandrew/autoresearch-robotics | `ff30cc481af9343b9c96f448b5ed72b75bfcd562` | `program.md`, `train.py`, `prepare.py`, `evaluate.py`, `pyproject.toml` |
| `pmocz_gs_autoresearch` | https://github.com/pmocz/gs_autoresearch | `2de1fd0e002eee263f434a3b754739399dbf9392` | `program.md`, `optimize.py` |
| `alif-munim_autosae` | https://github.com/alif-munim/autosae | `4b2a5f0ae384129f6dde7aaf76236767c6380729` | `program.md`, `train_sae.py`, `prepare_sae.py`, `pyproject.toml` |
| `ethanhe42_nanoRL` | https://github.com/ethanhe42/nanoRL | `9d41a817eb483878aa4aafd152043e72198ca5e8` | `program.md`, `gsm8k_grpo.py`, `gsm8k_grpo_autoresearch.py`, `pyproject.toml` |
| `Rkcr7_autoresearch-sudoku` | https://github.com/Rkcr7/autoresearch-sudoku | `6572d08a00a1fb6938b0cc493d22772f8f903fed` | `src/program.md`, `src/solver.rs` |

## coral

- Repo: https://github.com/Human-Agent-Society/CORAL
- Commit: `0123dfb939b35228cf2c1fde224cd0561e727408`
- The folder `coral/` stands for the repo root, so that `workspace.repo_path: ./examples/circle_packing/seed` resolves
  from it. Binary files (`examples/mnist/seed/data/*.npz`, `examples/mnist/taskdata/answers/test_labels.npz`) are left
  out; the tests that need them write small binary stand-ins into a copy under `tmp_path`.
- Copied paths:
  - `examples/circle_packing/task.yaml`
  - `examples/circle_packing/litellm_config.yaml`
  - `examples/circle_packing/grader/pyproject.toml`
  - `examples/circle_packing/grader/src/circle_packing_grader/__init__.py`
  - `examples/circle_packing/grader/src/circle_packing_grader/grader.py`
  - `examples/circle_packing/seed/initial_program.py`
  - `examples/circle_packing/seed/opencode.json`
  - `examples/mnist/task.yaml`
  - `examples/mnist/task_codex.yaml`
  - `examples/mnist/grader/pyproject.toml`
  - `examples/mnist/grader/src/mnist_grader/__init__.py`
  - `examples/mnist/grader/src/mnist_grader/grader.py`
  - `examples/mnist/seed/solution.py`
