# -*- coding: utf-8 -*-
"""Görünüm yansıma sondası: sahneyi, sahnenin ortasından 6 yöne (küp yüzleri) render ile pişirip tek bir 3x2 atlas olarak
shader'a verir. Parlak yüzeyler ve cam, nesneleri / zemini bu atlastan (kutu paralaksı düzeltmeli) yansıtır; render'ın
yansımasına yakın görünür, ama gerçek zamanlıdır. Pişirme arka plan iş parçacığında çalışır; sahne / ışık / malzeme /
ortam değişince (imza) yeniden pişirilir.

Gökyüzü ayrı tutulur (alfa): boşluğa bakan pikseller uzaklıktan bilinir; saydam yüzey varsa her yüz iki kez (siyah ve
beyaz arka planla) çizilir, fark = kapsama. Gökyüzü yerine
shader'daki tam çözünürlüklü HDRI kullanılır."""
import threading
import types

import numpy as np

FACE = 96
AW, AH = 512, 512            # atlas boyutu: ikinin kuvveti (Coin ikinin kuvveti olmayan dokuyu her karede yeniden ölçekleyebilir)
_AXES = [((1, 0, 0), (0, 0, 1)), ((-1, 0, 0), (0, 0, 1)), ((0, 1, 0), (0, 0, 1)),
         ((0, -1, 0), (0, 0, 1)), ((0, 0, 1), (0, -1, 0)), ((0, 0, -1), (0, 1, 0))]
# İmza: pişirilen görüntüyü değiştirebilecek HER ayar imzaya girmeli, yoksa sonda bayatlar. Eskiden elle yazılmış bir
# liste vardı ve eksikti: en görünür sonucu, panel ışıkları kipinde (LIGHT_MODE = "panel") ışığı çevirmek ya da gücünü
# değiştirmek sondayı yenilemiyordu; `signature`'a gelen `lights` yalnız NESNE ışıklarıdır, panel ışıkları S.LIGHTS'tadır.
# Eksik yönde hata sessiz (yanlış yansıma), fazla yönde hata ucuz (bir kez fazladan pişirme, 1,5 sn gecikmeyle), bu yüzden
# liste ters çevrildi: aşağıdakiler DIŞINDA her ayar imzaya girer. Yeni bir ayar eklendiğinde kendiliğinden kapsanır.
_SIG_SKIP = frozenset((
    # _bake bunları kendisi belirliyor (aşağıdaki ns.* atamaları): imzaya girerlerse boşuna yeniden pişer
    "AA", "PARALLEL", "THREADS", "SOFT_SHADOW", "AO", "GI", "ENV_BACKGROUND", "TONEMAP", "EXPOSURE",
    "FLARE", "BLOOM", "FLARE_SUN",
    # yukarıda kapatılan özelliklerin alt ayarları: kapalıyken sonucu değiştiremezler
    "AA_THRESH", "AO_RADIUS", "AO_SAMPLES", "AO_STEP", "AO_STRENGTH",
    "GI_AMBIENT", "GI_BLUR", "GI_CAVITY", "GI_SAMPLES", "GI_STRENGTH",
    "FLARE_INTENSITY", "FLARE_SUN_INTENSITY", "FLARE_SUN_STYLE", "BLOOM_RADIUS", "BLOOM_STRENGTH", "BLOOM_THRESHOLD",
    "SOFT_METHOD", "SOFT_MAX_TRIS", "SOFT_SCALE",
    # pikselleri değiştirmeyenler: çıktı, hız, oturum. TESS_FACTOR geometriyi değiştirir ama geometri zaten
    # sc.tri karmasıyla imzada; sonda kendi çözünürlüğünde (FACE) pişer, WIDTH'ten bağımsız.
    "WIDTH", "OUT_NAME", "OUT_TO", "DEBUG", "ACCEL", "TILE", "QUICK_PASS", "CULL_OFFSCREEN", "CULL_MARGIN",
    "TESS_FACTOR", "TIE_LAST", "TIE_TOL",
))
_SIG_KEYS = []                   # ilk kullanımda settings'ten kurulur (_sig_keys)


def _sig_keys():
    if not _SIG_KEYS:
        from . import settings as _S
        _SIG_KEYS.extend(sorted(k for k in vars(_S)
                                if k.isupper() and not k.startswith("_") and k not in _SIG_SKIP))
    return _SIG_KEYS

_st = {"want": None, "sig": None, "data": None, "ver": 0, "thread": None, "result": None, "pending": None}
_lock = threading.Lock()


