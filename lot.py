"""Parking lot layout, traced from the 20 m × 50 m site plan.

Grid: '.' driving aisle, 'S' parking stall, 's' second half of the wide stall above it,
'E' entrance (also the exit), '#' no access.
Columns: left stalls | two-lane aisle | right stalls / entrance bay. One row = one stall width.
Stalls: top-left 15, top-right 9, bottom-left 9, bottom-right 9 = 42. Wide stalls (two rows) are for
sideways parking: three each in B, C and D; the accessible ones by the entrance are wide too.
"""

LAYOUT = (
    # top: 15 left, 9 right with B3, B6, B9 wide
    "S..S", "S..S", "S..S", "S..s",
    "S..S", "S..S", "S..S", "S..s",
    "S..S", "S..S", "S..S", "S..s",
    *["S..#"] * 3,   # top: left stalls only (right side is the notch)
    "#..#",
    "#..E",          # entrance bay on the right
    "#..#",
    # bottom: 9 left, 9 right, three wide stalls on each side
    "S..S", "s..s",  # C1, D1 wide (accessible)
    "S..S", "S..S",
    "S..S", "S..s",  # D4 wide
    "s..S",          # C5 wide
    "S..S", "S..S",
    "S..s",          # D7 wide
    "S..S", "s..S",  # C9 wide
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
