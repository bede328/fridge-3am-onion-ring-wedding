#!/usr/bin/env python3
"""The Onion-Ring Wedding -- one 1024x1024 PNG, pure stdlib.

At 3 A.M. inside a dark fridge, a sausage in a bow tie marries a pickle
in a veil under the fridge light. The wedding ring is a giant golden
onion ring, a ketchup bottle officiates, and the eggs and carrots cry
happy tears.

Rendering: a tiny supersampling (2x) span rasterizer -- ellipses,
capsules, polygons, annuli, arc strokes -- downsampled by box average,
then encoded as PNG with zlib/struct. No Pillow, no network, no files
read. Deterministic: same bytes on every run.

Output: $MAKEFUN_OUTPUT_DIR/entry.png (default /output/entry.png).
"""

import math
import os
import struct
import zlib

SIZE = 1024          # logical canvas, square
SS = 2               # supersampling factor for antialiasing
DEV = SIZE * SS      # device pixels per side

# ---------------------------------------------------------------- palette
INK = (36, 22, 34)            # warm near-black outline
CREAM = (250, 243, 226)
WHITE = (255, 252, 246)
SHELF_TOP = (148, 178, 205)
SHELF_FRONT = (82, 108, 140)
SHELF_LINE = (196, 220, 240)
SAUSAGE = (186, 92, 52)
SAUSAGE_DARK = (148, 64, 38)
SAUSAGE_LIGHT = (232, 150, 94)
PICKLE = (98, 170, 74)
PICKLE_DARK = (64, 130, 54)
PICKLE_LIGHT = (146, 204, 100)
KETCHUP = (208, 46, 42)
KETCHUP_DARK = (166, 30, 36)
ONION = (242, 178, 66)
ONION_DARK = (198, 122, 38)
ONION_LIGHT = (255, 218, 128)
BLUSH = (248, 150, 150)
PINK = (248, 168, 196)
HEART = (244, 110, 150)
TEAR = (140, 200, 245)
CARROT = (242, 130, 46)
CARROT_DARK = (206, 100, 34)
LEAF = (74, 162, 82)
LEAF_DARK = (50, 128, 62)
CARTON = (198, 152, 98)
CARTON_DARK = (164, 120, 72)
BULB = (255, 236, 170)


