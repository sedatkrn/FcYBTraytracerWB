# -*- coding: utf-8 -*-
"""Hazır malzemelerin küçük resimlerini ybt_raytracer/thumbs içine üretir (malzeme tanımı ya da numune değişince çalıştırın).
FreeCAD Python konsolunda: exec(open("<eklenti>/tools/make_thumbs.py").read(), {"__file__": "<eklenti>/tools/make_thumbs.py"})"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from ybt_raytracer import matpreview as P, materials as M      # noqa: E402

out = os.path.join(ROOT, "ybt_raytracer", "thumbs")
want = {P.key_of(m) + ".jpg": m for m in M.BUILTIN.values()}
os.makedirs(out, exist_ok=True)
for f in os.listdir(out):
    if f not in want:
        os.remove(os.path.join(out, f))
for f, m in want.items():
    p = os.path.join(out, f)
    if not os.path.isfile(p):
        P.save(P.render_thumb(m), p)
print(len(want), "resim:", out)
