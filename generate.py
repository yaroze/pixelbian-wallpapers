#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Pixelbian retro wallpapers: glossy gradients, light ribbons, bokeh, glass
shapes, aurora waves and fine grain, in the general look of mid-2000s phone
themes.

Everything is drawn here from scratch (numpy + Pillow), with fixed seeds, so
the output is the same on every run. No outside artwork is used or imitated:
only the general look of that era.

Three axes:
  design      ten compositions (see DESIGNS)
  palette     colour family (see PALETTES); every design also has a native
              palette, which is its original look
  resolution  target screen (see FRAMES); each design is laid out for
              portrait or landscape, keeping the screen's safe areas
              (status bar, camera cut-out, lock-screen clock) calm
Most designs have a vivid and a dark (OLED) variant.

  generate.py --out DIR                       # everything
  generate.py --out DIR --res pixel6 --only bloom --palette pink blue
  generate.py --out DIR --palette native --sheets
  generate.py --out DIR --index-only           # catalogue for apps
  generate.py --list

Output: DIR/<resolution>/<design>-<palette>[-dark].png and, with --sheets,
DIR/contact-sheets/<resolution>/<design>.png plus
DIR/contact-sheets/<resolution>-overview.png; with --index, DIR/index.json
and DIR/thumbs/<resolution>/<design>-<palette>[-dark].jpg (see "catalogue").

