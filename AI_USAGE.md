# Where the seven AI directions are used

Every algorithm is written by hand in Python's standard library (no ML packages), so each one can be
opened, read and explained at the defense. Users are told the site uses AI in the footer of every page
and in the privacy policy (“Use of artificial intelligence”), in Georgian and English.
Gate and Dashboard demos need the staff sign-in (footer → *Staff sign-in*, see README).

| # | Direction | Algorithm | Code | Seen in the app |
|---|-----------|-----------|------|-----------------|
| 1 | Search | Breadth-first search on the lot grid | [ai/search.py](ai/search.py) | Book → **Nearest free now**; Gate → walk-in gets a spot |
| 2 | Knowledge | Facts + Horn rules, forward chaining with proofs | [ai/knowledge.py](ai/knowledge.py) | Book → profile card: “You may park in …”; VIP/accessible stalls unlock on the map; invited-guest stalls never do |
| 3 | Uncertainty | Beta-Binomial probability of a free spot | [ai/uncertainty.py](ai/uncertainty.py) | Book → price bars, “chance of a spot without booking” |
| 4 | Optimization | Hill climbing with random restarts | [ai/optimization.py](ai/optimization.py) | Book → **Best time & spot**; Assistant booking answers |
| 5 | Machine learning | k-nearest-neighbours regression | [ai/ml.py](ai/ml.py) | Dynamic prices; Dashboard → forecast vs live |
| 6 | Neural networks | Multilayer perceptron + backpropagation; Tesseract LSTM for plates | [ai/neural.py](ai/neural.py), [ai/ocr.py](ai/ocr.py) | Dashboard → no-show risk; Gate → photo upload |
| 7 | NLP | Language detection, TF-IDF char n-grams + cosine, entity patterns | [ai/nlp.py](ai/nlp.py) | Assistant (Georgian and English) |

---

## 1. Search — BFS to the nearest free spot

- **Why:** a driver at the gate wants the closest free stall they are allowed to use.
- **How:** the lot ([lot.py](lot.py), traced from the 20 m × 50 m plan) is a grid. BFS starts at the entrance,
  expands aisle cells in order of distance, and treats stalls as leaves. The first stall it dequeues that
  is free and allowed is the nearest one; parent links give the path, drawn in light blue on the map.
- **Code:** `bfs()` in [ai/search.py:13](ai/search.py:13); used by `nearest_free()` in [server.py:150](server.py:150)
  and by gate entry in [server.py:398](server.py:398). BFS distances also feed the optimizer's walking cost.
- **Demo:** Book → *Nearest free now*. Gate → type any new plate → *Register entry*.

## 2. Knowledge representation — rule base with forward chaining

- **Why:** who may park where (VIP, accessible, invited guests) must be explainable, not hidden in if-statements.
- **How:** facts like `role:student`, `role:vip`, `permit:disability`, and rules such as
  `role:student → member:university`, `member:university → may_park:regular`. `forward_chain()` applies
  rules until nothing new follows; `explain()` rebuilds the proof. The policy (grace 15 min, free
  cancellation until 60 min before, 50 % late refund, 50 % refund on a no-show) is stored as facts in `POLICY`
  and read by the booking logic and the assistant.
- **Code:** [ai/knowledge.py:47](ai/knowledge.py:47) (`forward_chain`), [ai/knowledge.py:61](ai/knowledge.py:61) (`explain`).
  Booking is refused with `not_allowed` in [server.py:337](server.py:337).
- **Demo:** Book → change *I am* / tick *Disability parking permit* → VIP/accessible stalls unlock on the map. No rule ever
  concludes `may_park:special`, so the invited-guest stalls C2–C4 can't be booked or assigned to anyone. To show the proof
  chain, open `http://localhost:8000/api/kb?role=vip&disabled=1`: the `proofs` field lists each rule that fired.

## 3. Uncertainty — probability of finding a spot without booking

- **Why:** the forecast says “95 % full at 18:00”, but that number is uncertain. Drivers need a probability.
- **How:** occupancy share p ~ Beta(a, b), fitted by the method of moments to the ML forecast's mean
  and spread (std of the k neighbours). Given p, the number of taken stalls among the n open ones is
  Binomial, so overall it is Beta-Binomial. P(at least one free) = 1 − P(all n taken). Booked stalls for
  that hour are removed from n.
- **Code:** [ai/uncertainty.py:28](ai/uncertainty.py:28); used in `hour_table()` [server.py:239](server.py:239).
- **Demo:** Book → hover the price bars: “… · 78 % chance of a spot without booking”. The assistant warns
  “Book now” when the chance is under 70 %.

## 4. Optimization — best time and spot to book

