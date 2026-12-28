# -*- coding: utf-8 -*-
"""
numba çekirdeği: küme ağacında (accel._Clusters) en yakın isabet araması. Bu modülü yalnız `nbtrace` içe aktarır;
numba yoksa ImportError verir ve render numpy yoluna döner (accel._closest_general).

Çekirdek tek iş parçacıklı ve `nogil`: Linux'ta render zaten ayrı süreçlere (fork) bölünüyor, Windows'ta iş parçacıklarına;
her ikisinde de ek bir numba iş parçacığı havuzuna (fork ile uyumsuz) gerek yok. Sonuç numpy yoluyla aynı kuralları izler:
eşit uzaklıkta (TIE_TOL) en küçük (TIE_LAST ise en büyük) üçgen indeksi kazanır.
"""
import numpy as np
from numba import njit


@njit(nogil=True, cache=True, inline="always")
def _box(lx, ly, lz, hx, hy, hz, ox, oy, oz, ix, iy, iz):
    t1 = (lx - ox) * ix
    t2 = (hx - ox) * ix
    tn = min(t1, t2)
    tf = max(t1, t2)
    t1 = (ly - oy) * iy
    t2 = (hy - oy) * iy
    tn = max(tn, min(t1, t2))
    tf = min(tf, max(t1, t2))
    t1 = (lz - oz) * iz
    t2 = (hz - oz) * iz
    tn = max(tn, min(t1, t2))
    tf = min(tf, max(t1, t2))
    return tn, tf


