"""Parking lot layout, traced from the 20 m × 50 m site plan.

Grid: '.' driving aisle, 'S' parking stall, 'E' entrance (also the exit), '#' no access.
Columns: left stalls | two-lane aisle | right stalls / entrance bay. One row = one stall width.
Stalls: top-left 15, top-right 9, bottom-left 10, bottom-right 5 = 39.
"""

LAYOUT = (
    *["S..S"] * 9,   # top: left and right stalls
    *["S..#"] * 6,   # top: left stalls only (right side is the notch)
    "#..#",
    "#..E",          # entrance bay on the right
    "#..#",
    *["S..S"] * 5,   # bottom: left and right stalls, right ones next to the entrance
    *["S..#"] * 5,   # bottom: left stalls only
)
ENTRANCE = (16, 3)
TOP_ROWS = 15  # rows above the entrance section belong to zones A/B
SIZE_M = (20, 50)
# "special": held for the university's invited guests; never sold, booked or given to walk-ins
SPECIAL = {"C1": "disabled", "D1": "disabled", "A15": "disabled", "B8": "vip", "B9": "vip",
           "C2": "special", "C3": "special", "C4": "special"}

SPOTS, BY_CELL = {}, {}
_count = {}
for _r, _row in enumerate(LAYOUT):
    for _c, _ch in enumerate(_row):
        if _ch == "S":
            # A = top-left, B = top-right, C = bottom-left, D = bottom-right
            _zone = "AB"[_c > 0] if _r < TOP_ROWS else "CD"[_c > 0]
            _count[_zone] = _count.get(_zone, 0) + 1
            _sid = f"{_zone}{_count[_zone]}"
            SPOTS[_sid] = {"id": _sid, "row": _r, "col": _c, "category": SPECIAL.get(_sid, "regular")}
            BY_CELL[(_r, _c)] = _sid


def cell(spot_id):
    s = SPOTS[spot_id]
    return s["row"], s["col"]
