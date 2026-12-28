# -*- coding: utf-8 -*-
"""Malzeme küçük resimleri (görselli malzeme listesi): numune gövdesi, stüdyo ortamı ve önbellek.

Hazır malzemelerin resimleri eklentiyle gelir (thumbs/<anahtar>.jpg, tools/make_thumbs.py üretir). Kullanıcı malzemelerininki
ilk gösterildiğinde yerleşik motorla çizilip <FreeCAD kullanıcı verisi>/YBTRayTracer/thumbs içine yazılır. Dosya adı malzeme
TANIMININ özetidir: malzeme değişince resmi de kendiliğinden yenilenir."""
import hashlib
import json
import os

import numpy as np

from . import activeset as _aset
from . import materials as M
from .core import Scene

SIZE = 128
_VER = "1"                                       # numune / ışık değişince artırılır (eski önbellek kullanılmaz)
_HERE = os.path.dirname(os.path.abspath(__file__))
_ENV = [None]


def studio_settings(**over):
    """Fabrika ayarlarından önizleme ayar kopyası: panelden, belgeden ve sahnenin ışıklarından bağımsız."""
    from . import userdefaults as _ud
    ns = _aset.snapshot(**_ud.FACTORY)
    ns._OBJ_LIGHTS, ns._KEEP_LAST, ns.QUICK_PASS = None, True, False
    ns.LIGHT_MODE, ns.FLARE, ns.BLOOM, ns.THREADS, ns.PARALLEL = "legacy", False, False, 1, "thread"
    for k, v in over.items():
        setattr(ns, k, v)
    return ns


def _studio_env():
    """Koyu gri stüdyo: solda büyük, sağda ince, tepede geniş ışık kutusu (metallerde okunaklı yansıma)."""
    if _ENV[0] is None:
        from .envmap import Env
        h, w = 256, 512
        lat = (0.5 - (np.arange(h) + 0.5) / h) * 180.0
        lon = ((np.arange(w) + 0.5) / w - 0.5) * 360.0
        img = np.empty((h, w, 3))
        img[:] = (0.03 + 0.07 * np.clip((lat + 90.0) / 180.0, 0, 1))[:, None, None]

        def box(lo0, lo1, la0, la1, lum, soft=5.0):
            f = lambda v, a, b: np.clip((v - a) / soft + 0.5, 0, 1) * np.clip((b - v) / soft + 0.5, 0, 1)
            img[:] += (f(lat, la0, la1)[:, None] * f(lon, lo0, lo1)[None, :] * lum)[..., None]
        box(-178, -118, 8, 62, 3.2)              # sol ön (kamera -Y'de: boylam -90)
        box(-52, -30, -5, 60, 2.0)               # sağ ön, ince
        box(-180, 180, 74, 91, 2.2)              # tepe
        box(60, 120, 18, 42, 0.9)                # arka
        _ENV[0] = Env(img.astype(np.float32), auto_sun=False, name="Stüdyo")
    return _ENV[0]


def _lathe(prof, seg=72):
    a = np.linspace(0, 2 * np.pi, seg + 1)
    r, z = np.array(prof, dtype=np.float64).T
    P = np.stack([np.outer(r, np.cos(a)), np.outer(r, np.sin(a)), np.repeat(z[:, None], seg + 1, 1)], 2)
    p, q, s, t = P[:-1, :-1], P[:-1, 1:], P[1:, 1:], P[1:, :-1]
    T = np.concatenate([np.stack([p, q, s], 2).reshape(-1, 3, 3), np.stack([p, s, t], 2).reshape(-1, 3, 3)])
    n = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    return T[n > 1e-9]


