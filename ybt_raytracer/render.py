# -*- coding: utf-8 -*-
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as _FutTimeout
import numpy as np
import os
import sys
import time
from . import activeset as _aset
from .activeset import S
from .materials import shininess as _shin
from .i18n import T
from . import envmap
from .textures import load as load_texture, sample_gray as _sample_gray
from .procedural import bump_div as _bump_div, evaluate as _proc_eval
from .core import _any, _closest, _closest_sorted, _dot, _norm, camera_basis
from .parallel import _Ticker, _limit_blas
from . import postfx as _postfx
from .accel import _Clusters, _LightGrid, _closest_general, _screen_bins, _screen_boxes, band_sel, raster_rows


_BAYER4 = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) + 0.5) / 16.0


def _acc(acc, idx, vals):
    np.add.at(acc, idx, vals)


def _rot_z(v, deg):
    a = np.radians(deg)
    c, s = np.cos(a), np.sin(a)
    return np.stack([c * v[:, 0] - s * v[:, 1], s * v[:, 0] + c * v[:, 1], v[:, 2]], 1)


def _ao_blur(ao, have, ids, ts, n_ext, fid, oid, R, want_ok=False):
    """AO'yu seyrek örneklerden tüm piksellere yayan + gürültüyü azaltan bilateral süzgeç: yalnız ışın atılmış (have),
    aynı nesnedeki, benzer derinlik ve normaldeki komşular ağırlıkla karışır.
    want_ok=True: (değer, ok) döner; ok=False olan isabet pikselleri yakınında hiç uygun örnek bulamamıştır (ince parça)."""
    h, w = ao.shape[:2]
    hit = ids >= 0
    obj = np.where(hit, np.where(ids == fid, -2, oid[np.minimum(ids, len(oid) - 1)]), -3).astype(np.int32)
    obj = np.where(hit & (ids != fid) & (obj < 0), ids + 1000000, obj)          # nesnesiz (oid=-1) üçgen: kendi kimliği
    nrm = n_ext[np.maximum(ids, 0)].astype(np.float32)
    tt = np.where(np.isfinite(ts), ts, 0.0).astype(np.float32)
    from . import nbtrace
    if nbtrace.available():                              # numba: aynı ağırlık kuralı, tam ekran numpy turları yerine piksel döngüsü
        acc, wsum = nbtrace.ao_blur(ao, have, obj, nrm, tt, hit, R)
        ok_ = hit & (wsum > 1e-6)
        den = np.maximum(wsum, 1e-6)
        res = np.where(ok_[..., None], acc / den[..., None], 0.0) if ao.ndim == 3 else np.where(ok_, acc / den, 0.0)
        return (res, ok_) if want_ok else res
    P = R
    pad = lambda a, v: np.pad(a, ((P, P), (P, P)) + ((0, 0),) * (a.ndim - 2), constant_values=v)
    ob_p, tt_p, ao_p, hv_p = pad(obj, -9), pad(tt, 0.0), pad(ao.astype(np.float32), 0.0), pad(have.astype(np.float32), 0.0)
    mc = ao.ndim == 3
    nr_p = np.pad(nrm, ((P, P), (P, P), (0, 0)))
    acc = np.zeros(ao.shape, dtype=np.float32)
    wsum = np.zeros((h, w), dtype=np.float32)
    tol = np.maximum(tt * 0.02, 1e-9)
    sig2 = 2.0 * (R * 0.55) ** 2
    for dy in range(-R, R + 1):
        for dx in range(-R, R + 1):
            sl = (slice(P + dy, P + dy + h), slice(P + dx, P + dx + w))
            same = (ob_p[sl] == obj) & hit & (np.abs(tt_p[sl] - tt) < tol * (1.0 + 0.5 * np.hypot(dx, dy)))
            nd = (nr_p[sl] * nrm).sum(2)
            wgt = same * hv_p[sl] * np.clip((nd - 0.7) / 0.3, 0.0, 1.0) * np.float32(np.exp(-(dx * dx + dy * dy) / sig2))
            acc += (wgt[..., None] if mc else wgt) * ao_p[sl]
            wsum += wgt
    ok_ = hit & (wsum > 1e-6)
    if mc:
        res = np.where(ok_[..., None], acc / np.maximum(wsum, 1e-6)[..., None], 0.0)
    else:
        res = np.where(ok_, acc / np.maximum(wsum, 1e-6), 0.0)
    return (res, ok_) if want_ok else res


def _open_eff(frac):
    """Kaçan ışın oranından ortam/dolgu ışığı çarpanı: yarıdan çok açık yüzey (duvar dibi dahil) tam ışık alır,
    kapalı boşluk (yalnız deliklerden açık kutu içi) karanlığa iner."""
    return np.clip(frac * 2.0, 0.0, 1.0)


def _surface_patches(oid, depth, foot, valid):
    """Görüntüdeki yüzey parçaları: aynı nesnenin, piksel komşuluğuyla bağlı ve derinliği sürekli bölgeleri (bağlı bileşen etiketi).
    Yumuşak gölge süzgeci bunlara göre ayrılır: kapalı kutunun deliklerden görünen içi, aynı nesnenin aydınlık dış yüzüyle
    aynı kutu süzgecine düşüp aydınlanıyordu (nesne kimliği aynı, ama arada başka nesnenin pikselleri ve derinlik sıçraması var)."""
    Hh, Ww = oid.shape
    lab = np.arange(Hh * Ww, dtype=np.int64)
    edges = []
    for sl_a, sl_b in (((slice(None), slice(0, -1)), (slice(None), slice(1, None))),
                       ((slice(0, -1), slice(None)), (slice(1, None), slice(None)))):
        ok = (valid[sl_a] & valid[sl_b] & (oid[sl_a] == oid[sl_b])
              & (np.abs(depth[sl_a] - depth[sl_b]) <= 32.0 * np.maximum(foot[sl_a], foot[sl_b])))
        ia = lab.reshape(Hh, Ww)[sl_a][ok]
        ib = lab.reshape(Hh, Ww)[sl_b][ok]
        edges.append((ia, ib))
    ea = np.concatenate([e[0] for e in edges])
    eb = np.concatenate([e[1] for e in edges])
    while len(ea):                                       # bağlama + işaretçi atlama (birkaç turda yakınsar)
        la, lb = lab[ea], lab[eb]
        lo, hi = np.minimum(la, lb), np.maximum(la, lb)
        np.minimum.at(lab, hi, lo)
        while True:
            nl = lab[lab]
            if np.array_equal(nl, lab):
                break
            lab = nl
        keep = lab[ea] != lab[eb]
        ea, eb = ea[keep], eb[keep]
    return np.where(valid, lab.reshape(Hh, Ww), -3)


def _soft_blur(v0, Tb, valid, oid, foot, ndl, tan_t, rmax=48):
    """Hızlı yumuşak gölge: sert gölge maskesi (v0: 1 aydınlık, 0 gölge, 0.55 cam) her piksel için kendi yarı gölge genişliğinde
    (engel mesafesi x ışık yarıçapı) kutu süzgeçten geçer; her nesne ayrı (gölge nesne kenarından başka yüzeye sızmaz), süzgeç
    toplam-alan tablosuyla (SAT) O(1)/piksel. Yarıçap kesirlidir (doğrusal ara değer) ve alan olarak süzgeçlenir; iki geçişli kutu süzgeç çan benzeri, kare izsiz bir geçiş verir."""
    out = v0.copy()
    cand = valid & (v0 < 1.0)
    if not cand.any():
        return out
    sat = lambda a: np.pad(np.cumsum(np.cumsum(a, 0), 1), ((1, 0), (1, 0)))
    for o in np.unique(oid[cand]):
        sel = valid & (oid == o)
        ys, xs = np.nonzero(sel)
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        m = sel[y0:y1, x0:x1]
        v, T = v0[y0:y1, x0:x1], Tb[y0:y1, x0:x1]
        f, nd = foot[y0:y1, x0:x1], ndl[y0:y1, x0:x1]
        shad = m & (v < 1.0) & (T > 0)
        if not shad.any():
            continue
        Hh, Ww = m.shape
        stretch_max = 1.0 / np.sqrt(0.3)
        Rs = int(min(rmax, max(1, np.ceil(T[shad].max() * tan_t * stretch_max / max(f[m].min(), 1e-12)))))
        S_c, S_t = sat(shad.astype(np.float64)), sat(np.where(shad, T, 0.0))
        S_m, S_v = sat(m.astype(np.float64)), sat(np.where(m, v, 0.0))
        yy, xx = np.nonzero(m)

        def box(S, r):
            ya, yb = np.clip(yy - r, 0, Hh), np.clip(yy + r + 1, 0, Hh)
            xa, xb = np.clip(xx - r, 0, Ww), np.clip(xx + r + 1, 0, Ww)
            return S[yb, xb] - S[ya, xb] - S[yb, xa] + S[ya, xa]

        def boxf(S, rf):                                  # kesirli yarıçap: iki komşu tam sayı yarıçap arasında doğrusal (basamaklanma yok)
            r0 = np.floor(rf).astype(np.int64)
            fr = rf - r0
            return (1.0 - fr) * box(S, r0) + fr * box(S, r0 + 1)
        rs = np.full(len(yy), Rs)
        cnt, sT = box(S_c, rs), box(S_t, rs)
        has = cnt > 0.5
        Tavg = np.where(has, sT / np.maximum(cnt, 1.0), 0.0)
        stretch = 1.0 / np.sqrt(np.maximum(nd[yy, xx], 0.3))
        rpf = np.clip(Tavg * tan_t * stretch / np.maximum(f[yy, xx], 1e-12), 0.0, float(Rs))
        # yarıçap alanı: komşu piksellerde birbirinden kopuk (farklı engel mesafeli gölgeler) olmasın diye süzgeçlenir
        Rg = max(1, Rs // 4)
        img_r, img_h = np.zeros((Hh, Ww)), np.zeros((Hh, Ww))
        img_r[yy, xx], img_h[yy, xx] = rpf * has, has.astype(np.float64)
        S_r, S_h = sat(img_r), sat(img_h)
        rpf = np.where(has, box(S_r, np.full(len(yy), Rg)) / np.maximum(box(S_h, np.full(len(yy), Rg)), 1e-9), 0.0)
        rpp = rpf * 0.75                                  # iki geçiş: toplam yayılım tek kutu süzgece yakın, profil çan benzeri (kare iz yok)
        den = np.maximum(boxf(S_m, rpp), 1.0)
        m1 = boxf(S_v, rpp) / den
        P1 = np.where(m, v, 0.0)
        P1[yy[has], xx[has]] = m1[has]
        res = np.where(has, boxf(sat(P1), rpp) / den, v[yy, xx])
        sub = out[y0:y1, x0:x1]
        sub[yy, xx] = res
    return out


_PLANE = ((1, 2), (0, 2), (0, 1))        # X, Y, Z eksenine dik düzlemin (u, v) eksenleri


def _tex_params(m):
    """Malzeme sözlüğünden doku yerleşim parametreleri (render için hazır)."""
    rx, ry, rz = [np.radians(float(m.get(k, 0.0))) for k in ("tex_rx", "tex_ry", "tex_rz")]
    cx, sx_, cy, sy_, cz, sz_ = np.cos(rx), np.sin(rx), np.cos(ry), np.sin(ry), np.cos(rz), np.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx_], [0, sx_, cx]])
    Ry = np.array([[cy, 0, sy_], [0, 1, 0], [-sy_, 0, cy]])
    Rz = np.array([[cz, -sz_, 0], [sz_, cz, 0], [0, 0, 1]])
    R = Rz @ Ry @ Rx
    ident = not any(float(m.get(k, 0.0)) for k in ("tex_rx", "tex_ry", "tex_rz"))
    return dict(proj=str(m.get("tex_proj", "cubic")), axis=int(m.get("tex_axis", 2)),
                s=np.array([float(m.get("tex_sx", 1.0)), float(m.get("tex_sy", 1.0)), float(m.get("tex_sz", 1.0))]),
                pos=np.array([float(m.get("tex_px", 0.0)), float(m.get("tex_py", 0.0)), float(m.get("tex_pz", 0.0))]),
                R=None if ident else R, world=bool(m.get("tex_world", False)), fit=bool(m.get("tex_fit", False)))


def _tex_space(scene, tp, Pc, ng, tid):
    """Doku uzayı: noktaların Q koordinatları (konum, dönme, ölçek uygulanmış), dönmüş normal, nesne yarı boyutu (dünya ise None)."""
    n = len(Pc)
    nl = ng
    if tp["world"]:
        C = np.tile(-scene.center, (n, 1))
        hext = None
        Q = Pc - C
    else:
        cen, he = scene.obj_bounds()
        inside = tid < scene.count                              # sanal zemin (tid = count) nesne değildir: dünya koordinatı
        oi = np.where(inside, scene.oid[np.minimum(tid, scene.count - 1)], -1)
        okk = (oi >= 0) & (oi < len(cen))
        okk[okk] = ~np.isnan(cen[oi[okk], 0])
        C = np.tile(-scene.center, (n, 1))
        hext = np.full((n, 3), scene.diag / 4.0)
        if okk.any():
            C[okk] = cen[oi[okk]]
            hext[okk] = he[oi[okk]]
        Q = Pc - C
        # Nesne kipinde izdüşüm nesnenin YEREL çerçevesinde yapılır: nesne dönünce doku onunla döner.
        # (Eskiden eksenler dünya eksenleriydi, dönen nesnede doku yerinde kalıyordu.)
        R = getattr(scene, "obj_rot", None)
        if R is not None and okk.any():
            nl = nl.copy()
            for ov in np.unique(oi[okk]):
                Ri = R[ov] if 0 <= ov < len(R) else None
                if Ri is None or np.allclose(Ri, np.eye(3), atol=1e-12):
                    continue
                sel = okk & (oi == ov)
                Q[sel] = Q[sel] @ Ri                            # dünya -> nesne yerel
                nl[sel] = nl[sel] @ Ri
    Q = Q - tp["pos"]
    if tp["R"] is not None:
        Q = Q @ tp["R"]
        nl = nl @ tp["R"]
    return Q / tp["s"], nl, hext


def _tex_setup(scene, tx, tw, tp, Pc, ng, Dh, tid, dist, rn, pix_ang, foot=None):
    """Görüntü dokusu için: Q, dönmüş normal, mip düzeyi, tekrar genişliği, nesne boyutu.
    foot: pikselin yüzeydeki izi (verilmezse izotropik: bakış eğikliğiyle büyütülmüş)."""
    Q, nl, hext = _tex_space(scene, tp, Pc, ng, tid)
    per = tw * tx.span
    if foot is None:
        cosg = np.maximum(np.abs(_dot(ng, Dh)), 0.2)
        foot = dist * pix_ang / cosg * (1.0 + 3.0 * rn)
    if tp.get("fit") and hext is not None:                    # nesneye sığdır: görüntü genişliği = nesnenin (büyük iki) boyutu
        twe = 2.0 * np.sort(hext, axis=1)[:, 1:].mean(1) * float(np.mean(tp["s"]))
        lod = np.log2(np.maximum(foot / np.maximum(twe / tx.base_w, 1e-12), 1.0))
    else:
        lod = np.log2(np.maximum(foot / (tw * float(np.mean(tp["s"])) / tx.base_w), 1.0))
    return Q, nl, lod, per, hext


def _face_sign(ax, nl):
    """Yüze dışarıdan bakan göze göre u yönü: +1 ya da -1 (n,) (görüntü aynalanmasın)."""
    if nl is None:
        return 1.0
    pos = nl[:, ax] > 0
    return np.where(pos == (ax != 1), 1.0, -1.0)


