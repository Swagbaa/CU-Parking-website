"""Self-checks for the AI modules and the booking rules. Run: python3 -m unittest tests -v"""
import http.client
import json
import os
import tempfile
import threading
import unittest
from datetime import timedelta
from http.server import ThreadingHTTPServer

os.environ["PARKING_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["STAFF_PASSWORD"] = "test-staff-pass"

import lot  # noqa: E402
import pricing  # noqa: E402
import server  # noqa: E402
from ai import knowledge, ml, neural, nlp, optimization, search, uncertainty  # noqa: E402


class AITests(unittest.TestCase):
    def test_bfs_finds_nearest_goal(self):
        _, path, dist = search.bfs(lot.LAYOUT, lot.ENTRANCE)
        spot_dist = {lot.BY_CELL[c]: d for c, d in dist.items() if c in lot.BY_CELL}
        target = min(spot_dist, key=spot_dist.get)
        found, path, _ = search.bfs(lot.LAYOUT, lot.ENTRANCE, lambda c: c in lot.BY_CELL)
        self.assertEqual(spot_dist[lot.BY_CELL[found]], spot_dist[target])
        self.assertEqual(path[0], lot.ENTRANCE)
        self.assertEqual(path[-1], found)
        self.assertEqual(len(lot.SPOTS), 45)
        zones = {z: sum(sid.startswith(z) for sid in lot.SPOTS) for z in "ABCD"}
        self.assertEqual(zones, {"A": 15, "B": 9, "C": 12, "D": 9})
        self.assertTrue(set(lot.SPECIAL) <= set(lot.SPOTS))
        self.assertFalse(any(lot.LAYOUT[r][c] == "s" for r, c in dist))  # never drives into half a wide stall

    def test_knowledge_base(self):
        self.assertEqual(knowledge.allowed_categories({"role": "student"}), {"regular"})
        self.assertEqual(knowledge.allowed_categories({"role": "vip", "disabled": True}), {"regular", "vip", "disabled"})
        for role in knowledge.ROLES:  # invited-guest spots are never open to any profile
            self.assertNotIn("special", knowledge.allowed_categories({"role": role, "disabled": True}))
        self.assertIn("disabled", knowledge.allowed_categories({"role": "guest", "disabled": True}))
        proof = knowledge.reasoning({"role": "staff"})["proofs"]["regular"]
        self.assertEqual(proof, ["role:staff → member:university", "member:university → may_park:regular"])

    def test_uncertainty(self):
        self.assertGreater(uncertainty.p_spot_free(12, 0.3, 0.05), 0.99)
        self.assertLess(uncertainty.p_spot_free(12, 0.97, 0.05), 0.9)
        self.assertEqual(uncertainty.p_spot_free(0, 0.5, 0.1), 0.0)
        # pmf sums to 1
        a, b = uncertainty.beta_params(0.6, 0.1)
        self.assertAlmostEqual(sum(uncertainty.betabinom_pmf(k, 10, a, b) for k in range(11)), 1.0, places=9)

    def test_hill_climb_matches_brute_force(self):
        cost = lambda i, j: (i - 7) ** 2 * 0.3 + abs(j - 4) + (float("inf") if (i, j) == (7, 4) else 0)
        best, ij, evaluated = optimization.hill_climb(20, 12, cost)
        self.assertAlmostEqual(best, optimization.brute_force(20, 12, cost)[0])
        self.assertLess(evaluated, 20 * 12)

    def test_ml_learns_peak(self):
        peak = ml.forecast(0, 18)[0]
        self.assertGreater(peak, ml.forecast(0, 3)[0] + 0.5)
        self.assertLess(ml.forecast(6, 18)[0], peak)  # Sunday quieter

    def test_neural_network_beats_baseline(self):
        self.assertLess(neural.METRICS["test_log_loss"], neural.METRICS["baseline_log_loss"])
        self.assertGreater(neural.no_show_risk(120, 8, False, 1.0, 1), neural.no_show_risk(2, 15, False, 0.0, 3))

    def test_nlp(self):
        cases = {"ხვალ 17 საათზე 2 საათით დამიჯავშნე": "book", "რა ღირს 18 საათზე?": "price",
                 "how many free spots?": "free", "how do I cancel": "cancel", "what if I am late": "late",
                 "what is the weather": "unknown", "გამარჯობა": "greet"}
        for text, intent in cases.items():
            self.assertEqual(nlp.classify(text)[0], intent, text)
        self.assertEqual(nlp.extract("tomorrow at 5pm for 2 hours"), {"day": 1, "time": (17, 0), "duration_h": 2.0})
        self.assertEqual(nlp.extract("17 საათზე 3 საათით")["time"], (17, 0))
        self.assertTrue(nlp.is_georgian("გამარჯობა"))

    def test_pricing_peak_costs_more(self):
        day = server.now().replace(hour=0, minute=0) + timedelta(days=(7 - server.now().weekday()))  # next Monday
        night = pricing.price_for_interval(day.replace(hour=2), day.replace(hour=4))
        peak = pricing.price_for_interval(day.replace(hour=17), day.replace(hour=19))
        self.assertGreater(peak, night * 3)
        hours = [day + timedelta(days=d, hours=h) for d in range(7) for h in range(24)]
        self.assertEqual(min(pricing.hourly_rate(t) for t in hours), 1.0)  # base 1 ₾/h
        self.assertEqual(max(pricing.hourly_rate(t, live=(t, 1.0)) for t in hours), 4.0)  # even a full lot: max 4 ₾/h
        self.assertEqual(max(pricing.hourly_rate(t, "vip", live=(t, 1.0)) for t in hours), 8.0)  # VIP up to 8 ₾/h
        self.assertAlmostEqual(pricing.price_for_interval(day.replace(hour=17), day.replace(hour=17, minute=30)),
                               pricing.hourly_rate(day.replace(hour=17)) / 2, places=2)


class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.init_db()

    def setUp(self):
        server.CLOCK["offset"] = 0

    def book(self, owner, plate, start_in_min, spot, duration=60):
        start = server.ceil15(server.now()) + timedelta(minutes=start_in_min)
        free = [s for s in lot.SPOTS if lot.SPOTS[s]["category"] == "regular"]
        return server.api_reserve({}, {"plate": plate, "role": "student", "spot": spot or free[0],
                                       "start": server.iso(start), "duration": duration}, owner)

    def free_regular_spot(self, start_in_min, duration=60):
        start = server.ceil15(server.now()) + timedelta(minutes=start_in_min)
        with server.db() as con:
            return next(s for s in lot.SPOTS if lot.SPOTS[s]["category"] == "regular"
                        and server.spot_free_for(con, s, start, start + timedelta(minutes=duration)))

    def test_cancel_refunds(self):
        r = self.book("u1", "AA-111-AA", 24 * 60, self.free_regular_spot(24 * 60))
        out = server.api_cancel({}, {}, "u1", r["id"])
        self.assertEqual((out["status"], out["refund"]), ("cancelled", r["price"]))
        r = self.book("u1", "AA-111-AA", 30, self.free_regular_spot(30))
        out = server.api_cancel({}, {}, "u1", r["id"])
        self.assertAlmostEqual(out["refund"], round(r["price"] * 0.5, 2))
        with self.assertRaises(server.ApiError):
            server.api_cancel({}, {}, "someone-else", r["id"])

    def test_double_booking_rejected_and_vip_needs_permission(self):
        spot = self.free_regular_spot(3 * 24 * 60)
        self.book("u2", "BB-222-BB", 3 * 24 * 60, spot)
        with self.assertRaises(server.ApiError) as e:
            self.book("u3", "CC-333-CC", 3 * 24 * 60, spot)
        self.assertEqual(e.exception.code, "spot_taken")
        with self.assertRaises(server.ApiError) as e:  # same browser, same time, another spot
            self.book("u2", "", 3 * 24 * 60, self.free_regular_spot(3 * 24 * 60))
        self.assertEqual(e.exception.code, "overlap")
        with self.assertRaises(server.ApiError) as e:
            self.book("u3", "CC-333-CC", 4 * 24 * 60, "B8")
        self.assertEqual(e.exception.code, "not_allowed")

    def test_no_show_after_grace(self):
        r = self.book("u4", "DD-444-DD", 2 * 24 * 60 + 60, self.free_regular_spot(2 * 24 * 60 + 60))
        server.CLOCK["offset"] = int((server.parse_dt(r["start_at"]) - server.now()).total_seconds() // 60) + 16
        mine = server.api_my({}, {}, "u4")["reservations"][0]
        self.assertEqual((mine["status"], mine["penalty"]), ("no_show", 0))
        self.assertAlmostEqual(mine["refund"], round(mine["price"] * 0.5, 2))  # half back, half kept

    def test_gate_late_arrival_and_exit(self):
        start_in = 5 * 24 * 60
        r = self.book("u5", "EE-555-EE", start_in, self.free_regular_spot(start_in))
        server.CLOCK["offset"] = int((server.parse_dt(r["start_at"]) - server.now()).total_seconds() // 60) + 10
        entry = server.api_entry({}, {"token": r["token"], "method": "qr"}, "gate")
        self.assertEqual((entry["kind"], entry["verdict"], entry["diff_min"]), ("reservation", "late", 10))
        with self.assertRaises(server.ApiError) as e:
            server.api_entry({}, {"token": r["token"]}, "gate")  # the same code can't let a second car in
        self.assertEqual(e.exception.code, "already_inside")
        server.CLOCK["offset"] += 60 + 30  # 40 min past the booked end
        out = server.api_exit({}, {"token": r["token"]}, "gate")
        self.assertTrue(out["prepaid"])
        self.assertGreater(out["overstay_fee"], 0)  # extra 40 min at the normal hourly price
        self.assertLessEqual(out["overstay_fee"], 4.0 * 40 / 60 + 0.01)  # no fine on top
        self.assertEqual(out["refund"], 0)

    def test_leaving_early_refunds_part_of_unused_time(self):
        start_in = 6 * 24 * 60
        r = self.book("u6", "HH-888-HH", start_in, self.free_regular_spot(start_in, 120), duration=120)
        server.CLOCK["offset"] = int((server.parse_dt(r["start_at"]) - server.now()).total_seconds() // 60)
        server.api_entry({}, {"token": r["token"]}, "gate")
        server.CLOCK["offset"] += 60  # leaves after 1 of the 2 booked hours
        out = server.api_exit({}, {"token": r["token"]}, "gate")
        self.assertEqual((out["fee"], out["unused_min"]), (0, 60))
        self.assertAlmostEqual(out["refund"], round(r["price"] * 0.5 * 0.5, 2), places=2)

    def test_old_c_bookings_follow_their_stall(self):
        with server.db() as con:  # a database from the 42-stall layout
            con.execute("PRAGMA user_version = 1")
            ids = [con.execute("INSERT INTO sessions(plate, spot, entry_at, exit_at, method) VALUES ('',?,'2026-01-01T08:00','2026-01-01T09:00','ticket')",
                               (spot,)).lastrowid for spot in ("C2", "C5", "C9")]
        server.init_db()
        server.init_db()  # second start must not move them again
        with server.db() as con:
            spots = [con.execute("SELECT spot FROM sessions WHERE id=?", (i,)).fetchone()[0] for i in ids]
        self.assertEqual(spots, ["C3", "C6", "C11"])

    def test_invited_guest_spots_never_sold(self):
        start = server.iso(server.ceil15(server.now()) + timedelta(days=5))
        for spot in ("C3", "C4", "C5"):
            with self.assertRaises(server.ApiError) as e:
                server.api_reserve({}, {"plate": "GG-777-GG", "role": "vip", "disabled": True, "spot": spot,
                                        "start": start, "duration": 60}, "u7")
            self.assertEqual(e.exception.code, "not_allowed")
        with server.db() as con:
            self.assertEqual(server.spot_states(con)["C3"]["status"], "reserved")
        self.assertEqual(lot.SPOTS["A15"]["category"], "disabled")
        self.assertFalse(any(s["category"] == "ev" for s in lot.SPOTS.values()))

    def test_walk_in_gets_nearest_free_spot(self):
        out = server.api_entry({}, {}, "gate")  # no booking code: take a ticket
        self.assertEqual(out["kind"], "walk_in")
        self.assertEqual(lot.SPOTS[out["spot"]]["category"], "regular")
        self.assertEqual(len(out["ticket"]), 6)
        server.CLOCK["offset"] += 90
        paid = server.api_exit({}, {"token": out["ticket"].lower()}, "gate")  # ticket back in at the exit
        self.assertEqual(paid["spot"], out["spot"])
        self.assertGreater(paid["fee"], 0)
        with self.assertRaises(server.ApiError):
            server.api_exit({}, {"token": out["ticket"]}, "gate")  # a used ticket doesn't open the barrier twice

    def test_demo_clock_off_on_live_site(self):
        self.assertFalse(server.DEMO)
        with self.assertRaises(server.ApiError) as e:
            server.api_clock({}, {"add_minutes": 60}, "anyone")
        self.assertEqual(e.exception.status, 404)
        self.assertEqual(server.CLOCK["offset"], 0)

    def test_recommendation_and_chat(self):
        rec = server.api_recommend({}, {"role": "student", "duration": 120,
                                        "start": server.iso(server.now() + timedelta(days=6, hours=2))}, "u6")
        self.assertEqual(lot.SPOTS[rec["spot"]]["category"], "regular")
        reply = server.api_chat({}, {"message": "how many free spots?", "role": "student"}, "u6")
        self.assertEqual(reply["intent"], "free")



class SimulationTests(unittest.TestCase):
    """Demo mode keeps the lot busy on its own; it must never break the lot's own rules."""

    def setUp(self):
        self.saved = server.DB_PATH, server.DEMO, server.CLOCK["offset"]
        server.DB_PATH, server.DEMO, server.CLOCK["offset"] = os.path.join(tempfile.mkdtemp(), "sim.db"), True, 0
        server.init_db()

    def tearDown(self):
        server.DB_PATH, server.DEMO, server.CLOCK["offset"] = self.saved

    def test_a_simulated_day_looks_like_a_day(self):
        with server.db() as con:
            server.housekeeping(con)  # first visit: the last 18 hours are filled in
        server.CLOCK["offset"] = 26 * 60  # a day later
        with server.db() as con:
            server.housekeeping(con)
            before = con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0]
            server.housekeeping(con)  # nothing new without time passing
            self.assertEqual(con.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], before)
            open_spots = [r[0] for r in con.execute("SELECT spot FROM sessions WHERE exit_at IS NULL")]
            self.assertEqual(len(open_spots), len(set(open_spots)))  # one car per stall
            self.assertFalse([s for s in open_spots if lot.SPOTS[s]["category"] == "special"])
            self.assertFalse(con.execute("SELECT 1 FROM sessions WHERE exit_at < entry_at").fetchone())
            st = dict(con.execute("SELECT status, COUNT(*) FROM reservations GROUP BY status").fetchall())
        self.assertGreater(st.get("completed", 0), 3)
        self.assertGreater(st.get("no_show", 0), 0)
        d = server.api_dashboard({}, {}, None)
        self.assertGreater(d["revenue_today"], 0)
        self.assertTrue(d["upcoming"] and d["arrivals"] and d["movements"])
        self.assertTrue(0 < d["counts"]["occupied"] < len(lot.SPOTS))


class StaffLoginTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.init_db()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def setUp(self):
        server.LOGIN_FAILS.clear()

    def call(self, method, path, body=None, cookie=None):
        con = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port)
        headers = {"Content-Type": "application/json", **({"Cookie": cookie} if cookie else {})}
        con.request(method, path, json.dumps(body) if body is not None else None, headers)
        res = con.getresponse()
        data = json.loads(res.read() or b"{}")
        con.close()
        return res.status, data, res.getheader("Set-Cookie")

    def login(self, password):
        status, data, set_cookie = self.call("POST", "/api/staff/login", {"password": password})
        return status, data, set_cookie.split(";")[0] if set_cookie else None

    def test_staff_pages_need_sign_in(self):
        for method, path in server.STAFF_ONLY:
            self.assertEqual(self.call(method, path, {} if method == "POST" else None)[0], 401, path)
        self.assertEqual(self.call("GET", "/api/state")[0], 200)  # public pages stay public
        status, ticket, _ = self.call("POST", "/api/gate/entry", {})  # the gate is a public kiosk
        self.assertEqual(status, 200)
        self.assertEqual(self.call("POST", "/api/gate/exit", {"token": ticket["ticket"]})[0], 200)
        self.assertFalse(self.call("GET", "/api/staff")[1]["staff"])

    def test_sign_in_and_out(self):
        self.assertEqual(self.login("wrong")[0], 401)
        status, _, cookie = self.login("test-staff-pass")
        self.assertEqual(status, 200)
        self.assertTrue(self.call("GET", "/api/staff", cookie=cookie)[1]["staff"])
        self.assertEqual(self.call("GET", "/api/dashboard", cookie=cookie)[0], 200)
        _, _, set_cookie = self.call("POST", "/api/staff/logout", {}, cookie=cookie)
        self.assertIn("Max-Age=0", set_cookie)
        self.assertEqual(self.call("GET", "/api/dashboard", cookie=cookie)[0], 401)  # old cookie is dead

    def test_cookie_flags_and_lockout(self):
        _, _, _ = self.call("POST", "/api/staff/login", {"password": "x"})
        set_cookie = self.call("POST", "/api/staff/login", {"password": "test-staff-pass"})[2]
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)
        for _ in range(server.LOGIN_MAX_FAILS):
            self.assertEqual(self.login("nope")[0], 401)
        self.assertEqual(self.login("test-staff-pass")[0], 429)  # locked even with the right password


if __name__ == "__main__":
    unittest.main()