def _sample_body():
    """Numune: yuvarlak kaideye oturan, omzunda oluk ve tepesinde çanak bulunan gövde (düz, eğri, içbükey ve keskin kenar bir arada)."""
    prof = [(0, 0), (0.80, 0), (0.86, 0.05), (0.86, 0.20), (0.80, 0.26), (0.60, 0.28), (0.60, 0.36)]
    cz, R = 1.16, 1.0

    def arc(a0, a1, n):
        for t in np.radians(np.linspace(a0, a1, n)):
            prof.append((R * np.cos(t), cz + 0.92 * R * np.sin(t)))
    arc(-52, 24, 26)
    x, z = prof[-1]
    prof.extend([(x - 0.09, z + 0.005), (x - 0.10, z + 0.09)])               # oluk
    arc(33, 62, 14)
    x, z = prof[-1]
    prof.extend([(x - 0.05, z + 0.015)] + [(x * c, z - 0.16 * (1 - c * c)) for c in np.linspace(0.84, 0, 12)])   # çanak
    return _lathe(prof)


def _thumb_scene(mat):
    from .surface_ui import _scaled_layers
    mat = _scaled_layers(mat)
    body = _sample_body()
    half = 14.0
    g = [((-half, -half, 0), (half, -half, 0), (half, half, 0)), ((-half, -half, 0), (half, half, 0), (-half, half, 0))]
    tris = np.concatenate([body, np.array(g, dtype=np.float64)])
    k = len(body)
    col = np.tile((0.7, 0.7, 0.72) if mat["color"] is None else mat["color"], (len(tris), 1)).astype(np.float64)
    col[k:] = (0.36, 0.37, 0.39)
    al = np.ones(len(tris))
    al[:k] = 1.0 - mat["transp"]
    mid = np.zeros(len(tris), dtype=np.int32)
    mid[:k] = 1
    oid = np.where(mid > 0, 0, -1).astype(np.int32)
    return Scene(tris, col, al, mid, [mat], oid=oid, onames=["numune"])


def render_thumb(mat, size=SIZE):
    """Malzemenin küçük resmi: (size, size, 3) uint8."""
    from .render import render
    env = _studio_env()
    ns = studio_settings(_ENV_OBJ=env, ENV_MODE="hdri", ENV_SUN=False, ENV_KEEP_LIGHTS=True, ENV_SAMPLES=16, AMBIENT=0.0, AA=2, BOUNCES=4,
                         TONEMAP="soft", ENV_INTENSITY=0.85, EXPOSURE=1.3, SPEC=0.0,
                         LIGHTS=[dict(on=True, h=-42.0, v=48.0, color=(1.0, 0.98, 0.95), power=1.0, shadow=True)], SOFT_SHADOW=6.0)
    pos, tgt = np.array([0.0, -6.2, 3.7]), np.array([0.0, 0.0, 0.98])
    cam = dict(pos=pos, fwd=tgt - pos, up=np.array([0.0, 0.0, 1.0]), persp=True, size=np.radians(22.5))
    return render(_thumb_scene(M.normalize(mat)), cam, size, size, tile=8, settings=ns)


# ------------------------------------------------------------------ önbellek
def key_of(mat):
    """Tanımın özeti (dosya adı)."""
    d = M.normalize(mat)
    if not d.get("tint"):                        # sonradan eklenen alan: kullanılmıyorsa eski özetler (resimler) geçerli kalsın
        d.pop("tint", None)
    s = json.dumps(d, sort_keys=True, ensure_ascii=False, default=list)
    return hashlib.md5((_VER + s).encode("utf-8")).hexdigest()[:16]


def user_dir():
    from .nbtrace import _user_dir
    return os.path.join(_user_dir(), "thumbs")


def find(mat):
    """Hazır resmin yolu; yoksa None."""
    k = key_of(mat) + ".jpg"
    for d in (os.path.join(_HERE, "thumbs"), user_dir()):
        p = os.path.join(d, k)
        if os.path.isfile(p):
            return p
    return None


def save(img, path, quality=90):
    from PySide import QtGui
    a = np.ascontiguousarray(img)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return QtGui.QImage(a.data, a.shape[1], a.shape[0], 3 * a.shape[1], QtGui.QImage.Format_RGB888).copy().save(path, "JPG", quality)


def make(mat):
    """Resmi çizip kullanıcı önbelleğine yazar. Döner: yol ya da None."""
    p = os.path.join(user_dir(), key_of(mat) + ".jpg")
    return p if save(render_thumb(mat), p) else None
