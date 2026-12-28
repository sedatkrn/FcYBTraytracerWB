# -*- coding: utf-8 -*-
"""
İsteğe bağlı hızlandırıcı: numba varsa küme ağacı araması (accel._closest_general) derlenmiş çekirdekle (nbkernel.py) yapılır.
numba yoksa ya da ayar "numpy" ise hiçbir şey değişmez; render numpy yoluyla çalışır ve sonuç aynıdır.

numba arama sırası: FreeCAD'in kendi Python'u -> `<FreeCAD kullanıcı verisi>/YBTRayTracer/pylibs` (ya da YBT_PYLIBS ortam
değişkeni). Kurulum için `install()`: numba'yı FreeCAD'in Python'una dokunmadan o klasöre pip ile kurar.
Derleme önbelleği `<FreeCAD kullanıcı verisi>/YBTRayTracer/numba_cache` içindedir (ilk derleme ~3 sn, sonra yükleme).
"""
import os
import shutil
import subprocess
import sys

import numpy as np

from .activeset import S

_ST = {"tried": False, "kern": None, "err": "", "ver": ""}


def _user_dir():
    try:
        import FreeCAD
        base = FreeCAD.getUserAppDataDir()
    except Exception:
        base = os.path.join(os.path.expanduser("~"), ".ybt_raytracer")
    return os.path.join(base, "YBTRayTracer")


def libs_dir():
    return os.environ.get("YBT_PYLIBS") or os.path.join(_user_dir(), "pylibs")


def _load():
    """numba ve çekirdeği bir kez yüklemeyi dener. Döner: nbkernel modülü ya da None."""
    if _ST["tried"]:
        return _ST["kern"]
    _ST["tried"] = True
    try:
        d = libs_dir()
        if os.path.isdir(d) and d not in sys.path:
            sys.path.append(d)                      # sona: FreeCAD'in kendi numpy'ı öncelikli kalır
        os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(_user_dir(), "numba_cache"))
        from . import nbkernel
        import numba
        _ST["kern"], _ST["ver"] = nbkernel, numba.__version__
    except Exception as e:                          # numba yok / uyumsuz: numpy yolu
        _ST["kern"], _ST["err"] = None, "%s: %s" % (type(e).__name__, e)
    return _ST["kern"]


def available():
    """Ayar izin veriyorsa ve numba yüklenebiliyorsa True."""
    if str(getattr(S, "ACCEL", "auto")).lower() == "numpy":
        return False
    return _load() is not None


def status():
    """Durum metni (arayüz / hata ayıklama için)."""
    if str(getattr(S, "ACCEL", "auto")).lower() == "numpy":
        return "numpy (ayar: ACCEL = numpy)"
    k = _load()
    return ("numba %s" % _ST["ver"]) if k is not None else ("numpy (numba yok: %s)" % _ST["err"])


def _prep(sc, cl):
    """Küme ağacını ve sahne dizilerini çekirdeğin istediği düz dizilere çevirir (kümede önbelleğe alınır)."""
    p = getattr(cl, "_nbprep", None)
    if p is not None and p[0] is sc:
        return p[1]
    nlev = len(cl.tlo)
    offs = np.zeros(nlev, dtype=np.int64)
    a = 0
    for l in range(nlev):
        offs[l] = a
        a += len(cl.tlo[l])
    f64 = lambda x: np.ascontiguousarray(x, dtype=np.float64)
    arr = (f64(sc.N), f64(sc.A), f64(sc.B), f64(sc.v0N), f64(sc.v0A), f64(sc.v0B),
           np.ascontiguousarray(cl.order, dtype=np.int64), f64(cl.lo), f64(cl.hi),
           f64(np.concatenate(cl.tlo)), f64(np.concatenate(cl.thi)), offs,
           np.asarray(cl.tcnt, dtype=np.int64), int(nlev), int(cl.F), int(cl.G), int(cl.SZ), int(cl.K))
    cl._nbprep = (sc, arr)
    return arr


def _packed(sc, cl):
    """closest_batch için: üçgen verisi küme sırasında tek dizide (kümede önbelleğe alınır)."""
    p = getattr(cl, "_nbpack", None)
    if p is not None and p[0] is sc:
        return p[1]
    pr = _prep(sc, cl)
    N, A, B, v0N, v0A, v0B, order = pr[:7]
    q = np.maximum(order.ravel(), 0)                     # dolgu yuvaları (-1) çekirdekte atlanır
    pk = np.empty((len(q), 12), dtype=np.float64)
    for k, (v3, v1) in enumerate(((N, v0N), (A, v0A), (B, v0B))):
        pk[:, 4 * k:4 * k + 3] = v3[q]
        pk[:, 4 * k + 3] = v1[q]
    arr = (pk,) + pr[6:]
    cl._nbpack = (sc, arr)
    return arr