@njit(nogil=True, cache=True)
def closest_batch(O, D, tb, ib, PK, order, lo, hi, tlo, thi, offs, tcnt,
                  nlev, F, G, SZ, K, tol, slack, tie_last):
    """O, D: (R,3) ışınlar; tb: (R,) üst sınır (girişte tmax, çıkışta isabet mesafesi); ib: (R,) isabet üçgeni (-1 = yok).
    PK: (küme x SZ, 12) küme sırasında üçgen verisi (N, v0N, A, v0A, B, v0B): bellekte yan yana, önbellek dostu."""
    BIG = np.int64(1) << np.int64(60)
    stl = np.empty(128, np.int64)
    stn = np.empty(128, np.int64)
    stt = np.empty(128, np.float64)
    ctn = np.empty(16, np.float64)
    cid = np.empty(16, np.int64)
    for r in range(O.shape[0]):
        ox = O[r, 0]
        oy = O[r, 1]
        oz = O[r, 2]
        dx = D[r, 0]
        dy = D[r, 1]
        dz = D[r, 2]
        ix = 1.0 / (dx if abs(dx) >= 1e-12 else 1e-12)
        iy = 1.0 / (dy if abs(dy) >= 1e-12 else 1e-12)
        iz = 1.0 / (dz if abs(dz) >= 1e-12 else 1e-12)
        best = tb[r]
        bi = np.int64(-1)
        brank = BIG
        sp = 1
        stl[0] = nlev - 1
        stn[0] = 0
        stt[0] = -1e300
        while sp > 0:
            sp -= 1
            if stt[sp] > best + slack:
                continue
            L = stl[sp]
            n = stn[sp]
            cnt = 0
            if L > 0:
                base = offs[L - 1]
                for f in range(F):
                    c = n * F + f
                    if c >= tcnt[L - 1]:
                        break
                    g = base + c
                    tn, tf = _box(tlo[g, 0], tlo[g, 1], tlo[g, 2], thi[g, 0], thi[g, 1], thi[g, 2],
                                  ox, oy, oz, ix, iy, iz)
                    if tf >= 0.0 and tn <= tf and tn <= best + slack:
                        ctn[cnt] = max(tn, 0.0)
                        cid[cnt] = c
                        cnt += 1
                # azalan sıra: en yakın çocuk yığına en son girer, ilk işlenir
                for a in range(1, cnt):
                    kt = ctn[a]
                    kc = cid[a]
                    b = a - 1
                    while b >= 0 and ctn[b] < kt:
                        ctn[b + 1] = ctn[b]
                        cid[b + 1] = cid[b]
                        b -= 1
                    ctn[b + 1] = kt
                    cid[b + 1] = kc
                for j in range(cnt):
                    stl[sp] = L - 1
                    stn[sp] = cid[j]
                    stt[sp] = ctn[j]
                    sp += 1
            else:
                for gg in range(G):
                    c = n * G + gg
                    if c >= K:
                        break
                    tn, tf = _box(lo[c, 0], lo[c, 1], lo[c, 2], hi[c, 0], hi[c, 1], hi[c, 2],
                                  ox, oy, oz, ix, iy, iz)
                    if tf >= 0.0 and tn <= tf and tn <= best + slack:
                        ctn[cnt] = max(tn, 0.0)
                        cid[cnt] = c
                        cnt += 1
                # artan sıra: yakın küme önce, bulunan isabetten uzakta kalanlar atlanır
                for a in range(1, cnt):
                    kt = ctn[a]
                    kc = cid[a]
                    b = a - 1
                    while b >= 0 and ctn[b] > kt:
                        ctn[b + 1] = ctn[b]
                        cid[b + 1] = cid[b]
                        b -= 1
                    ctn[b + 1] = kt
                    cid[b + 1] = kc
                for j in range(cnt):
                    if ctn[j] > best + slack:
                        break
                    c = cid[j]
                    for s in range(SZ):
                        tid = order[c, s]
                        if tid < 0:
                            continue
                        g = c * SZ + s
                        n0, n1, n2 = PK[g, 0], PK[g, 1], PK[g, 2]
                        dn = dx * n0 + dy * n1 + dz * n2
                        if dn == 0.0:
                            continue
                        t = (PK[g, 3] - (ox * n0 + oy * n1 + oz * n2)) / dn
                        if not (t > 0.0) or t == np.inf or t > best + tol:
                            continue
                        a0, a1, a2 = PK[g, 4], PK[g, 5], PK[g, 6]
                        u = (ox * a0 + oy * a1 + oz * a2) - PK[g, 7] + t * (dx * a0 + dy * a1 + dz * a2)
                        if not (u >= -1e-9):
                            continue
                        a0, a1, a2 = PK[g, 8], PK[g, 9], PK[g, 10]
                        v = (ox * a0 + oy * a1 + oz * a2) - PK[g, 11] + t * (dx * a0 + dy * a1 + dz * a2)
                        if not (v >= -1e-9) or not (u + v <= 1.0 + 1e-9):
                            continue
                        rk = -tid if tie_last else tid
                        if t < best - tol or (abs(t - best) <= tol and rk < brank):
                            best = t
                            bi = tid
                            brank = rk
        tb[r] = best
        ib[r] = bi


@njit(nogil=True, cache=True)
def ao_blur_rows(ao, have, obj, nrm, tt, hit, R, r0, r1, acc, wsum):
    """render._ao_blur'un çekirdeği (satır bandı r0..r1): numpy yoluyla aynı ağırlık kuralı. ao: (h,w,C) float32,
    have: (h,w) float32 (ışın atılmış mı), obj: (h,w) int32, nrm: (h,w,3) float32, tt: (h,w) float32, hit: (h,w) bool."""
    h, w, C = ao.shape
    sig2 = np.float32(2.0 * (R * 0.55) ** 2)
    for y in range(r0, r1):
        for x in range(w):
            if not hit[y, x]:
                continue
            o = obj[y, x]
            t0 = tt[y, x]
            tol = max(t0 * np.float32(0.02), np.float32(1e-9))
            nx, ny, nz = nrm[y, x, 0], nrm[y, x, 1], nrm[y, x, 2]
            ws = np.float32(0.0)
            for dy in range(-R, R + 1):
                yy = y + dy
                if yy < 0 or yy >= h:
                    continue
                for dx in range(-R, R + 1):
                    xx = x + dx
                    if xx < 0 or xx >= w:
                        continue
                    if have[yy, xx] <= 0.0 or obj[yy, xx] != o:
                        continue
                    if abs(tt[yy, xx] - t0) >= tol * (np.float32(1.0) + np.float32(0.5) * np.float32(np.sqrt(np.float32(dx * dx + dy * dy)))):
                        continue
                    nd = nrm[yy, xx, 0] * nx + nrm[yy, xx, 1] * ny + nrm[yy, xx, 2] * nz
                    k = (nd - np.float32(0.7)) / np.float32(0.3)
                    if k <= 0.0:
                        continue
                    if k > 1.0:
                        k = np.float32(1.0)
                    wg = k * np.float32(np.exp(-np.float32(dx * dx + dy * dy) / sig2)) * have[yy, xx]
                    ws += wg
                    for c in range(C):
                        acc[y, x, c] += wg * ao[yy, xx, c]
            wsum[y, x] = ws


