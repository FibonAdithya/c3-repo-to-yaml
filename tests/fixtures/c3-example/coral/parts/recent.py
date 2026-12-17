"""Ranking agents by their recent scores. `objectives` (the problem's) is filled in by the controller, and `Scores`
(the swarm's comparisons over them, v1/scores.py) is provided by the runner."""


def best_recent(scores, among, window=20, k=2, objectives=None):
    """The k agents of `among` (agent ids) whose best score over their own last `window` attempts ranks highest
    (over every objective, each the way it improves), the agent id breaking a tie. `scores` are store items with `by`
    (the agent) and a score (none for an invalid attempt). Returns {agents}."""
    key = lambda s: Scores.key_of(s, objectives or {})
    best = {}
    for a in among:
        mine = [s for s in sorted(scores, key=lambda s: s["id"]) if s.get("by") == a][-int(window):]
        b = Scores.best([key(s) for s in mine])
        if b is not None:
            best[a] = key(mine[b])
    rank = dict(zip(best, Scores.ranks(list(best.values()))))
    return {"agents": sorted(best, key=lambda a: (rank[a], a))[:int(k)]}
