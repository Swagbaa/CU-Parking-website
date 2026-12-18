"""AI direction 7 — NATURAL LANGUAGE PROCESSING.

The parking assistant understands free-text questions in Georgian and English:
  1. language detection (Georgian Unicode block → reply in Georgian);
  2. intent classification: TF-IDF vectors over character 3-/4-grams (robust to Georgian
     suffixes and typos) and cosine similarity to labelled example sentences (1-nearest-neighbour);
  3. entity extraction with patterns: day (today/tomorrow), time (17:00, 5pm, 17 საათზე),
     duration (2 hours, 2 საათით) and spot category;
  4. the answer is built from live data: knowledge base, pricing, the optimizer.
"""
import math
import re
from collections import Counter
from datetime import timedelta

INTENTS = {
    "greet": ["hello", "hi", "hey there", "good morning", "გამარჯობა", "სალამი", "გაუმარჯოს"],
    "price": ["how much does parking cost", "what is the price at 5pm", "price per hour", "tariff",
              "how much is it at 18:00", "rates", "რა ღირს პარკირება", "რა ფასია", "ტარიფი",
              "საათში რამდენია", "რა ღირს 17 საათზე", "ფასები"],
    "free": ["are there free spots", "how many free spaces", "is the parking full", "available spots now",
             "any space left", "თავისუფალი ადგილები არის", "რამდენი თავისუფალი ადგილია", "სავსეა პარკინგი",
             "არის ადგილი"],
    "book": ["when is the best time to book", "cheapest time to park", "recommend a time", "when should I come",
             "book a spot for 2 hours tomorrow", "reserve parking at 3pm", "I need parking at 17:00",
             "როდის ჯობია დაჯავშნა", "ყველაზე იაფი დრო", "დამიჯავშნე ადგილი", "მინდა დავჯავშნო ხვალ",
             "ადგილის დაჯავშნა 2 საათით", "მჭირდება პარკინგი", "17 საათზე დამიჯავშნე", "დაჯავშნე ხვალ"],
    "cancel": ["how do I cancel", "cancel my reservation", "I want to cancel", "refund", "get my money back",
               "როგორ გავაუქმო", "ჯავშნის გაუქმება", "მინდა გავაუქმო", "თანხის დაბრუნება"],
    "late": ["what if I am late", "grace period", "no show penalty", "what happens if I don't come", "fine",
             "დავაგვიანე", "რა მოხდება თუ დავაგვიანებ", "ჯარიმა", "თუ ვერ მოვედი", "დაგვიანება"],
    "permission": ["can I park in vip", "which spots can I use", "where can I park", "electric car charging",
                   "disabled parking", "შემიძლია vip ადგილზე დგომა", "რომელ ადგილებზე შემიძლია",
                   "ელექტრომობილის დამუხტვა", "შშმ ადგილი", "სად შემიძლია დაყენება"],
    "privacy": ["what data do you collect", "privacy policy", "do you use ai", "personal data",
                "რა მონაცემებს აგროვებთ", "კონფიდენციალურობა", "იყენებთ ხელოვნურ ინტელექტს", "პერსონალური მონაცემები"],
    "help": ["help", "what can you do", "დახმარება", "რა შეგიძლია", "რისი გაკეთება შეგიძლია"],
}
THRESHOLD = 0.25


def is_georgian(text):
    return any("Ⴀ" <= ch <= "ჿ" for ch in text)


STOP = {"what", "is", "the", "a", "an", "at", "i", "to", "my", "for", "are", "there", "it", "of", "in", "on", "this", "that", "რა"}


def _grams(text):
    """Character 3/4-grams of the words; digits and filler words are left to entity extraction."""
    out = []
    for w in re.findall(r"[^\W\d_]+", text.lower()):
        if w in STOP:
            continue
        w = f" {w} "
        for k in (3, 4):
            out += [w[i:i + k] for i in range(len(w) - k + 1)]
    return out


_docs = [(intent, Counter(_grams(ex))) for intent, exs in INTENTS.items() for ex in exs]
_df = Counter(g for _, c in _docs for g in c)
_IDF = {g: math.log((1 + len(_docs)) / (1 + n)) + 1 for g, n in _df.items()}


def _vec(counts):
    v = {g: n * _IDF.get(g, 0.0) for g, n in counts.items()}
    norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
    return {g: x / norm for g, x in v.items()}