@njit(nogil=True, cache=True)
def raster_tris(sel, ix0, ix1, iy0, iy1, r0, w, slot, O, ostep, D, N, A, B, v0N, v0A, v0B, tol, tie_last, tmin, tsel, ib):
    """accel.raster_rows'un çekirdeği: her üçgen yalnız ekran kutusundaki piksellerde sınanır.
    slot: (satır x w,) pikselin ışın sırası (-1 = istenmiyor). O: (n,3) ya da ortak başlangıçta (1,3) ve ostep = 0.
    İki geçiş: önce piksel başına en yakın mesafe, sonra tol içindekilerden en küçük (tie_last: en büyük) üçgen indeksi."""
    for ps in range(2):
        for s in range(len(sel)):
            k = sel[s]
            nx, ny, nz = N[k, 0], N[k, 1], N[k, 2]
            for y in range(iy0[s], iy1[s] + 1):
                row = (y - r0) * w
                for x in range(ix0[s], ix1[s] + 1):
                    q = slot[row + x]
                    if q < 0:
                        continue
                    dx, dy, dz = D[q, 0], D[q, 1], D[q, 2]
                    dn = dx * nx + dy * ny + dz * nz
                    if dn == 0.0:
                        continue
                    o = q * ostep
                    ox, oy, oz = O[o, 0], O[o, 1], O[o, 2]
                    t = (v0N[k] - (ox * nx + oy * ny + oz * nz)) / dn
                    if not (t > 0.0) or t == np.inf or t > tmin[q] + tol:
                        continue
                    u = (ox * A[k, 0] + oy * A[k, 1] + oz * A[k, 2]) - v0A[k] + t * (dx * A[k, 0] + dy * A[k, 1] + dz * A[k, 2])
                    if not (u >= -1e-9):
                        continue
                    v = (ox * B[k, 0] + oy * B[k, 1] + oz * B[k, 2]) - v0B[k] + t * (dx * B[k, 0] + dy * B[k, 1] + dz * B[k, 2])
                    if not (v >= -1e-9) or not (u + v <= 1.0 + 1e-9):
                        continue
                    if ps == 0:
                        if t < tmin[q]:
                            tmin[q] = t
                    elif ib[q] < 0 or (k > ib[q] if tie_last else k < ib[q]):
                        ib[q] = k
                        tsel[q] = t


@njit(nogil=True, cache=True)
def shadow_pairs(P, L, sub, start, cnt, ids, N, A, B, v0N, v0A, v0B, res, tm, want_t):
    """accel._LightGrid._pairs'in çekirdeği: nokta başına hücredeki üçgenler; want_t değilse ilk engelde durur."""
    lx, ly, lz = L[0], L[1], L[2]
    for i in range(len(sub)):
        r = sub[i]
        px, py, pz = P[r, 0], P[r, 1], P[r, 2]
        for j in range(start[i], start[i] + cnt[i]):
            k = ids[j]
            dn = N[k, 0] * lx + N[k, 1] * ly + N[k, 2] * lz
            if dn == 0.0:
                continue
            t = (v0N[k] - (px * N[k, 0] + py * N[k, 1] + pz * N[k, 2])) / dn
            if not (t > 0.0) or t == np.inf:
                continue
            u = (px * A[k, 0] + py * A[k, 1] + pz * A[k, 2]) - v0A[k] + t * (A[k, 0] * lx + A[k, 1] * ly + A[k, 2] * lz)
            if not (u >= -1e-9):
                continue
            v = (px * B[k, 0] + py * B[k, 1] + pz * B[k, 2]) - v0B[k] + t * (B[k, 0] * lx + B[k, 1] * ly + B[k, 2] * lz)
            if not (v >= -1e-9) or not (u + v <= 1.0 + 1e-9):
                continue
            res[i] = True
            if not want_t:
                break
            if t < tm[i]:
                tm[i] = t