- **Why:** a driver has a preferred time; moving a little may be much cheaper (peak 16:00–20:00).
- **How:** state = (start time in 15-min steps within ±3 h, stall sorted by BFS distance).
  Cost = price + 0.05 ₾ × walking steps + 0.75 ₾ × hours away from the preferred time; taken or
  forbidden stalls cost ∞. Hill climbing moves to the best neighbour (±15 min, next stall) until stuck,
  restarted 40 times from random states. The API response (`POST /api/recommend`) includes `evaluated`
  and `search_space`, showing it checks only part of the space; a test checks it matches brute force.
- **Code:** [ai/optimization.py:14](ai/optimization.py:14); cost function in `recommend()` [server.py:248](server.py:248).
- **Demo:** Book → set 17:00 → *Best time & spot* → “Saves 2.48 ₾ against your time.”

## 5. Machine learning — demand forecast for dynamic pricing

- **Why:** prices follow supply and demand: most people park 16:00–20:00, weekends are quiet.
- **How:** k-NN regression (k = 12) on cyclic features of hour and weekday learns occupancy from
  8 weeks of history. The forecast gives the demand multiplier 0.8× (empty) … 1.5× (full) on top of the
  time-of-day band (night 1 ₾, morning 1.5 ₾, day 2 ₾, peak 3 ₾, evening 1.5 ₾), and a regular spot always
  costs between 1 ₾/h (base) and 4 ₾/h (busiest peak hour). For the current hour
  it is blended with live occupancy (real-time supply). Category: VIP ×2 (2–8 ₾/h), accessible ×0.5; invited-guest stalls are never priced or sold.
- **Code:** [ai/ml.py:36](ai/ml.py:36) (`KNNRegressor`), [pricing.py:20](pricing.py:20) (`demand_multiplier`).
- **Demo:** Book → price bars (height = price, colour strength = forecast demand). Dashboard → *Forecast vs live*.
- **Honest limit:** the history is synthetic; the code comment says how to switch to real counts.

## 6. Neural networks — no-show prediction (and plate reading)

- **Why:** staff want to know which bookings are likely to be no-shows, to expect free stalls.
- **How:** a 6 → 8 (tanh) → 1 (sigmoid) perceptron, written from scratch. Inputs: booking lead time,
  start hour (sin/cos), weekend, the plate's past no-show rate, duration. Trained with backpropagation
  and SGD on binary cross-entropy; 80/20 train/test split. Test log-loss beats the “always average”
  baseline (see `nn_metrics` in `GET /api/dashboard`). Weights are cached in `ai/neural_weights.json`.
- **Plate photos:** [ai/ocr.py](ai/ocr.py) runs Tesseract (its recogniser is an LSTM network), then fixes
  look-alike characters by position (O↔0, I↔1, S↔5 …) and validates the Georgian format `AB-123-CD`.
- **Code:** [ai/neural.py:45](ai/neural.py:45) (`MLP`), [ai/neural.py:60](ai/neural.py:60) (`train`), used in
  [server.py:483](server.py:483). OCR: [ai/ocr.py:54](ai/ocr.py:54).
- **Demo:** Dashboard → *Upcoming bookings* → *No-show risk* column. Gate → *Read plate from a photo*.

## 7. NLP — bilingual parking assistant

- **Why:** people ask “რა ღირს 18 საათზე?” or “book tomorrow at 5pm for 2 hours” in their own words.
- **How:** (1) Georgian letters → answer in Georgian; (2) intent = nearest labelled example by cosine
  similarity of TF-IDF vectors over character 3-/4-grams (works with Georgian suffixes; digits and filler
  words are ignored); below 0.25 similarity it admits it didn't understand; (3) patterns extract
  day, time (17:00, 5pm, 17 საათზე), duration (2 hours, 2 საათით) and spot type; (4) the answer uses live
  data: counts, pricing + uncertainty, the optimizer, the knowledge base.
- **Code:** [ai/nlp.py:75](ai/nlp.py:75) (`classify`), [ai/nlp.py:82](ai/nlp.py:82) (`extract`), [ai/nlp.py:119](ai/nlp.py:119) (`respond`).
- **Demo:** Assistant → the chips, or type freely. `POST /api/chat` returns the detected intent, confidence and entities with each answer.

---

## Real vs simulated

| Works for real | Simulated (clearly labelled in the UI) |
|---|---|
| Booking, conflicts, cancellation and refunds, grace period and no-show half refund | Payment: the TBC / Bank of Georgia / Google Pay · Apple Pay choice waits 1.5 s and records the booking as paid; no bank is contacted |
| Entry/exit log, early/late vs booked time, overstay fees | Reminder 1 h before: shown in the browser (banner + browser notification), no SMS/email |
| Plate reading from an uploaded photo (needs `tesseract` installed) | Demo clock (only with `--demo`) moves time forward for the whole system |
| QR code check-in (QR holds the booking code) | ML and NN training data are synthetic |