Needs python3-numpy and python3-pil; pngquant and optipng are used when
present to shrink the PNGs.
"""
import argparse
import colorsys
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import time
from functools import lru_cache

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- screens
# size: pixels. top: height (px) of the darkened status/menu bar band.
# spots: camera cut-outs to keep dark (cx, cy, rx, ry in px).
# zone: (y0, y1) in reference units; above y0 the clock area is softened and
# its brightness capped, fading out at y1. Reference frame: 1080x2400 for
# portrait, 1920x1080 for landscape.
FRAMES = {
    'pixel6': dict(size=(1080, 2400), top=200, spots=[(540, 68, 90, 90)],
                   zone=(640, 1000), soften=0.55, desc='Pixel 6 (punch hole)'),
    'iphone17': dict(size=(1206, 2622), top=290, spots=[(603, 90, 230, 105)],
                     zone=(640, 1000), soften=0.55, desc='iPhone 17 (Dynamic Island)'),
    'fhd-portrait': dict(size=(1080, 1920), top=150, spots=[],
                         zone=(640, 1000), soften=0.55, desc='1080x1920 portrait'),
    'mac-m1': dict(size=(2560, 1600), top=110, spots=[],
                   zone=(170, 390), soften=0.3, desc='MacBook Air/Pro 13" M1'),
    'fhd-landscape': dict(size=(1920, 1080), top=80, spots=[],
                          zone=(170, 390), soften=0.3, desc='1920x1080 landscape'),
}

# frame state, set by set_frame(); the drawing code uses these globals
FR = None
W = H = RW = RH = 0
SX = SY = U = 1.0
LAND = False
X = Y = XS = XR = YR = XRS = None


def set_frame(name):
    global FR, W, H, RW, RH, SX, SY, U, LAND, X, Y, XS, XR, YR, XRS
    FR = FRAMES[name]
    W, H = FR['size']
    LAND = W > H
    RW, RH = (1920, 1080) if LAND else (1080, 2400)
    SX, SY = W / RW, H / RH
    U = min(W, H) / 1080          # size scale (px per reference unit)
    Y, X = np.mgrid[0:H, 0:W].astype(np.float32)
    XS = np.arange(W, dtype=np.float32)
    XRS = XS / np.float32(SX)     # reference x of each column
    XR = X / np.float32(SX)       # reference coordinates of each pixel
    YR = Y / np.float32(SY)


def fx(x):
    return x * SX


def fy(y):
    return y * SY


def pick(portrait, landscape):
    return landscape if LAND else portrait


# ---------------------------------------------------------------- palettes
# target OKLCH hue (degrees), chroma factor, mid-tone lightness lift.
# A design's colours are turned in OKLCH so that its key colour lands on the
# target hue; perceived lightness stays, so dark stays dark. Each design has
# a hue spread: 1 keeps its secondary hues, lower values pull them towards
# the target. Add a colour here and every design can use it.
PALETTES = {
    'orange': (55, 1.0, 0.0),
    'blue': (255, 1.0, 0.0),
    'green': (145, 1.0, 0.0),
    'red': (27, 1.05, 0.0),
    'purple': (305, 1.0, 0.0),
    'pink': (352, 0.85, 0.04),
    'teal': (195, 1.0, 0.0),
    'gold': (85, 0.95, 0.04),
    'graphite': (250, 0.12, 0.0),
}
COLOURS = ['orange', 'blue', 'green', 'red', 'purple', 'pink', 'teal', 'gold']

PAL = None        # active mapping (tuple) or None for the design's own colours

_M1 = np.array([[0.4122214708, 0.5363325363, 0.0514459929],
                [0.2119034982, 0.6806995451, 0.1073969566],
                [0.0883024619, 0.2817188376, 0.6299787005]])
_M2 = np.array([[0.2104542553, 0.7936177850, -0.0040720468],
                [1.9779984951, -2.4285922050, 0.4505937099],
                [0.0259040371, 0.7827717662, -0.8086757660]])
_M1I = np.linalg.inv(_M1)
_M2I = np.linalg.inv(_M2)


def _to_lin(c):
    c = np.asarray(c, float)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def _to_srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, 12.92 * c, 1.055 * c ** (1 / 2.4) - 0.055)


def oklch(rgb):
    lab = _M2 @ np.cbrt(_M1 @ _to_lin(rgb))
    return lab[0], math.hypot(lab[1], lab[2]), math.degrees(math.atan2(lab[2], lab[1])) % 360


def _lin_from_oklch(L, C, h):
    a, b = C * math.cos(math.radians(h)), C * math.sin(math.radians(h))
    return _M1I @ ((_M2I @ np.array([L, a, b])) ** 3)


def _in_gamut(lin):
    return lin.min() >= -1e-5 and lin.max() <= 1 + 1e-5


def from_oklch(L, C, h):
    lin = _lin_from_oklch(L, C, h)
    if not _in_gamut(lin):
        # out of gamut: first give up a little lightness (keeps saturated
        # lights saturated), then chroma
        for i in range(1, int(min(0.12, 0.6 * C) * 100) + 1):
            m = _lin_from_oklch(L - 0.01 * i, C, h)
            if _in_gamut(m):
                return _to_srgb(m)
        lo, hi = 0.0, C
        for _ in range(24):
            mid = (lo + hi) / 2
            m = _lin_from_oklch(L, mid, h)
            if m.min() < -1e-5 or m.max() > 1 + 1e-5:
                hi = mid
            else:
                lo = mid
        lin = _lin_from_oklch(L, lo, h)
    return _to_srgb(lin)


def make_pal(palette, key_hex, spread):
    th, cf, dl = PALETTES[palette]
    key = oklch(_hex(key_hex))[2]
    return (th, cf, dl, key, 0.0 if cf < 0.3 else spread)


@lru_cache(maxsize=None)
def _map_rgb(rgb, pal):
    th, cf, dl, key, k = pal
    L, C, h = oklch(np.array(rgb))
    dh = (h - key + 180) % 360 - 180
    L2 = min(1.0, L + dl * 4 * L * (1 - L))
    return tuple(float(v) for v in from_oklch(L2, C * cf, th + k * dh))


def pal_colour(dh, L, C):
    """A saturated colour of the active palette: its hue + dh, lightness L,
    chroma C (reduced to fit the gamut)."""
    return np.array(from_oklch(L, C * PAL[1], PAL[0] + dh), np.float32)


def _hex(s):
    s = s.lstrip('#')
    return tuple(int(s[i:i + 2], 16) / 255 for i in (0, 2, 4))


def rgbc(rgb, keep=False):
    """Colour (r, g, b floats) through the active palette (keep: as is)."""
    if PAL is None or keep:
        return np.array(rgb, np.float32)
    return np.array(_map_rgb(tuple(round(float(v), 4) for v in rgb), PAL), np.float32)


def hexc(s, keep=False):
    return rgbc(_hex(s), keep)


WHITE = np.array([1, 1, 1], np.float32)
BLACK = np.array([0, 0, 0], np.float32)


# ---------------------------------------------------------------- basics

def mix(a, b, t):
    return a + (b - a) * t


def sstep(e0, e1, x):
    den = np.asarray(e1 - e0, np.float32)
    den = np.where(np.abs(den) < 1e-6, np.float32(1e-6), den)
    t = np.clip((x - e0) / den, 0, 1)
    return t * t * (3 - 2 * t)


def _alpha(a):
    return np.clip(a, 0, 1)[..., None]


def screen(dst, col, a):
    """Screen-blend colour col (3,) or (...,3) with coverage a into dst."""
    dst[:] = 1 - (1 - dst) * (1 - np.clip(col * _alpha(a), 0, 1))


def over(dst, col, a):
    dst += (col - dst) * _alpha(a)


def gradient(stops, angle=90, keep=False):
    """Linear gradient over the frame; angle 90 runs top to bottom."""
    r = math.radians(angle)
    dx, dy = math.cos(r), math.sin(r)
    p = X * dx + Y * dy
    c = [0, W * dx, H * dy, W * dx + H * dy]
    t = (p - min(c)) / (max(c) - min(c))
    return _ramp(t, stops, keep)


def radial(cx, cy, r, stops):
    t = np.hypot(X - cx, Y - cy) / r
    return _ramp(t, stops)


def _ramp(t, stops, keep=False):
    pos = [s[0] for s in stops]
    cols = np.stack([hexc(s[1], keep) for s in stops])
    img = np.empty((H, W, 3), np.float32)
    for c in range(3):
        img[..., c] = np.interp(t, pos, cols[:, c])
    return img


def glow(img, cx, cy, r, col, a):
    """Soft round glow; cx, cy in reference units, r in reference units."""
    cx, cy, r = fx(cx), fy(cy), r * U
    screen(img, hexc(col), a * np.exp(-2.5 * ((X - cx) ** 2 + (Y - cy) ** 2) / (r * r)))


def box(cx, cy, ext):
    """Clipped bounding box around a point; returns slices and local grids."""
    x0, x1 = max(0, int(cx - ext)), min(W, int(cx + ext) + 1)
    y0, y1 = max(0, int(cy - ext)), min(H, int(cy + ext) + 1)
    if x0 >= x1 or y0 >= y1:
        return None
    return (slice(y0, y1), slice(x0, x1)), X[y0:y1, x0:x1], Y[y0:y1, x0:x1]


def _box1(a, r, axis):
    pad = [(0, 0)] * a.ndim
    pad[axis] = (r + 1, r)
    c = np.cumsum(np.pad(a, pad, mode='edge'), axis=axis, dtype=np.float64)
    n = a.shape[axis]
    hi = np.take(c, np.arange(2 * r + 1, 2 * r + 1 + n), axis=axis)
    lo = np.take(c, np.arange(0, n), axis=axis)
    return ((hi - lo) / (2 * r + 1)).astype(np.float32)


def blur(a, sigma):
    """Gaussian-like blur: downsample by a common divisor of the sides,
    three box passes, upsample."""
    g = math.gcd(a.shape[0], a.shape[1])
    f = max(d for d in range(1, g + 1) if g % d == 0 and d <= max(1, sigma / 3))
    h, w = a.shape[0] // f, a.shape[1] // f
    s = a.reshape(h, f, w, f, *a.shape[2:]).mean(axis=(1, 3))
    sg = sigma / f
    r = max(1, int(round((math.sqrt(4 * sg * sg + 1) - 1) / 2)))
    for _ in range(3):
        s = _box1(_box1(s, r, 0), r, 1)
    if f == 1:
        return s
    if s.ndim == 2:
        return np.asarray(Image.fromarray(s).resize((a.shape[1], a.shape[0]), Image.BILINEAR))
    return np.stack([np.asarray(Image.fromarray(np.ascontiguousarray(s[..., c]))
                                .resize((a.shape[1], a.shape[0]), Image.BILINEAR))
                     for c in range(s.shape[2])], axis=-1)


def noise_table(rng, n, step):
    """Smooth 1D value noise, n samples, one random knot every `step`."""
    k = int(n // step) + 3
    v = rng.random(k).astype(np.float32)
    xs = np.arange(n, dtype=np.float32) / step
    i = xs.astype(int)
    t = xs - i
    t = t * t * (3 - 2 * t)
    return v[i] * (1 - t) + v[i + 1] * t


# ---------------------------------------------------------------- shapes
# Shapes take pixel positions and sizes.

def band(dst, d, th, col, alpha=0.5, edge=0.8, glow_a=0.0, glow_px=40.0,
         fall=1.5, env=None):
    """A glossy band. d: signed distance (px) from its centre line, negative
    towards the lit edge; th: half thickness (px). Bright crisp line on the
    lit edge, body fading towards the far edge, optional soft halo."""
    u = d / th
    au = np.abs(u)
    aa = 1.2 / th
    inside = sstep(1 + aa, 1 - aa, au)
    t = np.clip((u + 1) * 0.5, 0, 1)
    a = inside * (1 - t) ** fall * alpha
    a = a + edge * np.exp(-((d + th) / 1.4) ** 2)
    if glow_a:
        a = a + glow_a * np.exp(-(np.maximum(np.abs(d) - th, 0) / glow_px) ** 2)
    if env is not None:
        a = a * env
    screen(dst, col, a)


def ribbon(img, yc, th, col, env=None, **kw):
    """Band along y = yc(x) across the frame (yc, th: px arrays of length W)."""
    th = np.broadcast_to(np.asarray(th, np.float32), yc.shape)
    slope = np.gradient(yc)
    norm = 1 / np.sqrt(1 + slope * slope)
    pad = 3 * kw.get('glow_px', 40) + 8
    y0 = int(max(0, (yc - th / norm).min() - pad))
    y1 = int(min(H, (yc + th / norm).max() + pad))
    if y1 <= y0:
        return
    d = (Y[y0:y1] - yc[None, :]) * norm[None, :]
    if env is not None:
        env = np.asarray(env, np.float32)
        env = env[None, :] if env.ndim == 1 else env[y0:y1]
    if isinstance(col, np.ndarray) and col.ndim == 2:
        col = col[None, :, :]
    band(img[y0:y1], d, th[None, :], col, env=env, **kw)


def disc(img, cx, cy, r, col, a, soft=0.2, rim=0.35):
    """Out-of-focus light: soft disc, a little brighter towards its rim."""
    b = box(cx, cy, r + 3)
    if b is None:
        return
    sl, xx, yy = b
    d = np.hypot(xx - cx, yy - cy) / r
    m = sstep(1, 1 - max(soft, 1.5 / r), d) * (1 - rim + rim * d ** 4) * a
    screen(img[sl], col, m)


def bubble(img, cx, cy, r, tint, a=1.0):
    """Glass sphere: faint body, Fresnel rim, specular spot, lower crescent."""
    b = box(cx, cy, r + 4)
    if b is None:
        return
    sl, xx, yy = b
    sub = img[sl]
    dx, dy = (xx - cx) / r, (yy - cy) / r
    d = np.hypot(dx, dy)
    inside = sstep(1 + 1.2 / r, 1 - 1.2 / r, d)
    screen(sub, tint, inside * (0.04 + 0.42 * d ** 4) * a)
    screen(sub, tint, np.exp(-((d - 1) * r / 1.3) ** 2) * 0.4 * a)
    hx, hy = dx + 0.36, dy + 0.44
    c, s = math.cos(0.7), math.sin(0.7)
    q = ((hx * c + hy * s) / 0.30) ** 2 + ((-hx * s + hy * c) / 0.15) ** 2
    screen(sub, WHITE, sstep(1, 0.2, q) * 0.7 * a)
    cres = inside * sstep(0.70, 0.96, d) * np.clip(dx * 0.6 + dy * 0.8, 0, 1) ** 1.5
    screen(sub, tint, cres * 0.45 * a)


def glint(img, cx, cy, size, col, a=1.0):
    """Small four-point star of light."""
    b = box(cx, cy, size)
    if b is None:
        return
    sl, xx, yy = b
    dx, dy = np.abs(xx - cx), np.abs(yy - cy)
    core = np.exp(-(dx * dx + dy * dy) / (2 * (size * 0.07) ** 2))
    rays = (np.exp(-(dy / 1.1) ** 2) * np.exp(-dx / (size * 0.28)) +
            np.exp(-(dx / 1.1) ** 2) * np.exp(-dy / (size * 0.28)))
    halo = np.exp(-(dx * dx + dy * dy) / (2 * (size * 0.25) ** 2)) * 0.25
    screen(img[sl], col, (core + rays * 0.8 + halo) * a)


def star(img, cx, cy, sigma, col, a):
    b = box(cx, cy, 4 * sigma + 1)
    if b is None:
        return
    sl, xx, yy = b
    screen(img[sl], col, a * np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * sigma * sigma)))


def sd_round_box(px, py, hw, hh, r):
    qx = np.abs(px) - hw + r
    qy = np.abs(py) - hh + r
    return (np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) +
            np.minimum(np.maximum(qx, qy), 0) - r)


def glass_tile(img, cx, cy, hw, hh, ang, tint, alpha, shadow=0.3):
    """Translucent rounded square with a curved gloss cap and a bright rim."""
    b = box(cx, cy, math.hypot(hw, hh) + 70 * U)
    if b is None:
        return
    sl, xx, yy = b
    sub = img[sl]
    rad = 0.26 * min(hw, hh)
    c, s = math.cos(ang), math.sin(ang)

    def local(ox, oy):
        px = (xx - cx - ox) * c + (yy - cy - oy) * s
        py = -(xx - cx - ox) * s + (yy - cy - oy) * c
        return px, py

    px, py = local(0, 26 * U)
    over(sub, BLACK, shadow * sstep(45 * U, -25 * U, sd_round_box(px, py, hw, hh, rad)))
    px, py = local(0, 0)
    sd = sd_round_box(px, py, hw, hh, rad)
    inside = sstep(1, -1, sd)
    over(sub, tint, inside * alpha)
    v = py / hh
    hz = 0.02 - 0.32 * (px / hw) ** 2
    gl = inside * sstep(hz + 0.03, hz - 0.03, v) * (0.08 + 0.20 * sstep(hz, -1, v))
    screen(sub, WHITE, gl)
    rim = np.exp(-(sd / 1.3) ** 2) * 0.55 + np.exp(-np.maximum(-sd, 0) / (9 * U)) * inside * 0.14
    rim = rim * (0.45 + 0.55 * sstep(1, -1, v))
    screen(sub, mix(WHITE, tint, 0.35), rim)


def petal(img, cx, cy, ang, a, b, col, alpha):
    """Translucent petal from (cx, cy) outwards along ang, length 2a."""
    pcx, pcy = cx + math.cos(ang) * a * 0.95, cy + math.sin(ang) * a * 0.95
    bx = box(pcx, pcy, a + 8)
    if bx is None:
        return
    sl, xx, yy = bx
    c, s = math.cos(ang), math.sin(ang)
    u = ((xx - pcx) * c + (yy - pcy) * s) / a
    v = -(xx - pcx) * s + (yy - pcy) * c
    beff = b * (0.35 + 0.65 * np.clip((u + 1) / 2, 0, 1) ** 0.6)
    q = np.sqrt(u * u + (v / beff) ** 2)
    inside = sstep(1 + 1.5 / b, 1 - 1.5 / b, q)
    tip = np.clip((u + 1) / 2, 0, 1)
    m = inside * (0.10 + 0.32 * tip ** 1.6) * alpha
    m = m + np.exp(-((q - 1) * b / 2.2) ** 2) * 0.30 * alpha * (0.3 + 0.7 * tip)
    m = m + np.exp(-(v / 1.6) ** 2) * inside * 0.10 * alpha
    screen(img[sl], col, m)


# ---------------------------------------------------------------- finishing

def finish(img, rng, dark):
    """Calm the status bar, camera and clock area; vignette; grain; 8 bit."""
    yz = Y[:, :1]
    z0, z1 = FR['zone']
    zone = sstep(fy(z1), fy(z0), yz)
    soft = blur(img, 24 * U)
    img = img + (soft - img) * (FR['soften'] * zone)[..., None]
    lum = img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    cap = 0.42 if dark else 0.58
    over_ = np.maximum(lum - cap, 0)
    k = np.where(lum > cap, (cap + over_ * 0.35) / np.maximum(lum, 1e-4), 1.0)
    img = img * (1 + (k - 1) * zone)[..., None]
    calm = sstep(FR['top'], 0, yz) * 0.45
    for cx, cy, rx, ry in FR['spots']:
        calm = np.maximum(calm, np.exp(-(((X - cx) / rx) ** 2 + ((Y - cy) / ry) ** 2) / 2) * 0.4)
    img = img * (1 - calm)[..., None]
    rr = np.hypot((X - W / 2) / (W / 2), (Y - H / 2) / (H / 2))
    img = img * (1 - 0.24 * sstep(0.55, 1.45, rr))[..., None]
    lum = img @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    g = rng.normal(0, 1, (H, W)).astype(np.float32) * (0.0025 + 0.006 * np.sqrt(np.clip(lum, 0, 1)))
    img = img + g[..., None]
    img = np.clip(img, 0, 1) * 255
    img += (rng.random((H, W, 1), dtype=np.float32) - rng.random((H, W, 1), dtype=np.float32))
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


# ---------------------------------------------------------------- designs
# Positions are in reference units (fx/fy map them to pixels), sizes are
# multiplied by U. pick(portrait, landscape) chooses the layout.

def tidewater(dark, rng):
    if dark:
        img = gradient([(0, '#000000'), (0.45, '#010612'), (0.8, '#041a3d'), (1, '#05214a')], 95)
        gc, gr = '#0b4fb8', 950
        cols = ['#3fb8ff', '#1f7bff', '#47e0ff', '#7ad7ff']
        k = 0.8
    else:
        img = gradient([(0, '#020d2e'), (0.35, '#06357a'), (0.7, '#0f6fc4'), (1, '#0a4e9c')], 100)
        gc, gr = '#38c8ff', 1000
        cols = ['#c8f6ff', '#7fdcff', '#5ab0ff', '#8ffff0']
        k = 1.0
    glow(img, *pick((820, 1700), (1350, 760)), gr, gc, 0.45)
    if LAND:
        sheet = (1150, -0.28, 40, 400, 300)
        specs = [(1000, -0.30, 60, 2400, 0.4, 150, 0, 0.42),
                 (930, -0.24, 80, 2000, 1.7, 90, 1, 0.55),
                 (1100, -0.36, 50, 2600, 2.9, 60, 2, 0.6),
                 (860, -0.16, 90, 1800, 4.0, 40, 3, 0.7)]
        taper, bokeh = (270, 2500), (520, 560)
        glints = [(450, 0, 60), (1100, 1, 45), (1580, 3, 70), (770, 2, 38)]
    else:
        sheet = (2150, -0.5, 60, 260, 380)
        specs = [(2060, -0.55, 90, 1500, 0.4, 150, 0, 0.42),
                 (1900, -0.42, 120, 1300, 1.7, 90, 1, 0.55),
                 (2260, -0.62, 70, 1700, 2.9, 60, 2, 0.6),
                 (1760, -0.30, 140, 1200, 4.0, 40, 3, 0.7)]
        taper, bokeh = (150, 1400), (1250, 1100)
        glints = [(250, 0, 60), (610, 1, 45), (880, 3, 70), (430, 2, 38)]
    y0, sl, amp, per, th = sheet
    yc = fy(y0 + sl * XRS + amp * np.sin(XRS / per + 1))
    ribbon(img, yc, th * U, hexc(cols[1]), alpha=0.10 * k, edge=0.0, fall=1.0)
    edges = []
    for y0, sl, amp, lam, ph, t0, ci, al in specs:
        yc = fy(y0 + sl * XRS + amp * np.sin(2 * math.pi * XRS / lam + ph))
        th = U * t0 * (0.35 + 0.65 * np.sin(math.pi * (XRS + taper[0]) / taper[1]))
        ribbon(img, yc, th, hexc(cols[ci]), alpha=al * k, edge=0.75 * k, glow_a=0.12 * k, glow_px=50 * U)
        edges.append(yc - th)
    for _ in range(46):
        x = rng.uniform(0, RW)
        y = bokeh[0] + bokeh[1] * rng.random() ** 0.7
        r = 6 + 54 * rng.random() ** 3
        disc(img, fx(x), fy(y), r * U, hexc(cols[rng.integers(0, 4)]), (0.05 + 0.2 * rng.random()) * k)
    for x, i, s in glints:
        xp = int(round(fx(x)))
        glint(img, xp, edges[i][xp], s * U, hexc('#e8fbff'), 0.8 * k)
    return img


def citrus(dark, rng):
    rc, rr = pick(((980, 2350), 2500), ((1800, 1050), 2300))
    if dark:
        img = radial(fx(rc[0]), fy(rc[1]), rr * U,
                     [(0, '#4a1a00'), (0.3, '#2a0c00'), (0.6, '#110400'), (1, '#000000')])
        cols = ['#ff9a2e', '#ffb84d', '#ff7a1a', '#ffd27a']
        k = 0.85
    else:
        img = radial(fx(rc[0]), fy(rc[1]), rr * U,
                     [(0, '#ffb321'), (0.3, '#ff7a12'), (0.6, '#cf3810'), (0.85, '#6a1210'), (1, '#2a0508')])
        cols = ['#fff1b8', '#ffd45c', '#ffe3a3', '#fff6dc']
        k = 1.0
    cx, cy = pick((-700, 2900), (200, 2800))
    rho = np.hypot(XR - cx, YR - cy)
    ey = pick((820, 1250), (380, 520))
    env = sstep(ey[0], ey[1], YR) * sstep(RH + 50 / SY, RH - 250 / SY, YR)
    arcs = pick([(1600, 150, 1, 0.38, 0.6), (1700, 40, 0, 0.6, 0.9),
                 (1840, 95, 2, 0.45, 0.7), (1990, 28, 3, 0.55, 0.8)],
                [(2080, 130, 1, 0.38, 0.6), (2180, 36, 0, 0.6, 0.9),
                 (2300, 85, 2, 0.45, 0.7), (2430, 26, 3, 0.55, 0.8)])
    for R, th, ci, al, ed in arcs:
        y0 = int(max(0, fy(cy - (R + th + 120))))
        band(img[y0:], (R - rho[y0:]) * U, th * U, hexc(cols[ci]), alpha=al * k, edge=ed * k,
             glow_a=0.10 * k, glow_px=60 * U, env=env[y0:])
    rlo, rhi = pick((1560, 2050), (2040, 2480))
    alo, ahi = pick((-1.25, -0.25), (-1.55, -0.95))
    ymin = pick(1050, 420)
    for _ in range(34):
        R = rng.uniform(rlo, rhi)
        ang = rng.uniform(alo, ahi)
        x, y = cx + R * math.cos(ang), cy + R * math.sin(ang)
        if y < ymin:
            continue
        disc(img, fx(x + rng.normal(0, 40)), fy(y + rng.normal(0, 40)), (5 + 45 * rng.random() ** 2.5) * U,
             hexc(cols[rng.integers(0, 4)]), (0.06 + 0.22 * rng.random()) * k)
    for R, ang, s in pick([(1700, -0.62, 70), (1990, -0.95, 50), (1840, -0.45, 40)],
                          [(2180, -1.25, 70), (2430, -1.38, 50), (2300, -1.1, 40)]):
        glint(img, fx(cx + (R + 40) * math.cos(ang)), fy(cy + (R + 40) * math.sin(ang)), s * U,
              hexc('#fff4d6'), 0.8 * k)
    for x, y, r, a in pick([(820, 2050, 120, 0.7), (960, 1820, 55, 0.6)],
                           [(1650, 880, 110, 0.7), (1780, 700, 50, 0.6)]):
        bubble(img, fx(x), fy(y), r * U, hexc(cols[0]), a * k)
    return img


def aurora(dark, rng):
    hz = int(round(fy(pick(1900, 870))))
    # the night sky, stars, ridge and lake keep their colours; the aurora
    # takes the palette's
    img = gradient([(0, '#000208'), (0.45, '#020a1e'), (0.75, '#06233f'), (0.8, '#0b3a52'), (1, '#0b3a52')],
                   90, keep=True)
    ys = pick((170, 1780), (90, 790))
    for _ in range(int(round(230 * W * H / (1080 * 2400)))):
        x, y = rng.uniform(0, RW), rng.uniform(*ys)
        b = rng.random() ** 3
        star(img, fx(x), fy(y), (0.6 + 0.9 * b) * U, hexc('#dfe9ff', True), 0.25 + 0.7 * b)
    emis = np.zeros_like(img)
    xt = np.arange(-400, W + 400, dtype=np.float32)
    layers = pick([(1300, 110, '#2bff9e', '#7a3cff', 520, 0.95, 4),
                   (1580, 60, '#20e0c0', '#ff4fd8', 340, 0.70, 5),
                   (1060, 120, '#3dff8a', '#4060ff', 600, 0.45, 6)],
                  [(560, 70, '#2bff9e', '#7a3cff', 330, 0.95, 4),
                   (690, 40, '#20e0c0', '#ff4fd8', 220, 0.70, 5),
                   (450, 80, '#3dff8a', '#4060ff', 380, 0.45, 6)])
    hues = [(0, 40), (-15, 70), (12, -40)]          # palette hue offsets, low/high
    for li, (base, amp, clo, chi, L, strength, step) in enumerate(layers):
        if PAL is None:
            clo, chi = hexc(clo), hexc(chi)
        else:
            clo, chi = pal_colour(hues[li][0], 0.74, 0.26), pal_colour(hues[li][1], 0.52, 0.26)
        ph = rng.uniform(0, 6.3, 4)
        yb = fy(base + amp * np.sin(XRS / 190 + ph[0]) + amp * 0.35 * np.sin(XRS / 75 + ph[1]))[None, :]
        xd = X + U * (22 * np.sin(Y / (310 * U) + ph[2]) + 9 * np.sin(Y / (130 * U) + ph[3]))
        fine = noise_table(rng, xt.size, step * U) ** 3
        broad = noise_table(rng, xt.size, 90 * U)
        streak = np.interp(xd, xt, 0.35 + 0.65 * fine) * np.interp(xd, xt, 0.2 + 0.8 * broad)
        dy = (yb - Y) / SY
        prof = np.exp(-(np.minimum(dy, 0) / 45) ** 2) * np.exp(-np.maximum(dy, 0) / L)
        prof = prof * (1 + 0.8 * np.exp(-np.abs(dy) / 40))
        t = np.clip(dy / L, 0, 1)[..., None] ** 0.8
        col = mix(clo, chi, t)
        emis += col * (streak * prof * strength)[..., None]
    emis *= (Y < hz)[..., None]
    img = 1 - (1 - img) * np.exp(-emis * 1.4)
    ridge = hz - U * (30 + 70 * noise_table(rng, W, 140 * U) + 25 * noise_table(rng, W, 37 * U))
    over(img, hexc('#010309', True), sstep(-1.5, 1.5, Y - ridge[None, :]) * (Y < hz))
    rows = np.clip(2 * hz - np.arange(hz, H), 0, hz - 1)
    refl = img[rows]
    refl = blur(np.concatenate([refl, np.zeros((H - refl.shape[0], W, 3), np.float32)]), 6 * U)[:H - hz]
    yy = Y[hz:]
    ripple = 0.78 + 0.22 * np.sin(yy * 0.42 / U + 6 * np.sin(X[hz:] / (160 * U)))
    fade = 0.55 * np.exp(-(yy - hz) / (700 * U))
    img[hz:] = hexc('#01040a', True) + refl * (fade * ripple)[..., None]
    over(img[hz - 2:hz + 2], hexc('#0d3348', True), np.full((4, W), 0.3, np.float32))
    return img


def grape_glass(dark, rng):
    g1, g2 = pick(((250, 2000), (900, 1350)), ((1500, 900), (600, 620)))
    if dark:
        img = gradient([(0, '#000000'), (0.5, '#0d0216'), (1, '#2a0738')], 80)
        glow(img, *g1, 900, '#6a1070', 0.35)
        glow(img, *g2, 700, '#2c2480', 0.25)
        k, sh = 0.85, 0.45
    else:
        img = gradient([(0, '#12031f'), (0.35, '#3b0a5e'), (0.7, '#7a1a96'), (1, '#b8337f')], 70)
        glow(img, *g1, 900, '#ff5fc8', 0.35)
        glow(img, *g2, 700, '#6a5cff', 0.25)
        k, sh = 1.0, 0.3
    tints = ['#d9a6ff', '#ff8ad8', '#9fa8ff', '#ffb3e6', '#b98bff']
    xr, yr, hs0, hs1 = pick(((80, 1000), (1180, 2280), 110, 200), ((620, 1860), (420, 1000), 90, 160))
    tiles = []
    for i in range(11):
        hs = hs0 + hs1 * rng.random() ** 1.3
        tiles.append((rng.uniform(*xr), rng.uniform(*yr), hs,
                      math.radians(rng.uniform(-24, 24)), tints[i % 5], rng.uniform(0.16, 0.28)))
    for cx, cy, hs, ang, tint, al in sorted(tiles, key=lambda t: -t[2]):
        glass_tile(img, fx(cx), fy(cy), hs * U, hs * U, ang, hexc(tint), al * k, shadow=sh)
    by = pick((1100, 2350), (380, 1060))
    for _ in range(40):
        disc(img, fx(rng.uniform(0, RW)), fy(rng.uniform(*by)), (4 + 26 * rng.random() ** 3) * U,
             hexc(tints[rng.integers(0, 5)]), (0.08 + 0.25 * rng.random()) * k)
    return img


def lime_bubbles(dark, rng):
    if dark:
        img = gradient([(0, '#000000'), (0.5, '#010d05'), (1, '#06331a')], 90)
        glow(img, *pick((540, 2300), (1200, 1060)), 900, '#1fae4a', 0.25)
        tint, beam, k = hexc('#8dff9a'), hexc('#7dff9a'), 0.85
    else:
        img = gradient([(0, '#021a0b'), (0.35, '#06461c'), (0.7, '#1f8a2c'), (1, '#5fb82a')], 90)
        glow(img, *pick((540, 2300), (1200, 1060)), 900, '#c8ff6a', 0.3)
        tint, beam, k = hexc('#e9ffc4'), hexc('#e8ffb0'), 1.0
    slope, beams = pick((1.6, [(560, 90), (380, 50), (760, 140)]),
                        (0.75, [(-420, 90), (-560, 50), (-280, 140)]))
    for y0, th in beams:
        ribbon(img, fy(y0 + slope * XRS), th * U, beam, alpha=0.07 * k, edge=0.0, fall=0.6)
    big, med, small = pick((((60, 1020), (1550, 2250), (110, 200)),
                            ((30, 1050), (1050, 2250), (40, 100)),
                            ((20, 1060), (760, 2300))),
                           (((1000, 1860), (560, 960), (100, 180)),
                            ((80, 1880), (380, 1000), (35, 90)),
                            ((20, 1900), (240, 1060))))
    bubbles = []
    for _ in range(6):
        bubbles.append((rng.uniform(*big[0]), rng.uniform(*big[1]), rng.uniform(*big[2])))
    for _ in range(14):
        bubbles.append((rng.uniform(*med[0]), rng.uniform(*med[1]), rng.uniform(*med[2])))
    ylo, yhi = small[1]
    for _ in range(34):
        y = rng.uniform(ylo, yhi)
        bubbles.append((rng.uniform(*small[0]), y,
                        (8 + 28 * rng.random()) * (0.45 + 0.55 * (y - ylo) / (yhi - ylo))))
    for x, y, r in sorted(bubbles, key=lambda b: -b[2]):
        bubble(img, fx(x), fy(y), r * U, tint, k * (0.75 + 0.25 * rng.random()))
    return img


def hsv(h, s, v):
    return colorsys.hsv_to_rgb(h, s, v)


def spectrum(dark, rng):
    gp = pick((540, 1750), (960, 740))
    if dark:
        img = gradient([(0, '#000000'), (0.6, '#02020a'), (1, '#07061c')], 90)
        glow(img, *gp, 700, '#2a1a6e', 0.3)
    else:
        img = gradient([(0, '#03031a'), (0.5, '#0c1050'), (1, '#1a2884')], 90)
        glow(img, *gp, 750, '#5a3cff', 0.3)
    yc0, yca, ycl, wa, wl, dyb = pick((1700, 260, 1400, 230, 900, -330), (720, 170, 2400, 160, 1500, -230))
    phi = 2 * math.pi * XRS / wl + 0.7
    ycr = yc0 + yca * np.sin(2 * math.pi * XRS / ycl + 2.2)
    w = wa * np.cos(phi)
    depth = np.sin(phi)
    fade = sstep(-60, 120, XRS) * sstep(RW + 60, RW - 120, XRS)
    n = 36
    for bundle, (scale, dy, al) in enumerate([(0.55, dyb, 0.35), (1.0, 0, 1.0)]):
        for i in range(n):
            o = -1 + 2 * i / (n - 1)
            y = fy(ycr + dy + o * w * scale + 6 * np.sin(XRS / 150 + i))
            hue = (0.50 + 0.58 * i / (n - 1)) % 1.0
            col = rgbc(hsv(hue, 0.75, 1.0))
            front = 0.45 + 0.55 * np.clip(0.5 + 0.5 * o * depth, 0, 1)
            slope = np.gradient(y)
            norm = 1 / np.sqrt(1 + slope * slope)
            y0, y1 = int(max(0, y.min() - 40 * U)), int(min(H, y.max() + 40 * U))
            d = (Y[y0:y1] - y[None, :]) * norm[None, :]
            a = (np.exp(-(d / (1.3 * U)) ** 2) * 0.85 + np.exp(-(d / (7 * U)) ** 2) * 0.18) * (front * al)[None, :]
            a *= fade[None, :] if bundle == 0 else 1
            screen(img[y0:y1], col, a)
    for x in pick((300, 760), (540, 1360)):
        xp = int(round(fx(x)))
        glint(img, xp, fy(ycr[xp] - abs(w[xp])) - 6 * U, 60 * U, hexc('#ffffff'), 0.7)
    by = pick((1250, 2300), (450, 1060))
    for _ in range(30):
        disc(img, fx(rng.uniform(0, RW)), fy(rng.uniform(*by)), (3 + 20 * rng.random() ** 3) * U,
             rgbc(hsv(rng.uniform(0.5, 1.05) % 1, 0.6, 1)), 0.1 + 0.2 * rng.random())
    return img


def still_water(dark, rng):
    cxr, cyr = pick((540, 1769), (1250, 700))      # portrait: fingerprint sensor
    cx, cy = fx(cxr), fy(cyr)
    if dark:
        img = radial(cx, cy, 1900 * U, [(0, '#0a4a6e'), (0.3, '#04243c'), (0.75, '#00050c'), (1, '#000000')])
        crest, k = hexc('#6fe0ff'), 0.95
    else:
        img = radial(cx, cy, 1900 * U, [(0, '#5fd6f5'), (0.25, '#1a9fd6'), (0.55, '#0a5a9c'),
                                        (0.85, '#04224d'), (1, '#020f26')])
        crest, k = hexc('#d8f8ff'), 1.0
    sq, n = pick((2.0, 10), (2.4, 9))
    if not LAND:        # keep the rings below the clock area on shorter screens
        while n > 6 and 90 * 1.38 ** (n - 1) * U / sq > cy - fy(900):
            n -= 1
    rmax = 90 * 1.38 ** (n - 1) * U
    y0 = int(max(0, cy - (rmax + 15 * (5 + 0.03 * rmax)) / sq))
    xx, yy = X[y0:], Y[y0:]
    rho = np.hypot(xx - cx, (yy - cy) * sq)
    light = 0.5 + 0.5 * np.clip(-(yy - cy) * sq / np.maximum(rho, 1), -1, 1)
    calm = sstep(FR['top'], FR['top'] * 2.5, yy)
    sub = img[y0:]
    for i in range(n):
        r = 90 * 1.38 ** i * U
        wd = 5 * U + 0.03 * r
        amp = 0.6 * 0.88 ** i * k
        cr = np.exp(-((rho - r) / wd) ** 2) * (0.35 + 0.65 * light) * calm
        tr = np.exp(-((rho - r + 2.4 * wd) / (1.6 * wd)) ** 2) * calm
        over(sub, BLACK, tr * 0.22 * amp)
        screen(sub, crest, cr * amp)
        screen(sub, crest, np.exp(-((rho - r) / (wd * 5)) ** 2) * 0.06 * amp * calm)
    bubble(img, cx, cy, 46 * U, crest, 0.9 * k)
    by = pick((1050, 1650), (200, 560))
    for _ in range(26):
        disc(img, fx(rng.uniform(0, RW)), fy(rng.uniform(*by)), (4 + 30 * rng.random() ** 3) * U,
             crest, (0.05 + 0.15 * rng.random()) * k)
    return img


def horizon(dark, rng):
    cx, cy, R = pick((540, 3550, 1900), (960, 3400, 2700))
    t = pick((0.35, 0.55, 0.7), (0.3, 0.5, 0.65))
    if dark:
        img = gradient([(0, '#000000'), (0.4 * t[0] / 0.35, '#05010f'), (t[1] + 0.07, '#1d0630'),
                        (t[2] + 0.02, '#4a0d3a'), (1, '#4a0d3a')], 90)
        k = 0.8
        ys = pick((180, 1500), (100, 620))
        for _ in range(int(round(120 * W * H / (1080 * 2400)))):
            b = rng.random() ** 3
            star(img, fx(rng.uniform(0, RW)), fy(rng.uniform(*ys)), (0.6 + 0.8 * b) * U,
                 hexc('#ffe9f4'), 0.2 + 0.6 * b)
    else:
        img = gradient([(0, '#0c0626'), (t[0], '#2a0b55'), (t[1], '#6a1773'), (t[2], '#c23a6e'),
                        (1, '#c23a6e')], 90)
        k = 1.0
    rho = np.hypot(XR - cx, YR - cy)
    e = rho - R
    out = e > 0
    atm = (np.exp(-np.maximum(e, 0) / 55) * 0.85 + np.exp(-np.maximum(e, 0) / 380) * 0.35) * out * k
    acol = mix(hexc('#ffb15c'), hexc('#ff3d8b'), sstep(0, 260, e)[..., None])
    screen(img, acol, atm)
    for y0, sl, amp, lam, ph, th, c in pick(
            [(1330, -0.18, 50, 1200, 0.5, 26, '#ff9ad5'), (1180, 0.12, 70, 1500, 2.0, 14, '#ffd0a0')],
            [(560, -0.10, 40, 2000, 0.5, 24, '#ff9ad5'), (470, 0.08, 50, 2600, 2.0, 13, '#ffd0a0')]):
        yc = fy(y0 + sl * XRS + amp * np.sin(2 * math.pi * XRS / lam + ph))
        ribbon(img, yc, th * U, hexc(c), alpha=0.25 * k, edge=0.35 * k, glow_a=0.05, glow_px=60 * U)
    # the sun rises behind the limb: drawn first, then covered by the planet
    sxr = pick(820, 1450)
    sx, sy = fx(sxr), fy(cy - math.sqrt(R * R - (sxr - cx) ** 2) + 4)
    glow(img, sxr, sy / SY, 260, '#ffd9a0', 0.55 * k)
    glint(img, sx, sy, 150 * U, hexc('#fff2dc'), 1.0 * k)
    b = box(sx, sy, 520 * U)
    if b:
        sl, xx, yy = b
        screen(img[sl], hexc('#ffc8a0'),
               np.exp(-((yy - sy) / (2.2 * U)) ** 2) * np.exp(-np.abs(xx - sx) / (260 * U)) * 0.5 * k)
    inside = sstep(1.2, -1.2, e)
    body = mix(hexc('#1a0b2e'), hexc('#05020c'), sstep(0, 700, -e)[..., None])
    over(img, body, inside)
    en = np.minimum(e, 0)
    limb = (np.exp(en / 16) * 0.85 + np.exp(en / 140) * 0.22) * (e <= 0) * k
    limb = limb * (1 + 1.2 * np.exp(-((X - sx) / (160 * U)) ** 2))
    screen(img, mix(hexc('#ffd29a'), hexc('#ff7a4a'), sstep(0, 60, -e)[..., None]), limb)
    tx, ty = pick((540, 1300), (900, 380))
    syr = sy / SY
    for t_, r, a, c in [(0.55, 34, 0.10, '#ff9ad5'), (1.05, 70, 0.07, '#ffb36b'),
                        (1.5, 22, 0.14, '#c9a0ff'), (1.9, 95, 0.05, '#ff7ab8')]:
        disc(img, fx(sxr + t_ * (tx - sxr)), fy(syr + t_ * (ty - syr)), r * U, hexc(c), a * k, soft=0.12, rim=0.5)
    return img


def chrome_dunes(dark, rng):
    gp = pick((700, 1150), (1300, 420))
    if dark:
        img = gradient([(0, '#000000'), (0.4, '#01050c'), (0.55, '#06142a'), (1, '#06142a')], 90)
        glow(img, *gp, 700, '#0d3a78', 0.3)
        hi = hexc('#7fc4ff')
        mids = ['#262f3c', '#1f2631', '#2c3746', '#1b212a', '#29323f', '#20272f', '#2f3a48']
        dk, k = 0.25, 0.8
    else:
        img = gradient([(0, '#020814'), (0.4, '#0b2347'), (0.55, '#1d4d86'), (1, '#1d4d86')], 90)
        glow(img, *gp, 700, '#5aa0ff', 0.3)
        hi = hexc('#e6f2ff')
        mids = ['#6d9ccf', '#4f86c4', '#8fb3d9', '#3f74b3', '#7aa6d6', '#5a8cc7', '#97bbdd']
        dk, k = 0.32, 0.92
    b0, bstep, amps, lams, gx = pick((1180, 190, (45, 110), (700, 1400), (150, 930)),
                                     (430, 92, (30, 70), (1000, 1900), (150, 1770)))
    for i in range(7):
        base = b0 + i * bstep
        amp = rng.uniform(*amps)
        lam = rng.uniform(*lams)
        ph, ph2 = rng.uniform(0, 6.3, 2)
        yk = fy(base + amp * np.sin(2 * math.pi * XRS / lam + ph)
                + 0.45 * amp * np.sin(2 * math.pi * XRS / (lam * 0.47) + ph2))
        slope = np.gradient(yk)
        norm = 1 / np.sqrt(1 + slope * slope)
        y0 = int(max(0, yk.min() - 160 * U))
        sub = img[y0:]
        e = (Y[y0:] - yk[None, :]) * norm[None, :] / U
        over(sub, BLACK, 0.35 * np.exp(np.minimum(e, 0) / 35) * (e < 0))
        mid = hexc(mids[i])
        col = mix(hi * k, mid, sstep(0, 26, e)[..., None])
        col = mix(col, mid * dk, sstep(26, 430, e)[..., None])
        col = col + (hi * 0.16 * k) * np.exp(-((e - 80) / 26) ** 2)[..., None]
        over(sub, col, sstep(-1 / U, 1 / U, e))
        x = int(rng.uniform(*gx))
        if i in (1, 3, 5):
            xp = int(round(fx(x)))
            glint(img, xp, yk[xp], 55 * U, hi, 0.8 * k)
    return img


def bloom(dark, rng):
    cxr, cyr = pick((700, 1620), (1330, 600))
    cx, cy = fx(cxr), fy(cyr)
    if dark:
        img = gradient([(0, '#000000'), (0.6, '#0a0109'), (1, '#1c0418')], 90)
        glow(img, cxr, cyr, 650, '#5a1040', 0.4)
        k = 0.85
    else:
        img = gradient([(0, '#1a0216'), (0.4, '#4a0a3a'), (0.75, '#8c1f5c'), (1, '#5a0f3f')], 90)
        glow(img, cxr, cyr, 700, '#ff7ab0', 0.35)
        k = 1.0
    cols = ['#ff7ac8', '#ff9f6b', '#c77dff', '#ff5fa2', '#ffc07a', '#a98bff']
    ps = pick(min(1.0, SY / SX) ** 0.5, 0.8) * U
    n = 11
    for ring, (alen, wid, al) in enumerate([(320, 120, 0.75), (210, 85, 0.95)]):
        off = rng.uniform(0, 6.3)
        for i in range(n if ring == 0 else 8):
            ang = off + 2 * math.pi * i / (n if ring == 0 else 8) + rng.normal(0, 0.08)
            petal(img, cx, cy, ang, alen * ps * rng.uniform(0.85, 1.1), wid * ps * rng.uniform(0.85, 1.15),
                  hexc(cols[(i + ring * 3) % len(cols)]), al * k)
    glow(img, cxr, cyr, 160 * pick(1.0, 0.8), '#ffe0b8', 0.6 * k)
    glint(img, cx, cy, 90 * ps, hexc('#fff0e0'), 0.8 * k)
    d0, d1, drop = pick((120, 800, 400), (100, 700, 200))
    for _ in range(46):
        t = rng.random()
        ang = rng.uniform(-2.6, -0.2)
        dist = d0 + d1 * t
        x, y = cxr + math.cos(ang) * dist + rng.normal(0, 60), cyr + math.sin(ang) * dist * 0.8 + drop * t * t
        disc(img, fx(x), fy(y), (3 + 18 * rng.random() ** 3) * U, hexc(cols[rng.integers(0, 6)]),
             (0.10 + 0.3 * rng.random()) * k)
    return img


ALL = COLOURS + ['graphite']
NO_GREY = COLOURS
# name: (function, variants, seed, native palette, key colour, hue spread,
#        palettes, description)
DESIGNS = {
    'tidewater': (tidewater, ('vivid', 'dark'), 11, 'blue', '#0f6fc4', 1.0, ALL,
                  'Glossy light ribbons sweeping up from the lower left, with bokeh and glints.'),
    'citrus-arc': (citrus, ('vivid', 'dark'), 23, 'orange', '#ff7a12', 1.0, ALL,
                   'A warm glow with wide curved swooshes of light, glass orbs and sparks.'),
    'aurora-lake': (aurora, ('dark',), 37, 'green', '#2bff9e', 0.35, NO_GREY,
                    'Aurora curtains over a starry night sky, reflected in a still lake (dark only).'),
    'grape-glass': (grape_glass, ('vivid', 'dark'), 41, 'purple', '#7a1a96', 0.6, ALL,
                    'Overlapping translucent glass squares with gloss caps and soft shadows.'),
    'lime-bubbles': (lime_bubbles, ('vivid', 'dark'), 53, 'green', '#1f8a2c', 1.0, ALL,
                     'Glass bubbles rising through soft light, smaller as they climb.'),
    'spectrum': (spectrum, ('vivid', 'dark'), 67, 'rainbow', '#9a40ff', 0.3, ['rainbow'] + ALL,
                 'A twisting bundle of thin glowing strands, like a ribbon turning in space.'),
    'still-water': (still_water, ('vivid', 'dark'), 71, 'blue', '#1a9fd6', 1.0, ALL,
                    'Ripples spreading from a glass drop (on the Pixel 6, on the fingerprint sensor).'),
    'horizon': (horizon, ('vivid', 'dark'), 83, 'purple', '#6a1773', 0.6, ALL,
                'The glowing limb of a planet at dawn, the sun behind it, lens flare and sky swooshes.'),
    'chrome-dunes': (chrome_dunes, ('vivid', 'dark'), 97, 'blue', '#4f86c4', 1.0, ALL,
                     'Layered metallic waves with bright polished edges under a night sky.'),
    'bloom': (bloom, ('vivid', 'dark'), 101, 'pink', '#ff7ac8', 0.4, NO_GREY,
              'An abstract flower of translucent glowing petals with drifting light specks.'),
}


def filename(design, palette, variant):
    variants = DESIGNS[design][1]
    dark = '-dark' if variant == 'dark' and len(variants) > 1 else ''
    return f'{design}-{palette}{dark}.png'


def render(res, design, palette, variant):
    """Returns the finished 8-bit image."""
    global PAL
    if FR is not FRAMES[res]:
        set_frame(res)
    fn, variants, seed, native, key, spread = DESIGNS[design][:6]
    PAL = None if palette == native else make_pal(palette, key, spread)
    rng = np.random.default_rng([seed, 0 if variant == 'vivid' else 1])
    try:
        return finish(fn(variant == 'dark', rng), rng, variant == 'dark')
    finally:
        PAL = None


def optimise(path):
    if shutil.which('pngquant'):
        tmp = path + '.q.png'
        r = subprocess.run(['pngquant', '--quality=82-100', '--speed=1', '--strip',
                            '--force', '--output', tmp, path])
        if r.returncode == 0 and os.path.getsize(tmp) < os.path.getsize(path):
            os.replace(tmp, path)
        elif os.path.exists(tmp):
            os.remove(tmp)
    if shutil.which('optipng'):
        subprocess.run(['optipng', '-quiet', '-o1', '-strip', 'all', path])


def job(task):
    res, design, palette, variant, path, opt = task
    t0 = time.time()
    img = render(res, design, palette, variant)
    tmp = path + '.tmp.png'
    Image.fromarray(img, 'RGB').save(tmp, optimize=not opt)
    if opt:
        optimise(tmp)
    os.replace(tmp, path)
    return path, os.path.getsize(path), time.time() - t0


# ---------------------------------------------------------------- sheets

def _font(size):
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def sheet(cells, cols, rows, path, title):
    """cells: {(col, row): png path}; cols/rows: label lists."""
    any_png = next(iter(cells.values()))
    with Image.open(any_png) as im:
        w0, h0 = im.size
    th = 360 if h0 > w0 else 200
    tw = round(th * w0 / h0)
    gap, top, lab = 16, 44, 28
    sw = gap + len(cols) * (tw + gap) + 60
    sh = top + len(rows) * (th + gap) + lab
    out = Image.new('RGB', (sw, sh), (12, 12, 16))
    d = ImageDraw.Draw(out)
    d.text((gap, 12), title, fill=(220, 220, 230), font=_font(20))
    for (c, r), p in cells.items():
        with Image.open(p) as src:
            im = src.convert('RGB').resize((tw, th), Image.LANCZOS)
        out.paste(im, (60 + gap + c * (tw + gap), top + r * (th + gap)))
    for r, name in enumerate(rows):
        d.text((8, top + r * (th + gap) + th // 2), name, fill=(170, 170, 180), font=_font(14), anchor='lm')
    for c, name in enumerate(cols):
        d.text((60 + gap + c * (tw + gap) + tw // 2, sh - lab + 4), name, fill=(200, 200, 210),
               font=_font(15), anchor='ma')
    out.save(path, optimize=True)


def make_sheets(out, resolutions, designs):
    os.makedirs(os.path.join(out, 'contact-sheets'), exist_ok=True)
    made = []
    for res in resolutions:
        sd = os.path.join(out, 'contact-sheets', res)
        os.makedirs(sd, exist_ok=True)
        over_cells, over_cols = {}, []
        for name in designs:
            variants, native, pals = DESIGNS[name][1], DESIGNS[name][3], DESIGNS[name][6]
            cells = {}
            for c, pal in enumerate(pals):
                for v in variants:
                    p = os.path.join(out, res, filename(name, pal, v))
                    if os.path.exists(p):
                        cells[(c, 0 if v == 'vivid' else 1)] = p
            if cells:
                path = os.path.join(sd, f'{name}.png')
                sheet(cells, pals, ['vivid', 'dark'], path, f'{name} - {FRAMES[res]["desc"]}')
                made.append(path)
            for v in variants:
                p = os.path.join(out, res, filename(name, native, v))
                if os.path.exists(p):
                    over_cells[(len(over_cols), 0 if v == 'vivid' else 1)] = p
            over_cols.append(name)
        if over_cells:
            path = os.path.join(out, 'contact-sheets', f'{res}-overview.png')
            sheet(over_cells, over_cols, ['vivid', 'dark'], path,
                  f'All designs, native colours - {FRAMES[res]["desc"]}')
            made.append(path)
    return made


# ---------------------------------------------------------------- catalogue
# index.json describes every image in the output directory, so that an app can
# offer them for download without cloning the repository: the designs, their
# palettes and variants, and for each file its size and SHA-256. Small JPEG
# thumbnails (THUMB_RES only: the Pixelbian app "Fundos" shows the phone set)
# are listed with their own size and hash. Bump INDEX_SCHEMA on any change a
# reader of an older schema would get wrong.
INDEX_SCHEMA = 1
THUMB_RES = ['pixel6']
THUMB_H = 400
THUMB_Q = 85
RAINBOW_HUES = (27, 85, 145, 255, 305)


def display_name(design):
    return ' '.join(w.capitalize() for w in design.split('-'))


def _hexs(rgb):
    return '#' + ''.join(f'{round(float(v) * 255):02x}' for v in rgb)


def chip(palette):
    """Swatch colours of a palette (one, or several for a mixed palette), for pickers."""
    if palette == 'rainbow':
        return [_hexs(from_oklch(0.72, 0.17, h)) for h in RAINBOW_HUES]
    th, cf, _ = PALETTES[palette]
    return [_hexs(from_oklch(0.72, 0.17 * cf, th))]


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _ref(out, rel):
    p = os.path.join(out, rel)
    return {'path': rel, 'size': os.path.getsize(p), 'sha256': _sha256(p)}


def make_thumb(src, dst):
    with Image.open(src) as im:
        im = im.convert('RGB')
        w = round(THUMB_H * im.width / im.height)
        small = im.resize((w, THUMB_H), Image.LANCZOS)
    tmp = dst + '.tmp'
    small.save(tmp, 'JPEG', quality=THUMB_Q, optimize=True)
    os.replace(tmp, dst)


def make_index(out):
    """Writes OUT/thumbs/<res>/*.jpg and OUT/index.json for the PNGs present in OUT."""
    files, palettes = [], {}
    for res in FRAMES:
        for name, d in DESIGNS.items():
            for pal in d[6]:
                for v in d[1]:
                    rel = f'{res}/{filename(name, pal, v)}'
                    if not os.path.exists(os.path.join(out, rel)):
                        continue
                    e = {'resolution': res, 'design': name, 'palette': pal, 'variant': v}
                    e.update(_ref(out, rel))
                    if res in THUMB_RES:
                        trel = f'thumbs/{res}/{filename(name, pal, v)[:-4]}.jpg'
                        os.makedirs(os.path.dirname(os.path.join(out, trel)), exist_ok=True)
                        make_thumb(os.path.join(out, rel), os.path.join(out, trel))
                        e['thumb'] = _ref(out, trel)
                    files.append(e)
                    palettes.setdefault(pal, {'chip': chip(pal)})
    doc = {
        'schema': INDEX_SCHEMA,
        'thumb_height': THUMB_H,
        'resolutions': {k: {'width': v['size'][0], 'height': v['size'][1], 'description': v['desc']}
                        for k, v in FRAMES.items()},
        'palettes': {k: palettes[k] for k in list(PALETTES) + ['rainbow'] if k in palettes},
        'designs': [{'id': k, 'name': display_name(k), 'description': v[7], 'native': v[3],
                     'palettes': list(v[6]), 'variants': list(v[1])} for k, v in DESIGNS.items()],
    }
    # one file per line keeps diffs readable
    text = json.dumps(doc, indent=1, ensure_ascii=False)[:-2]
    text += ',\n "files": [\n' + ',\n'.join('  ' + json.dumps(f, separators=(',', ':')) for f in files)
    text += '\n ]\n}\n'
    path = os.path.join(out, 'index.json')
    with open(path + '.tmp', 'w') as f:
        f.write(text)
    os.replace(path + '.tmp', path)
    return path, len(files)


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description='Render the retro wallpapers.')
    ap.add_argument('--out', default='out', help='output directory (default: ./out)')
    ap.add_argument('--res', nargs='*', default=['all'], help='resolutions (default: all)')
    ap.add_argument('--only', nargs='*', help='designs (default: all)')
    ap.add_argument('--palette', nargs='*', default=['all'],
                    help='palettes; "native" = each design\'s own colours (default: all)')
    ap.add_argument('--variant', nargs='*', default=['vivid', 'dark'])
    ap.add_argument('--jobs', type=int, default=1, help='parallel render processes')
    ap.add_argument('--skip-existing', action='store_true')
    ap.add_argument('--no-optimise', action='store_true')
    ap.add_argument('--sheets', action='store_true', help='also write contact sheets')
    ap.add_argument('--sheets-only', action='store_true')
    ap.add_argument('--index', action='store_true',
                    help='also write the catalogue: index.json and thumbs/ (from every PNG in --out)')
    ap.add_argument('--index-only', action='store_true', help='only the catalogue')
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()

    if a.list:
        print('resolutions:', ', '.join(f'{k} {v["size"][0]}x{v["size"][1]}' for k, v in FRAMES.items()))
        print('palettes:', ', '.join(PALETTES), '+ native')
        for k, v in DESIGNS.items():
            print(f'{k}: native {v[3]}; palettes {" ".join(v[6])}; variants {" ".join(v[1])}')
        return 0
    resolutions = list(FRAMES) if 'all' in a.res else a.res
    designs = list(DESIGNS) if not a.only else a.only
    tasks = []
    for res in resolutions:
        os.makedirs(os.path.join(a.out, res), exist_ok=True)
        for name in designs:
            variants, native, pals = DESIGNS[name][1], DESIGNS[name][3], DESIGNS[name][6]
            if 'native' in a.palette:
                want = [native]
            elif 'all' in a.palette:
                want = pals
            else:
                want = [p for p in a.palette if p in pals]
            for pal in want:
                for v in variants:
                    if v not in a.variant:
                        continue
                    path = os.path.join(a.out, res, filename(name, pal, v))
                    if a.skip_existing and os.path.exists(path):
                        continue
                    tasks.append((res, name, pal, v, path, not a.no_optimise))
    if not (a.sheets_only or a.index_only) and tasks:
        t0 = time.time()
        total = 0
        if a.jobs > 1:
            import multiprocessing as mp
            with mp.Pool(a.jobs) as pool:
                for i, (p, size, dt) in enumerate(pool.imap_unordered(job, tasks, chunksize=1)):
                    total += size
                    print(f'[{i + 1}/{len(tasks)}] {p}: {size / 1e6:.2f} MB, {dt:.0f} s', flush=True)
        else:
            for i, t in enumerate(tasks):
                p, size, dt = job(t)
                total += size
                print(f'[{i + 1}/{len(tasks)}] {p}: {size / 1e6:.2f} MB, {dt:.0f} s', flush=True)
        print(f'{len(tasks)} images, {total / 1e6:.1f} MB, {time.time() - t0:.0f} s')
    if a.sheets or a.sheets_only:
        for p in make_sheets(a.out, resolutions, designs):
            print(p)
    if a.index or a.index_only:
        path, n = make_index(a.out)
        print(f'{path}: {n} files')
    return 0


if __name__ == '__main__':
    sys.exit(main())
