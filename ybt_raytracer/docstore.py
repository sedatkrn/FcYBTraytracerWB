# -*- coding: utf-8 -*-
"""Belgeyle birlikte saklama: render paneli ayarları ve belgede kullanılan malzeme tanımları FreeCAD belgesinin
'Meta' özelliğine (FCStd içinde saklanır) JSON olarak yazılır; belge başka bilgisayarda açılınca geri gelir.

  Meta["YBTSettings"]   panel ayarları (userdefaults.snapshot, makineye özgü anahtarlar hariç)
  Meta["YBTMaterials"]  belgedeki nesnelere atanmış malzemelerin tanımları (kütüphanedeki aynı addan önceliklidir)
"""
import copy
import json
from . import settings as S
from . import materials as M
from . import userdefaults as _ud

K_SET = "YBTSettings"
K_MAT = "YBTMaterials"
_SKIP = {"THREADS", "PARALLEL", "OUT_NAME", "DEBUG", "OUT_TO", "VIEW_LIGHTS", "ACCEL"}     # makineye / oturuma özgü


_OWN = [None]              # settings modülü şu an HANGİ belgenin ayarlarını taşıyor (belge adı; None = belirsiz)


def owner():
    return _OWN[0]


def own(doc):
    """settings modülü bu belgenin ayarlarını taşımıyorsa yükler (başka belgenin değerleri bu belgeye yazılmasın)."""
    if doc is not None and _OWN[0] != doc.Name:
        load_settings(doc)


def _meta(doc):
    try:
        return dict(doc.Meta)
    except Exception:
        return None


def _put(doc, key, text):
    m = _meta(doc)
    if m is None or m.get(key) == text:
        return False
    m[key] = text
    try:
        doc.Meta = m
        return True
    except Exception:
        return False


def save(doc):
    """Şu anki panel ayarlarını ve atanmış malzeme tanımlarını belgeye yazar (değişmediyse dokunmaz)."""
    if doc is None:
        return False
    snap = {k: v for k, v in _ud.snapshot().items() if k not in _SKIP}
    ch = _put(doc, K_SET, json.dumps(snap, ensure_ascii=False, sort_keys=True))
    return save_materials(doc, str(getattr(S, "FLOOR_MATERIAL", "") or "")) or ch


def _dump(defs):
    return json.dumps({n: dict(m, color=list(m["color"]) if m.get("color") else None) for n, m in defs.items()},
                      ensure_ascii=False, sort_keys=True)


def put_material(doc, name, mat):
    """Tek tanımı belgeye hemen yazar (düzenleyicide değişen malzeme; belgenin tanımı kütüphaneden önceliklidir)."""
    defs = dict(doc_materials(doc))
    defs[name] = M.normalize(mat)
    return _put(doc, K_MAT, _dump(defs))


def save_materials(doc, floor=None):
    """Belgede KULLANILAN malzemelerin tanımlarını belgeye yazar, kullanılmayanları çıkarır (değişmediyse dokunmaz).
    floor: sanal zeminin malzeme adı; None = belgede saklı ayarlardaki."""
    m = _meta(doc) if doc is not None else None
    if m is None:
        return False
    try:
        if floor is None:
            floor = str(json.loads(m.get(K_SET) or "{}").get("FLOOR_MATERIAL") or "")
        used = {M.assigned(o) for o in doc.Objects} | {floor}
        lib = M.library(doc)
        defs = {n: lib[n] for n in used if n and n in lib}
        if not defs and K_MAT not in m:
            return False
        return _put(doc, K_MAT, _dump(defs))
    except Exception:
        return False


def stale_builtin(doc):
    """Belgede saklı tanımı eklentinin şimdiki hazır malzemesinden farklı olan hazır malzeme adları (belgenin tanımı
    öncelikli olduğu için eklenti güncellenince bunlar eski görünümünde kalır)."""
    from .matpreview import key_of
    user = M.load_user()
    return sorted((n for n, m in doc_materials(doc).items() if n in M.BUILTIN and n not in user and key_of(m) != key_of(M.BUILTIN[n])),
                  key=M.sort_key)


