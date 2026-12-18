"""Parking lot layout, traced from the 20 m × 50 m site plan.

Grid: '.' driving aisle, 'S' parking stall, 'E' entrance (also the exit), '#' no access.
Columns: left stalls (~5 m deep) | two-lane aisle (~9 m) | right stalls / entrance bay.
Rows are ~3.8 m each, 13 rows ≈ 50 m. Stalls are the spaces between painted lines:
top-left 6, top-right 4, bottom-left 4, bottom-right 4 = 18 stalls.
"""

LAYOUT = (
    "S..S",
    "S..S",
    "S..S",
    "S..S",
    "S..#",
    "S..#",
    "#..#",
    "#..E",
    "#..#",
    "S..S",
    "S..S",
    "S..S",
    "S..S",
)
ENTRANCE = (7, 3)
SIZE_M = (20, 50)
SPECIAL = {"C1": "disabled", "D1": "disabled", "B3": "vip", "B4": "vip", "C4": "ev", "D4": "ev"}

SPOTS, BY_CELL = {}, {}
_count = {}
for _r, _row in enumerate(LAYOUT):
    for _c, _ch in enumerate(_row):
        if _ch == "S":
            # A = top-left, B = top-right, C = bottom-left, D = bottom-right
            _zone = "AB"[_c > 0] if _r < 6 else "CD"[_c > 0]
            _count[_zone] = _count.get(_zone, 0) + 1
            _sid = f"{_zone}{_count[_zone]}"
            SPOTS[_sid] = {"id": _sid, "row": _r, "col": _c, "category": SPECIAL.get(_sid, "regular")}
            BY_CELL[(_r, _c)] = _sid


def cell(spot_id):
    s = SPOTS[spot_id]
    return s["row"], s["col"]
