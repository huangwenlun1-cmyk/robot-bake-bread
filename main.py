#!/usr/bin/env python3
"""One Image: A Friendly Robot Trying to Bake Bread.

A tiny earnest kitchen robot, dusted in flour, proudly holding up a
hilariously lopsided sourdough loaf.  Pure standard library: a small
scanline rasterizer renders the flat illustration at 2x supersampling,
box-downscales to 1024x1024 and encodes a PNG with zlib/struct.
Deterministic: no clock, no unseeded randomness, no network, no assets.
"""

import math
import os
import random
import struct
import zlib

SS = 2                 # supersample factor
SIZE = 1024            # final image edge
W = SIZE * SS          # render width  (2048)
H = SIZE * SS          # render height (2048)


# ---------------------------------------------------------------- canvas

class Canvas:
    """RGB canvas stored as three bytearray planes.

    Plane storage lets an alpha blend run as a C-speed bytes.translate
    over a row span instead of a per-pixel Python loop.
    """

    def __init__(self):
        self.planes = [bytearray(W * H) for _ in range(3)]
        self._tables = {}

    def _table(self, value, alpha):
        key = (value, alpha)
        table = self._tables.get(key)
        if table is None:
            inv = 255 - alpha
            table = bytes((value * alpha + i * inv + 127) // 255
                          for i in range(256))
            self._tables[key] = table
        return table

    def span(self, y, x0, x1, color, alpha):
        """Fill pixels [x0, x1) on row y (render coordinates)."""
        if y < 0 or y >= H:
            return
        if x0 < 0:
            x0 = 0
        if x1 > W:
            x1 = W
        if x1 <= x0:
            return
        base = y * W
        lo = base + x0
        hi = base + x1
        if alpha >= 255:
            for c in range(3):
                self.planes[c][lo:hi] = bytes((color[c],)) * (x1 - x0)
        elif alpha > 0:
            for c in range(3):
                plane = self.planes[c]
                plane[lo:hi] = plane[lo:hi].translate(
                    self._table(color[c], alpha))

    def polygon(self, points, color, alpha=255):
        """Scanline-fill a polygon given in 1024-space coordinates."""
        pts = [(x * SS, y * SS) for x, y in points]
        rows = {}
        n = len(pts)
        for i in range(n):
            x1, y1 = pts[i]
            x2, y2 = pts[(i + 1) % n]
            if y1 == y2:
                continue
            if y1 > y2:
                x1, y1, x2, y2 = x2, y2, x1, y1
            y_start = math.ceil(y1 - 0.5)
            y_end = math.ceil(y2 - 0.5) - 1
            if y_end < 0 or y_start >= H:
                continue
            dx = (x2 - x1) / (y2 - y1)
            x_at = x1 + dx * ((y_start + 0.5) - y1)
            for y in range(max(y_start, 0), min(y_end, H - 1) + 1):
                rows.setdefault(y, []).append(x_at + dx * (y - y_start))
        for y, xs in rows.items():
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self.span(y, math.ceil(xs[i] - 0.5),
                          math.ceil(xs[i + 1] - 0.5), color, alpha)

    def rect(self, x0, y0, x1, y1, color, alpha=255):
        self.polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], color, alpha)

    def v_gradient(self, x0, y0, x1, y1, top, bottom):
        """Vertical gradient rectangle, one span per render row."""
        ry0, ry1 = int(y0 * SS), int(y1 * SS)
        rx0, rx1 = int(x0 * SS), int(x1 * SS)
        span_rows = max(ry1 - ry0, 1)
        for y in range(ry0, ry1):
            t = (y - ry0) / span_rows
            color = tuple(round(top[c] + (bottom[c] - top[c]) * t)
                          for c in range(3))
            self.span(y, rx0, rx1, color, 255)


# ---------------------------------------------------------------- shapes