def _tex_uv(tx, tp, Q, per, hext, scene, nl=None):
    """Silindirik/küresel/düzlemsel için (u, v) ve türev yardımcıları. Döner: (u, v, kind, aux)."""
    n = len(Q)
    proj, ax = tp["proj"], tp["axis"]
    a_, b_ = _PLANE[ax]
    fit = bool(tp.get("fit")) and hext is not None
    sp = float(tx.span)
    if fit and proj in ("cylindrical", "spherical"):          # görüntü bir kez sarar, yükseklik nesne boyuna sığar
        ang = np.arctan2(Q[:, b_], Q[:, a_]) / (2.0 * np.pi) + 0.5
        if proj == "cylindrical":
            return ang / sp, (0.5 - Q[:, ax] / np.maximum(2.0 * hext[:, ax], 1e-9)) / sp, "cyl", None
        rr = np.maximum(np.sqrt((Q * Q).sum(1)), 1e-12)
        lat = np.arcsin(np.clip(Q[:, ax] / rr, -1.0, 1.0)) / np.pi + 0.5
        return ang / sp, (1.0 - lat) / sp, "sph", None
    if fit and proj == "planar":
        su = _face_sign(ax, nl)
        return ((su * Q[:, a_] / np.maximum(2.0 * hext[:, a_], 1e-9) + 0.5) / sp,
                (0.5 - Q[:, b_] / np.maximum(2.0 * hext[:, b_], 1e-9)) / sp, "plane", None)
    if proj in ("cylindrical", "spherical"):
        ang = np.arctan2(Q[:, b_], Q[:, a_]) / (2.0 * np.pi)
        sav = float(np.mean(tp["s"]))
        if hext is None:
            R0 = np.full(n, scene.diag / 4.0)
        elif proj == "cylindrical":
            R0 = np.maximum(hext[:, a_], hext[:, b_])
        else:
            R0 = hext.max(1)
        rep = np.maximum(1.0, np.round(2.0 * np.pi * R0 / (sav * per)))
        if proj == "cylindrical":
            return ang * rep, Q[:, ax] / (per * tx.aspect), "cyl", rep
        rr = np.maximum(np.sqrt((Q * Q).sum(1)), 1e-12)
        lat = np.arcsin(np.clip(Q[:, ax] / rr, -1.0, 1.0)) / np.pi + 0.5
        return ang * rep, lat * rep / 2.0 / tx.aspect, "sph", (rep, rr)
    return Q[:, a_] / per, Q[:, b_] / (per * tx.aspect), "plane", None


def _tex_sample(scene, tx, tw, tp, Pc, ng, Dh, tid, dist, rn, pix_ang, gray=False, cov_out=None, foot=None):
    """Doku değeri: renk (n,3) doğrusal ya da gray=True ise parlaklık (n,) 0..1.
    cov_out (liste): "tek kez" dokuda görüntünün kapladığı yerleri (n,) 0..1 olarak ekler."""
    Q, nl, lod, per, hext = _tex_setup(scene, tx, tw, tp, Pc, ng, Dh, tid, dist, rn, pix_ang, foot)
    n = len(Pc)
    fitp = bool(tp.get("fit")) and hext is not None
    nst = not fitp                                              # stokastik döşeme: tek görüntü (sığdır) kullanımında kapalı
    smp = (lambda u, v, l: _sample_gray(tx, u, v, l, nst)) if gray else (lambda u, v, l: tx.sample(u, v, l, nst))
    once = bool(getattr(tx, "clamp", False))
    shift = 0.5 if (once and not fitp) else 0.0                 # tek kez / kenar: görüntü nesne merkezinde ortalanır
    if tp["proj"] != "cubic":
        u, v, _k, _x = _tex_uv(tx, tp, Q, per, hext, scene, nl)
        if once and (fitp or tp["proj"] == "planar"):
            u, v = u + shift, v + shift
            if cov_out is not None and tx.once:
                cov_out.append(((u >= 0.0) & (u < 1.0) & (v >= 0.0) & (v < 1.0)).astype(np.float64))
        return smp(u, v, lod)
    fit3 = bool(tp.get("fit")) and hext is not None
    wt3 = np.abs(nl) ** 4                                   # "cubic": üç düzlemli, normale göre ağırlıklı
    wt3 /= wt3.sum(1, keepdims=True)
    tcol = np.zeros(n) if gray else np.zeros((n, 3))
    wsum = np.zeros(n)
    cvv = np.zeros(n)
    for axx, (a_, b_) in enumerate(_PLANE):
        sl = np.nonzero(wt3[:, axx] > 0.02)[0]
        if len(sl):
            if fit3:
                su = _face_sign(axx, nl[sl])
                uu = (su * Q[sl, a_] / np.maximum(2.0 * hext[sl, a_], 1e-9) + 0.5) / float(tx.span)
                vv = (0.5 - Q[sl, b_] / np.maximum(2.0 * hext[sl, b_], 1e-9)) / float(tx.span)
            else:
                uu, vv = Q[sl, a_] / per, Q[sl, b_] / (per * tx.aspect)
            if once:
                uu, vv = uu + shift, vv + shift
                if cov_out is not None and tx.once:
                    cvv[sl] += wt3[sl, axx] * ((uu >= 0.0) & (uu < 1.0) & (vv >= 0.0) & (vv < 1.0))
            sv = smp(uu, vv, lod[sl])
            tcol[sl] += (wt3[sl, axx] * sv) if gray else (wt3[sl, axx][:, None] * sv)
            wsum[sl] += wt3[sl, axx]
    if tx.once and cov_out is not None:
        cov_out.append(cvv / np.maximum(wsum, 1e-9))
    return tcol / np.maximum(wsum, 1e-9) if gray else tcol / np.maximum(wsum, 1e-9)[:, None]


def _lin(c):
    return np.array(c, dtype=np.float64) ** 2.2


def _prep_layers(m, scene):
    """Malzemenin doku katmanları -> {kanal: [render için hazır katman]} (etkin olanlar)."""
    out = {}
    for chn, ls in (m.get("tex_layers") or {}).items():
        pl = []
        for L in ls:
            if not (L.get("on", True) and (L.get("type") == "proc" or L.get("tex"))):
                continue
            base = dict(op=float(L.get("opacity", 1.0)), blend=str(L.get("blend", "normal")), inv=bool(L.get("invert", False)),
                        tp=_tex_params(L))
            if L.get("type") == "proc":
                base.update(proc=True, q=dict(L, axis=int(L.get("tex_axis", 2))), size=float(L.get("tex_scale", 0.0)),
                            c1=_lin(L.get("pcolor1", (0, 0, 0))), c2=_lin(L.get("pcolor2", (1, 1, 1))))
            else:
                t_ = load_texture(L["tex"], L.get("tile"))
                if t_ is None:
                    continue
                w_ = float(L.get("tex_scale", 0.0))
                w_ = w_ if w_ > 0 else t_.rel * scene.diag
                base.update(proc=False, tx=t_, tw=max(w_, 1e-6 * scene.diag))
            pl.append(base)
        if pl:
            out[chn] = pl
    return out


def _proc_size(scene, ly, hext, n):
    """Prosedürel katmanın doku boyu (n,): ayarlıysa sabit, değilse nesne boyutuna göre."""
    if ly["size"] > 0.0:
        return np.full(n, max(ly["size"], 1e-6 * scene.diag))
    if hext is None:
        return np.full(n, scene.diag * 0.25)
    return np.maximum(hext.max(1) * 0.6, 1e-6 * scene.diag)


_AN_TAPS = 4             # anizotropik süzme: eğik yüzeyde pikselin uzun izi boyunca örnek sayısı
_AN_MIN = 1.5            # iz oranı (1/cos) bunun altındaysa tek örnek (eski, izotropik yol)


def _tex_aniso(scene, ly, Pc, ng, Dh, tid, dist, rn, pix_ang, gray, cov_out):
    """Görüntü katmanı, anizotropik süzmeyle: eğik bakılan yüzeyde mip düzeyi pikselin kısa izine göre seçilir, uzun iz
    (bakış yönünün yüzeydeki izdüşümü) boyunca _AN_TAPS örnek ortalanır; yüzey uzakta bulanık lekeye dönmez.
    Dik bakılan pikseller eski tek örnekli yoldan geçer (çıktı aynı)."""
    tx, tw, tp = ly["tx"], ly["tw"], ly["tp"]
    n = len(Pc)
    cosg = np.maximum(np.abs(_dot(ng, Dh)), 0.05)
    an = np.nonzero(1.0 / cosg > _AN_MIN)[0]
    if len(an) == 0:
        return _tex_sample(scene, tx, tw, tp, Pc, ng, Dh, tid, dist, rn, pix_ang, gray=gray, cov_out=cov_out)
    iso = np.nonzero(1.0 / cosg <= _AN_MIN)[0]
    out = np.zeros(n) if gray else np.zeros((n, 3))
    cov_all = np.ones(n) if cov_out is not None else None
    if len(iso):
        cv = [] if cov_out is not None else None
        out[iso] = _tex_sample(scene, tx, tw, tp, Pc[iso], ng[iso], Dh[iso], tid[iso], dist[iso], rn[iso], pix_ang,
                               gray=gray, cov_out=cv)
        if cv:
            cov_all[iso] = cv[0]
    Pa, na, Da, ta, da, ra = Pc[an], ng[an], Dh[an], tid[an], dist[an], rn[an]
    f_min = da * pix_ang * (1.0 + 3.0 * ra)                     # pikselin yüzeydeki izinin kısa kenarı
    f_maj = f_min / cosg[an]                                    # uzun kenar
    foot = np.maximum(f_min, f_maj / _AN_TAPS)
    span = np.minimum(f_maj, f_min * _AN_TAPS)
    td = Da - _dot(Da, na)[:, None] * na                        # uzun kenarın yönü: bakış yönünün yüzeydeki izdüşümü
    td = td / np.maximum(np.sqrt(_dot(td, td)), 1e-12)[:, None]
    acc = np.zeros(len(an)) if gray else np.zeros((len(an), 3))
    cacc = np.zeros(len(an))
    for k_ in range(_AN_TAPS):
        o_ = ((k_ + 0.5) / _AN_TAPS - 0.5) * span
        cv = [] if cov_out is not None else None
        acc += _tex_sample(scene, tx, tw, tp, Pa + td * o_[:, None], na, Da, ta, da, ra, pix_ang, gray=gray, cov_out=cv, foot=foot)
        if cv:
            cacc += cv[0]
    out[an] = acc / _AN_TAPS
    if cov_out is not None:
        cov_all[an] = cacc / _AN_TAPS
        if getattr(tx, "once", False):
            cov_out.append(cov_all)
    return out


def _layer_val(scene, ly, kind, Pc, ng, Dh, tid, dist, rn, pix_ang, cov_out=None, aniso=True):
    """Tek katmanın değeri: kind="color" -> (n,3) doğrusal renk; "gray" -> (n,) 0..1 (ters çevirme uygulanmış)."""
    gray = kind != "color"
    if not ly["proc"]:
        if aniso:
            v = _tex_aniso(scene, ly, Pc, ng, Dh, tid, dist, rn, pix_ang, gray, cov_out)
        else:
            v = _tex_sample(scene, ly["tx"], ly["tw"], ly["tp"], Pc, ng, Dh, tid, dist, rn, pix_ang, gray=gray, cov_out=cov_out)
    else:
        tp = ly["tp"]
        Q, nl_, hext = _tex_space(scene, tp, Pc, ng, tid)
        sz = _proc_size(scene, ly, hext, len(Pc))
        cosg = np.maximum(np.abs(_dot(ng, Dh)), 0.2)
        foot = dist * pix_ang / cosg * (1.0 + 3.0 * rn)
        g = _proc_eval(ly["q"]["ptype"], Q / sz[:, None], ly["q"], foot / (sz * float(np.mean(tp["s"]))), nl_)
        v = g if gray else ly["c1"] + (ly["c2"] - ly["c1"]) * g[:, None]
    return (1.0 - v) if ly["inv"] else v


def _blend(res, v, mode, op):
    if mode == "normal":
        new = v
    elif mode == "add":
        new = res + v
    elif mode == "sub":
        new = res - v
    elif mode == "mul":
        new = res * v
    elif mode == "div":
        new = res / np.maximum(v, 1e-3)
    elif mode == "diff":
        new = np.abs(res - v)
    elif mode == "screen":
        new = 1.0 - (1.0 - res) * (1.0 - v)
    elif mode == "max":
        new = np.maximum(res, v)
    elif mode == "min":
        new = np.minimum(res, v)
    else:
        new = v
    return (1.0 - op) * res + op * new if op < 1.0 else new


def _stack(scene, layers, base, kind, ctx, aniso=True):
    """Katmanları alttan üste, blend moduyla yüzey değerinin (base) üzerine uygular. aniso=False: tek örnek (bump türevi)."""
    res = base
    for ly in layers:
        cov = [] if (not ly["proc"] and getattr(ly["tx"], "once", False)) else None
        val = _layer_val(scene, ly, kind, *ctx, cov_out=cov, aniso=aniso)
        new = _blend(res, val, ly["blend"], ly["op"])
        if cov:                                                   # "tek kez": görüntünün dışında katman etkisiz
            c_ = cov[0] if res.ndim == 1 else cov[0][:, None]
            new = res + (new - res) * c_
        res = new
    return res


_TETRA = np.array([[1.0, 1.0, 1.0], [1.0, -1.0, -1.0], [-1.0, 1.0, -1.0], [-1.0, -1.0, 1.0]])


BUMP_REL = 0.012      # kabartı yüksekliği = doku genişliği x BUMP_REL x bump_height (Cycles köprüsü de aynı formülü kullanır)
BUMP_STEP = 1.75      # türev adımı = doku texel'inin bu katı: ince gürültüyü süzer, kabartıyı yumuşatır (1.0 = eski davranış)


def _bump_normal(scene, layers, nrm, height, ctx, lo=0.0, hi=1.0):
    """Bump: katman yığınının yükseklik alanını dünya uzayında dört noktalı (tetrahedron) sonlu farkla türetip normali eğer.
    Adım, doku texel'i ile pikselin ayak izinden büyük olanıdır (uzakta bulanıklaşır, parıldama olmaz)."""
    Pc, ng, Dh, tid, dist, rn, pix_ang = ctx
    pix_ang = pix_ang * max(0.25, float(getattr(S, "BUMP_SOFT", 1.0)))    # bump süzme genişliği (piksel katı): büyüdükçe ince bump gürültüsü (benek) silinir
    n = len(Pc)
    cosg = np.maximum(np.abs(_dot(ng, Dh)), 0.2)
    foot = dist * pix_ang / cosg * (1.0 + 3.0 * rn)
    eps = np.full(n, np.inf)
    size_ref = np.zeros(n)
    for ly in layers:
        tp = ly["tp"]
        if ly["proc"]:
            _Q, _nl, hext = _tex_space(scene, tp, Pc, ng, tid)
            sz = _proc_size(scene, ly, hext, n) * float(np.mean(tp["s"]))
            eps = np.minimum(eps, sz / _bump_div(ly["q"]["ptype"], ly["q"]))
        else:
            sz = np.full(n, ly["tw"] * float(np.mean(tp["s"])))
            if tp.get("fit"):
                _Q, _nl, hext = _tex_space(scene, tp, Pc, ng, tid)
                if hext is not None:
                    sz = 2.0 * np.sort(hext, axis=1)[:, 1:].mean(1) * float(np.mean(tp["s"]))
            eps = np.minimum(eps, sz * ly["tx"].span / ly["tx"].w)
        size_ref += sz / len(layers)
    eps = np.maximum(eps * BUMP_STEP, 0.5 * foot)
    g = np.zeros((n, 3))
    zero = np.zeros(n)
    for sv in _TETRA:
        ctx2 = (Pc + eps[:, None] * sv, ng, Dh, tid, dist, rn, pix_ang)
        hv = _stack(scene, layers, zero, "gray", ctx2, aniso=False)   # bump: zaten iz boyunda sonlu fark
        if lo > 0.0 or hi < 1.0:                                 # seviyeler: lo altı düz, hi üstü tavan, arası yeniden ölçeklenir
            hv = np.clip((hv - lo) / max(hi - lo, 1e-3), 0.0, 1.0)
        g += sv * hv[:, None]
    g /= (4.0 * eps)[:, None]
    hrel = (height * BUMP_REL * size_ref)[:, None]               # kabartı yüksekliği: doku boyu x BUMP_REL x güç
    nb = nrm - hrel * (g - _dot(g, nrm)[:, None] * nrm)
    return nb / np.maximum(np.sqrt(_dot(nb, nb)), 1e-12)[:, None]


class _SkyEnv(object):
    """HDRI yokken gökyüzü renk geçişini (arka plan) ortam ışığı olarak sunar: envmap ortamının render'ın kullandığı
    yüzü (lookup / sh_light / levels / sun). Gökyüzü yalnız yüksekliğe (z) bağlı, dönme yok, güneş yok.
    sky(z) (n,1) z -> (n,3) doğrusal renk; render içindeki sky_lin (çağrı anında tanımlı olmalı)."""

    def __init__(self, sky):
        self.sky = sky
        self.sun = None
        self.levels = [np.zeros((32, 64, 3))]               # yalnız ışın sayısına göre bulanıklık düzeyi hesabında boyutu okunur
        self._tab = None

    def lookup(self, dirs, level=0.0, rot=0.0):
        return self.sky(np.asarray(dirs)[:, 2:3])

    def sh_light(self, nrm):
        """Engelsiz yüzeyin gökyüzünden aldığı ışık (kosinüs ağırlıklı yarım küre ortalaması); normalin z'sine göre tablo."""
        if self._tab is None:
            k = np.arange(256) + 0.5                          # sabit kosinüs ağırlıklı örnekler (Vogel deseni, z ekseni etrafında)
            r_, ph_ = np.sqrt(k / 256.0), k * 2.399963
            loc = np.stack([r_ * np.cos(ph_), r_ * np.sin(ph_), np.sqrt(1.0 - k / 256.0)], 1)
            zs = np.linspace(-1.0, 1.0, 33)
            tab = []
            for z in zs:                                      # normal (sqrt(1-z²), 0, z): yerel z -> normal, yerel x -> teğet
                s_ = np.sqrt(max(0.0, 1.0 - z * z))
                dz = loc[:, 2] * z - loc[:, 0] * s_          # örnek yönünün dünya z'si
                tab.append(self.sky(dz[:, None]).mean(0))
            self._tab = (zs, np.array(tab))
        zs, tab = self._tab
        nz = np.clip(np.asarray(nrm)[:, 2], -1.0, 1.0)
        return np.stack([np.interp(nz, zs, tab[:, c]) for c in range(3)], 1)


