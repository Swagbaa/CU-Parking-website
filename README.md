# Campus Parking

University parking web app: live lot map, booking with free cancellation, grace period and no-show
refund rules, gate entry/exit (booking QR/code, or a ticket without a booking), dynamic hourly prices, operator dashboard, and a bilingual
AI assistant. Georgian and English, light and dark mode, phone to desktop.

## Run

Needs only Python 3.10+ (no packages).

```bash
python3 server.py
```

Open http://localhost:8000. The first start creates `parking.db` with demo cars and bookings and trains
the neural network (about 2 s). Delete `parking.db` to start fresh.

### Staff sign-in

The dashboard (with the price and demand chart) is for parking staff only. Everyone can use
Book, My bookings, Gate and Assistant; staff sign in from the *Staff sign-in* link in the footer.

The password comes from the `STAFF_PASSWORD` environment variable. If it is not set, the first start
generates a random one into `staff_password.txt` (not committed to git). After 5 wrong passwords from the
same address, sign-in is blocked for 15 minutes. Sessions last 12 hours and end when the server restarts.

```bash
STAFF_PASSWORD='choose-a-long-password' python3 server.py
```

### Demo mode

For the presentation, start in demo mode. It adds a clock to the dashboard that moves time forward
(+15 min, +1 h) so reminders, the grace period and no-shows can be shown live. Demo mode also keeps
simulated traffic going: walk-ins follow the demand forecast, 40 simulated regulars book ahead, arrive
a little early or late and sometimes don't show, so the dashboard always has a believable day behind it.
Walk-ins leave at least 6 regular spots free for live demo bookings. Only simulated rows are touched.
It is off by default because on a live site it would expire real bookings.

```bash
python3 server.py --demo
```

## Deploy on Railway

The repo is ready for [Railway](https://railway.com): `railway.json` sets the start command, and
`requirements.txt` (empty: no packages) tells Railway this is a Python app.

1. On railway.com: **New Project → Deploy from GitHub repo** → pick this repository.
2. In the service: **Variables** → add `STAFF_PASSWORD` (the staff sign-in password).
   Add `PARKING_DEMO=1` only if you want the demo clock and simulated traffic on the live site.
3. Right-click the service → **Attach volume** → mount path `/data`. The database is stored there and
   survives redeploys (the app finds the volume by itself).
4. **Settings → Networking → Generate Domain** to get the public `…up.railway.app` address.

Every push to `main` redeploys automatically.

## Test

```bash
python3 -m unittest tests -v
```

## Where things are

- `server.py` — HTTP server, database, booking/gate/dashboard logic
- `lot.py` — lot layout traced from the 20 m × 50 m plan (45 stalls: 15 + 9 top, 12 + 9 bottom, wide ones for sideways parking by the entrance)
- `pricing.py` — time-of-day bands × demand × spot category
- `ai/` — the seven AI directions, one file each: see [AI_USAGE.md](AI_USAGE.md)
- `static/` — the single-page front end (`index.html`, `style.css`, `i18n.js`, `app.js`)

## Rules (stored in `ai/knowledge.py`)

- Free cancellation until 60 min before the start; later, 50 % refund.
- Leave early: half the price of the unused booked time is refunded. Stay longer: the extra time is charged at the normal hourly price, no fine.
- No booking: the gate prints a ticket (number + QR) at entry; at the exit the ticket goes back in and the driver pays for the time stayed.
- Grace period 15 min after the start; then the booking is cancelled and only 50 % of the price is refunded (no extra fee).
- Reminder 1 h before the start.
- A booked stall is held for its driver from 2 h before the start.