# -*- coding: utf-8 -*-
"""Prosedürel dokular (saf numpy): görüntü gerektirmeyen 3B desenler.

Her desen doku uzayı koordinatı p (n,3; 1.0 = doku boyu) üzerinden 0..1 arası bir değer verir. Gürültü 3B gradyan (Perlin
benzeri) gürültüdür: UV gerekmez, nesne üzerinde dikişsizdir. Uzak yüzeylerde yüksek frekanslı katmanlar sönümlenir (footprint).
TYPES: (anahtar, Türkçe ad) listesi; arayüz bu listeyi kullanır."""
import numpy as np

TYPES = [
    ("turbulence", "Türbülans"),
    ("fractal", "Fraktal gürültü"),
    ("veins", "Damarlar"),
    ("marble", "Mermer"),
    ("wood", "Ahşap halkaları"),
    ("checker", "Dama"),
    ("grid", "Izgara"),
    ("dots", "Noktalar"),
    ("bricks", "Tuğla örgüsü"),
    ("ripples", "Dalgalar"),
    ("cells", "Hücreler (granit)"),
    ("cracks", "Çatlaklar / taşlar"),
    ("bumps", "Çekiç izi"),
    ("streaks", "Fırça izi"),
    ("weave", "Dokuma"),
    ("tiles", "Karo"),
    ("hexagons", "Petek"),
    ("planks", "Kalas / parke"),
    ("knurl", "Tırtıl"),
    ("plate", "Baklava sac"),
    ("lines", "Düz çizgiler"),
    ("thinveins", "İnce damarlar"),
    ("agate", "Akik kuşakları"),
]
TYPE_KEYS = tuple(k for k, _n in TYPES)
# iki boyutlu desenler: "her yüze kendi düzleminden" (pauto) seçilince düzlem yüzün baskın ekseninden gelir
FLAT = ("grid", "dots", "bricks", "streaks", "weave", "tiles", "hexagons", "planks", "knurl", "plate")
_FINE = {"cells": 6.0, "cracks": 8.0, "bumps": 6.0, "streaks": 4.0, "weave": 8.0, "tiles": 12.0, "hexagons": 12.0, "planks": 10.0,
         "knurl": 8.0, "plate": 10.0, "lines": 8.0, "thinveins": 14.0, "agate": 4.0}


def bump_div(ptype, q):
    """Kabartma türev adımı = desen boyu / bu sayı. Yeni desenlerde hücre boyuna göre (sık desende hücreyi atlamasın)."""
    k = _FINE.get(ptype) or (12.0 if bool(q.get("pauto", False)) and ptype in ("grid", "dots", "bricks") else None)
    return max(40.0, k * float(q.get("pstripes", 6.0))) if k else 40.0

_GRAD = np.array([[1, 1, 0], [-1, 1, 0], [1, -1, 0], [-1, -1, 0], [1, 0, 1], [-1, 0, 1], [1, 0, -1], [-1, 0, -1],
                  [0, 1, 1], [0, -1, 1], [0, 1, -1], [0, -1, -1], [1, 1, 0], [-1, 1, 0], [0, -1, 1], [0, -1, -1]], dtype=np.float64)


def _ihash(ix, iy, iz, seed):
    """Tamsayı kafes noktası -> 32 bit karma (int64 dizisi)."""
    m = 0xFFFFFFFF
    h = (ix * 374761393 + iy * 668265263 + iz * 1274126177 + seed * 144665 + 1013904223) & m
    h = ((h ^ (h >> 13)) * 1274126177) & m
    h = (h ^ (h >> 16)) & m
    return h