def cluster_order(c, leaf):
    """Küme sırası (accel._Clusters): numba varsa kd bölmesi, yoksa None (Morton sırası kullanılır)."""
    if not available():
        return None
    try:
        return _load().kd_order(np.ascontiguousarray(c, dtype=np.float64), int(leaf))
    except Exception:
        return None


def closest(sc, cl, O, D, tk=None, tmax=None, step=65536):
    """accel._closest_general ile aynı sözleşme: (tb, ib). tmax: None / sayı / ışın başına dizi."""
    kern = _load()
    R = len(O)
    if tmax is not None and np.ndim(tmax) > 0:
        tb = np.array(tmax, dtype=np.float64)
    else:
        tb = np.full(R, np.inf if tmax is None else float(tmax))
    ib = np.full(R, -1, dtype=np.int64)
    if R == 0:
        return tb, ib
    O = np.ascontiguousarray(O, dtype=np.float64)
    D = np.ascontiguousarray(D, dtype=np.float64)
    prep = _packed(sc, cl)
    tol = float(S.TIE_TOL) * sc.diag
    slack = tol + 1e-9 * sc.diag
    tl = bool(S.TIE_LAST)
    for s in range(0, R, step):
        if tk is not None:
            tk()
        kern.closest_batch(O[s:s + step], D[s:s + step], tb[s:s + step], ib[s:s + step], *prep, tol, slack, tl)
    return tb, ib


