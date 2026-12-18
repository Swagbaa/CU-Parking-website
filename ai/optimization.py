"""AI direction 4 — OPTIMIZATION.

The booking recommender looks for the (start time, spot) pair with the lowest total cost:
    cost = price for the stay + walking cost (BFS distance) + inconvenience of moving
           away from the preferred start time
Infeasible pairs (spot already booked, or not allowed for this driver) cost infinity.
We use hill climbing with random restarts: from a random state, keep moving to the best
neighbour (start ±15 min, or the next nearer/farther spot) while it lowers the cost.
"""
import math
import random


def hill_climb(n_starts, n_spots, cost, restarts=40, seed=0):
    """Minimise cost(i, j) over i < n_starts, j < n_spots. Returns (best_cost, (i, j), evaluations)."""
    rng = random.Random(seed)
    seen = {}

    def f(s):
        if s not in seen:
            seen[s] = cost(*s)
        return seen[s]

    best = (math.inf, None)
    for _ in range(restarts):
        s = (rng.randrange(n_starts), rng.randrange(n_spots))
        while True:
            i, j = s
            neighbours = [(i + d, j) for d in (-1, 1) if 0 <= i + d < n_starts]
            neighbours += [(i, j + d) for d in (-1, 1) if 0 <= j + d < n_spots]
            nxt = min(neighbours, key=f, default=s)
            if f(nxt) >= f(s):
                break
            s = nxt
        if f(s) < best[0]:
            best = (f(s), s)
    return best[0], best[1], len(seen)


def brute_force(n_starts, n_spots, cost):
    """Exhaustive search; only used by the tests to check the hill climber."""
    return min((cost(i, j), (i, j)) for i in range(n_starts) for j in range(n_spots))
