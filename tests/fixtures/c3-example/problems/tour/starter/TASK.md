# A short tour

`solution.py` defines `tour(cities)`: given 200 cities as `[x, y]` points in the unit square, it returns the order to
visit them in, a list of the indices 0 to 199, each once. The tour returns to its first city at the end.

The score is how many cities the tour visits per unit of distance: 200 divided by the tour's length. So **a shorter
tour scores higher**. The cities are the same in every evaluation.

`tour()` has 5 seconds, one CPU core and Python 3.12 with no extra packages. The scoring machine may be slower than
yours, so leave a margin: a tour that takes longer is not scored.

Submit `solution.py`: `swarm submit solution.py "what you changed"`.
