# -*- coding: utf-8 -*-
"""Malzeme (yüzey) kütüphanesi: hazır malzemeler + kullanıcı malzemeleri (JSON), nesne bazında atama.

Bir malzeme sözlüğü:
  color   (r,g,b) 0..1 ya da None  -> None: nesnenin FreeCAD rengi kullanılır
  diffuse 0..1   yayılı (mat) ışık çarpanı
  spec    0..1   parlak vurgu (specular) şiddeti
  gloss   0..1   parlaklık (vurgunun keskinliği)
  metal   0..1   metal: vurguyu yüzey rengine boyar, yayılı ışığı azaltır
  refl    0..1   yansıma
  transp  0..1   saydamlık (0 = opak, 1 = tam saydam)
  ior     1..3   kırılma indisi (yalnız saydam malzemede etkili; 1 = düz geçiş)
  lum     0..1   kendi ışığı (parlama, ışıktan bağımsız)
  coat    0..1   vernik (clearcoat): üstte ince, parlak, keskin yansıtan şeffaf katman (yerleşik motor, Cycles ve Godot köprüsü)
  absorb  0..1   cam emilimi: ışık camın içinde yol aldıkça renklenir/koyulaşır (Cycles: gerçek kalınlık; yerleşik motor: ince kabuk yaklaşımı)
  tint    0..1   iç renk: saydam cisimden geçen ışık her giriş/çıkışta malzemenin rengine boyanır (değerli taş); Cycles geçen ışığı zaten boyar
  tex_layers {kanal: [katman, ...]}  kanal başına doku katmanları (alttan üste). Kanallar: color, diffuse, spec, gloss, refl, transp, lum, bump, normal (normal map: RGB görüntü; Cycles/Godot köprüsü, yerleşik motor henüz yok).
              Katman: type "image"|"proc", name, on, opacity 0..1, blend, invert + görüntü (tex, tex_scale, tex_proj, tex_axis, tex_s*, tex_p*,
              tex_r*, tex_world) ya da prosedürel (ptype, pvalue, pfreq, ppower, pcontrast, pstripes, pseed, pcolor1, pcolor2) alanları.
              Gri tonlu kanalda katman değeri malzeme değerine, renk kanalında yüzey rengine karışır; bump kanalı yükseklik haritasıdır.
  bump_height  bump kanalı yükseklik çarpanı (1 = %100)
  bump_lo/hi   bump seviyeleri: lo altındaki yükseklik 0, hi üstü 1, arası doğrusal (varsayılan 0..1 = etkisiz)
  (eski tek-doku alanları tex, tex_scale, tex_mix, tex_*, tex_ch okunurken katmanlara çevrilir)
Atama nesnenin 'YBTMaterial' (metin) özelliğinde saklanır; belgeyle birlikte kaydolur.
"Render'a dahil et" işareti nesnenin 'YBTInclude' (mantıksal) özelliğinde saklanır; özellik yoksa nesne dahildir.
"""
import json
import os

PROP = "YBTMaterial"
INC_PROP = "YBTInclude"

DEFAULT = dict(color=None, diffuse=1.0, spec=0.30, gloss=0.28, metal=0.0, refl=0.0, transp=0.0, ior=1.0, lum=0.0,
               coat=0.0, absorb=0.0, tint=0.0, bump_height=1.0, bump_lo=0.0, bump_hi=1.0, tex_layers={})
KEYS = tuple(DEFAULT.keys())
CHANNELS = ("color", "diffuse", "spec", "gloss", "refl", "transp", "lum", "bump", "normal")
GRAY_CHANNELS = CHANNELS[1:]
BLENDS = (("normal", "Normal"), ("add", "Toplamsal"), ("sub", "Çıkarmalı"), ("mul", "Çarpma"), ("div", "Bölme"),
          ("diff", "Fark"), ("screen", "Ekran"), ("max", "Açık olan"), ("min", "Koyu olan"))
BLEND_KEYS = tuple(k for k, _n in BLENDS)
PROC_KEYS = ("turbulence", "fractal", "veins", "marble", "wood", "checker", "grid", "dots", "bricks", "ripples", "cells", "cracks", "bumps", "streaks",
             "weave", "tiles", "hexagons", "planks", "knurl", "plate", "lines", "thinveins", "agate")
# katman alanları (hem görüntü hem prosedürel katman bunların hepsini taşır; kullanılmayanlar yok sayılır)
LAYER_DEFAULT = dict(type="image", name="", on=True, opacity=1.0, blend="normal", invert=False,
                     tex="", tex_scale=0.0, tex_proj="cubic", tex_axis=2, tex_sx=1.0, tex_sy=1.0, tex_sz=1.0,
                     tex_px=0.0, tex_py=0.0, tex_pz=0.0, tex_rx=0.0, tex_ry=0.0, tex_rz=0.0, tex_world=False, tex_fit=False, tile="auto",
                     ptype="turbulence", pvalue=1.0, pfreq=3, ppower=0.5, pcontrast=0.0, pstripes=6.0, pseed=0, pauto=False,
                     pcolor1=(0.0, 0.0, 0.0), pcolor2=(1.0, 1.0, 1.0))
LEGACY_KEYS = ("tex", "tex_scale", "tex_mix", "tex_proj", "tex_axis", "tex_sx", "tex_sy", "tex_sz", "tex_px", "tex_py", "tex_pz",
               "tex_rx", "tex_ry", "tex_rz", "tex_world", "tex_invert", "tex_strength", "tex_ch")


def shininess(gloss):
    """gloss 0..1 -> Blinn-Phong üssü (0.28 ~ eski varsayılan 48)."""
    g = min(max(float(gloss), 0.0), 1.0)
    return 2.0 + 600.0 * g * g


def _p(ptype, **kw):
    """Prosedürel katman kısaltması."""
    return dict(type="proc", ptype=ptype, **kw)