def raster_rows(sc, boxes, r0, r1, w, sx, sy, rays, mask, sel):
    """accel.raster_rows'un numba yolu (aynı sonuç): (t, id), (r1-r0, w)."""
    kern = _load()
    n = (r1 - r0) * w
    out_t, out_i = np.full(n, np.inf), np.full(n, -1, dtype=np.int64)
    if mask is None:
        want = np.arange(n)
        slot = want
    else:
        want = np.nonzero(mask[r0:r1].ravel())[0]
        slot = np.full(n, -1, dtype=np.int64)
        slot[want] = np.arange(len(want))
    if len(want) and len(sel):
        O, D = rays(want % w, r0 + want // w, sx, sy)
        O = np.ascontiguousarray(np.atleast_2d(O), dtype=np.float64)
        D = np.ascontiguousarray(D, dtype=np.float64)
        bx0, bx1, by0, by1, _valid = boxes
        lim = lambda v, lo, hi: np.clip(v, lo, hi).astype(np.int64)
        tmin, tsel, ib = np.full(len(want), np.inf), np.full(len(want), np.inf), np.full(len(want), -1, dtype=np.int64)
        kern.raster_tris(np.asarray(sel, dtype=np.int64), lim(np.ceil(bx0[sel] - sx), 0, w), lim(np.floor(bx1[sel] - sx), -1, w - 1),
                         lim(np.ceil(by0[sel] - sy), r0, r1), lim(np.floor(by1[sel] - sy), r0 - 1, r1 - 1), r0, w,
                         slot, O, 0 if len(O) == 1 else 1, D, sc.N, sc.A, sc.B, sc.v0N, sc.v0A, sc.v0B,
                         float(sc.diag * S.TIE_TOL), bool(S.TIE_LAST), tmin, tsel, ib)
        out_t[want], out_i[want] = tsel, ib
    return out_t.reshape(-1, w), out_i.reshape(-1, w)


def shadow_pairs(sc, P, L, sub, start, cnt, ids, tm=None):
    """accel._LightGrid._pairs'in numba yolu: (len(sub),) bool; tm verilirse en yakın engel mesafesi içine yazılır."""
    kern = _load()
    res = np.zeros(len(sub), dtype=bool)
    kern.shadow_pairs(np.ascontiguousarray(P, dtype=np.float64), np.ascontiguousarray(L, dtype=np.float64), sub, start, cnt, ids,
                      sc.N, sc.A, sc.B, sc.v0N, sc.v0A, sc.v0B, res, tm if tm is not None else np.zeros(0), tm is not None)
    return res


def warm_primary(sc):
    """Görünürlük ve gölge çekirdeklerini render'dan ÖNCE (fork öncesi, ana süreçte) derler / yükler."""
    if not available():
        return
    try:
        z = np.zeros(1, dtype=np.int64)
        box = tuple(np.full(sc.count, v) for v in (0.0, 0.0, 0.0, 0.0)) + (None,)
        for o_ in (np.zeros(3), np.zeros((1, 3))):
            raster_rows(sc, box, 0, 1, 1, 0.0, 0.0, lambda px, py, sx, sy: (o_, np.array([[0.0, 0.0, 1.0]])), None, z)
        shadow_pairs(sc, np.zeros((1, 3)), np.array([0.0, 0.0, 1.0]), z, z, z + 1, z)
        shadow_pairs(sc, np.zeros((1, 3)), np.array([0.0, 0.0, 1.0]), z, z, z + 1, z, np.full(1, np.inf))
    except Exception as e:
        _ST["kern"], _ST["err"] = None, "%s: %s" % (type(e).__name__, e)


def ao_blur(ao, have, obj, nrm, tt, hit, R, nthr=8):
    """render._ao_blur'un numba yolu: (acc, wsum). Satır bantlarına bölünüp iş parçacıklarında (nogil) çalışır."""
    kern = _load()
    h, w = hit.shape
    ao3 = np.ascontiguousarray(ao.reshape(h, w, -1), dtype=np.float32)
    acc = np.zeros(ao3.shape, dtype=np.float32)
    wsum = np.zeros((h, w), dtype=np.float32)
    args = (ao3, np.ascontiguousarray(have, dtype=np.float32), np.ascontiguousarray(obj, dtype=np.int32),
            np.ascontiguousarray(nrm, dtype=np.float32), np.ascontiguousarray(tt, dtype=np.float32),
            np.ascontiguousarray(hit, dtype=np.bool_), int(R))
    n = max(1, min(int(nthr), h // 8))
    if n == 1:
        kern.ao_blur_rows(*args, 0, h, acc, wsum)
    else:
        import threading
        edges = [h * i // (n * 4) for i in range(n * 4 + 1)]
        jobs = list(zip(edges[:-1], edges[1:]))
        lock = threading.Lock()

        def work():
            while True:
                with lock:
                    if not jobs:
                        return
                    r0, r1 = jobs.pop()
                kern.ao_blur_rows(*args, r0, r1, acc, wsum)
        ts = [threading.Thread(target=work) for _ in range(n)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    return acc.reshape(ao.shape), wsum


def warm(sc, cl):
    """Çekirdeği render'dan ÖNCE (fork öncesi, ana süreçte) derler/yükler; çocuk süreçler hazır kodu miras alır."""
    if not available():
        return
    try:
        c = np.asarray(sc.tri[0]).mean(0)
        closest(sc, cl, np.tile(c, (8, 1)), np.tile((0.0, 0.0, 1.0), (8, 1)), None, 1.0)
    except Exception as e:
        _ST["kern"], _ST["err"] = None, "%s: %s" % (type(e).__name__, e)


def _find_python():
    """FreeCAD'in Python yorumlayıcısı (AppImage / Windows paketi / sistem)."""
    names = ("python.exe", "python3.exe", "python", "python3") if os.name == "nt" else ("python", "python3")
    dirs = [os.path.dirname(sys.executable), os.path.join(sys.exec_prefix, "bin"), sys.exec_prefix,
            os.path.join(sys.exec_prefix, "Scripts")]
    for d in dirs:
        for n in names:
            p = os.path.join(d, n)
            if os.path.isfile(p):
                return p
    return shutil.which("python3") or shutil.which("python")


def install(log=None):
    """numba'yı FreeCAD'in Python'una dokunmadan libs_dir() içine pip ile kurar. Döner: (başarılı, çıktı)."""
    py = _find_python()
    if not py:
        return False, "Python yorumlayıcısı bulunamadı"
    d = libs_dir()
    os.makedirs(d, exist_ok=True)
    r = subprocess.run([py, "-m", "pip", "install", "--no-deps", "--upgrade", "--target", d,
                        "--disable-pip-version-check", "numba", "llvmlite"], capture_output=True, text=True, timeout=900)
    out = (r.stdout or "") + (r.stderr or "")
    if log:
        log(out)
    import importlib
    importlib.invalidate_caches()                        # yol önceden sys.path'teyse yeni kurulan paketler görünsün
    _ST.update(tried=False, kern=None, err="", ver="")   # yeniden başlatmadan algılansın (bir sonraki _load yeniden dener)
    return r.returncode == 0, out[-2000:]
