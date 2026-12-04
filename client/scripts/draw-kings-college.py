#!/usr/bin/env python3
"""
Pen-and-ink view of King's College Chapel, Cambridge, from the Backs.

The real view across the River Cam (after the classic photograph), framed
on the chapel: its west front faces the viewer in the middle of the
picture and its south side runs back to the right above the Gibbs
Building; Clare College stretches away to the left, with the Old Schools'
turrets between the two. In front: the Back Lawn and its gravel path, the
grass bank with its roped-off strip, the stone edge of the river and the
Cam, with a weeping willow by the Gibbs Building.

An original drawing (not a trace): the buildings are built from their real
proportions.

Pure standard library. Writes one SVG of stroked paths in a single ink
colour, with no masks, filters or clip paths, which keeps it fast to
rasterise as a CSS background. Hidden lines are removed geometrically:
objects are drawn front to back, and every new line is clipped against the
silhouettes already drawn.

Given a second path, it also writes the scene's moving parts (punts and
their punters, people walking along the path, the willow's strands and
the clouds) as a small SVG that the page inlines over the drawing and
animates in CSS: see "the live layer" below.

Usage (from client/):
  python3 scripts/draw-kings-college.py public/img/kings-college.svg public/img/kings-college-live.svg
The output is deterministic (fixed random seed), so re-running it with no
changes reproduces the committed files byte for byte.
"""
import math
import random
import sys

W, H = 2400, 1000
INK = "#5A1F1F"
GROUND = 600  # foot of the buildings, along the far edge of the Back Lawn
HZ = 590  # eye level
EYE_H = GROUND - HZ  # eye height above the buildings' foot
M = 11.6  # drawing units per metre at the chapel's west front
CX = 1200  # centre of the chapel's west front: the middle of the picture
TL0, TR0 = CX - 104, CX + 58  # left edges of the two west turrets (46 wide)

STROKE = {"bold": 2.6, "line": 1.8, "fine": 1.25, "hair": 0.9}
layers = {k: [] for k in STROKE}
occluders = []
CANVAS = (-4, -4, W + 4, H + 4)  # strokes are cut off outside this (None: no limit)
rng = random.Random(1441)  # the year King's was founded


# ─── geometry helpers ───────────────────────────────────────────────


class Poly:
    def __init__(self, pts):
        self.pts = pts
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        self.bb = (min(xs), min(ys), max(xs), max(ys))

    def contains(self, x, y):
        x0, y0, x1, y1 = self.bb
        if x < x0 or x > x1 or y < y0 or y > y1:
            return False
        inside = False
        pts = self.pts
        j = len(pts) - 1
        for i in range(len(pts)):
            xi, yi = pts[i]
            xj, yj = pts[j]
            if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
                inside = not inside
            j = i
        return inside


class Circles:
    def __init__(self, circles, grow=0.0):
        self.c = [(x, y, r + grow) for x, y, r in circles]
        self.bb = (
            min(x - r for x, y, r in self.c),
            min(y - r for x, y, r in self.c),
            max(x + r for x, y, r in self.c),
            max(y + r for x, y, r in self.c),
        )

    def contains(self, x, y):
        x0, y0, x1, y1 = self.bb
        if x < x0 or x > x1 or y < y0 or y > y1:
            return False
        return any((x - cx) ** 2 + (y - cy) ** 2 < r * r for cx, cy, r in self.c)


GRID = 64  # occluders are indexed by the cells of this grid that they touch
grid = {}