_VECS = [(intent, _vec(c)) for intent, c in _docs]


def classify(text):
    """Return (intent, cosine similarity of the nearest labelled example)."""
    q = _vec(Counter(_grams(text)))
    best = max(((sum(w * v.get(g, 0.0) for g, w in q.items()), intent) for intent, v in _VECS), default=(0.0, None))
    return (best[1], best[0]) if best[0] >= THRESHOLD else ("unknown", best[0])


def extract(text):
    t = text.lower()
    ents = {}
    if re.search(r"\btomorrow\b|ხვალ", t):
        ents["day"] = 1
    elif re.search(r"\b(today|tonight)\b|დღეს", t):
        ents["day"] = 0
    h = m = None
    if mt := re.search(r"\b(\d{1,2})[:.](\d{2})\b", t):
        h, m = int(mt[1]), int(mt[2])
    elif mt := re.search(r"\b(\d{1,2})\s*(am|pm)\b", t):
        h, m = int(mt[1]) % 12 + (12 if mt[2] == "pm" else 0), 0
    elif mt := (re.search(r"(\d{1,2})\s*საათზე", t) or re.search(r"\bat\s+(\d{1,2})\b", t)):
        h, m = int(mt[1]), 0
        if h <= 6:  # "at 5" on a campus means 17:00
            h += 12
    if h is not None and h < 24 and m < 60:
        ents["time"] = (h, m)
    if mt := re.search(r"(\d+(?:[.,]\d+)?)\s*(?:hours?|hrs?|h\b|საათით|საათი\b|სთ)", t):
        ents["duration_h"] = min(12.0, max(0.5, float(mt[1].replace(",", "."))))
    for cat, pat in (("vip", r"vip|ვიპ"), ("ev", r"\bev\b|electric|ელექტრო"), ("disabled", r"disab|wheelchair|შშმ")):
        if re.search(pat, t):
            ents["category"] = cat
    return ents


def _when(ents, now):
    day = now.date() + timedelta(days=ents.get("day", 0))
    h, m = ents.get("time", (now.hour + 1, 0))
    when = now.replace(year=day.year, month=day.month, day=day.day, hour=min(h, 23), minute=m)
    return when if when > now else when + timedelta(days=1)


CAT_NAMES = {"en": {"regular": "regular", "vip": "VIP", "disabled": "accessible", "ev": "EV charging"},
             "ka": {"regular": "ჩვეულებრივ", "vip": "VIP", "disabled": "შშმ პირთა", "ev": "ელექტრომობილის"}}


