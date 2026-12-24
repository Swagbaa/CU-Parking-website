#!/usr/bin/env python3
"""Campus Parking — university parking management web app.

Standard library only. Run:  python3 server.py   then open http://localhost:8000
"""
import hmac
import json
import mimetypes
import os
import random
import re
import secrets
import sqlite3
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timedelta
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import lot
import pricing
from ai import knowledge, ml, neural, nlp, optimization, search, uncertainty

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
# Railway mounts its persistent volume here; without one the database would vanish on every redeploy
DB_PATH = os.environ.get("PARKING_DB") or str(Path(os.environ.get("RAILWAY_VOLUME_MOUNT_PATH") or ROOT) / "parking.db")
POLICY = knowledge.POLICY
FMT = "%Y-%m-%dT%H:%M"
LOCK = threading.Lock()
DEMO = "--demo" in sys.argv or os.environ.get("PARKING_DEMO") == "1"  # enables the demo clock for presentations
CLOCK = {"offset": 0}  # demo clock, minutes ahead of real time
WALK_COST = 0.05       # GEL per grid step from the entrance
SHIFT_COST = 0.75      # GEL per hour away from the preferred start
MAX_BODY = 64 * 1024  # JSON only
STAFF_SESSION_S = 12 * 3600
LOGIN_WINDOW_S, LOGIN_MAX_FAILS = 15 * 60, 5
STAFF_SESSIONS = {}   # session token -> expiry (unix time); staff sign in again after a restart
LOGIN_FAILS = {}      # client IP -> times of recent failed sign-ins


def staff_password():
    """STAFF_PASSWORD from the environment, else a random one generated once into staff_password.txt."""
    if os.environ.get("STAFF_PASSWORD"):
        return os.environ["STAFF_PASSWORD"]
    f = ROOT / "staff_password.txt"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(12) + "\n")
        f.chmod(0o600)
    return f.read_text().strip()


class ApiError(Exception):
    def __init__(self, status, code, detail=None):
        super().__init__(code)
        self.status, self.code, self.detail = status, code, detail


def now():
    return (datetime.now() + timedelta(minutes=CLOCK["offset"])).replace(second=0, microsecond=0)


def iso(dt):
    return dt.strftime(FMT)


def parse_dt(s):
    try:
        return datetime.strptime(str(s)[:16], FMT)
    except ValueError:
        raise ApiError(400, "bad_input", "datetime")


def ceil15(dt):
    return dt + timedelta(minutes=(-dt.minute) % 15)


# ---------- database ----------

@contextmanager
def db():
    """Connection that commits on success, rolls back on error, and always closes."""
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


C_RENUMBER = [("C9", "C11"), ("C8", "C10"), ("C7", "C9"), ("C6", "C8"), ("C5", "C6"),
              ("C4", "C5"), ("C3", "C4"), ("C2", "C3")]


