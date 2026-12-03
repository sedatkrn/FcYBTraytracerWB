# -*- coding: utf-8 -*-
"""Blender Cycles köprüsü: Godot köprüsünün glb+json paketini Blender'a verip Cycles ile render eder.

Tek kare: `render`. Animasyon (Sahne Editörü > Video Al > Blender Cycles): `render_animation`. Sahne BİR KEZ glb'ye
aktarılır; her karede hareket izleri uygulanıp her nesnenin katı cisim dönüşümü köşelerinden çıkarılır (Kabsch) ve
json'a yazılır. Blender TEK süreçte açılır, her karede yalnız nesne / kamera matrislerini değiştirip render eder
(kalıcı veri: BVH yeniden kurulmaz). Hareketin kaynağı ne olursa olsun (Assembly simülasyonu, anahtar kare, iç içe
bağlantı) aynı yolla çalışır; ad eşlemesi gerekmez."""
import json
import os
import shutil
import subprocess
import sys

from . import godot_bridge as gb
from . import settings as S
from . import textures as _tex
from . import render as _render

TEMPLATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "blender_template", "render_scene.py")


def find_blender(path=None):
    cands = [path, os.environ.get("YBT_BLENDER"), getattr(S, "BLENDER_EXE", ""), shutil.which("blender"),
             os.path.expanduser("~/Applications/blender-5.2.2-linux-x64/blender")]
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def build_package(scene, outdir, **kw):
    gb.EXPORT_BUMP = True
    try:
        pkg = gb.build_package(scene, outdir, **kw)
    finally:
        gb.EXPORT_BUMP = False
    with open(pkg["json"], "r", encoding="utf-8") as f:
        cfg = json.load(f)
    glass = {}
    for i, m in enumerate(scene.mtable):
        if m and float(m.get("transp", 0.0)) > 0.05:
            glass[str(i + 1)] = dict(transp=float(m["transp"]), ior=float(m.get("ior", 1.45)),
                                     refl=float(m.get("refl", 0.0)) if bool(getattr(S, "REFLECTIONS", True)) else 0.0)
    try:                                                       # YBT malzemesi atanmamış ama FreeCAD'de saydam nesneler:
        import numpy as _np                                    # yerleşik motor bunları genel IOR ile kırar (render.py ior_tab[0])
        if bool(getattr(S, "GLASS", True)) and bool(((_np.asarray(scene.mid) == 0) & (_np.asarray(scene.alpha) < 0.95)).any()):
            glass["0"] = dict(transp=-1.0, ior=float(S.IOR) if bool(getattr(S, "REFRACTION", True)) else 1.0, refl=0.0)
    except Exception:
        pass
    for i, m in enumerate(scene.mtable):
        if m and str(i + 1) in glass:
            glass[str(i + 1)]["absorb"] = float(m.get("absorb", 0.0))
    cfg["mat_glass"] = glass
    cfg["mat_lum"] = {str(i + 1): float(m.get("lum", 0.0)) for i, m in enumerate(scene.mtable) if m}
    cfg["mat_coat"] = {str(i + 1): float(m.get("coat", 0.0)) for i, m in enumerate(scene.mtable) if m and float(m.get("coat", 0.0)) > 0.0}
    cfg["mat_absorb"] = {str(i + 1): float(m.get("absorb", 0.0)) for i, m in enumerate(scene.mtable) if m and float(m.get("absorb", 0.0)) > 0.0}
    cfg["mat_spec"] = {str(i + 1): min(max(float(m.get("spec", 0.04)), 0.0), 1.0) for i, m in enumerate(scene.mtable)
                       if m and float(m.get("transp", 0.0)) <= 0.05 and float(m.get("metal", 0.0)) < 0.5}
    bump = {}
    for i, m in enumerate(scene.mtable):
        if not m or float(m.get("bump_height", 1.0)) <= 0.0:
            continue
        bl, cl = gb._gray_layer(m, "bump"), gb._color_layer(m)
        if bl is None:
            continue
        # aynı görüntü+yerleşim: renk düğümünün parlaklığı; farklıysa glb'deki ayrı bump PNG'si + kendi UV kümesi (extras.ybt.bump)
        same = cl is not None and bl.get("tex") == cl.get("tex") and gb._same_place(bl, cl)
        sz = float(bl.get("tex_scale", 0.0))                      # doku genişliği (sahne birimi): yerleşik motordaki size_ref ile aynı
        if sz <= 0.0:
            try:
                sz = float(_tex.load(bl["tex"], bl.get("tile")).rel) * float(scene.diag)
            except Exception:
                sz = 0.1 * float(scene.diag)
        bump[str(i + 1)] = dict(height=float(m.get("bump_height", 1.0)), invert=bool(bl.get("invert", False)),
                                opacity=float(bl.get("opacity", 1.0)), same=bool(same), size=sz,
                                lo=float(m.get("bump_lo", 0.0)), hi=float(m.get("bump_hi", 1.0)))
    cfg["mat_bump"] = bump
    cfg["mat_stoch"] = {}
    for i, m in enumerate(scene.mtable):                       # renk katmanı stokastik döşemeli malzemeler (Blender'da hex-tiling düğümleri)
        cl = gb._color_layer(m) if m else None
        if cl is not None and cl.get("tile") == "stochastic":
            cfg["mat_stoch"][str(i + 1)] = True
    cfg["bump_rel"] = float(getattr(_render, "BUMP_REL", 0.012))
    with open(pkg["json"], "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=1)
    return pkg


def run_blender(exe, pkg, out_png, samples=64, device="CPU", timeout=3600):
    cmd = [exe, "-b", "--factory-startup", "-P", TEMPLATE, "--", pkg["json"], pkg["glb"], os.path.abspath(out_png), str(samples), device]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    for ln in (p.stdout + p.stderr).splitlines():
        if ln.startswith(("YBT_", "Error", "Traceback")) or "Error" in ln:
            print("[YBT Cycles] " + ln)
    if not os.path.isfile(out_png):
        raise RuntimeError("Blender çıktı üretmedi:\n" + (p.stdout + p.stderr)[-1500:])
    return out_png


def render(scene, out_png, blender=None, samples=64, device="CPU", workdir=None, keep=False, **kw):
    import tempfile
    exe = find_blender(blender)
    if exe is None:
        raise RuntimeError("Blender bulunamadı.")
    tmp = os.path.abspath(workdir) if workdir else tempfile.mkdtemp(prefix="ybt_cycles_")
    pkg = build_package(scene, tmp, **kw)
    try:
        return run_blender(exe, pkg, out_png, samples, device)
    finally:
        if not keep and workdir is None:
            shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------- animasyon
def _rigid(A, B):
    """A -> B katı cisim dönüşümü (Kabsch): B ~ A @ R.T + t. Döner: (R 3x3, t 3)."""
    import numpy as np
    ca, cb = A.mean(0), B.mean(0)
    H = (A - ca).T @ (B - cb)
    U, _s, Vt = np.linalg.svd(H)
    d = 1.0 if np.linalg.det(Vt.T @ U.T) >= 0 else -1.0
    R = Vt.T @ np.diag([1.0, 1.0, d]) @ U.T
    return R, cb - R @ ca


def _obj_points(scene, oid, cap=400):
    """Nesnenin köşelerinden eşit aralıklı en çok `cap` üçgen (dünya koordinatı, mm)."""
    import numpy as np
    sel = np.nonzero(scene.oid == oid)[0]
    if len(sel) > cap:
        sel = sel[np.linspace(0, len(sel) - 1, cap).astype(np.int64)]
    return (np.asarray(scene.tri[sel], dtype=np.float64) + np.asarray(scene.center, dtype=np.float64)).reshape(-1, 3)


def _cam_cfg(camera, center, k):
    """Kamera -> Blender betiğinin beklediği sözlük (build_package ile aynı dönüşüm)."""
    import math
    import numpy as np
    camera = dict(camera)
    fwd, _right, up = gb._cam_basis(camera)
    pos = (np.asarray(camera["pos"], dtype=np.float64) - center) * gb.MM * k
    c = dict(pos=[float(x) for x in gb._to_gl(pos)], fwd=[float(x) for x in gb._to_gl(fwd)],
             up=[float(x) for x in gb._to_gl(up)], persp=bool(camera.get("persp", True)))
    if c["persp"]:
        c["fov"] = float(math.degrees(float(camera["size"])))
    else:
        c["size"] = float(camera["size"]) * gb.MM * k
    return c


def collect_motion(doc, anim_scene, base, tess_cache, frames, camera_fn=None, busy=None):
    """Her karede izleri uygular, sahneyi önbellekten toplar, hareket eden nesnelerin dönüşümünü çıkarır.

    Dönüşüm sahne toplayıcının sakladığı nesne yerleşiminden KESİN olarak hesaplanır: D = P_kare · P_0⁻¹ (üçgenleme
    önbelleği köşeleri tam olarak bu yerleşimle taşır). İlk sürüm dönüşümü köşelerden Kabsch ile tahmin ediyordu;
    sahne yapısı üçgenleri kareler arasında yeniden sıraladığından eşleşme bozuluyor, dönen disk yalpalıyor, sürgüye
    olmayan bir dönme geliyordu (artık 6-110 mm). Kabsch yalnız yerleşimi okunamayan nesnelerde yedek.

    base: kare 0'ın prepare_scene çıktısı (glb bundan yazılır). Döner: (objs, cams) — objs: {düğüm adı: [kare başına
    4x4 (Blender'da holder'a göre yerel, metre)]}, cams: kare başına kamera sözlüğü ya da None (kamera sabit).
    busy(i, n) False dönerse None döner (iptal).
    """
    import numpy as np
    from . import api, freecad_scene as _fs
    c0 = np.asarray(base.center, dtype=np.float64)
    tol = 1e-6 * float(base.diag)
    base_onames = list(base.onames)
    pl0 = getattr(base, "obj_pl", None)
    # pl0 var -> karede yalnız yerleşim lazım, HAFİF toplama yeter (üçgenleme/ön hesap atlanır: ~3-5 kat hızlı).
    # pl0 yoksa (olmamalı, ama güvenlik için) eski yol: tam sahne + köşelerden Kabsch.
    pts0 = {} if pl0 is not None else {oid: _obj_points(base, oid) for oid in range(len(base_onames))}
    mats = {oid: [] for oid in range(len(base_onames))}
    moved = set()
    cams, cam_moves = [], False
    probe = None
    if pl0 is not None:                                   # yolları bir kez çöz, karede yalnız matrisi oku
        try:
            p = _fs.PlacementProbe(doc)
            probe = p if (p.trusted and list(p.onames) == base_onames) else None
        except Exception:
            probe = None
    for i, f in enumerate(frames):
        if busy is not None and busy(i, len(frames)) is False:
            return None
        anim_scene.apply(doc, f)
        if probe is not None:
            cur_onames, plf = probe.read()
        elif pl0 is not None:
            cur_onames, plf = _fs.collect_placements(doc)
        else:
            cur = api.prepare_scene(doc, tess_cache=tess_cache)
            cur_onames, plf = list(cur.onames), None
        if list(cur_onames) != base_onames:
            raise RuntimeError("Kare %d: sahnedeki nesneler değişti (görünürlük?); Cycles animasyonu nesne listesi "
                               "sabit kalmalı." % f)
        for oid in range(len(base_onames)):
            A = pts0.get(oid)
            if pl0 is not None:
                D = plf[oid] @ np.linalg.inv(pl0[oid])
                if float(np.abs(D - np.eye(4)).max()) <= 1e-9:
                    mats[oid].append(None)
                    continue
                R, t = D[:3, :3], D[:3, 3]
                T = np.eye(4)
                T[:3, :3] = R
                T[:3, 3] = (R @ c0 + t - c0) * gb.MM
                mats[oid].append(T)
                moved.add(oid)
                continue
            B = _obj_points(cur, oid)
            if len(B) != len(A):
                raise RuntimeError("Kare %d: '%s' nesnesinin şekli değişti; yalnız katı cisim hareketi aktarılabilir."
                                   % (f, base.onames[oid]))
            if float(np.abs(B - A).max()) <= tol:
                mats[oid].append(None)
                continue
            R, t = _rigid(A, B)
            T = np.eye(4)
            T[:3, :3] = R
            T[:3, 3] = (R @ c0 + t - c0) * gb.MM               # Blender yereli = (x - c0) * MM (eksenler aynı)
            mats[oid].append(T)
            moved.add(oid)
        if camera_fn is not None:
            cam = camera_fn()
            cams.append(cam)
            if cam is not None and i > 0 and cams[0] is not None and cam != cams[0]:
                cam_moves = True
    if probe is not None:                                 # güvenlik ağı: son karede sondayı tam toplamayla karşılaştır
        chk_onames, chk_pl = _fs.collect_placements(doc)  # (sonda ağacı yeniden gezmez: nesne eklenip silinmesini de burada yakalarız)
        _, last_pl = probe.read()
        if list(chk_onames) != base_onames or float(np.abs(chk_pl - last_pl).max()) > 1e-6:
            raise RuntimeError("Hareket çıkarma doğrulaması tutmadı (sahne kareler arasında değişti); "
                               "yeniden deneyin ya da nesne görünürlüklerini sabit tutun.")
    objs = {}
    eye = [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]
    for oid in sorted(moved):
        objs[base.onames[oid]] = [eye if m is None else [[float(v) for v in row] for row in m] for m in mats[oid]]
    return objs, (cams if cam_moves else None)


def render_animation(doc, anim_scene, folder, width, height, camera, samples=64, device="GPU",
                     progress=None, busy=None, skip_existing=False, blender=None, lights=None):
    """Sahne Editörü aralığını Cycles ile PNG kare dizisine render eder. Döner: (dosyalar, iptal_edildi_mi).

    progress(i, n, kare_no, saniye): bir kare yazılınca. busy(metin) arayüz için sık çağrılır; False dönerse iptal.
    """
    import tempfile
    import threading
    import time
    from queue import Queue, Empty
    import numpy as np
    from . import api, video as _video
    exe = find_blender(blender)
    if exe is None:
        raise RuntimeError("Blender bulunamadı (Seçenekler'de yolunu verin ya da YBT_BLENDER ortam değişkeni).")
    os.makedirs(folder, exist_ok=True)
    frames = list(range(anim_scene.start, anim_scene.end + 1))
    n = len(frames)
    aspect = float(width) / float(height)

    def say(txt):
        return busy is None or busy(txt) is not False

    cache = {}
    anim_scene.apply(doc, frames[0])
    base = api.prepare_scene(doc, tess_cache=cache, camera=None, aspect=aspect)
    cam0 = camera
    if cam0 is None:
        cam0 = api.fit_camera(base)
    tmp = tempfile.mkdtemp(prefix="ybt_cycles_anim_")
    try:
        if not say(T_("Blender için sahne hazırlanıyor...")):
            return [], True
        pkg = build_package(base, tmp, camera=cam0, aspect=aspect, lights=lights, width=int(width), supersample=1)
        with open(pkg["json"], "r", encoding="utf-8") as f_:
            cfg = json.load(f_)
        cfg["size"] = [int(width), int(height)]
        k = float(cfg["scale"])
        c0 = np.asarray(base.center, dtype=np.float64)

        cam_fn = None
        try:
            from . import cameraobj
            co = cameraobj.active_camera(doc)
            if co is not None and any(t.obj_name == co.Name for t in anim_scene.tracks):
                cam_fn = lambda: _cam_cfg(cameraobj.render_camera(co)[0], c0, k)
        except Exception:
            cam_fn = None

        def busy_motion(i, nn):
            return say(T_("Hareket çıkarılıyor: kare %d / %d") % (i + 1, nn))
        res = collect_motion(doc, anim_scene, base, cache, frames, cam_fn, busy_motion)
        if res is None:
            return [], True
        objs, cams = res
        if cams is not None:
            for c in cams:
                c["keep"] = cfg["camera"].get("keep", "height")
        paths = [_video.frame_path(folder, i) for i in range(n)]
        cfg["anim"] = dict(objs=objs, cams=cams, paths=[os.path.abspath(p) for p in paths],
                           skip=[bool(skip_existing and os.path.isfile(p) and os.path.getsize(p) > 0) for p in paths])
        with open(pkg["json"], "w", encoding="utf-8") as f_:
            json.dump(cfg, f_)
        anim_scene.apply(doc, frames[0])

        cmd = [exe, "-b", "--factory-startup", "-P", TEMPLATE, "--", pkg["json"], pkg["glb"],
               os.path.abspath(paths[0]), str(int(samples)), device]
        if not say(T_("Blender açılıyor...")):
            return [], True
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        q = Queue()

        def reader():
            for ln in proc.stdout:
                q.put(ln.rstrip("\n"))
            q.put(None)
        threading.Thread(target=reader, daemon=True).start()
        done, tail, t_last, eof = 0, [], time.time(), False
        t_start = time.time()
        try:
            while True:
                try:
                    ln = q.get(timeout=0.1)
                except Empty:
                    ln = ""
                if ln is None:
                    eof = True
                    break
                if ln:
                    tail = (tail + [ln])[-40:]
                    if ln.startswith("YBT_FRAME "):
                        done = int(ln.split()[1]) + 1
                        now = time.time()
                        if progress is not None:
                            progress(done, n, frames[done - 1], now - t_last)
                        t_last = now
                    elif ln.startswith(("YBT_WARN", "YBT_GPU", "YBT_INFO")):
                        print("[YBT Cycles] " + ln)
                txt = T_("Cycles: kare %d / %d hesaplanıyor... %d sn") % (min(done + 1, n), n, int(time.time() - t_last))
                if not say(txt):
                    proc.terminate()
                    try:
                        proc.wait(10)
                    except Exception:
                        proc.kill()
                    return [p for p in paths[:done]], True
        finally:
            if proc.poll() is None and not eof:
                proc.kill()
        proc.wait()
        if done < n:
            raise RuntimeError("Blender animasyonu bitirmedi (%d / %d kare):\n%s" % (done, n, "\n".join(tail[-15:])))
        return paths, False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def T_(s):
    try:
        from .i18n import T
        return T(s)
    except Exception:
        return s
