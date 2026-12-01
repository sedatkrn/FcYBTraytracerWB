# -*- coding: utf-8 -*-
# FC YBT Raytracer -> Blender Cycles köprüsü: scene.json + scene.glb dosyalarından sahne kurar, Cycles ile bir kare render eder.
# Kullanım: blender -b --factory-startup -P render_scene.py -- scene.json scene.glb cikti.png [örnek_sayısı] [CPU|GPU]
import json
import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

SUN_K = math.pi / 0.15   # köprü enerjisi = power*0.15 (Godot ayarı) -> Blender Sun gücü = power*pi (beyaz yüzeyde ~power)
POINT_K = 4.0 * math.pi * math.pi


def g2b(v):
    """glTF/Godot (Y-yukarı) -> Blender (Z-yukarı)."""
    return Vector((v[0], -v[2], v[1]))


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    cfg_path, glb_path, out_png = argv[0], argv[1], argv[2]
    samples = int(argv[3]) if len(argv) > 3 else 64
    device = argv[4] if len(argv) > 4 else "CPU"
    with open(cfg_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene

    # --- geometri (glb): Godot ile aynı uzay; sahne köşegeni ~4 birim olacak ölçekte
    bpy.ops.import_scene.gltf(filepath=glb_path)
    k = float(cfg["scale"])
    holder = bpy.data.objects.new("holder", None)
    scene.collection.objects.link(holder)
    holder.scale = (k, k, k)
    for o in list(bpy.data.objects):
        if o is not holder and o.parent is None:
            o.parent = holder

    _materials(cfg)
    _world(scene, cfg)
    _camera(scene, cfg)
    for L in cfg["lights"]:
        _light(scene, L)

    w, h = int(cfg["size"][0]), int(cfg["size"][1])
    r = scene.render
    r.engine = "CYCLES"
    r.resolution_x, r.resolution_y, r.resolution_percentage = w, h, 100
    r.filepath = out_png
    r.image_settings.file_format = "PNG"
    cy = scene.cycles
    cy.samples = samples
    cy.use_denoising = True
    try:
        cy.denoiser = "OPENIMAGEDENOISE"
    except Exception:
        pass
    cy.device = "CPU"
    if device.upper() == "GPU":
        pr = bpy.context.preferences.addons["cycles"].preferences
        for t in ("HIP", "OPTIX", "CUDA", "ONEAPI", "METAL"):
            try:
                pr.compute_device_type = t
                pr.refresh_devices()
            except Exception:
                continue
            gpus = [d for d in pr.devices if d.type != "CPU"]
            if gpus:
                for d in pr.devices:
                    d.use = d.type != "CPU"
                cy.device = "GPU"
                print("YBT_GPU:", t, [d.name for d in gpus])
                break
        if cy.device != "GPU":
            print("YBT_WARN: GPU bulunamadı, CPU kullanılıyor")
    scene.view_settings.view_transform = "AgX" if cfg.get("tonemap") == "aces" else "Standard"
    scene.view_settings.exposure = math.log2(max(float(cfg.get("exposure", 1.0)), 1e-3))
    print("YBT_INFO: %dx%d | %d örnek | %s | %d malzeme, %d ışık" % (w, h, samples, cy.device, len(bpy.data.materials), len(cfg["lights"])))
    an = cfg.get("anim")
    if an:
        _animate(scene, an)
        return
    bpy.ops.render.render(write_still=True)
    print("YBT_OK:", out_png)


def _animate(scene, an):
    """Animasyon: her karede hareketli nesnelerin (ve varsa kameranın) matrisini değiştirip render eder.

    an["objs"]: {düğüm adı: [kare başına 4x4]} — holder'a göre yerel (metre, Blender ekseni) katı cisim dönüşümü;
    nesnenin içe aktarılmış ilk matrisinin SOLUNDAN çarpılır. Kalıcı veri açık: kareler arası BVH ve dokular korunur,
    yalnız değişen nesnelerin yerleşimi güncellenir."""
    r = scene.render
    r.use_persistent_data = True
    movers = []
    for name, mats in an.get("objs", {}).items():
        o = bpy.data.objects.get(name)
        if o is None:                                    # içe aktarıcı aynı adı ".001" ile değiştirmiş olabilir
            o = next((x for x in bpy.data.objects if x.type == "MESH" and x.name.split(".")[0] == name), None)
        if o is None:
            print("YBT_WARN: hareketli nesne bulunamadı:", name, flush=True)
            continue
        movers.append((o, o.matrix_basis.copy(), mats))
    cams = an.get("cams")
    paths = an["paths"]
    print("YBT_INFO: animasyon %d kare, %d hareketli nesne%s" % (len(paths), len(movers), ", kamera hareketli" if cams else ""),
          flush=True)
    for i, path in enumerate(paths):
        if an.get("skip") and an["skip"][i]:
            print("YBT_FRAME", i, flush=True)
            continue
        for o, m0, mats in movers:
            o.matrix_basis = Matrix(mats[i]) @ m0
        if cams and cams[i]:
            _place_camera(scene.camera, cams[i])
        r.filepath = path
        bpy.ops.render.render(write_still=True)
        print("YBT_FRAME", i, flush=True)
    print("YBT_OK: animasyon", flush=True)


def _principled(mat):
    if not mat.use_nodes or mat.node_tree is None:
        return None
    for n in mat.node_tree.nodes:
        if n.type == "BSDF_PRINCIPLED":
            return n
    return None


def _materials(cfg):
    """Köprünün yansıma/cam tablolarını Principled BSDF'e uygular (malzeme adı: mat<id>_<renk>)."""
    refl, glass, spec = cfg.get("mat_refl", {}), cfg.get("mat_glass", {}), cfg.get("mat_spec", {})
    bump = cfg.get("mat_bump", {})
    coat, absorb = cfg.get("mat_coat", {}), cfg.get("mat_absorb", {})
    uvnames = _uv_names()
    for mat in bpy.data.materials:
        if not mat.name.startswith("mat"):
            continue
        key = mat.name[3:].split("_")[0]
        pb = _principled(mat)
        if pb is None:
            continue
        if key in glass:
            g = glass[key]
            nt = mat.node_tree
            out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
            tr = float(g["transp"])
            if tr < 0.0:                                        # malzemesiz saydam nesne: saydamlık glTF alfasından
                tr = 1.0 - float(pb.inputs["Alpha"].default_value)
                if tr < 0.05:
                    tr = 0.0
            for lk in list(pb.inputs["Alpha"].links):
                nt.links.remove(lk)
            pb.inputs["Alpha"].default_value = 1.0
            pb.inputs["Transmission Weight"].default_value = min(max(tr, 0.0), 1.0)
            ior = max(float(g.get("ior", 1.45)), 1.0)
            pb.inputs["IOR"].default_value = ior
            if ior <= 1.0005 and float(g.get("refl", 0.0)) > 0.0 and "Coat Weight" in pb.inputs:
                # IOR 1: yerleşik motorda kırılmayan ince cam, yine de 'refl' kadar (Fresnel'li) yansır. Cycles'ta IOR 1
                # yansımayı da sıfırlar (cam görünmez olurdu): yansıma ince bir vernik katmanıyla verilir.
                pb.inputs["Coat Weight"].default_value = min(float(g["refl"]), 1.0)
                pb.inputs["Coat IOR"].default_value = 1.5
                pb.inputs["Coat Roughness"].default_value = 0.03
            if out is not None:
                nt.links.new(pb.outputs["BSDF"], out.inputs["Surface"])
        if key in spec and key not in glass and "Specular IOR Level" in pb.inputs:
            pb.inputs["Specular IOR Level"].default_value = spec[key]      # yerleşik motorun 'spec' değeri (Blender varsayılanı 0.5)
        ex = mat.get("ybt")
        rsock = None
        if ex:
            try:
                rsock = _chan_maps(mat, pb, ex, key, uvnames.get(mat.name), cfg, os.path.dirname(os.path.abspath(sys.argv[sys.argv.index("--") + 2])))
            except Exception as e:
                print("YBT_WARN: gri kanal haritası uygulanamadı (%s): %s" % (mat.name, e))
        lum = float(cfg.get("mat_lum", {}).get(key, 0.0))
        if lum > 0.0 and pb.inputs["Base Color"].is_linked and not pb.inputs["Emission Strength"].is_linked:
            nt_ = mat.node_tree                                 # dokulu yüzey: kendi ışığı doku renginde
            nt_.links.new(pb.inputs["Base Color"].links[0].from_socket, pb.inputs["Emission Color"])
            pb.inputs["Emission Strength"].default_value = 1.5 * lum
        elif lum > 0.0 and not pb.inputs["Emission Strength"].is_linked and not pb.inputs["Emission Color"].is_linked:
            # yerleşik motor: kendi ışığı = lum x yüzey rengi x 1,5 (render.py). glTF emissiveFactor 1'de kırpılır ve
            # gücü 1'dir; renk malzeme adındaki sRGB değerden alınır, güç burada verilir.
            try:
                hx = mat.name.split("_")[1][:6]
                rgb = [int(hx[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
                rgb = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
                pb.inputs["Emission Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
                pb.inputs["Emission Strength"].default_value = 1.5 * lum
            except Exception:
                pass
        if key in coat and "Coat Weight" in pb.inputs:
            pb.inputs["Coat Weight"].default_value = min(max(coat[key], 0.0), 1.0)
            pb.inputs["Coat Roughness"].default_value = 0.03
        if key in absorb:
            _absorb(mat, pb, absorb[key])
        if key in bump and key not in glass:
            bb = dict(bump[key])
            bb["dist"] = float(cfg.get("bump_rel", 0.012)) * float(bb.get("size", 0.0)) * float(cfg["scale"]) * float(bb["height"])
            _bump(mat, pb, bb, ex, uvnames.get(mat.name), os.path.dirname(os.path.abspath(sys.argv[sys.argv.index("--") + 2])))
        if key in cfg.get("mat_stoch", {}) and key not in glass:
            try:
                _stochastic(mat, pb, uvnames.get(mat.name))
            except Exception as e:
                print("YBT_WARN: stokastik döşeme uygulanamadı (%s): %s" % (mat.name, e))
        if key not in glass and (rsock is not None or float(refl.get(key, 0.0)) > 0.0):
            _refl_layer(mat, pb, rsock if rsock is not None else float(refl[key]))


def _refl_layer(mat, pb, f0):
    """Yerleşik motorun ayna yansıması: renksiz, Fresnel'li (Schlick, F0 = malzemenin 'refl' değeri, en çok 0,95).

    yüzey = (1 - F) x yüzey + F x yansıma ;  F = F0 + (1 - F0) (1 - cos)^5      (render.py, r_op / R)
    Eskiden 'refl' Metallic'e yazılıyordu (metalik = max(metal, refl)): metal yansıması YÜZEY RENGİNE boyanır, koyu
    ahşap zeminde ya da mavi kürede yansıma koyulaşıp kayboluyordu. Burada yüzeyin üstüne renksiz bir Glossy katmanı
    Fresnel oranıyla karıştırılır; pürüzlülük yüzeyinkiyle aynı. Metallic yalnız 'metal'den gelir."""
    nt = mat.node_tree
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None or not out.inputs["Surface"].is_linked:
        return
    surf = out.inputs["Surface"].links[0].from_socket
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    lw.inputs["Blend"].default_value = 0.5
    p5 = nt.nodes.new("ShaderNodeMath")
    p5.operation = "POWER"
    nt.links.new(lw.outputs["Facing"], p5.inputs[0])              # Facing = 1 - |N.I| ~ (1 - cos)
    p5.inputs[1].default_value = 5.0
    if isinstance(f0, (int, float)):
        f0v = nt.nodes.new("ShaderNodeValue")
        f0v.outputs[0].default_value = min(max(float(f0), 0.0), 0.95)
        f0s = f0v.outputs[0]
    else:
        f0s = f0
    om = nt.nodes.new("ShaderNodeMath")
    om.operation = "SUBTRACT"
    om.inputs[0].default_value = 1.0
    nt.links.new(f0s, om.inputs[1])
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(om.outputs[0], mul.inputs[0])
    nt.links.new(p5.outputs[0], mul.inputs[1])
    add = nt.nodes.new("ShaderNodeMath")
    add.operation = "ADD"
    add.use_clamp = True
    nt.links.new(f0s, add.inputs[0])
    nt.links.new(mul.outputs[0], add.inputs[1])
    cl = nt.nodes.new("ShaderNodeMath")
    cl.operation = "MINIMUM"
    nt.links.new(add.outputs[0], cl.inputs[0])
    cl.inputs[1].default_value = 0.95
    gl = nt.nodes.new("ShaderNodeBsdfGlossy")
    gl.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    if pb.inputs["Roughness"].is_linked:
        nt.links.new(pb.inputs["Roughness"].links[0].from_socket, gl.inputs["Roughness"])
    else:
        gl.inputs["Roughness"].default_value = pb.inputs["Roughness"].default_value
    if pb.inputs["Normal"].is_linked:                              # kabartma yansımaya da yansısın
        nt.links.new(pb.inputs["Normal"].links[0].from_socket, gl.inputs["Normal"])
    mx = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(cl.outputs[0], mx.inputs["Fac"])
    nt.links.new(surf, mx.inputs[1])
    nt.links.new(gl.outputs["BSDF"], mx.inputs[2])
    nt.links.new(mx.outputs["Shader"], out.inputs["Surface"])


def _srgb_mean(img):
    """Görüntünün doğrusal ortalama rengi (varyans korumalı karışım için). pixels sRGB kodlu gelir; doğrusallaştırılır."""
    import numpy as np
    n = img.size[0] * img.size[1]
    a = np.empty(n * 4, dtype=np.float32)
    img.pixels.foreach_get(a)
    a = a.reshape(-1, 4)[:, :3]
    if n > 1000000:
        a = a[::max(1, n // 1000000)]
    if img.colorspace_settings.name == "sRGB" and not img.is_float:
        a = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    return [float(x) for x in a.mean(0)]


def _find_color_tex(pb):
    """Base Color girdisinden geriye doğru ilk görüntü dokusu düğümü."""
    sock = pb.inputs["Base Color"]
    seen = set()
    todo = [lk.from_node for lk in sock.links]
    while todo:
        n = todo.pop(0)
        if n in seen:
            continue
        seen.add(n)
        if n.type == "TEX_IMAGE":
            return n
        for i in n.inputs:
            todo.extend(lk.from_node for lk in i.links)
    return None


def _stochastic(mat, pb, names=None):
    """Stokastik döşeme (Mikkelsen hex-tiling + Heitz varyans korumalı karışım): yerleşik motordaki textures._sample_hex ile aynı
    sabitler. Renk dokusunun UV'si üçgen ızgaraya bölünür, her köşe rastgele öteler, üç örnek ağırlıkla karışır; tekrar deseni gizlenir."""
    nt = mat.node_tree
    tx = _find_color_tex(pb)
    if tx is None or tx.image is None:
        print("YBT_WARN: stokastik döşeme: renk dokusu bulunamadı (%s)" % mat.name)
        return
    if tx.inputs["Vector"].is_linked:
        uv = tx.inputs["Vector"].links[0].from_socket
    else:                                           # glTF içe aktarıcısı TEXCOORD_0 için Vector'ü bağlamaz: ilk UV katmanını biz okuruz
        un = nt.nodes.new("ShaderNodeUVMap")
        if names:
            un.uv_map = names[0]
        uv = un.outputs["UV"]
    mean = _srgb_mean(tx.image)
    outs = [lk.to_socket for lk in tx.outputs["Color"].links]
    if not outs:
        return

    def M(op, *args):
        n = nt.nodes.new("ShaderNodeMath")
        n.operation = op
        for i, a in enumerate(args):
            if isinstance(a, (int, float)):
                n.inputs[i].default_value = float(a)
            else:
                nt.links.new(a, n.inputs[i])
        return n.outputs["Value"]

    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(uv, sep.inputs["Vector"])
    u, v = sep.outputs["X"], sep.outputs["Y"]
    x, y = M("MULTIPLY", u, 3.4641016), M("MULTIPLY", v, 3.4641016)
    s1 = M("ADD", M("MULTIPLY", x, -0.57735027), M("MULTIPLY", y, 1.15470054))
    bx, by = M("FLOOR", x), M("FLOOR", s1)
    fx, fy = M("FRACT", x), M("FRACT", s1)
    fz = M("SUBTRACT", M("SUBTRACT", 1.0, fx), fy)
    up = M("GREATER_THAN", fz, 0.0)
    dn = M("SUBTRACT", 1.0, up)
    w1 = M("ABSOLUTE", fz)
    w2 = M("ADD", M("MULTIPLY", up, fy), M("MULTIPLY", dn, M("SUBTRACT", 1.0, fy)))
    w3 = M("ADD", M("MULTIPLY", up, fx), M("MULTIPLY", dn, M("SUBTRACT", 1.0, fx)))
    ws = [M("POWER", M("MAXIMUM", w, 1e-6), 3.0) for w in (w1, w2, w3)]
    tot = M("ADD", M("ADD", ws[0], ws[1]), ws[2])
    ws = [M("DIVIDE", w, tot) for w in ws]
    verts = [(M("ADD", bx, dn), M("ADD", by, dn)),            # v1
             (M("ADD", bx, dn), M("ADD", by, up)),            # v2
             (M("ADD", bx, up), M("ADD", by, dn))]            # v3

    def hsh(ix, iy, k1, k2):
        a = M("ADD", M("MULTIPLY", ix, k1), M("MULTIPLY", iy, k2))
        h = M("MULTIPLY", M("SINE", a), 43758.5453)
        return M("FRACT", h)

    def VM(op, a, b=None):
        n = nt.nodes.new("ShaderNodeVectorMath")
        n.operation = op
        nt.links.new(a, n.inputs[0]) if not isinstance(a, (list, tuple)) else setattr(n.inputs[0], "default_value", a)
        if b is not None:
            if isinstance(b, (list, tuple)):
                n.inputs[1].default_value = b
            else:
                nt.links.new(b, n.inputs[1])
        return n

    acc = None
    for k, ((vx, vy), w) in enumerate(zip(verts, ws)):
        ox, oy = hsh(vx, vy, 127.1, 311.7), hsh(vx, vy, 269.5, 183.3)
        cu = nt.nodes.new("ShaderNodeCombineXYZ")
        nt.links.new(M("ADD", u, ox), cu.inputs["X"])
        nt.links.new(M("ADD", v, oy), cu.inputs["Y"])
        if k == 0:
            t = tx
        else:
            t = nt.nodes.new("ShaderNodeTexImage")
            t.image, t.interpolation, t.extension, t.projection = tx.image, tx.interpolation, tx.extension, tx.projection
        nt.links.new(cu.outputs["Vector"], t.inputs["Vector"])
        d = VM("SUBTRACT", t.outputs["Color"], list(mean))
        sc = nt.nodes.new("ShaderNodeVectorMath")
        sc.operation = "SCALE"
        nt.links.new(d.outputs["Vector"], sc.inputs[0])
        nt.links.new(w, sc.inputs["Scale"])
        if acc is None:
            acc = sc
        else:
            ad = nt.nodes.new("ShaderNodeVectorMath")
            ad.operation = "ADD"
            nt.links.new(acc.outputs["Vector"], ad.inputs[0])
            nt.links.new(sc.outputs["Vector"], ad.inputs[1])
            acc = ad
    norm = M("SQRT", M("ADD", M("ADD", M("MULTIPLY", ws[0], ws[0]), M("MULTIPLY", ws[1], ws[1])), M("MULTIPLY", ws[2], ws[2])))
    dv = nt.nodes.new("ShaderNodeVectorMath")
    dv.operation = "SCALE"
    nt.links.new(acc.outputs["Vector"], dv.inputs[0])
    nt.links.new(M("DIVIDE", 1.0, M("MAXIMUM", norm, 1e-6)), dv.inputs["Scale"])
    res = VM("ADD", dv.outputs["Vector"], list(mean))
    res2 = nt.nodes.new("ShaderNodeVectorMath")
    res2.operation = "MAXIMUM"
    nt.links.new(res.outputs["Vector"], res2.inputs[0])
    res2.inputs[1].default_value = (0.0, 0.0, 0.0)
    for so in outs:                               # eski doku çıkışına bağlı her şey (Base Color, bump yüksekliği...) yenisine
        nt.links.new(res2.outputs["Vector"], so)


def _uv_names():
    """Malzeme adı -> o malzemeyi kullanan ilk nesnenin UV katman adları (glb TEXCOORD_n sırasıyla)."""
    res = {}
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        names = [l.name for l in o.data.uv_layers]
        for sl in o.material_slots:
            if sl.material is not None and sl.material.name not in res:
                res[sl.material.name] = names
    return res


def _chan_maps(mat, pb, ex, key, names, cfg, gdir):
    """Gri kanal haritaları (spec, refl, lum): PNG'yi malzemenin kendi UV kümesiyle okuyup Principled girdisine bağlar."""
    nt = mat.node_tree
    refl_sock = [None]
    for kind in ("spec", "refl", "lum"):
        e = ex.get(kind)
        if not e or not names or int(e["uv"]) >= len(names):
            continue
        img = bpy.data.images.load(os.path.join(gdir, str(e["file"])), check_existing=True)
        img.colorspace_settings.name = "Non-Color"
        uvn = nt.nodes.new("ShaderNodeUVMap")
        uvn.uv_map = names[int(e["uv"])]
        tx = nt.nodes.new("ShaderNodeTexImage")
        tx.image = img
        nt.links.new(uvn.outputs["UV"], tx.inputs["Vector"])
        sep = nt.nodes.new("ShaderNodeSeparateColor")
        nt.links.new(tx.outputs["Color"], sep.inputs["Color"])
        src = sep.outputs["Red"]
        if e.get("inv"):
            inv = nt.nodes.new("ShaderNodeMath")
            inv.operation = "SUBTRACT"
            inv.inputs[0].default_value = 1.0
            nt.links.new(src, inv.inputs[1])
            src = inv.outputs["Value"]
        base = {"spec": cfg.get("mat_spec", {}).get(key, 0.04), "refl": cfg.get("mat_refl", {}).get(key, 0.0),
                "lum": cfg.get("mat_lum", {}).get(key, 0.0)}[kind]
        mix = nt.nodes.new("ShaderNodeMix")
        mix.data_type = "FLOAT"
        mix.inputs["Factor"].default_value = min(max(float(e.get("op", 1.0)), 0.0), 1.0)
        mix.inputs["A"].default_value = float(base)
        nt.links.new(src, mix.inputs["B"])
        val = mix.outputs["Result"]
        if kind == "spec":
            nt.links.new(val, pb.inputs["Specular IOR Level"])
        elif kind == "refl":
            refl_sock[0] = val                                  # yansıma katmanı (_refl_layer) bu değeri kullanır
        else:
            bc = pb.inputs["Base Color"]
            if bc.is_linked:
                nt.links.new(bc.links[0].from_socket, pb.inputs["Emission Color"])
            else:
                pb.inputs["Emission Color"].default_value = bc.default_value
            sc = nt.nodes.new("ShaderNodeMath")
            sc.operation = "MULTIPLY"
            sc.inputs[1].default_value = 1.5
            nt.links.new(val, sc.inputs[0])
            nt.links.new(sc.outputs["Value"], pb.inputs["Emission Strength"])
    return refl_sock[0]


def _absorb(mat, pb, k):
    """Cam emilimi: malzemenin hacmine Volume Absorption koyar (renk = malzeme rengi; kalın cam daha koyu)."""
    nt = mat.node_tree
    out = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
    if out is None:
        return
    col = pb.inputs["Base Color"].default_value
    vol = nt.nodes.new("ShaderNodeVolumeAbsorption")
    vol.inputs["Color"].default_value = (col[0], col[1], col[2], 1.0)
    vol.inputs["Density"].default_value = 10.0 * min(max(float(k), 0.0), 1.0)      # birim: Blender birimi (sahne köşegeni ~4)
    nt.links.new(vol.outputs["Volume"], out.inputs["Volume"])


def _bump(mat, pb, b, ex=None, names=None, gdir=""):
    """Yükseklik kaynağını Bump düğümüne bağlar: renk dokusuyla aynıysa renk düğümü, değilse ayrı bump PNG'si (kendi UV kümesi)."""
    nt = mat.node_tree
    bc = pb.inputs["Base Color"]
    tex = None
    height_sock = None
    e = (ex or {}).get("bump") if not b.get("same") else None
    if e and names and int(e["uv"]) < len(names):
        try:
            img = bpy.data.images.load(os.path.join(gdir, str(e["file"])), check_existing=True)
            img.colorspace_settings.name = "Non-Color"
            uvn = nt.nodes.new("ShaderNodeUVMap")
            uvn.uv_map = names[int(e["uv"])]
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = img
            nt.links.new(uvn.outputs["UV"], tex.inputs["Vector"])
        except Exception as err:
            print("YBT_WARN: bump görüntüsü yüklenemedi (%s): %s" % (mat.name, err))
            tex = None
    elif not b.get("same"):
        print("YBT_WARN: ayrı bump dokusu glb'de bulunamadı:", mat.name)
        return
    if tex is None and b.get("same"):
        tex = bc.links[0].from_node if bc.is_linked and bc.links[0].from_node.type == "TEX_IMAGE" else None
    if tex is None and b.get("same"):
        for lk in bc.links:                                       # renk, çarpma düğümü üzerinden gelebilir
            for ip in lk.from_node.inputs:
                if ip.is_linked and ip.links[0].from_node.type == "TEX_IMAGE":
                    tex = ip.links[0].from_node
    if tex is None:
        print("YBT_WARN: bump için görüntü düğümü bulunamadı:", mat.name)
        return
    node = nt.nodes.new("ShaderNodeBump")
    node.inputs["Strength"].default_value = min(max(float(b.get("opacity", 1.0)), 0.0), 1.0)
    node.inputs["Distance"].default_value = max(float(b.get("dist", 0.0)), 1e-5) if b.get("dist") else 0.02      # = doku genişliği x BUMP_REL x bump_height (Blender birimi)
    node.invert = bool(b.get("invert", False))
    hs = tex.outputs["Color"]
    lo, hi = float(b.get("lo", 0.0)), float(b.get("hi", 1.0))
    if lo > 0.0 or hi < 1.0:                                      # seviyeler: Map Range (kıstırmalı) - yerleşik motorla aynı
        sep = nt.nodes.new("ShaderNodeRGBToBW")
        nt.links.new(hs, sep.inputs["Color"])
        mr = nt.nodes.new("ShaderNodeMapRange")
        mr.clamp = True
        mr.inputs["From Min"].default_value = lo
        mr.inputs["From Max"].default_value = max(hi, lo + 0.01)
        mr.inputs["To Min"].default_value = 0.0
        mr.inputs["To Max"].default_value = 1.0
        nt.links.new(sep.outputs["Val"], mr.inputs["Value"])
        hs = mr.outputs["Result"]
    nt.links.new(hs, node.inputs["Height"])
    nt.links.new(node.outputs["Normal"], pb.inputs["Normal"])


def _world(scene, cfg):
    e = cfg["env"]
    world = bpy.data.worlds.new("YBT")
    world.use_nodes = True
    scene.world = world
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    hdri = e.get("hdri", "")
    top, bot = e["top"], e["bottom"]
    flat = [(top[i] + bot[i]) * 0.5 for i in range(3)] + [1.0]
    if hdri and os.path.isfile(hdri):
        tc = nt.nodes.new("ShaderNodeTexCoord")
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Rotation"].default_value[2] = math.radians(float(e.get("hdri_rot", 0.0)))
        tex = nt.nodes.new("ShaderNodeTexEnvironment")
        tex.image = bpy.data.images.load(hdri)
        bg = nt.nodes.new("ShaderNodeBackground")
        bg.inputs["Strength"].default_value = float(e.get("hdri_energy", 1.0)) * (1.0 + 2.0 * float(e.get("ambient", 0.0)))   # yerleşik motorun ortam ışığı karşılığı (deneysel)
        nt.links.new(tc.outputs["Generated"], mp.inputs["Vector"])
        nt.links.new(mp.outputs["Vector"], tex.inputs["Vector"])
        nt.links.new(tex.outputs["Color"], bg.inputs["Color"])
        last = bg
        if not e.get("light", True):                           # HDRI ortam ışığı kapalı: yalnız arka plan ve yansımalar
            lp0 = nt.nodes.new("ShaderNodeLightPath")
            mx0 = nt.nodes.new("ShaderNodeMixShader")
            dark = nt.nodes.new("ShaderNodeBackground")
            dark.inputs["Color"].default_value = (0.0, 0.0, 0.0, 1.0)
            nt.links.new(lp0.outputs["Is Diffuse Ray"], mx0.inputs["Fac"])
            nt.links.new(last.outputs[0], mx0.inputs[1])
            nt.links.new(dark.outputs["Background"], mx0.inputs[2])
            last = mx0
        if not e.get("show_bg", True):                         # arka planda düz renk, aydınlatma/yansıma HDRI'den
            lp = nt.nodes.new("ShaderNodeLightPath")
            bg2 = nt.nodes.new("ShaderNodeBackground")
            bg2.inputs["Color"].default_value = flat
            mix = nt.nodes.new("ShaderNodeMixShader")
            nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
            nt.links.new(last.outputs[0], mix.inputs[1])
            nt.links.new(bg2.outputs["Background"], mix.inputs[2])
            last = mix
        nt.links.new(last.outputs[0], out.inputs["Surface"])
    else:
        bg = nt.nodes.new("ShaderNodeBackground")
        bg.inputs["Color"].default_value = flat
        bg.inputs["Strength"].default_value = 1.0
        nt.links.new(bg.outputs["Background"], out.inputs["Surface"])


def _camera(scene, cfg):
    cam = bpy.data.cameras.new("cam")
    obj = bpy.data.objects.new("cam", cam)
    scene.collection.objects.link(obj)
    _place_camera(obj, cfg["camera"])
    scene.camera = obj


def _place_camera(obj, c):
    """Kamera nesnesini (ve verisini) köprü kamera sözlüğüne göre yerleştirir (animasyonda her kare)."""
    cam = obj.data
    pos = g2b(c["pos"])
    fwd = g2b(c["fwd"]).normalized()
    up = g2b(c["up"]).normalized()
    right = fwd.cross(up).normalized()
    up2 = right.cross(fwd)
    m = Matrix(((right.x, up2.x, -fwd.x), (right.y, up2.y, -fwd.y), (right.z, up2.z, -fwd.z)))   # Blender kamerası -Z'ye bakar
    obj.matrix_world = Matrix.Translation(pos) @ m.to_4x4()
    cam.sensor_fit = "VERTICAL" if c.get("keep") == "height" else "HORIZONTAL"
    if c.get("persp", True):
        cam.type = "PERSP"
        cam.angle = math.radians(float(c["fov"]))
    else:
        cam.type = "ORTHO"
        cam.ortho_scale = float(c["size"])
    cam.clip_start, cam.clip_end = 0.05, 400.0


def _light(scene, L):
    kind = L["kind"]
    col = L.get("color", (1, 1, 1))
    if kind == "distant":
        ld = bpy.data.lights.new("sun", "SUN")
        ld.energy = float(L["energy"]) * SUN_K
        ld.angle = math.radians(float(L.get("angular", 0.5)))
    elif kind == "spot":
        ld = bpy.data.lights.new("spot", "SPOT")
        ld.energy = float(L["energy"]) * POINT_K
        ld.spot_size = math.radians(float(L.get("angle", 45.0)) * 2.0)
        ld.spot_blend = 0.3
        ld.shadow_soft_size = float(L.get("size", 0.0))
    else:
        ld = bpy.data.lights.new("point", "POINT")
        ld.energy = float(L["energy"]) * POINT_K
        ld.shadow_soft_size = float(L.get("size", 0.0))
    ld.color = (col[0], col[1], col[2])
    obj = bpy.data.objects.new(ld.name, ld)
    scene.collection.objects.link(obj)
    if kind in ("distant", "spot"):
        d = g2b(L["dir"]).normalized()
        obj.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
    if kind != "distant":
        obj.location = g2b(L["pos"])


main()