def respond(text, svc, profile):
    """svc: callables provided by the server (now, counts, price, recommend, reasoning) and policy."""
    lang = "ka" if is_georgian(text) else "en"
    ka = lang == "ka"
    intent, score = classify(text)
    ents = extract(text)
    now, pol = svc["now"](), svc["policy"]
    action = None

    if intent == "greet":
        reply = ("გამარჯობა! მკითხეთ ფასები, თავისუფალი ადგილები, დაჯავშნა ან გაუქმება." if ka else
                 "Hi! Ask me about prices, free spots, booking or cancelling.")
    elif intent == "help":
        reply = ("შემიძლია: ფასის თქმა ნებისმიერ საათზე, თავისუფალი ადგილების დათვლა, საუკეთესო დროისა და ადგილის შერჩევა, "
                 "გაუქმებისა და ჯარიმების ახსნა. მაგ.: „ხვალ 17 საათზე 2 საათით დამიჯავშნე“." if ka else
                 "I can tell the price at any hour, count free spots, pick the best time and spot to book, and explain "
                 "cancellation and penalties. Try: “book tomorrow at 5pm for 2 hours”.")
    elif intent == "free":
        c = svc["counts"]()
        reply = (f"ახლა თავისუფალია {c['free']} ადგილი {c['total']}-დან ({c['occupied']} დაკავებული, {c['reserved']} დაჯავშნილი)."
                 if ka else f"Right now {c['free']} of {c['total']} spots are free ({c['occupied']} occupied, {c['reserved']} reserved).")
    elif intent == "price":
        when = _when(ents, now)
        p = svc["price"](when)
        pct = round(p["p_free"] * 100)
        reply = (f"{when:%H:%M}-ზე ჩვეულებრივი ადგილი ღირს {p['rate']:.2f} ₾/სთ ({p['band_ka']}). "
                 f"ჯავშნის გარეშე ადგილის პოვნის ალბათობა: {pct}%." if ka else
                 f"At {when:%H:%M} a regular spot costs {p['rate']:.2f} ₾/h ({p['band']}). "
                 f"Chance of finding a spot without booking: {pct}%.")
        if pct < 70:
            reply += " დაჯავშნეთ ახლავე — ადგილები მალე შეივსება." if ka else " Book now — spots run out at that time."
    elif intent == "book":
        when = _when(ents, now)
        dur = int(ents.get("duration_h", 2) * 60)
        rec = svc["recommend"](when, dur)
        if rec:
            reply = (f"საუკეთესო ვარიანტი: ადგილი {rec['spot']}, {rec['start'][11:]}–{rec['end'][11:]}, {rec['price']:.2f} ₾."
                     if ka else f"Best option: spot {rec['spot']}, {rec['start'][11:]}–{rec['end'][11:]}, {rec['price']:.2f} ₾.")
            if rec["saving"] > 0.05:
                reply += (f" {rec['saving']:.2f} ₾-ით იაფია, ვიდრე {when:%H:%M}-ზე." if ka else
                          f" That is {rec['saving']:.2f} ₾ cheaper than {when:%H:%M}.")
            action = {"type": "book", "spot": rec["spot"], "start": rec["start"], "duration": dur}
        else:
            reply = "ამ დროს თავისუფალი ადგილი ვერ ვიპოვე. სცადეთ სხვა დრო." if ka else "No spot is free around that time. Try another time."
    elif intent == "cancel":
        reply = (f"გახსენით „ჩემი ჯავშნები“ და დააჭირეთ „გაუქმებას“. დაწყებამდე {pol['free_cancel_min']} წუთით ადრე — სრული თანხა ბრუნდება; "
                 f"მოგვიანებით — {round(pol['late_cancel_refund'] * 100)}%." if ka else
                 f"Open “My bookings” and press Cancel. Up to {pol['free_cancel_min']} min before the start you get a full refund; "
                 f"later you get {round(pol['late_cancel_refund'] * 100)}% back.")
        action = {"type": "link", "href": "#/my"}
    elif intent == "late":
        reply = (f"დაწყებიდან {pol['grace_min']} წუთი გაქვთ. ამის შემდეგ ჯავშანი უქმდება, თანხა არ ბრუნდება და "
                 f"იხდით {pol['no_show_fee']:.0f} ₾ ჯარიმას. დააგვიანებთ? გააუქმეთ წინასწარ." if ka else
                 f"You have {pol['grace_min']} minutes after the start. After that the booking is cancelled, the price is not "
                 f"refunded and you pay a {pol['no_show_fee']:.0f} ₾ no-show fee. Running late? Cancel in advance.")
    elif intent == "permission":
        r = svc["reasoning"](profile)
        names = CAT_NAMES[lang]
        allowed = ", ".join(names[c] for c in r["allowed"])
        reply = f"თქვენი პროფილით შეგიძლიათ: {allowed} ადგილები." if ka else f"With your profile you may use: {allowed} spots."
        cat = ents.get("category")
        if cat and cat not in r["allowed"]:
            reply += (f" {names[cat]} ადგილი თქვენთვის არ არის ხელმისაწვდომი." if ka else
                      f" {names[cat]} spots are not available to you.")
    elif intent == "privacy":
        reply = ("ვინახავთ მხოლოდ სახელმწიფო ნომერს და ჯავშნის მონაცემებს. AI გამოიყენება რეკომენდაციებისთვის, ნომრის ამოცნობისა და ამ ჩატისთვის."
                 if ka else "We store only your plate and booking details. AI is used for recommendations, plate recognition and this chat.")
        action = {"type": "link", "href": "#/privacy"}
    else:
        reply = ("ვერ გავიგე. სცადეთ: „რა ღირს 17 საათზე?“, „რამდენი ადგილია თავისუფალი?“ ან „როგორ გავაუქმო?“" if ka else
                 "Sorry, I didn't get that. Try: “price at 17:00?”, “how many free spots?” or “how do I cancel?”")
    return {"reply": reply, "lang": lang, "intent": intent, "confidence": round(score, 2), "entities": ents, "action": action}
