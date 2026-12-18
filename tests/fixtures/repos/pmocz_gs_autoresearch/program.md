# gs_autoresearch

Autonomous optimization of a tokamak coil design using the freegs Grad-Shafranov solver.
The LLM researcher modifies `optimize.py` each iteration to find a better coil configuration.
**You are the optimizer** — each run is a single simulation; you pick the next design to try.

## Setup

To set up a new experiment session, work with the user to:

1. **Agree on a run tag**: propose a tag based on today's date (e.g. `apr29`).
   The branch `gs_autoresearch/<tag>` must not already exist.
2. **Create the branch**: `git checkout -b gs_autoresearch/<tag>` from current master.
   If no git repo exists yet, run `git init && git add optimize.py program.md && git commit -m "init"` first.
3. **Read the in-scope files**:
   - `program.md` — this file.
   - `optimize.py` — the file you modify.
4. **Initialize results.tsv**: create `results.tsv` with just the header row. The baseline will be recorded after the first run.
5. **Confirm and go**.

---

## The physics problem

We are optimizing the coil positions of a small test tokamak to **minimize the maximum mechanical
force on any coil**, while ensuring the plasma boundary (LCFS) does not intersect the vessel wall.

Each run solves a single MHD equilibrium via the Grad-Shafranov PDE (freegs). The coil currents
are determined automatically to satisfy the X-point and isoflux constraints. From the solved
equilibrium, the force on each coil is computed.

**You choose the coil geometry.** The key design variables in `optimize.py` are:

```
P1L_CORNERS  — four (R, Z) corner points of the lower inner coil (ShapedCoil)
P1U_CORNERS  — four (R, Z) corner points of the upper inner coil (ShapedCoil)
P2L          — (R, Z) of the lower outer coil (point Coil)
P2U          — (R, Z) of the upper outer coil (point Coil)
```

The wall vertices (`WALL_R`, `WALL_Z`) define the vessel boundary. The plasma boundary (LCFS)
must stay inside this wall — if it doesn't, `wall_status` will be `wall_intersect` and the
result does not count.

**Other tunable parameters:**

- `NX`, `NY` — grid resolution (lower = faster, less accurate)
- `PAXIS`, `IP`, `VACUUM_F` — plasma scenario
- `XPOINTS`, `ISOFLUX` — MHD constraint locations (X-points shape the plasma boundary)

---

## What you can and cannot change

**You CAN modify** `optimize.py`:
- Anything in the *Hyperparameters* section at the top.
- Coil positions: `P1L_CORNERS`, `P1U_CORNERS`, `P2L`, `P2U`.
- Grid resolution: `NX`, `NY`.
- Plasma parameters: `PAXIS`, `IP`, `VACUUM_F`.
- Constraint locations: `XPOINTS`, `ISOFLUX`.

**You CANNOT**:
- Modify the fixed section (machine construction, solve, result printing).
- Change the output format of the lines printed after `---` (these are parsed for results).
- Replace freegs with another solver or install new packages.

---

## Running an experiment

```bash
python optimize.py > run.log 2>&1
```

Extract results:
```bash
grep "^max_force:\|^wall_status:" run.log
```

If the grep is empty, the run crashed. Check:
```bash
tail -n 30 run.log
```

---

## Output format

A successful run prints after the `---` separator:

```
---
max_force:    1.234567e+05
wall_status:  ok
wall_seconds: 12.3
NX:           65
NY:           65
```

The **primary metric is `max_force`** — lower is better.
`wall_status` must be `ok` (not `wall_intersect`) for the result to count.

---

## Logging results

Record every run in `results.tsv` (tab-separated, no commas in descriptions).

Header and columns:

```
commit	max_force	wall_status	status	description
```

1. git commit hash (7 chars) — use `git rev-parse --short HEAD`
2. `max_force` value (e.g. `1.234567e+05`) — use `0.000000e+00` for crashes
3. `wall_status`: `ok` or `wall_intersect` — use `crash` for crashes
4. status: `keep`, `discard`, or `crash`
5. short description of what was tried

Example:
```
commit	max_force	wall_status	status	description
a1b2c3d	2.345678e+05	ok	keep	baseline
b2c3d4e	1.987654e+05	ok	keep	move P2L/P2U outward to R=1.9
c3d4e5f	2.400000e+05	ok	discard	move P2L/P2U inward to R=1.6 (worse)
d4e5f6g	1.800000e+05	wall_intersect	discard	P1L/P1U shifted down (plasma hits wall)
e5f6g7h	0.000000e+00	crash	crash	bad corner ordering (solver diverged)
```

Do NOT commit `results.tsv` — leave it untracked.

---

## The experiment loop

```
LOOP FOREVER:

1.  Read current git state (branch, last commit).
2.  Look at results.tsv: what has been tried, what improved, what patterns emerge?
3.  Form a hypothesis: what coil geometry change might reduce max_force?
    Ideas to explore:
    - Move P2L/P2U radially outward/inward
    - Move P2L/P2U vertically (closer to/farther from midplane)
    - Shift P1L/P1U corners to change the shaped coil footprint
    - Adjust XPOINTS to reshape the plasma boundary
    - Try a coarser grid (NX=NY=33) for faster iteration
    - Adjust PAXIS or IP to change the plasma scenario
    - Think about the physics: coils near the plasma experience larger forces;
      coils placed symmetrically reduce net hoop stress
4.  Edit optimize.py with the new coil geometry.
5.  git commit the change.
6.  Run: python optimize.py > run.log 2>&1
7.  Read results: grep "^max_force:\|^wall_status:" run.log
8.  If crash, read tail -n 30 run.log and fix or skip.
9.  Record results in results.tsv.
10. If max_force improved AND wall_status=ok → KEEP (advance branch).
    Otherwise → DISCARD (git reset --hard HEAD~1).
```

**NEVER STOP**. Once the loop starts, run autonomously until interrupted.
Each run takes ~10–60 seconds depending on grid size. Do not ask "should I continue?" — just keep going.

If you run out of obvious ideas:
- Re-read results.tsv and look for trends (which direction of movement helped?).
- Try combining two previously successful changes.
- Think about the physics more carefully: where is the force largest? Which coil dominates?
  Use the pattern from a prior good run as a starting point for finer search.
- Try a more radical geometry: move all four coils simultaneously.

**Timeout**: If a run exceeds 5 minutes, kill it (`Ctrl-C`) and treat as a crash.

**Simplicity criterion**: A small improvement that adds complexity is not worth it.
Equal result with simpler geometry? Keep it — simpler is better.
