#!/usr/bin/env python3
"""Generate the Debreate 2.0 logo PNGs from geometry (no external deps).

Usage:  python3 bitmaps/icon/generate_logo.py
Writes: bitmaps/icon/64/logo.png and bitmaps/icon/16/logo.png
Master artwork: bitmaps/icon/logo.svg

Copyright (c) 2026 Esteban Manuel Navas Martin <esteban@algodelinux.com>
Design derived from the original Debreate artwork by Jordan Irwin
(AntumDeluge). Licensed under the MIT license, see LICENSE.txt.
"""
#!/usr/bin/env python
import zlib, struct, math

SS = 4  # supersampling

def lerp(a, b, t): return a + (b - a) * t

def render(size, detail=True):
    S = size * SS
    buf = [[0.0, 0.0, 0.0, 0.0] for _ in range(S * S)]  # premult-ish stra alpha
    px = [[0.0,0.0,0.0,0.0]] * 0

    def blend(x, y, r, g, b, a):
        if a <= 0: return

        i = y * S + x
        ca = buf[i][3]
        na = a + ca * (1 - a)
        if na <= 0: return
        buf[i][0] = (r * a + buf[i][0] * ca * (1 - a)) / na
        buf[i][1] = (g * a + buf[i][1] * ca * (1 - a)) / na
        buf[i][2] = (b * a + buf[i][2] * ca * (1 - a)) / na
        buf[i][3] = na

    def fill_shape(test, color_at, bbox):
        x0, y0, x1, y1 = [int(v) for v in bbox]
        for yy in range(max(0, y0), min(S, y1)):
            for xx in range(max(0, x0), min(S, x1)):
                a = test(xx, yy)
                if a > 0:
                    r, g, b, al = color_at(xx, yy)
                    blend(xx, yy, r, g, b, al * a)

    sc = S / 64.0  # scale from 64-unit design space
    def P(v): return v * sc

    # --- soft drop shadow (gaussian-ish falloff) ---
    if detail:
        cx, cy, rad = P(32), P(34.8), P(29.2)
        def shadow_test(x, y):
            d = math.hypot(x - cx, y - cy)
            t = (rad - d) / (P(4.5))
            return max(0.0, min(1.0, t)) * 0.32
        fill_shape(shadow_test, lambda x, y: (8, 18, 60, 1.0), (0, 0, S, S))

    # --- blue disc with vertical gradient ---
    cx, cy, rad = P(32), P(32), P(29)
    top, bot = (77, 130, 240), (26, 58, 152)   # #4D82F0 -> #1A3A98
    def disc_test(x, y):
        d = math.hypot(x - cx, y - cy)
        return max(0.0, min(1.0, rad - d + 0.0))  # hard inside; AA via SS
    def disc_col(x, y):
        t = (y - P(3)) / (P(61) - P(3))
        t = max(0.0, min(1.0, t))
        # slight radial luminance lift at top-left for depth
        dl = (P(32) - x) * 0.0012 + (P(32) - y) * 0.0022
        return (lerp(top[0], bot[0], t) + dl*40, lerp(top[1], bot[1], t) + dl*40, lerp(top[2], bot[2], t), 1.0)
    fill_shape(disc_test, disc_col, (0, 0, S, S))

    # --- rim highlight (top half), thin light arc ---
    if detail:
        def rim_test(x, y):
            d = math.hypot(x - cx, y - cy)
            t = (P(27.6) - d) / P(1.4)
            if t <= 0: return 0.0
            if y > cy: t *= max(0.0, 1 - (y - cy) / P(14))
            return max(0.0, min(1.0, t)) * 0.20
        fill_shape(rim_test, lambda x, y: (255, 255, 255, 1.0), (0, 0, S, S))

    # --- red lobes (rounded rects, vertical gradient) ---
    rtop, rbot = (255, 106, 71), (206, 40, 16)  # #FF6A47 -> #CE2810
    def rr_test(x0, y0, x1, y1, rad_r):
        X0, Y0, X1, Y1, RR = P(x0), P(y0), P(x1), P(y1), P(rad_r)
        def test(x, y):
            # inside rounded rect with 1px soft edge handled by SS
            if x < X0 or x > X1 or y < Y0 or y > Y1: return 0.0
            qx = max(X0 + RR - x, x - (X1 - RR), 0)
            qy = max(Y0 + RR - y, y - (Y1 - RR), 0)
            if qx > 0 and qy > 0:
                if math.hypot(qx, qy) > RR: return 0.0
            return 1.0
        return test
    def red_col(x, y):
        t = (y - P(16.5)) / (P(47.5) - P(16.5))
        t = max(0.0, min(1.0, t))
        return (lerp(rtop[0], rbot[0], t), lerp(rtop[1], rbot[1], t), lerp(rtop[2], rbot[2], t), 1.0)
    fill_shape(rr_test(15.5, 16.5, 29.5, 47.5, 6.5), red_col,
               (P(14), P(15), P(31), P(49)))
    fill_shape(rr_test(34.5, 16.5, 48.5, 47.5, 6.5), red_col,
               (P(33), P(15), P(50), P(49)))

    # --- seam highlight between lobes ---
    if detail:
        def seam_test(x, y):
            if y < P(18) or y > P(46): return 0.0
            t = (P(1.1) - abs(x - P(32))) / P(1.1)
            return max(0.0, min(1.0, t)) * 0.22
        fill_shape(seam_test, lambda x, y: (235, 244, 255, 1.0), (P(30), P(17), P(34), P(47)))

    # --- downsample ---
    out = bytearray()
    for y in range(size):
        row = bytearray([0])  # filter 0
        for x in range(size):
            r = g = b = a = 0.0
            for dy in range(SS):
                for dx in range(SS):
                    p = buf[(y*SS+dy)*S + (x*SS+dx)]
                    r += p[0]; g += p[1]; b += p[2]; a += p[3]
            n = SS*SS
            row += bytes((min(255, int(r/n + 0.5)), min(255, int(g/n + 0.5)),
                          min(255, int(b/n + 0.5)), min(255, int(255*a/n + 0.5))))
        out += row
    return out, size

def write_png(path, raw, size):
    def chunk(typ, data):
        c = struct.pack('>I', len(data)) + typ + data
        return c + struct.pack('>I', zlib.crc32(typ + data) & 0xffffffff)
    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
    png += chunk("IDAT", zlib.compress(raw, 9))
    png += chunk(bytes(b'IEND'), b'')
    open(path, 'wb').write(png)

import os
HERE = os.path.dirname(os.path.abspath(__file__))
for s in (64, 16):
    raw, n = render(s)
    out = os.path.join(HERE, str(s), 'logo.png')
    write_png(out, raw, n)
    print('wrote', out)
