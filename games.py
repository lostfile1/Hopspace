"""Rules for the mini-games played on a game table. Only the server runs these;
clients just draw the board they are sent and send back clicks.

A game is a dict: type, cells, status, x, o (player ids, 0 = open seat).
status: 0 X to move, 1 O to move, 2 X won, 3 O won, 4 draw.
"""
from protocol import *

LINES3 = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))


def new_game(gtype, rng):
    g = dict(type=gtype, status=0, x=0, o=0)
    if gtype == G_TTT:
        g["cells"] = [0] * 9
    elif gtype == G_FOUR:
        g["cells"] = [0] * 42                       # 6 rows of 7, row 0 at the top
    elif gtype == G_CHECKERS:
        g["cells"] = [0] * 64                       # 1 X man, 2 O man, 3 X king, 4 O king
        for i in DARK:
            g["cells"][i] = 2 if i < 24 else 1 if i >= 40 else 0
        g["chain"] = None                           # piece that must keep jumping
    else:
        g["cells"] = [0] * 72                       # shots at X's fleet, then at O's: 1 miss, 2 hit, 3 revealed
        g["fleet"] = [place_fleet(rng), place_fleet(rng)]
    return g


def wire(g):
    cells = [g["cells"][i] for i in DARK] if g["type"] == G_CHECKERS else g["cells"]
    return bytes([g["type"], g["status"], g["x"], g["o"]]) + packbits(cells, GAMES[g["type"]][2])


def finish(g, side, won, drawn=False):
    g["status"] = (2 + side) if won else 4 if drawn else 1 - side


def move(g, side, data):
    """Apply a move by side (0 = X, 1 = O). False if it is not allowed."""
    return (move_ttt, move_four, move_checkers, move_ships)[g["type"]](g, side, data)


def move_ttt(g, side, data):
    c, cell, mark = g["cells"], data[0], side + 1
    if cell > 8 or c[cell]:
        return False
    c[cell] = mark
    finish(g, side, any(all(c[i] == mark for i in line) for line in LINES3), all(c))
    return True


def move_four(g, side, data):
    c, col, mark = g["cells"], data[0], side + 1
    if col > 6:
        return False
    row = next((r for r in range(5, -1, -1) if not c[r * 7 + col]), None)
    if row is None:
        return False
    c[row * 7 + col] = mark
    won = False
    for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)):
        run = 1
        for sign in (1, -1):
            r, k = row + dr * sign, col + dc * sign
            while 0 <= r < 6 and 0 <= k < 7 and c[r * 7 + k] == mark:
                run, r, k = run + 1, r + dr * sign, k + dc * sign
        won = won or run >= 4
    finish(g, side, won, all(c))
    return True


def checker_moves(c, side, only=None):
    """All (from, to, captured square or None) for a side."""
    mine, theirs = ((1, 3), (2, 4)) if side == 0 else ((2, 4), (1, 3))
    out = []
    for i in ([only] if only is not None else DARK):
        if c[i] not in mine:
            continue
        r, k = divmod(i, 8)
        rows = (-1, 1) if c[i] > 2 else ((-1,) if side == 0 else (1,))
        for dr in rows:
            for dk in (-1, 1):
                r1, k1, r2, k2 = r + dr, k + dk, r + 2 * dr, k + 2 * dk
                if 0 <= r1 < 8 and 0 <= k1 < 8:
                    if not c[r1 * 8 + k1]:
                        out.append((i, r1 * 8 + k1, None))
                    elif c[r1 * 8 + k1] in theirs and 0 <= r2 < 8 and 0 <= k2 < 8 and not c[r2 * 8 + k2]:
                        out.append((i, r2 * 8 + k2, r1 * 8 + k1))
    return out


def move_checkers(g, side, data):
    if len(data) < 2:
        return False
    c, frm, to = g["cells"], data[0], data[1]
    options = checker_moves(c, side, g["chain"])
    if g["chain"] is not None:
        options = [m for m in options if m[2] is not None]      # mid-chain: jumps only
    hit = next((m for m in options if m[0] == frm and m[1] == to), None)
    if not hit:
        return False
    c[to], c[frm] = c[frm], 0
    crowned = False
    if c[to] <= 2 and to // 8 == (0 if side == 0 else 7):
        c[to], crowned = c[to] + 2, True
    if hit[2] is not None:
        c[hit[2]] = 0
        if not crowned and any(m[2] is not None for m in checker_moves(c, side, to)):
            g["chain"] = to                                     # same player jumps again
            return True
    g["chain"] = None
    finish(g, side, not checker_moves(c, 1 - side))             # opponent stuck or wiped out
    return True


def place_fleet(rng):
    cells = set()
    for size in (3, 2, 2):
        while True:
            across = rng.random() < 0.5
            r, k = rng.randrange(6 if across else 7 - size), rng.randrange(7 - size if across else 6)
            ship = {(r + (0 if across else i)) * 6 + k + (i if across else 0) for i in range(size)}
            if not ship & cells:
                cells |= ship
                break
    return cells


def move_ships(g, side, data):
    cell = data[0]
    base = 36 if side == 0 else 0                   # X shoots at O's waters and the other way round
    if cell > 35 or g["cells"][base + cell]:
        return False
    target = g["fleet"][1 - side]
    g["cells"][base + cell] = 2 if cell in target else 1
    won = all(g["cells"][base + i] == 2 for i in target)
    if won:                                         # show the winner's surviving ships
        own = 36 - base
        for i in g["fleet"][side]:
            if not g["cells"][own + i]:
                g["cells"][own + i] = 3
    finish(g, side, won)
    return True