def hide(shape):
    occluders.append(shape)
    x0, y0, x1, y1 = shape.bb
    for gx in range(int(x0 // GRID), int(x1 // GRID) + 1):
        for gy in range(int(y0 // GRID), int(y1 // GRID) + 1):
            grid.setdefault((gx, gy), []).append(shape)


def hidden(x, y):
    for o in grid.get((int(x // GRID), int(y // GRID)), ()):
        if o.contains(x, y):
            return True
    return False


def R(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def frange(a, b, step):
    n = max(1, int(round((b - a) / step)))
    return [a + (b - a) * k / n for k in range(n + 1)]


def subdivide(pts, step):
    out = [pts[0]]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
        for k in range(1, n + 1):
            t = k / n
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    return out


def wobble(pts, amp):
    """Displace a polyline sideways by smooth noise: the hand-drawn tremor."""
    if amp <= 0 or len(pts) < 3:
        return pts
    p1, p2 = rng.uniform(0, 6.3), rng.uniform(0, 6.3)
    out, s = [], 0.0
    for i, (x, y) in enumerate(pts):
        if i:
            s += math.hypot(x - pts[i - 1][0], y - pts[i - 1][1])
        a = pts[max(i - 1, 0)]
        b = pts[min(i + 1, len(pts) - 1)]
        tx, ty = b[0] - a[0], b[1] - a[1]
        ln = math.hypot(tx, ty) or 1.0
        d = amp * (0.62 * math.sin(s / 21 + p1) + 0.38 * math.sin(s / 7.5 + p2))
        out.append((x - ty / ln * d, y + tx / ln * d))
    return out


def emit(layer, pts, amp=0.45, step=5.0):
    """Add a polyline to a layer, minus whatever is hidden behind it."""
    if len(pts) < 2:
        return
    pts = wobble(subdivide(pts, step), amp)
    cx0, cy0, cx1, cy1 = CANVAS or (-1e9, -1e9, 1e9, 1e9)
    run = []
    for a, b in zip(pts, pts[1:]):
        mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if hidden(mx, my) or mx < cx0 or mx > cx1 or my < cy0 or my > cy1:
            if len(run) > 1:
                layers[layer].append(run)
            run = []
        else:
            if not run:
                run = [a]
            run.append(b)
    if len(run) > 1:
        layers[layer].append(run)


def closed(pts):
    return pts + [pts[0]]


def line(layer, x0, y0, x1, y1, **kw):
    emit(layer, [(x0, y0), (x1, y1)], **kw)


def box(layer, x0, y0, x1, y1, **kw):
    emit(layer, closed(R(x0, y0, x1, y1)), **kw)


def hatch_spans(poly, angle, spacing, jitter):
    """The strokes of a hatching at `angle` degrees across `poly` (even-odd),
    as (start, end) point pairs."""
    a = math.radians(angle)
    dx, dy = math.cos(a), math.sin(a)
    nx, ny = -dy, dx
    ds = [x * nx + y * ny for x, y in poly]
    lo, hi = min(ds), max(ds)
    d = lo + rng.uniform(0.2, 0.8) * spacing
    n = len(poly)
    while d < hi:
        ts = []
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            d0 = x0 * nx + y0 * ny
            d1 = x1 * nx + y1 * ny
            if (d0 > d) != (d1 > d):
                u = (d - d0) / (d1 - d0)
                ts.append((x0 + (x1 - x0) * u) * dx + (y0 + (y1 - y0) * u) * dy)
        ts.sort()
        for k in range(0, len(ts) - 1, 2):
            yield (nx * d, ny * d), (dx, dy), ts[k], ts[k + 1]
        d += spacing * (1 + rng.uniform(-jitter, jitter))


def hatch(layer, poly, angle, spacing, amp=0.0, inset=0.0, jitter=0.12, broken=0.0):
    """Parallel strokes at `angle` degrees, filling `poly` (even-odd)."""
    for (ox, oy), (dx, dy), t0, t1 in hatch_spans(poly, angle, spacing, jitter):
        t0, t1 = t0 + inset, t1 - inset
        if broken and t1 - t0 > 6 and rng.random() < broken:
            cut = rng.uniform(t0 + 2, t1 - 2)
            parts = [(t0, cut - 1.2), (cut + 1.2, t1)]
        else:
            parts = [(t0, t1)]
        for u0, u1 in parts:
            if u1 - u0 < 0.8:
                continue
            emit(layer, [(ox + dx * u0, oy + dy * u0), (ox + dx * u1, oy + dy * u1)], amp=amp, step=4)


def hatch_where(layer, poly, angle, spacing, keep, jitter=0.12):
    """Like hatch(), but only the stretches of each stroke where keep(x, y)."""
    for (ox, oy), (dx, dy), t0, t1 in hatch_spans(poly, angle, spacing, jitter):
        run = []
        for u in frange(t0, t1, 1.5):
            p = (ox + dx * u, oy + dy * u)
            if keep(*p):
                run.append(p)
                continue
            if len(run) > 1:
                emit(layer, run, amp=0, step=8)
            run = []
        if len(run) > 1:
            emit(layer, run, amp=0, step=8)


def arc(cx, cy, r, a0, a1, n=None):
    """Arc in degrees, counter-clockwise on screen (0 = right, 90 = up)."""
    if n is None:
        n = max(4, int(abs(a1 - a0) / 180 * math.pi * r / 2.5))
    return [
        (
            cx + r * math.cos(math.radians(a0 + (a1 - a0) * k / n)),
            cy - r * math.sin(math.radians(a0 + (a1 - a0) * k / n)),
        )
        for k in range(n + 1)
    ]


def pointed_arch(cx, sy, a, r):
    """Two-centred Gothic arch, springing at y=sy, half-span a, rise r >= a."""
    d = (r * r - a * a) / (2 * a)
    big = a + d
    apex = math.degrees(math.atan2(r, -d))
    left = arc(cx + d, sy, big, 180, apex)
    right = arc(cx - d, sy, big, 180 - apex, 0)
    return left + right[1:]


def tudor_arch(cx, sy, a, r, k1=0.34, theta=52):
    """Four-centred (Tudor) arch: tight shoulders, flat pointed crown."""
    r1 = k1 * a
    th = math.radians(theta)
    c1x = -a + r1
    tx, ty = c1x - r1 * math.cos(th), r1 * math.sin(th)
    c, s = math.cos(th), math.sin(th)
    r2 = -(tx * tx + (r - ty) ** 2) / (2 * (tx * c + (r - ty) * s))
    c2x, c2y = tx + r2 * c, ty - r2 * s
    left = []
    for k in range(7):
        ang = math.pi - th * k / 6
        left.append((c1x + r1 * math.cos(ang), r1 * math.sin(ang)))
    a0 = math.atan2(ty - c2y, tx - c2x)
    a1 = math.atan2(r - c2y, -c2x)
    for k in range(1, 11):
        ang = a0 + (a1 - a0) * k / 10
        left.append((c2x + r2 * math.cos(ang), c2y + r2 * math.sin(ang)))
    right = [(-x, y) for x, y in reversed(left)]
    return [(cx + x, sy - y) for x, y in left + right[1:]]


def arch_y(arch_pts, x):
    """Height of an arch outline (screen y) at x, by linear interpolation."""
    best = None
    for (x0, y0), (x1, y1) in zip(arch_pts, arch_pts[1:]):
        if min(x0, x1) <= x <= max(x0, x1) and x0 != x1:
            y = y0 + (y1 - y0) * (x - x0) / (x1 - x0)
            best = y if best is None else min(best, y)
    return best


def column_under_arch(arch_pts, xa, xb, ybot, inset=0.0):
    """Polygon of the strip xa..xb between y=ybot and the arch above it."""
    top = []
    for x in frange(xa, xb, 1.5):
        y = arch_y(arch_pts, x)
        if y is not None and y + inset < ybot:
            top.append((x, y + inset))
    if len(top) < 2:
        return None
    return [(xa, ybot)] + top + [(xb, ybot)]


# ─── scenery ────────────────────────────────────────────────────────


VPX = -2800  # the bank runs back to the left, to this point on the horizon


def receding(y_at_cx):
    """A line along the bank: through y_at_cx under the chapel, and the
    bank's vanishing point on the horizon far off to the left."""
    k = (y_at_cx - HZ) / (CX - VPX)
    return lambda x: HZ + k * (x - VPX)


path_top = receding(655)  # the gravel path along the top of the bank
path_bot = receding(666)
bank_top = receding(739)  # the stone edge of the river


def water_y(x):
    return bank_top(x) + 10


def blob_outline(blobs, layer, bump=2.6, amp=0.5):
    """Scalloped outline of a union of circles (foliage masses)."""
    for i, (cx, cy, r) in enumerate(blobs):
        nb = max(5, int(2 * math.pi * r / 8.5))
        n = nb * 6
        run = []
        for k in range(n + 1):
            a = 2 * math.pi * k / n
            rr = r + bump * abs(math.sin(a * nb / 2))
            x, y = cx + rr * math.cos(a), cy + rr * math.sin(a)
            inside = any(
                j != i and (x - bx) ** 2 + (y - by) ** 2 < (br + 0.5) ** 2
                for j, (bx, by, br) in enumerate(blobs)
            )
            if inside:
                if len(run) > 1:
                    emit(layer, run, amp=amp, step=3)
                run = []
            else:
                run.append((x, y))
        if len(run) > 1:
            emit(layer, run, amp=amp, step=3)


def foliage(blobs, density=1.0, size=3.2, layer="hair"):
    """Leaf curls inside a foliage mass, denser on the shaded lower right."""
    area = sum(math.pi * r * r for _, _, r in blobs)
    count = int(area / 70 * density)
    x0 = min(x - r for x, y, r in blobs)
    x1 = max(x + r for x, y, r in blobs)
    y0 = min(y - r for x, y, r in blobs)
    y1 = max(y + r for x, y, r in blobs)
    for _ in range(count * 3):
        x, y = rng.uniform(x0, x1), rng.uniform(y0, y1)
        owner = None
        for b in blobs:
            if (x - b[0]) ** 2 + (y - b[1]) ** 2 < b[2] ** 2:
                owner = b
                break
        if owner is None:
            continue
        bx, by, br = owner
        shade = 0.5 + 0.5 * ((x - bx) / br * 0.55 + (y - by) / br * 0.85)
        shade = min(1.0, max(0.0, shade))
        if rng.random() > 0.08 + 0.92 * shade ** 1.7:
            continue
        a0 = rng.uniform(0, 360)
        sz = size * rng.uniform(0.7, 1.3)
        if rng.random() < 0.55:
            emit(layer, arc(x, y, sz, a0, a0 + rng.uniform(150, 230), n=4), amp=0, step=20)
        else:  # short scribbled stroke
            ang = math.radians(rng.uniform(-35, 35))
            emit(layer, [(x, y), (x + math.cos(ang) * sz * 1.8, y + math.sin(ang) * sz * 1.8)], amp=0, step=20)
        count -= 1
        if count <= 0:
            break


def shade_crown(blobs, spacing=2.7, angle=62):
    """Hatching in the shadowed lower right of each foliage mass, beneath the
    leaf curls, so a crown reads as a volume and not just an outline."""
    x0 = min(x - r for x, y, r in blobs)
    x1 = max(x + r for x, y, r in blobs)
    y0 = min(y - r for x, y, r in blobs)
    y1 = max(y + r for x, y, r in blobs)

    def keep(x, y):
        for bx, by, br in blobs:
            if (x - bx) ** 2 + (y - by) ** 2 < (br - 1.8) ** 2:
                return (x - bx) * 0.5 + (y - by) * 0.86 > br * 0.22
        return False

    hatch_where("hair", R(x0, y0, x1, y1), angle, spacing, keep)


def make_blobs(cx, cy, w, h, n, rmin, rmax):
    blobs = []
    for _ in range(n):
        ang = rng.uniform(0, 2 * math.pi)
        dist = math.sqrt(rng.uniform(0, 1))
        blobs.append(
            (
                cx + math.cos(ang) * dist * (w / 2 - rmax * 0.6),
                cy + math.sin(ang) * dist * (h / 2 - rmax * 0.6),
                rng.uniform(rmin, rmax),
            )
        )
    return blobs


def tree(cx, base, height, width, n=11, density=1.0, crown=0.74):
    top = base - height
    crown_h = height * crown
    ccy = top + crown_h / 2
    rmax = width * 0.22
    blobs = make_blobs(cx, ccy, width, crown_h, n, width * 0.12, rmax)
    # a few lobes pushed outwards so the crown isn't a ball
    for _ in range(4):
        a = rng.uniform(math.pi * 1.05, math.pi * 1.95) if rng.random() < 0.6 else rng.uniform(0, math.pi)
        blobs.append((cx + math.cos(a) * width * 0.4, ccy + math.sin(a) * crown_h * 0.36, width * rng.uniform(0.1, 0.15)))
    blobs.append((cx, ccy, width * 0.26))
    blob_outline(blobs, "fine")
    foliage(blobs, density)
    shade_crown(blobs)
    hide(Circles(blobs, grow=2.5))
    # trunk and the boughs that show beneath the crown
    tw = max(4.0, width * 0.045)
    trunk = [(cx - tw, base), (cx - tw * 0.6, ccy + crown_h * 0.25), (cx + tw * 0.6, ccy + crown_h * 0.25), (cx + tw, base)]
    emit("fine", [trunk[0], trunk[1]], amp=0.8)
    emit("fine", [trunk[3], trunk[2]], amp=0.8)
    hatch("hair", trunk, 85, 2.4)
    emit("hair", [(cx - tw * 0.3, ccy + crown_h * 0.3), (cx - width * 0.22, ccy + crown_h * 0.12)], amp=0.8)
    emit("hair", [(cx + tw * 0.3, ccy + crown_h * 0.32), (cx + width * 0.2, ccy + crown_h * 0.15)], amp=0.8)
    hide(Poly(trunk))


# ─── people and punts ───────────────────────────────────────────────


def boater(cx, hy, s):
    """A straw boater on a head centred at (cx, hy): flat crown, dark
    ribbon, wide brim."""
    crown = R(cx - 4.4 * s, hy - 6.8 * s, cx + 4.4 * s, hy - 2.7 * s)
    emit("fine", [(cx - 8 * s, hy - 2.7 * s), (cx + 8 * s, hy - 2.7 * s)], amp=0.1)
    emit("fine", closed(crown), amp=0.1)
    hatch("hair", R(cx - 4.4 * s, hy - 4.6 * s, cx + 4.4 * s, hy - 2.9 * s), 0, 0.8 * s + 0.2)
    hide(Poly(crown))
    hide(Poly(R(cx - 8 * s, hy - 3.5 * s, cx + 8 * s, hy - 1.9 * s)))


def seated(cx, rim, s, hat=False, hair=False):
    """A passenger sitting low in a punt, head and shoulders above the rim."""
    hr = 4.4 * s
    hy = rim - 14.5 * s
    body = [
        (cx - 7.5 * s, rim + 2),
        (cx - 7.2 * s, rim - 5 * s),
        (cx - 4.2 * s, rim - 9 * s),
        (cx + 4.2 * s, rim - 9 * s),
        (cx + 7.2 * s, rim - 5 * s),
        (cx + 7.5 * s, rim + 2),
    ]
    if hat:
        boater(cx, hy, s)
    elif hair:  # long hair, falling to the shoulders
        for k in (-1, 1):
            emit("hair", [(cx + k * 3.4 * s, hy - 3 * s), (cx + k * 5.3 * s, hy + 2 * s), (cx + k * 5.6 * s, hy + 7.5 * s)], amp=0.2)
        hatch("hair", arc(cx, hy, hr, 25, 155, 8), 0, 1.3 * s + 0.3)
    emit("fine", arc(cx, hy, hr, 0, 360, 16), amp=0.15)
    hide(Circles([(cx, hy, hr)]))
    emit("fine", body, amp=0.2)
    hatch("hair", body, 72, 1.9 * s + 0.5)
    hide(Poly(body))


def standing(cx, feet, s, hat=False):
    """The punter on the till, in a striped shirt. The arms are drawn with
    the pole (punter_arms), so that the two can swing together."""
    hx, hy = cx + 1.5 * s, feet - 37 * s
    sh_y, waist = feet - 30 * s, feet - 18 * s
    torso = [(cx - 5.5 * s, sh_y), (cx + 5.5 * s, sh_y), (cx + 4.6 * s, waist), (cx - 4.6 * s, waist)]
    legs = [
        (cx - 4.6 * s, waist),
        (cx - 6.2 * s, feet),
        (cx - 2.6 * s, feet),
        (cx, waist + 5 * s),
        (cx + 2.4 * s, feet),
        (cx + 6 * s, feet),
        (cx + 4.6 * s, waist),
    ]
    if hat:
        boater(hx, hy, s)
    emit("fine", arc(hx, hy, 4.6 * s, 0, 360, 16), amp=0.15)
    hide(Circles([(hx, hy, 4.6 * s)]))
    emit("fine", closed(torso), amp=0.2)
    hatch("hair", torso, 0, 2.2 * s)
    emit("fine", legs, amp=0.2)
    hatch("hair", legs, 95, 2.2 * s + 0.5)
    hide(Poly(torso))
    hide(Poly(legs))


def punter_arms(cx, feet, s, grip):
    """Both hands on the pole; grip(y) is the point on the pole at height y."""
    sh_y = feet - 30 * s
    emit("fine", [(cx + 5 * s, sh_y + 1.5 * s), (cx + 8 * s, sh_y + 6 * s), grip(sh_y - 6 * s)], amp=0.2)
    emit("fine", [(cx - 5 * s, sh_y + 1.5 * s), (cx - 1 * s, sh_y + 9 * s), grip(sh_y + 8 * s)], amp=0.2)


PUNT_LEN = 196.0


def punt(wl, passengers, hats=(), hair=(), punter_hat=False):
    """A punt afloat at waterline wl, centred on x = 0, with its till (the
    flat deck the punter stands on) at the right-hand end: it travels left.
    The pole and the punter's arms are not drawn but returned, as functions
    that draw them, with the point they swing about (the punter's
    shoulders) and the direction up the pole: the live layer animates
    them."""
    length, h = PUNT_LEN, 10.0
    x0, x1 = -length / 2, length / 2
    fs = 1.3  # figure scale
    hull = [(x0, wl - h), (x1, wl - h - 1.4), (x1 - 3.5, wl - 0.8), (x0 + 4.5, wl)]
    till = x1 - 14
    feet = wl - h + 0.6
    ang = math.radians(12)
    px, py = till + 6 * fs, wl - h - 30 * fs
    top = (px - math.sin(ang) * 36 * fs, py - math.cos(ang) * 36 * fs)
    foot = (px + math.sin(ang) * 52 * fs, py + math.cos(ang) * 52 * fs)

    def grip(y):
        t = (y - top[1]) / (foot[1] - top[1])
        return (top[0] + (foot[0] - top[0]) * t, y)

    standing(till, feet, fs, hat=punter_hat)
    emit("line", closed(hull), amp=0.3)
    # gunwale, a strake along the side, and the till's raised deck
    emit("fine", [(x0 + 1.2, wl - h + 2.4), (x1 - 1.2, wl - h + 1.0)], amp=0.25)
    emit("hair", [(x0 + 3.5, wl - h + 5.8), (x1 - 3.5, wl - h + 4.6)], amp=0.25)
    emit("fine", [(till - 13, wl - h - 1.0), (x1 + 0.5, wl - h - 1.9)], amp=0.1)
    hatch("hair", hull, 88, 2.4)
    hide(Poly(hull))
    # passengers, low in the punt
    span = length * 0.5
    for i in range(passengers):
        cx = x0 + length * 0.17 + span * (i / max(1, passengers - 1))
        seated(cx, wl - h + 1.0, fs, hat=(i in hats), hair=(i in hair))
    # reflection: broken dark strokes under the hull
    refl = [(x0 + 3, wl + 1.5), (x1 - 4, wl + 1.5), (x1 - 10, wl + 9), (x0 + 9, wl + 9)]
    hatch("hair", refl, 0, 2.9, broken=0.5)
    hide(Poly(refl))
    return {
        "pivot": (till, feet - 30 * fs),
        "up": (-math.sin(ang), -math.cos(ang)),
        "pole": lambda: emit("fine", [top, foot], amp=0.35),
        "arms": lambda: punter_arms(till, feet, fs, grip),
    }


def punt_wash(wl, k):
    """Frame k (of three) of the water a punt stirs as it travels left: a
    little bow wave, the wake spreading out behind, and rings where the
    pole goes in."""
    x0, x1 = -PUNT_LEN / 2, PUNT_LEN / 2
    for j in range(4):
        y = wl + 2.5 + j * 3.4
        xa = x0 - 4 - j * 8 - k * 2.6 + rng.uniform(-2, 2)
        emit("hair", [(xa, y), (xa + rng.uniform(9, 17), y + 0.5)], amp=0.25)
    for j in range(6):
        y = wl + 1.5 + j * 2.8
        xa = x1 + 1 + j * 9 + k * 3.2 + rng.uniform(-3, 3)
        emit("hair", [(xa, y), (xa + rng.uniform(10, 24), y + 0.3)], amp=0.3)
    for r in (3.5 + 3 * k, 12.5 + 3 * k):  # the front half of each ring
        a0 = math.radians(rng.uniform(195, 215))
        emit("hair", [(x1 + 5 + r * math.cos(a0 + 2.3 * t), wl + 4 - 0.3 * r * math.sin(a0 + 2.3 * t)) for t in frange(0, 1, 0.1)], amp=0)


def person(cx, feet, h, facing=1, kind=0, stride=0.0, parts="arm body legs"):
    """A figure h units tall, seen from the side, facing right (facing=1) or
    left (-1). kind 0: a man in a jacket; 1: a woman in a dress, with a bag;
    2: a man in a flat cap; 3: a woman in a sun hat. stride (-1 to 1) swings
    the legs and the near arm. parts: which of "arm", "body" (head and
    torso) and "legs" to draw, drawn in that order (front to back); walkers
    draw their limbs apart, frame by frame."""
    u = h / 40.0
    dress = kind in (1, 3)
    hip = 12.4 if dress else 18.4
    sw = 0.4 * stride

    def P(x, y):
        return (cx + x * u * facing, feet - y * u)

    if "arm" in parts:  # the near arm, swinging against the near leg
        fwd = -1.25 * sw
        elbow = P(0.4 + math.sin(fwd * 0.8) * 6.4, 31.4 - math.cos(fwd * 0.8) * 6.4)
        hand = P(0.4 + math.sin(fwd) * 12.6, 31.4 - math.cos(fwd) * 12.6)
        emit("fine", [P(0.4, 31.4), elbow, hand], amp=0.05)
    if "body" in parts:
        hx, hy = P(0.6, 36.4)
        hr = 3.1 * u
        if kind == 2:  # flat cap, its peak to the front
            cap = [P(-3.3, 37.3), P(-3.0, 39.6), P(1.6, 40.1), P(3.5, 38.8), P(6.0, 38.0), P(3.0, 37.2)]
            emit("fine", closed(cap), amp=0.05)
            hatch("hair", cap, 0, 1.1 * u + 0.3)
            hide(Poly(cap))
        elif kind == 3:  # sun hat with a wide brim
            crown = [P(-2.9, 38.3), P(-2.5, 41.7), P(3.0, 41.7), P(3.4, 38.3)]
            emit("fine", closed(crown), amp=0.05)
            emit("fine", [P(-6.6, 37.9), P(7.4, 38.5)], amp=0.05)
            hatch("hair", [P(-2.9, 38.3), P(-2.8, 39.5), P(3.3, 39.5), P(3.4, 38.3)], 0, 0.7 * u + 0.2)
            hide(Poly(crown))
            hide(Poly([P(-6.6, 38.5), P(7.4, 39.1), P(7.4, 37.9), P(-6.6, 37.3)]))
        elif kind == 1:  # hair falling to the shoulders
            locks = [P(-3.5, 38.6), P(-4.7, 35.2), P(-4.3, 31.4), P(-1.0, 32.2), P(0.6, 39.5)]
            emit("hair", locks, amp=0.1)
            hatch("hair", locks, 80, 1.0 * u + 0.3)
        emit("fine", arc(hx, hy, hr, 0, 360, 14), amp=0.06)
        if kind == 0:  # short hair
            a0, a1 = (40, 180) if facing > 0 else (0, 140)
            hatch("hair", arc(hx, hy, hr, a0, a1, 8), 0, 1.0 * u + 0.3)
        hide(Circles([(hx, hy, hr)]))
        if kind == 1:  # a bag on its strap, at the hip
            bag = [P(-6.8, 22.4), P(-3.2, 22.4), P(-3.0, 17.4), P(-7.0, 17.4)]
            emit("hair", closed(bag), amp=0)
            emit("hair", [P(-6.2, 22.4), P(-1.2, 32.6)], amp=0)
            hatch("hair", bag, 90, 1.2 * u + 0.3)
            hide(Poly(bag))
        if dress:  # bodice, and a skirt flaring to the knee
            torso = [P(-3.4, 33.0), P(3.0, 33.0), P(3.2, 25.0), P(5.6, hip), P(-5.8, hip), P(-3.1, 25.0)]
        else:  # jacket to the hip
            torso = [P(-3.7, 33.0), P(3.3, 33.0), P(3.9, hip), P(-4.3, hip)]
        emit("fine", closed(torso), amp=0.08)
        hatch("hair", torso, 66 if facing > 0 else 114, 1.6 * u + 0.4)
        hide(Poly(torso))
    if "legs" in parts:
        for sgn in (1, -1):  # the near leg first, so that it hides the far one
            fx = math.tan(sw * sgn) * hip
            leg = [P(-1.9, hip), P(1.9, hip), P(fx + 1.3, 0.6), P(fx - 1.3, 0.6)]
            emit("fine", closed(leg), amp=0.05)
            if not dress:
                hatch("hair", leg, 90, 1.5 * u + 0.4)
            emit("fine", [P(fx - 1.2, 0.3), P(fx + 3.0, 0.3)], amp=0)
            hide(Poly(leg))


# ─── the river and its banks (front) ────────────────────────────────


def river():
    # reflections of the willow and the trees on the far bank: dark broken
    # verticals in the water beneath them, cut short by the bank
    for x0, x1, depth in ((1852, 2172, 44), (2168, 2412, 38), (-80, 162, 34)):
        x = x0 + rng.uniform(0, 2)
        while x < x1:
            u = (x - x0) / (x1 - x0)
            ln = depth * rng.uniform(0.45, 1.0) * (1 - 0.65 * (2 * u - 1) ** 2)
            y = water_y(x) + rng.uniform(1.5, 4)
            end = y + ln
            while y < end:
                d = rng.uniform(2.5, 7.5)
                emit("hair", [(x, y), (x + rng.uniform(-0.4, 0.4), min(end, y + d))], amp=0, step=10)
                y += d + rng.uniform(1.5, 4.5)
            x += rng.uniform(2.4, 4.2)
    # dark band under the far bank: the bank's own shadow on the water
    for o in (1.6, 3.4, 5.2, 7.0):
        x = rng.uniform(-20, 0)
        while x < W:
            ln = rng.uniform(40, 160) * (1.6 - o / 8)
            emit("hair", [(x, water_y(x) + o), (x + ln, water_y(x + ln) + o)], amp=0.4, step=8)
            x += ln + rng.uniform(2, 14) * (o / 2)
    # ripples: rows of dashes, spreading out towards the viewer
    o = 10.0
    while True:
        x = rng.uniform(-40, 0)
        row_bottom = True
        while x < W:
            y = water_y(x) + o
            if y > H + 2:
                x += 60
                continue
            row_bottom = False
            ln = rng.uniform(8, 46) * (1 + o / 140)
            wave = [(x + t, water_y(x + t) + o + 0.7 * math.sin(t / 6)) for t in frange(0, ln, 4)]
            emit("hair", wave, amp=0.25, step=6)
            x += ln + rng.uniform(10, 58) * (1 + o / 110)
        if row_bottom:
            break
        o += 4.4 + o * 0.045
    # a long, slow swell here and there in midstream
    for _ in range(16):
        x = rng.uniform(-40, W)
        o = rng.uniform(36, 150)
        ln = rng.uniform(70, 180)
        emit("hair", [(x + t, water_y(x + t) + o + 1.3 * math.sin(t / 13)) for t in frange(0, ln, 5)], amp=0.3, step=6)


def embankment():
    xs = frange(-10, W + 10, 30)
    emit("line", [(x, bank_top(x)) for x in xs], amp=0.4, step=8)
    emit("fine", [(x, bank_top(x) + 3) for x in xs], amp=0.4, step=8)
    emit("line", [(x, water_y(x)) for x in xs], amp=0.5, step=8)
    face = [(-10, bank_top(-10) + 3), (W + 10, bank_top(W + 10) + 3), (W + 10, water_y(W + 10)), (-10, water_y(-10))]
    hatch("hair", face, 84, 3.1)
    x = rng.uniform(0, 30)
    while x < W:
        emit("fine", [(x, bank_top(x) + 3), (x - 0.6, water_y(x))], amp=0)
        x += rng.uniform(30, 52)
    hide(Poly([(-10, bank_top(-10) - 1), (W + 10, bank_top(W + 10) - 1), (W + 10, H + 10), (-10, H + 10)]))


def near_bank():
    """The grass bank down to the river and the strip of it that is roped
    off: posts along the foot of the slope and along the top, the ropes
    sagging between them."""
    lower = [(x, bank_top(x) - 9) for x in frange(866, 1894, 103)]
    upper = [(x, path_bot(x) + 7) for x in frange(902, 1862, 96)]
    rows = []
    for row, ht in ((lower, 16.0), (upper, 12.0)):
        tops = []
        for x, foot in row:
            emit("fine", [(x, foot), (x + 0.3, foot - ht)], amp=0.15)
            emit("hair", [(x + 1.4, foot), (x + 1.6, foot - ht + 1.5)], amp=0.15)
            tops.append((x, foot - ht + 1.5))
        sag = 3 + ht * 0.28
        for (xa, ya), (xb, yb) in zip(tops, tops[1:]):
            emit("hair", [(xa + (xb - xa) * t, ya + (yb - ya) * t + sag * math.sin(math.pi * t)) for t in frange(0, 1, 0.1)], amp=0.15)
        rows.append(tops)
    for a, b in ((rows[0][0], rows[1][0]), (rows[0][-1], rows[1][-1])):  # down the slope at each end
        emit("hair", [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t + 3 * math.sin(math.pi * t)) for t in frange(0, 1, 0.1)], amp=0.15)
    # grass strokes, thicker towards the water's edge
    for _ in range(1100):
        x = rng.uniform(0, W)
        t = rng.random() ** 0.45
        y0, y1 = path_bot(x) + 3, bank_top(x) - 2
        y = y0 + (y1 - y0) * t
        ln = rng.uniform(2.2, 4.6) * (0.6 + 0.6 * t)
        lean = rng.uniform(-1.0, 1.8)
        emit("hair", [(x, y), (x + lean, y - ln)], amp=0, step=10)
    hide(Poly([(-10, path_bot(-10)), (W + 10, path_bot(W + 10)), (W + 10, H + 10), (-10, H + 10)]))


def path_mid(x):
    return (path_top(x) + path_bot(x)) / 2


def person_h(feet):
    """How tall a person standing with their feet at screen height `feet` is
    drawn: in proportion to their distance below the horizon."""
    return 0.62 * (feet - HZ)


def gravel_path():
    # people on the far side of the path, nearest first: a group by Clare,
    # two talking further along (those walking are in the live layer)
    people = ((576, 1.2, 1, 1), (589, -0.4, 0, -1), (603, 0.9, 2, -1), (872, 0.2, 3, 1), (886, 1.0, 0, -1))
    for x, dy, kind, facing in sorted(people, key=lambda p: -p[1]):
        feet = path_mid(x) + dy
        person(x, feet, person_h(feet), facing, kind)
    xs = frange(-10, W + 10, 30)
    emit("fine", [(x, path_top(x)) for x in xs], amp=0.6, step=8)
    emit("fine", [(x, path_bot(x)) for x in xs], amp=0.6, step=8)
    for _ in range(420):
        x = rng.uniform(0, W)
        y = rng.uniform(path_top(x) + 2, path_bot(x) - 1.5)
        emit("hair", [(x, y), (x + rng.uniform(0.8, 2.2), y)], amp=0, step=10)
    hide(Poly([(-10, path_top(-10)), (W + 10, path_top(W + 10)), (W + 10, H + 10), (-10, H + 10)]))


WILLOW = {}


def willow_shape():
    """The weeping willow on the lawn, right of the path, in front of the
    Gibbs Building. Made once: a third of its strands are drawn into the
    picture, the rest sway in the live layer."""
    if not WILLOW:
        base = path_top(1990) - 4
        dome = [(2000, 440, 70), (1930, 470, 52), (2070, 455, 60), (1960, 400, 50), (2045, 392, 55), (2120, 430, 50), (1895, 520, 34), (2140, 505, 40)]
        strands = []
        for _ in range(170):
            b = rng.choice(dome)
            a = rng.uniform(math.radians(-170), math.radians(-10))
            sx = b[0] + math.cos(a) * b[2] * rng.uniform(0.2, 1.0)
            sy = b[1] - math.sin(a) * b[2] * rng.uniform(0.0, 0.6) + b[2] * 0.4
            ey = rng.uniform(560, base - 6)
            bow = (sx - 2010) * rng.uniform(0.08, 0.22) + rng.uniform(-4, 4)
            # each strand arches out from the crown, then falls straight
            strands.append([(sx + bow * (1 - (1 - min(1, t * 1.6)) ** 2), sy + (ey - sy) * t ** 1.15) for t in frange(0, 1, 0.07)])
        WILLOW.update(
            dome=dome,
            strands=strands,
            env=[(1850, base - 8), (1856, 520), (1880, 430), (1930, 370), (2000, 342), (2080, 345), (2140, 380), (2170, 450), (2170, base - 8)],
            trunk=[(1996, base), (2001, 560), (2011, 560), (2018, base)],
        )
    return WILLOW


def willow_strands(strands):
    for pts in strands:
        emit("hair", pts, amp=0.6, step=5)
        for k in range(2, len(pts) - 1, 2):
            x, y = pts[k]
            side = 1 if k % 4 else -1
            emit("hair", [(x, y), (x + 2.2 * side, y + 3.4)], amp=0, step=10)


def willow():
    w = willow_shape()
    blob_outline(w["dome"], "hair", bump=2.2)
    foliage(w["dome"], 0.7, 2.6)
    trunk = w["trunk"]  # glimpsed through the strands
    emit("fine", [trunk[0], trunk[1]], amp=0.7)
    emit("fine", [trunk[3], trunk[2]], amp=0.7)
    hatch("hair", trunk, 88, 2.0)
    willow_strands(w["strands"][::3])
    hide(Poly(w["env"]))
    hide(Circles(w["dome"]))


def left_trees():
    tree(40, 612, 300, 236, n=13, density=0.7)
    # hedge and shrubs along the foot of Clare's north wing...
    blobs = []
    x = -10
    while x < 330:
        r = rng.uniform(13, 24)
        blobs.append((x, 600 - r * 0.7, r))
        x += r * rng.uniform(1.0, 1.5)
    blob_outline(blobs, "fine", bump=2.0)
    foliage(blobs, 0.8, 2.6)
    shade_crown(blobs, spacing=2.4)
    hide(Circles(blobs, grow=2))
    # ...and the garden wall behind them, with its coping
    emit("fine", [(-10, 563), (338, 563)], amp=0.3)
    emit("hair", [(-10, 566.5), (338, 566.5)], amp=0.3)
    emit("fine", [(338, 563), (338, 600)], amp=0.3)
    y, row = 572.0, 0
    while y < 600:
        emit("hair", [(-10, y), (338, y)], amp=0.4, step=8)
        x = -10 + (9 if row % 2 else 0)
        while x < 336:
            emit("hair", [(x, y - 5.5), (x, y)], amp=0, step=10)
            x += 18
        y += 5.5
        row += 1
    hide(Poly(R(-20, 562, 339, 606)))


def lawn_sign(x):
    """One of the little signs on posts at the edge of the lawn."""
    y = path_top(x) - 1.5
    board = R(x - 4.2, y - 15, x + 4.2, y - 9.5)
    emit("hair", closed(board), amp=0)
    hatch("hair", board, 0, 1.2)
    emit("fine", [(x, y - 9.5), (x, y)], amp=0)
    hide(Poly(board))
    hide(Poly(R(x - 0.8, y - 9.5, x + 0.8, y)))


def lawn():
    for x in (468, 786):
        lawn_sign(x)
    # mowing stripes running along the lawn: every other band lightly dashed
    edges = [606, 609.5, 613.5, 618, 623, 628.5, 634.5, 641, 648.5]
    for i, (ya, yb) in enumerate(zip(edges, edges[1:])):
        if i % 2:
            continue
        for f in (0.3, 0.7):
            ly = receding(ya + (yb - ya) * f)
            x = rng.uniform(-30, 0)
            while x < W:
                ln = rng.uniform(14, 60)
                if not (760 < x < 1640 and rng.random() < 0.7):  # calmer behind the hero copy
                    emit("hair", [(x, ly(x)), (x + ln, ly(x + ln))], amp=0.2, step=12)
                x += ln + rng.uniform(6, 26)
    for _ in range(260):
        x = rng.uniform(0, W)
        y = rng.uniform(604, path_top(x) - 2)
        if 700 < x < 1700 and y < 640 and rng.random() < 0.6:
            continue  # keep the lawn calm behind the hero copy
        emit("hair", [(x, y), (x + rng.uniform(-0.8, 0.8), y - rng.uniform(1.8, 3.4))], amp=0, step=10)


# ─── buildings ──────────────────────────────────────────────────────


def balustrade(x0, x1, top, bottom, pitch=4.2):
    """Coping, a row of vase-shaped balusters, and the plinth under them."""
    emit("line", [(x0, top), (x1, top)], amp=0.3)
    emit("fine", [(x0, top + 2.2), (x1, top + 2.2)], amp=0.3)
    emit("fine", [(x0, bottom), (x1, bottom)], amp=0.3)
    emit("hair", [(x0, bottom - 1.8), (x1, bottom - 1.8)], amp=0.3)
    neck = top + 2.2 + (bottom - top) * 0.18
    belly = top + 2.2 + (bottom - top) * 0.52
    x = x0 + pitch / 2
    while x < x1 - 1:
        emit("hair", [(x, top + 2.2), (x - 0.3, neck), (x - 1.1, belly), (x - 0.2, bottom - 1.8)], amp=0, step=10)
        x += pitch


def sash_window(cx, y0, y1, w, layer="fine", pediment=None, glass=2.3, cross=False, consoles=False):
    """A window: frame, architrave and sill, glazed as two sashes of small
    panes or (cross=True) as a stone cross-window of four lights, with a
    pediment ("tri", "seg") or a cornice ("cornice") over it."""
    x0, x1 = cx - w / 2, cx + w / 2
    box(layer, x0, y0, x1, y1, amp=0.25)
    box("hair", x0 - 1.6, y0 - 1.6, x1 + 1.6, y1 + 0.8, amp=0.25)
    emit("fine", [(x0 - 3, y1 + 2.4), (x1 + 3, y1 + 2.4)], amp=0.15)
    if cross:  # stone mullion and transom
        ty = y0 + (y1 - y0) * 0.38
        cols = ((x0, cx - 0.8), (cx + 0.8, x1))
        rows = ((y0, ty - 0.8), (ty + 0.8, y1))
    else:  # glazing bars: each sash two panes wide and two high
        mid = (y0 + y1) / 2
        q0, q1 = (y0 + mid) / 2, (mid + y1) / 2
        cols = ((x0, cx - 0.4), (cx + 0.4, x1))
        rows = ((y0, q0 - 0.35), (q0 + 0.35, mid - 0.7), (mid + 0.7, q1 - 0.35), (q1 + 0.35, y1))
    for xa, xb in cols:
        for ya, yb in rows:
            if yb - ya > 2.2:
                hatch("hair", R(xa + 0.9, ya + 0.9, xb - 0.9, yb - 0.9), 0, glass)
    if consoles:  # the brackets under the pediment
        for x in (x0 - 2.4, x1 + 2.4):
            emit("hair", [(x, y0 - 2.5), (x, y0 + 4.5)], amp=0)
    if pediment == "tri":
        emit("hair", [(x0 - 3, y0 - 2.5), (cx, y0 - 2.5 - w * 0.28), (x1 + 3, y0 - 2.5), (x0 - 3, y0 - 2.5)], amp=0.2)
    elif pediment == "seg":
        emit("hair", arc(cx, y0 - 2.5 + w * 0.42, w * 0.62, 25, 155, 8), amp=0.2)
        emit("hair", [(x0 - 3, y0 - 2.5), (x1 + 3, y0 - 2.5)], amp=0.2)
    elif pediment == "cornice":
        emit("hair", [(x0 - 2.5, y0 - 3), (x1 + 2.5, y0 - 3)], amp=0.2)


def arched_light(cx, ybot, spring, r, glass=2.3, split=True):
    """Glass of a round-headed window, in panes: two lights below the
    springing (split) and the head above it."""
    if split:
        cols = ((cx - r, cx - 0.5), (cx + 0.5, cx + r))
    else:
        cols = ((cx - r, cx + r),)
    for xa, xb in cols:
        hatch("hair", R(xa + 0.9, spring + 0.8, xb - 0.9, ybot - 0.9), 0, glass)
    head = column_under_arch(arc(cx, spring, r - 0.9, 180, 0, 12), cx - r + 0.9, cx + r - 0.9, spring - 0.8)
    if head:
        hatch("hair", head, 0, glass)


def gibbs(x0, x1, base, s=1.0):
    """The Gibbs Building: Portland-white Palladian range south of the
    chapel. A rusticated ground floor of arched windows, two storeys of sash
    windows, a cornice on modillions and a balustrade; in the middle the
    archway through the building, a tall arched window over it, and a
    pediment."""

    def Y(h):
        return base - h * s

    top, cornice = Y(196), Y(182)
    bay = 44.0 * s
    mid = round((x0 + x1) / 2)
    cw = 30 * s  # half-width of the centrepiece
    rust_top = Y(64)
    # the pediment, standing in front of the balustrade
    pb = cornice - 1.5
    ped = [(mid - cw - 6 * s, pb), (mid, pb - 22 * s), (mid + cw + 6 * s, pb)]
    emit("line", closed(ped), amp=0.2)
    emit("hair", closed([(mid - cw - 0.5, pb - 2.6 * s), (mid, pb - 19.4 * s), (mid + cw + 0.5, pb - 2.6 * s)]), amp=0.15)
    emit("hair", arc(mid, pb - 8.8 * s, 3.4 * s, 0, 360, 12), amp=0)  # the cartouche
    hide(Poly(ped))
    # left corner: quoins
    y, k = base, 0
    while y > cornice + 14 * s:
        h = 8.5 * s
        w = (10 if k % 2 else 15) * s
        box("hair", x0, y - h, x0 + w, y, amp=0.2)
        y -= h
        k += 1
    emit("line", [(x0, base), (x0, cornice)], amp=0.3)
    # cornice: the crown moulding, modillions, the shadow under them
    emit("line", [(x0 - 4, cornice), (x1, cornice)], amp=0.3)
    emit("fine", [(x0 - 2, cornice + 4 * s), (x1, cornice + 4 * s)], amp=0.3)
    x = x0 + 2
    while x < x1 - 2:
        emit("hair", [(x, cornice + 4 * s), (x, cornice + 7.6 * s)], amp=0, step=10)
        emit("hair", [(x + 2.4 * s, cornice + 4 * s), (x + 2.4 * s, cornice + 7.6 * s)], amp=0, step=10)
        x += 7.4 * s
    hatch("hair", R(x0, cornice + 7.8 * s, x1, cornice + 10.4 * s), 0, 1.25)
    balustrade(x0 - 2, x1, top, cornice - 1.5, pitch=4.2 * s)
    # the centrepiece: pilasters with capitals, a tablet, the tall window
    for sx in (-1, 1):
        ex, ix = mid + sx * cw, mid + sx * (cw - 7 * s)
        emit("fine", [(ex, base), (ex, cornice + 10.4 * s)], amp=0.2)
        emit("hair", [(ix, rust_top - 4 * s), (ix, cornice + 15.5 * s)], amp=0.2)
        emit("hair", [(ex + sx * 1.5, cornice + 13 * s), (ix - sx * 1.5, cornice + 13 * s)], amp=0)
        emit("hair", [(ex + sx * 0.8, cornice + 15.5 * s), (ix - sx * 0.8, cornice + 15.5 * s)], amp=0)
    emit("hair", closed(R(mid - 15 * s, Y(167), mid + 15 * s, Y(155))), amp=0)
    emit("hair", closed(R(mid - 12.5 * s, Y(164.5), mid + 12.5 * s, Y(157.5))), amp=0)
    gw, spring = 11 * s, Y(126)
    key = [(mid - 2.4 * s, spring - gw - 4.8 * s), (mid + 2.4 * s, spring - gw - 4.8 * s), (mid + 1.6 * s, spring - gw + 0.2), (mid - 1.6 * s, spring - gw + 0.2)]
    emit("hair", closed(key), amp=0)
    hide(Poly(key))
    win = [(mid - gw, Y(84))] + arc(mid, spring, gw, 180, 0, 12) + [(mid + gw, Y(84))]
    emit("fine", win, amp=0.2)
    emit("hair", [(mid - gw - 3.4 * s, Y(84) - 1.6)] + arc(mid, spring, gw + 3.4 * s, 180, 0, 12) + [(mid + gw + 3.4 * s, Y(84) - 1.6)], amp=0.2)
    emit("fine", [(mid - gw - 5, Y(84) + 2.4), (mid + gw + 5, Y(84) + 2.4)], amp=0.15)
    emit("hair", [(mid - gw, spring), (mid + gw, spring)], amp=0)
    for xa, xb in ((mid - gw, mid - gw / 3), (mid - gw / 3, mid + gw / 3), (mid + gw / 3, mid + gw)):
        hatch("hair", R(xa + 0.9, spring + 0.9, xb - 0.9, Y(84) - 0.9), 0, 2.6)
    head = column_under_arch(arc(mid, spring, gw - 0.9, 180, 0, 12), mid - gw + 0.9, mid + gw - 0.9, spring - 0.9)
    if head:
        hatch("hair", head, 0, 2.6)
    hide(Poly(win))
    box("hair", mid - 9 * s, Y(80), mid + 9 * s, Y(68), amp=0)  # apron under it
    # the archway through the building, and the light at its far end
    aw, a_spring = 13 * s, Y(42)
    outer = [(mid - aw, base)] + arc(mid, a_spring, aw, 180, 0, 14) + [(mid + aw, base)]
    far = [(mid - aw * 0.55, base)] + arc(mid, a_spring + 5 * s, aw * 0.55, 180, 0, 10) + [(mid + aw * 0.55, base)]
    key = [(mid - 2.8 * s, a_spring - aw - 5.6 * s), (mid + 2.8 * s, a_spring - aw - 5.6 * s), (mid + 1.9 * s, a_spring - aw + 0.2), (mid - 1.9 * s, a_spring - aw + 0.2)]
    emit("hair", closed(key), amp=0)
    hide(Poly(key))
    emit("line", outer, amp=0.2)
    emit("fine", arc(mid, a_spring, aw + 4.5 * s, 180, 0, 14), amp=0.2)
    for a in (22.5, 45, 67.5, 112.5, 135, 157.5):
        c, n = math.cos(math.radians(a)), math.sin(math.radians(a))
        emit("hair", [(mid + aw * c, a_spring - aw * n), (mid + (aw + 4.5 * s) * c, a_spring - (aw + 4.5 * s) * n)], amp=0, step=10)
    emit("hair", far, amp=0.1)
    hatch("hair", outer + list(reversed(far)), 90, 1.6)
    hatch("hair", outer + list(reversed(far)), 0, 2.2)
    hatch("hair", far, 90, 3.4)
    hide(Poly(outer))
    # the bays either side of it
    for k in range(-8, 9):
        cx = mid + k * bay
        if k == 0 or cx < x0 + 20 or cx > x1 - 14:
            continue
        sash_window(cx, Y(130), Y(80), 15 * s, pediment="tri" if k % 2 == 0 else "seg", glass=2.9, consoles=True)
        sash_window(cx, Y(160), Y(138), 14 * s, pediment="cornice", glass=2.9)
        box("hair", cx - 6.5 * s, Y(76), cx + 6.5 * s, Y(67), amp=0)  # apron
        # ground floor: a round-headed window in a rusticated surround
        key = [(cx - 2.2 * s, Y(52)), (cx + 2.2 * s, Y(52)), (cx + 1.5 * s, Y(47.6)), (cx - 1.5 * s, Y(47.6))]
        emit("hair", closed(key), amp=0)
        hide(Poly(key))
        opening = [(cx - 8 * s, Y(8))] + arc(cx, Y(40), 8 * s, 180, 0, 10) + [(cx + 8 * s, Y(8))]
        emit("fine", opening, amp=0.2)
        emit("hair", arc(cx, Y(40), 11.5 * s, 180, 0, 10), amp=0.2)
        for a in (35, 65, 115, 145):
            c, n = math.cos(math.radians(a)), math.sin(math.radians(a))
            emit("hair", [(cx + 8 * s * c, Y(40) - 8 * s * n), (cx + 11.5 * s * c, Y(40) - 11.5 * s * n)], amp=0, step=10)
        emit("fine", [(cx - 10.5 * s, Y(8) + 1.6), (cx + 10.5 * s, Y(8) + 1.6)], amp=0.1)
        arched_light(cx, Y(8), Y(40), 8 * s, glass=2.4)
        hide(Poly(opening))
    # rustication: courses of stone with staggered joints
    emit("fine", [(x0, rust_top), (x1, rust_top)], amp=0.3)
    emit("fine", [(x0, rust_top - 4 * s), (x1, rust_top - 4 * s)], amp=0.3)
    y, row = rust_top + 7 * s, 0
    while y < base - 2:
        emit("hair", [(x0 + 15 * s, y), (x1, y)], amp=0.35, step=8)
        x = x0 + 21 * s + (12 * s if row % 2 else 0)
        while x < x1:
            emit("hair", [(x, y - 7 * s + 0.9), (x, y - 0.9)], amp=0, step=10)
            x += 24 * s
        y += 7 * s
        row += 1
    emit("fine", [(x0, Y(6)), (x1, Y(6))], amp=0.3)
    hide(Poly(R(x0 - 4, top - 1, x1 + 10, base + 2)))


SIDE_X0 = TR0 + 46  # outer face of the south-west turret
SIDE_D = 300.0  # distance to the west front, in metres along the side
SIDE_L = 1300.0  # units from the south-west corner to the vanishing point


def side_t(d):
    return d / (d + SIDE_D)


def side_pt(d, h):
    """Point on the chapel's south side, d metres east of the west front and
    h units above its foot. One-point perspective: the west front faces the
    viewer square on and the side runs back to a vanishing point at eye
    level, off to the right."""
    t = side_t(d)
    return (SIDE_X0 + t * SIDE_L, HZ - (h - EYE_H) * (1 - t))


def turret(x0, base, s=1.0, lantern=True, shade=True, layer_edge="line"):
    """Octagonal corner turret, flat face to the viewer, with its crown of
    pinnacles and crocketed ogee cupola."""

    def Y(h):
        return base - h * s

    a, b = 13.5 * s, 19 * s
    xa, xb, xc, xd = x0, x0 + a, x0 + a + b, x0 + 2 * a + b
    mid = (xb + xc) / 2
    # ── crown pinnacles at the octagon's visible angles (front-most)
    for px in (xa, xb, xc, xd):
        pw = 2.5 * s
        spire = [(px - pw, Y(408)), (px - pw, Y(418)), (px, Y(440)), (px + pw, Y(418)), (px + pw, Y(408))]
        emit("fine", spire, amp=0.15, step=3)
        for h in (422, 428, 434):
            ww = pw * (440 - h) / 22 + 1.2 * s
            emit("hair", [(px - ww, Y(h)), (px - ww - 1.4 * s, Y(h + 1.6))], amp=0, step=10)
            emit("hair", [(px + ww, Y(h)), (px + ww + 1.4 * s, Y(h + 1.6))], amp=0, step=10)
        emit("hair", arc(px, Y(442), 1.3 * s, 0, 360, 6), amp=0)
        hide(Poly(spire))
    # ── crown: battlemented band on top of the shaft
    yb, yt = Y(398), Y(408)
    pts = [(xa - 2 * s, yb), (xa - 2 * s, yt)]
    x = xa - 2 * s
    up = True
    while x < xd + 2 * s - 0.1:
        nx = min(x + 3.4 * s, xd + 2 * s)
        y = yt if up else yt + 3.2 * s
        pts += [(x, y), (nx, y)]
        x = nx
        up = not up
    pts += [(xd + 2 * s, yt), (xd + 2 * s, yb)]
    emit("fine", pts, amp=0.1, step=3)
    emit("fine", [(xa - 2 * s, yb), (xd + 2 * s, yb)], amp=0.15)
    hide(Poly([(xa - 2 * s, yb), (xa - 2 * s, yt), (xd + 2 * s, yt), (xd + 2 * s, yb)]))
    # ── crocketed ogee cupola
    w0 = 15.5 * s
    prof = []
    for k in range(25):
        t = k / 24
        w = w0 * (1 - t) ** 1.45 * (1 + 2.3 * t) ** 0.9
        prof.append((w, Y(404 + 68 * t)))
    left = [(mid - w, y) for w, y in prof]
    right = [(mid + w, y) for w, y in prof]
    emit("fine", left, amp=0.15, step=3)
    emit("fine", right, amp=0.15, step=3)
    for k in range(2, 23, 3):  # crockets climbing the ribs
        w, y = prof[k]
        emit("hair", [(mid - w, y), (mid - w - 2.2 * s, y - 1.2 * s), (mid - w - 1.6 * s, y - 2.6 * s)], amp=0, step=10)
        emit("hair", [(mid + w, y), (mid + w + 2.2 * s, y - 1.2 * s), (mid + w + 1.6 * s, y - 2.6 * s)], amp=0, step=10)
    emit("hair", [(mid, y) for w, y in prof], amp=0.1, step=3)
    emit("hair", [(mid - 0.55 * w, y) for w, y in prof], amp=0.1, step=3)
    emit("hair", [(mid + 0.55 * w, y) for w, y in prof], amp=0.1, step=3)
    if shade:
        hatch("hair", [(mid + 0.55 * w, y) for w, y in prof] + list(reversed(right)), 0, 2.2)
    hide(Poly(left + list(reversed(right))))
    # ── finial
    emit("fine", [(mid, Y(472)), (mid, Y(494))], amp=0)
    emit("hair", arc(mid, Y(478), 2.2 * s, 0, 360, 8), amp=0)
    emit("hair", [(mid - 2.4 * s, Y(489)), (mid + 2.4 * s, Y(489))], amp=0)
    hide(Poly(R(mid - 2.6 * s, Y(494), mid + 2.6 * s, Y(470))))
    # ── shaft
    for x, lay in ((xa, layer_edge), (xb, "fine"), (xc, "fine"), (xd, layer_edge)):
        emit(lay, [(x, Y(0)), (x, Y(398))], amp=0.3)
    emit("line", [(xa - 3 * s, Y(0)), (xa - 3 * s, Y(13)), (xa, Y(17))], amp=0.2)
    emit("line", [(xd + 3 * s, Y(0)), (xd + 3 * s, Y(13)), (xd, Y(17))], amp=0.2)
    courses = (55, 110, 165, 220, 275, 312, 330, 364)
    for h in courses:
        emit("fine", [(xa - 1.6 * s, Y(h)), (xd + 1.6 * s, Y(h))], amp=0.15)
        emit("hair", [(xa - 1 * s, Y(h) + 2.3 * s), (xd + 1 * s, Y(h) + 2.3 * s)], amp=0.15)
    stages = [(17, 55), (55, 110), (110, 165), (165, 220), (220, 275), (275, 312), (330, 364), (364, 398)]
    for i, (h0, h1) in enumerate(stages):
        open_lantern = lantern and h0 >= 330
        # blind panel (or open lantern light) on the front face
        px0, px1 = xb + 3.2 * s, xc - 3.2 * s
        hw = (px1 - px0) / 2
        sy = Y(h1) + 4 * s + hw * 1.25
        head = pointed_arch((px0 + px1) / 2, sy, hw, hw * 1.25)
        panel = [(px0, Y(h0) - 2.5 * s)] + head + [(px1, Y(h0) - 2.5 * s)]
        emit("hair", panel, amp=0.1, step=3)
        if open_lantern:
            hatch("hair", panel, 0, 1.9)
        elif i in (2, 4):
            slit = R(mid - 1.4 * s, Y(h0 + 22), mid + 1.4 * s, Y(h0 + 10))
            hatch("hair", slit, 0, 1.4)
            emit("hair", closed(slit), amp=0)
        # narrow panels on the oblique faces
        for fx0, fx1 in ((xa + 2.4 * s, xb - 2.4 * s), (xc + 2.4 * s, xd - 2.4 * s)):
            fhw = (fx1 - fx0) / 2
            fsy = Y(h1) + 4 * s + fhw * 1.25
            fhead = pointed_arch((fx0 + fx1) / 2, fsy, fhw, fhw * 1.25)
            fpanel = [(fx0, Y(h0) - 2.5 * s)] + fhead + [(fx1, Y(h0) - 2.5 * s)]
            emit("hair", fpanel, amp=0.1, step=3)
            if open_lantern:
                hatch("hair", fpanel, 0, 1.9)
    if shade:
        hatch("hair", R(xc + 1.2, Y(398), xd - 0.8, Y(0)), 90, 2.3, broken=0.35)
    hide(Poly(R(xa - 3.2 * s, Y(398), xd + 3.2 * s, Y(0) + 1)))


def chapel_front():
    """King's College Chapel, west front: the great window between turrets."""
    TL1, TR1 = TL0 + 46, TR0 + 46

    def Y(h):
        return GROUND - h

    turret(TL0, GROUND, 1.0, shade=True)
    turret(TR0, GROUND, 1.0, shade=True)
    fx0, fx1 = TL1, TR0
    # parapet: battlements and small pinnacles
    emit("fine", [(fx0, Y(306)), (fx1, Y(306))], amp=0.15)
    emit("fine", [(fx0, Y(309.5)), (fx1, Y(309.5))], amp=0.15)
    pts = [(fx0, Y(312))]
    x, up, k = fx0, True, 0
    while x < fx1 - 0.1:
        nx = min(x + (6.5 if up else 4.6), fx1)
        y = Y(330) if up else Y(323.5)
        pts += [(x, y), (nx, y)]
        x, up = nx, not up
    emit("fine", pts, amp=0.1, step=3)
    for px in (CX - 38, CX, CX + 38):
        spire = [(px - 2.2, Y(330)), (px, Y(348)), (px + 2.2, Y(330))]
        emit("hair", spire, amp=0, step=3)
        emit("hair", arc(px, Y(349.5), 1.2, 0, 360, 6), amp=0)
    # small quatrefoil piercings in the parapet
    x = fx0 + 6
    while x < fx1 - 4:
        emit("hair", arc(x, Y(317), 1.6, 0, 360, 8), amp=0)
        x += 11.2
    # great west window: label, mouldings, tracery, glass
    sill, spring = Y(107), Y(203)
    outer = pointed_arch(CX, spring, 58, 65)
    inner = pointed_arch(CX, spring, 54, 61)
    label = pointed_arch(CX, spring, 63, 70)
    emit("fine", [(CX - 63, spring + 6)] + label + [(CX + 63, spring + 6)], amp=0.2, step=3)
    emit("line", [(CX - 58, sill)] + outer + [(CX + 58, sill)], amp=0.2, step=3)
    emit("fine", [(CX - 54, sill)] + inner + [(CX + 54, sill)], amp=0.2, step=3)
    emit("fine", [(CX - 61, sill), (CX + 61, sill)], amp=0.15)
    emit("hair", [(CX - 61, sill + 3.5), (CX + 61, sill + 3.5)], amp=0.15)
    # reveal between the outer and inner mouldings: shaded on the left
    reveal = [(CX - 58, sill)] + [p for p in outer if p[0] <= CX] + list(reversed([p for p in inner if p[0] <= CX])) + [(CX - 54, sill)]
    hatch("hair", reveal, 75, 2.0)
    mull = [CX - 54 + 12 * k for k in range(1, 9)]
    tr1 = Y(155)
    head_tr = Y(246)
    for mx in mull:
        top = arch_y(inner, mx)
        emit("fine", [(mx, sill), (mx, top)], amp=0.1)
    for ty in (tr1, spring):
        emit("fine", [(CX - 54, ty), (CX + 54, ty)], amp=0.1)
        emit("hair", [(CX - 54, ty + 1.6), (CX + 54, ty + 1.6)], amp=0.1)
    xs = [x for x in frange(CX - 54, CX + 54, 2) if arch_y(inner, x) is not None and arch_y(inner, x) < head_tr]
    if xs:
        emit("fine", [(xs[0], head_tr), (xs[-1], head_tr)], amp=0.1)
    sub_l = pointed_arch(CX - 27, spring, 27, 31)
    sub_r = pointed_arch(CX + 27, spring, 27, 31)
    emit("fine", sub_l, amp=0.1, step=3)
    emit("fine", sub_r, amp=0.1, step=3)
    # supermullion tracery: smaller arches over each pair of lights, and a
    # roundel with a quatrefoil in the crown of the window
    for c in (CX - 40.5, CX - 13.5, CX + 13.5, CX + 40.5):
        emit("hair", pointed_arch(c, spring, 13.5, 15.5), amp=0, step=3)
    emit("hair", arc(CX, spring - 45, 7.5, 0, 360, 20), amp=0)
    for k in range(4):
        a = 45 + 90 * k
        emit("hair", arc(CX + 3.6 * math.cos(math.radians(a)), spring - 45 - 3.6 * math.sin(math.radians(a)), 3.0, a - 80, a + 80, 6), amp=0)
    # glass: each light hatched separately so the stone tracery stays light
    edges = [CX - 54] + mull + [CX + 54]
    for xa, xb in zip(edges, edges[1:]):
        for (y_lo, y_hi) in ((sill - 1.2, tr1 + 1.8), (tr1 - 1.2, spring + 1.8)):
            hatch("hair", R(xa + 1.4, y_hi, xb - 1.4, y_lo), 0, 2.15)
            # cusped head of each light, just under the transom
            hw = (xb - xa) / 2 - 1.4
            emit("hair", pointed_arch((xa + xb) / 2, y_hi + 5.5, hw, hw * 1.1), amp=0, step=3)
        col = column_under_arch(inner, xa + 1.4, xb - 1.4, spring - 1.2, inset=1.6)
        if col:
            hatch("hair", col, 0, 2.15)
    # spandrels either side of the window: Perpendicular panelling
    for side in (-1, 1):
        x_lo, x_hi = (fx0 + 2, CX - 4) if side < 0 else (CX + 4, fx1 - 2)
        x = x_lo + 3
        while x < x_hi - 1:
            ly = arch_y(label, x)
            y_bottom = Y(203) if ly is None else ly - 2.5
            if y_bottom > Y(305) + 6:
                emit("hair", [(x, Y(305) + 1.5), (x, y_bottom)], amp=0, step=6)
                emit("hair", pointed_arch(x + 3.8, Y(305) + 8, 3.8, 4.4), amp=0, step=3)
            x += 7.6
    # below the window: heraldry band, flanking panels, the west door
    emit("fine", [(fx0, Y(104)), (fx1, Y(104))], amp=0.15)
    for side in (-1, 1):
        rx = CX + side * 41
        emit("hair", arc(rx, Y(90), 6.2, 0, 360, 18), amp=0)
        for k in range(5):
            a = 90 + 72 * k
            emit("hair", arc(rx + 3.2 * math.cos(math.radians(a)), Y(90) - 3.2 * math.sin(math.radians(a)), 2.4, a - 70, a + 70, 5), amp=0)
        emit("hair", arc(rx, Y(90), 1.4, 0, 360, 6), amp=0)
        # portcullis
        px = CX + side * 41
        pg = R(px - 6, Y(76), px + 6, Y(62))
        emit("hair", closed(pg), amp=0)
        for k in range(1, 4):
            emit("hair", [(px - 6 + 3 * k, Y(76)), (px - 6 + 3 * k, Y(60))], amp=0)
            emit("hair", [(px - 6, Y(76) + 3.5 * k), (px + 6, Y(76) + 3.5 * k)], amp=0)
    # crowned shield over the door
    sh = [(CX - 7, Y(98)), (CX + 7, Y(98)), (CX + 7, Y(90)), (CX, Y(83)), (CX - 7, Y(90)), (CX - 7, Y(98))]
    emit("hair", sh, amp=0, step=3)
    emit("hair", [(CX - 7, Y(99)), (CX - 7, Y(103)), (CX - 3.5, Y(100)), (CX, Y(103.5)), (CX + 3.5, Y(100)), (CX + 7, Y(103)), (CX + 7, Y(99))], amp=0, step=3)
    for side in (-1, 1):
        for x_lo in ((fx0 + 3, CX - 30) if side < 0 else (CX + 30, fx1 - 3),):
            a_, b_ = sorted(x_lo)
            x = a_ + 2
            while x < b_ - 2:
                emit("hair", [(x, Y(13)), (x, Y(48))], amp=0, step=6)
                emit("hair", pointed_arch(x + 2.6, Y(48) + 1, 2.6, 3.2), amp=0, step=3)
                x += 5.2
    door_spring = Y(55)
    d_out = tudor_arch(CX, door_spring, 24, 17)
    d_mid = tudor_arch(CX, door_spring, 20.5, 14.5)
    d_in = tudor_arch(CX, door_spring, 17, 12)
    emit("line", [(CX - 24, Y(0))] + d_out + [(CX + 24, Y(0))], amp=0.15, step=3)
    emit("hair", [(CX - 20.5, Y(0))] + d_mid + [(CX + 20.5, Y(0))], amp=0.15, step=3)
    emit("fine", [(CX - 17, Y(0))] + d_in + [(CX + 17, Y(0))], amp=0.15, step=3)
    opening = [(CX - 17, Y(0))] + d_in + [(CX + 17, Y(0))]
    hatch("hair", opening, 90, 2.1)
    hatch("hair", [(CX - 24, Y(0))] + d_out + [(CX + 24, Y(0))] + list(reversed([(CX - 20.5, Y(0))] + d_mid + [(CX + 20.5, Y(0))])), 60, 2.6)
    emit("fine", [(CX - 31, Y(66)), (CX - 31, Y(78)), (CX + 31, Y(78)), (CX + 31, Y(66))], amp=0.1)
    emit("hair", [(CX - 34, Y(66)), (CX - 28, Y(66))], amp=0)
    emit("hair", [(CX + 28, Y(66)), (CX + 34, Y(66))], amp=0)
    for side in (-1, 1):
        emit("hair", arc(CX + side * 19, Y(68.5), 3, 0, 360, 10), amp=0)
    # plinth
    emit("line", [(fx0, Y(12)), (fx1, Y(12))], amp=0.15)
    emit("fine", [(fx0, Y(15)), (fx1, Y(15))], amp=0.15)
    emit("bold", [(TL0 - 6, Y(0)), (TR1 + 6, Y(0))], amp=0.3)
    hide(Poly(R(fx0, Y(331), fx1, Y(0) + 1)))
    for px in (CX - 38, CX, CX + 38):
        hide(Poly([(px - 2.4, Y(330)), (px, Y(350)), (px + 2.4, Y(330))]))


BAYS = [k * 88 / 12 for k in range(13)]


def side_pinnacles():
    """The south side's buttresses, each crowned with a crocketed pinnacle."""
    bays = BAYS
    for k in range(1, 12):
        d = bays[k]
        t = side_t(d)
        sc = 1 - t
        x, y_base = side_pt(d, 326)
        _, y_tip = side_pt(d, 392)
        pw = 4.4 * sc
        xm = x + 4.5 * sc
        spire = [(xm - pw, y_base), (xm - pw, y_base - 16 * sc), (xm, y_tip), (xm + pw, y_base - 16 * sc), (xm + pw, y_base)]
        emit("fine", spire, amp=0.1, step=3)
        hatch("hair", [(xm, y_tip), (xm + pw, y_base - 16 * sc), (xm + pw, y_base), (xm, y_base)], 90, 1.7)
        for f in (0.35, 0.55, 0.75):
            yy = y_base - 16 * sc - (y_base - 16 * sc - y_tip) * f
            ww = pw * (1 - f) + 0.8
            emit("hair", [(xm - ww, yy), (xm - ww - 1.6 * sc, yy + 1.4 * sc)], amp=0, step=10)
            emit("hair", [(xm + ww, yy), (xm + ww + 1.6 * sc, yy + 1.4 * sc)], amp=0, step=10)
        emit("hair", arc(xm, y_tip - 1.6 * sc, 1.3 * sc, 0, 360, 6), amp=0)
        hide(Poly(spire))
        # the buttress below it: a narrow face standing proud of the wall
        fin_w = 9 * sc
        _, yf_top = side_pt(d, 326)
        _, yf_bot = side_pt(d, 0)
        fin = R(x, yf_top, x + fin_w, yf_bot)
        emit("fine", [(x, yf_top), (x, yf_bot)], amp=0.2)
        emit("fine", [(x + fin_w, yf_top), (x + fin_w, yf_bot)], amp=0.2)
        for hh in (110, 186, 256):
            _, yy = side_pt(d, hh)
            emit("hair", [(x - 1, yy), (x + fin_w + 1, yy - 2.5 * sc)], amp=0)
        hide(Poly(fin))


def side_wall():
    """The south side, receding east behind the Gibbs Building: twelve bays
    of great windows above the side chapels, and the battlemented parapet."""
    bays = BAYS
    # parapet along the top, with battlements
    para = [side_pt(d, 312) for d in frange(0, 88, 2)]
    emit("fine", para, amp=0.2)
    emit("hair", [side_pt(d, 309) for d in frange(0, 88, 2)], amp=0.2)
    pts = []
    d, up = 0.0, True
    while d < 88:
        nd = min(d + (0.62 if up else 0.44), 88)
        h = 328 if up else 322
        pts += [side_pt(d, h), side_pt(nd, h)]
        d, up = nd, not up
    emit("fine", [side_pt(0, 312)] + pts, amp=0.1, step=3)
    # side chapels' parapet
    emit("fine", [side_pt(d, 110) for d in frange(0, 88, 2)], amp=0.2)
    emit("hair", [side_pt(d, 104) for d in frange(0, 88, 2)], amp=0.2)
    for k in range(12):
        d0, d1 = bays[k], bays[k + 1]
        dc = (d0 + d1) / 2
        # great window: pointed arch, five lights, one transom
        hw = 2.55 * M
        arch_local = pointed_arch(0, 0, hw, hw * 1.12)
        def map_local(u, h):
            return side_pt(dc + u / M, h)
        spring_h = 236
        outline = [map_local(-hw, 128)] + [map_local(u, spring_h - v) for u, v in arch_local] + [map_local(hw, 128)]
        emit("fine", outline, amp=0.15, step=3)
        for j in range(1, 5):
            u = -hw + 2 * hw * j / 5
            top_v = arch_y(arch_local, u)
            emit("hair", [map_local(u, 128), map_local(u, spring_h - (top_v if top_v is not None else 0))], amp=0, step=4)
        emit("hair", [map_local(-hw, 182), map_local(hw, 182)], amp=0)
        for uc in (-hw / 2, hw / 2):  # tracery in the head: two sub-arches
            sub = pointed_arch(uc, 0, hw / 2, hw * 0.6)
            emit("hair", [map_local(u, spring_h - v) for u, v in sub], amp=0, step=3)
        glass = [map_local(-hw + 1, 129)] + [map_local(u * 0.94, spring_h - v - 1.5) for u, v in arch_local] + [map_local(hw - 1, 129)]
        hatch("hair", glass, 0, 2.3)
        # side chapel window: four-centred, lower down
        sw = 1.7 * M
        tud = tudor_arch(0, 0, sw, sw * 0.55)
        souter = [map_local(-sw, 22)] + [map_local(u, 82 - v) for u, v in tud] + [map_local(sw, 22)]
        emit("hair", souter, amp=0.1, step=3)
        hatch("hair", souter, 0, 2.2)
    # wall edges: the line along the foot and a light tone on the side
    emit("fine", [side_pt(d, 0) for d in frange(0, 88, 4)], amp=0.3)
    side_poly = [side_pt(0, 330), side_pt(88, 330), side_pt(88, 0), side_pt(0, 0)]
    hatch("hair", side_poly, 90, 3.4, broken=0.35)
    hide(Poly(side_poly))


def se_turret():
    sc = 1 - side_t(88)
    xr, yb = side_pt(88, 0)
    turret(xr - 46 * sc, yb, sc, shade=True)


def ne_turret():
    """The far (north-east) turret: only its top shows above the roof."""
    sc = (1 - side_t(88)) * 0.985
    xr, yb = side_pt(88, 0)
    turret(xr - 208 * (1 - side_t(88)), yb, sc, shade=True, layer_edge="fine")


def segment(cx, yb, c, rise, n=12):
    """A segmental arc over a chord of half-width c at height yb, rising
    `rise` above it, from left to right."""
    r = (c * c + rise * rise) / (2 * rise)
    a = math.degrees(math.asin(min(1.0, c / r)))
    return arc(cx, yb - rise + r, r, 90 + a, 90 - a, n)


def cupola(cx, base, s):
    """The small lead cupola on Clare's roof: an octagonal drum with
    round-headed openings, a dome and a ball finial."""

    def Y(h):
        return base - h * s

    w = 7.5 * s
    dome = [(cx + w * math.cos(math.radians(a)), Y(15) - 1.05 * w * math.sin(math.radians(a))) for a in range(0, 181, 10)]
    tip = Y(15) - 1.05 * w
    emit("fine", [(cx, tip), (cx, tip - 7 * s)], amp=0)
    emit("hair", arc(cx, tip - 3.6 * s, 1.5 * s, 0, 360, 8), amp=0)
    hide(Poly(R(cx - 1.7 * s, tip - 7.5 * s, cx + 1.7 * s, tip)))
    emit("fine", dome, amp=0.1)
    for f in (-0.55, 0.0, 0.55):  # ribs
        emit("hair", [(cx + f * w * math.cos(math.radians(t)), Y(15) - 1.05 * w * math.sin(math.radians(t))) for t in range(0, 91, 15)], amp=0)
    hatch("hair", [(cx + 0.55 * w * math.cos(math.radians(t)), Y(15) - 1.05 * w * math.sin(math.radians(t))) for t in range(0, 91, 15)] + [p for p in dome if p[0] >= cx + 0.55 * w * 0.99][::-1], 90, 1.5)
    hide(Poly(dome))
    emit("fine", [(cx - w - 1.2 * s, Y(15)), (cx + w + 1.2 * s, Y(15))], amp=0.1)
    for x in (cx - w, cx - w * 0.42, cx + w * 0.42, cx + w):
        emit("fine" if abs(x - cx) > w * 0.5 else "hair", [(x, Y(0)), (x, Y(15))], amp=0)
    for ox, hw in ((-0.71, 0.8), (0.0, 1.2), (0.71, 0.8)):
        x = cx + ox * w
        op = [(x - hw * s, Y(3))] + arc(x, Y(10), hw * s, 180, 0, 5) + [(x + hw * s, Y(3))]
        emit("hair", op, amp=0)
        hatch("hair", op, 90, 0.9)
    hide(Poly(R(cx - w - 1.2 * s, Y(15), cx + w + 1.2 * s, Y(0))))


def flagpole(x, foot, top, s):
    """One of the two bare flagpoles on Clare's roof."""
    emit("fine", [(x, foot), (x + 0.2, top)], amp=0.1)
    emit("hair", arc(x + 0.2, top - 1.4 * s, 1.3 * s, 0, 360, 8), amp=0)
    hide(Poly(R(x - 1.0, top - 3 * s, x + 1.2, foot)))


def clare_range(x0, x1, base, s, bay, chimneys, centre_bay=None, north=False, cupola_x=None, poles=()):
    """Clare College: a long classical range of three storeys, its windows
    stone crosses, with a cornice on dentils and a balustrade, a dormer over
    every bay and tall chimney stacks. north: the north range, with
    round-headed windows on the ground floor and arched dormers."""

    def Y(h):
        return base - h * s

    cornice = Y(160)
    bal_top = Y(174)
    nb = max(1, int(round((x1 - x0) / bay)))
    bw = (x1 - x0) / nb
    # the frontispiece's segmental pediment, in front of the balustrade
    if centre_bay is not None:
        fx = x0 + (centre_bay + 0.5) * bw
        c = bw * 0.62
        outer = segment(fx, Y(166), c, 18 * s)
        emit("fine", [(fx - c, Y(166))] + outer + [(fx + c, Y(166)), (fx - c, Y(166))], amp=0.15)
        emit("hair", segment(fx, Y(166) - 2.6 * s, c - 3.5, 13 * s), amp=0.1)
        emit("hair", arc(fx, Y(173), 3.2 * s, 0, 360, 10), amp=0)  # a cartouche
        hide(Poly([(fx - c, Y(166))] + outer + [(fx + c, Y(166))]))
    # cornice on a row of dentils, the frieze in shadow, the balustrade
    emit("line", [(x0 - 2, cornice), (x1 + 2, cornice)], amp=0.3)
    emit("fine", [(x0, cornice + 3.5 * s), (x1, cornice + 3.5 * s)], amp=0.3)
    x = x0 + 1.6
    while x < x1:
        emit("hair", [(x, cornice + 3.5 * s), (x, cornice + 6.2 * s)], amp=0, step=10)
        x += 3.2 * s
    emit("hair", [(x0, cornice + 6.2 * s), (x1, cornice + 6.2 * s)], amp=0.3)
    hatch("hair", R(x0, cornice + 6.8 * s, x1, cornice + 9.4 * s), 0, 1.3)
    balustrade(x0 - 1, x1 + 1, bal_top, cornice - 1.5, pitch=4.2 * s)
    # piers at intervals along the balustrade
    for i in range(0, nb + 1, 2):
        px = x0 + i * bw
        box("hair", px - 2.4 * s, bal_top - 1, px + 2.4 * s, cornice - 1, amp=0)
    # string courses between the storeys
    for h in (56, 110):
        emit("fine", [(x0, Y(h)), (x1, Y(h))], amp=0.3)
        emit("hair", [(x0, Y(h) - 2.4 * s), (x1, Y(h) - 2.4 * s)], amp=0.3)
    for i in range(nb):
        cx = x0 + (i + 0.5) * bw
        ped = "tri" if i % 2 == 0 else "seg"
        if centre_bay is not None and i == centre_bay:
            # frontispiece: pilasters up to the pediment, the doorway, a
            # pedimented window over it
            for sx in (-1, 1):
                px = cx + sx * bw * 0.48
                emit("fine", [(px, Y(0)), (px, Y(166))], amp=0.2)
                emit("hair", [(px - 3 * s, Y(157)), (px + 3 * s, Y(157))], amp=0)
            door = [(cx - 7 * s, Y(0))] + arc(cx, Y(34), 7 * s, 180, 0, 10) + [(cx + 7 * s, Y(0))]
            emit("fine", door, amp=0.2)
            emit("hair", arc(cx, Y(34), 9.5 * s, 180, 0, 10), amp=0.1)
            hatch("hair", door, 90, 2.0)
            sash_window(cx, Y(100), Y(66), 13 * s, pediment="tri", cross=True)
            sash_window(cx, Y(152), Y(120), 13 * s, pediment="cornice", cross=True)
            continue
        if north:  # tall round-headed windows on the ground floor
            ww = 7.2 * s
            win = [(cx - ww, Y(4))] + arc(cx, Y(40), ww, 180, 0, 10) + [(cx + ww, Y(4))]
            key = [(cx - 1.8 * s, Y(40) - ww - 3.2 * s), (cx + 1.8 * s, Y(40) - ww - 3.2 * s), (cx + 1.2 * s, Y(40) - ww + 0.3), (cx - 1.2 * s, Y(40) - ww + 0.3)]
            emit("hair", closed(key), amp=0)
            hide(Poly(key))
            emit("fine", win, amp=0.2)
            emit("hair", arc(cx, Y(40), ww + 2.2 * s, 180, 0, 10), amp=0.1)
            emit("fine", [(cx - ww - 2.6, Y(4) + 2.2), (cx + ww + 2.6, Y(4) + 2.2)], amp=0.15)
            emit("hair", [(cx - ww, Y(40)), (cx + ww, Y(40))], amp=0)
            arched_light(cx, Y(4), Y(40), ww, glass=2.2)
            hide(Poly(win))
        else:
            sash_window(cx, Y(46), Y(12), 14 * s, pediment="cornice", cross=True)
        sash_window(cx, Y(100), Y(66), 14 * s, pediment=ped, cross=True)
        sash_window(cx, Y(150), Y(120), 13 * s, cross=True)
        # pilaster strips between the bays, with their capitals
        px = x0 + i * bw
        if i:
            emit("hair", [(px - 1.6 * s, Y(2)), (px - 1.6 * s, Y(157))], amp=0.2, step=8)
            emit("hair", [(px + 1.6 * s, Y(2)), (px + 1.6 * s, Y(157))], amp=0.2, step=8)
            emit("hair", [(px - 3.2 * s, Y(157)), (px + 3.2 * s, Y(157))], amp=0)
    emit("line", [(x0, Y(0)), (x0, cornice)], amp=0.3)
    emit("line", [(x1, Y(0)), (x1, cornice)], amp=0.3)
    emit("fine", [(x0, Y(6)), (x1, Y(6))], amp=0.3)
    hide(Poly(R(x0 - 3, bal_top - 1, x1 + 3, Y(0) + 1)))
    # chimney stacks (in front of the roof), a sunk panel on each face
    for cx in chimneys:
        cw = 24 * s
        ctop = Y(236)
        stack = R(cx - cw / 2, ctop + 5 * s, cx + cw / 2, bal_top)
        cap = R(cx - cw / 2 - 2.5 * s, ctop, cx + cw / 2 + 2.5 * s, ctop + 5 * s)
        emit("fine", closed(cap), amp=0.2)
        emit("fine", [(cx - cw / 2, ctop + 5 * s), (cx - cw / 2, bal_top)], amp=0.3)
        emit("fine", [(cx + cw / 2, ctop + 5 * s), (cx + cw / 2, bal_top)], amp=0.3)
        emit("hair", [(cx - cw / 2, ctop + 9 * s), (cx + cw / 2, ctop + 9 * s)], amp=0.2)
        emit("hair", closed(R(cx - cw / 2 + 3.6 * s, ctop + 13 * s, cx + cw / 2 - 3.6 * s, bal_top - 6 * s)), amp=0)
        hatch("hair", R(cx + cw * 0.1, ctop + 5 * s, cx + cw / 2, bal_top), 90, 2.3)
        for k in (-1, 1):  # pots
            pot = R(cx + k * cw * 0.25 - 2.2 * s, ctop - 6 * s, cx + k * cw * 0.25 + 2.2 * s, ctop)
            emit("hair", closed(pot), amp=0)
            hide(Poly(pot))
        hide(Poly(cap))
        hide(Poly(stack))
    # a dormer over every bay: pedimented, or arched on the north range
    for i in range(nb):
        cx = x0 + (i + 0.5) * bw
        if centre_bay is not None and i == centre_bay:
            continue
        dw, foot = 13.5 * s, bal_top + 2
        if north:
            dor = [(cx - dw / 2, foot)] + arc(cx, Y(184), dw / 2, 180, 0, 8) + [(cx + dw / 2, foot)]
        elif i % 2 == 0:
            dor = [(cx - dw / 2, foot), (cx - dw / 2, Y(184)), (cx - dw / 2 - 1.6 * s, Y(184)), (cx, Y(197)), (cx + dw / 2 + 1.6 * s, Y(184)), (cx + dw / 2, Y(184)), (cx + dw / 2, foot)]
        else:
            dor = [(cx - dw / 2, foot), (cx - dw / 2, Y(184)), (cx - dw / 2 - 1.6 * s, Y(184))] + segment(cx, Y(184), dw / 2 + 1.6 * s, 6 * s, 8) + [(cx + dw / 2 + 1.6 * s, Y(184)), (cx + dw / 2, Y(184)), (cx + dw / 2, foot)]
        emit("hair", dor, amp=0.1, step=3)
        hatch("hair", R(cx - dw * 0.3, Y(182), cx + dw * 0.3, foot - 0.5), 0, 1.8)
        hide(Poly(dor))
    if cupola_x is not None:
        cupola(cupola_x, Y(195), s)
    for x in poles:
        flagpole(x, Y(193), Y(248), s)
    roof = R(x0 + 4, Y(196), x1 - 4, bal_top)
    emit("hair", [(x0 + 4, Y(196)), (x1 - 4, Y(196))], amp=0.4, step=8)
    hatch("hair", roof, 18, 4.4, broken=0.4)
    hide(Poly(roof))


def clare():
    clare_range(200, 985, GROUND, 1.0, 46, chimneys=(276, 404, 530, 690, 818, 940), cupola_x=606, poles=(776, 882))
    clare_range(-120, 200, GROUND - 3, 0.9, 40, chimneys=(-74, 60, 154), centre_bay=6, north=True)


def old_schools():
    """Between Clare and the chapel, further back: the Old Schools, a
    crenellated Gothic range with two turrets, partly behind a tree."""
    x0, x1 = 985, 1094
    top = 484
    for tx in (x0 + 17, x1 - 20):  # turrets, battlemented, a pinnacle at each corner
        tw, ttop = 12, top - 36
        for px in (tx - tw / 2, tx + tw / 2):
            spire = [(px - 1.6, ttop - 2), (px, ttop - 15), (px + 1.6, ttop - 2)]
            emit("hair", spire, amp=0, step=3)
            hide(Poly(spire))
        pts, x, up = [], tx - tw / 2 - 1, True
        while x < tx + tw / 2 + 0.9:
            nx = min(x + 2.8, tx + tw / 2 + 1)
            y = ttop - 4 if up else ttop - 1.5
            pts += [(x, y), (nx, y)]
            x, up = nx, not up
        emit("hair", [(tx - tw / 2 - 1, ttop)] + pts + [(tx + tw / 2 + 1, ttop)], amp=0, step=3)
        emit("fine", [(tx - tw / 2, top), (tx - tw / 2, ttop), (tx + tw / 2, ttop), (tx + tw / 2, top)], amp=0.2)
        emit("hair", [(tx - tw / 2 - 1, ttop), (tx + tw / 2 + 1, ttop)], amp=0)
        emit("hair", closed(R(tx - 1.2, ttop + 10, tx + 1.2, ttop + 20)), amp=0)
        hatch("hair", R(tx + 1.5, ttop, tx + tw / 2, top), 90, 2.0)
        hide(Poly(R(tx - tw / 2 - 1, ttop - 4, tx + tw / 2 + 1, top)))
    for px in (x0 + 2, x0 + 52, x1 - 2):  # pinnacles along the parapet
        spire = [(px - 1.5, top - 6), (px, top - 18), (px + 1.5, top - 6)]
        emit("hair", spire, amp=0, step=3)
        hide(Poly(spire))
    emit("fine", [(x0, GROUND), (x0, top), (x1, top), (x1, GROUND)], amp=0.3)
    pts = []
    x, up = x0, True
    while x < x1:
        nx = min(x + (5 if up else 4), x1)
        y = top - 6 if up else top
        pts += [(x, y), (nx, y)]
        x, up = nx, not up
    emit("hair", pts, amp=0.1, step=3)
    emit("hair", [(x0, top + 8), (x1, top + 8)], amp=0.2)
    for wx in frange(x0 + 12, x1 - 12, 16):
        for wy in (500, 540):  # pointed windows
            win = [(wx - 3.5, wy + 14)] + pointed_arch(wx, wy + 4, 3.5, 4.4) + [(wx + 3.5, wy + 14)]
            emit("hair", win, amp=0)
            hatch("hair", win, 0, 1.9)
    hatch("hair", R(x0, top, x1, GROUND), 90, 5.5, broken=0.4)
    hide(Poly(R(x0, top - 6, x1, GROUND)))


def background_trees():
    """A treetop showing behind the Old Schools."""
    for cx, cy, w in ((1010, 418, 96),):
        blobs = make_blobs(cx, cy, w, w * 0.7, 6, w * 0.16, w * 0.24)
        blob_outline(blobs, "hair", bump=1.8)
        foliage(blobs, 0.55, 2.4)
        hide(Circles(blobs, grow=2))


def sky():
    """An engraved sky: fine horizontal ruling broken into long dashes,
    strongest over Clare and the Gibbs Building, fading out downwards, up
    under the navigation and behind the hero copy. Drawn last, so that it
    stops at every roof, pinnacle and treetop."""
    y = 104.0
    while y < 382:
        v = min(1.0, (y - 104) / 52) * min(1.0, (382 - y) / 150)
        x = rng.uniform(-40, 0)
        while x < W + 4:
            ln = rng.uniform(24, 110)
            u = abs(x + ln / 2 - CX) / 620
            keep = v * (0.22 + 0.78 * min(1.0, u * u))
            if rng.random() < 0.12 + 0.88 * keep:
                emit("hair", [(x, y), (x + ln, y + rng.uniform(-0.4, 0.4))], amp=0.3, step=12)
            x += ln + rng.uniform(4, 16) + 34 * (1 - keep) * rng.random()
        y += 4.3 + 5.4 * (1 - v)


def skyline(pad=4.0, reach=3):
    """The top edge of everything drawn (roofs, pinnacles, treetops), one
    sample per unit across the picture, raised by `pad` and widened by
    `reach` units: the edge of the sky the clouds drift across."""
    lo = -20
    top = [700.0] * (W + 41)

    def put(x, y):
        i = int(round(x)) - lo
        if 0 <= i < len(top) and y < top[i]:
            top[i] = y

    for o in occluders:
        if o.bb[1] > 640:
            continue
        if isinstance(o, Poly):
            pts = list(o.pts)
            for (xa, ya), (xb, yb) in zip(pts, pts[1:] + pts[:1]):
                put(xa, ya)
                if abs(xb - xa) > 1e-9:
                    for xi in range(math.ceil(min(xa, xb)), math.floor(max(xa, xb)) + 1):
                        put(xi, ya + (yb - ya) * (xi - xa) / (xb - xa))
        else:
            for cx, cy, r in o.c:
                for xi in range(math.ceil(cx - r), math.floor(cx + r) + 1):
                    put(xi, cy - math.sqrt(max(0.0, r * r - (xi - cx) ** 2)))
    edge = [(i + lo, min(top[max(0, i - reach): i + reach + 1]) - pad) for i in range(len(top))]
    return simplify(edge, 0.5)


# ─── the live layer ─────────────────────────────────────────────────
# The moving parts of the scene (punts on the river, people walking along
# the path, the willow's strands, clouds) go into a second, small SVG that
# the page inlines over the drawing and animates in CSS (.hero-live in
# app/globals.css). Each animated group moves about its own origin, which
# the groups around it place; its class names the animation and its custom
# properties the range and timing. Shapes of class "k" are filled with the
# page colour, so whatever passes in front hides the drawing behind it.
# When the page opens (and with reduced motion) everything is drawn as is.


def capture(draw):
    """Draw into empty layers, with nothing in front and no edge to the
    picture; return the strokes, the silhouettes left behind and what
    draw() returned."""
    global layers, occluders, grid, CANVAS
    saved = layers, occluders, grid, CANVAS
    layers, occluders, grid, CANVAS = {k: [] for k in STROKE}, [], {}, None
    try:
        out = draw()
        return layers, occluders, out
    finally:
        layers, occluders, grid, CANVAS = saved


def oriented(pts):
    """The outline turning clockwise on screen: knockout shapes all turn the
    same way, so where they overlap they fill as one."""
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    return pts if area > 0 else pts[::-1]


def knockout(polys):
    d = path_data([oriented(list(p)) for p in polys])
    return f'<path class="k" d="{d}"/>' if d else ""


def silhouettes(shapes):
    polys = []
    for s in shapes:
        if isinstance(s, Poly):
            polys.append(s.pts)
            continue
        for cx, cy, r in s.c:
            n = max(10, int(2 * math.pi * r / 3))
            polys.append([(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)])
    return polys


def strokes(lay):
    return "".join(f'<path stroke-width="{w}" d="{d}"/>' for name, w in STROKE.items() for d in [path_data(lay[name])] if d)


def sprite(draw):
    """A drawing as SVG, its knockout under its strokes; and draw()'s result."""
    lay, occ, out = capture(draw)
    return knockout(silhouettes(occ)) + strokes(lay), out


def g(body, transform=None, cls=None, style=None):
    attrs = f' transform="{transform}"' if transform else ""
    attrs += f' class="{cls}"' if cls else ""
    attrs += f' style="{style}"' if style else ""
    return f"<g{attrs}>{body}</g>"


def dec(v, places=3):
    s = f"{v:.{places}f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def secs(v):
    return dec(v, 2) + "s"


def glide(body, x_t0, y_t0, x_from, x_to, period):
    """Send a sprite drawn about (0, 0) along a line through the bank's
    vanishing point, from x_from to x_to and round again every `period`
    seconds. In perspective, moving along such a line is a scaling about
    the vanishing point. It starts at x_t0, drawn as is."""
    d0 = x_t0 - VPX
    s0, s1 = (x_from - VPX) / d0, (x_to - VPX) / d0
    style = f"--s0:{dec(s0, 4)};--s1:{dec(s1, 4)};--gd:{secs(period)};--gt:{secs(-(1 - s0) / (s1 - s0) * period)}"
    inner = g(body, transform=f"translate({num(d0)} {num(y_t0 - HZ)})")
    return g(g(inner, cls="hk-glide", style=style), transform=f"translate({VPX} {HZ})")


def frames(draws, period, cls):
    """Drawings shown one after another, each for an equal share of `period`."""
    n, out = len(draws), ""
    for k, draw in enumerate(draws):
        body, _ = sprite(draw)
        style = f"--fp:{secs(period)};--ft:{secs(-period * ((n - k) % n) / n)}"
        out += g(body, cls=cls + (" hk-off" if k else ""), style=style)
    return out


def live_punt(lane, x_t0, x_from, x_to, period, stroke, mirror=False, **args):
    """A punt gliding along the river (`lane`: its waterline under the
    chapel), its punter poling: pushing the pole back, then lifting it and
    swinging it forward again, every `stroke` seconds. mirror: travelling
    right, the till at the back on the left."""
    y0 = receding(lane)(x_t0)
    fs = 0.00445 * (y0 - HZ)
    hull, parts = sprite(lambda: punt(0.0, **args))
    arms, _ = sprite(parts["arms"])
    pole, _ = sprite(parts["pole"])
    (px, py), (ux, uy) = parts["pivot"], parts["up"]
    timing = f"--rd:{secs(stroke)};--rt:{secs(-stroke * rng.random())}"
    slide = g(pole, cls="hk-slide", style=f"{timing};--sx:{num(ux * 24)}px;--sy:{num(uy * 24)}px")
    row = g(g(g(arms + slide, transform=f"translate({num(-px)} {num(-py)})"), cls="hk-row", style=timing), transform=f"translate({num(px)} {num(py)})")
    wash = frames([lambda k=k: punt_wash(0.0, k) for k in range(3)], 1.5, "hk-f3")
    body = g(wash + hull + row, transform=f"scale({dec(-fs if mirror else fs)} {dec(fs)})")
    return glide(body, x_t0, y0, x_from, x_to, period)


def live_walkers(x_t0, x_from, x_to, period, step, people):
    """People walking along the gravel path together, their legs and near
    arms in two frames, one stride every `step` seconds. people: (dx, dy,
    kind, facing) for each, nearest first: dx along the path, dy across."""
    y0 = path_mid(x_t0)

    def draw(part, k):
        def run():
            for i, (dx, dy, kind, facing) in enumerate(people):
                person(dx, dy, person_h(y0 + dy), facing, kind, 1 if (k + i) % 2 == 0 else -1, part)
        return run

    body = frames([draw("legs", 0), draw("legs", 1)], 2 * step, "hk-f2")
    body += sprite(draw("body", 0))[0]
    body += frames([draw("arm", 0), draw("arm", 1)], 2 * step, "hk-f2")
    return glide(body, x_t0, y0, x_from, x_to, period)


def live_willow():
    """The willow's strands (but every third, drawn into the picture), in
    four bands, each swaying from the crown on its own time."""
    w = willow_shape()
    bands = [[], [], [], []]
    for i, s in enumerate(w["strands"]):
        if i % 3:
            bands[min(3, max(0, int((s[0][0] - 1868) / 72)))].append(s)
    out = ""
    for i, band in enumerate(bands):
        if not band:
            continue
        px = sum(s[0][0] for s in band) / len(band)
        py = min(s[0][1] for s in band)
        body = strokes(capture(lambda: willow_strands(band))[0])
        style = f"--wd:{secs(5.4 + 0.8 * i)};--wt:{secs(-1.9 * i)};--wa:{dec(-1.5 + 0.15 * i, 2)}deg;--wb:{dec(1.2 - 0.1 * i, 2)}deg"
        out += g(g(g(body, transform=f"translate({num(-px)} {num(-py)})"), cls="hk-sway", style=style), transform=f"translate({num(px)} {num(py)})")
    return out


def cloud(cx, cy, w):
    """A fair-weather cumulus: the top edges of overlapping puffs, broken in
    places, the folds between them, and a flat, lightly shaded base.
    Returns its silhouette, which hides the sky behind it."""
    bumps = []
    x = cx - w / 2
    while x < cx + w / 2:
        u = (x - (cx - w / 2)) / w
        r = w * 0.11 * (0.45 + math.sin(math.pi * u)) * rng.uniform(0.75, 1.15)
        bumps.append((x + r * 0.8, cy - r * 0.5, r))
        x += r * rng.uniform(1.0, 1.35)
    upper = []
    for bx, by, r in bumps:  # a second tier of puffs on the biggest
        if r > w * 0.1 and rng.random() < 0.75:
            upper.append((bx + rng.uniform(-0.35, 0.35) * r, by - r * 0.6, r * rng.uniform(0.55, 0.78)))
    puffs = bumps + upper
    for i, (bx, by, r) in enumerate(puffs):
        run = []
        for k in range(41):
            a = math.pi * (1 + k / 40)  # left, over the top, to the right
            px, py = bx + r * math.cos(a), by + r * math.sin(a)
            covered = py > cy or any(
                j != i and (px - ox) ** 2 + (py - oy) ** 2 < (orr - 0.3) ** 2
                for j, (ox, oy, orr) in enumerate(puffs)
            )
            if covered or rng.random() < 0.012:
                if len(run) > 1:
                    emit("hair", run, amp=0.45, step=4)
                run = []
            else:
                run.append((px, py))
        if len(run) > 1:
            emit("hair", run, amp=0.45, step=4)
    for bx, by, r in upper:  # folds: where an upper puff sits on the tier below
        a0, a1 = rng.uniform(0.18, 0.34) * math.pi, rng.uniform(0.62, 0.82) * math.pi
        emit("hair", [(bx + r * math.cos(a0 + (a1 - a0) * t), by + r * math.sin(a0 + (a1 - a0) * t)) for t in frange(0, 1, 0.1)], amp=0.4, step=4)
    x0, x1 = bumps[0][0] - bumps[0][2] * 0.6, bumps[-1][0] + bumps[-1][2] * 0.6
    emit("hair", [(x0 + 4, cy + 1), (x1 - 4, cy + 1)], amp=0.5, step=8)
    emit("hair", [(x0 + w * 0.2, cy + 6), (x1 - w * 0.25, cy + 6)], amp=0.5, step=8)
    for bx, by, r in bumps:  # shading under the larger puffs
        if r > w * 0.08:
            for k in range(3):
                yy = by + r * (0.4 + 0.17 * k)
                if yy < cy - 1:
                    emit("hair", [(bx - r * 0.5, yy), (bx + r * (0.4 - 0.12 * k), yy)], amp=0.4, step=6)
    sil = [R(x0 + 6, cy - 4, x1 - 6, cy + 1.5)]
    for bx, by, r in puffs:
        n = max(12, int(2 * math.pi * r / 4))
        sil.append([(bx + r * math.cos(2 * math.pi * k / n), min(cy + 1.5, by + r * math.sin(2 * math.pi * k / n))) for k in range(n)])
    return sil


CLOUDS = ((420, 252, 280), (930, 178, 200), (1650, 146, 210), (2200, 238, 230))


def live_clouds():
    """Clouds drifting slowly east, in a group clipped to the sky."""
    out = ""
    for cx, cy, w in CLOUDS:
        lay, _, sil = capture(lambda: cloud(cx, cy, w))
        ext = max(abs(x - cx) for p in sil for x, _ in p) + 4
        tx0, tx1 = -24 - (cx + ext), W + 24 - (cx - ext)
        period = (tx1 - tx0) / 5.5
        style = f"--x0:{num(tx0)}px;--x1:{num(tx1)}px;--dd:{secs(period)};--dt:{secs(tx0 / (tx1 - tx0) * period)}"
        out += g(knockout(sil) + strokes(lay), cls="hk-drift", style=style)
    return out


def live_layer():
    edge = skyline()
    clip = path_data([[(-60, -80), (W + 60, -80), (W + 60, edge[-1][1])] + edge[::-1] + [(-60, edge[0][1])]])
    parts = [
        f'<defs><clipPath id="hk-sky"><path d="{clip}"/></clipPath></defs>',
        '<g fill="none" stroke="currentColor" stroke-linecap="round" stroke-linejoin="round">',
        f'<g clip-path="url(#hk-sky)">{live_clouds()}</g>',
        live_willow(),
        # on the near side of the path: a couple strolling right, a man walking left
        live_walkers(690, -400, 2600, 125, 0.6, [(0, 3.0, 1, 1), (13, 2.2, 2, 1)]),
        live_walkers(1580, 2600, -400, 98, 0.55, [(0, 3.8, 0, -1)]),
        # punts, furthest first: one coming upstream, two going down
        live_punt(774, 760, -400, 2600, 165, 5.2, mirror=True, passengers=3, hats=(1,), hair=(0,)),
        live_punt(798, 2500, 2600, -400, 190, 4.2, passengers=2, hair=(1,)),
        live_punt(824, 1460, 2600, -400, 150, 4.6, passengers=4, hats=(1,), hair=(2,), punter_hat=True),
        "</g>",
    ]
    return "".join(parts)


# ─── compose ────────────────────────────────────────────────────────


def compose():
    river()
    embankment()
    near_bank()
    gravel_path()
    willow()
    left_trees()
    tree(2290, 612, 320, 250, n=12, density=0.7)
    lawn()
    tree(1040, 604, 132, 100, n=9, density=0.8)
    gibbs(1374, 2130, GROUND, 1.0)
    chapel_front()
    side_pinnacles()
    se_turret()
    side_wall()
    ne_turret()
    clare()
    old_schools()
    background_trees()
    sky()


def simplify(pts, eps=0.2):
    if len(pts) < 3:
        return pts
    (xa, ya), (xb, yb) = pts[0], pts[-1]
    if abs(xa - xb) < 1e-6 and abs(ya - yb) < 1e-6:
        # a closed loop: simplified as two halves, split at the point
        # furthest from where it starts
        k = max(range(1, len(pts) - 1), key=lambda i: (pts[i][0] - xa) ** 2 + (pts[i][1] - ya) ** 2)
        return simplify(pts[: k + 1], eps) + simplify(pts[k:], eps)[1:]
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        (x0, y0), (x1, y1) = pts[i], pts[j]
        dx, dy = x1 - x0, y1 - y0
        ln = math.hypot(dx, dy) or 1e-9
        best, idx = -1.0, -1
        for k in range(i + 1, j):
            x, y = pts[k]
            d = abs(dy * (x - x0) - dx * (y - y0)) / ln
            if d > best:
                best, idx = d, k
        if best > eps:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(pts, keep) if k]


def num(v):
    s = f"{v:.1f}".rstrip("0").rstrip(".")
    if s.startswith("0."):
        s = s[1:]
    elif s.startswith("-0."):
        s = "-" + s[2:]
    return "0" if s in ("", "-0", "-") else s


def path_data(polys):
    out = []
    for pl in polys:
        pl = simplify(pl)
        x0, y0 = round(pl[0][0], 1), round(pl[0][1], 1)
        seg = [f"M{num(x0)} {num(y0)}l"]
        px, py = x0, y0
        parts = []
        for x, y in pl[1:]:
            rx, ry = round(x, 1), round(y, 1)
            dx, dy = round(rx - px, 1), round(ry - py, 1)
            if dx == 0 and dy == 0:
                continue
            a, b = num(dx), num(dy)
            parts.append(a + ("" if b.startswith("-") else " ") + b)
            px, py = rx, ry
        if parts:
            body = ""
            for p in parts:
                body += p if (not body or p.startswith("-")) else " " + p
            out.append(seg[0] + body)
    return "".join(out)


def main(out_path, live_path=None):
    compose()
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}">',
        "<!-- King's College Chapel, Cambridge, from the Backs: an original "
        "pen-and-ink drawing generated by client/scripts/draw-kings-college.py. "
        "Stroked paths only; no masks or filters, so it rasterises quickly. -->",
        f'<g fill="none" stroke="{INK}" stroke-linecap="round" stroke-linejoin="round">',
    ]
    for name, width in STROKE.items():
        d = path_data(layers[name])
        if d:
            parts.append(f'<path stroke-width="{width}" d="{d}"/>')
    parts.append("</g></svg>")
    with open(out_path, "w") as f:
        f.write("\n".join(parts) + "\n")
    total = sum(len(v) for v in layers.values())
    print(f"{out_path}: {total} strokes")
    if live_path:
        live = [
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" aria-hidden="true">',
            "<!-- The moving parts of the King's College drawing (kings-college.svg), "
            "generated with it by client/scripts/draw-kings-college.py and animated "
            "by the .hero-live rules in app/globals.css. -->",
            live_layer(),
            "</svg>",
        ]
        with open(live_path, "w") as f:
            f.write("\n".join(live) + "\n")
        print(f"{live_path}: live layer")


if __name__ == "__main__":
    main(*sys.argv[1:3]) if len(sys.argv) > 1 else main("kings-college.svg")