@njit(nogil=True, cache=True)
def kd_order(c, leaf):
    """Üçgen merkezlerini (n,3) uzayda en geniş eksenden ikiye bölerek sıralar; sıradaki her `leaf` üçgen bir kümedir.
    Sol parça hep leaf x 2^k olduğundan kümelerin ve büyük kutuların sınırları bölmelerle çakışır (Morton sırasından
    belirgin sıkı kutular). Bölme: yerinde seçim (quickselect), toplam ~ n log n."""
    n = c.shape[0]
    idx = np.arange(n)
    sa = np.empty(256, np.int64)
    sb = np.empty(256, np.int64)
    sa[0], sb[0] = 0, n
    sp = 1
    while sp > 0:
        sp -= 1
        a, b = sa[sp], sb[sp]
        if b - a <= leaf:
            continue
        m = leaf
        while m * 2 < b - a:
            m *= 2
        ax, w = 0, -1.0
        for k in range(3):
            lo, hi = np.inf, -np.inf
            for i in range(a, b):
                v = c[idx[i], k]
                lo = min(lo, v)
                hi = max(hi, v)
            if hi - lo > w:
                ax, w = k, hi - lo
        kth = a + m
        l, r = a, b - 1
        while l < r:
            p = c[idx[(l + r) // 2], ax]
            i, j = l, r
            while i <= j:
                while c[idx[i], ax] < p:
                    i += 1
                while c[idx[j], ax] > p:
                    j -= 1
                if i <= j:
                    q = idx[i]
                    idx[i] = idx[j]
                    idx[j] = q
                    i += 1
                    j -= 1
            if kth <= j:
                r = j
            elif kth >= i:
                l = i
            else:
                break
        sa[sp], sb[sp] = kth, b
        sp += 1
        sa[sp], sb[sp] = a, kth
        sp += 1
    return idx


@njit(nogil=True, cache=True)
def voronoi(p, seed, f1, f2, tone):
    """Hücre gürültüsü (procedural._voronoi ile birebir): en yakın iki çekirdeğe uzaklık ve hücrenin rastgele tonu."""
    M = np.int64(0xFFFFFFFF)
    for n in range(p.shape[0]):
        x, y, z = p[n, 0], p[n, 1], p[n, 2]
        ix, iy, iz = np.int64(np.floor(x)), np.int64(np.floor(y)), np.int64(np.floor(z))
        b1, b2, bh = 1e9, 1e9, np.int64(0)
        for dz in range(-1, 2):
            for dy in range(-1, 2):
                for dx in range(-1, 2):
                    cx, cy, cz = ix + dx, iy + dy, iz + dz
                    h = (cx * 374761393 + cy * 668265263 + cz * 1274126177 + seed * 144665 + 1013904223) & M
                    h = ((h ^ (h >> 13)) * 1274126177) & M
                    h = (h ^ (h >> 16)) & M
                    ax = cx + 0.1 + 0.8 * (h & 1023) / 1023.0 - x
                    ay = cy + 0.1 + 0.8 * ((h >> 10) & 1023) / 1023.0 - y
                    az = cz + 0.1 + 0.8 * ((h >> 20) & 1023) / 1023.0 - z
                    d = ax * ax + ay * ay + az * az
                    if d < b1:
                        b2, b1, bh = b1, d, h
                    elif d < b2:
                        b2 = d
        f1[n], f2[n] = np.sqrt(b1), np.sqrt(b2)
        t = (bh * 374761393 + seed * 144665 + 1013904223) & M
        t = ((t ^ (t >> 13)) * 1274126177) & M
        tone[n] = (((t ^ (t >> 16)) & M) & 1023) / 1023.0