def _i(tex, **kw):
    """Görüntü katmanı kısaltması."""
    return dict(type="image", tex=tex, **kw)


def _m(**kw):
    """Hazır malzeme. tex + bump=güç: kabartma da aynı dokudan gelir."""
    d = dict(DEFAULT)
    b = kw.pop("bump", 0.0)
    if b and kw.get("tex"):
        L = _i(kw.pop("tex"), tex_scale=kw.pop("tex_scale", 0.0))
        kw["tex_layers"] = dict(color=[dict(L, opacity=kw.pop("tex_mix", 1.0))], bump=[L])
        kw["bump_height"] = b
    d.update(kw)
    return d


# Ad'lar Türkçe (kaynak); arayüzde i18n.T ile çevrilir. CATEGORIES: kütüphane listesindeki gruplar (sırayla).
BUILTIN = {
    # --- Plastik / kauçuk
    "Mat plastik":      _m(color=(0.80, 0.80, 0.82), spec=0.12, gloss=0.18),
    "Parlak plastik": _m(color=(0.75, 0.07, 0.07), spec=0.50, gloss=0.80, refl=0.05),
    "Beyaz plastik": _m(color=(0.90, 0.90, 0.89), spec=0.35, gloss=0.65, refl=0.04),
    "Siyah plastik": _m(color=(0.045, 0.045, 0.05), spec=0.40, gloss=0.70, refl=0.045),
    "Mavi plastik": _m(color=(0.06, 0.20, 0.65), spec=0.45, gloss=0.75, refl=0.045),
    "Yeşil plastik": _m(color=(0.07, 0.45, 0.16), spec=0.45, gloss=0.75, refl=0.045),
    "Sarı plastik": _m(color=(0.95, 0.72, 0.05), spec=0.45, gloss=0.75, refl=0.045),
    "Kauçuk": _m(color=(0.10, 0.10, 0.105), spec=0.10, gloss=0.16, bump_height=0.25, tex_layers=dict(bump=[_p("fractal", pfreq=5, ppower=0.7, tex_sx=0.15, tex_sy=0.15, tex_sz=0.15)])),
    "Silikon": _m(color=(0.88, 0.87, 0.84), spec=0.22, gloss=0.35, refl=0.03),
    "Naylon (mat)":     _m(color=(0.92, 0.91, 0.86), spec=0.10, gloss=0.15),
    # --- Boya
    "Boya (araba)": _m(color=(0.62, 0.02, 0.03), spec=0.35, gloss=0.60, refl=0.04, coat=1.0),
    "Boya (mavi metalik)": _m(color=(0.08, 0.24, 0.62), diffuse=0.75, spec=0.70, gloss=0.55, metal=0.7, refl=0.16, coat=1.0, tex_layers=dict(color=[_p("cells", pstripes=45.0, pcolor1=(0.45, 0.45, 0.45), pcolor2=(1.0, 1.0, 1.0), blend="mul", opacity=0.6)])),
    "Boya (siyah piyano)": _m(color=(0.012, 0.012, 0.015), spec=0.60, gloss=0.95, refl=0.05, coat=1.0),
    "Boya (beyaz mat)": _m(color=(0.90, 0.90, 0.88), spec=0.08, gloss=0.15),
    "Boya (gri mat)":   _m(color=(0.45, 0.46, 0.48), spec=0.08, gloss=0.15),
    "Toz boya (kum)": _m(color=(0.50, 0.46, 0.38), spec=0.22, gloss=0.30, refl=0.02, bump_height=0.5, tex_layers=dict(bump=[_p("fractal", pfreq=3, ppower=0.6, tex_sx=0.07, tex_sy=0.07, tex_sz=0.07)])),
    # --- Metal
    "Krom": _m(color=(0.93, 0.94, 0.96), diffuse=0.10, spec=1.00, gloss=1.00, metal=1.0, refl=0.88),
    "Çelik (fırçalı)": _m(color=(0.70, 0.71, 0.73), diffuse=0.45, spec=0.55, gloss=0.45, metal=1.0, refl=0.35, bump_height=0.35, tex_layers=dict(color=[_p("streaks", pstripes=20.0, pfreq=4, ppower=0.7, pcontrast=45.0, pauto=True, pcolor1=(0.45, 0.45, 0.45), pcolor2=(1.0, 1.0, 1.0), blend="mul")], bump=[_p("streaks", pstripes=20.0, pfreq=3, ppower=0.6, pauto=True)])),
    "Çelik (cilalı)": _m(color=(0.76, 0.77, 0.79), diffuse=0.22, spec=0.95, gloss=0.88, metal=1.0, refl=0.68),
    "Paslanmaz çelik": _m(color=(0.80, 0.79, 0.77), diffuse=0.35, spec=0.75, gloss=0.66, metal=1.0, refl=0.48),
    "Dökme demir": _m(color=(0.30, 0.30, 0.32), diffuse=0.75, spec=0.30, gloss=0.28, metal=0.8, refl=0.05, bump_height=0.9, tex_layers=dict(bump=[_p("fractal", pfreq=4, ppower=0.65, tex_sx=0.2, tex_sy=0.2, tex_sz=0.2)])),
    "Fırçalı çelik (dokulu)": _m(color=(0.70, 0.72, 0.76), diffuse=0.50, spec=0.60, gloss=0.45, metal=1.0, refl=0.12,
                                 tex="celik_firca", tex_mix=0.85, bump=0.15),
    "Alüminyum": _m(color=(0.90, 0.91, 0.92), diffuse=0.38, spec=0.75, gloss=0.62, metal=1.0, refl=0.45),
    "Eloksal (siyah)": _m(color=(0.10, 0.10, 0.11), diffuse=0.60, spec=0.50, gloss=0.50, metal=0.8, refl=0.12),
    "Eloksal (mavi)": _m(color=(0.10, 0.30, 0.80), diffuse=0.55, spec=0.75, gloss=0.58, metal=1.0, refl=0.38),
    "Eloksal (kırmızı)": _m(color=(0.82, 0.09, 0.09), diffuse=0.55, spec=0.75, gloss=0.58, metal=1.0, refl=0.38),
    "Altın": _m(color=(1.00, 0.78, 0.36), diffuse=0.30, spec=0.95, gloss=0.88, metal=1.0, refl=0.70),
    "Gümüş": _m(color=(0.98, 0.97, 0.94), diffuse=0.20, spec=1.00, gloss=0.92, metal=1.0, refl=0.80),
    "Bakır": _m(color=(0.97, 0.60, 0.46), diffuse=0.32, spec=0.90, gloss=0.80, metal=1.0, refl=0.62),
    "Pirinç": _m(color=(0.90, 0.76, 0.42), diffuse=0.35, spec=0.85, gloss=0.74, metal=1.0, refl=0.55),
    "Bronz": _m(color=(0.72, 0.48, 0.28), diffuse=0.42, spec=0.70, gloss=0.62, metal=1.0, refl=0.42),
    "Titanyum": _m(color=(0.66, 0.63, 0.60), diffuse=0.45, spec=0.60, gloss=0.55, metal=1.0, refl=0.34),
    "Kurşun": _m(color=(0.45, 0.46, 0.50), diffuse=0.65, spec=0.30, gloss=0.34, metal=1.0, refl=0.14),
    "Pas": _m(color=(0.45, 0.22, 0.10), spec=0.06, gloss=0.14, bump_height=1.2, tex_layers=dict(color=[_p("fractal", pfreq=6, ppower=0.62, pcontrast=45.0, pcolor1=(0.24, 0.09, 0.05), pcolor2=(0.74, 0.38, 0.15))], bump=[_p("fractal", pfreq=6, ppower=0.7, tex_sx=0.4, tex_sy=0.4, tex_sz=0.4)])),
    # --- Cam / sıvı
    "Cam":              _m(color=(0.85, 0.95, 0.95), spec=1.00, gloss=0.90, refl=1.0, transp=0.90, ior=1.5),
    "Cam (yeşilimsi)": _m(color=(0.50, 0.84, 0.66), spec=1.00, gloss=0.95, refl=1.0, transp=0.88, ior=1.5, absorb=0.20),
    "Cam (füme)": _m(color=(0.16, 0.17, 0.19), spec=1.00, gloss=0.95, refl=1.0, transp=0.80, ior=1.5, absorb=0.35),
    "Cam (mavi)": _m(color=(0.28, 0.58, 0.95), spec=1.00, gloss=0.95, refl=1.0, transp=0.86, ior=1.5, absorb=0.25),
    "Buzlu cam": _m(color=(0.92, 0.96, 0.97), spec=0.35, gloss=0.35, refl=0.35, transp=0.70, ior=1.12, bump_height=2.0, tex_layers=dict(bump=[_p("fractal", pfreq=3, ppower=0.6, tex_sx=0.1, tex_sy=0.1, tex_sz=0.1)])),
    "Akrilik (şeffaf)": _m(color=(0.92, 0.96, 0.96), spec=0.90, gloss=0.85, refl=0.7, transp=0.88, ior=1.49),
    "Su":               _m(color=(0.70, 0.88, 0.95), spec=1.00, gloss=0.90, refl=1.0, transp=0.92, ior=1.33),
    "Elmas":            _m(color=(0.95, 0.98, 1.00), spec=1.00, gloss=0.95, refl=1.0, transp=0.92, ior=2.4),
    # --- Doğal / yapı (dokulu)
    "Ahşap (cilalı)": _m(color=(0.50, 0.28, 0.13), spec=0.25, gloss=0.45, refl=0.02, coat=0.8, tex_layers=dict(color=[_p("wood", pstripes=9.0, pfreq=3, tex_axis=0, tex_sx=5.0, pcolor1=(0.33, 0.15, 0.06), pcolor2=(0.64, 0.38, 0.19)), _p("streaks", pstripes=22.0, pfreq=2, pauto=True, pcolor1=(0.62, 0.55, 0.50), pcolor2=(1.0, 1.0, 1.0), blend="mul", opacity=0.7)])),
    "Ahşap (dokulu)":   _m(color=(0.70, 0.55, 0.38), spec=0.20, gloss=0.30, refl=0.02, tex="ahsap", bump=0.5, tex_scale=0.0),
    "Mermer (dokulu)":  _m(color=(0.90, 0.90, 0.90), spec=0.55, gloss=0.75, refl=0.03, coat=0.8, tex="mermer"),
    "Travertin":        _m(color=(0.85, 0.80, 0.70), spec=0.15, gloss=0.25, tex="travertin", bump=0.25),
    "Beton":            _m(color=(0.70, 0.70, 0.68), spec=0.05, gloss=0.12, tex="beton", bump=0.4),
    "Tuğla":            _m(color=(0.70, 0.35, 0.28), spec=0.05, gloss=0.12, tex="tugla", bump=1.1),
    "Taş kaplama":      _m(color=(0.60, 0.58, 0.54), spec=0.08, gloss=0.15, tex="tas_duvar", bump=1.8),
    "Terrakota":        _m(color=(0.75, 0.45, 0.32), spec=0.08, gloss=0.18, tex="terrakota", bump=0.8),
    "Sıva":             _m(color=(0.90, 0.88, 0.82), spec=0.04, gloss=0.10, tex="siva", bump=0.8),
    "Çakıl":            _m(color=(0.60, 0.58, 0.55), spec=0.06, gloss=0.12, tex="cakil", bump=1.6),
    "Seramik": _m(color=(0.92, 0.92, 0.89), spec=0.45, gloss=0.70, refl=0.045, coat=0.6),
    "Porselen": _m(color=(0.96, 0.96, 0.94), spec=0.55, gloss=0.90, refl=0.05, coat=1.0),
    # --- Kumaş / deri / karbon
    "Deri (dokulu)":    _m(color=(0.80, 0.70, 0.65), spec=0.30, gloss=0.30, refl=0.02, tex="deri", bump=0.9),
    "Karbon fiber": _m(color=(0.10, 0.10, 0.11), spec=0.45, gloss=0.55, refl=0.05, coat=1.0, bump_height=0.25, tex_layers=dict(color=[_p("weave", pstripes=10.0, pfreq=2, pauto=True, pcolor1=(0.03, 0.03, 0.035), pcolor2=(0.30, 0.31, 0.33))], bump=[_p("weave", pstripes=10.0, pfreq=2, pauto=True)])),
    # --- Işık
    "Parlayan (ışık)":  _m(color=(1.00, 0.95, 0.80), spec=0.0, lum=1.0),
    "LED (beyaz)":      _m(color=(1.00, 1.00, 1.00), spec=0.0, lum=1.0),
    "LED (kırmızı)":    _m(color=(1.00, 0.15, 0.10), spec=0.0, lum=1.0),
    "LED (yeşil)":      _m(color=(0.20, 1.00, 0.30), spec=0.0, lum=1.0),
    # --- Mimari (dokulu)
    "Granit (gri)": _m(color=(0.88, 0.88, 0.88), spec=0.30, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_granit1"),
    "Granit (bej)": _m(color=(0.88, 0.88, 0.88), spec=0.30, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_granit2"),
    "Granit (mavi inci)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_granit_mavi"),
    "Granit (siyah)": _m(color=(0.07, 0.07, 0.08), spec=0.45, gloss=0.80, refl=0.05, coat=0.7, tex_layers=dict(color=[_p("cells", pstripes=16.0, pcontrast=30.0, pcolor1=(0.02, 0.02, 0.025), pcolor2=(0.17, 0.17, 0.19)), _p("cells", pstripes=26.0, pseed=5, pcontrast=100.0, pcolor1=(0.0, 0.0, 0.0), pcolor2=(0.30, 0.31, 0.34), blend="max", opacity=0.35)])),
    "Granit (kırmızı)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_granit_kirmizi"),
    "Granit (yeşil)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_granit_yesil"),
    "Mermer (Carrara)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_mermer_carrara"),
    "Mermer (Botticino)": _m(color=(0.88, 0.88, 0.88), spec=0.40, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_mermer_botticino"),
    "Mermer (krem)": _m(color=(0.88, 0.88, 0.88), spec=0.40, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_mermer_krem"),
    "Mermer (gri)": _m(color=(0.88, 0.88, 0.88), spec=0.40, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_mermer_gri"),
    "Mermer (rosso)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_mermer_kirmizi"),
    "Mermer (yeşil)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_mermer_yesil"),
    "Kalker": _m(color=(0.88, 0.88, 0.88), spec=0.06, gloss=0.12, metal=0.00, refl=0.00, tex="mimari_kalker", bump=0.3),
    "Kumtaşı": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.10, metal=0.00, refl=0.00, tex="mimari_kumtasi", bump=0.7),
    "Travertin (gümüş)": _m(color=(0.88, 0.88, 0.88), spec=0.18, gloss=0.30, metal=0.00, refl=0.02, tex="mimari_travertin_gri"),
    "Kaba taş (kale)": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.10, metal=0.00, refl=0.00, tex="mimari_kale_tasi", bump=1.8),
    "Kesme taş": _m(color=(0.88, 0.88, 0.88), spec=0.06, gloss=0.12, metal=0.00, refl=0.00, tex="mimari_kesme_tas", bump=0.3),
    "Dere taşı": _m(color=(0.88, 0.88, 0.88), spec=0.10, gloss=0.18, metal=0.00, refl=0.00, tex="mimari_dere_tasi", bump=2.0),
    "Taş (düz)": _m(color=(0.88, 0.88, 0.88), spec=0.06, gloss=0.12, metal=0.00, refl=0.00, tex="mimari_tas4", bump=1.4),
    "Tuğla (eski)": _m(color=(0.88, 0.88, 0.88), spec=0.04, gloss=0.08, metal=0.00, refl=0.00, tex="mimari_tugla_eski", bump=1.4),
    "Tuğla (yeni)": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.10, metal=0.00, refl=0.00, tex="mimari_tugla_yeni", bump=1.4),
    "Tuğla (beyaz)": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.10, metal=0.00, refl=0.00, tex="mimari_tugla_beyaz", bump=1.3),
    "Beton (düz)": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.12, metal=0.00, refl=0.00, tex="mimari_beton_duz", bump=0.6),
    "Beton (dökme)": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.12, metal=0.00, refl=0.00, tex="mimari_beton_dokme", bump=0.35),
    "Beton (açık gri)": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.12, metal=0.00, refl=0.00, tex="mimari_beton_dokme2", bump=0.3),
    "Sıva (kırmızı)": _m(color=(0.88, 0.88, 0.88), spec=0.03, gloss=0.08, metal=0.00, refl=0.00, tex="mimari_siva_kirmizi", bump=0.7),
    "Sıva (sarı)": _m(color=(0.88, 0.88, 0.88), spec=0.03, gloss=0.08, metal=0.00, refl=0.00, tex="mimari_siva_sari", bump=0.9),
    "Sıva (güneybatı)": _m(color=(0.88, 0.88, 0.88), spec=0.03, gloss=0.08, metal=0.00, refl=0.00, tex="mimari_siva_guney", bump=1.0),
    "Stuko": _m(color=(0.88, 0.88, 0.88), spec=0.03, gloss=0.08, metal=0.00, refl=0.00, tex="mimari_stuko", bump=0.9),
    "Sıva (dokulu beyaz)": _m(color=(0.88, 0.88, 0.88), spec=0.03, gloss=0.08, metal=0.00, refl=0.00, tex="mimari_siva_beyaz", bump=1.2),
    "Cephe kaplama (sedir)": _m(color=(0.88, 0.88, 0.88), spec=0.10, gloss=0.20, metal=0.00, refl=0.00, tex="mimari_kaplama_sedir", bump=0.9),
    "Cephe kaplama (koyu)": _m(color=(0.88, 0.88, 0.88), spec=0.10, gloss=0.20, metal=0.00, refl=0.00, tex="mimari_kaplama_koyu", bump=0.9),
    "Cephe kaplama (açık)": _m(color=(0.88, 0.88, 0.88), spec=0.10, gloss=0.20, metal=0.00, refl=0.00, tex="mimari_kaplama_acik", bump=0.9),
    "Kütük duvar": _m(color=(0.88, 0.88, 0.88), spec=0.08, gloss=0.15, metal=0.00, refl=0.00, tex="mimari_kutuk_duvar", bump=1.8),
    "Ahşap (dişbudak)": _m(color=(0.88, 0.88, 0.88), spec=0.15, gloss=0.30, metal=0.00, refl=0.02, coat=0.35, tex="mimari_ahsap_dis", bump=0.25),
    "Ahşap (maun)": _m(color=(0.88, 0.88, 0.88), spec=0.20, gloss=0.35, metal=0.00, refl=0.02, coat=0.35, tex="mimari_ahsap_maun", bump=0.25),
    "Ahşap (akçaağaç)": _m(color=(0.88, 0.88, 0.88), spec=0.15, gloss=0.30, metal=0.00, refl=0.02, coat=0.35, tex="mimari_ahsap_akcaagac", bump=0.2),
    "Ahşap (meşe, koyu)": _m(color=(0.88, 0.88, 0.88), spec=0.15, gloss=0.30, metal=0.00, refl=0.02, coat=0.35, tex="mimari_ahsap_mese_koyu", bump=0.3),
    "Ahşap (meşe, açık)": _m(color=(0.88, 0.88, 0.88), spec=0.15, gloss=0.30, metal=0.00, refl=0.02, coat=0.35, tex="mimari_ahsap_mese_acik", bump=0.25),
    "Ahşap (çam)": _m(color=(0.88, 0.88, 0.88), spec=0.12, gloss=0.25, metal=0.00, refl=0.00, tex="mimari_ahsap_cam", bump=0.25),
    "Ahşap (ceviz)": _m(color=(0.88, 0.88, 0.88), spec=0.20, gloss=0.35, metal=0.00, refl=0.02, coat=0.35, tex="mimari_ahsap_ceviz", bump=0.25),
    "Ahşap (karaağaç)": _m(color=(0.88, 0.88, 0.88), spec=0.20, gloss=0.35, metal=0.00, refl=0.02, coat=0.35, tex="mimari_ahsap_karaagac", bump=0.2),
    "Parke (1)": _m(color=(0.88, 0.88, 0.88), spec=0.18, gloss=0.30, metal=0.00, refl=0.02, coat=0.35, tex="mimari_parke4", bump=0.4),
    "Parke (2)": _m(color=(0.88, 0.88, 0.88), spec=0.18, gloss=0.30, metal=0.00, refl=0.02, coat=0.35, tex="mimari_parke5", bump=0.3),
    "Tahta döşeme": _m(color=(0.88, 0.88, 0.88), spec=0.12, gloss=0.25, metal=0.00, refl=0.00, tex="mimari_tahta_doseme", bump=0.9),
    "Seramik karo": _m(color=(0.88, 0.88, 0.88), spec=0.40, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_seramik3", bump=0.5),
    "Karo (gri)": _m(color=(0.88, 0.88, 0.88), spec=0.35, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_karo_gri", bump=0.9),
    "Karo (açık kahve)": _m(color=(0.88, 0.88, 0.88), spec=0.35, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_karo_kahve", bump=0.9),
    "Karo (kırmızı)": _m(color=(0.88, 0.88, 0.88), spec=0.35, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_karo_kirmizi", bump=0.9),
    "Mozaik": _m(color=(0.88, 0.88, 0.88), spec=0.40, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_mozaik", bump=0.6),
    "Karo (beyaz)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_karo_beyaz", bump=0.9),
    "Karo (mavi)": _m(color=(0.88, 0.88, 0.88), spec=0.45, gloss=0.75, metal=0.00, refl=0.03, coat=0.8, tex="mimari_karo_mavi", bump=0.9),
    "Kiremit": _m(color=(0.88, 0.88, 0.88), spec=0.08, gloss=0.15, metal=0.00, refl=0.00, tex="mimari_kiremit", bump=1.2),
    "Çatı kaplama (kiremit 2)": _m(color=(0.88, 0.88, 0.88), spec=0.08, gloss=0.15, metal=0.00, refl=0.00, tex="mimari_cati1", bump=1.0),
    "Çatı kaplama (gri)": _m(color=(0.88, 0.88, 0.88), spec=0.08, gloss=0.15, metal=0.00, refl=0.00, tex="mimari_cati_gri", bump=1.3),
    "Çatı (sedir tahta)": _m(color=(0.88, 0.88, 0.88), spec=0.08, gloss=0.15, metal=0.00, refl=0.00, tex="mimari_cati_sedir", bump=1.4),
    "Çatı (terrakota)": _m(color=(0.88, 0.88, 0.88), spec=0.10, gloss=0.18, metal=0.00, refl=0.00, tex="mimari_cati_terrakota", bump=1.5),
    "Bakır sac (eskimiş)": _m(color=(0.88, 0.88, 0.88), spec=0.50, gloss=0.50, metal=0.70, refl=0.12, tex="mimari_bakir_eski"),
    "Çinko sac": _m(color=(0.88, 0.88, 0.88), spec=0.55, gloss=0.50, metal=0.80, refl=0.15, tex="mimari_cinko"),
    "Oluklu sac": _m(color=(0.88, 0.88, 0.88), spec=0.55, gloss=0.45, metal=0.80, refl=0.12, tex="mimari_oluklu_sac", bump=1.6),
    "Asfalt": _m(color=(0.88, 0.88, 0.88), spec=0.04, gloss=0.08, metal=0.00, refl=0.00, tex="mimari_asfalt", bump=1.0),
    "Toprak": _m(color=(0.88, 0.88, 0.88), spec=0.02, gloss=0.05, metal=0.00, refl=0.00, tex="mimari_toprak", bump=1.4),
    "Kesme taş kaldırım": _m(color=(0.88, 0.88, 0.88), spec=0.06, gloss=0.12, metal=0.00, refl=0.00, tex="mimari_kaldirim", bump=1.6),
    "Tuğla yaya yolu": _m(color=(0.88, 0.88, 0.88), spec=0.05, gloss=0.10, metal=0.00, refl=0.00, tex="mimari_tugla_yol", bump=1.3),
    "Halı (gri)": _m(color=(0.88, 0.88, 0.88), spec=0.02, gloss=0.05, metal=0.00, refl=0.00, tex="mimari_hali_gri", bump=1.3),
    "Deri (kahverengi)": _m(color=(0.32, 0.17, 0.09), spec=0.28, gloss=0.38, refl=0.02, bump_height=0.7, tex_layers=dict(color=[_i("mimari_deri3", blend="add", opacity=0.35)], bump=[_i("mimari_deri3")])),
    "Kumaş": _m(color=(0.88, 0.88, 0.88), spec=0.03, gloss=0.06, metal=0.00, refl=0.00, tex="mimari_kumas1", bump=1.0),
    "Çim": _m(color=(0.88, 0.88, 0.88), spec=0.02, gloss=0.05, metal=0.00, refl=0.00, tex="mimari_cim", bump=1.4),
}

CATEGORIES = [
    ("Plastik / kauçuk", ["Mat plastik", "Parlak plastik", "Beyaz plastik", "Siyah plastik", "Mavi plastik", "Yeşil plastik",
                          "Sarı plastik", "Kauçuk", "Silikon", "Naylon (mat)"]),
    ("Boya", ["Boya (araba)", "Boya (mavi metalik)", "Boya (siyah piyano)", "Boya (beyaz mat)", "Boya (gri mat)", "Toz boya (kum)"]),
    ("Metal", ["Krom", "Çelik (fırçalı)", "Çelik (cilalı)", "Paslanmaz çelik", "Dökme demir", "Fırçalı çelik (dokulu)", "Alüminyum",
               "Eloksal (siyah)", "Eloksal (mavi)", "Eloksal (kırmızı)", "Altın", "Gümüş", "Bakır", "Pirinç", "Bronz", "Titanyum",
               "Kurşun", "Pas"]),
    ("Cam / sıvı", ["Cam", "Cam (yeşilimsi)", "Cam (füme)", "Cam (mavi)", "Buzlu cam", "Akrilik (şeffaf)", "Su"]),
    ("Doğal / yapı", ["Ahşap (cilalı)", "Ahşap (dokulu)", "Mermer (dokulu)", "Travertin", "Beton", "Tuğla", "Taş kaplama",
                      "Terrakota", "Sıva", "Çakıl", "Seramik", "Porselen"]),
    ("Mimari", ['Granit (gri)', 'Granit (bej)', 'Granit (mavi inci)', 'Granit (siyah)', 'Granit (kırmızı)', 'Granit (yeşil)', 'Mermer (Carrara)', 'Mermer (Botticino)', 'Mermer (krem)', 'Mermer (gri)', 'Mermer (rosso)', 'Mermer (yeşil)', 'Kalker', 'Kumtaşı', 'Travertin (gümüş)', 'Kaba taş (kale)', 'Kesme taş', 'Dere taşı', 'Taş (düz)', 'Tuğla (eski)', 'Tuğla (yeni)', 'Tuğla (beyaz)', 'Beton (düz)', 'Beton (dökme)', 'Beton (açık gri)', 'Sıva (kırmızı)', 'Sıva (sarı)', 'Sıva (güneybatı)', 'Stuko', 'Sıva (dokulu beyaz)', 'Cephe kaplama (sedir)', 'Cephe kaplama (koyu)', 'Cephe kaplama (açık)', 'Kütük duvar', 'Ahşap (dişbudak)', 'Ahşap (maun)', 'Ahşap (akçaağaç)', 'Ahşap (meşe, koyu)', 'Ahşap (meşe, açık)', 'Ahşap (çam)', 'Ahşap (ceviz)', 'Ahşap (karaağaç)', 'Parke (1)', 'Parke (2)', 'Tahta döşeme', 'Seramik karo', 'Karo (gri)', 'Karo (açık kahve)', 'Karo (kırmızı)', 'Mozaik', 'Karo (beyaz)', 'Karo (mavi)', 'Kiremit', 'Çatı kaplama (kiremit 2)', 'Çatı kaplama (gri)', 'Çatı (sedir tahta)', 'Çatı (terrakota)', 'Bakır sac (eskimiş)', 'Çinko sac', 'Oluklu sac', 'Asfalt', 'Toprak', 'Kesme taş kaldırım', 'Tuğla yaya yolu', 'Halı (gri)', 'Deri (kahverengi)', 'Kumaş', 'Çim']),
    ("Deri / karbon", ["Deri (dokulu)", "Karbon fiber"]),
    ("Işık", ["Parlayan (ışık)", "LED (beyaz)", "LED (kırmızı)", "LED (yeşil)"]),
]


from . import matlib as _matlib      # noqa: E402  (prosedürel malzemeler; _m ve _p yukarıda tanımlı olmalı)
_matlib.extend(BUILTIN, CATEGORIES, _m, _p)
from . import i18n as _i18n          # noqa: E402
for _k, _v in _matlib.EN.items():
    _i18n.EN.setdefault(_k, _v)


def _drop_missing_textures():
    """Dosyası bulunmayan 'mimari_*' dokulu hazır malzemeleri (ve boşalan kategorileri) listeden çıkarır."""
    d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textures")
    for n, m in list(BUILTIN.items()):
        tx = {str(m.get("tex", ""))} | {str(L.get("tex", "")) for ls in m["tex_layers"].values() for L in ls}
        if any(t.startswith("mimari_") and not os.path.isfile(os.path.join(d, t + ".png")) for t in tx):
            del BUILTIN[n]
    CATEGORIES[:] = [(c, [n for n in ns if n in BUILTIN]) for c, ns in CATEGORIES]
    CATEGORIES[:] = [(c, ns) for c, ns in CATEGORIES if ns]


_drop_missing_textures()


_TR_ORDER = "abcçdefgğhıijklmnoöpqrsştuüvwxyz"     # q, w, x Türkçede yok ama İngilizce arayüz adları için yerlerinde
_TR_RANK = {c: i + 1 for i, c in enumerate(_TR_ORDER)}


def sort_key(text):
    """Türkçe alfabe sırası (a b c ç d e f g ğ h ı i j k l m n o ö p r s ş t u ü v y z); büyük/küçük harf ayrımsız.
    Tanınmayan karakterler (rakam, boşluk, parantez, başka diller) harflerden önce, kod sırasıyla gelir."""
    s = str(text).replace("İ", "i").replace("I", "ı").lower()
    return [(_TR_RANK[c], "") if c in _TR_RANK else (0, c) for c in s]


def category_of(name):
    for cat, names in CATEGORIES:
        if name in names:
            return cat
    return ""


def legacy_lib_path():
    """Eski saklama yeri (içerik klasörü ayarlanmadan önceki): <FreeCAD kullanıcı verisi>/YBTRayTracer/materials.json."""
    try:
        import FreeCAD
        base = FreeCAD.getUserAppDataDir()
    except Exception:
        base = os.path.expanduser("~")
    return os.path.join(base, "YBTRayTracer", "materials.json")


def user_lib_path():
    """Kullanıcı kütüphanesi: içerik klasörü ayarlıysa <içerik>/materials/materials.json, değilse eski yer."""
    from . import paths as _paths
    d = _paths.materials_dir()
    return os.path.join(d, "materials.json") if d else legacy_lib_path()


_USER = {"key": None, "lib": {}}


def load_user():
    """Kullanıcı kütüphanesi (yeni sözlük). Dosya değişmediyse yeniden okunmaz."""
    try:
        p = user_lib_path()
        fs = os.stat(p)
        key = (p, fs.st_mtime_ns, fs.st_size)
        if key != _USER["key"]:
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            _USER["lib"], _USER["key"] = {k: normalize(v) for k, v in raw.items()}, key
        return dict(_USER["lib"])
    except Exception:
        return {}


def save_user(lib):
    p = user_lib_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({k: dict(v, color=list(v["color"]) if v.get("color") else None) for k, v in lib.items()},
                  f, ensure_ascii=False, indent=1)


def new_layer(kind="image", **kw):
    """Yeni katman sözlüğü (kind: "image" | "proc")."""
    d = dict(LAYER_DEFAULT)
    d["type"] = kind
    d.update(kw)
    return d


def norm_layer(src):
    """Katman alanlarını geçerli aralıklara getirir (yeni sözlük döner)."""
    d = dict(LAYER_DEFAULT)
    for k in LAYER_DEFAULT:
        if k in src and src[k] is not None:
            d[k] = src[k]
    d["type"] = "proc" if d["type"] in ("proc", "procedural") else "image"
    d["name"] = str(d["name"] or "")
    d["on"] = bool(d["on"])
    d["opacity"] = min(max(float(d["opacity"]), 0.0), 1.0)
    d["blend"] = d["blend"] if d["blend"] in BLEND_KEYS else "normal"
    d["invert"] = bool(d["invert"])
    d["tex"] = str(d["tex"] or "")
    d["tex_scale"] = min(max(float(d["tex_scale"]), 0.0), 1e9)
    d["tex_proj"] = d["tex_proj"] if d["tex_proj"] in ("cubic", "planar", "cylindrical", "spherical") else "cubic"
    try:
        d["tex_axis"] = min(max(int(d["tex_axis"]), 0), 2)
    except Exception:
        d["tex_axis"] = 2
    for k in ("tex_sx", "tex_sy", "tex_sz"):
        d[k] = min(max(float(d[k]), 0.01), 1000.0)
    for k in ("tex_px", "tex_py", "tex_pz"):
        d[k] = min(max(float(d[k]), -1e9), 1e9)
    for k in ("tex_rx", "tex_ry", "tex_rz"):
        d[k] = min(max(float(d[k]), -360.0), 360.0)
    d["tex_world"] = bool(d["tex_world"])
    d["tex_fit"] = bool(d["tex_fit"])
    d["tile"] = d["tile"] if d["tile"] in ("auto", "repeat", "mirror", "edge", "once", "stochastic") else "auto"
    d["ptype"] = d["ptype"] if d["ptype"] in PROC_KEYS else "turbulence"
    d["pvalue"] = min(max(float(d["pvalue"]), 0.0), 1.0)
    d["pfreq"] = min(max(int(d["pfreq"]), 1), 8)
    d["ppower"] = min(max(float(d["ppower"]), 0.05), 0.95)
    d["pcontrast"] = min(max(float(d["pcontrast"]), -100.0), 100.0)
    d["pstripes"] = min(max(float(d["pstripes"]), 0.1), 500.0)
    d["pseed"] = int(d["pseed"])
    d["pauto"] = bool(d["pauto"])
    for k in ("pcolor1", "pcolor2"):
        c = d[k]
        d[k] = tuple(min(max(float(x), 0.0), 1.0) for x in (c if c and len(c) == 3 else LAYER_DEFAULT[k]))
    return d


def layer_active(L):
    """Katman render'ı etkiler mi: açık ve (prosedürel ya da görüntüsü seçili)."""
    return bool(L.get("on", True)) and (L.get("type") == "proc" or bool(L.get("tex")))


def layers_of(mat, chan):
    """Kanalın katman listesi (canlı başvuru; yoksa oluşturulur). Alttan üste sıralı."""
    return mat.setdefault("tex_layers", {}).setdefault(chan, [])


def has_layers(mat, chan):
    return any(layer_active(L) for L in (mat.get("tex_layers") or {}).get(chan, []))


def _legacy_layers(d):
    """Eski tek-doku alanlarından (tex*, tex_ch) katman listeleri üretir."""
    out = {}

    def conv(sp, chan):
        if not sp or not sp.get("tex"):
            return None
        L = {k: sp[k] for k in LAYER_DEFAULT if k in sp}
        L["type"] = "image"
        L["opacity"] = sp.get("tex_mix", 1.0)
        L["invert"] = sp.get("tex_invert", False)
        L["name"] = sp.get("name", "")
        return norm_layer(L)
    c = conv({k: d.get(k) for k in LEGACY_KEYS if d.get(k) is not None}, "color")
    if c:
        out["color"] = [c]
    raw = d.get("tex_ch") if isinstance(d.get("tex_ch"), dict) else {}
    for chn in GRAY_CHANNELS:
        sp = raw.get(chn)
        if isinstance(sp, dict):
            L = conv(sp, chn)
            if L:
                out[chn] = [L]
    return out


def normalize(d):
    """Eksik/bozuk alanları varsayılanla tamamla, aralıklara sıkıştır. Eski (tek doku) kayıtlar katmanlara çevrilir."""
    out = dict(DEFAULT)
    for k in KEYS:
        if k in d and d[k] is not None:
            out[k] = d[k]
    c = out["color"]
    out["color"] = tuple(min(max(float(x), 0.0), 1.0) for x in c) if c else None
    lim = dict(diffuse=(0, 1), spec=(0, 1), gloss=(0, 1), metal=(0, 1), refl=(0, 1), transp=(0, 1), ior=(1, 3), lum=(0, 1), coat=(0, 1), absorb=(0, 1), tint=(0, 1),
               bump_height=(0, 20), bump_lo=(0, 1), bump_hi=(0, 1))
    for k, (lo, hi) in lim.items():
        out[k] = min(max(float(out[k]), lo), hi)
    if out["bump_hi"] <= out["bump_lo"] + 0.01:      # seviye aralığı boş kalmasın
        out["bump_hi"] = min(1.0, out["bump_lo"] + 0.01)
        out["bump_lo"] = min(out["bump_lo"], out["bump_hi"] - 0.01)
    raw = d.get("tex_layers") if (isinstance(d.get("tex_layers"), dict) and d.get("tex_layers")) else None
    if raw is None:
        raw = _legacy_layers(d)
        b_ = (d.get("tex_ch") or {}).get("bump") if isinstance(d.get("tex_ch"), dict) else None
        if isinstance(b_, dict):
            out["bump_height"] = min(max(float(b_.get("tex_strength", 1.0)), 0.0), 20.0)
    lay = {}
    for chn in CHANNELS:
        ls = raw.get(chn)
        if isinstance(ls, (list, tuple)) and ls:
            lay[chn] = [norm_layer(L) for L in ls if isinstance(L, dict)]
    out["tex_layers"] = {k: v for k, v in lay.items() if v}
    return out


def library(doc=None):
    """Hazır + kullanıcı + belgeye gömülü malzemeler; aynı adda sonraki öncekini ezer. doc: belge (None = etkin belge).
    Belgenin kendi tanımı önceliklidir: kütüphanedeki aynı adlı malzeme değişince eski dosyanın görüntüsü değişmez."""
    lib = dict(BUILTIN)
    lib.update(load_user())
    try:
        from . import docstore
        lib.update(docstore.doc_materials(doc))
    except Exception:
        pass
    return lib


def get(name, lib=None, doc=None):
    if not name:
        return None
    lib = library(doc) if lib is None else lib
    m = lib.get(name)
    return normalize(m) if m is not None else None


def assigned(obj):
    """Nesneye atanmış malzeme adı ('' = yok). Link ise bağlı nesneye de bakılır."""
    for o in (obj, getattr(obj, "LinkedObject", None)):
        if o is None:
            continue
        try:
            v = getattr(o, PROP, "")
        except Exception:
            v = ""
        if v:
            return str(v)
    return ""


def _own(obj, prop):
    """Özellik nesnenin KENDİNDE mi? (App::Link, bağlı nesnenin özelliklerini de yansıtır; hasattr/getattr yanıltır.)"""
    try:
        return prop in obj.PropertiesList
    except Exception:
        return False


def included(obj):
    """Nesne render'a dahil mi? Özellik yoksa (hiç hariç tutulmamışsa) dahildir. Yalnız nesnenin kendi işareti geçerlidir:
    bir parça hariç tutulunca ona bağlı Link'ler (ve tersi) etkilenmez."""
    if not _own(obj, INC_PROP):
        return True
    try:
        return bool(getattr(obj, INC_PROP))
    except Exception:
        return True


def set_included(obj, flag):
    """Dahil et işaretini yaz. Özellik yalnızca ilk kez hariç tutulurken eklenir (belgeyle kaydolur)."""
    if not _own(obj, INC_PROP):
        if flag:
            return
        obj.addProperty("App::PropertyBool", INC_PROP, "YBT RayTracer", "Include this object in raytracer renders")
    if bool(getattr(obj, INC_PROP)) != bool(flag):
        setattr(obj, INC_PROP, bool(flag))


def assign(obj, name):
    """Nesneye malzeme ata ('' = kaldır). Özellik yoksa eklenir (belgeyle kaydolur)."""
    if not hasattr(obj, PROP):
        if not name:
            return
        obj.addProperty("App::PropertyString", PROP, "YBT RayTracer", "Raytracer material name")
    if getattr(obj, PROP) != (name or ""):
        setattr(obj, PROP, name or "")
