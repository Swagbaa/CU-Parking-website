"""Hourly tariffs: time-of-day band × demand multiplier (ML forecast, live occupancy) × spot category."""
from datetime import timedelta

from ai import ml

BANDS = [  # (from hour, to hour, base GEL/h, name en, name ka)
    (0, 8, 1.00, "night", "ღამის"),
    (8, 12, 2.00, "morning", "დილის"),
    (12, 16, 2.50, "day", "დღის"),
    (16, 20, 3.50, "peak", "პიკის"),
    (20, 24, 1.50, "evening", "საღამოს"),
]
CATEGORY_MULT = {"regular": 1.0, "ev": 1.2, "disabled": 0.5, "vip": 2.0}


def band(hour):
    return next(b for b in BANDS if b[0] <= hour < b[1])


def demand_multiplier(dt, live=None):
    """0.8× when the lot is forecast empty, up to 1.5× when full. live = (hour start, occupied share now)
    blends real-time supply into the current hour's demand."""
    occ = ml.forecast(dt.weekday(), dt.hour)[0]
    if live and dt.replace(minute=0, second=0, microsecond=0) == live[0]:
        occ = (occ + live[1]) / 2
    return round(0.8 + 0.7 * occ, 2)


def hourly_rate(dt, category="regular", live=None):
    return round(band(dt.hour)[2] * demand_multiplier(dt, live) * CATEGORY_MULT[category], 2)


def price_for_interval(start, end, category="regular", live=None):
    """Sum the hourly rates over [start, end), pro-rated to the minute."""
    total, t = 0.0, start
    while t < end:
        nxt = min(end, t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        total += hourly_rate(t, category, live) * (nxt - t).total_seconds() / 3600
        t = nxt
    return round(total, 2)