class Canvas:
    """RGB bytearray canvas; all drawing coords are logical (1024)."""

    def __init__(self):
        self.px = bytearray(DEV * DEV * 3)

    # -- low level ------------------------------------------------------
    def _span(self, y, x0, x1, color, alpha=255):
        if y < 0 or y >= DEV:
            return
        if x0 < 0:
            x0 = 0
        if x1 >= DEV:
            x1 = DEV - 1
        if x1 < x0:
            return
        row = y * DEV * 3
        r, g, b = color
        if alpha >= 255:
            seg = bytes((r, g, b)) * (x1 - x0 + 1)
            self.px[row + x0 * 3: row + (x1 + 1) * 3] = seg
        else:
            inv = 255 - alpha
            px = self.px
            for x in range(x0, x1 + 1):
                i = row + x * 3
                px[i] = (r * alpha + px[i] * inv) // 255
                px[i + 1] = (g * alpha + px[i + 1] * inv) // 255
                px[i + 2] = (b * alpha + px[i + 2] * inv) // 255

    # -- shapes ---------------------------------------------------------
    def rect(self, x, y, w, h, color, alpha=255):
        x0, x1 = int(x * SS), int((x + w) * SS) - 1
        for yy in range(int(y * SS), int((y + h) * SS)):
            self._span(yy, x0, x1, color, alpha)

    def ellipse(self, cx, cy, rx, ry, color, alpha=255):
        y0, y1 = int((cy - ry) * SS), int((cy + ry) * SS)
        for yy in range(y0, y1 + 1):
            t = ((yy / SS) - cy) / ry
            if t < -1.0 or t > 1.0:
                continue
            half = rx * math.sqrt(1.0 - t * t)
            self._span(yy, int((cx - half) * SS), int((cx + half) * SS),
                       color, alpha)

    def circle(self, cx, cy, r, color, alpha=255):
        self.ellipse(cx, cy, r, r, color, alpha)

    def capsule_v(self, cx, y_top, y_bot, r, color, alpha=255):
        """Vertical capsule: centres of the end caps at y_top / y_bot."""
        self.rect(cx - r, y_top, 2 * r, y_bot - y_top, color, alpha)
        self.circle(cx, y_top, r, color, alpha)
        self.circle(cx, y_bot, r, color, alpha)

    def line(self, x1, y1, x2, y2, width, color, alpha=255):
        """Thick segment stamped with circles (round caps)."""
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(dist * SS / max(1.0, width * 0.5)))
        r = width / 2.0
        for i in range(steps + 1):
            t = i / steps
            self.circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, r,
                        color, alpha)

    def polygon(self, points, color, alpha=255):
        ys = [p[1] for p in points]
        y0, y1 = int(min(ys) * SS), int(max(ys) * SS)
        n = len(points)
        for yy in range(y0, y1 + 1):
            y = yy / SS
            nodes = []
            for i in range(n):
                x1, y1p = points[i]
                x2, y2p = points[(i + 1) % n]
                if (y1p <= y < y2p) or (y2p <= y < y1p):
                    nodes.append(x1 + (y - y1p) * (x2 - x1) / (y2p - y1p))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self._span(yy, int(nodes[i] * SS), int(nodes[i + 1] * SS),
                           color, alpha)

    def rounded_rect(self, x, y, w, h, r, color, alpha=255):
        self.rect(x + r, y, w - 2 * r, h, color, alpha)
        self.rect(x, y + r, w, h - 2 * r, color, alpha)
        for cx, cy in ((x + r, y + r), (x + w - r, y + r),
                       (x + r, y + h - r), (x + w - r, y + h - r)):
            self.circle(cx, cy, r, color, alpha)

    def annulus(self, cx, cy, r_out, r_in, color, alpha=255):
        y0, y1 = int((cy - r_out) * SS), int((cy + r_out) * SS)
        for yy in range(y0, y1 + 1):
            dy = (yy / SS) - cy
            if abs(dy) > r_out:
                continue
            half_out = math.sqrt(r_out * r_out - dy * dy)
            if abs(dy) < r_in:
                half_in = math.sqrt(r_in * r_in - dy * dy)
                self._span(yy, int((cx - half_out) * SS),
                           int((cx - half_in) * SS), color, alpha)
                self._span(yy, int((cx + half_in) * SS),
                           int((cx + half_out) * SS), color, alpha)
            else:
                self._span(yy, int((cx - half_out) * SS),
                           int((cx + half_out) * SS), color, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, width, color, alpha=255):
        """Elliptical arc stroke; angles in degrees, 0 = +x, CW (y down)."""
        steps = max(8, int(abs(a1 - a0) * max(rx, ry) / 40.0))
        prev = None
        for i in range(steps + 1):
            a = math.radians(a0 + (a1 - a0) * i / steps)
            p = (cx + rx * math.cos(a), cy + ry * math.sin(a))
            if prev is not None:
                self.line(prev[0], prev[1], p[0], p[1], width, color, alpha)
            prev = p

    def heart(self, cx, cy, s, color, alpha=255):
        self.circle(cx - 0.42 * s, cy - 0.28 * s, 0.46 * s, color, alpha)
        self.circle(cx + 0.42 * s, cy - 0.28 * s, 0.46 * s, color, alpha)
        self.polygon([(cx - 0.86 * s, cy - 0.05 * s),
                      (cx + 0.86 * s, cy - 0.05 * s),
                      (cx, cy + 0.95 * s)], color, alpha)

    def sparkle(self, cx, cy, s, color, alpha=255):
        pts = []
        for i in range(8):
            a = math.radians(i * 45 - 90)
            r = s if i % 2 == 0 else s * 0.22
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.polygon(pts, color, alpha)

    def tear(self, cx, cy, s, color=TEAR):
        self.polygon([(cx, cy - s), (cx - 0.62 * s, cy + 0.25 * s),
                      (cx + 0.62 * s, cy + 0.25 * s)], color)
        self.circle(cx, cy + 0.28 * s, 0.62 * s, color)

    # -- background -----------------------------------------------------
    def paint_background(self):
        """Dark fridge interior, warm bulb glow, soft pool on the couple,
        vignette at the edges. One pass over device pixels."""
        px = self.px
        bulb_x, bulb_y = 512.0, 104.0
        pool_x, pool_y = 512.0, 540.0
        for yy in range(DEV):
            y = yy / SS
            t = y / SIZE
            # vertical gradient: deep fridge navy, slightly lifted low
            br = 9 + 11 * t
            bg = 19 + 17 * t
            bb = 42 + 26 * t
            dy_b = y - bulb_y
            dy_p = y - pool_y
            row = yy * DEV * 3
            for xx in range(DEV):
                x = xx / SS
                dx_b = x - bulb_x
                glow = 1.0 / (1.0 + (dx_b * dx_b + dy_b * dy_b) / 52000.0)
                dx_p = x - pool_x
                pool = 1.0 / (1.0 + (dx_p * dx_p + dy_p * dy_p) / 150000.0)
                edge = abs(x - 512.0) / 512.0
                vig = 1.0 - 0.45 * edge * edge * edge
                r = (br + 118 * glow + 30 * pool) * vig
                g = (bg + 84 * glow + 22 * pool) * vig
                b = (bb + 30 * glow + 8 * pool) * vig
                i = row + xx * 3
                px[i] = 255 if r > 255 else int(r)
                px[i + 1] = 255 if g > 255 else int(g)
                px[i + 2] = 255 if b > 255 else int(b)

    # -- output ---------------------------------------------------------
    def downsample(self):
        """Box-average SSxSS blocks into SIZE x SIZE RGB bytes."""
        px = self.px
        out = bytearray(SIZE * SIZE * 3)
        stride = DEV * 3
        for y in range(SIZE):
            r0 = (2 * y) * stride
            r1 = r0 + stride
            o = y * SIZE * 3
            for x in range(SIZE):
                i0 = r0 + x * 6
                i1 = r1 + x * 6
                j = o + x * 3
                out[j] = (px[i0] + px[i0 + 3] + px[i1] + px[i1 + 3]) >> 2
                out[j + 1] = (px[i0 + 1] + px[i0 + 4] +
                              px[i1 + 1] + px[i1 + 4]) >> 2
                out[j + 2] = (px[i0 + 2] + px[i0 + 5] +
                              px[i1 + 2] + px[i1 + 5]) >> 2
        return bytes(out)