def render(scene, cam, w, h, shadows=True, progress=None, tile=16, brute=False, tick=None, stage=None, settings=None):
    """Tek kare render (parametreler: `_render`). Ayarlar başta bir kez kopyalanır, render bitene dek değişmez.
    settings: hazır ayar kopyası (activeset.snapshot); None = `settings` modülünün şu anki değerleri."""
    with _aset.use(settings if settings is not None else _aset.snapshot()):
        return _render(scene, cam, w, h, shadows, progress, tile, brute, tick, stage)


def _render(scene, cam, w, h, shadows=True, progress=None, tile=16, brute=False, tick=None, stage=None):
    """
    cam: dict(pos, fwd, up, persp=bool, size=float)
         persp ise size = dikey bakış açısı (radyan), değilse ortografik görünüm yüksekliği.
    progress(img, rows_done): her bantta çağrılır; False dönerse iptal.
    tick(): uzun döngülerde ~0.15 sn'de bir çağrılır (arayüzü canlı tutmak için); False dönerse
            _Cancelled fırlatılır. stage(mesaj): aşama bildirimi.
    brute=True: eleme yok, her ışın tüm üçgenlerle test edilir (yalnız doğrulama için).
    Ayarlar (modül düzeyi): GLASS (saydamlık), REFLECT_GLASS (cam yansıması), REFLECT_SURF (opak yüzey
    yansıması), BOUNCES (en çok yansıma sayısı).
    Döner: (h, w, 3) uint8 ya da iptal edilirse None.
    """
    tk = _Ticker(tick)
    say = stage if stage is not None else (lambda s: None)
    pos = np.asarray(cam["pos"], dtype=np.float64) - scene.center
    right, up, fwd = camera_basis(np.asarray(cam["fwd"], float), np.asarray(cam["up"], float))
    persp = bool(cam["persp"])
    aspect = float(w) / float(h)
    # Coin'de heightAngle/height küçük kenara uygulanır
    base = (np.tan(cam["size"] / 2.0) if persp else cam["size"] / 2.0)
    if aspect >= 1.0:
        half_y, half_x = base, base * aspect
    else:
        half_x, half_y = base, base / aspect

    env = None
    try:
        env = envmap.get_env(S)
    except Exception:
        env = None
    sky_on = env is None and float(getattr(S, "SKY_LIGHT", 0.0)) > 0.0
    if sky_on:                                               # HDRI yokken gökyüzü renk geçişi dolgu ışığı (ortam yolunu kullanır)
        env = _SkyEnv(lambda z: sky_lin(z))                  # sky_lin aşağıda tanımlanır; çağrı render sırasında
    env_i = (float(S.SKY_LIGHT) if sky_on else float(S.ENV_INTENSITY)) if env is not None else 0.0
    env_rot = float(S.ENV_ROT)
    env_light = env is not None and (sky_on or bool(S.ENV_LIGHT))
    env_bg = env is not None and not sky_on and bool(S.ENV_BACKGROUND)     # gökyüzü zaten arka planda çiziliyor
    env_refl = env is not None and not sky_on and bool(S.ENV_REFLECT)
    keep_lights = sky_on or bool(S.ENV_KEEP_LIGHTS)         # gökyüzü ışığı dolgudur: sahne ışıkları ve ortam ışığı kalır
    lights = []                                              # (yön, doğrusal renk, güç, gölge?)
    soft_deg = []                                            # ışık başına yumuşak gölge açısı (derece; 0 = sert)
    aff = []                                                 # ışık başına (yüzeyi aydınlatır?, parlama verir?)
    lpos = []                                                # konumlu (Point/Spot) ışıkta ışık konumu (sahne içi), yönlüde None
    lsp = []                                                 # konumlu ışığın özellikleri (eksen, koni, sönme, yarıçap)
    flares = []                                              # lens flare kaynakları (postfx)
    _obj_l = getattr(S, "_OBJ_LIGHTS", None)                  # ışık nesneleri (lightobj.apply_to_settings); None = panelin klasik ışıkları
    _src = list(_obj_l) if _obj_l is not None else list(S.LIGHTS)[:3]
    for lt in ([] if (env_light and not keep_lights and _obj_l is None) else _src[:16]):
        if not lt.get("on", True) or float(lt["power"]) <= 0.0:
            continue
        lp_, ls_ = None, None
        if lt.get("kind") in ("point", "spot"):
            lp_ = np.array(lt["wpos"], dtype=np.float64) - scene.center
            Ld = np.array([0.0, 0.0, 1.0])                       # yer tutucu: konumlu ışıkta yön noktaya göre hesaplanır
            ax_ = _norm(np.array(lt.get("axis", (0.0, 0.0, -1.0)), dtype=np.float64))
            half_ = np.radians(max(0.5, min(float(lt.get("cone", 45.0)), 178.0)) / 2.0)
            in_ = max(0.0, half_ - np.radians(max(0.0, float(lt.get("edge", 10.0)))))
            ls_ = dict(spot=lt.get("kind") == "spot", axis=ax_, co=float(np.cos(half_)), ci=float(np.cos(in_)),
                       fall=str(lt.get("falloff", "inverse_square")),
                       ref=(float(lt.get("ref", 0.0)) if float(lt.get("ref", 0.0)) > 0.0 else max(1e-6, float(np.linalg.norm(lp_)))),   # 0 = otomatik: ışığın sahne merkezine uzaklığı
                       rad=max(0.0, float(lt.get("radius", 0.0))),
                       samples=int(lt["samples"]) if lt.get("samples") else None)
        elif "wdir" in lt:
            Ld = _norm(np.array(lt["wdir"], dtype=np.float64))   # ışık nesnesi: dünya uzayında ışığa doğru yön
        elif "dir" in lt:
            # FreeCAD'in ışık yönü: kamera uzayında, ışığın GİTTİĞİ yön (x sağ, y yukarı, z gözlemciye doğru)
            dx, dy, dz = lt["dir"]
            Ld = _norm(-dx * right - dy * up + dz * fwd)
        else:
            hh, vv = np.radians(float(lt["h"])), np.radians(float(lt["v"]))
            Ld = _norm(-fwd * (np.cos(vv) * np.cos(hh)) + right * (np.cos(vv) * np.sin(hh)) + up * np.sin(vv))
        lights.append((Ld, np.array(lt["color"], dtype=np.float64) ** 2.2, float(lt["power"]),
                       bool(lt.get("shadow", False)) and shadows))
        soft_deg.append(0.0 if lp_ is not None else float(lt.get("soft", S.SOFT_SHADOW)))
        aff.append((1.0 if lt.get("diffuse", True) else 0.0, 1.0 if lt.get("spec", True) else 0.0))
        lpos.append(lp_)
        lsp.append(ls_)
        if lt.get("flare") is not None:                      # lens flare (render sonrası): ışık nesnesinin flare ayarları
            flares.append(dict(name=str(lt.get("oname", lt.get("name", ""))), P=lp_, dir=None if lp_ is not None else Ld,
                               col=np.array(lt["color"], dtype=np.float64) ** 2.2, power=float(lt["power"]),
                               params=dict(lt["flare"]),
                               spot=((ls_["axis"], ls_["co"], ls_["ci"]) if (ls_ is not None and ls_["spot"]) else None),
                               radius=(ls_["rad"] if ls_ is not None else 0.0), soft=float(lt.get("soft", 0.5))))
    if env_light and bool(S.ENV_SUN) and env.sun is not None:
        sd = env.sun["dir"]
        a_ = np.radians(env_rot)                              # harita dönüşü: lookup'taki boylam kaymasıyla uyumlu
        c_, s_ = np.cos(a_), np.sin(a_)
        sd = np.array([c_ * sd[0] - s_ * sd[1], s_ * sd[0] + c_ * sd[1], sd[2]])
        lights.append((_norm(sd), np.maximum(env.sun["power"], 0.0) * env_i, 1.0, shadows))
        flares.append(dict(name=_postfx.SUN_NAME, P=None, dir=_norm(sd), col=np.maximum(env.sun["power"], 0.0), power=1.0,
                           params=_postfx.sun_params(), spot=None, radius=0.0, soft=float(S.SOFT_SHADOW)))
        soft_deg.append(float(S.SOFT_SHADOW))
        aff.append((1.0, 1.0))
        lpos.append(None)
        lsp.append(None)
    soft_fast = str(S.SOFT_METHOD) != "sampled"
    soft_on = shadows and any(lt[3] and soft_deg[i_] > 0.0 for i_, lt in enumerate(lights)) and (soft_fast or scene.count <= int(S.SOFT_MAX_TRIS))
    sample_dirs = {}                                         # ışık -> gölge örnek yönleri (0 = merkez); yumuşak gölgede ışık diski üzerinde
    for li_, lt_ in enumerate(lights):
        Ld_ = lt_[0]
        if lpos[li_] is not None:                            # konumlu ışık: örnekler ışık konumları (yarıçaplı kürenin içi)
            R_ = lsp[li_]["rad"]
            K_ = max(4, min(128, int(lsp[li_]["samples"] or S.SOFT_SAMPLES)))      # ışığın kendi örnek sayısı (yoksa genel ayar)
            if bool(getattr(S, "QUICK_PASS", False)):
                K_ = min(K_, 8)                                   # Hızlı Render kaba önizlemesi
            if not lt_[3] or R_ <= 0.0:
                sample_dirs[li_] = [lpos[li_]]
            else:
                ps_ = [lpos[li_]]
                for i_ in range(K_ - 1):                     # Fibonacci küresi (yüzeye yakın, içine doğru değişen yarıçap)
                    zz_ = 1.0 - 2.0 * (i_ + 0.5) / (K_ - 1)
                    rr_ = np.sqrt(max(0.0, 1.0 - zz_ * zz_))
                    th_ = i_ * 2.399963 + 0.7 * li_
                    kk_ = R_ * (0.55 + 0.45 * ((i_ * 0.618034) % 1.0))
                    ps_.append(lpos[li_] + kk_ * np.array([rr_ * np.cos(th_), rr_ * np.sin(th_), zz_]))
                sample_dirs[li_] = ps_
            continue
        if not (soft_on and lt_[3] and soft_deg[li_] > 0.0) or soft_fast:
            sample_dirs[li_] = [Ld_]
            continue
        K_ = max(4, min(48, int(S.SOFT_SAMPLES)))
        tn_ = np.tan(np.radians(min(soft_deg[li_], 30.0))) * max(0.1, float(S.SOFT_SCALE))
        u_ = np.cross(Ld_, np.array([0.0, 0.0, 1.0]) if abs(Ld_[2]) < 0.9 else np.array([1.0, 0.0, 0.0]))
        u_ = u_ / np.linalg.norm(u_)
        v_ = np.cross(Ld_, u_)
        ph_ = 0.7 * (li_ + 1)
        ds_ = [Ld_]
        for i_ in range(8):                                  # 8 sınır örneği: önce bunlar sınanır (hepsi aynıysa piksel yarı gölgede değildir)
            th_ = 2 * np.pi * i_ / 8.0 + ph_
            ds_.append(_norm(Ld_ + u_ * tn_ * np.cos(th_) + v_ * tn_ * np.sin(th_)))
        for i_ in range(max(0, K_ - 9)):                     # kalanı: Vogel (altın açı) deseniyle diskin içi
            rr_ = tn_ * np.sqrt((i_ + 0.5) / max(K_ - 9, 1)) * 0.92
            th_ = i_ * 2.399963 + ph_
            ds_.append(_norm(Ld_ + u_ * rr_ * np.cos(th_) + v_ * rr_ * np.sin(th_)))
        sample_dirs[li_] = ds_
    amb = float(S.AMBIENT) * np.array(S.AMBIENT_COLOR, dtype=np.float64) ** 2.2
    if env_light and not keep_lights:
        amb = amb * 0.0                                      # gökyüzü ışığı ortam terimini değiştirir ("sahne ışıkları kalsın" ise ortam ışığı da dolgu olarak kalır)
    eps = scene.diag * 1e-5

    alpha_t = scene.alpha if S.GLASS else np.ones(scene.count)   # 1 = opak
    refl_on = bool(S.REFLECTIONS)
    r_glass = float(S.REFLECT_GLASS) if (S.GLASS and refl_on) else 0.0
    r_surf = float(S.REFLECT_SURF) if refl_on else 0.0
    bounces = int(S.BOUNCES)
    has_glass = bool((alpha_t < 0.999).any())   # (kanal dokusuyla saydamlık eklenirse aşağıda güncellenir)
    ior = float(min(max(S.IOR, 1.0), 4.0)) if S.REFRACTION else 1.0
    # malzeme tabloları (indeks 0 = malzemesiz üçgen/zemin -> genel ayarlar)
    mt_ = list(scene.mtable)
    f_mat = None                                              # sanal zeminin Surface malzemesi (varsa tablonun sonuna eklenir)
    if bool(S.FLOOR) and str(getattr(S, "FLOOR_MATERIAL", "") or ""):
        try:
            from .materials import get as _mget
            f_mat = _mget(str(S.FLOOR_MATERIAL))
        except Exception:
            f_mat = None
        if f_mat is not None:
            mt_.append(f_mat)
    f_mid = len(mt_) if f_mat is not None else 0
    dif_tab = np.array([1.0] + [m["diffuse"] for m in mt_])
    spec_tab = np.array([float(S.SPEC)] + [m["spec"] for m in mt_])
    shin_tab = np.array([float(S.SHININESS)] + [_shin(m["gloss"]) for m in mt_])
    metal_tab = np.array([0.0] + [m["metal"] for m in mt_])
    refl_tab = np.array([r_surf] + [m["refl"] if refl_on else 0.0 for m in mt_])
    ior_tab = np.array([ior] + [m["ior"] if S.REFRACTION else 1.0 for m in mt_])
    lum_tab = np.array([0.0] + [m["lum"] for m in mt_])
    coat_tab = np.array([0.0] + [float(m.get("coat", 0.0)) for m in mt_])          # vernik (clearcoat)
    absorb_tab = np.array([0.0] + [float(m.get("absorb", 0.0)) for m in mt_])      # cam emilimi
    has_mat = len(mt_) > 0
    trans_tab = np.array([0.0] + [float(m.get("tint", 0.0)) for m in mt_])         # iç renk: geçen ışık yüzey rengine boyanır
    trans_on = has_mat and bool(S.GLASS) and float(trans_tab.max()) > 0.0
    tint_on = has_mat and (float(metal_tab.max()) > 0.0 or trans_on)
    coat_on = has_mat and float(coat_tab.max()) > 0.0
    absorb_on = has_mat and bool(S.GLASS) and float(absorb_tab.max()) > 0.0
    # doku katmanları: malzeme indeksi (1 tabanlı, mid ile aynı) -> {kanal: [hazır katman, ...]} (alttan üste)
    ch_mats = {}
    for i_, m_ in enumerate(mt_):
        pl_ = _prep_layers(m_, scene)
        if pl_:
            ch_mats[i_ + 1] = pl_
    gloss_tab = np.array([0.28] + [m["gloss"] for m in mt_])
    ch_refl = any(("refl" in d_) for d_ in ch_mats.values())
    ch_tr = any(("transp" in d_) for d_ in ch_mats.values())
    if any(not ly_["tp"]["world"] for d_ in ch_mats.values() for ls_ in d_.values() for ly_ in ls_):
        scene.obj_bounds()                                    # çatallanmadan önce hesapla (işçiler paylaşır)
    pix_ang_g = 2.0 * half_y / max(h, 1)                       # bir pikselin açısı (ortografikte uzunluğu); dikey görüntüde half_y = base / aspect
    has_glass = has_glass or ch_tr
    refr = bool(S.GLASS and has_glass and float(ior_tab.max()) > 1.0005)   # kırılma: Snell yasası, çıkışta tam iç yansıma
    f_on = bool(S.FLOOR)
    f_alpha = float(min(max(S.FLOOR_OPACITY, 0.0), 1.0))
    f_refl = float(min(max(S.FLOOR_REFLECT, 0.0), 1.0))
    if f_mat is not None and refl_on:
        f_refl = max(f_refl, float(f_mat["refl"]))             # malzemenin yansıması zemine de uygulanır
    if f_on and f_alpha <= S.INVISIBLE_ALPHA:
        f_on = False                                           # görünmez zemin
    has_glass = has_glass or ch_tr
    secondary = has_glass or ch_refl or r_surf > 0.0 or float(refl_tab.max()) > 0.0 or (refl_on and coat_on) or (f_on and (f_refl > 0.0 or f_alpha < 0.999))
    if f_on and f_refl > 0.0:
        bounces = max(bounces, 1)                              # zemin yansıması en az 1 sekme ister
    fid = scene.count                                          # zeminin 'üçgen' numarası (hızlandırıcılara girmez)
    if f_on:
        zc = scene.__dict__.setdefault("_cache", {})
        if "zmin" not in zc:
            zc["zmin"] = float(scene.tri[:, :, 2].min())
        zmin_c = zc["zmin"]
        z_floor = zmin_c + float(S.FLOOR_OFFSET)
        f_col = np.array(f_mat["color"] if (f_mat is not None and f_mat["color"] is not None) else S.FLOOR_COLOR, dtype=np.float64)
        n_ext = np.concatenate([scene.n_unit, [[0.0, 0.0, 1.0]]])
        mid_ext = np.concatenate([scene.mid, [f_mid]])
        col_ext = np.concatenate([scene.colors, [f_col]])
        alpha_ext = np.concatenate([alpha_t, [f_alpha]])
        f_rad2 = (float(S.FLOOR_RADIUS) * scene.diag) ** 2
        cam_dist = float(max((-pos) @ fwd, 0.0))             # kameradan sahne merkezine derinlik
        ftex = load_texture(S.FLOOR_TEXTURE)                  # None = düz renk
        if ftex is not None:
            tex_w = float(S.FLOOR_TEX_SCALE) if S.FLOOR_TEX_SCALE > 0 else ftex.rel * scene.diag
            tex_w = max(tex_w, 1e-6 * scene.diag)
            texel = tex_w / ftex.base_w                      # düzey-0 bir texel'in zemindeki uzunluğu
            pix_ang = 2.0 * half_y / h                        # bir pikselin kapladığı açı (ortografikte uzunluk)
    else:
        n_ext, col_ext, alpha_ext = scene.n_unit, scene.colors, alpha_t
        mid_ext = scene.mid

    # Ortografik kamerada FreeCAD, kamera konumunun "arkasındaki" nesneleri de gösterir.
    # Bu yüzden ışın başlangıcını tüm sahnenin gerisine çekiyoruz (izdüşüm değişmez).
    zmin = float((scene.tri @ fwd).min() - pos @ fwd)
    o_ortho = pos - fwd * (max(0.0, -zmin) + 0.05 * scene.diag)
    if f_on and not persp and fwd[2] < -1e-6:
        # eğik ortografik kamerada ışın başlangıç düzlemi zemin düzleminin altına inebilir (köşede zemin kaybolurdu):
        # düzlemi, bütün başlangıç noktaları zeminin üstünde kalana dek geri çek
        zlo = min((o_ortho + right * sx_ * half_x + up * sy_ * half_y)[2] for sx_ in (-1.0, 1.0) for sy_ in (-1.0, 1.0))
        need = z_floor + 0.05 * scene.diag - zlo
        if need > 0.0:
            o_ortho = o_ortho - fwd * (need / -fwd[2])

    vn = None                                                  # köşe normalleri (yumuşak gölgeleme)
    if S.SMOOTH and 0 < scene.count <= S.SMOOTH_MAX_TRIS:
        zc2 = scene.__dict__.setdefault("_cache", {})
        vkey = ("vn", float(S.SMOOTH_ANGLE))
        if vkey not in zc2:
            say(T("yüzey normalleri yumuşatılıyor..."))
            zc2[vkey] = scene.smooth_normals(S.SMOOTH_ANGLE)
        vn = zc2[vkey]

    say(T("üçgenler ekran karolarına dağıtılıyor (%d üçgen)...") % scene.count)
    cache = scene.__dict__.setdefault("_cache", {})
    bkey = ("bins", pos.tobytes(), right.tobytes(), up.tobytes(), fwd.tobytes(), persp,
            float(half_x), float(half_y), int(w), int(h), int(tile))
    nx = (w + tile - 1) // tile
    ny = (h + tile - 1) // tile
    raster = not brute                                     # birincil ışınlar: görünürlük tamponu (z-buffer benzeri), tüm üçgenleri taramaz
    if raster:
        if scene.count > 0:
            from . import nbtrace as _nbt
            _nbt.warm_primary(scene)                       # çekirdekler fork'tan önce hazır olsun
        if cache.get("box_key") != bkey:
            cache.pop("boxes", None)
            cache["boxes"] = _screen_boxes(scene, pos, right, up, fwd, persp, half_x, half_y, w, h)
            cache["box_key"] = bkey
        boxes = cache["boxes"]
    # Kamera/ışık aynı kaldıysa önceki render'ın ön hesapları (ekran karoları, gölge ızgarası, küme ağacı)
    # sahne nesnesinde saklanır ve yeniden kullanılır; yalnız ışık/kalite ayarı değişince hesap tekrarlanmaz.
    # Ekran karoları yalnız cam/yansıma ışınlarının "birincil doğrultuda" ilerleyen kolları için gerekir.
    if secondary or brute:
        if cache.get("bins_key") == bkey:
            nx, ny, offs, sids, always = cache["bins"]
        else:
            cache.pop("bins", None)
            nx, ny, offs, sids, always = _screen_bins(scene, pos, right, up, fwd, persp,
                                                      half_x, half_y, w, h, tile)
            cache["bins_key"], cache["bins"] = bkey, (nx, ny, offs, sids, always)
    else:
        offs = sids = always = None
    tk()
    allids = np.arange(scene.count)
    # ön ışınlar için üçgen başına kamera derinliği alt sınırı (ön-arka sıralı erken çıkış)
    scene._sort_ctx = (pos, fwd)
    if (secondary or brute) and cache.get("smin_key") != bkey[:5]:
        cache["smin"] = ((scene.tri - pos) @ fwd).min(1)
        cache["smin_key"] = bkey[:5]
    smin = cache.get("smin")
    grids = {}
    if shadows and not brute and any(lt[3] for lt in lights):
        say(T("gölge ızgaraları hazırlanıyor..."))
        op_ids = np.nonzero(alpha_t >= 0.5)[0]
        gl_ids = np.nonzero(alpha_t < 0.5)[0]
        G_sh = int(S.SHADOW_GRID)
        if G_sh <= 0:       # çok seviyeli ızgara: en ince seviye üçgen boyutuna yakın olsun (2,8 M üçgende 2048)
            G_sh = int(min(2048, max(64, 2 ** round(np.log2(max(np.sqrt(scene.count) * 1.5, 1.0))))))
        gcache = cache.setdefault("grids", {})
        if len(gcache) > 160:
            gcache.clear()
        for li, lt in enumerate(lights):
            if lt[3] and lpos[li] is None:
                for si, dsi in enumerate(sample_dirs[li]):
                    gk = (dsi.tobytes(), bool(S.GLASS), G_sh)
                    if gk not in gcache:
                        gcache[gk] = (_LightGrid(scene, dsi, G_sh, op_ids) if len(op_ids) else None,
                                      _LightGrid(scene, dsi, G_sh, gl_ids) if len(gl_ids) else None)
                    grids[(li, si)] = gcache[gk]
    clusters = None
    ao_on = bool(S.AO) and not brute and scene.count > 0 and int(S.AO_SAMPLES) > 0 and float(S.AO_STRENGTH) > 0.0
    env_vis = env_light and not brute and scene.count > 0 and int(S.ENV_SAMPLES) > 0
    gi_on = bool(S.GI) and not brute and scene.count > 0 and int(S.GI_SAMPLES) > 0 and float(S.GI_STRENGTH) > 0.0
    ao_on = ao_on or env_vis or gi_on
    pos_shadow = shadows and not brute and scene.count > 0 and any(lt[3] and lpos[i_] is not None for i_, lt in enumerate(lights))
    if (secondary or ao_on or pos_shadow) and not brute:
        say(T("yansıma/saydamlık hızlandırıcısı hazırlanıyor..."))
        if "clusters" not in cache:
            cache["clusters"] = _Clusters(scene)
        clusters = cache["clusters"]
        from . import nbtrace
        nbtrace.warm(scene, clusters)               # numba çekirdeği fork'tan önce hazır olsun (çocuk süreçler miras alır)
    if clusters is not None and scene.count > 0:
        # konumlu ışığın boyu (yumuşak gölge küresi) duvarın / döşemenin içinden geçmesin: ışık merkezinden her yöne ışın atılır,
        # en yakın yüzeye uzaklığın %80'ine kadar küçültülür. Yoksa duvara yakın büyük yarıçaplı ışığın gölge örnekleri
        # duvarın öbür yüzüne düşer ve ışık kalın duvarı / döşemeyi geçip yan odayı aydınlatır.
        _K = 96
        _k = np.arange(_K) + 0.5
        _z = 1.0 - 2.0 * _k / _K
        _r = np.sqrt(np.maximum(0.0, 1.0 - _z * _z))
        _th = _k * 2.399963
        _dirs = np.stack([_r * np.cos(_th), _r * np.sin(_th), _z], 1)
        for li_ in range(len(lights)):
            if lpos[li_] is None or len(sample_dirs.get(li_, ())) <= 1:
                continue
            R_ = float(lsp[li_]["rad"])
            if R_ <= 0.0:
                continue
            t_, i_ = _closest_general(scene, clusters, np.tile(lpos[li_], (_K, 1)), _dirs, tk, R_ * 1.25)
            t_, i_ = np.asarray(t_), np.asarray(i_)
            hitd = t_[(i_ >= 0) & (t_ < R_ * 1.25)]
            if f_on:                                                   # sanal zemin de bir yüzeydir
                dzf = lpos[li_][2] - z_floor
                if dzf > 0:
                    hitd = np.concatenate([hitd, [dzf]])
            if len(hitd):
                k_ = min(1.0, 0.8 * float(hitd.min()) / R_)
                if k_ < 1.0:
                    sample_dirs[li_] = [lpos[li_] + (q_ - lpos[li_]) * k_ for q_ in sample_dirs[li_]]
                    lsp[li_]["rad"] = R_ * k_
    say(T("ışınlar izleniyor..."))

    top, bot = np.array(S.BG_TOP), np.array(S.BG_BOTTOM)
    nthr = int(S.THREADS) if int(S.THREADS) > 0 else min(os.cpu_count() or 1, 8)
    nthr = max(1, nthr)
    # Linux'ta ayrı süreçler (fork): Python'un GIL kilidi iş parçacıklarını çekirdekleri doyurmaktan alıkoyuyor.
    # Çıktı görüntüsü ortak bellekte durur, çocuk süreçler doğrudan içine yazar.
    # GPU hızlandırıcı açıkken iş parçacıkları: OpenCL bağlamı fork ile güvenli değil (GPU çağrıları zaten sıraya girer)
    from . import clgpu
    gpu_on = clgpu.mode() is not None and clgpu.available()
    # Küçük render'da çatallama kazanç değil kayıp: her çocuk büyük FreeCAD sürecini kopyalar, bu sabit maliyet
    # render'ın kendisini geçer (96 px: fork 2,3 sn / iş parçacığı 0,5 sn). Numba çekirdekleri nogil olduğundan
    # iş parçacıkları da çekirdekleri doyurur. Ölçüm (Test_Ev_Bahce, 138 bin üçgen, AO+GI açık): 30 bin px'de
    # iş parçacığı 1,8 kat hızlı, 120 bin px'de 1,15 kat, 235 bin px'de başa baş, 480 bin px'de fork 1,18 kat
    # hızlı. Eşik ölçülen geçiş noktasının altına kurulur; iki yol da bit bit aynı görüntüyü verir.
    use_proc = (nthr > 1 and str(S.PARALLEL) != "thread" and hasattr(os, "fork")
                and sys.platform.startswith("linux") and not gpu_on and w * h > 120000)
    if use_proc:
        try:
            import mmap
            img_buf = mmap.mmap(-1, h * w * 3 * 8)
            img = np.frombuffer(img_buf, dtype=np.float64).reshape(h, w, 3)
        except Exception:
            use_proc = False
    if not use_proc:
        img = np.zeros((h, w, 3), dtype=np.float64)
    sky_w = max(1e-3, float(S.SKY_HORIZON))
    from . import skygrad as _skygrad
    sky_keys = _skygrad.norm_keys(getattr(S, "SKY_GRADIENT", None))
    sky_smooth = "linear" if str(getattr(S, "SKY_SMOOTH", "hermite")) == "linear" else "hermite"

    def sky_lin(z):
        """Arka plan rengi (doğrusal) bakış yönünün yüksekliğine göre: ufuk rengi (BG_BOTTOM) yalnız ufkun hemen
        üstünde ince bir bant, yukarısı üst renk. Eskiden ekranın üstünden altına doğrusal geçişti; ufuk rengi
        görüntünün yarısına yayılıyordu (gece sahnesinde gökyüzünün yarısı kırmızı/beyaz)."""
        if sky_keys:                                        # panelin renk geçişi (anahtarlar: 0 = ufuk, 1 = tepe)
            return _skygrad.sky_srgb(sky_keys, z[..., 0], sky_smooth) ** 2.2
        wb = np.exp(-np.clip(z, 0.0, None) / sky_w)
        return (top * (1.0 - wb) + bot * wb) ** 2.2
    # sis: zemin uzakta ufkun biraz üstündeki gökyüzü rengine karışır (gece koyu kalır; ufuk parıltısı zemine taşmaz)
    hz_l = env.horizon * env_i if (env is not None and env_bg) else sky_lin(np.array([[sky_w]]))[0]

    def prim_rays(px, py, sx, sy):
        """Birincil ışınlar: piksel (px,py) içindeki (sx,sy) konumundan. Döner O ((3,) ya da (n,3)), D (n,3)."""
        X = (((px + sx) / w) * 2.0 - 1.0)[:, None] * half_x
        Y = (1.0 - ((py + sy) / h) * 2.0)[:, None] * half_y
        if persp:
            return pos, _norm(fwd + right * X + up * Y)
        return o_ortho + right * X + up * Y, np.tile(fwd, (len(px), 1))

    def mkbuf(dtype, fill):
        """(h, w) tampon; fork kullanılacaksa süreçler arası ortak bellekte."""
        if use_proc:
            import mmap
            b_ = mmap.mmap(-1, h * w * np.dtype(dtype).itemsize)
            a_ = np.frombuffer(b_, dtype=dtype).reshape(h, w)
            a_[:] = fill
            bufs_keep.append(b_)
            return a_
        return np.full((h, w), fill, dtype=dtype)

    bufs_keep = []
    vis = {}                                                   # (sx, sy) -> (t tamponu, üçgen tamponu)
    if raster:
        vis[(0.5, 0.5)] = (mkbuf(np.float64, np.inf), mkbuf(np.int64, -1))
    ao_on = ao_on and raster
    gi_on = gi_on and ao_on
    if gi_on:
        amb = amb * max(0.0, float(S.GI_AMBIENT))               # dolaylı ışık sabit ortam dolgusunun yerini kısmen alır (çift sayım olmasın)
    ss_lights = [li_ for li_, lt_ in enumerate(lights) if lt_[3] and soft_deg[li_] > 0.0] if (soft_on and soft_fast and raster) else []
    ss_on = bool(ss_lights)
    # noktasal ışıkların çok örnekli yumuşak gölgesi: ışık görünürlüğü önce piksel tamponuna yazılır, geometri rehberli süzgeçten geçer
    pv_lights = [li_ for li_ in range(len(lights)) if (lights[li_][3] and lpos[li_] is not None and len(sample_dirs[li_]) > 1)] \
        if (bool(getattr(S, "SHADOW_FILTER", True)) and shadows and raster) else []
    pv_on = bool(pv_lights)
    pre_on = ao_on or ss_on or pv_on                           # görünürlük tamponu en baştan çıkarılsın
    oid_ext = np.concatenate([scene.oid, [-2]]) if f_on else scene.oid
    if ss_on or pv_on:
        ss_buf = {li_: mkbuf(np.float64, 1.0) for li_ in ss_lights + pv_lights}     # son ışık görünürlüğü
        ss_v0 = {li_: mkbuf(np.float64, 1.0) for li_ in ss_lights}      # sert gölge maskesi
        ss_T = {li_: mkbuf(np.float64, 0.0) for li_ in ss_lights}       # engel mesafesi
        ss_N = {li_: mkbuf(np.float64, 0.0) for li_ in ss_lights + pv_lights}       # n.L
        ss_oid = mkbuf(np.int64, -3)
        ss_dep = mkbuf(np.float64, 0.0)                                  # birincil isabet derinliği (yüzey parçalarını ayırmak için)
        ss_foot = mkbuf(np.float64, 1.0)
        pv_raw = {li_: mkbuf(np.float64, 1.0) for li_ in pv_lights}      # süzülmemiş çok örnekli görünürlük
        pv_vi = mkbuf(np.int64, -1) if pv_on else None                   # zeminli birincil isabet üçgeni (süzgeç için)
    else:
        ss_buf = None
    dofp = cam.get("dof") if persp else None                   # alan derinliği: kamera nesnesinden (odak, diyafram); derinlik tamponu gerekir
    zbuf = mkbuf(np.float64, np.inf) if dofp else None
    ao_buf = mkbuf(np.float64, 0.0) if ao_on else None
    env_bufs = [mkbuf(np.float64, 0.0) for _ in range(3)] if (ao_on and env_vis) else None
    env_miss = mkbuf(np.bool_, False) if env_bufs is not None else None
    gi_bufs = [mkbuf(np.float64, 0.0) for _ in range(3)] if gi_on else None   # dolaylı ışık (RGB)
    # açıklık (GI'ın uzun ışınlarından): kapalı boşlukta (kutunun içi) ortam ve gölgesiz dolgu ışıkları kısılır;
    # AO'nun kısa erişimi büyük kapalı hacmi göremiyordu
    open_buf = mkbuf(np.float64, 1.0) if (gi_on and bool(getattr(S, "GI_CAVITY", True))) else None
    ao_have = mkbuf(np.float64, 0.0) if ao_on else None        # AO ışını atılan pikseller (kalanlar süzgeçle doldurulur)
    # süzgeç için zeminli birincil isabetler (görünürlük tamponunda zemin yok: zemin pikselleri süzgeçte sıfırlanıyordu)
    ao_vt = mkbuf(np.float64, np.inf) if (ao_on and f_on) else None
    ao_vi = mkbuf(np.int64, -1) if (ao_on and f_on) else None
    ao_step = max(1, int(S.AO_STEP))

    def lights_blocked(Pl, li, si=0, want_t=False):
        """Yüzey noktalarından li. ışığın si. örnek yönüne giden yol: 0 = açık, 1 = opak engel, 2 = cam engel."""
        Ld = sample_dirs[li][si]
        out = np.zeros(len(Pl), dtype=np.int8)
        if lpos[li] is not None:                                # konumlu ışık: noktadan ışık konumuna gölge ışını
            if si > 0:                                          # yumuşak gölge: örnek deseni her noktada rastgele döndürülür (basamaklanma yerine ince gürültü)
                off = Ld - lpos[li]
                hs_ = np.sin(Pl @ np.array([12.9898, 78.233, 37.719]) / max(scene.diag, 1e-9) * 1000.0) * 43758.5453
                ph_ = (hs_ - np.floor(hs_)) * (2.0 * np.pi)
                c_, s_ = np.cos(ph_), np.sin(ph_)
                Lq = np.stack([lpos[li][0] + c_ * off[0] - s_ * off[1], lpos[li][1] + s_ * off[0] + c_ * off[1],
                               np.full(len(Pl), lpos[li][2] + off[2])], 1)
            else:
                Lq = Ld
            dv = Lq - Pl
            dd = np.sqrt(_dot(dv, dv))
            Dn = dv / np.maximum(dd, 1e-12)[:, None]
            tmx = np.maximum(dd - eps * 2.0, 0.0)
            if brute:
                t_, i_ = _closest(scene, Pl, Dn, allids)
                hit = (i_ >= 0) & (t_ < tmx)
            else:
                t_, i_ = _closest_general(scene, clusters, Pl, Dn, tk, float(tmx.max()) if len(tmx) else 0.0)
                hit = (i_ >= 0) & (t_ < tmx)
            gl_ = hit & (alpha_t[np.maximum(i_, 0)] < 0.5) & bool(S.GLASS)
            out[hit] = 1
            out[gl_] = 2
            # en yakın engel camsa ışın camın ötesinde sürdürülür: arkasında opak bir engel (döşeme, kalın duvar) varsa
            # nokta tam gölgededir. Eskiden ilk isabet cam olunca yol "cam" sayılıyordu; pencere camından geçen gölge ışını
            # arkadaki döşemeyi görmüyor, ışık döşemenin üstündeki kata sızıyordu.
            gi_ = np.nonzero(gl_)[0]
            tcur = np.asarray(t_, dtype=np.float64)[gi_]              # şu ana dek ilerlenen uzaklık (ilk isabet t_ want_t için korunur)
            for _ in range(8):
                if not len(gi_):
                    break
                adv = tcur + eps * 2.0
                rem = tmx[gi_] - adv
                ok_ = rem > 0.0
                gi_, adv, rem = gi_[ok_], adv[ok_], rem[ok_]
                if not len(gi_):
                    break
                O2 = Pl[gi_] + Dn[gi_] * adv[:, None]
                if brute:
                    t2, i2 = _closest(scene, O2, Dn[gi_], allids)
                else:
                    t2, i2 = _closest_general(scene, clusters, O2, Dn[gi_], tk, float(rem.max()))
                t2, i2 = np.asarray(t2), np.asarray(i2)
                h2 = (i2 >= 0) & (t2 < rem)
                op2 = h2 & (alpha_t[np.maximum(i2, 0)] >= 0.5)
                out[gi_[op2]] = 1
                more = h2 & ~op2                                       # yine cam: bir sonraki isabete geç
                gi_, tcur = gi_[more], adv[more] + t2[more]
            return (out, np.where(hit, t_, np.inf)) if want_t else out
        Dg = np.broadcast_to(Ld, (len(Pl), 3))
        if brute:
            if S.GLASS and has_glass:
                oi = np.nonzero(alpha_t >= 0.5)[0]
                gi = np.nonzero(alpha_t < 0.5)[0]
            else:
                oi, gi = allids, np.zeros(0, dtype=np.int64)
            if len(gi):
                out[_any(scene, Pl, Dg, gi)] = 2
            if len(oi):
                out[_any(scene, Pl, Dg, oi)] = 1
            return (out, np.full(len(Pl), np.inf)) if want_t else out
        gop, ggl = grids.get((li, si), (None, None))
        tmn = np.full(len(Pl), np.inf) if want_t else None
        if ggl is not None:
            if want_t:
                o_, t_ = ggl.shadowed(scene, Pl, Ld, tk, True)
                out[o_] = 2
                tmn = np.minimum(tmn, t_)
            else:
                out[ggl.shadowed(scene, Pl, Ld, tk)] = 2
        if gop is not None:
            if want_t:
                o_, t_ = gop.shadowed(scene, Pl, Ld, tk, True)
                out[o_] = 1
                tmn = np.minimum(tmn, t_)
            else:
                out[gop.shadowed(scene, Pl, Ld, tk)] = 1
        return (out, tmn) if want_t else out

    def floor_apply(RO, RD, tb, ti):
        """Analitik zemin düzlemi: nesnelerden yakınsa tb/ti (yerinde) zemin isabetiyle değiştirilir."""
        dzz = RD[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            tf = (z_floor - RO[:, 2]) / dzz
        okf = (np.abs(dzz) > 1e-12) & (tf > eps) & (tf < tb)
        if okf.any():
            ix = np.nonzero(okf)[0]
            hx = RO[ix, :2] + RD[ix, :2] * tf[ix][:, None]
            far = (hx ** 2).sum(1) > f_rad2
            ix = ix[~far]
            tb[ix] = tf[ix]
            ti[ix] = fid

    def trace(px, py, sx, sy):
        """px,py: piksel koordinatları (n,), sx,sy: piksel içi konum (0..1). Döner doğrusal renk (n,3)."""
        n = len(px)
        O0, D0 = prim_rays(px, py, sx, sy)
        O0 = np.tile(O0, (n, 1)) if O0.ndim == 1 else O0
        vb = vis.get((sx, sy))
        cid = (py // tile) * nx + (px // tile)                 # her ışının ekran karosu
        acc = np.zeros((n, 3))

        # ışın listesi: piksel, başlangıç, yön, ağırlık, yansıma sayısı, birincil-doğrultu bayrağı
        pix = np.arange(n)
        RO, RD = O0, D0
        RW = np.ones(n)
        RN = np.zeros(n, dtype=np.int64)
        RP = np.ones(n, dtype=bool)
        RF = np.zeros(n, dtype=bool)                           # zeminden yansımış ışın mı
        RC = np.ones((n, 3)) if tint_on else None              # metal yansımasının rengi (yansıyan ışın yüzey rengine boyanır)
        RL = np.zeros(n)                                       # ortam haritası bulanıklık düzeyi (parlaklığı düşük yüzeyden yansıyan ışın)
        maxdepth = 1 if not secondary else (9 if refr else 6)
        for depth in range(maxdepth):
            m = len(pix)
            if m == 0:
                break
            tb = np.full(m, np.inf)
            ti = np.full(m, -1, dtype=np.int64)
            if depth == 0 and vb is not None:                  # birincil ışınlar: görünürlük tamponundan
                tb = vb[0][py, px].copy()
                ti = vb[1][py, px].copy()
            else:
                pm = np.nonzero(RP)[0]
                if len(pm):
                    cs = cid[pix[pm]]
                    order = np.argsort(cs, kind="stable")
                    pm, cs = pm[order], cs[order]
                    cuts = np.nonzero(np.diff(cs))[0] + 1
                    for sel in np.split(pm, cuts):
                        tk()
                        if brute:
                            ids = allids
                        else:
                            c = int(cid[pix[sel[0]]])
                            ids = sids[offs[c]:offs[c + 1]]
                            if len(always):
                                ids = np.concatenate((always, ids))
                            if len(ids) == 0:
                                continue
                        t_, i_ = _closest_sorted(scene, RO[sel], RD[sel], ids, smin)
                        tb[sel], ti[sel] = t_, i_
                gm = np.nonzero(~RP)[0]
                if len(gm):
                    if brute:
                        t_, i_ = _closest(scene, RO[gm], RD[gm], allids)
                    else:
                        t_, i_ = _closest_general(scene, clusters, RO[gm], RD[gm], tk)
                    tb[gm], ti[gm] = t_, i_

            if f_on:                                           # analitik zemin düzlemi: nesnelerden yakınsa onun yerine
                floor_apply(RO, RD, tb, ti)
            if zbuf is not None and depth == 0:                # DOF: birincil ışının derinliği (kamera ekseni boyunca)
                zbuf[py, px] = np.where(ti >= 0, tb, np.inf) * _dot(D0, fwd)

            miss = np.nonzero(ti < 0)[0]
            if len(miss):
                env_c = sky_lin(RD[miss][:, 2:3])            # birincil ışın da yansıma da aynı gökyüzünü görür
                if env is not None and (env_bg or env_refl):
                    em = (RP[miss] & env_bg) | (~RP[miss] & env_refl)
                    if em.any():
                        rad_ = env.lookup(RD[miss][em], RL[miss][em], env_rot)
                        rfl_ = ~RP[miss][em]                 # yansıyan/kırılan ışın: lamba pikselleri üst sınırlı (kenarda tek AA örneği pikseli beyaz nokta yapıyordu)
                        if rfl_.any():
                            lm_ = envmap._lum(rad_)
                            rad_[rfl_] *= np.minimum(envmap.REFL_CAP / np.maximum(lm_[rfl_], 1e-6), 1.0)[:, None]
                        env_c[em] = rad_ * env_i
                if f_on:
                    env_c = np.where(RF[miss][:, None], env_c * S.FLOOR_SKY_REFL, env_c)   # gökyüzü zeminde düz mavi ayna gibi durmasın
                _acc(acc, pix[miss], RW[miss][:, None] * env_c if RC is None else RW[miss][:, None] * RC[miss] * env_c)

            hi = np.nonzero(ti >= 0)[0]
            if len(hi) == 0:
                break
            tid = ti[hi]
            Dh = RD[hi]
            P = RO[hi] + Dh * tb[hi][:, None]
            ngeo = n_ext[tid].copy()                             # düzlemsel (yüz) normali, bakana dönük
            sgn = np.where(_dot(ngeo, Dh) > 0, -1.0, 1.0)
            ngeo *= sgn[:, None]
            nrm = ngeo                                           # gölgeleme normali
            Psh = P                                              # gölge ışını çıkış noktası
            if vn is not None:
                sm = np.nonzero(tid < scene.count)[0]
                if len(sm):
                    ts = tid[sm]
                    Ps = P[sm]
                    bu = np.clip(_dot(Ps, scene.A[ts]) - scene.v0A[ts], 0.0, 1.0)
                    bv = np.clip(_dot(Ps, scene.B[ts]) - scene.v0B[ts], 0.0, 1.0)
                    bw = np.clip(1.0 - bu - bv, 0.0, 1.0)
                    vns = vn[ts] * sgn[sm][:, None, None]            # bakan tarafa dönük köşe normalleri
                    nsm = bw[:, None] * vns[:, 0] + bu[:, None] * vns[:, 1] + bv[:, None] * vns[:, 2]
                    ln = np.sqrt(_dot(nsm, nsm))[:, None]
                    nrm = nrm.copy()
                    nrm[sm] = np.where(ln > 1e-12, nsm / np.maximum(ln, 1e-12), ngeo[sm])
                    # gölge terminatörü düzeltmesi (Estevez & Kulla): noktayı köşe teğet düzlemlerinin üstüne taşı
                    Vt = scene.tri[ts]
                    sh = np.zeros_like(Ps)
                    for k_, bk in ((0, bw), (1, bu), (2, bv)):
                        dk = np.minimum(0.0, ((Ps - Vt[:, k_]) * vns[:, k_]).sum(1))
                        sh -= (bk * dk)[:, None] * vns[:, k_]
                    Psh = P.copy()
                    Psh[sm] = Ps + sh
            albedo = col_ext[tid] ** 2.2                        # sRGB -> doğrusal
            if f_on and ftex is not None:
                isf0 = tid == fid
                if isf0.any():                                  # zemin dokusu: anizotropik süzme (eğik bakışta bulanıklaşmasın)
                    Pf = P[isf0] + scene.center
                    Df = Dh[isf0]
                    cosg = np.maximum(np.abs(Df[:, 2]), 0.05)
                    dist = tb[hi][isf0] if persp else np.ones(int(isf0.sum()))
                    f_min = dist * pix_ang * (1.0 + 3.0 * RN[hi][isf0])   # pikselin zemindeki izinin kısa kenarı
                    f_maj = f_min / cosg                         # uzun kenar: bakış yönünde, eğiklikle uzar
                    # mip düzeyi kısa kenara (en çok N_AN örnekle kapatılabilecek kadar) göre; uzun kenar boyunca N_AN örnek ortalanır
                    N_AN = 6
                    lod = np.log2(np.maximum(np.maximum(f_min, f_maj / N_AN) / texel, 1.0))
                    per = tex_w * ftex.span                      # bir tekrarın genişliği
                    hd = Df[:, :2]
                    hd = hd / np.maximum(np.sqrt((hd * hd).sum(1)), 1e-12)[:, None]   # uzun kenarın zemindeki yönü
                    span_ = np.minimum(f_maj, f_min * N_AN)      # örneklerin yayıldığı uzunluk
                    acc_f = np.zeros((len(Pf), 3))
                    for k_ in range(N_AN):
                        o_ = ((k_ + 0.5) / N_AN - 0.5) * span_
                        acc_f += ftex.sample((Pf[:, 0] + hd[:, 0] * o_) / per, (Pf[:, 1] + hd[:, 1] * o_) / (per * ftex.aspect), lod)
                    albedo[isf0] = acc_f / N_AN
            a = alpha_ext[tid]
            mt = mid_ext[tid]                                   # nokta başına malzeme indeksi
            dif_h = spec_h = shin_h = lum_h = refl_h = None
            if has_mat:                                         # nokta başına malzeme değerleri (doku katmanları üzerine yazar)
                dif_h, spec_h, shin_h, lum_h, refl_h = dif_tab[mt], spec_tab[mt], shin_tab[mt], lum_tab[mt], refl_tab[mt]
            if ch_mats and has_mat:                             # doku katmanları: UV'siz; izdüşüm ve yerleşim katman ayarlarından
                for k_, chd in ch_mats.items():
                    ix = np.nonzero(mt == k_)[0]
                    if len(ix) == 0:
                        continue
                    ctx = (P[ix], ngeo[ix], Dh[ix], tid[ix], tb[hi][ix] if persp else np.ones(len(ix)), RN[hi][ix], pix_ang_g)
                    for chn_, lys in chd.items():
                        if chn_ == "color":
                            albedo[ix] = np.maximum(_stack(scene, lys, albedo[ix], "color", ctx), 0.0)
                        elif chn_ == "bump":
                            bh = float(mt_[k_ - 1].get("bump_height", 1.0))
                            if bh <= 0.0:
                                continue
                            nb = _bump_normal(scene, lys, nrm[ix], bh, ctx, float(mt_[k_ - 1].get("bump_lo", 0.0)), float(mt_[k_ - 1].get("bump_hi", 1.0)))
                            if nrm is ngeo:
                                nrm = nrm.copy()
                            nrm[ix] = nb
                        elif chn_ == "diffuse":
                            dif_h[ix] = np.clip(_stack(scene, lys, dif_h[ix], "gray", ctx), 0.0, 1.5)
                        elif chn_ == "spec":
                            spec_h[ix] = np.clip(_stack(scene, lys, spec_h[ix], "gray", ctx), 0.0, 1.5)
                        elif chn_ == "gloss":
                            gl = np.clip(_stack(scene, lys, np.full(len(ix), gloss_tab[k_]), "gray", ctx), 0.0, 1.0)
                            shin_h[ix] = 2.0 + 600.0 * gl * gl
                        elif chn_ == "refl":
                            if refl_on:
                                refl_h[ix] = np.clip(_stack(scene, lys, refl_h[ix], "gray", ctx), 0.0, 1.0)
                        elif chn_ == "lum":
                            lum_h[ix] = np.clip(_stack(scene, lys, lum_h[ix], "gray", ctx), 0.0, 4.0)
                        elif chn_ == "transp":
                            a[ix] = 1.0 - np.clip(_stack(scene, lys, 1.0 - a[ix], "gray", ctx), 0.0, 1.0)
            if absorb_on:                                       # cam emilimi (ince kabuk yaklaşımı): cam rengi daha çok, arkası daha az görünür
                ab_ = np.clip(absorb_tab[mt], 0.0, 1.0)
                a = np.where((a < 0.999) & (ab_ > 0.0), a + (1.0 - a) * ab_ * 0.7, a)
            coat_h = coat_tab[mt] if coat_on else None
            albedo_raw = albedo
            if has_mat:
                albedo = albedo * dif_h[:, None]
                spec_k, shin_k, metal_k = spec_h, shin_h, metal_tab[mt]
            else:
                spec_k, shin_k, metal_k = float(spec_tab[0]), float(shin_tab[0]), 0.0

            if ao_buf is not None and depth == 0:               # birincil isabetlerde ortam ışığı AO ile kısılır
                lit = amb[None, :] * (1.0 - float(S.AO_STRENGTH) * ao_buf[py[pix[hi]], px[pix[hi]]])[:, None]
            else:
                lit = np.tile(amb, (len(hi), 1))
            oe_h = open_buf[py[pix[hi]], px[pix[hi]]] if (open_buf is not None and depth == 0) else None
            if oe_h is not None:
                lit = lit * oe_h[:, None]
            if env_light:                                       # gökyüzü ışığı: birincilde görünürlük tamponu, ikincilde SH
                if env_bufs is not None and depth == 0:
                    qy_, qx_ = py[pix[hi]], px[pix[hi]]
                    e_l = np.stack([b_[qy_, qx_] for b_ in env_bufs], 1) * env_i
                    mq_ = np.nonzero(env_miss[qy_, qx_])[0]
                    if len(mq_):                                # örneği olmayan ince parça pikseli: siyah kalmasın, gölgesiz gökyüzü ışığı (SH)
                        e_l[mq_] = env.sh_light(_rot_z(nrm[mq_], -env_rot)) * env_i
                    if bool(S.AO):                              # temas/köşe kararması gökyüzü ışığına da uygulanır
                        e_l = e_l * (1.0 - float(S.AO_STRENGTH) * ao_buf[qy_, qx_])[:, None]
                    lit += e_l
                else:
                    lit += env.sh_light(_rot_z(nrm, -env_rot)) * env_i
            if gi_bufs is not None and depth == 0:              # dolaylı ışık: ekran uzayı tamponundan (yüzeyin kendi albedosu aşağıda çarpılır)
                lit += np.stack([b_[py[pix[hi]], px[pix[hi]]] for b_ in gi_bufs], 1) * float(S.GI_STRENGTH)
            spec_sum = np.zeros((len(hi), 3))
            coat_sum = np.zeros((len(hi), 3)) if coat_on else None
            for li, (Ld, lcol, power, cast) in enumerate(lights):
                if lpos[li] is not None:                         # konumlu ışık: yön, uzaklık sönmesi ve koni noktaya göre
                    dv_ = lpos[li] - P
                    dd_ = np.maximum(np.sqrt(_dot(dv_, dv_)), 1e-9)
                    Ld = dv_ / dd_[:, None]
                    sp_ = lsp[li]
                    if sp_["fall"] == "inverse_square":
                        att_ = np.minimum((sp_["ref"] / dd_) ** 2, 16.0)
                    elif sp_["fall"] == "linear":
                        att_ = np.minimum(sp_["ref"] / dd_, 16.0)
                    else:
                        att_ = np.ones(len(dd_))
                    if sp_["spot"]:
                        cs_ = -_dot(Ld, sp_["axis"])
                        x_ = np.clip((cs_ - sp_["co"]) / max(sp_["ci"] - sp_["co"], 1e-6), 0.0, 1.0)
                        att_ = att_ * (x_ * x_ * (3.0 - 2.0 * x_))
                    power = power * att_
                ndl = np.clip(_dot(nrm, Ld), 0, None)
                lit_pos = ndl > 0                                # ışığa bakan yüzler (gölge çarpanından önce)
                vfac = None                                      # ışık görünürlüğü (kesirli gölgede parlama da aynı oranda azalır)
                if cast:
                    lit_idx = np.nonzero(ndl > 0)[0]
                    if lpos[li] is not None:
                        lit_idx = lit_idx[power[lit_idx] > 1e-4]   # konisinin dışındaki noktalara gölge ışını atılmaz
                    if len(lit_idx):
                        vis_l = None
                        if ss_buf is not None and depth == 0 and li in ss_buf:      # hızlı yumuşak gölge / süzülmüş nokta ışığı: birincil isabetlerde hazır tampon
                            hq = hi[lit_idx]
                            qx, qy = px[pix[hq]], py[pix[hq]]
                            okq = (ss_oid[qy, qx] == oid_ext[tid[lit_idx]]) & (ss_N[li][qy, qx] > 0)
                            if (sx, sy) != (0.5, 0.5):                 # AA alt örneği: tampon piksel merkezine ait; yalnız yarı gölgede kullan,
                                bq = ss_buf[li][qy, qx]                # dar/keskin kenarlarda gerçek gölge ışını (kenar yumuşatma çalışsın)
                                okq &= (bq > 0.02) & (bq < 0.98)
                            vis_l = np.empty(len(lit_idx))
                            vis_l[okq] = ss_buf[li][qy[okq], qx[okq]]
                            if (~okq).any():                           # tampon uyuşmuyorsa (AA kenarı vb.) sert gölge ışını
                                nq = np.nonzero(~okq)[0]
                                vis_l[nq] = light_vis(Psh[lit_idx[nq]] + ngeo[lit_idx[nq]] * eps, li)
                        else:
                            vis_l = light_vis(Psh[lit_idx] + ngeo[lit_idx] * eps, li)
                        ndl[lit_idx] *= vis_l
                        vfac = np.ones(len(ndl))
                        vfac[lit_idx] = vis_l
                elif oe_h is not None:                           # gölgesiz ışık kapalı boşluğa (duvarların içinden) girmesin
                    ndl = ndl * oe_h
                    vfac = oe_h
                if (not cast) and ao_buf is not None and depth == 0 and bool(S.AO) and not env_vis:
                    # gölge atmayan (dolgu) ışıklar ortam ışığı gibi davranır: köşe/temas kararması onlara da uygulanır
                    ndl_f = ndl * (1.0 - float(S.AO_STRENGTH) * ao_buf[py[pix[hi]], px[pix[hi]]])
                    lit += (aff[li][0] * power * ndl_f)[:, None] * lcol
                else:
                    lit += (aff[li][0] * power * ndl)[:, None] * lcol
                Hh = _norm(Ld - Dh)
                sp = np.clip(_dot(nrm, Hh), 0, None) ** shin_k * lit_pos
                if vfac is not None:
                    sp = sp * vfac                               # önceden vis>0 iken parlama tam şiddetteydi: gölge kenarında basamak/patlama yapıyordu
                spec_sum += (aff[li][1] * spec_k * np.minimum(power / 0.7, 1.5) * sp)[:, None] * lcol
                if coat_on:                                      # vernik: ince, keskin, beyaz parlama tepesi
                    sc_ = np.clip(_dot(nrm, Hh), 0, None) ** 900.0 * lit_pos
                    if vfac is not None:
                        sc_ = sc_ * vfac
                    coat_sum += (aff[li][1] * coat_h * np.minimum(power / 0.7, 1.5) * sc_)[:, None] * lcol
            if has_mat:                                         # metal: vurgu yüzey renginde
                spec_sum = spec_sum * (1.0 - metal_k[:, None] + metal_k[:, None] * np.minimum(albedo_raw * 1.4, 1.0))
            surf = albedo * lit + spec_sum
            if coat_on:
                surf = surf + coat_sum
            if has_mat:
                lm = lum_h
                if lm.any():                                    # kendi ışığı: ışıktan bağımsız
                    surf = surf + lm[:, None] * albedo_raw * 1.5
            if f_on:
                isf = tid == fid
                if isf.any() and persp and float(S.HAZE) > 0.0:  # ufka doğru hafif sis (yalnız perspektif; ortografikte atmosfer derinliği yok) (kameraya göre sahne merkezinin gerisinde başlar)
                    depth_c = np.clip(((P[isf] - pos) * fwd).sum(1) - cam_dist, 0.0, None)
                    haze = (1.0 - np.exp(-depth_c * float(S.HAZE) / (S.FLOOR_HAZE * scene.diag)))[:, None]
                    surf[isf] = surf[isf] * (1.0 - haze) + hz_l * haze

            glass = a < 0.999
            cosv = np.clip(-_dot(nrm, Dh), 0, 1)
            rg_k = np.where(mt > 0, refl_h, r_glass) if has_mat else r_glass
            r_op = refl_h if has_mat else r_surf
            if fresnel_on:                                      # opak parlak yüzey: yansıma kaydırma açısında artar (Schlick, F0 = malzeme yansıması)
                r_op = np.where(r_op > 0.0, np.clip(r_op + (1.0 - r_op) * (1 - cosv) ** 5, 0, 0.95), r_op)
            if coat_on and refl_on:                             # vernik yansıması: dik bakışta %4, kaydırmada artar; altındaki yansımaya eklenir
                fc_ = 0.04 + 0.96 * (1 - cosv) ** 5
                r_op = np.clip(1.0 - (1.0 - r_op) * (1.0 - coat_h * fc_), 0, 0.95)
            R = np.where(glass, np.clip(rg_k * (0.15 + 0.85 * (1 - cosv) ** 5), 0, 0.95), r_op)
            if f_on:
                f0 = 0.03 + 0.35 * f_refl                         # cilalı zemin: dik bakışta %4, kaydırıcı arttıkça aynaya yaklaşır
                R = np.where(tid == fid, np.clip(f0 + (1.0 - f0) * (1 - cosv) ** 5, 0, 0.95) if f_refl > 0 else 0.0, R)
            rm = None                                           # kırılan (cam) isabetler
            if refr:
                ior_k = ior_tab[mt]
                rm = glass & (tid < scene.count) & (ior_k > 1.0005)
                if rm.any():
                    entering = sgn > 0                           # yüz normalleri dışa bakar: dışarıdan giren ışın
                    eta = np.where(entering, 1.0 / ior_k, ior_k)
                    ci = np.clip(-_dot(nrm, Dh), 0.0, 1.0)
                    kk = 1.0 - eta * eta * (1.0 - ci * ci)
                    # tam iç yansıma; yansıma bütçesi (BOUNCES) bittiyse ışın enerji kaybetmesin, düz geçsin
                    tir = rm & (kk < 0.0) & (RN[hi] < bounces)
                    eta = np.where(rm & (kk < 0.0) & ~tir, 1.0, eta)   # bütçesi biten TIR: kırılmadan düz geçer
                    R = np.where(tir, 1.0, R)
                else:
                    rm = None
            wl = a * (1 - R)
            wr = R
            wt = (1 - a) * (1 - R)
            W = RW[hi]
            if f_on:                                            # zeminden yansıyan ışın: uzaktaki nesne silikleşsin (parlak zemin gibi)
                rfh = RF[hi]
                if rfh.any():
                    W = np.where(rfh, W * np.exp(-tb[hi] / (S.FLOOR_FADE * scene.diag)), W)
            _acc(acc, pix[hi], (W * wl)[:, None] * surf if RC is None else (W * wl)[:, None] * RC[hi] * surf)

            if depth + 1 >= maxdepth:
                break
            nxt = []
            sel = np.nonzero((wr * W > S.REFL_MIN_W) & (RN[hi] < bounces))[0]
            if len(sel):                                         # yansıyan ışınlar
                Dr = Dh[sel] - 2.0 * _dot(Dh[sel], nrm[sel])[:, None] * nrm[sel]
                lv_ = RL[hi][sel]
                if has_mat and env is not None:                  # opak malzeme: parlaklığı düştükçe ortam yansıması bulanık (lamba deseni ayna gibi çıkmasın); cam ve zemin keskin
                    gl_ = np.sqrt(np.maximum(shin_h[sel] - 2.0, 0.0) / 600.0)
                    op_ = ~glass[sel] & (mt[sel] > 0) & (tid[sel] < scene.count)
                    lv_ = np.where(op_, np.maximum(lv_, envmap.gloss_level(gl_, env.levels[0].shape[1])), lv_)
                Cr = None
                if RC is not None:                               # metal: dik bakışta yüzey rengi, kaydırmada beyaz (Schlick)
                    mk_ = (metal_k[sel] * ~glass[sel] * (1.0 - (1 - cosv[sel]) ** 5))[:, None]
                    Cr = RC[hi][sel] * (1.0 - mk_ * (1.0 - np.minimum(albedo_raw[sel], 1.0)))
                nxt.append((pix[hi][sel], P[sel] + ngeo[sel] * eps, _norm(Dr), (W * wr)[sel],
                            RN[hi][sel] + 1, np.zeros(len(sel), dtype=bool),
                            (tid[sel] == fid) if f_on else np.zeros(len(sel), dtype=bool), lv_, Cr))
            sel = np.nonzero(wt * W > 0.02)[0]
            if len(sel):                                         # camdan geçen ışınlar
                Dt = Dh[sel]
                RPt = RP[hi][sel]
                if rm is not None:
                    rs = rm[sel]
                    if rs.any():                                 # kırılan ışın: yön değişir -> ekran karosu hızlandırıcısı geçersiz
                        ns_ = nrm[sel][rs]
                        Di = Dh[sel][rs]
                        et = eta[sel][rs]
                        cs = np.clip(-_dot(ns_, Di), 0.0, 1.0)
                        kq = np.maximum(1.0 - et * et * (1.0 - cs * cs), 0.0)
                        Dn = et[:, None] * Di + (et * cs - np.sqrt(kq))[:, None] * ns_
                        Dt = Dt.copy()
                        Dt[rs] = _norm(Dn)
                        RPt = RPt & ~rs
                Ct = None if RC is None else RC[hi][sel]
                if trans_on:                                 # değerli taş: girişte ve çıkışta malzeme rengi
                    Ct = Ct * (1.0 - trans_tab[mt[sel]][:, None] * (1.0 - np.minimum(albedo_raw[sel], 1.0)))
                nxt.append((pix[hi][sel], P[sel] + Dt * eps, Dt, (W * wt)[sel],
                            RN[hi][sel], RPt, RF[hi][sel], RL[hi][sel], Ct))
            if not nxt:
                break
            pix = np.concatenate([q[0] for q in nxt])
            RO = np.concatenate([q[1] for q in nxt])
            RD = np.concatenate([q[2] for q in nxt])
            RW = np.concatenate([q[3] for q in nxt])
            RN = np.concatenate([q[4] for q in nxt])
            RP = np.concatenate([q[5] for q in nxt])
            RF = np.concatenate([q[6] for q in nxt])
            RL = np.concatenate([q[7] for q in nxt])
            RC = np.concatenate([q[8] for q in nxt]) if RC is not None else None
        return acc

    fresnel_on = bool(S.FRESNEL)

    def _vis_of(blk):                                          # engel kodu -> ışık geçirgenliği (cam: yarı gölge)
        return np.where(blk == 1, 0.0, np.where(blk == 2, 0.55, 1.0))

    def light_vis(Pq, li):
        """Noktanın li. ışığı görme oranı (0..1). Yumuşak gölgede ışık diskinin örneklerinden; yalnız yarı gölge pikselleri tüm örneklerle."""
        dirs = sample_dirs[li]
        n = len(dirs)
        v0 = _vis_of(lights_blocked(Pq, li, 0))
        if n == 1:
            return v0
        # kademeli örnekleme: önce 5 örnek (eskiden 9); hepsi aynıysa nokta tam aydınlık/tam gölgededir, biter. Uyuşmayanlar tüm örneklerle yeniden değerlendirilir
        npr = min(5, n)
        acc, vmin, vmax = v0.copy(), v0.copy(), v0.copy()
        for si in range(1, npr):
            v = _vis_of(lights_blocked(Pq, li, si))
            acc += v
            vmin = np.minimum(vmin, v)
            vmax = np.maximum(vmax, v)
        res = acc / npr
        need = np.nonzero(vmax - vmin > 1e-9)[0]
        if len(need):
            Pn = Pq[need]
            an = acc[need]
            for si in range(npr, n):
                an += _vis_of(lights_blocked(Pn, li, si))
            vn = an / n
            # basamak genişliğinde konuma bağlı ince titreşim: katmanlar (banding) yerine görünmeyen ince doku
            hsh = np.sin(Pn @ np.array([12.9898, 78.233, 37.719]) / max(scene.diag, 1e-9) * 1000.0) * 43758.5453
            vn = vn + (hsh - np.floor(hsh) - 0.5) / n
            res[need] = np.clip(vn, 0.0, 1.0)
        return res
    tm_mode = str(S.TONEMAP)
    exposure = float(S.EXPOSURE)

    def to_srgb(lin):
        if exposure != 1.0:
            lin = lin * exposure
        if tm_mode == "soft":                      # Reinhard (beyaz nokta 2): parlak yerler yumuşakça sıkışır
            lin = lin * (1.0 + lin * 0.25) / (1.0 + lin)
        elif tm_mode == "aces":                    # ACES filmik (Narkowicz)
            lin = (lin * (2.51 * lin + 0.03)) / (lin * (2.43 * lin + 0.59) + 0.14)
        return np.clip(lin, 0, 1) ** (1 / 2.2)


    def run_threads(items, fn, on_done):
        """İş parçacığı havuzu (yedek yol)."""
        restore_blas = _limit_blas(1)                                 # BLAS kendi iş parçacıklarını açmasın
        ex = ThreadPoolExecutor(max_workers=nthr)
        ns_ = _aset.current()                                         # işçi iş parçacıkları da bu render'ın ayarlarını görsün

        def job(it):
            with _aset.use(ns_):
                return fn(it)
        futs = [ex.submit(job, it) for it in items]
        n = 0
        ok = True
        try:
            while n < len(futs):
                tk()
                try:
                    futs[n].result(timeout=0.05)
                except _FutTimeout:
                    continue
                n += 1
                if on_done(n) is False:
                    ok = False
                    break
        finally:
            tk.cancel.set()
            for f in futs:
                f.cancel()
            ex.shutdown(wait=True)
            tk.cancel.clear()
            restore_blas()
        return ok

    def run_procs(items, fn, on_done):
        """Çocuk süreçlerle (fork): her süreç ORTAK bir sayaçtan sıradaki işi alır (dinamik kuyruk); bitenler ortak
        bellekteki bayraklarla bildirilir. Ana süreç arayüzü canlı tutar. Döner: True / False (iptal).

        Eskiden paylaştırma sabitti (süreç j: j, j+n, j+2n... işleri). Şeritlerin maliyeti çok farklı olabiliyor
        (camlı / dokulu nesnenin geçtiği şerit boş gökyüzü şeridinin onlarca katı): ağır şeritleri alan bir iki süreç
        dakikalarca çalışırken öbürleri işini bitirip çıkıyor, çekirdeklerin çoğu boşta kalıyordu (320x240'ta 15
        şerit / 8 süreç: son 1,5 dakikada yalnız 2 çekirdek çalışıyordu). Kuyrukta boşalan süreç sıradaki şeridi alır.
        """
        import signal
        n = min(nthr, len(items))
        flags = mmap.mmap(-1, len(items))
        # Ortak sayaç: 8 baytlık paylaşılan bellek + POSIX kayıt kilidi (lockf, süreç başına; fork'la paylaşılmaz).
        # multiprocessing.Value KULLANILMAZ: kilidi bir "resource_tracker" yardımcı süreci açıyor, o da sys.executable'ı,
        # yani FreeCAD'in kendisini çalıştırmaya kalkıyor.
        try:
            import fcntl
            import tempfile
            lk = tempfile.TemporaryFile()
            cnt = mmap.mmap(-1, 8)

            def take():
                fcntl.lockf(lk, fcntl.LOCK_EX)
                try:
                    i_ = int.from_bytes(cnt[:8], "little")
                    cnt[:8] = (i_ + 1).to_bytes(8, "little")
                finally:
                    fcntl.lockf(lk, fcntl.LOCK_UN)
                return i_
        except Exception:
            take = None
        pids = []
        try:
            for j in range(n):
                pid = os.fork()
                if pid == 0:                                  # ---- çocuk: yalnız numpy hesabı, Qt'ye dokunma
                    code = 0
                    try:
                        tk.fn = None
                        _limit_blas(1)
                        if take is None:                      # kilit kurulamadıysa eski sabit paylaştırma
                            for i in range(j, len(items), n):
                                fn(items[i])
                                flags[i] = 1
                        else:
                            while True:
                                i = take()
                                if i >= len(items):
                                    break
                                fn(items[i])
                                flags[i] = 1
                    except BaseException:
                        try:
                            import traceback
                            sys.stderr.write(T("RayTrace işçi süreç hatası:\n") + traceback.format_exc())
                        except Exception:
                            pass
                        code = 1
                    os._exit(code)
                pids.append(pid)
        except OSError:
            for pid in pids:
                try:
                    os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
                except Exception:
                    pass
            return None                                       # fork olmadı: çağıran iş parçacığına düşer
        alive = set(pids)
        done_n = 0
        ok = True
        try:
            while done_n < len(items):
                tk()
                adv = False
                while done_n < len(items) and flags[done_n]:
                    done_n += 1
                    adv = True
                if adv and on_done(done_n) is False:
                    ok = False
                    break
                for pid in list(alive):
                    try:
                        r, st = os.waitpid(pid, os.WNOHANG)
                    except ChildProcessError:
                        alive.discard(pid)
                        continue
                    if r:
                        alive.discard(pid)
                        if st != 0:
                            raise RuntimeError(T("işçi süreç hata ile bitti (Report View'a / terminale bak)"))
                if not alive and done_n < len(items) and not all(flags[i] for i in range(done_n, len(items))):
                    raise RuntimeError(T("işçi süreçler işi bitirmeden çıktı"))
                time.sleep(0.02)
        finally:
            for pid in list(alive):
                try:
                    os.kill(pid, signal.SIGKILL)
                except Exception:
                    pass
                try:
                    os.waitpid(pid, 0)
                except Exception:
                    pass
        return ok

    def run_parallel(items, fn, on_done):
        """items için fn(item) çalıştırır; sırayla biten iş sayısı için on_done(n) çağrılır.
        on_done False dönerse False döner (iptal). Arayüz çağrıları yalnız ana süreçte yapılır."""
        if nthr <= 1 or len(items) < 2:
            for i, it in enumerate(items):
                fn(it)
                if on_done(i + 1) is False:
                    return False
            return True
        if use_proc:
            r = run_procs(items, fn, on_done)
            if r is not None:
                return r
        return run_threads(items, fn, on_done)

    # ---- 0. geçiş (AO açıksa): görünürlük tamponu -> piksel başına AO ışınları -> bilateral süzgeç ----
    if pre_on:
        tmax_ao = float(S.AO_RADIUS) * scene.diag
        m_ao = max(1, int(S.AO_SAMPLES))
        if gi_on:
            m_ao = max(m_ao, int(S.GI_SAMPLES))
        if env_vis:
            m_ao = max(m_ao, int(S.ENV_SAMPLES))
            tmax_ray = scene.diag * 200.0
            _lv0 = env.levels[0].shape
            env_level = max(0.0, 0.5 * np.log2((2.0 * np.pi / m_ao) / ((2.0 * np.pi / _lv0[1]) * (np.pi / _lv0[0]))))
        else:
            tmax_ray = scene.diag * 4.0 if gi_on else tmax_ao

        def gi_radiance(Ao, Ad, tg, ig):
            """GI ışınlarının çarptığı noktalardan çıkan difüz ışıma (n,3): albedo x doğrudan ışık (gölgeli) + kendi ışığı."""
            Lr = np.zeros((len(ig), 3))
            hx = np.nonzero((ig >= 0) & (tg < tmax_ray))[0]
            if len(hx) == 0:
                return Lr, Lr
            tid_ = ig[hx]
            Dr_ = Ad[hx]
            Ph = Ao[hx] + Dr_ * tg[hx][:, None]
            nh = n_ext[tid_].copy()
            nh *= np.where(_dot(nh, Dr_) > 0, -1.0, 1.0)[:, None]
            Pq = Ph + nh * eps
            alb_raw = col_ext[tid_] ** 2.2
            alb = alb_raw
            lum_ = None
            if has_mat:
                mt_h = mid_ext[tid_]
                alb = alb_raw * dif_tab[mt_h][:, None]
                lum_ = lum_tab[mt_h]
            E = np.zeros((len(hx), 3))
            E_f = np.zeros((len(hx), 3))                          # gölgesiz (dolgu) ışıkların payı: alıcı noktanın açıklığıyla kısılır
            for li_, (Ld_, lcol_, power_, cast_) in enumerate(lights):
                if not aff[li_][0]:
                    continue
                if lpos[li_] is not None:
                    dv_ = lpos[li_] - Ph
                    dd_ = np.maximum(np.sqrt(_dot(dv_, dv_)), 1e-9)
                    Ld_ = dv_ / dd_[:, None]
                    sp_ = lsp[li_]
                    if sp_["fall"] == "inverse_square":
                        att_ = np.minimum((sp_["ref"] / dd_) ** 2, 16.0)
                    elif sp_["fall"] == "linear":
                        att_ = np.minimum(sp_["ref"] / dd_, 16.0)
                    else:
                        att_ = np.ones(len(dd_))
                    if sp_["spot"]:
                        cs_ = -_dot(Ld_, sp_["axis"])
                        x_ = np.clip((cs_ - sp_["co"]) / max(sp_["ci"] - sp_["co"], 1e-6), 0.0, 1.0)
                        att_ = att_ * (x_ * x_ * (3.0 - 2.0 * x_))
                    pw_ = power_ * att_
                else:
                    pw_ = np.full(len(hx), float(power_))
                ndl_ = np.clip(_dot(nh, Ld_), 0.0, None) * pw_
                if cast_ and shadows:
                    li_idx = np.nonzero(ndl_ > 1e-6)[0]
                    if len(li_idx):
                        ndl_[li_idx] *= _vis_of(lights_blocked(Pq[li_idx], li_, 0))
                    E += ndl_[:, None] * lcol_
                else:
                    E_f += ndl_[:, None] * lcol_
            Lh = alb * E
            if lum_ is not None and lum_.any():
                Lh = Lh + lum_[:, None] * alb_raw * 1.5
            ka_ = np.clip(alpha_ext[tid_], 0.0, 1.0)[:, None]      # saydam yüzeyler az sektirir
            Lr[hx] = Lh * ka_
            Lf = np.zeros((len(ig), 3))
            Lf[hx] = alb * E_f * ka_
            return Lr, Lf

        def vis_band(ty):
            r0, r1 = ty * tile, min(ty * tile + tile, h)
            vt_, vi_ = raster_rows(scene, boxes, r0, r1, w, 0.5, 0.5, prim_rays)
            vis[(0.5, 0.5)][0][r0:r1] = vt_
            vis[(0.5, 0.5)][1][r0:r1] = vi_

        say(T("görünürlük tamponu hazırlanıyor..."))
        if run_parallel(list(range(ny)), vis_band,
                        lambda n_: True if progress is None else progress(img, 0, n_ / float(ny), T("görünürlük"))) is False:
            return None

        if ss_on or pv_on:
            tan_soft_of = lambda li_: float(np.tan(np.radians(min(soft_deg[li_], 30.0)))) * max(0.1, float(S.SOFT_SCALE))

            def ss_band(ty):
                r0, r1 = ty * tile, min(ty * tile + tile, h)
                nrow = r1 - r0
                px = np.tile(np.arange(w), nrow)
                py = np.repeat(np.arange(r0, r1), w)
                O, D = prim_rays(px, py, 0.5, 0.5)
                O = np.broadcast_to(O, D.shape)
                tb = vis[(0.5, 0.5)][0][r0:r1].ravel().copy()
                ti = vis[(0.5, 0.5)][1][r0:r1].ravel().copy()
                if f_on:
                    floor_apply(O, D, tb, ti)
                hitm = ti >= 0
                if pv_on:
                    pv_vi[r0:r1] = ti.reshape(nrow, w)
                ss_oid[r0:r1] = np.where(hitm, oid_ext[np.maximum(ti, 0)], -3).reshape(nrow, w)
                ss_dep[r0:r1] = np.where(hitm, tb, 0.0).reshape(nrow, w)
                ss_foot[r0:r1] = ((np.where(hitm, tb, 0.0) * pix_ang_g) if persp else np.full(nrow * w, pix_ang_g)).reshape(nrow, w)
                idx = np.nonzero(hitm)[0]
                if len(idx) == 0:
                    return
                Dh = D[idx]
                P = O[idx] + Dh * tb[idx][:, None]
                nn = n_ext[ti[idx]].copy()
                nn *= np.where(_dot(nn, Dh) > 0, -1.0, 1.0)[:, None]
                for li_ in ss_lights:
                    nd = _dot(nn, lights[li_][0])
                    v0 = np.where(nd > 0, 1.0, 0.0)
                    Tt = np.zeros(len(idx))
                    lit = np.nonzero(nd > 0)[0]
                    if len(lit):
                        blk, tm = lights_blocked(P[lit] + nn[lit] * eps, li_, 0, True)
                        v0[lit] = _vis_of(blk)
                        Tt[lit] = np.where(np.isfinite(tm), tm, 0.0)
                    for buf_, val_, fill_ in ((ss_v0, v0, 1.0), (ss_T, Tt, 0.0), (ss_N, nd, 0.0)):
                        full = np.full(nrow * w, fill_)
                        full[idx] = val_
                        buf_[li_][r0:r1] = full.reshape(nrow, w)
                for li_ in pv_lights:                                # noktasal ışık: tüm örneklerle ham görünürlük (süzgeç sonra)
                    dl_ = lpos[li_] - P
                    dl_ = dl_ / np.maximum(np.sqrt(_dot(dl_, dl_)), 1e-9)[:, None]
                    nd = _dot(nn, dl_)
                    vv = np.ones(len(idx))
                    lit = np.nonzero(nd > 0)[0]
                    if len(lit):
                        vv[lit] = light_vis(P[lit] + nn[lit] * eps, li_)
                    for buf_, val_, fill_ in ((pv_raw, vv, 1.0), (ss_N, nd, 0.0)):
                        full = np.full(nrow * w, fill_)
                        full[idx] = val_
                        buf_[li_][r0:r1] = full.reshape(nrow, w)

            say(T("gölge tamponu hazırlanıyor..."))
            if run_parallel(list(range(ny)), ss_band,
                            lambda n_: True if progress is None else progress(img, 0, n_ / float(ny), T("gölge tamponu"))) is False:
                return None
            oid_a, foot_a = np.array(ss_oid), np.array(ss_foot)
            patch_a = _surface_patches(oid_a, np.array(ss_dep), foot_a, oid_a != -3)
            for li_ in ss_lights:
                nd_a = np.array(ss_N[li_])
                valid_a = (oid_a != -3) & (nd_a > 0)
                v0_a = np.array(ss_v0[li_])
                v0_a = np.where(oid_a == -3, 1.0, v0_a)
                ss_buf[li_][:] = _soft_blur(v0_a, np.array(ss_T[li_]), valid_a, patch_a, foot_a, nd_a, tan_soft_of(li_), max(48, int(0.12 * w)))
            if pv_on:                                            # çok örnekli gölge gürültüsü: yüzey/derinlik/normal rehberli bilateral süzgeç
                rf_ = int(getattr(S, "SHADOW_FILTER_R", 0))
                if rf_ <= 0:
                    rf_ = int(min(5, max(2, round(w / 330.0))))
                rf_ = max(1, min(rf_, 16))
                p_ids = np.array(pv_vi)
                p_ts = np.array(ss_dep)
                for li_ in pv_lights:
                    nd_a = np.array(ss_N[li_])
                    raw_ = np.array(pv_raw[li_])
                    have_ = ((p_ids >= 0) & (nd_a > 0)).astype(np.float64)
                    fl_ = _ao_blur(raw_, have_, p_ids, p_ts, n_ext, fid if f_on else -1, scene.oid, rf_)
                    ss_buf[li_][:] = np.where(have_ > 0, np.clip(fl_, 0.0, 1.0), raw_)

        def ao_band(ty):
            r0, r1 = ty * tile, min(ty * tile + tile, h)
            nrow = r1 - r0
            px = np.tile(np.arange(w), nrow)
            py = np.repeat(np.arange(r0, r1), w)
            O, D = prim_rays(px, py, 0.5, 0.5)
            O = np.broadcast_to(O, D.shape)
            tb = vis[(0.5, 0.5)][0][r0:r1].ravel().copy()
            ti = vis[(0.5, 0.5)][1][r0:r1].ravel().copy()
            if f_on:
                floor_apply(O, D, tb, ti)
                ao_vt[r0:r1] = tb.reshape(nrow, w)
                ao_vi[r0:r1] = ti.reshape(nrow, w)
            idx = np.nonzero((ti >= 0) & (px % ao_step == 0) & (py % ao_step == 0))[0]
            out = np.zeros(nrow * w)
            hv = np.zeros(nrow * w)
            hv[idx] = 1.0
            ao_have[r0:r1] = hv.reshape(nrow, w)
            if len(idx):
                Dh = D[idx]
                P = O[idx] + Dh * tb[idx][:, None]
                nn = n_ext[ti[idx]].copy()
                nn *= np.where(_dot(nn, Dh) > 0, -1.0, 1.0)[:, None]
                helper = np.where(np.abs(nn[:, :1]) < 0.9, np.array([[1.0, 0.0, 0.0]]), np.array([[0.0, 1.0, 0.0]]))
                t1 = _norm(np.cross(nn, helper))
                t2 = np.cross(nn, t1)
                hsh = np.sin(px[idx] * 12.9898 + py[idx] * 78.233) * 43758.5453
                rot = hsh - np.floor(hsh)                                   # piksel başına sabit, rastgele dönüş
                jit = np.full(len(idx), 0.5)
                if env_vis:                                                 # ortam ışığı: 4x4 tekrar eden desen, bilateral süzgeç penceresinde birbirini tamamlar (rastgele dönüş lamba kenarında benek bırakıyordu)
                    bx_, by_ = (px[idx] // ao_step) % 4, (py[idx] // ao_step) % 4
                    rot = _BAYER4[by_, bx_]
                    jit = _BAYER4[bx_, (by_ + 1) % 4]
                Po = P + nn * eps
                occ = np.zeros(len(idx))
                chunks_o, chunks_d = [], []
                for j in range(m_ao):
                    u = (j + jit) / m_ao
                    rr_, ph = np.sqrt(u), 2.0 * np.pi * (((j * 0.7548776662466927) + rot) % 1.0)
                    d_ = (rr_ * np.cos(ph))[:, None] * t1 + (rr_ * np.sin(ph))[:, None] * t2 + np.sqrt(1.0 - u)[:, None] * nn
                    chunks_o.append(Po)
                    chunks_d.append(d_)
                Ao = np.concatenate(chunks_o)
                Ad = np.concatenate(chunks_d)
                t_, i_ = _closest_general(scene, clusters, Ao, Ad, tk, tmax_ray)
                if f_on:                                                    # sanal zemin de tıkar (nesne dibinde temas gölgesi)
                    floor_apply(Ao, Ad, t_, i_)
                if env_vis:
                    v_ = np.where((i_ >= 0) & (t_ < tmax_ao), 1.0 - np.minimum(t_ / tmax_ao, 1.0), 0.0) if bool(S.AO) else np.zeros(len(i_))
                    free = np.nonzero((i_ < 0) | (i_ == fid))[0]            # zemine giden ışın: ortamın alt yarısı (zeminden yansıyan ışığın yerine)
                    rad_all = env.lookup(Ad, env_level, env_rot)
                    rad = np.zeros((len(i_), 3))
                    if len(free):
                        rad[free] = rad_all[free]
                    rad = rad.reshape(m_ao, len(idx), 3).mean(0)
                    # ışınlar yalnız görünen oranı verir, ışık miktarı gürültüsüz SH'den: parlak lambalı haritada (stüdyo HDR) az örnek benek yapıyordu
                    all_ = rad_all.reshape(m_ao, len(idx), 3).mean(0)
                    vis_ = np.minimum(rad / np.maximum(all_, 1e-6), 1.0)
                    rad = np.where(all_ > 1e-4, vis_ * env.sh_light(_rot_z(nn, -env_rot)), rad)
                    for c_ in range(3):
                        e_ = np.zeros(nrow * w)
                        e_[idx] = rad[:, c_]
                        env_bufs[c_][r0:r1] = e_.reshape(nrow, w)
                else:
                    v_ = np.where(i_ >= 0, 1.0 - np.minimum(t_ / tmax_ao, 1.0), 0.0)
                    if not bool(S.AO):
                        v_ = np.zeros(len(i_))                       # yalnız GI için atılan ışınlar: AO kararması yok
                oe_ = None
                if open_buf is not None:
                    # açıklık: uzun ışınlardan dışarı (gökyüzüne / sanal zemine) kaçanların oranı; kapalı kutunun içi ~0
                    esc_ = (i_ < 0) | (t_ >= tmax_ray)
                    if f_on:
                        esc_ = esc_ | (i_ == fid)
                    oe_ = _open_eff(esc_.reshape(m_ao, len(idx)).mean(0))
                    o_ = np.zeros(nrow * w)
                    o_[idx] = oe_
                    open_buf[r0:r1] = o_.reshape(nrow, w)
                if gi_on:
                    tg_, ig_ = np.array(t_, dtype=np.float64), np.array(i_, dtype=np.int64)
                    if f_on:
                        floor_apply(Ao, Ad, tg_, ig_)                # zemin de ışık sektirir (AO için zemin sayılmaz)
                    gs_, gf_ = gi_radiance(Ao, Ad, tg_, ig_)
                    gl_ = gs_.reshape(m_ao, len(idx), 3).mean(0)
                    gf_ = gf_.reshape(m_ao, len(idx), 3).mean(0)
                    gl_ = gl_ + (gf_ * oe_[:, None] if oe_ is not None else gf_)
                    for c_ in range(3):
                        g_ = np.zeros(nrow * w)
                        g_[idx] = gl_[:, c_]
                        gi_bufs[c_][r0:r1] = g_.reshape(nrow, w)
                occ = v_.reshape(m_ao, len(idx)).mean(0)
                out[idx] = occ
            ao_buf[r0:r1] = out.reshape(nrow, w)

        if ao_on:
          if env_vis and not bool(S.AO):                     # AO kapalı: bu geçiş yalnız gökyüzü ışığının görünürlüğü
              ao_lbl = T("gökyüzü ışığı")
          elif env_vis:
              ao_lbl = T("ortam tıkanıklığı + gökyüzü ışığı")
          else:
              ao_lbl = T("ortam tıkanıklığı")
          say(ao_lbl + T(" hesaplanıyor..."))
          if run_parallel(list(range(ny)), ao_band,
                          lambda n_: True if progress is None else progress(img, 0, n_ / float(ny), ao_lbl)) is False:
              return None
          b_ids = np.array(ao_vi if f_on else vis[(0.5, 0.5)][1])
          b_ts = np.array(ao_vt if f_on else vis[(0.5, 0.5)][0])
          ao_buf[:] = _ao_blur(np.array(ao_buf), np.array(ao_have), b_ids, b_ts, n_ext,
                               fid if f_on else -1, scene.oid, 2 * ao_step + 1)
          if open_buf is not None:
              open_buf[:] = _ao_blur(np.array(open_buf), np.array(ao_have), b_ids, b_ts, n_ext,
                                     fid if f_on else -1, scene.oid, 2 * ao_step + 1)
          if gi_bufs is not None:
              gb_ = _ao_blur(np.stack([np.array(b_) for b_ in gi_bufs], 2), np.array(ao_have), b_ids, b_ts,
                             n_ext, fid if f_on else -1, scene.oid, max(2 * ao_step + 1, int(S.GI_BLUR)))
              for c_ in range(3):
                  gi_bufs[c_][:] = gb_[:, :, c_]
          if env_bufs is not None:
              eb_, eok_ = _ao_blur(np.stack([np.array(b_) for b_ in env_bufs], 2), np.array(ao_have), b_ids, b_ts,
                                   n_ext, fid if f_on else -1, scene.oid, 3 * ao_step + 1, want_ok=True)   # 4x4 örnek deseni tam silinsin
              env_miss[:] = (b_ids >= 0) & ~eok_         # örneksiz kalan (ince parça) pikseller: trace'te gölgesiz gökyüzü ışığı
              for c_ in range(3):
                  env_bufs[c_][:] = eb_[:, :, c_]
        say(T("ışınlar izleniyor..."))

    # ---- 1. geçiş: piksel başına 1 örnek (piksel merkezi), bant bant ----
    def band(ty):
        r0, r1 = ty * tile, min(ty * tile + tile, h)
        nrow = r1 - r0
        px = np.tile(np.arange(w), nrow)
        py = np.repeat(np.arange(r0, r1), w)
        if raster and not pre_on:                          # pre_on: tampon ön geçişte zaten dolduruldu
            vt_, vi_ = raster_rows(scene, boxes, r0, r1, w, 0.5, 0.5, prim_rays)
            vis[(0.5, 0.5)][0][r0:r1] = vt_
            vis[(0.5, 0.5)][1][r0:r1] = vi_
        img[r0:r1] = to_srgb(trace(px, py, 0.5, 0.5)).reshape(nrow, w, 3)

    def band_done(n):
        if progress is not None:
            return progress(img, min(n * tile, h))
        return True

    if run_parallel(list(range(ny)), band, band_done) is False:
        return None

    # ---- 2. geçiş: kenar yumuşatma (yalnız kenar piksellerinde k x k örnek) ----
    k = int(S.AA)
    if k >= 2:
        say(T("kenarlar aranıyor..."))
        gx = np.zeros((h, w))
        d = np.abs(img[:, 1:] - img[:, :-1]).max(2)
        gx[:, 1:] = np.maximum(gx[:, 1:], d)
        gx[:, :-1] = np.maximum(gx[:, :-1], d)
        d = np.abs(img[1:, :] - img[:-1, :]).max(2)
        gx[1:, :] = np.maximum(gx[1:, :], d)
        gx[:-1, :] = np.maximum(gx[:-1, :], d)
        edge = gx > S.AA_THRESH
        if raster:                                              # siluet kenarları (nesne | zemin/arka plan) renk farkı küçük olsa da yumuşatılır
            hit_ = np.array(vis[(0.5, 0.5)][1]) >= 0
            dh_ = hit_[:, 1:] != hit_[:, :-1]
            dv_ = hit_[1:, :] != hit_[:-1, :]
            edge[:, 1:] |= dh_
            edge[:, :-1] |= dh_
            edge[1:, :] |= dv_
            edge[:-1, :] |= dv_
        ey, ex_ = np.nonzero(edge)
        ne = len(ey)
        say(T("kenar yumuşatma: %d piksel x %d örnek...") % (ne, k * k))
        offs_s = (np.arange(k) + 0.5) / k
        # çekirdek sayısının birkaç katı kadar parça (en az 128 piksel): sabit 3000'lik parça az kenarda çekirdeklerin çoğunu boşta bırakıyordu
        if nthr <= 1:
            chunk = 6000
        elif use_proc:
            chunk = int(min(3000, max(128, -(-ne // (nthr * 4)))))           # süreçler: çekirdeklerin hepsi dolsun
        else:
            chunk = 3000                                                     # iş parçacıkları: küçük parça = çok iş yükü (GIL), büyük tut
        starts = list(range(0, ne, chunk))
        if raster and ne:
            emask = np.zeros((h, w), dtype=bool)
            emask[ey, ex_] = True
            aa_keys = [(ox, oy) for oy in offs_s for ox in offs_s]
            for key_ in aa_keys:
                vis[key_] = (mkbuf(np.float64, np.inf), mkbuf(np.int64, -1))

            def aa_vis(ty):
                r0, r1 = ty * tile, min(ty * tile + tile, h)
                if not emask[r0:r1].any():
                    return
                sel_ = band_sel(boxes, r0, r1, w)
                for (ox, oy) in aa_keys:
                    bt, bi = vis[(ox, oy)]
                    vt_, vi_ = raster_rows(scene, boxes, r0, r1, w, ox, oy, prim_rays, mask=emask, sel=sel_)
                    bt[r0:r1] = vt_
                    bi[r0:r1] = vi_

            if run_parallel(list(range(ny)), aa_vis, lambda n_: True) is False:
                return None

        # AA, 1. geçişin görüntüsünü okur; yazılan pikseller ayrık olduğundan kopya gerekmez
        # (kenar tespiti yukarıda bitti)

        def aa_job(s0):
            cy, cx = ey[s0:s0 + chunk], ex_[s0:s0 + chunk]
            if k == 2 and len(cy):
                # kademeli: önce 2 çapraz örnek; ikisi de merkez pikselden belirgin farklı değilse (doku/gölge tanesi gibi sahte kenar) piksel
                # düzdür ve biter; farklıysa gerçek kenar: kalan 2 örnek de alınır (eskisiyle aynı sonuç)
                c0 = img[cy, cx].copy()
                a1 = trace(cx, cy, 0.25, 0.25)
                a2 = trace(cx, cy, 0.75, 0.75)
                s1, s2 = to_srgb(a1), to_srgb(a2)
                thr = float(S.AA_THRESH)
                flat = (np.abs(s1 - c0).max(1) <= thr) & (np.abs(s2 - c0).max(1) <= thr)
                res_ = (c0 + s1 + s2) / 3.0
                bi = np.nonzero(~flat)[0]
                if len(bi):
                    a3 = trace(cx[bi], cy[bi], 0.75, 0.25)
                    a4 = trace(cx[bi], cy[bi], 0.25, 0.75)
                    res_[bi] = to_srgb((a1[bi] + a2[bi] + a3 + a4) / 4.0)
                img[cy, cx] = res_
                return
            tot = np.zeros((len(cy), 3))
            for oy in offs_s:
                for ox in offs_s:
                    tot += trace(cx, cy, ox, oy)
            img[cy, cx] = to_srgb(tot / (k * k))

        def aa_done(n):
            if progress is not None:
                return progress(img, h, min(1.0, n * chunk / float(max(ne, 1))), T("kenar yumuşatma"))
            return True

        if run_parallel(starts, aa_job, aa_done) is False:
            return None
    if zbuf is not None:
        say(T("alan derinliği uygulanıyor..."))
        from . import dof as _dof
        img = _dof.apply(np.array(img), np.array(zbuf), float(dofp["focus"]), float(dofp["focal"]), float(dofp["fstop"]),
                         float(dofp["sensor"]), tick=tk)
    fl_on = bool(getattr(S, "FLARE", True)) and any(f_["params"].get("on", False) for f_ in flares)
    if fl_on and clusters is None and scene.count > 0 and not brute:
        if "clusters" not in cache:
            cache["clusters"] = _Clusters(scene)
        clusters = cache["clusters"]
    if fl_on or bool(getattr(S, "BLOOM", False)):
        say(T("lens efektleri uygulanıyor..."))
    view = dict(pos=pos, right=right, up=up, fwd=fwd, persp=persp, half_x=half_x, half_y=half_y, w=w, h=h,
                o_ortho=(None if persp else o_ortho))
    # flare kaynakları: flare açıksa her zaman; kapalıysa hızlandırıcı zaten hazırsa (ucuz) yine ölçülür ki
    # flare sonradan açılınca önizleme yeniden render almadan güncellenebilsin
    img = _postfx.finish(np.array(img), scene, clusters, view, flares if (fl_on or (clusters is not None and not brute)) else [])
    return (np.clip(img, 0, 1) * 255.0 + 0.5).astype(np.uint8)
