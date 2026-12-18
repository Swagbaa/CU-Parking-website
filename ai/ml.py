"""AI direction 5 — MACHINE LEARNING.

k-nearest-neighbours regression learns the lot's occupancy pattern (share of spots taken)
from past observations and forecasts it for any weekday and hour. The forecast is the
"demand" input of dynamic pricing, and its spread (std of the neighbours) feeds the
uncertainty module.

shortcut: the history is synthetic (8 weeks shaped like a real campus: peak 16:00-20:00,
quiet weekends); feed it real hourly counts from the sessions table once there are weeks of them.
"""
import math
import random

CURVE = [0.03, 0.02, 0.02, 0.02, 0.03, 0.05, 0.10, 0.25, 0.45, 0.55, 0.60, 0.62,
         0.60, 0.58, 0.62, 0.72, 0.88, 0.95, 0.97, 0.93, 0.70, 0.45, 0.25, 0.10]
DAY_FACTOR = [1.0, 1.0, 1.0, 1.0, 0.9, 0.45, 0.3]  # Mon..Sun


def synthetic_history(weeks=8, seed=7):
    rng = random.Random(seed)
    rows = []
    for _ in range(weeks):
        for dow in range(7):
            for h in range(24):
                occ = CURVE[h] * DAY_FACTOR[dow] + rng.gauss(0, 0.05)
                rows.append((dow, h, min(1.0, max(0.0, occ))))
    return rows


def features(dow, hour):
    # cyclic encodings so 23:00 is close to 00:00 and Sunday close to Monday
    a, b = 2 * math.pi * hour / 24, 2 * math.pi * dow / 7
    return (math.sin(a), math.cos(a), 0.6 * math.sin(b), 0.6 * math.cos(b))


class KNNRegressor:
    def __init__(self, k=12):
        self.k = k

    def fit(self, X, y):
        self.X, self.y = list(X), list(y)
        return self

    def predict(self, x):
        """Return (mean, std) of the k most similar training samples."""
        near = sorted(range(len(self.X)), key=lambda i: math.dist(self.X[i], x))[: self.k]
        vals = [self.y[i] for i in near]
        mean = sum(vals) / len(vals)
        return mean, math.sqrt(sum((v - mean) ** 2 for v in vals) / len(vals))


_history = synthetic_history()
MODEL = KNNRegressor().fit([features(d, h) for d, h, _ in _history], [o for _, _, o in _history])
_cache = {}


def forecast(dow, hour):
    """Predicted occupancy share (mean, std) for weekday 0=Mon and hour 0-23."""
    key = (dow, hour)
    if key not in _cache:
        _cache[key] = MODEL.predict(features(dow, hour))
    return _cache[key]
