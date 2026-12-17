# Circle packing, n = 26

Place 26 non-overlapping circles inside the unit square [0, 1] x [0, 1] so that the **sum of their
radii is as large as possible**. This is OpenEvolve's `circle_packing` example; AlphaEvolve reports a
sum of about 2.635. The starter scores about 0.96.

## What to edit

`initial_program.py`. Only that file is submitted. Change anything between `# EVOLVE-BLOCK-START`
and `# EVOLVE-BLOCK-END`; keep `run_packing()` (below the block) working: it must return
`(centers, radii, sum_radii)` with `centers` of shape (26, 2) and `radii` of shape (26,).

## How it is scored (higher is better)

The judge imports your file, calls `run_packing()` once, and checks the packing exactly as
OpenEvolve's evaluator does:

- no NaN, no negative radius, shapes (26, 2) and (26,);
- every circle inside the square: `x - r >= -1e-6`, `x + r <= 1 + 1e-6` (same for y);
- no overlap: for every pair, `dist(ci, cj) >= ri + rj - 1e-6`.

Score = `sum(radii)` (computed by the judge from your radii) if valid, **0 if invalid**.

## Limits

- `run_packing()` must finish within **120 seconds** (2 CPU cores, 2 GiB memory), or the score is 0.
- Python 3.12 with numpy 2.2 and scipy 1.15 only. No network.
- The result should be deterministic (seed any randomness); end-of-run re-runs must reproduce the score.

## Submitting

Submit `initial_program.py` and nothing else: `swarm submit initial_program.py "what you changed"`. Only it is scored, kept as a version and copied
between agents; everything else in your workspace stays yours.
