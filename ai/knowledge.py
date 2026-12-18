"""AI direction 2 — KNOWLEDGE REPRESENTATION & KNOWLEDGE BASE.

Who may park where is stored as facts + if-then rules (propositional Horn clauses),
not as if-statements scattered in the code. A forward-chaining inference engine derives
everything that follows from a driver's profile and can explain each conclusion.
The parking policy (grace period, cancellation, penalties) is also kept here as facts,
and the booking logic and the chat assistant both read it from this one place.
"""

POLICY = {
    "grace_min": 15,             # minutes after start before a no-show is declared
    "free_cancel_min": 60,       # cancel at least this long before start for a full refund
    "late_cancel_refund": 0.5,   # share refunded when cancelling later than that
    "no_show_fee": 5.0,          # GEL, charged on top of the (non-refunded) price
    "hold_before_min": 120,      # a booked spot is held for its driver this long before start
    "reminder_min": 60,          # reminder is shown this long before start
}

# (premises, conclusion): if every premise is known, the conclusion becomes known.
RULES = [
    ({"role:student"}, "member:university"),
    ({"role:staff"}, "member:university"),
    ({"role:vip"}, "member:university"),
    ({"role:guest"}, "visitor"),
    ({"member:university"}, "may_park:regular"),
    ({"visitor"}, "may_park:regular"),
    ({"role:vip"}, "may_park:vip"),
    ({"permit:disability"}, "may_park:disabled"),
    ({"vehicle:ev"}, "may_park:ev"),
    ({"may_park:ev"}, "may_charge"),
    ({"role:vip"}, "priority:entry"),
]

ROLES = ("student", "staff", "guest", "vip")
CATEGORIES = ("regular", "vip", "disabled", "ev")


def profile_facts(profile):
    facts = {f"role:{profile.get('role', 'guest')}"}
    if profile.get("ev"):
        facts.add("vehicle:ev")
    if profile.get("disabled"):
        facts.add("permit:disability")
    return facts


def forward_chain(facts, rules=RULES):
    """Apply rules until nothing new is derived. Returns (known facts, {fact: premises that proved it})."""
    known, why = set(facts), {}
    changed = True
    while changed:
        changed = False
        for premises, conclusion in rules:
            if conclusion not in known and premises <= known:
                known.add(conclusion)
                why[conclusion] = premises
                changed = True
    return known, why


def explain(fact, why):
    """Proof chain for a derived fact, from the profile facts to the conclusion."""
    steps = []
    for p in sorted(why.get(fact, ())):
        steps += explain(p, why)
    if fact in why:
        steps.append(f"{' & '.join(sorted(why[fact]))} → {fact}")
    return steps


def allowed_categories(profile):
    known, _ = forward_chain(profile_facts(profile))
    return {f.split(":", 1)[1] for f in known if f.startswith("may_park:")}


def reasoning(profile):
    known, why = forward_chain(profile_facts(profile))
    allowed = sorted(f.split(":", 1)[1] for f in known if f.startswith("may_park:"))
    return {"facts": sorted(profile_facts(profile)), "derived": sorted(known - profile_facts(profile)),
            "allowed": allowed, "proofs": {c: explain(f"may_park:{c}", why) for c in allowed}}
