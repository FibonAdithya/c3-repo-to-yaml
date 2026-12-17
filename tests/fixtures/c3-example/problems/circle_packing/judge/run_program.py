"""Runs the submitted program as the unprivileged user and writes its packing as JSON (never pickle)."""
import importlib.util
import json
import sys

import numpy as np

program_path, out_path = sys.argv[1:3]
spec = importlib.util.spec_from_file_location("program", program_path)
program = importlib.util.module_from_spec(spec)
spec.loader.exec_module(program)
centers, radii, sum_radii = program.run_packing()
with open(out_path, "w") as handle:
    json.dump({"centers": np.asarray(centers, dtype=float).tolist(), "radii": np.asarray(radii, dtype=float).tolist(),
               "sum_radii": float(sum_radii)}, handle)
