#!/usr/bin/env python
"""
Usage: python optimize.py
"""

import time
import freegs
from freegs.machine import Coil, ShapedCoil, Wall, Machine
from freegs import optimise as opt

# ---------------------------------------------------------------------------
# Hyperparameters (edit these — this is the only section you should modify)
# ---------------------------------------------------------------------------

# Grid resolution (lower = faster solves, less accurate)
NX = 65         # Radial grid points
NY = 65         # Vertical grid points

# Coil positions — these are what the agent tunes across runs.
# P1L and P1U are rectangular "shaped" coils defined by four corner points (R, Z).
# P2L and P2U are point coils defined by (R, Z).
P1L_CORNERS = [(0.95, -1.15), (0.95, -1.05), (1.05, -1.05), (1.05, -1.15)]
P1U_CORNERS = [(0.95,  1.15), (0.95,  1.05), (1.05,  1.05), (1.05,  1.15)]
P2L = (1.75, -0.6)   # (R, Z)
P2U = (1.75,  0.6)   # (R, Z)

# Wall vertices (R, Z) — do not change unless you know what you're doing
WALL_R = [0.75, 0.75, 1.5, 1.8, 1.8, 1.5]
WALL_Z = [-0.85, 0.85, 0.85, 0.25, -0.25, -0.85]

# Plasma parameters
PAXIS = 1e3     # Plasma pressure on axis [Pascals]
IP = 2e5        # Plasma current [Amps]
VACUUM_F = 2.0  # Vacuum f = R * Bt

# X-point and isoflux constraint locations
XPOINTS = [
    (1.1, -0.6),
    (1.1,  0.6),
]
ISOFLUX = [
    (1.1, -0.6, 1.1, 0.6),
    (1.7,  0.0, 0.84, 0.0),
]

# ---------------------------------------------------------------------------
# Fixed: build machine, solve, report  (do not modify)
# ---------------------------------------------------------------------------

t_start = time.time()

tokamak = Machine(
    coils=[
        ("P1L", ShapedCoil(P1L_CORNERS)),
        ("P1U", ShapedCoil(P1U_CORNERS)),
        ("P2L", Coil(*P2L)),
        ("P2U", Coil(*P2U)),
    ],
    wall=Wall(WALL_R, WALL_Z),
)

eq = freegs.Equilibrium(
    tokamak=tokamak,
    Rmin=0.1, Rmax=2.0,
    Zmin=-1.0, Zmax=1.0,
    nx=NX, ny=NY,
    boundary=freegs.boundary.freeBoundaryHagenow,
)

profiles = freegs.jtor.ConstrainPaxisIp(eq, PAXIS, IP, VACUUM_F)

constrain = freegs.control.constrain(
    xpoints=XPOINTS, isoflux=ISOFLUX, gamma=1e-17
)

freegs.solve(eq, profiles, constrain)

t_end = time.time()

max_force   = opt.max_coil_force(eq)
wall_status = "ok" if opt.no_wall_intersection(eq) == 0.0 else "wall_intersect"

print("---")
print(f"max_force:    {max_force:.6e}")
print(f"wall_status:  {wall_status}")
print(f"wall_seconds: {t_end - t_start:.1f}")
print(f"NX:           {NX}")
print(f"NY:           {NY}")