def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS reservations(
            id INTEGER PRIMARY KEY, token TEXT UNIQUE NOT NULL, owner TEXT NOT NULL, plate TEXT NOT NULL,
            role TEXT NOT NULL, ev INTEGER NOT NULL, disabled INTEGER NOT NULL, spot TEXT NOT NULL,
            start_at TEXT NOT NULL, end_at TEXT NOT NULL, price REAL NOT NULL, status TEXT NOT NULL,
            created_at TEXT NOT NULL, refund REAL DEFAULT 0, penalty REAL DEFAULT 0,
            arrival_at TEXT, arrival_diff INTEGER);
        CREATE TABLE IF NOT EXISTS sessions(
            id INTEGER PRIMARY KEY, plate TEXT NOT NULL, spot TEXT NOT NULL, reservation_id INTEGER,
            entry_at TEXT NOT NULL, exit_at TEXT, fee REAL DEFAULT 0, method TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
        """)
        if "ticket" not in {c["name"] for c in con.execute("PRAGMA table_info(sessions)")}:  # older databases
            con.execute("ALTER TABLE sessions ADD COLUMN ticket TEXT")
        if "sim" not in {c["name"] for c in con.execute("PRAGMA table_info(sessions)")}:
            con.execute("ALTER TABLE sessions ADD COLUMN sim INTEGER DEFAULT 0")  # 1 = simulated demo traffic
        for s in con.execute("SELECT id FROM sessions WHERE exit_at IS NULL AND reservation_id IS NULL AND ticket IS NULL").fetchall():
            con.execute("UPDATE sessions SET ticket=? WHERE id=?", (new_ticket(con), s["id"]))  # cars from before tickets
        version = con.execute("PRAGMA user_version").fetchone()[0]
        for table in ("reservations", "sessions"):
            if version < 1:  # C10 was removed when the bottom half became 9 + 9
                con.execute(f"UPDATE {table} SET spot='D9' WHERE spot='C10'")
            if version < 2:  # C's wide stalls became two each; renumber from the far end so ids never collide
                for old, new in C_RENUMBER:
                    con.execute(f"UPDATE {table} SET spot=? WHERE spot=?", (new, old))
        con.execute("PRAGMA user_version = 2")
        if not DEMO and not con.execute("SELECT 1 FROM sessions LIMIT 1").fetchone():
            seed(con)  # in demo mode the simulator fills the lot instead


def seed(con):
    """Demo data relative to the current time so the lot looks alive on first start."""
    rng, t = random.Random(11), now()
    regular = [s for s, v in lot.SPOTS.items() if v["category"] == "regular"]
    for spot in rng.sample(regular, 16):  # about half the lot taken
        con.execute("INSERT INTO sessions(plate, spot, entry_at, method, ticket, sim) VALUES ('',?,?,'ticket',?,1)",
                    (spot, iso(t - timedelta(minutes=rng.randint(20, 240))), new_ticket(con)))
    free = [s for s in regular if not con.execute("SELECT 1 FROM sessions WHERE spot=?", (s,)).fetchone()]
    plans = [(free[0], 40, 120), (free[1], -5, 90), (free[2], 180, 120), ("B8", 24 * 60 + 60, 180),
             ("C6", -2 * 24 * 60, 120, "completed"), ("C8", -24 * 60, 60, "no_show")]
    for i, (spot, start_in, dur, *status) in enumerate(plans):
        start = ceil15(t) + timedelta(minutes=start_in)
        st = status[0] if status else "booked"
        cat = lot.SPOTS[spot]["category"]
        price = pricing.price_for_interval(start, start + timedelta(minutes=dur), cat)
        con.execute("""INSERT INTO reservations(token, owner, plate, role, ev, disabled, spot, start_at, end_at, price,
                       status, created_at, refund) VALUES (?,?,?,?,0,0,?,?,?,?,?,?,?)""",
                    (secrets.token_hex(3).upper(), f"sim-{10 + i}", "", "vip" if cat == "vip" else "student", spot,
                     iso(start), iso(start + timedelta(minutes=dur)),
                     price, st, iso(start - timedelta(hours=rng.randint(2, 72))),
                     round(price * POLICY["no_show_refund"], 2) if st == "no_show" else 0))


def housekeeping(con):
    """Bookings whose grace period has passed become no-shows: half the price is refunded, half is kept."""
    if DEMO:
        simulate(con)
    cutoff = iso(now() - timedelta(minutes=POLICY["grace_min"]))
    con.execute("UPDATE reservations SET status='no_show', refund=ROUND(price * ?, 2) "
                "WHERE status='booked' AND start_at < ?",
                (POLICY["no_show_refund"], cutoff))


def spot_states(con, t=None):
    t = t or now()
    states = {sid: {"status": "reserved" if s["category"] == "special" else "free"} for sid, s in lot.SPOTS.items()}
    hold = iso(t + timedelta(minutes=POLICY["hold_before_min"]))
    for r in con.execute("SELECT id, spot, start_at FROM reservations WHERE status='booked' AND start_at <= ?", (hold,)):
        states[r["spot"]] = {"status": "reserved", "reservation": r["id"], "start": r["start_at"]}
    for s in con.execute("SELECT spot, entry_at FROM sessions WHERE exit_at IS NULL"):
        states[s["spot"]] = {"status": "occupied", "since": s["entry_at"]}
    return states


def counts(states):
    c = {"free": 0, "occupied": 0, "reserved": 0}
    for s in states.values():
        c[s["status"]] += 1
    return {**c, "total": len(states)}


def live(con):
    t = now()
    return (t.replace(minute=0), counts(spot_states(con))["occupied"] / len(lot.SPOTS))


def nearest_free(states, allowed):
    """SEARCH: BFS from the entrance to the closest free stall this driver may use."""
    def goal(c):
        sid = lot.BY_CELL[c]
        return states[sid]["status"] == "free" and lot.SPOTS[sid]["category"] in allowed
    found, path, _ = search.bfs(lot.LAYOUT, lot.ENTRANCE, goal)
    return (lot.BY_CELL[found], path) if found else (None, [])


DISTANCE = {lot.BY_CELL[c]: d for c, d in search.bfs(lot.LAYOUT, lot.ENTRANCE)[2].items() if c in lot.BY_CELL}


# ---------- profile & validation ----------

def get_profile(body):
    role = body.get("role", "guest")
    if role not in knowledge.ROLES:
        raise ApiError(400, "bad_input", "role")
    flag = lambda v: v in (True, 1, "1", "true")  # query strings arrive as text
    return {"role": role, "disabled": flag(body.get("disabled"))}


def busy_intervals(con, exclude_id=None):
    rows = con.execute("SELECT id, spot, owner, start_at, end_at FROM reservations WHERE status IN ('booked','active')")
    return [r for r in rows if r["id"] != exclude_id]


def spot_free_for(con, spot, start, end, busy=None, states=None):
    busy = busy if busy is not None else busy_intervals(con)
    states = states or spot_states(con)
    s, e = iso(start), iso(end)
    if any(b["spot"] == spot and b["start_at"] < e and s < b["end_at"] for b in busy):
        return False
    # a parked car has no known exit time: assume it may stay up to the hold window
    return not (states[spot]["status"] == "occupied" and start < now() + timedelta(minutes=POLICY["hold_before_min"]))


def policy_terms(start, price):
    return {**POLICY, "free_cancel_until": iso(start - timedelta(minutes=POLICY["free_cancel_min"])),
            "late_cancel_refund": round(price * POLICY["late_cancel_refund"], 2),  # GEL, overrides the policy share
            "no_show_refund": round(price * POLICY["no_show_refund"], 2),
            "arrive_by": iso(start + timedelta(minutes=POLICY["grace_min"]))}


# ---------- API: lot, pricing, recommendation ----------

def api_state(q, body, owner):
    with db() as con:
        housekeeping(con)
        states = spot_states(con)
    spots = [{**v, "status": states[k]["status"], "distance": DISTANCE[k]} for k, v in lot.SPOTS.items()]
    return {"now": iso(now()), "clock_offset": CLOCK["offset"], "demo": DEMO, "layout": lot.LAYOUT, "entrance": lot.ENTRANCE,
            "size_m": lot.SIZE_M, "spots": spots, "counts": counts(states), "policy": POLICY}


def api_nearest(q, body, owner):
    profile = get_profile(q)
    with db() as con:
        housekeeping(con)
        states = spot_states(con)
    allowed = knowledge.allowed_categories(profile)
    spot, path = nearest_free(states, allowed)
    return {"spot": spot, "path": path, "steps": len(path) - 1 if path else None}


def hour_table(day):
    start = datetime.combine(day, datetime.min.time())
    rows = []
    with db() as con:
        housekeeping(con)
        busy = busy_intervals(con)
        lv = live(con)
    n_regular = sum(1 for s in lot.SPOTS.values() if s["category"] == "regular")
    for h in range(24):
        t = start + timedelta(hours=h)
        s, e = iso(t), iso(t + timedelta(hours=1))
        booked = len({b["spot"] for b in busy if b["start_at"] < e and s < b["end_at"]
                      and lot.SPOTS[b["spot"]]["category"] == "regular"})
        mean, std = ml.forecast(t.weekday(), h)
        b = pricing.band(h)
        rows.append({"hour": h, "band": b[3], "band_ka": b[4], "base": b[2],
                     "multiplier": pricing.demand_multiplier(t, lv), "rate": pricing.hourly_rate(t, "regular", lv),
                     "occupancy": round(mean, 3), "occupancy_std": round(std, 3), "booked": booked,
                     "p_free": round(uncertainty.p_spot_free(n_regular - booked, mean, std), 3)})
    return rows


def api_pricing(q, body, owner):
    day = parse_dt((q.get("date") or iso(now())[:10]) + "T00:00").date()
    return {"date": day.isoformat(), "hours": hour_table(day), "categories": pricing.CATEGORY_MULT}


def recommend(profile, pref, duration, flex_h=3):
    """OPTIMIZATION: cheapest (start, stall) near the preferred time for this driver."""
    allowed = knowledge.allowed_categories(profile)
    first = max(pref - timedelta(hours=flex_h), ceil15(now()))
    starts, t = [], first
    while t <= pref + timedelta(hours=flex_h):
        starts.append(t)
        t += timedelta(minutes=15)
    spots = sorted((s for s in lot.SPOTS if lot.SPOTS[s]["category"] in allowed), key=DISTANCE.get)
    if not starts or not spots:
        return None
    with db() as con:
        housekeeping(con)
        busy, states, lv = busy_intervals(con), spot_states(con), live(con)
    span = timedelta(minutes=duration)
    prices = {}

    def price(i, cat):
        if (i, cat) not in prices:
            prices[i, cat] = pricing.price_for_interval(starts[i], starts[i] + span, cat, lv)
        return prices[i, cat]

    def cost(i, j):
        sid = spots[j]
        if not spot_free_for(None, sid, starts[i], starts[i] + span, busy, states):
            return float("inf")
        shift = abs((starts[i] - pref).total_seconds()) / 3600
        return price(i, lot.SPOTS[sid]["category"]) + WALK_COST * DISTANCE[sid] + SHIFT_COST * shift

    best, ij, evaluated = optimization.hill_climb(len(starts), len(spots), cost)
    if ij is None or best == float("inf"):
        return None
    i, j = ij
    sid, cat = spots[j], lot.SPOTS[spots[j]]["category"]
    at_pref = pricing.price_for_interval(max(pref, ceil15(now())), max(pref, ceil15(now())) + span, cat, lv)
    mean, std = ml.forecast(starts[i].weekday(), starts[i].hour)
    return {"spot": sid, "category": cat, "start": iso(starts[i]), "end": iso(starts[i] + span), "duration": duration,
            "price": price(i, cat), "distance": DISTANCE[sid], "cost": round(best, 2),
            "saving": round(max(0.0, at_pref - price(i, cat)), 2), "price_at_preferred": at_pref,
            "evaluated": evaluated, "search_space": len(starts) * len(spots),
            "p_free_walk_in": round(uncertainty.p_spot_free(
                sum(1 for s in lot.SPOTS.values() if s["category"] == "regular"), mean, std), 3)}


def api_recommend(q, body, owner):
    profile = get_profile(body)
    duration = int(body.get("duration", 120))
    if not 30 <= duration <= 720:
        raise ApiError(400, "bad_duration")
    rec = recommend(profile, parse_dt(body.get("start") or iso(now())), duration, int(body.get("flex_h", 3)))
    if not rec:
        raise ApiError(409, "no_spot")
    return rec


def api_kb(q, body, owner):
    return knowledge.reasoning(get_profile(q))


# ---------- API: reservations ----------

def row_out(r, t=None):
    d = dict(r)
    t = t or now()
    start = parse_dt(d["start_at"])
    d.update(policy_terms(start, d["price"]))
    d["refund_if_cancelled"] = (d["price"] if t <= start - timedelta(minutes=POLICY["free_cancel_min"])
                                else round(d["price"] * POLICY["late_cancel_refund"], 2))
    d["reminder"] = d["status"] == "booked" and start - timedelta(minutes=POLICY["reminder_min"]) <= t
    d.pop("owner", None)
    return d


def api_reserve(q, body, owner):
    """Create a reservation, or with dry_run return the quote shown before payment."""
    profile = get_profile(body)
    spot = body.get("spot")
    if spot not in lot.SPOTS:
        raise ApiError(400, "bad_input", "spot")
    duration = int(body.get("duration", 0))
    if not 30 <= duration <= 720:
        raise ApiError(400, "bad_duration")
    start = parse_dt(body.get("start"))
    end = start + timedelta(minutes=duration)
    t = now()
    if start < t - timedelta(minutes=1) or start > t + timedelta(days=7):
        raise ApiError(400, "bad_start")
    cat = lot.SPOTS[spot]["category"]
    if cat not in knowledge.allowed_categories(profile):
        raise ApiError(403, "not_allowed", knowledge.reasoning(profile))
    with LOCK, db() as con:
        housekeeping(con)
        busy = busy_intervals(con)
        if not spot_free_for(con, spot, start, end, busy):
            raise ApiError(409, "spot_taken")
        if any(b["owner"] == owner and b["start_at"] < iso(end) and iso(start) < b["end_at"] for b in busy):
            raise ApiError(409, "overlap")  # one booking at a time per browser
        price = pricing.price_for_interval(start, end, cat, live(con))
        quote = {"spot": spot, "category": cat, "start_at": iso(start), "end_at": iso(end),
                 "price": price, **policy_terms(start, price)}
        if body.get("dry_run"):
            return quote
        token = secrets.token_hex(3).upper()
        while con.execute("SELECT 1 FROM reservations WHERE token=?", (token,)).fetchone():
            token = secrets.token_hex(3).upper()
        cur = con.execute("""INSERT INTO reservations(token, owner, plate, role, ev, disabled, spot, start_at, end_at,
                             price, status, created_at) VALUES (?,?,'',?,?,?,?,?,?,?,'booked',?)""",
                          (token, owner, profile["role"], 0, profile["disabled"], spot,  # ev column kept for old databases
                           iso(start), iso(end), price, iso(t)))
        return row_out(con.execute("SELECT * FROM reservations WHERE id=?", (cur.lastrowid,)).fetchone())


def api_my(q, body, owner):
    with db() as con:
        housekeeping(con)
        rows = con.execute("SELECT * FROM reservations WHERE owner=? ORDER BY start_at DESC LIMIT 50", (owner,))
        t = now()
        return {"now": iso(t), "reservations": [row_out(r, t) for r in rows]}


def api_cancel(q, body, owner, rid):
    with LOCK, db() as con:
        housekeeping(con)
        r = con.execute("SELECT * FROM reservations WHERE id=? AND owner=?", (rid, owner)).fetchone()
        if not r:
            raise ApiError(404, "not_found")
        if r["status"] != "booked":
            raise ApiError(409, "cannot_cancel")
        refund = row_out(r)["refund_if_cancelled"]
        con.execute("UPDATE reservations SET status='cancelled', refund=? WHERE id=?", (refund, rid))
        return row_out(con.execute("SELECT * FROM reservations WHERE id=?", (rid,)).fetchone())


# ---------- API: gate (entry / exit) ----------

def find_booking(con, token):
    r = con.execute("SELECT * FROM reservations WHERE token=? AND status IN ('booked','active')", (token,)).fetchone()
    if not r:
        raise ApiError(404, "token_unknown")
    return r


def api_entry(q, body, owner):
    """With a booking code (typed or from the QR): check in that booking. Without one: print a ticket."""
    method = "qr" if body.get("method") == "qr" else "manual"
    token = str(body.get("token") or "").strip().upper()
    with LOCK, db() as con:
        housekeeping(con)
        r = find_booking(con, token) if token else None
        if r and r["status"] == "active":
            raise ApiError(409, "already_inside")
        t, states = now(), spot_states(con)
        if r:
            spot, path, moved = r["spot"], None, False
            if states[spot]["status"] == "occupied":  # previous driver overstayed: give the nearest allowed stall
                spot, path = nearest_free(states, knowledge.allowed_categories(dict(r)))
                moved = True
                if not spot:
                    raise ApiError(409, "lot_full")
            else:
                path = search.bfs(lot.LAYOUT, lot.ENTRANCE, lambda c: c == lot.cell(spot))[1]
            diff = check_in(con, r, spot, t, method)
            verdict = "early" if diff < -5 else "late" if diff > 5 else "on_time"
            return {"kind": "reservation", "spot": spot, "path": path, "moved": moved,
                    "reserved_start": r["start_at"], "arrival": iso(t), "diff_min": diff, "verdict": verdict}
        spot, path = nearest_free(states, knowledge.allowed_categories({"role": "guest"}))
        if not spot:
            raise ApiError(409, "lot_full")
        ticket = new_ticket(con)
        con.execute("INSERT INTO sessions(plate, spot, entry_at, method, ticket) VALUES ('',?,?,'ticket',?)",
                    (spot, iso(t), ticket))
        return {"kind": "walk_in", "spot": spot, "path": path, "arrival": iso(t), "ticket": ticket,
                "rate_now": pricing.hourly_rate(t, "regular", live(con))}


def check_in(con, r, spot, t, method):
    """Booked car enters: record arrival against the booked start. Returns minutes late (negative = early)."""
    diff = round((t - parse_dt(r["start_at"])).total_seconds() / 60)
    con.execute("UPDATE reservations SET status='active', arrival_at=?, arrival_diff=?, spot=? WHERE id=?",
                (iso(t), diff, spot, r["id"]))
    con.execute("INSERT INTO sessions(plate, spot, reservation_id, entry_at, method, sim) VALUES ('',?,?,?,?,?)",
                (spot, r["id"], iso(t), method, int(r["owner"].startswith("sim-"))))
    return diff


def new_ticket(con):
    """Number printed on the walk-in ticket; never the same as an open ticket or a booking code."""
    while True:
        code = secrets.token_hex(3).upper()
        if not con.execute("SELECT 1 FROM sessions WHERE ticket=? UNION SELECT 1 FROM reservations WHERE token=?",
                           (code, code)).fetchone():
            return code


def api_exit(q, body, owner):
    with LOCK, db() as con:
        housekeeping(con)
        token = str(body.get("token") or "").strip().upper()
        if not token:
            raise ApiError(400, "token_missing")
        s = con.execute("SELECT * FROM sessions WHERE ticket=? AND exit_at IS NULL", (token,)).fetchone()
        if not s:  # not a ticket: a booking code
            s = con.execute("SELECT * FROM sessions WHERE reservation_id=? AND exit_at IS NULL",
                            (find_booking(con, token)["id"],)).fetchone()
        if not s:
            raise ApiError(404, "not_inside")
        return close_session(con, s, now(), live(con))


def close_session(con, s, t, lv=None):
    """Car leaves at t: fee for time outside the booking (or the whole stay on a ticket), refund for unused time."""
    entry = parse_dt(s["entry_at"])
    cat = lot.SPOTS[s["spot"]]["category"]
    early = overstay = refund = 0.0
    unused_min = 0
    if s["reservation_id"]:
        r = con.execute("SELECT * FROM reservations WHERE id=?", (s["reservation_id"],)).fetchone()
        start, end = parse_dt(r["start_at"]), parse_dt(r["end_at"])
        # time outside the booking is charged at the normal hourly price, no fine
        early = pricing.price_for_interval(entry, min(t, start), cat, lv) if entry < start else 0.0
        overstay = pricing.price_for_interval(max(end, entry), t, cat, lv) if t > end else 0.0
        fee = round(early + overstay, 2)
        if t < end:  # left early: part of the unused booked time comes back
            unused = end - max(t, start)
            unused_min = round(unused.total_seconds() / 60)
            refund = round(r["price"] * POLICY["early_leave_refund"] * unused / (end - start), 2)
        con.execute("UPDATE reservations SET status='completed', refund=? WHERE id=?", (refund, r["id"]))
    else:
        fee = pricing.price_for_interval(entry, t, cat, lv)
    con.execute("UPDATE sessions SET exit_at=?, fee=? WHERE id=?", (iso(t), fee, s["id"]))
    return {"spot": s["spot"], "entry": s["entry_at"], "exit": iso(t),
            "minutes": round((t - entry).total_seconds() / 60), "fee": fee, "prepaid": bool(s["reservation_id"]),
            "early_fee": round(early, 2), "overstay_fee": round(overstay, 2),
            "refund": refund, "unused_min": unused_min, "ticket": s["ticket"]}



# ---------- demo mode: simulated traffic ----------

SIM_STEP = timedelta(minutes=15)
SIM_DRIVERS = 40      # simulated regulars who book ahead; the first 6 often don't show up, the first 3 are VIP
SIM_BACKFILL_H = 18   # on first start in demo mode, the lot already has the day behind it
SIM_KEEP_FREE = 6     # walk-ins leave a few regular stalls, so a live demo booking always finds one


def simulate(con, until=None):
    """Demo mode: keep a believable lot going between visits. Walk-ins come and go following the demand
    forecast, regulars book ahead, arrive a little early or late, leave early or overstay, and some never
    come. Only simulated rows are touched; real bookings and tickets are left alone."""
    until = until or now()
    row = con.execute("SELECT value FROM meta WHERE key='sim_until'").fetchone()
    if not row:
        start = ceil15(until - timedelta(hours=SIM_BACKFILL_H))
        # cars left from first-start demo data long ago would otherwise stay parked for days: they left that day
        old = random.Random(3)
        for c in con.execute("SELECT * FROM sessions WHERE exit_at IS NULL AND entry_at < ?",
                             (iso(until - timedelta(hours=12)),)).fetchall():
            close_session(con, c, parse_dt(c["entry_at"]) + timedelta(minutes=old.randint(60, 300)))
        if con.execute("INSERT OR IGNORE INTO meta VALUES ('sim_until', ?)", (iso(start),)).rowcount:
            sim_history(con, random.Random(7), start)
        row = con.execute("SELECT value FROM meta WHERE key='sim_until'").fetchone()
    last = max(parse_dt(row[0]), until - timedelta(hours=36))  # don't replay more than a day and a half
    steps = int((until - last) / SIM_STEP)
    if steps <= 0:  # also after the demo clock is reset: wait until real time catches up
        return
    if not con.execute("UPDATE meta SET value=? WHERE key='sim_until' AND value=?",
                       (iso(last + steps * SIM_STEP), row[0])).rowcount:
        return  # another request is simulating this stretch
    rng = random.Random(row[0])
    for i in range(1, steps + 1):
        sim_step(con, rng, last + i * SIM_STEP)


def sim_history(con, rng, before):
    """Two weeks of past bookings, so each simulated regular has a record (the no-show risk uses it)."""
    for _ in range(90):
        driver = rng.randrange(SIM_DRIVERS)
        day = (before - timedelta(days=rng.randint(1, 14))).replace(hour=0, minute=0, second=0, microsecond=0)
        start = day.replace(hour=rng.randint(8, 19), minute=rng.choice((0, 15, 30, 45)))
        end = start + timedelta(minutes=rng.choice((60, 90, 120, 180)))
        spot = rng.choice([sid for sid, v in lot.SPOTS.items() if v["category"] == "regular"])
        token, price = new_ticket(con), pricing.price_for_interval(start, end, "regular")
        no_show, arrive, _ = sim_habits({"token": token, "owner": f"sim-{driver}"})
        con.execute("""INSERT INTO reservations(token, owner, plate, role, ev, disabled, spot, start_at, end_at, price, status,
                       created_at, refund, arrival_at, arrival_diff) VALUES (?,?,'','student',0,0,?,?,?,?,?,?,?,?,?)""",
                    (token, f"sim-{driver}", spot, iso(start), iso(end), price, "no_show" if no_show else "completed",
                     iso(start - timedelta(hours=rng.randint(2, 48))), round(price * POLICY["no_show_refund"], 2) if no_show else 0,
                     None if no_show else iso(start + arrive), None if no_show else round(arrive.total_seconds() / 60)))


def sim_habits(r):
    """Fixed per booking: whether the driver comes, and how early/late they arrive and leave (minutes)."""
    h = random.Random(r["token"])
    flaky = int(r["owner"].split("-")[1]) < 6
    no_show = h.random() < (0.45 if flaky else 0.06)
    arrive = max(-25, min(POLICY["grace_min"] - 2, round(h.gauss(-4, 7))))
    leave = max(-45, min(40, round(h.gauss(-5, 15))))
    return no_show, timedelta(minutes=arrive), timedelta(minutes=leave)


def sim_step(con, rng, t):
    """One quarter hour ending at t."""
    open_ = con.execute("SELECT s.*, r.token, r.owner, r.end_at FROM sessions s LEFT JOIN reservations r "
                        "ON r.id = s.reservation_id WHERE s.exit_at IS NULL").fetchall()
    target = ml.forecast(t.weekday(), t.hour)[0] * len(lot.SPOTS)
    occupied = len(open_)
    for s in open_:  # departures
        if not s["sim"]:
            continue
        if s["reservation_id"]:
            when = parse_dt(s["end_at"]) + sim_habits(s)[2]
        elif t - parse_dt(s["entry_at"]) >= timedelta(minutes=30) and \
                rng.random() < (0.02 if t.hour < 6 else 0.12 if occupied > target else 0.06):
            when = t - timedelta(minutes=rng.randint(0, 14))
        else:
            continue
        if when <= t:
            close_session(con, s, max(when, parse_dt(s["entry_at"]) + timedelta(minutes=5)))
            occupied -= 1
    for r in con.execute("SELECT * FROM reservations WHERE status='booked' AND owner LIKE 'sim-%' AND start_at <= ?",
                         (iso(t + timedelta(minutes=30)),)).fetchall():  # booked arrivals
        no_show, arrive, _ = sim_habits(r)
        when = parse_dt(r["start_at"]) + arrive
        if no_show or when > t:
            continue  # a no-show is marked by housekeeping once the grace period ends
        states = spot_states(con, when)
        spot = r["spot"] if states[r["spot"]]["status"] != "occupied" else \
            nearest_free(states, knowledge.allowed_categories(dict(r)))[0]
        if spot:
            check_in(con, r, spot, when, rng.choice(("qr", "qr", "manual")))
            occupied += 1
    walk_ins = max(0, round((target - occupied) * 0.5 + rng.uniform(-0.6, 1.4)))
    for _ in range(walk_ins if t.hour >= 6 or rng.random() < 0.2 else 0):  # walk-ins, hardly any at night
        states = spot_states(con, t)
        free = sorted((sid for sid, st in states.items() if st["status"] == "free" and lot.SPOTS[sid]["category"] == "regular"),
                      key=DISTANCE.get)
        if len(free) <= SIM_KEEP_FREE:
            break
        spot = free[int(rng.random() ** 2 * len(free))]  # most park near the entrance, some walk further
        con.execute("INSERT INTO sessions(plate, spot, entry_at, method, ticket, sim) VALUES ('',?,?,'ticket',?,1)",
                    (spot, iso(t - timedelta(minutes=rng.randint(0, 14))), new_ticket(con)))
    if rng.random() < (0.45 if 8 <= t.hour < 22 else 0.08):  # someone books ahead
        sim_book(con, rng, t)
    if rng.random() < 0.012:  # someone cancels
        r = con.execute("SELECT id, start_at, price FROM reservations WHERE status='booked' AND owner LIKE 'sim-%' "
                        "AND start_at > ? ORDER BY RANDOM() LIMIT 1", (iso(t + timedelta(hours=1)),)).fetchone()
        if r:
            free_until = parse_dt(r["start_at"]) - timedelta(minutes=POLICY["free_cancel_min"])
            refund = r["price"] if t < free_until else round(r["price"] * POLICY["late_cancel_refund"], 2)
            con.execute("UPDATE reservations SET status='cancelled', refund=? WHERE id=?", (refund, r["id"]))


def sim_book(con, rng, t):
    driver = rng.randrange(SIM_DRIVERS)
    role = "vip" if driver < 3 else rng.choice(("student", "student", "student", "staff"))
    day = (t + timedelta(days=rng.choice((0, 0, 1, 1, 1, 2)))).replace(hour=0, minute=0, second=0, microsecond=0)
    start = day.replace(hour=rng.choice((8, 9, 9, 10, 11, 12, 13, 14, 15, 16, 16, 17, 17, 18, 19)), minute=rng.choice((0, 15, 30, 45)))
    if start < t + timedelta(minutes=45):
        return
    end = start + timedelta(minutes=rng.choice((60, 90, 120, 120, 180, 240)))
    allowed = knowledge.allowed_categories({"role": role})
    busy, states = busy_intervals(con), spot_states(con, t)
    spots = [sid for sid, v in lot.SPOTS.items() if v["category"] in allowed and spot_free_for(con, sid, start, end, busy, states)]
    if not spots:
        return
    spot = rng.choice(spots)
    con.execute("""INSERT INTO reservations(token, owner, plate, role, ev, disabled, spot, start_at, end_at, price,
                   status, created_at) VALUES (?,?,'',?,0,0,?,?,?,?,'booked',?)""",
                (new_ticket(con), f"sim-{driver}", role, spot, iso(start), iso(end),
                 pricing.price_for_interval(start, end, lot.SPOTS[spot]["category"]), iso(t - timedelta(minutes=rng.randint(0, 14)))))

# ---------- API: dashboard, clock, chat ----------

def api_dashboard(q, body, owner):
    t = now()
    today = iso(t)[:10]
    with db() as con:
        housekeeping(con)
        states = spot_states(con)
        upcoming = []
        for r in con.execute("SELECT * FROM reservations WHERE status='booked' ORDER BY start_at LIMIT 30"):
            past = con.execute("SELECT COUNT(*) n, SUM(status='no_show') ns FROM reservations WHERE owner=? AND id<>? "
                               "AND status IN ('completed','no_show')", (r["owner"], r["id"])).fetchone()
            start, end = parse_dt(r["start_at"]), parse_dt(r["end_at"])
            risk = neural.no_show_risk((start - parse_dt(r["created_at"])).total_seconds() / 3600, start.hour,
                                       start.weekday() >= 5, (past["ns"] or 0) / past["n"] if past["n"] else 0.0,
                                       (end - start).total_seconds() / 3600)
            upcoming.append({**row_out(r, t), "no_show_risk": round(risk, 3)})
        movements = [dict(m) for m in con.execute("SELECT s.*, COALESCE(s.ticket, r.token) code FROM sessions s "
                                                  "LEFT JOIN reservations r ON r.id = s.reservation_id "
                                                  "ORDER BY MAX(s.entry_at, COALESCE(s.exit_at, '')) DESC LIMIT 15")]
        res = con.execute("SELECT COALESCE(SUM(price - refund + penalty),0) v, SUM(status='no_show') ns, "
                          "SUM(status='cancelled') c FROM reservations WHERE substr(start_at,1,10)=?", (today,)).fetchone()
        fees = con.execute("SELECT COALESCE(SUM(fee),0) v FROM sessions WHERE substr(exit_at,1,10)=?", (today,)).fetchone()
        arrivals = [dict(a) for a in con.execute("SELECT spot, token, start_at, arrival_at, arrival_diff FROM reservations "
                                                 "WHERE arrival_at IS NOT NULL ORDER BY arrival_at DESC LIMIT 10")]
    mean, std = ml.forecast(t.weekday(), t.hour)
    return {"now": iso(t), "clock_offset": CLOCK["offset"], "demo": DEMO, "counts": counts(states),
            "spots": [{**v, **states[k]} for k, v in lot.SPOTS.items()], "layout": lot.LAYOUT, "entrance": lot.ENTRANCE,
            "revenue_today": round(res["v"] + fees["v"], 2), "no_shows_today": res["ns"] or 0,
            "cancelled_today": res["c"] or 0, "upcoming": upcoming, "movements": movements, "arrivals": arrivals,
            "forecast_now": {"mean": round(mean, 3), "std": round(std, 3),
                             "live": round(counts(states)["occupied"] / len(lot.SPOTS), 3)},
            "expected_no_shows": round(sum(u["no_show_risk"] for u in upcoming), 2), "nn_metrics": neural.METRICS}


def api_clock(q, body, owner):
    if not DEMO:  # moving time on a live site would expire real bookings
        raise ApiError(404, "not_found")
    if body.get("reset"):
        CLOCK["offset"] = 0
    else:
        CLOCK["offset"] = max(0, min(14 * 24 * 60, CLOCK["offset"] + int(body.get("add_minutes", 0))))
    return {"now": iso(now()), "clock_offset": CLOCK["offset"]}


def api_chat(q, body, owner):
    text = str(body.get("message", ""))[:500].strip()
    if not text:
        raise ApiError(400, "bad_input")
    profile = get_profile(body)

    def price(dt):
        with db() as con:
            lv = live(con)
        row = hour_table(dt.date())[dt.hour]
        return {**row, "rate": pricing.hourly_rate(dt, "regular", lv)}

    def counts_now():
        with db() as con:
            housekeeping(con)
            return counts(spot_states(con))

    svc = {"now": now, "policy": POLICY, "counts": counts_now, "price": price, "reasoning": knowledge.reasoning,
           "recommend": lambda when, dur: recommend(profile, when, dur, 2)}
    return nlp.respond(text, svc, profile)


ROUTES = {
    ("GET", "/api/state"): api_state, ("GET", "/api/nearest"): api_nearest, ("GET", "/api/pricing"): api_pricing,
    ("GET", "/api/kb"): api_kb, ("GET", "/api/my"): api_my, ("GET", "/api/dashboard"): api_dashboard,
    ("POST", "/api/recommend"): api_recommend, ("POST", "/api/reservations"): api_reserve,
    ("POST", "/api/gate/entry"): api_entry, ("POST", "/api/gate/exit"): api_exit,
    ("POST", "/api/clock"): api_clock, ("POST", "/api/chat"): api_chat,
}
CANCEL = re.compile(r"^/api/reservations/(\d+)/cancel$")
# operator-only: bookings, revenue and the demo clock. The gate is a public kiosk.
STAFF_ONLY = {("GET", "/api/dashboard"), ("POST", "/api/clock")}


class Handler(BaseHTTPRequestHandler):
    server_version = "CampusParking/1.0"

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def handle_request(self, method):
        url = urlparse(self.path)
        try:
            if not url.path.startswith("/api/"):
                return self.serve_static(url.path) if method == "GET" else self.send_json(405, {"error": "method"})
            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            owner = (self.headers.get("X-Owner") or "")[:64] or "anonymous"
            if (method, url.path) in STAFF_ONLY and not self.staff_session():
                raise ApiError(401, "staff_only")  # checked before reading the body
            if (method, url.path) == ("GET", "/api/staff"):
                return self.send_json(200, {"staff": bool(self.staff_session())})
            body = self.read_body() if method == "POST" else {}
            if (method, url.path) == ("POST", "/api/staff/login"):
                return self.staff_login(body)
            if (method, url.path) == ("POST", "/api/staff/logout"):
                return self.staff_logout()
            if m := CANCEL.match(url.path):
                if method != "POST":
                    raise ApiError(405, "method")
                return self.send_json(200, api_cancel(q, body, owner, int(m[1])))
            fn = ROUTES.get((method, url.path))
            if not fn:
                raise ApiError(404, "not_found")
            self.send_json(200, fn(q, body, owner))
        except ApiError as e:
            self.send_json(e.status, {"error": e.code, "detail": e.detail})
        except (ValueError, TypeError):
            self.send_json(400, {"error": "bad_input"})
        except Exception:
            traceback.print_exc()
            self.send_json(500, {"error": "server_error"})

    def staff_session(self):
        """The caller's staff session token if it is valid, else None."""
        cookie = SimpleCookie(self.headers.get("Cookie") or "").get("staff")
        token = cookie.value if cookie else ""
        with LOCK:
            ok = STAFF_SESSIONS.get(token, 0) > time.time()
        return token if ok else None

    def staff_login(self, body):
        # shortcut: limits by client IP; behind a reverse proxy every client shares the proxy's IP, read X-Forwarded-For then
        ip, t = self.client_address[0], time.time()
        with LOCK:
            fails = [f for f in LOGIN_FAILS.get(ip, []) if t - f < LOGIN_WINDOW_S]
            if len(fails) >= LOGIN_MAX_FAILS:
                raise ApiError(429, "too_many")
            if not hmac.compare_digest(str(body.get("password", "")).encode(), staff_password().encode()):
                LOGIN_FAILS[ip] = fails + [t]
                raise ApiError(401, "bad_password")
            LOGIN_FAILS.pop(ip, None)
            for k in [k for k, exp in STAFF_SESSIONS.items() if exp <= t]:
                del STAFF_SESSIONS[k]
            token = secrets.token_urlsafe(32)
            STAFF_SESSIONS[token] = t + STAFF_SESSION_S
        self.send_json(200, {"staff": True}, cookie=f"staff={token}; Max-Age={STAFF_SESSION_S}")

    def staff_logout(self):
        token = self.staff_session()
        with LOCK:
            STAFF_SESSIONS.pop(token, None)
        self.send_json(200, {"staff": False}, cookie="staff=; Max-Age=0")

    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_BODY:
            raise ApiError(413, "too_large")
        data = self.rfile.read(n) if n else b""
        try:
            body = json.loads(data or b"{}")
        except ValueError:
            raise ApiError(400, "bad_input")
        if not isinstance(body, dict):
            raise ApiError(400, "bad_input")
        return body

    def headers_common(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self' https://cdn.jsdelivr.net; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'")

    def send_json(self, status, obj, cookie=None):
        data = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if cookie:
            secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
            self.send_header("Set-Cookie", f"{cookie}; Path=/; HttpOnly; SameSite=Strict{secure}")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.headers_common()
        self.end_headers()
        self.wfile.write(data)

    def serve_static(self, path):
        f = (STATIC / (path.lstrip("/") or "index.html")).resolve()
        if not f.is_relative_to(STATIC.resolve()) or not f.is_file():
            f = STATIC / "index.html"  # single-page app: unknown paths get the app
        data = f.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", (mimetypes.guess_type(f.name)[0] or "application/octet-stream") +
                         ("; charset=utf-8" if f.suffix in (".html", ".css", ".js") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.headers_common()
        self.end_headers()
        self.wfile.write(data)


def main():
    init_db()
    port = int(os.environ.get("PORT", 8000))
    staff_password()
    print(f"Campus Parking running on http://localhost:{port}" + (" (demo mode: demo clock on)" if DEMO else ""))
    if not os.environ.get("STAFF_PASSWORD"):
        print(f"Staff password: see {ROOT / 'staff_password.txt'} (or set STAFF_PASSWORD)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