def basis():
    """Yüz tabanları [(sağ, yukarı, ileri)] — render.camera_basis ile aynı."""
    from .core import camera_basis
    out = []
    for f, u in _AXES:
        r, uu, ff = camera_basis(np.array(f, float), np.array(u, float))
        out.append((r, uu, ff))
    return out


def signature(sc, lights, S):
    parts = [hash(sc.tri.tobytes()), hash(sc.colors.tobytes()), hash(sc.alpha.tobytes()), hash(sc.mid.tobytes()),
             repr(sc.mtable), repr(lights)]
    parts += [repr(getattr(S, k, None)) for k in _sig_keys()]
    return hash(tuple(parts))


def current():
    return _st["data"]


def take_result():
    """Biten pişirmeyi alır (varsa) ve geçerli sondayı günceller. Döner: yeni sonda mı?"""
    with _lock:
        r = _st["result"]
        _st["result"] = None
    if r is None:
        return False
    _st["data"] = r
    return True


def busy():
    t = _st["thread"]
    return t is not None and t.is_alive()


_TRI_ARR = ("tri", "colors", "alpha", "mid", "oid", "n_unit", "N", "A", "B", "v0N", "v0A", "v0B")


def _enclosing(sc, C):
    """C noktasını (dünya) İÇİNE alan kapalı nesnelerin oid'leri: nesne başına sarım sayısı (katı açı toplamı / 4 pi).

    Kapalı gövdenin malzemesinin içinde +-1, dışında ve iç boşluğunda (içi oyuk oda / ev) 0; açık yüzeylerde kesirli."""
    p = np.asarray(sc.tri, dtype=np.float64) - (np.asarray(C, dtype=np.float64) - sc.center)
    a, b, c = p[:, 0], p[:, 1], p[:, 2]
    la, lb, lc = (np.sqrt((x * x).sum(1)) for x in (a, b, c))
    num = (a * np.cross(b, c)).sum(1)
    den = la * lb * lc + (a * b).sum(1) * lc + (b * c).sum(1) * la + (c * a).sum(1) * lb
    om = 2.0 * np.arctan2(num, den)
    m = sc.oid >= 0
    if not m.any():
        return np.zeros(0, dtype=np.int64)
    w = np.bincount(sc.oid[m], weights=om[m]) / (4.0 * np.pi)
    return np.flatnonzero(np.abs(w) > 0.5)


def _without(sc, oids):
    """Sahnenin, verilen nesneler çıkarılmış sığ kopyası (merkez ve ölçek aynı kalır; özgün sahne değişmez)."""
    import copy
    keep = ~np.isin(sc.oid, oids)
    out = copy.copy(sc)
    for k in _TRI_ARR:
        setattr(out, k, getattr(sc, k)[keep])
    out.count = int(keep.sum())
    for k in ("_cache", "_sort_ctx", "_obj_bounds"):      # özgün üçgen sırasına bağlı önbellekler
        out.__dict__.pop(k, None)
    return out