def ellipse_pts(cx, cy, rx, ry, rot=0.0, seg=72):
    cos_r, sin_r = math.cos(rot), math.sin(rot)
    pts = []
    for i in range(seg):
        a = 2.0 * math.pi * i / seg
        ex, ey = rx * math.cos(a), ry * math.sin(a)
        pts.append((cx + ex * cos_r - ey * sin_r,
                    cy + ex * sin_r + ey * cos_r))
    return pts


def ellipse(cv, cx, cy, rx, ry, color, alpha=255, rot=0.0, outline=None,
            outline_w=5.0):
    if outline is not None:
        cv.polygon(ellipse_pts(cx, cy, rx + outline_w, ry + outline_w, rot),
                   outline, alpha)
    cv.polygon(ellipse_pts(cx, cy, rx, ry, rot), color, alpha)


def circle(cv, cx, cy, r, color, alpha=255, outline=None, outline_w=5.0):
    ellipse(cv, cx, cy, r, r, color, alpha, 0.0, outline, outline_w)


def rrect_pts(x0, y0, x1, y1, r, seg=10):
    pts = []
    for cx, cy, start in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                          (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for i in range(seg + 1):
            a = math.radians(start + 90.0 * i / seg)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def rrect(cv, x0, y0, x1, y1, r, color, alpha=255, outline=None,
          outline_w=5.0):
    if outline is not None:
        cv.polygon(rrect_pts(x0 - outline_w, y0 - outline_w,
                             x1 + outline_w, y1 + outline_w, r + outline_w),
                   outline, alpha)
    cv.polygon(rrect_pts(x0, y0, x1, y1, r), color, alpha)


def capsule(cv, x1, y1, x2, y2, width, color, alpha=255, outline=None,
            outline_w=5.0):
    if outline is not None:
        capsule(cv, x1, y1, x2, y2, width + 2 * outline_w, outline, alpha)
    dx, dy = x2 - x1, y2 - y1
    length = math.hypot(dx, dy) or 1.0
    nx, ny = -dy / length, dx / length
    r = width / 2.0
    base = math.atan2(ny, nx)
    pts = []
    for i in range(13):                      # cap around (x2, y2)
        a = base - math.pi * i / 12.0
        pts.append((x2 + r * math.cos(a), y2 + r * math.sin(a)))
    for i in range(13):                      # cap around (x1, y1)
        a = base + math.pi - math.pi * i / 12.0
        pts.append((x1 + r * math.cos(a), y1 + r * math.sin(a)))
    cv.polygon(pts, color, alpha)


def polyline(cv, points, width, color, alpha=255, outline=None,
             outline_w=4.0):
    if outline is not None:
        polyline(cv, points, width + 2 * outline_w, outline, alpha)
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        capsule(cv, x1, y1, x2, y2, width, color, alpha)


def arc_line(cv, cx, cy, rx, ry, start_deg, end_deg, width, color,
             alpha=255):
    steps = max(8, int(abs(end_deg - start_deg) / 6))
    pts = []
    for i in range(steps + 1):
        a = math.radians(start_deg + (end_deg - start_deg) * i / steps)
        pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
    polyline(cv, pts, width, color, alpha)


def smooth_closed(points, samples=14):
    """Catmull-Rom spline through control points, as a polygon."""
    pts = []
    n = len(points)
    for i in range(n):
        p0 = points[(i - 1) % n]
        p1 = points[i]
        p2 = points[(i + 1) % n]
        p3 = points[(i + 2) % n]
        for j in range(samples):
            t = j / samples
            t2, t3 = t * t, t * t * t
            pts.append(tuple(
                0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t
                       + (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2
                       + (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)
                for k in range(2)))
    return pts


def blob(cv, points, color, alpha=255, outline=None, outline_scale=1.02):
    smooth = smooth_closed(points)
    if outline is not None:
        cx = sum(p[0] for p in points) / len(points)
        cy = sum(p[1] for p in points) / len(points)
        grown = [(cx + (x - cx) * outline_scale,
                  cy + (y - cy) * outline_scale) for x, y in smooth]
        cv.polygon(grown, outline, alpha)
    cv.polygon(smooth, color, alpha)


def sparkle(cv, cx, cy, r, color, alpha=255):
    pts = []
    for i in range(8):
        a = math.pi * i / 4.0 - math.pi / 2.0
        rad = r if i % 2 == 0 else r * 0.32
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    cv.polygon(pts, color, alpha)


def heart(cv, cx, cy, s, color, alpha=255):
    pts = []
    for i in range(48):
        t = 2.0 * math.pi * i / 48
        x = 16 * math.sin(t) ** 3
        y = (13 * math.cos(t) - 5 * math.cos(2 * t)
             - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + x * s / 16.0, cy - y * s / 16.0))
    cv.polygon(pts, color, alpha)


# ---------------------------------------------------------------- palette

CREAM_BG_TOP = (255, 243, 219)
CREAM_BG_BOT = (255, 219, 176)
ARCH = (255, 211, 158)
ARCH_IN = (255, 233, 196)
WOOD_TOP = (196, 132, 80)
WOOD_FRONT = (150, 94, 54)
WOOD_DARK = (116, 68, 38)
TEAL = (47, 168, 160)
TEAL_DARK = (35, 133, 127)
TEAL_OUT = (18, 74, 71)
FACE = (255, 241, 214)
CORAL = (255, 111, 97)
CORAL_DARK = (224, 80, 70)
INK = (43, 36, 38)
PINK = (255, 150, 145)
WHITE = (255, 252, 246)
APRON = (255, 248, 232)
LOAF = (217, 138, 61)
LOAF_LIGHT = (242, 178, 92)
LOAF_DARK = (168, 90, 32)
LOAF_OUT = (110, 58, 24)
LOAF_SCORE = (255, 227, 179)
GOLD = (255, 190, 64)
MUTED = (196, 128, 92)


# ---------------------------------------------------------------- scene

def draw_background(cv):
    cv.v_gradient(0, 0, SIZE, SIZE, CREAM_BG_TOP, CREAM_BG_BOT)

    # Hanging utensils, kept faint at the far edges.
    capsule(cv, 92, 30, 92, 150, 9, MUTED, 120)
    ellipse(cv, 92, 185, 26, 40, MUTED, 120)
    capsule(cv, 934, 30, 934, 140, 9, MUTED, 120)
    rrect(cv, 908, 140, 960, 225, 16, MUTED, 120)
    for dx in (-14, 0, 14):
        capsule(cv, 934 + dx, 155, 934 + dx, 210, 5, CREAM_BG_TOP, 120)

    # Big kitchen arch behind the robot.
    arch = [(185, 812), (185, 320)]
    for i in range(33):
        a = math.pi - math.pi * i / 32.0
        arch.append((512 + 327 * math.cos(a), 320 - 235 * math.sin(a)))
    arch.append((839, 812))
    cv.polygon(arch, ARCH)
    inner = [(213, 812), (213, 330)]
    for i in range(33):
        a = math.pi - math.pi * i / 32.0
        inner.append((512 + 299 * math.cos(a), 330 - 212 * math.sin(a)))
    inner.append((811, 812))
    cv.polygon(inner, ARCH_IN)

    # Faint tile lines inside the arch.
    for y in (470, 560, 650, 740):
        cv.rect(230, y, 794, y + 3, ARCH, 90)

    # Soft radial glow behind robot + loaf (layered translucent ellipses).
    for i in range(22, 0, -1):
        t = i / 22.0
        ellipse(cv, 512, 500, 330 * t, 395 * t, WHITE, 6)


def draw_counter(cv):
    # Counter top plane, then the darker front face.
    cv.polygon([(0, 798), (1024, 798), (1024, 862), (0, 862)], WOOD_TOP)
    cv.v_gradient(0, 862, SIZE, SIZE, WOOD_FRONT, WOOD_DARK)
    cv.rect(0, 856, SIZE, 864, WOOD_DARK, 160)
    for y in (822, 844):                          # grain lines on the top
        cv.rect(0, y, SIZE, y + 3, WOOD_FRONT, 90)
    # Cabinet doors on the front face so the lower frame is not empty.
    for x0 in (56, 376, 696):
        rrect(cv, x0, 892, x0 + 272, 992, 14, WOOD_DARK, 70)
        rrect(cv, x0 + 10, 902, x0 + 262, 982, 10, WOOD_FRONT, 90)
        capsule(cv, x0 + 106, 916, x0 + 166, 916, 11, (232, 199, 152), 200)


def draw_props(cv):
    # Mixing bowl with a flour mound, lower left.
    ellipse(cv, 150, 852, 92, 17, WOOD_DARK, 110)
    capsule(cv, 222, 686, 176, 776, 12, MUTED)                    # spoon
    ellipse(cv, 228, 676, 15, 22, MUTED, 255, rot=0.45)
    bowl = [(62, 768), (238, 768), (214, 836), (186, 852),
            (114, 852), (86, 836)]
    cv.polygon(smooth_closed(bowl, 8), CORAL, 255)
    cv.polygon(smooth_closed([(62, 768), (238, 768), (230, 792),
                              (70, 792)], 8), CORAL_DARK)
    ellipse(cv, 150, 768, 88, 19, (255, 214, 205))
    circle(cv, 118, 752, 30, WHITE)
    circle(cv, 152, 740, 36, WHITE)
    circle(cv, 186, 754, 27, WHITE)
    ellipse(cv, 150, 766, 80, 15, WHITE)

    # Flour sack, lower right (no text, just a stitched patch).
    ellipse(cv, 878, 856, 84, 15, WOOD_DARK, 110)
    blob(cv, [(826, 742), (930, 742), (946, 820), (936, 850),
              (820, 850), (810, 820)], (232, 199, 152), 255,
         outline=(176, 138, 96), outline_scale=1.02)
    rrect(cv, 820, 730, 936, 764, 14, (214, 176, 124), 255,
          outline=(176, 138, 96), outline_w=3.5)
    circle(cv, 850, 726, 24, WHITE)
    circle(cv, 882, 714, 30, WHITE)
    circle(cv, 912, 728, 22, WHITE)
    ellipse(cv, 878, 808, 35, 27, (246, 224, 184))
    for i in range(14):                       # dashed stitching on patch
        a = 2.0 * math.pi * i / 14
        x = 878 + 35 * math.cos(a)
        y = 808 + 27 * math.sin(a)
        circle(cv, x, y, 2.6, (176, 138, 96), 130)


def draw_robot(cv):
    # Ground shadow.
    ellipse(cv, 512, 846, 215, 27, WOOD_DARK, 105)

    # Legs and shoes (right foot tiptoe, chest-out pride).
    capsule(cv, 462, 788, 452, 828, 34, TEAL_DARK, 255, outline=TEAL_OUT)
    capsule(cv, 548, 788, 570, 818, 34, TEAL_DARK, 255, outline=TEAL_OUT)
    ellipse(cv, 444, 834, 42, 17, CORAL, 255, outline=CORAL_DARK,
            outline_w=4)
    ellipse(cv, 580, 824, 40, 16, CORAL, 255, rot=-0.35,
            outline=CORAL_DARK, outline_w=4)

    # Arms reaching up around the head (hands drawn later, over the loaf).
    polyline(cv, [(422, 712), (348, 598), (332, 452)], 40, TEAL, 255,
             outline=TEAL_OUT)
    polyline(cv, [(588, 712), (676, 618), (722, 492)], 40, TEAL, 255,
             outline=TEAL_OUT)
    # Coral cuffs at the wrists.
    capsule(cv, 336, 486, 333, 458, 46, CORAL)
    capsule(cv, 714, 524, 721, 496, 46, CORAL)

    # Small body.
    rrect(cv, 408, 682, 602, 802, 48, TEAL_DARK, 255, outline=TEAL_OUT)
    ellipse(cv, 505, 700, 82, 26, TEAL, 160)      # top light

    # Apron with straps, pocket and a flour handprint.
    capsule(cv, 448, 688, 462, 726, 15, APRON)
    capsule(cv, 562, 688, 548, 726, 15, APRON)
    blob(cv, [(442, 716), (568, 716), (582, 800), (428, 800)], APRON, 255,
         outline=(214, 190, 158), outline_scale=1.015)
    rrect(cv, 472, 762, 538, 798, 10, (250, 238, 214), 255,
          outline=(214, 190, 158), outline_w=3)
    heart(cv, 505, 742, 17, CORAL)
    ellipse(cv, 464, 774, 16, 18, (226, 205, 175), 170)   # handprint shade
    ellipse(cv, 462, 772, 15, 17, WHITE, 225)     # flour handprint palm
    for fx, fy in ((446, 748), (458, 742), (470, 744), (480, 752)):
        capsule(cv, 464, 768, fx + 2, fy + 2, 9, (226, 205, 175), 150)
        capsule(cv, 462, 766, fx, fy, 8, WHITE, 225)

    # Ear caps.
    circle(cv, 340, 588, 33, TEAL_DARK, 255, outline=TEAL_OUT)
    circle(cv, 340, 588, 17, CORAL)
    circle(cv, 670, 588, 33, TEAL_DARK, 255, outline=TEAL_OUT)
    circle(cv, 670, 588, 17, CORAL)

    # Big head.
    ellipse(cv, 505, 578, 160, 142, TEAL, 255, outline=TEAL_OUT,
            outline_w=6)
    ellipse(cv, 448, 492, 86, 44, (120, 214, 204), 70, rot=-0.4)  # sheen
    # Side shading.
    ellipse(cv, 622, 612, 44, 92, TEAL_DARK, 110, rot=0.25)

    # Cream face.
    ellipse(cv, 505, 594, 120, 104, FACE)
    ellipse(cv, 505, 660, 88, 40, (255, 230, 196), 150)   # chin warmth

    # Rosy cheeks, one dusted with flour.
    ellipse(cv, 408, 632, 31, 18, PINK, 175)
    ellipse(cv, 602, 632, 31, 18, PINK, 175)
    ellipse(cv, 408, 628, 24, 13, WHITE, 150)

    # Raised proud brows.
    arc_line(cv, 456, 548, 30, 20, 195, 335, 8, TEAL_OUT)
    arc_line(cv, 554, 548, 30, 20, 205, 345, 8, TEAL_OUT)

    # Big shiny eyes looking up at the loaf.
    for ex in (456, 554):
        ellipse(cv, ex, 582, 19, 27, INK)
        circle(cv, ex - 6, 570, 7, WHITE)
        circle(cv, ex + 6, 592, 3.5, WHITE, 220)
        arc_line(cv, ex, 580, 21, 29, 180, 360, 7, INK)   # upper lid

    # Tiny nose and open proud smile.
    ellipse(cv, 505, 610, 9, 6, CORAL)
    mouth = [(476, 630), (534, 630), (528, 656), (505, 666), (482, 656)]
    cv.polygon(smooth_closed(mouth, 10), (122, 51, 36))
    ellipse(cv, 505, 656, 17, 9, (255, 138, 128))          # tongue
    rrect(cv, 486, 629, 524, 640, 5, WHITE)                # teeth

    # Flour dusted over the head: speckles and a forehead smear.
    ellipse(cv, 452, 486, 52, 20, WHITE, 120, rot=-0.35)
    rng = random.Random(11)
    for _ in range(30):
        a = rng.uniform(-2.6, -0.5)
        rr = rng.uniform(0.55, 0.98)
        x = 505 + 160 * rr * math.cos(a)
        y = 578 + 142 * rr * math.sin(a)
        circle(cv, x, y, rng.uniform(2.0, 4.5), WHITE, rng.randint(110, 200))
    for x, y, r in ((420, 540, 7), (596, 520, 6), (610, 668, 8),
                    (402, 672, 6)):
        circle(cv, x, y, r, WHITE, 200)


def draw_hat(cv):
    """Tilted chef hat perched on the upper-left of the head.

    Drawn after the loaf: the puffy crown peeks out in front of the
    loaf's lower-left edge, as if the loaf is squashing it sideways.
    """
    for cx, cy, r in ((292, 480, 43), (348, 450, 55), (408, 474, 43),
                      (348, 494, 49)):
        circle(cv, cx, cy, r, WHITE, 255, outline=(216, 199, 178),
               outline_w=4)
    ellipse(cv, 304, 500, 38, 24, (238, 226, 208), 160)    # soft shade
    ellipse(cv, 352, 430, 30, 14, WHITE, 200, rot=-0.3)    # floury top
    # Tilted band across the forehead, clear of the left brow.
    band = [(282, 520), (418, 488), (428, 532), (292, 564)]
    cv.polygon(band, (255, 246, 228), 255)
    polyline(cv, [(282, 520), (418, 488)], 5, (216, 199, 178))
    polyline(cv, [(292, 564), (428, 532)], 5, (216, 199, 178))
    for t in (0.22, 0.45, 0.68):
        x = 282 + 136 * t
        y = 520 - 32 * t
        capsule(cv, x, y + 4, x + 8, y + 40, 6, (240, 226, 202))


def draw_loaf(cv):
    """The hilariously lopsided sourdough: tall dome, drooping right side."""
    loaf_pts = [(255, 398), (212, 315), (255, 215), (360, 140),
                (485, 112), (610, 140), (715, 205), (805, 300),
                (838, 395), (797, 492), (735, 470), (700, 400),
                (598, 440), (470, 464), (348, 444)]
    blob(cv, loaf_pts, LOAF, 255, outline=LOAF_OUT, outline_scale=1.018)

    # Golden top light following the dome.
    blob(cv, [(272, 302), (322, 192), (452, 140), (582, 166),
              (522, 238), (392, 268), (302, 332)], LOAF_LIGHT, 150)
    # Darker melting shade on the droopy right side.
    blob(cv, [(700, 228), (798, 318), (820, 408), (782, 464),
              (736, 428), (720, 328)], LOAF_DARK, 125)
    # Toasted underside band following the sagging belly.
    blob(cv, [(300, 404), (470, 448), (640, 424), (700, 396),
              (640, 452), (460, 476), (330, 450)], LOAF_DARK, 110)
    # Fold line where the droop bends over.
    polyline(cv, [(726, 300), (748, 368), (742, 436)], 9, LOAF_OUT, 85)
    polyline(cv, [(712, 306), (732, 368), (728, 428)], 7, LOAF_LIGHT, 100)

    # A floppy crust ear folded over the sagging slope (soft, no outline).
    blob(cv, [(636, 162), (716, 212), (736, 286), (690, 302),
              (652, 238)], (199, 112, 44), 170)
    polyline(cv, [(652, 190), (694, 248), (700, 294)], 8, LOAF_DARK, 130)
    polyline(cv, [(640, 204), (676, 256), (682, 296)], 6, LOAF_LIGHT, 130)

    # Scored slashes opening pale on the dome, gently curved.
    for pts in ([(322, 254), (366, 230), (412, 214), (458, 204)],
                [(352, 308), (400, 284), (450, 268), (496, 260)],
                [(300, 198), (340, 176), (384, 162), (422, 154)]):
        shifted = [(x, y + 6) for x, y in pts]
        polyline(cv, shifted, 18, LOAF_DARK, 150)
        polyline(cv, pts, 13, LOAF_SCORE)

    # Crust speckles and a dusting of flour on top.
    rng = random.Random(23)
    for _ in range(60):
        x = rng.uniform(260, 800)
        y = rng.uniform(150, 430)
        if (x - 520) ** 2 / 300 ** 2 + (y - 290) ** 2 / 165 ** 2 < 0.92:
            circle(cv, x, y, rng.uniform(2, 4.5), LOAF_DARK,
                   rng.randint(70, 140))
    for _ in range(34):
        x = rng.uniform(300, 580)
        y = rng.uniform(128, 215)
        circle(cv, x, y, rng.uniform(2.5, 6), WHITE, rng.randint(90, 190))


def draw_hands_and_flour(cv):
    # Left forearm redrawn in front of hat/ear so the raised hand
    # visibly connects back to the body instead of floating on the hat.
    polyline(cv, [(368, 636), (326, 548), (330, 462)], 38, TEAL, 255,
             outline=TEAL_OUT)
    capsule(cv, 329, 494, 330, 466, 44, CORAL)

    # Wobble arcs around the drooping tip: it is still jiggling.
    arc_line(cv, 798, 482, 52, 52, -55, 45, 6, MUTED, 170)
    arc_line(cv, 798, 482, 74, 74, -45, 35, 6, MUTED, 120)

    # Mitten hands gripping the loaf underside, fingers over the crust.
    for hx, hy in ((330, 446), (726, 486)):
        circle(cv, hx, hy, 35, FACE, 255, outline=TEAL_OUT, outline_w=5)
        for fx, fy in ((-20, -30), (0, -38), (20, -30)):
            capsule(cv, hx + fx * 0.6, hy - 14, hx + fx, hy + fy, 15,
                    FACE, 255, outline=TEAL_OUT, outline_w=3.5)
        ellipse(cv, hx - 10, hy + 12, 16, 10, WHITE, 170)  # floury palm

    # Flour puffs drifting around feet and hands.
    puffs = [(292, 828, 30), (330, 812, 22), (700, 822, 28), (738, 806, 20),
             (258, 486, 20), (232, 512, 14), (812, 540, 18), (842, 516, 13)]
    for cx, cy, r in puffs:
        ellipse(cv, cx, cy, r * 1.3, r * 0.74, WHITE, 185)
        ellipse(cv, cx - r * 0.55, cy + r * 0.22, r * 0.8, r * 0.5,
                WHITE, 170)
        ellipse(cv, cx + r * 0.6, cy + r * 0.18, r * 0.7, r * 0.45,
                WHITE, 170)

    # Flour scattered on the counter.
    rng = random.Random(5)
    for _ in range(90):
        x = rng.uniform(30, 994)
        y = rng.uniform(806, 858)
        circle(cv, x, y, rng.uniform(2, 5.5), WHITE, rng.randint(90, 200))

    # Sparkles celebrating the triumph.
    for cx, cy, r in ((168, 150, 30), (878, 158, 34), (888, 452, 24),
                      (140, 560, 22), (640, 84, 20)):
        sparkle(cv, cx, cy, r, GOLD, 235)
    for cx, cy, r in ((228, 96, 7), (806, 96, 6), (112, 330, 6),
                      (920, 320, 7), (884, 640, 6), (128, 676, 6)):
        circle(cv, cx, cy, r, GOLD, 200)


# ---------------------------------------------------------------- output

def downscale(cv):
    """Box-downscale the 2x render to 1024x1024 RGB scanlines."""
    red, green, blue = cv.planes
    raw = bytearray()
    for oy in range(SIZE):
        row = bytearray(1 + SIZE * 3)
        top = (oy * SS) * W
        bot = top + W
        o = 1
        for ox in range(SIZE):
            i = top + ox * SS
            j = bot + ox * SS
            row[o] = (red[i] + red[i + 1] + red[j] + red[j + 1] + 2) >> 2
            row[o + 1] = (green[i] + green[i + 1] + green[j]
                          + green[j + 1] + 2) >> 2
            row[o + 2] = (blue[i] + blue[i + 1] + blue[j]
                          + blue[j + 1] + 2) >> 2
            o += 3
        raw += row
    return bytes(raw)


def png_bytes(raw):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", SIZE, SIZE, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def main():
    cv = Canvas()
    draw_background(cv)
    draw_counter(cv)
    draw_props(cv)
    draw_robot(cv)
    draw_loaf(cv)
    draw_hat(cv)
    draw_hands_and_flour(cv)

    data = png_bytes(downscale(cv))
    if os.path.isdir("/output"):
        path = "/output/entry.png"
    else:
        path = os.path.join(os.getcwd(), "entry.png")
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    os.chmod(path, 0o644)


if __name__ == "__main__":
    main()