def refresh_builtin(doc, names):
    """Adları verilen hazır malzemelerin belgedeki tanımını eklentideki güncel tanımla değiştirir."""
    defs = dict(doc_materials(doc))
    defs.update({n: M.normalize(M.BUILTIN[n]) for n in names if n in M.BUILTIN})
    return _put(doc, K_MAT, _dump(defs))


class _SaveObs(object):
    """Dosya kaydedilmeden hemen önce malzeme tanımlarını belgeye yazar (render alınmamış, pencere kapatılmamış olsa da)."""

    def slotStartSaveDocument(self, doc, _name):
        save_materials(doc)

    def slotDeletedDocument(self, doc):
        if getattr(doc, "Name", None) == _OWN[0]:
            _OWN[0] = None                                   # aynı ad ("Unnamed") yeni belgeye verilebilir


_OBS = []


def watch_saves():
    if not _OBS:
        import FreeCAD
        _OBS.append(_SaveObs())
        FreeCAD.addDocumentObserver(_OBS[0])


def get_setting(doc, key, default=None):
    """Tek ayarın bu belgedeki değeri: ayarlar bu belgeye aitse güncel değer, değilse belgede saklı olan."""
    if doc is not None and _OWN[0] == doc.Name:
        return getattr(S, key, default)
    try:
        return json.loads((_meta(doc) or {}).get(K_SET) or "{}").get(key, default)
    except Exception:
        return default


def put_setting(doc, key, value):
    """Tek ayarı belgede saklı ayarlara yazar (panel açılmadan değişen ayar, ör. sanal zeminin malzemesi)."""
    m = _meta(doc) if doc is not None else None
    if m is None:
        return False
    try:
        d = json.loads(m.get(K_SET) or "{}")
        d[key] = value
        return _put(doc, K_SET, json.dumps(d, ensure_ascii=False, sort_keys=True))
    except Exception:
        return False


def load_settings(doc):
    """Belgenin ayarlarını settings modülüne uygular; belgede saklı ayar varsa True.

    Her belge kendi ayarlarıyla açılır: önce fabrika değerleri, üstüne kullanıcının kayıtlı varsayılanları, üstüne belgede
    saklı olanlar. Eskiden saklı ayarı olmayan (yeni) belgeye önceki belgenin zemini, gökyüzü, GI'ı ve pozlaması geçiyordu.
    Makineye / oturuma özgü ayarlara (_SKIP) dokunulmaz."""
    _OWN[0] = doc.Name if doc is not None else None
    for vals in (_ud.FACTORY, _ud.default_values()):
        _ud.apply({k: copy.deepcopy(v) for k, v in vals.items() if k not in _SKIP})
    m = _meta(doc) if doc is not None else None
    raw = (m or {}).get(K_SET)
    if not raw:
        S.LIGHT_MODE = "objects"                                 # yeni belge hep ışık nesneleriyle (varsayılan kayıtta eski mod olsa da)
        return False
    try:
        vals = {k: v for k, v in json.loads(raw).items() if k not in _SKIP}
    except Exception:
        return False
    if "LIGHT_MODE" not in vals:                                 # yalnız tek ayarı yazılmış belge (put_setting) yeni belge gibidir
        vals["LIGHT_MODE"] = "legacy" if ("LIGHTS" in vals or "USE_FC_LIGHTS" in vals) else "objects"                            # ışık nesneleri öncesi (makro dönemi) belge: eski aydınlatmayla açılır
    return _ud.apply(vals) > 0


_CACHE = {}


def doc_materials(doc=None):
    """Belgeye gömülü malzeme tanımları (normalize edilmiş sözlük); yoksa {}. doc None: etkin belge."""
    try:
        if doc is None:
            import FreeCAD
            doc = FreeCAD.ActiveDocument
        raw = dict(doc.Meta).get(K_MAT) if doc is not None else None
    except Exception:
        raw = None
    if not raw:
        return {}
    if raw not in _CACHE:
        try:
            lib = {k: M.normalize(v) for k, v in json.loads(raw).items()}
        except Exception:
            lib = {}
        if len(_CACHE) > 8:
            _CACHE.clear()
        _CACHE[raw] = lib
    return _CACHE[raw]