def _distances(sc, C, F):
    """Atlasın her pikselinde C'den görünen yüzeyin uzaklığı (dünya birimi; boşluk 0). Gölgelendirici bununla sondada
    görünen noktanın yansıtan yüzün önünde mi arkasında mı kaldığını bilir (probelook)."""
    from .accel import _Clusters, _closest_general
    out = np.zeros((2 * F, 3 * F))
    g = (np.arange(F) + 0.5) / F * 2.0 - 1.0
    x, y = np.meshgrid(g, -g)
    cl = _Clusters(sc)
    O = np.tile(np.asarray(C, dtype=np.float64) - sc.center, (F * F, 1))
    for i, (r, u, f) in enumerate(basis()):
        D = f + x.reshape(-1, 1) * r + y.reshape(-1, 1) * u
        D /= np.sqrt((D * D).sum(1))[:, None]
        t, k = _closest_general(sc, cl, O, D)
        r0, c0 = (i // 3) * F, (i % 3) * F
        out[r0:r0 + F, c0:c0 + F] = np.where((k >= 0) & np.isfinite(t), t, 0.0).reshape(F, F)
    return out


def _bake(sc, lights, C, lo, hi, S, sig):
    from . import render as R
    ns = types.SimpleNamespace(**{k: getattr(S, k) for k in dir(S) if not k.startswith("__")})   # yalnız bu pişirmenin ayarları
    ns._KEEP_LAST = True
    ns.AA = 1
    # küçük render'da (96 px yüz) alt süreç çatallamak kazanç değil kayıp: 8 çocuk x 12 render, her çatallama
    # büyük FreeCAD sürecini kopyalıyor. Ölçüm (Test_Ev_Bahce, 138 bin üçgen): fork 28,2 sn ve arayüzde 312 ms'ye
    # varan takılma; iş parçacığı 4,8 sn ve en çok 14 ms.
    ns.PARALLEL = "thread"
    ns.THREADS = 4
    ns.SOFT_SHADOW = False
    ns.AO = False
    ns.GI = False
    ns.ENV_BACKGROUND = False
    ns.TONEMAP = "none"
    ns.EXPOSURE = 1.0
    ns.FLARE = False
    ns.BLOOM = False
    ns.FLARE_SUN = False
    ns._OBJ_LIGHTS = lights
    try:
        F = FACE
        # Sonda noktası kapalı bir gövdenin içine düşerse (tek nesneli sahnede hep böyle) o gövde her yönü kapatır ve
        # yüzeyler gökyüzü yerine gövdenin karanlık içini yansıtır: böyle nesneler pişirmeye girmez.
        inside = _enclosing(sc, C)
        if len(inside):
            sc = _without(sc, inside)
        empty = sc.count == 0                             # geriye nesne kalmadı: her yön gökyüzü (alfa 0)
        dist = np.zeros((2 * F, 3 * F)) if empty else _distances(sc, C, F)
        glassy = bool(getattr(S, "GLASS", False)) and bool(np.any(np.asarray(sc.alpha) < 0.999))
        rgb = np.zeros((2 * F, 3 * F, 3))
        al = np.zeros((2 * F, 3 * F))
        for i, (f, u) in enumerate(_AXES):
            if empty:
                break
            cam = dict(pos=np.array(C, float), fwd=f, up=u, persp=True, size=np.pi / 2.0)
            if not glassy:
                # saydam yüzey yok: alfa ikili ve uzaklıktan bilinir (0: boşluk). Gökyüzü gerçek renginde kalır: burada eskiden
                # işaret rengi (mor) vardı, ortam haritası yokken aynalı yüzeylerde yansıyıp görünüme sızıyordu
                img = R.render(sc, cam, F, F, shadows=True, settings=ns)
                if img is None:
                    return
                im = np.asarray(img, dtype=np.float64) / 255.0
                miss = dist[(i // 3) * F:(i // 3 + 1) * F, (i % 3) * F:(i % 3 + 1) * F] <= 0.0
                a = np.where(miss, 0.0, 1.0)
                outs = [np.where(miss[..., None], 0.0, im)]
            else:
                outs = []
                for col in ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0)):
                    ns.BG_TOP = ns.BG_BOTTOM = col
                    ns.SKY_GRADIENT = []
                    img = R.render(sc, cam, F, F, shadows=True, settings=ns)
                    if img is None:
                        return
                    outs.append(np.asarray(img, dtype=np.float64) / 255.0)
                a = np.clip(1.0 - (outs[1] - outs[0]).mean(2), 0.0, 1.0)
            r0, c0 = (i // 3) * F, (i % 3) * F
            rgb[r0:r0 + F, c0:c0 + F] = outs[0] ** 2.2
            al[r0:r0 + F, c0:c0 + F] = a
        dmax = max(float(dist.max()), 1e-6)
        ver = _st["ver"] + 1
        res = dict(sig=sig, ver=ver, C=tuple(float(x) for x in C), lo=tuple(float(x) for x in lo),
                   hi=tuple(float(x) for x in hi), rgb=rgb, al=al, dist=dist / dmax, dmax=dmax, basis=basis(), F=F)
        with _lock:
            if _st["sig"] == sig:
                _st["result"] = res
                _st["ver"] = ver
    except Exception:
        import traceback
        import FreeCAD
        FreeCAD.Console.PrintWarning("YBT yansıma sondası: " + traceback.format_exc() + "\n")


def request(sc, lights, S, delay=1.5):
    """Sahne / ışık / ayar imzası değiştiyse (delay sn sakinleşince) arka planda yeniden pişirir (ilk pişirme gecikmesiz).
    Işık sürüklerken her değişimde değil, bırakınca bir kez pişer. Döner: pişirme başladı mı?"""
    import time
    sig = signature(sc, lights, S)
    w = _st.get("want")
    if w is not None and w[3] == sig:
        return False
    if sig == _st["sig"]:
        _st["want"] = None
        return False
    due = time.time() + (0.0 if _st["data"] is None else float(delay))
    _st["want"] = (sc, lights, S, sig, due)
    return launch_due()


def launch_due():
    import time
    w = _st.get("want")
    if w is None or busy() or time.time() < w[4]:
        return False
    sc, lights, S, sig, _due = w
    _st["want"] = None
    _st["sig"] = sig
    flat = np.asarray(sc.tri, dtype=np.float64).reshape(-1, 3) + sc.center
    lo, hi = flat.min(0), flat.max(0)
    C = (lo + hi) / 2.0
    t = threading.Thread(target=_bake, args=(sc, lights, C, lo, hi, S, sig), daemon=True)
    _st["thread"] = t
    t.start()
    return True


def has_want():
    return _st.get("want") is not None


def reset():
    with _lock:
        _st["sig"] = None
        _st["data"] = None
        _st["result"] = None
        _st["pending"] = None
        _st["want"] = None


# ----------------------------------------------------------------------------------- GLSL
def _v3(v):
    return "vec3(%.6f, %.6f, %.6f)" % (float(v[0]), float(v[1]), float(v[2]))


def glsl(p):
    """probelook(P, D, F) -> vec4(önceden çarpılmış renk, kapsama). Tek "aux" birimi: renk üst yarıda; 0.5 aşağıda
    kırmızıda 8 x alfa, yeşilde uzaklık. F: P'den bakılan yarı uzayın yönü (yansımada yüzün normali, kırılmada ışının
    kendisi). Sondanın gördüğü nokta bu yarı uzayda değilse yansıyamaz: sonda sahnenin ortasında durduğu için dışa bakan
    yüzler aksi halde kendi iç yüzünü ve deliklerini yansıtıyordu; oralarda ortam görünür."""
    ff = ", ".join(_v3(b[2]) for b in p["basis"])
    fr = ", ".join(_v3(b[0]) for b in p["basis"])
    fu = ", ".join(_v3(b[1]) for b in p["basis"])
    half = 0.5 / p["F"]
    dg = float(np.linalg.norm(np.asarray(p["hi"]) - np.asarray(p["lo"])))
    return """vec4 probelook(vec3 P, vec3 D, vec3 F){
  D += vec3(1e-6);
  vec3 t1 = (%(LO)s - P) / D; vec3 t2 = (%(HI)s - P) / D;
  vec3 tm = max(t1, t2);
  float t = max(min(min(tm.x, tm.y), tm.z), 0.0);
  vec3 d = normalize(P + D * t - %(C)s);
  const vec3 FF[6] = vec3[6](%(FF)s);
  const vec3 FR[6] = vec3[6](%(FR)s);
  const vec3 FU[6] = vec3[6](%(FU)s);
  vec3 ad = abs(d);
  int ma = ad.x >= ad.y && ad.x >= ad.z ? 0 : (ad.y >= ad.z ? 1 : 2);
  int fi = ma * 2 + (d[ma] < 0.0 ? 1 : 0);
  float best = dot(d, FF[fi]);
  float x = dot(d, FR[fi]) / best, y = dot(d, FU[fi]) / best;
  float u = clamp(x * 0.5 + 0.5, %(H)s, 1.0 - %(H)s), v = clamp(0.5 - 0.5 * y, %(H)s, 1.0 - %(H)s);
  vec2 uv = vec2((float(fi - (fi / 3) * 3) + u) * %(FW)s, (float(fi / 3) + v) * %(FH)s);
  vec3 col = rgbm(texture2D(ENVU_AUX, uv));
  vec4 ad4 = texture2D(ENVU_AUX, uv + vec2(0.0, 0.5));
  float a = clamp(pow(ad4.r, 2.2), 0.0, 1.0);
  float front = smoothstep(%(E0)s, %(E1)s, dot(%(C)s + d * (ad4.g * %(DM)s) - P, F));
  return vec4(col, a) * front;
}
vec4 probeblur(vec3 P, vec3 D, float r, vec3 F){
  // pürüzlü yüzey: yansıma yönü etrafında koni içinde 1 + 8 örnek (r: koni yarıçapı, tanjant biriminde)
  vec4 acc = probelook(P, D, F);
  if (r < 0.01) return acc;
  vec3 up = abs(D.z) < 0.9 ? vec3(0.0, 0.0, 1.0) : vec3(1.0, 0.0, 0.0);
  vec3 T = normalize(cross(up, D)); vec3 B = cross(D, T);
  for (int k = 0; k < 8; k++) {
    float ang = 0.7853982 * float(k) + 0.3927;
    float rr = r * ((k & 1) == 0 ? 0.55 : 1.0);
    acc += probelook(P, normalize(D + rr * (cos(ang) * T + sin(ang) * B)), F);
  }
  return acc / 9.0;
}""" % dict(DM="%.6f" % p["dmax"], E0="%.6f" % (0.003 * dg), E1="%.6f" % (0.009 * dg), LO=_v3(p["lo"]), HI=_v3(p["hi"]), C=_v3(p["C"]), FF=ff, FR=fr, FU=fu, H="%.6f" % half,
                                                    FW="%.8f" % (p["F"] / float(AW)), FH="%.8f" % (p["F"] / float(AH)))