def gnoise(p, seed=0):
    """3B gradyan gürültüsü, (n,) ~[-1, 1]."""
    i = np.floor(p)
    f = p - i
    ii = i.astype(np.int64)
    u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0)
    ux, uy, uz = u[:, 0], u[:, 1], u[:, 2]
    fx, fy, fz = f[:, 0], f[:, 1], f[:, 2]
    c = np.empty((8, len(p)))
    k = 0
    for dz in (0, 1):
        for dy in (0, 1):
            for dx in (0, 1):
                g = _GRAD[_ihash(ii[:, 0] + dx, ii[:, 1] + dy, ii[:, 2] + dz, seed) & 15]
                c[k] = g[:, 0] * (fx - dx) + g[:, 1] * (fy - dy) + g[:, 2] * (fz - dz)
                k += 1
    x00 = c[0] + (c[1] - c[0]) * ux
    x10 = c[2] + (c[3] - c[2]) * ux
    x01 = c[4] + (c[5] - c[4]) * ux
    x11 = c[6] + (c[7] - c[6]) * ux
    y0 = x00 + (x10 - x00) * uy
    y1 = x01 + (x11 - x01) * uy
    return np.clip(y0 + (y1 - y0) * uz, -1.0, 1.0)


def _fbm(p, octaves, gain, seed, foot, mode):
    """mode: 'turb' (|n| toplamı), 'fract' (işaretli toplam), 'ridge' (1-|n| kare). Çıktı 0..1 civarı. foot: doku birimiyle piksel boyu (n,)."""
    n = len(p)
    acc = np.zeros(n)
    norm = np.zeros(n)
    amp = 1.0
    fr = 1.0
    for k in range(int(octaves)):
        fade = np.clip(1.0 - fr * foot * 2.0, 0.0, 1.0)         # dalga boyu piksele yaklaşınca sön (kenar kırpılması olmasın)
        if k > 0 and not fade.any():
            break
        v = gnoise(p * fr + k * 17.31, seed + k)
        if mode == "turb":
            v = np.abs(v) * 1.7
        elif mode == "ridge":
            v = (1.0 - np.abs(v)) ** 2
        else:
            v = v * 0.5 + 0.5
        acc += amp * fade * v
        norm += amp * fade
        amp *= gain
        fr *= 2.0
    # en kaba katman da sönerken sıfıra (koyu renge) değil desenin ortalamasına yaklaş (uzak ve eğik yüzeyde kararma olmasın)
    mean = {"turb": 0.374, "ridge": 0.633}.get(mode, 0.5)
    return mean + (acc / np.maximum(norm, 1e-9) - mean) * np.minimum(norm * 4.0, 1.0)


def _voronoi(p, seed):
    """3B hücre gürültüsü: en yakın iki çekirdeğe uzaklık f1, f2 ve hücrenin rastgele tonu (0..1)."""
    n = len(p)
    f1, f2, tone = np.empty(n), np.empty(n), np.empty(n)
    try:
        from . import nbtrace
        k = nbtrace._load() if nbtrace.available() else None
        if k is not None:
            k.voronoi(np.ascontiguousarray(p, dtype=np.float64), int(seed), f1, f2, tone)
            return f1, f2, tone
    except Exception:
        pass
    for a in range(0, n, 65536):
        q = p[a:a + 65536]
        i = np.floor(q).astype(np.int64)
        b1, b2, bh = np.full(len(q), 1e9), np.full(len(q), 1e9), np.zeros(len(q), dtype=np.int64)
        for dz in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    c = i + (dx, dy, dz)
                    h = _ihash(c[:, 0], c[:, 1], c[:, 2], seed)
                    e = c + 0.1 + 0.8 * np.stack([h & 1023, (h >> 10) & 1023, (h >> 20) & 1023], 1) / 1023.0 - q
                    d = (e * e).sum(1)
                    w = d < b1
                    b2 = np.where(w, b1, np.minimum(b2, d))
                    b1, bh = np.where(w, d, b1), np.where(w, h, bh)
        f1[a:a + 65536], f2[a:a + 65536] = np.sqrt(b1), np.sqrt(b2)
        tone[a:a + 65536] = (_ihash(bh, 0, 0, seed) & 1023) / 1023.0
    return f1, f2, tone


