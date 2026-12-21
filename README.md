# Campus Parking

University parking web app: live lot map, booking with free cancellation, grace period and no-show
fee, gate entry/exit (plate photo or QR), dynamic hourly prices, operator dashboard, and a bilingual
AI assistant. Georgian and English, light and dark mode, phone to desktop.

## Run

Needs only Python 3.10+ (no packages).

```bash
python3 server.py
```

Open http://localhost:8000. The first start creates `parking.db` with demo cars and bookings and trains
the neural network (about 2 s). Delete `parking.db` to start fresh.

### Staff sign-in

The gate, the dashboard and plate reading are for parking staff only. Members of the public see
Book, My bookings and Assistant; staff sign in from the *Staff sign-in* link in the footer.

The password comes from the `STAFF_PASSWORD` environment variable. If it is not set, the first start
generates a random one into `staff_password.txt` (not committed to git). After 5 wrong passwords from the
same address, sign-in is blocked for 15 minutes. Sessions last 12 hours and end when the server restarts.

```bash
STAFF_PASSWORD='choose-a-long-password' python3 server.py
```

### Demo mode

For the presentation, start in demo mode. It adds a clock to the dashboard that moves time forward
(+15 min, +1 h) so reminders, the grace period and no-shows can be shown live. It is off by default
because on a live site it would expire real bookings.

```bash
python3 server.py --demo
```

Optional, for reading plates from photos: install Tesseract (`sudo pacman -S tesseract tesseract-data-eng`,
`sudo apt install tesseract-ocr`, or `brew install tesseract`). Pillow improves results if installed.
Without Tesseract, the gate asks you to type the plate.

## Test

```bash
python3 -m unittest tests -v
```

## Where things are

- `server.py` — HTTP server, database, booking/gate/dashboard logic
- `lot.py` — lot layout traced from the 20 m × 50 m plan (39 stalls: 15 + 9 top, 10 + 5 bottom)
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

## Demo script for the defense

1. **Book**: enter a plate → *Best time & spot* (optimization) → read the cancellation/no-show terms → tick → *Pay* → choose TBC Bank, Bank of Georgia or Google Pay / Apple Pay (simulated) → QR.
2. **Profile**: switch to *VIP guest* or tick *Disability parking permit* → more stalls unlock; C2–C4 (★) stay closed to everyone, they are kept for invited guests (knowledge base; proof chain at `/api/kb?role=vip&disabled=1`).
3. **Price bars**: hover 17:00–19:00 → price, forecast, chance of a spot (ML + uncertainty).
4. **Dashboard** (staff sign-in, demo mode): *+1 h* a few times → reminder banner appears; past the grace period the booking turns into a no-show. No-show risk column (neural network).
5. **Gate** (staff): type the booking code → *Register entry* → early/late vs booked time; type a new plate → walk-in gets the nearest stall (BFS) and a printed ticket; type the ticket number → *Register exit* → pay for the time stayed (bookings: refund for leaving early, normal price for extra time).
6. **Assistant**: “ხვალ 17 საათზე 2 საათით დამიჯავშნე” → recommendation with a *book* button (NLP).