def png_bytes(rgb, width, height):
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)  # filter: none
        raw += rgb[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        body = tag + data
        return (struct.pack(">I", len(data)) + body +
                struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
            chunk(b"IEND", b""))


# ------------------------------------------------------------------- scene
def draw_scene(c):
    c.paint_background()

    # warm light cone from the bulb down onto the couple
    c.polygon([(512, 118), (210, 806), (814, 806)], (255, 214, 130), 10)

    # fridge frame: side walls, top and bottom bars, inner highlights
    frame = (12, 20, 38)
    c.rect(0, 0, 64, SIZE, frame)
    c.rect(960, 0, 64, SIZE, frame)
    c.rect(0, 0, SIZE, 46, frame)
    c.rect(0, 966, SIZE, 58, frame)
    c.rect(64, 46, 4, 920, (110, 145, 185), 130)
    c.rect(956, 46, 4, 920, (110, 145, 185), 130)
    c.rect(64, 46, 892, 4, (110, 145, 185), 110)

    # wall clock, small, showing exactly 3:00
    c.circle(152, 118, 56, INK)
    c.circle(152, 118, 49, CREAM)
    for k in range(12):
        a = math.radians(k * 30)
        c.circle(152 + 40 * math.sin(a), 118 - 40 * math.cos(a), 3.4, INK)
    c.line(152, 118, 152, 84, 7, INK)          # minute hand up
    c.line(152, 118, 182, 118, 8, INK)         # hour hand on 3
    c.circle(152, 118, 6, KETCHUP)

    # little ledges with jars, top corners (faint, out of the way)
    jar = (74, 104, 138)
    jar_dark = (56, 82, 112)
    c.rect(84, 212, 168, 10, SHELF_FRONT)
    c.rounded_rect(196, 170, 42, 44, 9, jar)
    c.rect(196, 162, 42, 12, jar_dark)
    c.rounded_rect(118, 182, 56, 32, 9, (96, 124, 120))
    c.rect(118, 175, 56, 10, (72, 98, 94))
    c.rect(772, 212, 178, 10, SHELF_FRONT)
    c.capsule_v(806, 128, 196, 21, (88, 120, 150))
    c.rect(796, 100, 20, 22, jar_dark)
    c.rounded_rect(846, 150, 54, 64, 10, jar)
    c.rect(846, 141, 54, 13, jar_dark)
    c.rounded_rect(850, 172, 46, 26, 5, CREAM, 200)
    c.capsule_v(928, 140, 198, 17, (110, 96, 130))
    c.rect(920, 116, 16, 20, (86, 74, 104))

    # faint jars on the dark lower shelf
    for jx, jw, jh, col in ((150, 74, 96, (34, 52, 84)),
                            (300, 58, 74, (30, 46, 76)),
                            (660, 64, 86, (32, 50, 82)),
                            (828, 80, 100, (34, 52, 84))):
        c.rounded_rect(jx, 958 - jh, jw, jh, 12, col)
        c.rect(jx + 4, 950 - jh, jw - 8, 12, (24, 38, 64))
        c.rect(jx + 10, 966 - jh, 8, jh - 26, (90, 120, 160), 70)

    # main shelf the wedding stands on
    c.rect(64, 794, 892, 18, SHELF_TOP)
    c.rect(64, 794, 892, 4, SHELF_LINE)
    c.rect(64, 812, 892, 30, SHELF_FRONT)
    c.rect(64, 812, 892, 4, (58, 80, 108))

    # cold mist curling over the shelf edges
    c.ellipse(180, 792, 130, 20, WHITE, 34)
    c.ellipse(850, 790, 120, 18, WHITE, 30)

    # soft shadows under the cast
    for sx, sr in ((340, 118), (684, 110), (512, 96), (160, 86), (896, 66)):
        c.ellipse(sx, 802, sr, 15, (8, 14, 28), 120)

    # ------------------------------------------------ ketchup officiant
    # body
    c.rounded_rect(428, 262, 168, 462, 58, INK)
    c.rounded_rect(436, 270, 152, 446, 52, KETCHUP)
    c.ellipse(472, 470, 20, 150, (255, 150, 130), 70)     # sheen
    # neck + cap, connected
    c.rect(486, 238, 52, 40, KETCHUP_DARK)
    c.rounded_rect(466, 192, 92, 56, 14, INK)
    c.rounded_rect(473, 199, 78, 42, 11, CREAM)
    for gx in (491, 512, 533):
        c.rect(gx, 204, 6, 32, (214, 198, 168))
    # face
    for ex in (484, 540):
        c.ellipse(ex, 352, 15, 19, WHITE)
        c.circle(ex, 358, 7.5, INK)
        c.circle(ex + 3, 354, 2.6, WHITE)
    c.arc(512, 388, 26, 20, 15, 165, 7, INK)              # solemn smile
    c.ellipse(462, 392, 15, 9, BLUSH, 150)
    c.ellipse(562, 392, 15, 9, BLUSH, 150)
    # white collar + little bow tie; tomato label low, below the ring
    c.polygon([(476, 424), (548, 424), (512, 470)], CREAM)
    c.polygon([(512, 438), (482, 422), (482, 454)], INK)
    c.polygon([(512, 438), (542, 422), (542, 454)], INK)
    c.circle(512, 438, 9, (58, 40, 58))
    c.rounded_rect(470, 664, 84, 58, 11, CREAM)
    c.circle(512, 696, 17, KETCHUP)
    c.polygon([(499, 683), (525, 683), (512, 671)], LEAF)

    # ------------------------------------------------ pickle's veil
    c.ellipse(738, 474, 80, 190, WHITE, 60)
    c.ellipse(722, 496, 54, 158, WHITE, 42)
    c.arc(738, 474, 80, 190, -52, 72, 5, WHITE, 60)       # soft hem edge

    # ------------------------------------------------ sausage groom
    c.capsule_v(340, 332, 706, 100, INK)
    c.capsule_v(340, 332, 706, 92, SAUSAGE)
    c.ellipse(340, 240, 26, 17, INK)                      # casing knot
    c.ellipse(340, 242, 19, 12, SAUSAGE_DARK)
    c.capsule_v(300, 360, 660, 17, SAUSAGE_LIGHT, 110)    # sheen
    for gy in (624, 668, 712):                            # grill marks
        c.arc(340, gy - 26, 66, 30, 25, 155, 9, SAUSAGE_DARK, 170)
    # white shirt front + bow tie
    c.polygon([(340, 512), (302, 612), (378, 612)], CREAM)
    c.polygon([(340, 500), (288, 472), (288, 528)], INK)
    c.polygon([(340, 500), (392, 472), (392, 528)], INK)
    c.circle(340, 500, 15, (58, 40, 58))
    # face, gazing right at the bride
    for ex in (308, 372):
        c.ellipse(ex, 378, 19, 24, WHITE)
        c.circle(ex + 7, 382, 9.5, INK)
        c.circle(ex + 10, 377, 3.4, WHITE)
    c.arc(308, 338, 22, 13, 200, 335, 7, INK)             # brows
    c.arc(372, 338, 22, 13, 205, 340, 7, INK)
    c.arc(340, 434, 30, 24, 18, 162, 8, INK)              # happy smile
    c.ellipse(340, 452, 16, 11, INK)
    c.ellipse(340, 457, 11, 6, (226, 110, 120))
    c.ellipse(282, 430, 19, 11, BLUSH, 170)
    c.ellipse(398, 430, 19, 11, BLUSH, 170)

    # ------------------------------------------------ pickle bride
    c.capsule_v(684, 352, 712, 96, INK)
    c.capsule_v(684, 352, 712, 88, PICKLE)
    c.capsule_v(646, 386, 676, 15, PICKLE_LIGHT, 120)     # sheen
    bumps = [(726, 420, 11), (742, 520, 12), (716, 618, 10), (656, 560, 9),
             (738, 700, 10), (628, 468, 9), (700, 300, 9), (640, 716, 9)]
    for bx, by, br in bumps:
        c.circle(bx, by, br, PICKLE_DARK, 150)
        c.circle(bx - 3, by - 3, br * 0.5, PICKLE_LIGHT, 170)
    # face, gazing left at the groom
    for ex in (652, 716):
        c.ellipse(ex, 392, 18, 23, WHITE)
        c.circle(ex - 7, 396, 9, INK)
        c.circle(ex - 4, 391, 3.2, WHITE)
        for lx in (-14, 0, 14):                           # lashes
            c.line(ex + lx, 372, ex + lx * 1.35, 358, 5, INK)
    c.arc(684, 452, 25, 19, 20, 160, 7, INK)              # smile
    c.ellipse(622, 442, 18, 11, BLUSH, 180)
    c.ellipse(746, 442, 18, 11, BLUSH, 180)
    # veil band + flower crown
    c.arc(684, 330, 82, 66, 195, 345, 15, WHITE, 225)
    for fx, fy, fr, col in ((628, 282, 15, PINK), (660, 262, 17, WHITE),
                            (696, 258, 16, PINK), (730, 272, 14, WHITE),
                            (756, 296, 12, PINK)):
        c.circle(fx, fy, fr, col)
        c.circle(fx, fy, fr * 0.42, ONION_LIGHT)

    # officiant's raised blessing arms, front layer so they stay visible
    for ax, hx in ((456, 440), (568, 584)):
        c.line(ax, 486, hx, 306, 34, INK)
        c.line(ax, 486, hx, 306, 25, KETCHUP)
        c.circle(hx, 292, 20, INK)
        c.circle(hx, 292, 15, KETCHUP)
        for fx in (-9, 0, 9):                             # little fingers
            c.line(hx + fx, 282, hx + fx * 1.3, 264, 6, INK)
            c.line(hx + fx, 282, hx + fx * 1.3, 266, 3.5, KETCHUP)

    # ------------------------------------------------ arms to the ring
    c.line(414, 592, 430, 562, 34, INK)
    c.line(414, 592, 430, 562, 25, SAUSAGE)
    c.line(610, 592, 594, 562, 34, INK)
    c.line(610, 592, 594, 562, 25, PICKLE)

    # ------------------------------------------------ the onion ring
    c.annulus(512, 560, 104, 52, INK)
    c.annulus(512, 560, 97, 54, ONION)
    c.annulus(512, 560, 97, 86, ONION_DARK, 130)          # toasted edge
    c.annulus(512, 560, 66, 54, (255, 238, 196), 135)     # pale onion layer
    c.arc(512, 560, 78, 78, 150, 262, 13, ONION_LIGHT, 230)   # highlight
    for sx, sy in ((448, 508), (578, 504), (442, 600), (584, 604),
                   (512, 644), (484, 476), (546, 476), (458, 552),
                   (568, 552)):
        c.circle(sx, sy, 6, ONION_DARK, 200)              # breading
    # hands gripping the ring at its sides
    c.circle(424, 560, 21, INK)
    c.circle(424, 560, 16, SAUSAGE)
    c.circle(600, 560, 21, INK)
    c.circle(600, 560, 16, PICKLE)
    c.sparkle(392, 492, 15, (255, 240, 190))
    c.sparkle(634, 488, 15, (255, 240, 190))

    # ------------------------------------------------ broccoli bouquet
    c.line(758, 636, 792, 678, 30, INK)
    c.line(758, 636, 792, 678, 21, PICKLE)
    c.polygon([(754, 672), (838, 672), (796, 772)], INK)    # wrap
    c.polygon([(762, 678), (830, 678), (796, 758)], PINK)
    c.line(796, 714, 796, 750, 6, (232, 128, 168))
    c.line(782, 692, 776, 644, 9, LEAF_DARK)
    c.line(796, 694, 796, 636, 9, LEAF_DARK)
    c.line(810, 692, 818, 646, 9, LEAF_DARK)
    for fx, fy, fr in ((764, 628, 23), (796, 608, 27), (828, 630, 22),
                       (780, 648, 19), (814, 650, 18)):
        c.circle(fx, fy, fr, LEAF_DARK)
        c.circle(fx - 5, fy - 6, fr * 0.62, LEAF)
    c.circle(796, 706, 15, INK)
    c.circle(796, 706, 11, PICKLE)

    # hearts drifting up beside the officiant's cap
    c.heart(418, 240, 20, HEART)
    c.heart(608, 234, 16, HEART)
    c.heart(512, 168, 15, PINK)

    # ------------------------------------------------ audience: eggs
    for ex, ey in ((118, 716), (160, 698), (202, 716)):
        c.ellipse(ex, ey, 34, 43, INK)
        c.ellipse(ex, ey, 30, 39, WHITE)
        c.arc(ex - 12, ey - 4, 8, 7, 15, 165, 5, INK)     # happy shut eyes
        c.arc(ex + 12, ey - 4, 8, 7, 15, 165, 5, INK)
        c.ellipse(ex, ey + 14, 8, 10, INK)                # wailing mouth
        c.ellipse(ex, ey + 19, 5, 5, (226, 110, 120))
        c.tear(ex - 34, ey + 8, 11)
        c.tear(ex + 34, ey + 8, 11)
    c.polygon([(78, 742), (242, 742), (226, 810), (94, 810)], INK)
    c.polygon([(84, 746), (236, 746), (222, 806), (98, 806)], CARTON)
    for gx in (118, 160, 202):
        c.line(gx - 14, 752, gx - 10, 800, 6, CARTON_DARK)
    c.rect(84, 742, 152, 10, CARTON_DARK)

    # ------------------------------------------------ audience: carrots
    for cx, top in ((862, 676), (904, 660), (940, 684)):
        for a in (-26, 0, 26):                            # leafy tops
            rad = math.radians(a - 90)
            c.line(cx, top + 6, cx + 44 * math.cos(rad),
                   top + 6 + 44 * math.sin(rad), 11, LEAF)
        c.polygon([(cx - 21, top), (cx + 21, top), (cx, 806)], INK)
        c.polygon([(cx - 17, top + 3), (cx + 17, top + 3), (cx, 800)],
                  CARROT)
        c.line(cx - 11, top + 42, cx + 6, top + 42, 6, CARROT_DARK)
        c.line(cx - 8, top + 84, cx + 5, top + 84, 6, CARROT_DARK)
        c.arc(cx - 8, top + 24, 6, 5, 15, 165, 4.5, INK)
        c.arc(cx + 8, top + 24, 6, 5, 15, 165, 4.5, INK)
        c.ellipse(cx, top + 40, 6, 8, INK)
        c.tear(cx - 24, top + 30, 9)
        c.tear(cx + 24, top + 30, 9)

    # shelf front edge back over the audience bottoms
    c.rect(64, 812, 892, 30, SHELF_FRONT)
    c.rect(64, 812, 892, 4, (58, 80, 108))

    # ------------------------------------------------ the fridge bulb
    c.rect(490, 46, 44, 30, (70, 84, 108))
    c.rect(490, 66, 44, 8, (52, 64, 86))
    c.circle(512, 106, 34, (255, 214, 120), 90)
    c.circle(512, 106, 27, BULB)
    c.circle(502, 96, 9, WHITE)


def main():
    canvas = Canvas()
    draw_scene(canvas)
    rgb = canvas.downsample()
    data = png_bytes(rgb, SIZE, SIZE)
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "entry.png")
    with open(path, "wb") as fh:
        fh.write(data)
    print("wrote %s (%d bytes)" % (path, len(data)))


if __name__ == "__main__":
    main()