def _ss(a, b, x):
    t = np.clip((x - a) / np.maximum(b - a, 1e-9), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _tile_val(d, tone, gap, w):
    """Derz 0.18, karo 0.62..1 (tuğla örgüsüyle aynı aralık); d: kenara uzaklık."""
    s = _ss(gap - w, gap + w, d)
    return 0.18 * (1.0 - s) + (0.62 + 0.38 * tone) * s


def _pattern(ptype, p, U, V, X, stripes, octv, gain, seed, foot):
    """Hücre boyu tabanlı yeni desenler. Hücre piksele yaklaşınca ortalama değerine söner (parıldama olmasın)."""
    fw = foot * stripes                                          # piksel boyu / hücre boyu
    fade = np.clip(1.6 - 2.0 * fw, 0.0, 1.0)
    zero = np.zeros(len(p), dtype=np.int64)
    if ptype in ("cells", "cracks", "bumps"):
        f1, f2, tone = _voronoi(p * stripes, seed)
        if ptype == "cells":
            v, mean = tone, 0.5
        elif ptype == "cracks":                                  # ppower: çatlak/taş kenarının yumuşaklığı
            v, mean = _ss(0.0, 0.04 + 0.6 * gain, f2 - f1), 0.7
        else:
            v, mean = np.clip(1.0 - 1.5 * f1 * f1, 0.0, 1.0), 0.6
        return mean + (v - mean) * fade
    if ptype == "lines":                                         # eksen boyunca sıralı düz çizgiler (3B baskı katmanı, oluk)
        return 0.5 + 0.5 * np.cos(2.0 * np.pi * X * stripes) * fade
    if ptype == "agate":                                         # yumuşak gürültünün eş yükselti çizgileri: iç içe kapanan kuşaklar (akik, malakit)
        t = _fbm(p, octv, gain, seed, foot, "fract")
        return 0.5 + 0.5 * np.sin(2.0 * np.pi * t * stripes) * fade
    if ptype == "thinveins":                                     # bükülmüş gürültünün sıfır çizgisi: ince, dallanan mermer damarı
        t = _fbm(p * stripes * 1.3, octv, 0.55, seed + 7, foot * stripes * 1.3, "fract") - 0.5
        a = p * stripes + (t * 2.2)[:, None] * np.array([1.0, 0.7, -0.6])
        wd = 0.03 + 0.25 * gain
        v1 = 1.0 - _ss(0.0, 1.0, np.abs(gnoise(a, seed)) / (wd + fw))
        v2 = 1.0 - _ss(0.0, 1.0, np.abs(gnoise(a * 2.3 + 5.1, seed + 1)) / (wd * 0.8 + 2.0 * fw))
        k = _ss(-0.25, 0.35, gnoise(p * stripes * 0.6 + 9.7, seed + 2))
        return np.maximum(v1 * (0.25 + 0.75 * k), 0.55 * v2 * (1.0 - 0.7 * k)) * fade
    if ptype == "streaks":
        acc, norm, amp = np.zeros(len(p)), 0.0, 1.0
        for k in range(octv):
            fr = 2.0 ** k
            fd = np.clip(1.6 - 2.0 * fw * fr, 0.0, 1.0)
            acc += amp * fd * gnoise(np.stack([U * 1.5 * fr, V * stripes * fr, np.full(len(p), 7.3 * k + 0.5)], 1), seed + k)
            norm += amp
            amp *= gain
        return 0.5 + 0.8 * acc / norm
    a, b = U * stripes, V * stripes
    w = np.maximum(0.015, 0.7 * fw)
    if ptype == "tiles":
        ia, ib = np.floor(a), np.floor(b)
        fa, fb = a - ia, b - ib
        d = np.minimum(np.minimum(fa, 1.0 - fa), np.minimum(fb, 1.0 - fb))
        tone = (_ihash(ia.astype(np.int64), ib.astype(np.int64), zero, seed) & 255) / 255.0
        v, mean = _tile_val(d, tone, 0.03, w), 0.76
    elif ptype == "planks":                                      # 1:7 tahtalar, her sıra rastgele kaydırılmış
        ib = np.floor(b)
        a = a / 7.0 + (_ihash(ib.astype(np.int64), zero, zero, seed + 11) & 255) / 255.0
        ia = np.floor(a)
        fa, fb = a - ia, b - ib
        d = np.minimum(np.minimum(fa, 1.0 - fa) * 7.0, np.minimum(fb, 1.0 - fb))
        tone = (_ihash(ia.astype(np.int64), ib.astype(np.int64), zero, seed) & 255) / 255.0
        v, mean = _tile_val(d, tone, 0.02, w), 0.78
    elif ptype == "hexagons":
        S3 = 1.7320508
        ax, ay = a - np.floor(a) - 0.5, b - S3 * np.floor(b / S3) - 0.5 * S3
        a2, b2 = a - 0.5, b - 0.5 * S3
        bx, by = a2 - np.floor(a2) - 0.5, b2 - S3 * np.floor(b2 / S3) - 0.5 * S3
        t = ax * ax + ay * ay < bx * bx + by * by
        gx, gy = np.where(t, ax, bx), np.where(t, ay, by)
        d = 0.5 - np.maximum(np.abs(gx), 0.5 * np.abs(gx) + 0.8660254 * np.abs(gy))
        ia, ib = np.floor((a - gx) * 2.0 + 0.5).astype(np.int64), np.floor((b - gy) / 0.8660254 + 0.5).astype(np.int64)
        tone = (_ihash(ia, ib, zero, seed) & 255) / 255.0
        v, mean = _tile_val(d, tone, 0.03, w), 0.76
    elif ptype == "weave":                                       # Frekanslar 1: bez ayağı, 2+: dimi (karbon)
        ia, ib = np.floor(a), np.floor(b)
        fa, fb = 2.0 * (a - ia) - 1.0, 2.0 * (b - ib) - 1.0
        k = ia.astype(np.int64) + ib.astype(np.int64)
        up = (k & 3) < 2 if octv >= 2 else (k & 1) == 0
        v, mean = np.where(up, 0.45 + 0.55 * (1.0 - fa * fa), 0.10 + 0.45 * (1.0 - fb * fb)), 0.61
    elif ptype == "knurl":
        s, t = a + b, a - b
        v, mean = 1.0 - np.maximum(np.abs(s - np.floor(s) - 0.5), np.abs(t - np.floor(t) - 0.5)) * 2.0, 0.333
    else:                                                        # plate: çapraz iki yönde sıralı mercekler
        ia, ib = np.floor(a), np.floor(b)
        ca, cb = a - ia - 0.5, b - ib - 0.5
        x, y = (ca + cb) * 0.7071068, (ca - cb) * 0.7071068
        t = ((ia.astype(np.int64) + ib.astype(np.int64)) & 1) == 0
        lx, ly = np.where(t, x, y), np.where(t, y, x)
        v, mean = _ss(0.0, 0.6, 1.0 - (lx / 0.52) ** 2 - (ly / 0.15) ** 2), 0.16
    return mean + (v - mean) * fade


def evaluate(ptype, p, q, foot, nl=None):
    """Desen değeri (n,) 0..1.
    p: doku uzayı (n,3, 1.0 = doku boyu); q: ayar sözlüğü (pfreq, pgain(small power), pcontrast, pvalue, pstripes, pseed, axis);
    foot: piksel boyu / doku boyu (n,). nl: yüz normali (doku uzayında; q["pauto"] için)."""
    octv = max(1, int(q.get("pfreq", 3)))
    gain = min(max(float(q.get("ppower", 0.5)), 0.05), 0.95)
    seed = int(q.get("pseed", 0))
    stripes = max(float(q.get("pstripes", 6.0)), 0.1)
    ax = int(q.get("axis", 2))
    a_, b_ = ((1, 2), (0, 2), (0, 1))[ax]
    if ptype in FLAT and nl is not None and bool(q.get("pauto", False)):      # düzlem: yüzün baskın eksenine dik
        an = np.abs(nl)
        k = np.where((an[:, 2] >= an[:, 0]) & (an[:, 2] >= an[:, 1]), 2, np.where(an[:, 1] >= an[:, 0], 1, 0))
        U, V = np.where(k == 0, p[:, 1], p[:, 0]), np.where(k == 2, p[:, 1], p[:, 2])
        p = np.stack([U, V, np.zeros(len(p))], 1)
        a_, b_ = 0, 1
    if ptype in _FINE:
        v = _pattern(ptype, p, p[:, a_], p[:, b_], p[:, ax], stripes, octv, gain, seed, foot)
    elif ptype == "turbulence":
        v = _fbm(p * 4.0, octv, gain, seed, foot * 4.0, "turb")
    elif ptype == "fractal":
        v = _fbm(p * 4.0, octv, gain, seed, foot * 4.0, "fract")
    elif ptype == "veins":
        v = _fbm(p * 4.0, octv, gain, seed, foot * 4.0, "ridge")
    elif ptype == "marble":
        t = _fbm(p * 2.0, octv, gain, seed, foot * 2.0, "turb")
        v = 0.5 + 0.5 * np.sin(2.0 * np.pi * (p[:, ax] * stripes + 0.9 * t))
    elif ptype == "wood":
        r = np.sqrt(p[:, a_] ** 2 + p[:, b_] ** 2)
        t = _fbm(p * 2.0, octv, gain, seed, foot * 2.0, "fract")
        v = (r * stripes + 0.6 * (t - 0.5)) % 1.0
        v = 1.0 - v ** 2                                         # halkada keskin, sonra yumuşak düşüş
    elif ptype == "checker":
        s = np.floor(p * stripes).astype(np.int64)
        v = ((s[:, 0] + s[:, 1] + s[:, 2]) & 1).astype(np.float64)
    elif ptype == "grid":
        f = np.abs(((p * stripes) % 1.0) - 0.5)                  # 0.5 = çizgi, 0 = hücre ortası
        w = 0.5 - 0.06
        line = (f[:, a_] > w) | (f[:, b_] > w)
        v = line.astype(np.float64)
    elif ptype == "dots":
        c = (p * stripes) % 1.0 - 0.5
        v = (np.sqrt(c[:, a_] ** 2 + c[:, b_] ** 2) < 0.32).astype(np.float64)      # eksene dik düzlemde yuvarlak noktalar (eksen boyunca silindir)
    elif ptype == "bricks":
        u = p[:, a_] * stripes * 0.5
        w = p[:, b_] * stripes
        row = np.floor(w)
        u = u + 0.5 * (row.astype(np.int64) & 1)
        fu, fv = u % 1.0, w % 1.0
        mortar = (fu < 0.06) | (fv < 0.12)
        cell = _ihash(np.floor(u).astype(np.int64), row.astype(np.int64), np.zeros(len(p), dtype=np.int64), seed)
        tone = 0.62 + 0.38 * ((cell & 255) / 255.0)
        v = np.where(mortar, 0.18, tone)
    elif ptype == "ripples":
        r = np.sqrt((p * p).sum(1))
        t = _fbm(p * 2.0, octv, gain, seed, foot * 2.0, "fract")
        v = 0.5 + 0.5 * np.sin(2.0 * np.pi * (r * stripes + 0.4 * (t - 0.5)))
    else:
        v = np.full(len(p), 0.5)
    c = float(q.get("pcontrast", 0.0))                           # % -100..100
    if c:
        v = (v - 0.5) * (1.0 + c / 100.0 * 3.0 if c > 0 else 1.0 + c / 100.0) + 0.5
    return np.clip(v, 0.0, 1.0) * min(max(float(q.get("pvalue", 1.0)), 0.0), 1.0)
