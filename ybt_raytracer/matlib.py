# -*- coding: utf-8 -*-
"""Prosedürel hazır malzemeler: görüntü dosyası kullanmaz, her boyutta net kalır, dikiş izi olmaz.

Desen boyu nesneye göredir (tex_scale 0 = en uzun kenarın %30'u); gerçek ölçü istenirse katmanın boyutu mm olarak girilir.
Her satır: ad -> (İngilizce ad, tanım). extend() bunları materials.BUILTIN ve CATEGORIES'e ekler; İngilizce adlar i18n'e gider."""

EN = {}


def _fine(k):
    """Deseni k kat küçültür (üç eksende)."""
    return dict(tex_sx=k, tex_sy=k, tex_sz=k)


def _groups(m, p):
    W = (1.0, 1.0, 1.0)

    def g(v):
        return (v, v, v)

    def brushed(col, **kw):
        d = dict(color=col, diffuse=0.40, spec=0.70, gloss=0.52, metal=1.0, refl=0.42, bump_height=0.35, tex_layers=dict(
            color=[p("streaks", pstripes=45.0, pfreq=3, ppower=0.7, pcontrast=45.0, pauto=True, pcolor1=g(0.45), pcolor2=W, blend="mul")],
            bump=[p("streaks", pstripes=45.0, pfreq=2, ppower=0.6, pauto=True)]))
        d.update(kw)
        return m(**d)

    def hammered(col, **kw):
        d = dict(color=col, diffuse=0.32, spec=0.85, gloss=0.74, metal=1.0, refl=0.55, bump_height=1.3,
                 tex_layers=dict(bump=[p("bumps", pstripes=9.0)]))
        d.update(kw)
        return m(**d)

    def flake(col, **kw):
        d = dict(color=col, diffuse=0.70, spec=0.75, gloss=0.55, metal=0.75, refl=0.18, coat=1.0, tex_layers=dict(
            color=[p("cells", pstripes=90.0, pcolor1=g(0.45), pcolor2=W, blend="mul", opacity=0.65)]))
        d.update(kw)
        return m(**d)

    def leather(col, dark, **kw):
        d = dict(color=col, spec=0.28, gloss=0.42, refl=0.02, bump_height=1.0, tex_layers=dict(
            color=[p("cracks", pstripes=22.0, ppower=0.35, pcolor1=dark, pcolor2=col)],
            bump=[p("cracks", pstripes=22.0, ppower=0.75), p("cracks", pstripes=48.0, ppower=0.8, pseed=3, blend="mul", opacity=0.35)]))
        d.update(kw)
        return m(**d)

    def wood(dark, light, rings=8.0, **kw):
        d = dict(color=tuple((a + b) / 2.0 for a, b in zip(dark, light)), spec=0.18, gloss=0.38, refl=0.015, bump_height=0.20, tex_layers=dict(
            color=[p("wood", pstripes=rings, pfreq=4, ppower=0.45, tex_axis=0, tex_sx=6.0, tex_py=0.0, pcolor1=dark, pcolor2=light),
                   p("streaks", pstripes=55.0, pfreq=2, pauto=True, pcolor1=(0.60, 0.54, 0.48), pcolor2=W, blend="mul", opacity=0.75)],
            bump=[p("streaks", pstripes=55.0, pfreq=2, pauto=True)]))
        d.update(kw)
        return m(**d)

    def parquet(dark, light, **kw):
        d = dict(color=tuple((a + b) / 2.0 for a, b in zip(dark, light)), spec=0.20, gloss=0.55, refl=0.02, coat=0.5, bump_height=0.35, tex_layers=dict(
            color=[p("planks", pstripes=5.0, pauto=True, pcolor1=tuple(c * 0.25 for c in dark), pcolor2=light),
                   p("streaks", pstripes=60.0, pfreq=3, ppower=0.6, pauto=True, pcolor1=(0.52, 0.45, 0.38), pcolor2=W, blend="mul", opacity=0.8)],
            bump=[p("planks", pstripes=5.0, pauto=True)]))
        d.update(kw)
        return m(**d)

    def cloth(c1, c2, n=36.0, twill=1, **kw):
        d = dict(color=tuple((a + b) / 2.0 for a, b in zip(c1, c2)), spec=0.03, gloss=0.08, bump_height=0.45, tex_layers=dict(
            color=[p("weave", pstripes=n, pfreq=twill, pauto=True, pcolor1=c1, pcolor2=c2),
                   p("streaks", pstripes=n * 1.5, pfreq=2, pauto=True, pcolor1=g(0.72), pcolor2=W, blend="mul", opacity=0.6)],
            bump=[p("weave", pstripes=n, pfreq=twill, pauto=True)]))
        d.update(kw)
        return m(**d)

    def _grouted(kind, n, grout, c1, c2):
        """Karo tonları (c1..c2) + derz rengi: önce karonun rengi, derz yeri karartılır, sonra derz rengi eklenir."""
        k = dict(pstripes=n, pauto=True)
        return [p(kind, pcolor1=tuple(1.6 * a - 0.6 * b if 1.6 * a > 0.6 * b else 0.0 for a, b in zip(c1, c2)), pcolor2=c2, **k),
                p(kind, pcontrast=100.0, pcolor2=W, blend="mul", **k),
                p(kind, pcontrast=100.0, pcolor1=grout, pcolor2=(0.0, 0.0, 0.0), blend="add", **k)]

    def tile(kind, grout, col, n, **kw):
        d = dict(color=col, spec=0.35, gloss=0.80, refl=0.03, coat=0.9, bump_height=0.45, tex_layers=dict(
            color=_grouted(kind, n, grout, tuple(c * 0.72 for c in col), col),
            bump=[p(kind, pstripes=n, pauto=True)]), bump_hi=0.6)
        d.update(kw)
        return m(**d)

    def veined(base, vein, sharp=0.35, add=False, **kw):
        d = dict(color=base, spec=0.35, gloss=0.80, refl=0.03, coat=0.9, tex_layers=dict(
            color=[p("fractal", pfreq=5, ppower=0.55, pcolor1=tuple(c * 0.86 for c in base), pcolor2=base),
                   p("thinveins", pstripes=1.3 if add else 2.0, pfreq=5, ppower=sharp, pcolor1=g(0.0) if add else W, pcolor2=vein, blend="add" if add else "mul")]))
        d.update(kw)
        return m(**d)

    def granite(c1, c2, spk, **kw):
        d = dict(color=tuple((a + b) / 2.0 for a, b in zip(c1, c2)), spec=0.35, gloss=0.78, refl=0.03, coat=0.8, tex_layers=dict(
            color=[p("cells", pstripes=24.0, pcontrast=45.0, pcolor1=c1, pcolor2=c2),
                   p("cells", pstripes=44.0, pseed=9, pcontrast=20.0, pcolor1=spk, pcolor2=W, blend="mul", opacity=0.9)]))
        d.update(kw)
        return m(**d)

    def gem(col, ior, transp=0.94, **kw):
        """Saydam, kesme taş: ışık içinde kırılır ve taşın rengine boyanır (tint)."""
        d = dict(color=col, spec=1.0, gloss=0.97, refl=1.0, transp=transp, ior=ior, tint=1.0)
        d.update(kw)
        return m(**d)

    def stone(col, *color, **kw):
        """Opak, cilalı (kabaşon) taş."""
        d = dict(color=col, spec=0.45, gloss=0.90, refl=0.04, coat=1.0, tex_layers=dict(color=list(color)) if color else {})
        d.update(kw)
        return m(**d)

    def agate(dark, mid, light, seed=0, **kw):
        """Akik: iç içe kapanan geniş renk kuşakları, üstünde ince açık/koyu çizgiler."""
        r = dict(pfreq=2, ppower=0.35, pseed=seed)
        return stone(mid, p("agate", pstripes=2.4, pcolor1=dark, pcolor2=mid, **r),
                     p("agate", pstripes=6.5, pcontrast=35.0, pcolor1=g(0.0), pcolor2=light, blend="screen", opacity=0.55, **r),
                     p("agate", pstripes=21.0, pcolor1=g(0.66), pcolor2=W, blend="mul", **r), **kw)

    def gold(col, **kw):
        d = dict(color=col, diffuse=0.28, spec=0.95, gloss=0.90, metal=1.0, refl=0.72)
        d.update(kw)
        return m(**d)

    return [
        ("Değerli taş", "Gemstones", [
            ("Elmas", None, None),
            ("Pembe elmas", "Pink diamond", gem((1.00, 0.72, 0.82), 2.42)),
            ("Yakut", "Ruby", gem((0.90, 0.06, 0.18), 1.77)),
            ("Safir", "Sapphire", gem((0.14, 0.26, 0.90), 1.77)),
            ("Zümrüt", "Emerald", gem((0.08, 0.74, 0.42), 1.58, tex_layers=dict(
                transp=[p("fractal", pfreq=5, ppower=0.65, pcontrast=20.0, pcolor1=g(0.0), pcolor2=W, blend="mul", opacity=0.30)]))),
            ("Ametist", "Amethyst", gem((0.66, 0.36, 0.90), 1.54)),
            ("Akuamarin", "Aquamarine", gem((0.62, 0.92, 0.96), 1.58)),
            ("Topaz (mavi)", "Topaz (blue)", gem((0.34, 0.76, 0.98), 1.62)),
            ("Topaz (bal)", "Topaz (honey)", gem((0.99, 0.70, 0.36), 1.62)),
            ("Sitrin", "Citrine", gem((1.00, 0.86, 0.34), 1.54)),
            ("Zebercet (peridot)", "Peridot", gem((0.72, 0.90, 0.28), 1.67)),
            ("Lal taşı (grena)", "Garnet", gem((0.66, 0.05, 0.10), 1.79)),
            ("Turmalin (pembe)", "Tourmaline (pink)", gem((0.98, 0.42, 0.68), 1.63)),
            ("Tanzanit", "Tanzanite", gem((0.40, 0.38, 0.94), 1.69)),
            ("Dumanlı kuvars", "Smoky quartz", gem((0.58, 0.46, 0.36), 1.54)),
            ("Pembe kuvars", "Rose quartz", gem((0.97, 0.74, 0.78), 1.54, 0.62, tex_layers=dict(
                color=[p("fractal", pfreq=5, ppower=0.6, pcolor1=(0.93, 0.62, 0.68), pcolor2=(1.0, 0.86, 0.88))]))),
            ("Kehribar", "Amber", gem((0.96, 0.60, 0.12), 1.54, 0.80, tex_layers=dict(
                color=[p("fractal", pfreq=5, ppower=0.6, pcontrast=40.0, pcolor1=(0.84, 0.40, 0.04), pcolor2=(1.0, 0.76, 0.26))]))),
            ("Ay taşı", "Moonstone", gem((0.80, 0.87, 0.98), 1.52, 0.50, lum=0.05, tex_layers=dict(
                color=[p("fractal", pfreq=3, ppower=0.5, pcolor1=(0.60, 0.75, 0.98), pcolor2=(0.98, 0.98, 0.97))]))),
            ("Akik (kırmızı)", "Agate (red)", agate((0.22, 0.02, 0.01), (0.62, 0.10, 0.04), (0.74, 0.48, 0.34), 1)),
            ("Akik (mavi)", "Agate (blue)", agate((0.03, 0.10, 0.30), (0.22, 0.42, 0.70), (0.60, 0.70, 0.80), 4)),
            ("Akik (yeşil)", "Agate (green)", agate((0.01, 0.15, 0.10), (0.12, 0.48, 0.32), (0.55, 0.72, 0.58), 6)),
            ("Akik (gri)", "Agate (grey)", agate((0.20, 0.17, 0.16), (0.52, 0.48, 0.45), (0.72, 0.68, 0.62), 9)),
            ("Oniks (siyah)", "Onyx (black)", stone((0.012, 0.012, 0.014), gloss=0.96)),
            ("Firuze (turkuaz)", "Turquoise", stone((0.12, 0.62, 0.64),
                p("fractal", pfreq=5, ppower=0.55, pcolor1=(0.06, 0.52, 0.56), pcolor2=(0.24, 0.76, 0.74)),
                p("thinveins", pstripes=1.5, pfreq=5, ppower=0.12, pcolor1=W, pcolor2=(0.22, 0.13, 0.08), blend="mul"), coat=0.6, gloss=0.75)),
            ("Lapis lazuli", "Lapis lazuli", stone((0.05, 0.12, 0.48),
                p("fractal", pfreq=6, ppower=0.6, pcontrast=25.0, pcolor1=(0.02, 0.05, 0.30), pcolor2=(0.09, 0.22, 0.64)),
                p("thinveins", pstripes=0.9, pfreq=7, ppower=0.05, pseed=11, pcolor1=g(0.0), pcolor2=(0.72, 0.54, 0.20), blend="add", opacity=0.75))),
            ("Malakit", "Malachite", stone((0.04, 0.42, 0.26),
                p("agate", pstripes=9.0, pfreq=2, ppower=0.3, pseed=2, pcolor1=(0.00, 0.17, 0.10), pcolor2=(0.10, 0.62, 0.38)),
                p("agate", pstripes=31.0, pfreq=2, ppower=0.3, pseed=2, pcolor1=g(0.60), pcolor2=W, blend="mul"))),
            ("Yeşim", "Jade", stone((0.20, 0.55, 0.32), p("fractal", pfreq=5, ppower=0.55, pcolor1=(0.10, 0.40, 0.21), pcolor2=(0.42, 0.74, 0.50)), lum=0.05)),
            ("Kaplan gözü", "Tiger's eye", stone((0.50, 0.28, 0.08),
                p("marble", pstripes=1.7, pfreq=2, ppower=0.35, tex_axis=2, pcolor1=(0.20, 0.08, 0.02), pcolor2=(0.86, 0.55, 0.16)),
                p("marble", pstripes=6.0, pfreq=3, ppower=0.4, tex_axis=2, pcolor1=g(0.55), pcolor2=W, blend="mul"))),
            ("Kan taşı", "Bloodstone", stone((0.05, 0.20, 0.13),
                p("fractal", pfreq=5, ppower=0.6, pcolor1=(0.02, 0.12, 0.08), pcolor2=(0.09, 0.30, 0.19)),
                p("thinveins", pstripes=1.8, pfreq=6, ppower=0.30, pseed=6, pcolor1=g(0.0), pcolor2=(0.62, 0.02, 0.01), blend="add"))),
            ("Hematit", "Hematite", m(color=(0.17, 0.17, 0.19), diffuse=0.55, spec=0.90, gloss=0.90, metal=0.4, refl=0.24, coat=0.4)),
            ("Mercan", "Coral", stone((0.86, 0.20, 0.13), p("fractal", pfreq=4, ppower=0.6, pcolor1=(0.78, 0.13, 0.08), pcolor2=(0.94, 0.30, 0.20)), coat=0.7, gloss=0.80)),
            ("Oltu taşı", "Oltu stone (jet)", stone((0.030, 0.026, 0.024), coat=0.35, gloss=0.60, spec=0.35)),
            ("Opal", "Opal", stone((0.90, 0.92, 0.94),
                p("fractal", pfreq=4, ppower=0.5, pcolor1=(0.66, 0.78, 0.84), pcolor2=(0.90, 0.91, 0.90)),
                p("cells", pstripes=9.0, pseed=2, pcontrast=50.0, pcolor1=(1.0, 0.55, 0.62), pcolor2=(0.55, 1.0, 0.80), blend="mul", opacity=0.45),
                p("cells", pstripes=12.0, pseed=7, pcontrast=50.0, pcolor1=(0.45, 0.72, 1.0), pcolor2=(1.0, 0.95, 0.70), blend="mul", opacity=0.55), lum=0.08)),
            ("İnci", "Pearl", stone((0.95, 0.91, 0.86), p("fractal", pfreq=2, ppower=0.5, pcolor1=(0.97, 0.84, 0.82), pcolor2=(0.93, 0.96, 0.90)), refl=0.12, gloss=0.62, spec=0.5, coat=0.5)),
            ("İnci (siyah)", "Pearl (black)", stone((0.16, 0.17, 0.19), p("fractal", pfreq=2, ppower=0.5, pcolor1=(0.24, 0.13, 0.24), pcolor2=(0.11, 0.27, 0.25)), refl=0.18, gloss=0.62, spec=0.6, coat=0.5)),
            ("Sedef", "Mother of pearl", stone((0.88, 0.88, 0.86),
                p("agate", pstripes=4.0, pfreq=3, ppower=0.45, pcolor1=(0.95, 0.80, 0.86), pcolor2=(0.76, 0.93, 0.90)),
                p("agate", pstripes=13.0, pfreq=3, ppower=0.45, pseed=4, pcolor1=g(0.86), pcolor2=W, blend="mul"), refl=0.12, gloss=0.80)),
        ]),
        ("Kuyumcu metali", "Jewellery metal", [
            ("Altın (24 ayar)", "Gold (24K)", gold((1.00, 0.73, 0.22), refl=0.76)),
            ("Altın (22 ayar)", "Gold (22K)", gold((1.00, 0.77, 0.33))),
            ("Altın (18 ayar)", "Gold (18K)", gold((0.98, 0.81, 0.47))),
            ("Altın (14 ayar)", "Gold (14K)", gold((0.94, 0.81, 0.56), refl=0.68)),
            ("Rose altın", "Rose gold", gold((0.96, 0.69, 0.56))),
            ("Kırmızı altın", "Red gold", gold((0.93, 0.57, 0.40))),
            ("Beyaz altın", "White gold", gold((0.93, 0.91, 0.85), refl=0.76)),
            ("Yeşil altın", "Green gold", gold((0.92, 0.85, 0.50))),
            ("Altın (saten)", "Gold (satin)", gold((1.00, 0.77, 0.34), diffuse=0.55, spec=0.60, gloss=0.42, refl=0.38, bump_height=0.35,
                                                  tex_layers=dict(bump=[p("fractal", pfreq=3, ppower=0.6, **_fine(0.05))]))),
            ("Altın (kumlu)", "Gold (sandblasted)", gold((1.00, 0.76, 0.32), diffuse=0.75, spec=0.45, gloss=0.30, refl=0.20, bump_height=1.8,
                                                        tex_layers=dict(bump=[p("fractal", pfreq=3, ppower=0.7, **_fine(0.08))]))),
            ("Dövme altın", "Hammered gold", hammered((1.00, 0.76, 0.32), refl=0.60, bump_height=0.9)),
            ("Altın varak", "Gold leaf", gold((1.00, 0.77, 0.32), diffuse=0.40, gloss=0.70, refl=0.50, bump_height=0.9, tex_layers=dict(
                color=[p("cracks", pstripes=5.0, ppower=0.05, pcolor1=(0.42, 0.20, 0.08), pcolor2=W, blend="mul", opacity=0.6)],
                bump=[p("fractal", pfreq=5, ppower=0.6, **_fine(0.5))]))),
            ("Antik altın", "Antique gold", gold((0.86, 0.62, 0.26), diffuse=0.50, spec=0.70, gloss=0.66, refl=0.42, bump_height=0.4, tex_layers=dict(
                color=[p("fractal", pfreq=6, ppower=0.55, pcontrast=8.0, pcolor1=(0.42, 0.32, 0.22), pcolor2=W, blend="mul")],
                refl=[p("fractal", pfreq=6, ppower=0.55, pcontrast=8.0, pcolor1=g(0.3), pcolor2=W, blend="mul")],
                bump=[p("fractal", pfreq=6, ppower=0.65, **_fine(0.5))]))),
            ("Platin", "Platinum", gold((0.90, 0.90, 0.89), refl=0.74)),
            ("Rodyum kaplama", "Rhodium plating", gold((0.95, 0.95, 0.97), diffuse=0.14, gloss=0.98, refl=0.86)),
            ("Oksitli gümüş", "Oxidised silver", gold((0.72, 0.71, 0.70), diffuse=0.45, gloss=0.70, refl=0.48, bump_height=0.4, tex_layers=dict(
                color=[p("fractal", pfreq=6, ppower=0.55, pcontrast=8.0, pcolor1=(0.26, 0.26, 0.30), pcolor2=W, blend="mul")],
                bump=[p("fractal", pfreq=6, ppower=0.65, **_fine(0.5))]))),
        ]),
        ("Prosedürel metal", "Procedural metal", [
            ("Fırçalı alüminyum", "Brushed aluminium", brushed((0.90, 0.91, 0.92))),
            ("Fırçalı pirinç", "Brushed brass", brushed((0.90, 0.74, 0.40))),
            ("Fırçalı bakır", "Brushed copper", brushed((0.96, 0.58, 0.44))),
            ("Fırçalı altın", "Brushed gold", brushed((1.00, 0.77, 0.36))),
            ("Fırçalı siyah çelik", "Brushed black steel", brushed((0.20, 0.20, 0.22), refl=0.28)),
            ("Tornalanmış çelik", "Turned steel", m(color=(0.76, 0.77, 0.79), diffuse=0.32, spec=0.80, gloss=0.66, metal=1.0, refl=0.52, bump_height=0.5,
                                                  tex_layers=dict(bump=[p("lines", pstripes=60.0)]))),
            ("Dövme bakır", "Hammered copper", hammered((0.95, 0.56, 0.42))),
            ("Dövme pirinç", "Hammered brass", hammered((0.88, 0.72, 0.38))),
            ("Dövme demir", "Wrought iron", hammered((0.16, 0.16, 0.17), diffuse=0.7, refl=0.10, gloss=0.42, spec=0.4)),
            ("Tırtıllı çelik", "Knurled steel", m(color=(0.74, 0.75, 0.77), diffuse=0.40, spec=0.75, gloss=0.62, metal=1.0, refl=0.42, bump_height=0.9,
                                               tex_layers=dict(bump=[p("knurl", pstripes=22.0, pauto=True)],
                                                               diffuse=[p("knurl", pstripes=22.0, pauto=True, blend="mul", opacity=0.5)]))),
            ("Baklava sac", "Tread plate", m(color=(0.80, 0.81, 0.83), diffuse=0.45, spec=0.70, gloss=0.58, metal=1.0, refl=0.36, bump_height=1.3,
                                           tex_layers=dict(bump=[p("plate", pstripes=9.0, pauto=True)]))),
            ("Delikli sac", "Perforated sheet", m(color=(0.78, 0.79, 0.81), diffuse=0.45, spec=0.70, gloss=0.58, metal=1.0, refl=0.34,
                                               tex_layers=dict(transp=[p("dots", pstripes=14.0, pauto=True)]))),
            ("Döküm alüminyum", "Cast aluminium", m(color=(0.74, 0.75, 0.76), diffuse=0.70, spec=0.45, gloss=0.38, metal=0.9, refl=0.10, bump_height=1.1,
                                                 tex_layers=dict(bump=[p("fractal", pfreq=4, ppower=0.7, **_fine(0.16))]))),
            ("Galvaniz sac", "Galvanised sheet", m(color=(0.74, 0.77, 0.80), diffuse=0.60, spec=0.55, gloss=0.55, metal=1.0, refl=0.26,
                                                tex_layers=dict(color=[p("cells", pstripes=13.0, pcolor1=g(0.66), pcolor2=W, blend="mul")],
                                                                refl=[p("cells", pstripes=13.0, blend="mul", opacity=0.6)]))),
            ("Paslı çelik", "Rusted steel", m(color=(0.42, 0.30, 0.24), diffuse=0.95, spec=0.25, gloss=0.30, metal=0.35, refl=0.12, bump_height=1.0, tex_layers=dict(
                color=[p("fractal", pfreq=5, ppower=0.55, pseed=4, pcontrast=100.0, pcolor1=(0.62, 0.62, 0.63), pcolor2=(0.62, 0.27, 0.10)),
                       p("fractal", pfreq=6, ppower=0.6, pcontrast=30.0, pcolor1=(0.45, 0.38, 0.34), pcolor2=W, blend="mul", **_fine(0.4))],
                refl=[p("fractal", pfreq=5, ppower=0.55, pseed=4, pcontrast=100.0, invert=True, blend="mul")],
                bump=[p("fractal", pfreq=6, ppower=0.7, **_fine(0.4))]))),
            ("Patinalı bakır", "Copper patina", m(color=(0.30, 0.52, 0.45), diffuse=0.95, spec=0.18, gloss=0.28, metal=0.2, refl=0.03, bump_height=0.6, tex_layers=dict(
                color=[p("fractal", pfreq=6, ppower=0.6, pcontrast=45.0, pcolor1=(0.40, 0.24, 0.16), pcolor2=(0.36, 0.68, 0.58))],
                bump=[p("fractal", pfreq=6, ppower=0.65)]))),
            ("Şam çeliği", "Damascus steel", m(color=(0.55, 0.56, 0.58), diffuse=0.55, spec=0.65, gloss=0.62, metal=1.0, refl=0.30, bump_height=0.25, tex_layers=dict(
                color=[p("marble", pstripes=7.0, pfreq=4, ppower=0.6, pcolor1=(0.22, 0.22, 0.24), pcolor2=(0.82, 0.83, 0.85))],
                bump=[p("marble", pstripes=7.0, pfreq=4, ppower=0.6)]))),
        ]),
        ("Prosedürel boya / plastik", "Procedural paint / plastic", [
            ("Metalik boya (gümüş)", "Metallic paint (silver)", flake((0.72, 0.74, 0.77))),
            ("Metalik boya (kırmızı)", "Metallic paint (red)", flake((0.66, 0.05, 0.06))),
            ("Metalik boya (yeşil)", "Metallic paint (green)", flake((0.05, 0.36, 0.20))),
            ("Metalik boya (antrasit)", "Metallic paint (anthracite)", flake((0.20, 0.21, 0.23))),
            ("Çekiç boya (gri)", "Hammertone paint (grey)", m(color=(0.44, 0.47, 0.50), diffuse=0.85, spec=0.55, gloss=0.62, metal=0.3, refl=0.07, coat=0.5, bump_height=1.0,
                                                           tex_layers=dict(bump=[p("bumps", pstripes=26.0)],
                                                                           color=[p("bumps", pstripes=26.0, pcolor1=g(0.62), pcolor2=W, blend="mul")]))),
            ("Toz boya (siyah)", "Powder coat (black)", m(color=(0.07, 0.07, 0.075), spec=0.30, gloss=0.40, refl=0.03, bump_height=0.6,
                                                       tex_layers=dict(bump=[p("fractal", pfreq=3, ppower=0.6, **_fine(0.07))]))),
            ("Dokulu plastik (siyah)", "Textured plastic (black)", m(color=(0.09, 0.09, 0.095), spec=0.22, gloss=0.32, refl=0.02, bump_height=0.8,
                                                                 tex_layers=dict(bump=[p("cells", pstripes=60.0)]))),
            ("3B baskı (PLA beyaz)", "3D print (white PLA)", m(color=(0.90, 0.90, 0.88), spec=0.30, gloss=0.45, refl=0.02, bump_height=0.35, tex_layers=dict(
                bump=[p("lines", pstripes=40.0)], diffuse=[p("lines", pstripes=40.0, blend="mul", opacity=0.22)]))),
            ("3B baskı (PLA turuncu)", "3D print (orange PLA)", m(color=(0.96, 0.38, 0.05), spec=0.30, gloss=0.45, refl=0.02, bump_height=0.35, tex_layers=dict(
                bump=[p("lines", pstripes=40.0)], diffuse=[p("lines", pstripes=40.0, blend="mul", opacity=0.22)]))),
        ]),
        ("Prosedürel cam", "Procedural glass", [
            ("Nervürlü cam", "Reeded glass", m(color=(0.88, 0.96, 0.95), spec=1.0, gloss=0.92, refl=0.9, transp=0.90, ior=1.5, bump_height=1.6,
                                              tex_layers=dict(bump=[p("lines", pstripes=12.0, tex_axis=0)]))),
            ("Damla cam", "Pebbled glass", m(color=(0.88, 0.96, 0.95), spec=1.0, gloss=0.92, refl=0.9, transp=0.90, ior=1.5, bump_height=1.4,
                                           tex_layers=dict(bump=[p("bumps", pstripes=16.0)]))),
            ("Şişe camı (yeşil)", "Bottle glass (green)", m(color=(0.05, 0.36, 0.13), spec=1.0, gloss=0.95, refl=1.0, transp=0.80, ior=1.52, absorb=0.45)),
            ("Şişe camı (kehribar)", "Bottle glass (amber)", m(color=(0.52, 0.22, 0.03), spec=1.0, gloss=0.95, refl=1.0, transp=0.80, ior=1.52, absorb=0.45)),
            ("Cam (kırmızı)", "Glass (red)", m(color=(0.80, 0.04, 0.05), spec=1.0, gloss=0.95, refl=1.0, transp=0.82, ior=1.5, absorb=0.40)),
        ]),
        ("Prosedürel taş", "Procedural stone", [
            ("Granit (gri, prosedürel)", "Granite (grey, procedural)", granite((0.30, 0.30, 0.32), (0.86, 0.86, 0.85), (0.22, 0.22, 0.24))),
            ("Granit (pembe, prosedürel)", "Granite (pink, procedural)", granite((0.50, 0.30, 0.26), (0.92, 0.72, 0.65), (0.20, 0.18, 0.18))),
            ("Granit (yeşil, prosedürel)", "Granite (green, procedural)", granite((0.05, 0.13, 0.10), (0.34, 0.50, 0.42), (0.15, 0.18, 0.17))),
            ("Mermer (beyaz, prosedürel)", "Marble (white, procedural)", veined((0.94, 0.94, 0.93), (0.42, 0.43, 0.46))),
            ("Mermer (siyah, altın damar)", "Marble (black, gold veins)", veined((0.045, 0.045, 0.05), (0.80, 0.58, 0.26), 0.12, True)),
            ("Mermer (yeşil, prosedürel)", "Marble (green, procedural)", veined((0.07, 0.25, 0.17), (0.62, 0.76, 0.68), 0.15, True)),
            ("Oniks (bal)", "Onyx (honey)", m(color=(0.86, 0.62, 0.32), spec=0.35, gloss=0.85, refl=0.03, coat=1.0, lum=0.08, tex_layers=dict(
                color=[p("marble", pstripes=3.0, pfreq=5, ppower=0.55, pcolor1=(0.62, 0.32, 0.12), pcolor2=(0.97, 0.86, 0.62))]))),
            ("Terrazzo", "Terrazzo", m(color=(0.86, 0.85, 0.82), spec=0.30, gloss=0.75, refl=0.03, coat=0.8, tex_layers=dict(
                color=[p("cells", pstripes=16.0, pcolor1=(0.42, 0.30, 0.26), pcolor2=(1.0, 0.97, 0.92)),
                       p("cracks", pstripes=16.0, ppower=0.28, pcolor1=(0.88, 0.87, 0.84), pcolor2=(0.0, 0.0, 0.0), blend="max")]))),
            ("Arnavut kaldırımı", "Cobblestone", m(color=(0.44, 0.43, 0.42), spec=0.08, gloss=0.18, bump_height=2.4, tex_layers=dict(
                color=[p("cells", pstripes=8.0, pcolor1=(0.30, 0.29, 0.28), pcolor2=(0.66, 0.64, 0.61)),
                       p("cracks", pstripes=8.0, ppower=0.30, pcolor1=(0.20, 0.18, 0.16), pcolor2=W, blend="mul"),
                       p("fractal", pfreq=5, ppower=0.7, pcolor1=g(0.70), pcolor2=W, blend="mul", **_fine(0.3))],
                bump=[p("cracks", pstripes=8.0, ppower=0.80), p("fractal", pfreq=4, ppower=0.7, opacity=0.18, **_fine(0.3))]))),
            ("Arduvaz", "Slate", m(color=(0.20, 0.23, 0.26), spec=0.18, gloss=0.35, refl=0.015, bump_height=1.4, tex_layers=dict(
                color=[p("fractal", pfreq=6, ppower=0.6, pcolor1=(0.12, 0.14, 0.17), pcolor2=(0.30, 0.34, 0.37), tex_sz=0.25)],
                bump=[p("fractal", pfreq=6, ppower=0.6, pcontrast=40.0, tex_sz=0.25)]))),
            ("Kumtaşı (katmanlı)", "Sandstone (layered)", m(color=(0.80, 0.60, 0.42), spec=0.04, gloss=0.10, bump_height=0.7, tex_layers=dict(
                color=[p("fractal", pfreq=5, ppower=0.6, pcontrast=35.0, pcolor1=(0.62, 0.38, 0.23), pcolor2=(0.93, 0.77, 0.57), tex_sx=3.0, tex_sy=3.0, tex_sz=0.35)],
                bump=[p("fractal", pfreq=4, ppower=0.7, **_fine(0.15))]))),
            ("Brüt beton", "Raw concrete", m(color=(0.60, 0.60, 0.58), spec=0.05, gloss=0.14, bump_height=0.7, tex_layers=dict(
                color=[p("fractal", pfreq=6, ppower=0.6, pcolor1=(0.46, 0.46, 0.45), pcolor2=(0.74, 0.73, 0.71))],
                bump=[p("fractal", pfreq=5, ppower=0.7, **_fine(0.35)), p("bumps", pstripes=18.0, pcontrast=60.0, invert=True, blend="mul", opacity=0.25)]))),
            ("Kum", "Sand", m(color=(0.85, 0.72, 0.52), spec=0.04, gloss=0.10, bump_height=1.4, tex_layers=dict(
                color=[p("cells", pstripes=80.0, pcolor1=(0.70, 0.55, 0.36), pcolor2=(0.97, 0.87, 0.68))],
                bump=[p("marble", pstripes=3.0, pfreq=2, ppower=0.4, tex_axis=0), p("cells", pstripes=80.0, opacity=0.12)]))),
            ("Çatlak toprak", "Cracked earth", m(color=(0.56, 0.42, 0.30), spec=0.03, gloss=0.08, bump_height=1.6, tex_layers=dict(
                color=[p("fractal", pfreq=5, ppower=0.6, pcolor1=(0.44, 0.31, 0.21), pcolor2=(0.68, 0.53, 0.39)),
                       p("cracks", pstripes=6.0, ppower=0.08, pcolor1=(0.16, 0.10, 0.07), pcolor2=W, blend="mul")],
                bump=[p("cracks", pstripes=6.0, ppower=0.18)]))),
            ("Lav", "Lava", m(color=(0.07, 0.055, 0.05), spec=0.10, gloss=0.25, bump_height=2.0, tex_layers=dict(
                color=[p("cracks", pstripes=5.0, ppower=0.16, pcolor1=(1.0, 0.30, 0.03), pcolor2=(0.075, 0.06, 0.055))],
                lum=[p("cracks", pstripes=5.0, ppower=0.16, invert=True)],
                bump=[p("cracks", pstripes=5.0, ppower=0.35), p("fractal", pfreq=5, ppower=0.7, opacity=0.3, **_fine(0.3))]))),
        ]),
        ("Prosedürel ahşap", "Procedural wood", [
            ("Meşe (prosedürel)", "Oak (procedural)", wood((0.50, 0.33, 0.17), (0.80, 0.62, 0.40))),
            ("Ceviz (prosedürel)", "Walnut (procedural)", wood((0.17, 0.09, 0.05), (0.44, 0.27, 0.16), 7.0)),
            ("Çam (prosedürel)", "Pine (procedural)", wood((0.74, 0.49, 0.25), (0.95, 0.80, 0.56), 5.0)),
            ("Kiraz (prosedürel)", "Cherry (procedural)", wood((0.42, 0.17, 0.08), (0.72, 0.38, 0.21), 6.0)),
            ("Abanoz (vernikli)", "Ebony (varnished)", wood((0.030, 0.022, 0.018), (0.13, 0.095, 0.075), 10.0, coat=1.0)),
            ("Kontrplak", "Plywood", m(color=(0.82, 0.66, 0.46), spec=0.08, gloss=0.22, tex_layers=dict(
                color=[p("lines", pstripes=10.0, pcontrast=60.0, pcolor1=(0.56, 0.37, 0.21), pcolor2=(0.90, 0.75, 0.55)),
                       p("streaks", pstripes=40.0, pfreq=3, pauto=True, pcolor1=(0.72, 0.64, 0.55), pcolor2=W, blend="mul")]))),
            ("Parke (meşe, prosedürel)", "Parquet (oak, procedural)", parquet((0.55, 0.38, 0.22), (0.84, 0.64, 0.42))),
            ("Parke (ceviz, prosedürel)", "Parquet (walnut, procedural)", parquet((0.20, 0.12, 0.07), (0.48, 0.30, 0.18))),
            ("Parke (gri, prosedürel)", "Parquet (grey, procedural)", parquet((0.34, 0.33, 0.31), (0.70, 0.68, 0.65))),
        ]),
        ("Prosedürel kumaş / deri", "Procedural fabric / leather", [
            ("Karbon fiber (kırmızı)", "Carbon fibre (red)", m(color=(0.30, 0.02, 0.02), spec=0.45, gloss=0.55, refl=0.05, coat=1.0, bump_height=0.25, tex_layers=dict(
                color=[p("weave", pstripes=22.0, pfreq=2, pauto=True, pcolor1=(0.05, 0.005, 0.005), pcolor2=(0.62, 0.04, 0.04))],
                bump=[p("weave", pstripes=22.0, pfreq=2, pauto=True)]))),
            ("Kevlar", "Kevlar", m(color=(0.75, 0.60, 0.16), spec=0.30, gloss=0.50, refl=0.03, coat=0.7, bump_height=0.35, tex_layers=dict(
                color=[p("weave", pstripes=22.0, pfreq=1, pauto=True, pcolor1=(0.40, 0.29, 0.05), pcolor2=(0.95, 0.80, 0.28))],
                bump=[p("weave", pstripes=22.0, pfreq=1, pauto=True)]))),
            ("Keten", "Linen", cloth((0.55, 0.48, 0.37), (0.90, 0.84, 0.72))),
            ("Kot kumaşı", "Denim", cloth((0.05, 0.09, 0.20), (0.36, 0.48, 0.68), 44.0, 2)),
            ("Kumaş (kırmızı)", "Fabric (red)", cloth((0.28, 0.03, 0.04), (0.74, 0.12, 0.13))),
            ("Kumaş (antrasit)", "Fabric (anthracite)", cloth((0.07, 0.07, 0.08), (0.32, 0.33, 0.35))),
            ("Deri (siyah)", "Leather (black)", leather((0.10, 0.10, 0.105), (0.03, 0.03, 0.03))),
            ("Deri (taba)", "Leather (tan)", leather((0.62, 0.34, 0.16), (0.30, 0.14, 0.06))),
            ("Deri (bordo)", "Leather (burgundy)", leather((0.40, 0.06, 0.08), (0.16, 0.02, 0.03))),
        ]),
        ("Prosedürel döşeme", "Procedural tiling", [
            ("Fayans (beyaz)", "Wall tile (white)", tile("tiles", (0.52, 0.52, 0.50), (0.95, 0.95, 0.94), 6.0)),
            ("Fayans (turkuaz)", "Wall tile (turquoise)", tile("tiles", (0.60, 0.62, 0.60), (0.10, 0.56, 0.58), 6.0)),
            ("Metro fayans", "Subway tile", tile("bricks", (0.55, 0.55, 0.54), (0.94, 0.94, 0.92), 8.0)),
            ("Petek karo (beyaz)", "Hexagon tile (white)", tile("hexagons", (0.34, 0.34, 0.35), (0.94, 0.94, 0.93), 7.0)),
            ("Petek karo (lacivert)", "Hexagon tile (navy)", tile("hexagons", (0.66, 0.60, 0.46), (0.06, 0.14, 0.32), 7.0)),
            ("Havuz mozaiği", "Pool mosaic", tile("tiles", (0.78, 0.84, 0.86), (0.05, 0.42, 0.70), 16.0)),
            ("Tuğla (prosedürel)", "Brick (procedural)", tile("bricks", (0.84, 0.80, 0.74), (0.66, 0.25, 0.16), 9.0, spec=0.05, gloss=0.12, refl=0.0, coat=0.0, bump_height=0.8, tex_layers=dict(
                color=_grouted("bricks", 9.0, (0.72, 0.69, 0.64), (0.46, 0.15, 0.10), (0.76, 0.32, 0.21)) + [
                       p("fractal", pfreq=5, ppower=0.7, pcolor1=g(0.62), pcolor2=W, blend="mul", **_fine(0.4))],
                bump=[p("bricks", pstripes=9.0, pauto=True), p("fractal", pfreq=4, ppower=0.7, opacity=0.2, **_fine(0.25))]))),
            ("Kauçuk zemin (noktalı)", "Studded rubber floor", m(color=(0.10, 0.10, 0.11), spec=0.15, gloss=0.25, refl=0.01, bump_height=0.7,
                                                               tex_layers=dict(bump=[p("dots", pstripes=12.0, pauto=True)]))),
        ]),
        ("Işık", None, [
            ("LED (mavi)", "LED (blue)", m(color=(0.12, 0.35, 1.00), spec=0.0, lum=1.0)),
            ("LED (sıcak beyaz)", "LED (warm white)", m(color=(1.00, 0.80, 0.52), spec=0.0, lum=1.0)),
        ]),
    ]


_COARSE = ("cells", "cracks", "bumps", "streaks", "weave", "tiles", "hexagons", "planks", "knurl", "plate", "lines", "bricks", "dots")


def extend(builtin, categories, m, p0):
    def p(ptype, **kw):                                   # hücreli desenler nesne üzerinde okunacak irilikte olsun
        if ptype in _COARSE and "tex_sx" not in kw:
            kw.update(_fine(2.3))
        return p0(ptype, **kw)
    cats = dict((c, ns) for c, ns in categories)
    for tr, en, items in _groups(m, p):
        if en:
            EN[tr] = en
        if tr not in cats:
            cats[tr] = []
            i = next((k for k, (c, _n) in enumerate(categories) if c == "Işık"), len(categories))
            categories.insert(i, (tr, cats[tr]))
        for name, ename, mat in items:
            if mat is None:                               # tanımı materials.py'de; yalnız bu grupta listelenir
                cats[tr].append(name)
                continue
            EN[name] = ename
            builtin[name] = mat
            cats[tr].append(name)
