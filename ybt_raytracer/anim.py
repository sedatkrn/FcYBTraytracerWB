# -*- coding: utf-8 -*-
"""Sahne animasyonu: zaman çizelgesi, hareket izleri ve bunların bir kareye uygulanması.

İki tür hareket izi var:

  sim   FreeCAD'in kendi Assembly simülasyonu. Ağaçtaki bir `Simulation` nesnesine sağ tuş >
        "YBT sahnesine ekle" ile gelir. Montajın çözümü FreeCAD'de üretilir
        (`Assembly.generateSimulation` -> `numberOfFrames` -> `updateForFrame`); eklemler,
        kısıtlar ve çarpışmayan çözüm FreeCAD'in işi. Çözüm MONTAJ nesnesinde durduğu için
        kareler iz eklenirken bir kez PİŞİRİLİR, yani parça yerleşimi olarak saklanır: böylece
        aynı montajdan birden çok simülasyon yan yana durabilir ve oynatmada çözücü çalışmaz.
        Bir sahnede istenen sayıda sim izi olabilir; her izin kendi başlangıç karesi vardır.

  keys  Anahtar kare izi. Bir nesnenin (gövde, kamera, ışık... Placement'ı olan her şey)
        belirli karelerdeki YERLEŞİMİ saklanır; aradaki karelerde konum doğrusal, dönüş
        slerp ile ara değerlenir. Kullanım: kareye git, nesneyi taşı, "Anahtar Kare Ekle".

İzler belgeyle birlikte saklanır (docstore, `Meta["YBTScene"]`), böylece dosyayı başka
bilgisayarda açınca animasyon durur.

ÖNEMLİ: izleri uygulamak nesnelerin Placement'ını DEĞİŞTİRİR. Editör açılırken her nesnenin
özgün yerleşimi saklanır, kapanırken `restore()` ile geri yazılır; belge kirlenmez.
"""
import json

K_SCENE = "YBTScene"

SIM, KEYS = "sim", "keys"


# --------------------------------------------------------------------- yardımcılar
def _fc():
    import FreeCAD
    return FreeCAD


def _obj(doc, name):
    try:
        return doc.getObject(name)
    except Exception:
        return None


def assembly_of(sim):
    """Bir Simulation nesnesinin ait olduğu Assembly (FreeCAD'in kendi kuralı: InList'te aranır)."""
    if sim is None:
        return None
    try:
        for o in sim.InList:
            if o.isDerivedFrom("Assembly::AssemblyObject"):
                return o
        for o in sim.InList:                              # Simulation -> SimulationGroup -> Assembly
            for p in o.InList:
                if p.isDerivedFrom("Assembly::AssemblyObject"):
                    return p
    except Exception:
        pass
    return None


def is_simulation(o):
    """Ağaçtaki nesne bir Assembly simülasyonu mu? (SimulationGroup içindeki FeaturePython)"""
    if o is None or not hasattr(o, "Proxy"):
        return False
    try:
        if not o.isDerivedFrom("App::FeaturePython"):
            return False
        if type(getattr(o, "Proxy", None)).__name__ != "Simulation":
            return False
        return assembly_of(o) is not None
    except Exception:
        return False


def _placement_list(pl):
    b, q = pl.Base, pl.Rotation.Q
    return [[float(b.x), float(b.y), float(b.z)], [float(q[0]), float(q[1]), float(q[2]), float(q[3])]]


def _placement(data):
    FreeCAD = _fc()
    (x, y, z), q = data
    return FreeCAD.Placement(FreeCAD.Vector(x, y, z), FreeCAD.Rotation(q[0], q[1], q[2], q[3]))


def _asm_parts(asm):
    """Montajın yerleşimi sürülebilen çocukları. Gerçekten kımıldayanlar pişirmede süzülür."""
    out = []
    try:
        for o in asm.Group:
            try:
                if hasattr(o, "Placement") and o.Placement is not None:
                    out.append(o)
            except Exception:
                pass
    except Exception:
        pass
    return out


def _write_back(doc, placements):
    """{nesne adı: yerleşim verisi} sözlüğünü belgeye yazar."""
    for name, data in placements.items():
        o = _obj(doc, name)
        if o is None:
            continue
        try:
            o.Placement = _placement(data)
        except Exception:
            pass


def _smooth(t):
    """Yumuşak giriş/çıkış (smoothstep): anahtar karelerde hız sıfır."""
    return t * t * (3.0 - 2.0 * t)


# --------------------------------------------------------------------- izler
class Track(object):
    """Bir hareket izi. `start`: izin sahne zaman çizelgesindeki başlangıç karesi."""

    def __init__(self, kind, obj_name, start=0, enabled=True, data=None):
        self.kind = kind
        self.obj_name = obj_name
        self.start = int(start)
        self.enabled = bool(enabled)
        self.keys = {}                                    # keys izi: {kare: placement verisi}
        self.smooth = True
        self.n_sim = 0                                    # sim izi: üretilmiş kare sayısı (oturumluk)
        self.baked = None                                 # sim izi: {parça adı: kare başına yerleşim} (oturumluk)
        self.orig = {}                                    # sim izi: parçaların simülasyondan önceki yerleşimi
        self.asm_name = ""                                # sim izi: montaj nesnesinin adı
        self._prepared = False
        if data:
            self.keys = {int(k): v for k, v in (data.get("keys") or {}).items()}
            self.smooth = bool(data.get("smooth", True))

    # ---- kayıt
    def to_dict(self):
        d = {"type": self.kind, "obj": self.obj_name, "start": self.start, "enabled": self.enabled}
        if self.kind == KEYS:
            d["keys"] = {str(k): v for k, v in self.keys.items()}
            d["smooth"] = self.smooth
        return d

    @staticmethod
    def from_dict(d):
        return Track(d.get("type", KEYS), d.get("obj", ""), d.get("start", 0), d.get("enabled", True), d)

    # ---- bilgi
    def object(self, doc):
        return _obj(doc, self.obj_name)

    def label(self, doc):
        o = self.object(doc)
        return getattr(o, "Label", self.obj_name) if o is not None else self.obj_name

    def length(self, doc):
        """İzin kare sayısı (sim: simülasyonun kare sayısı, keys: ilk-son anahtar arası)."""
        if self.kind == SIM:
            return max(1, self.n_sim)
        if not self.keys:
            return 1
        return max(1, max(self.keys) - min(self.keys) + 1)

    def end(self, doc):
        if self.kind == SIM:
            return self.start + max(0, self.length(doc) - 1)
        return self.start + (max(self.keys) if self.keys else 0)

    # ---- hazırlık
    def prepare(self, doc, force=False):
        """sim izi: FreeCAD'de simülasyonu üretir (kare sayısını öğreniriz). keys izi: iş yok.
        Döner: hata metni ya da None."""
        if self.kind != SIM:
            self._prepared = True
            return None
        if self._prepared and not force:
            return None
        sim = self.object(doc)
        if sim is None:
            return "simülasyon nesnesi bulunamadı: %s" % self.obj_name
        asm = assembly_of(sim)
        if asm is None:
            return "simülasyonun montajı bulunamadı"
        parts = _asm_parts(asm)
        orig = {}
        for o in parts:                                   # çözücü dokunmadan önceki yerleşimler
            try:
                orig[o.Name] = _placement_list(o.Placement)
            except Exception:
                pass
        try:
            asm.generateSimulation(sim)
            self.n_sim = int(asm.numberOfFrames())
        except Exception as ex:
            _write_back(doc, orig)
            return str(ex)
        self.asm_name = asm.Name
        try:
            self._bake(doc, asm, parts, orig)
        except Exception as ex:
            _write_back(doc, orig)
            return str(ex)
        self._prepared = True
        return None

    def _bake(self, doc, asm, parts, orig):
        """Simülasyonun karelerini parça yerleşimi olarak saklar.

        Çözüm SİMÜLASYON nesnesinde değil MONTAJ nesnesinde durur: aynı montaj için ikinci bir
        simülasyon üretilince birincinin çözümü silinir, dolayısıyla iki sim izi canlı çözücüyle
        birlikte oynatılamaz. Kareler burada bir kez pişirilir, uygulamada yalnız yerleşim
        yazılır: aynı montajdan birden çok simülasyon yan yana durabilir, kare başına çözücü
        maliyeti (~3 ms) kalkar ve parçalar editör kapanırken özgün yerine dönebilir.
        """
        self.baked, self.orig = None, {}
        if not parts or self.n_sim <= 0:
            _write_back(doc, orig)
            return
        frames = []
        for f in range(self.n_sim):
            asm.updateForFrame(f)
            row = {}
            for o in parts:
                try:
                    row[o.Name] = _placement_list(o.Placement)
                except Exception:
                    pass
            frames.append(row)
        _write_back(doc, orig)                            # pişirme bitti: parçalar özgün yerine
        first = frames[0]
        moving = [n for n in first if any(fr.get(n) != first[n] for fr in frames[1:])]
        if not moving:
            return
        self.baked = {n: [fr.get(n, first[n]) for fr in frames] for n in moving}
        self.orig = {n: orig[n] for n in moving if n in orig}

    def driven_names(self):
        """İzin yerleşimini değiştirdiği nesnelerin adları (çatışma denetimi için)."""
        if self.kind == SIM:
            return list(self.baked or {})
        return [self.obj_name] if self.keys else []

    # ---- uygulama
    def apply(self, doc, frame):
        """İzi verilen sahne karesine uygular."""
        if not self.enabled:
            return
        if self.kind == SIM:
            if self.n_sim <= 0:
                return
            f = int(frame) - self.start
            f = 0 if f < 0 else (self.n_sim - 1 if f > self.n_sim - 1 else f)
            if self.baked:                                # pişmiş kareler: çözücüye dokunulmaz
                for name, seq in self.baked.items():
                    o = _obj(doc, name)
                    if o is None:
                        continue
                    try:
                        o.Placement = _placement(seq[f])
                    except Exception:
                        pass
                return
            asm = assembly_of(self.object(doc))            # pişmediyse (tek iz) eski yol
            if asm is None:
                return
            try:
                asm.updateForFrame(f)
            except Exception:
                pass
            return
        o = self.object(doc)
        if o is None or not self.keys:
            return
        pl = self.evaluate(frame)
        if pl is not None:
            try:
                o.Placement = pl
            except Exception:
                pass

    def evaluate(self, frame):
        """keys izi: verilen karedeki yerleşim (anahtar aralığının dışında uçtaki anahtar)."""
        if not self.keys:
            return None
        f = int(frame) - self.start
        ks = sorted(self.keys)
        if f <= ks[0]:
            return _placement(self.keys[ks[0]])
        if f >= ks[-1]:
            return _placement(self.keys[ks[-1]])
        lo = max(k for k in ks if k <= f)
        hi = min(k for k in ks if k >= f)
        if lo == hi:
            return _placement(self.keys[lo])
        t = float(f - lo) / float(hi - lo)
        if self.smooth:
            t = _smooth(t)
        FreeCAD = _fc()
        a, b = _placement(self.keys[lo]), _placement(self.keys[hi])
        # VİDALI ara değerleme (screw / ScLERP): iki yerleşim arasındaki katı cisim hareketi,
        # bir eksen etrafında dönme + o eksen boyunca ötelemedir (Chasles). Konumu doğrusal,
        # dönüşü ayrı ara değerlersek nesne orijin etrafında dönerken YAYI değil KİRİŞİ keser:
        # yarıçap ortada %30 düşer ve hareket tuhaf görünür. sclerp yayı korur; yerinde dönme
        # ve bir nokta etrafında yörünge, ikisi de doğal çıkar.
        try:
            return a.sclerp(b, t)
        except Exception:                                 # çok eski FreeCAD: eski yol
            pos = a.Base + (b.Base - a.Base) * t
            rot = FreeCAD.Rotation.slerp(a.Rotation, b.Rotation, t)
            return FreeCAD.Placement(pos, rot)

    # ---- anahtar kare
    def set_key(self, doc, frame):
        """Nesnenin ŞU ANKİ yerleşimini verilen kareye anahtar olarak yazar."""
        o = self.object(doc)
        if o is None:
            return False
        self.keys[int(frame) - self.start] = _placement_list(o.Placement)
        return True

    def del_key(self, frame):
        return self.keys.pop(int(frame) - self.start, None) is not None

    def key_frames(self):
        """Anahtarların SAHNE karesi cinsinden listesi."""
        return sorted(self.start + k for k in self.keys)


# --------------------------------------------------------------------- sahne
class Scene(object):
    """Bir belgenin zaman çizelgesi: kare aralığı, FPS ve hareket izleri."""

    def __init__(self, fps=30, start=0, end=120, tracks=None):
        self.fps = int(fps)
        self.start = int(start)
        self.end = int(end)
        self.tracks = list(tracks or [])
        self._saved = {}                                  # {nesne adı: özgün Placement} (oturumluk)

    # ---- kayıt / okuma
    @staticmethod
    def load(doc):
        raw = None
        try:
            raw = dict(doc.Meta).get(K_SCENE)
        except Exception:
            raw = None
        if not raw:
            return Scene()
        try:
            d = json.loads(raw)
        except Exception:
            return Scene()
        sc = Scene(d.get("fps", 30), d.get("start", 0), d.get("end", 120),
                   [Track.from_dict(t) for t in (d.get("tracks") or [])])
        return sc

    def save(self, doc):
        if doc is None:
            return False
        d = {"fps": self.fps, "start": self.start, "end": self.end,
             "tracks": [t.to_dict() for t in self.tracks]}
        text = json.dumps(d, ensure_ascii=False, sort_keys=True)
        try:
            m = dict(doc.Meta)
            if m.get(K_SCENE) == text:
                return False
            m[K_SCENE] = text
            doc.Meta = m
            return True
        except Exception:
            return False

    # ---- izler
    def frames(self):
        return max(1, self.end - self.start + 1)

    def find(self, kind, obj_name):
        for t in self.tracks:
            if t.kind == kind and t.obj_name == obj_name:
                return t
        return None

    def add_simulation(self, sim, doc=None):
        """Simulation nesnesini iz olarak ekler (zaten varsa onu yeniden üretir).

        Bir sahnede birden çok sim izi olabilir, aynı montajın değişik simülasyonları da.
        Döner: (iz, hata, uyarı).
        """
        others = [t for t in self.tracks if t.kind == SIM and t.obj_name != sim.Name]
        t = self.find(SIM, sim.Name)
        if t is None:
            t = Track(SIM, sim.Name, start=self.start)
            self.tracks.append(t)
        err = t.prepare(doc if doc is not None else sim.Document, force=True)
        warn = None
        if err is None and t.n_sim > 1:                   # sahne izi kapsayacak kadar uzasın
            self.end = max(self.end, t.start + t.n_sim - 1)
            fps = 0
            try:
                fps = int(sim.jFramesPerSecond)
            except Exception:
                fps = 0
            if fps:
                if not others:                            # ilk simülasyon sahnenin FPS'ini belirler
                    self.fps = fps
                elif fps != self.fps:                     # sonrakiler sahne FPS'ini değiştirmez
                    warn = ("'%s' %d FPS ile üretilmiş, sahne %d FPS'te kalıyor: bu iz %.2fx hızda oynar."
                            % (sim.Label, fps, self.fps, float(self.fps) / float(fps)))
        return t, err, warn

    def add_keys(self, obj):
        """Nesne için anahtar kare izi (zaten varsa onu döndürür)."""
        t = self.find(KEYS, obj.Name)
        if t is None:
            t = Track(KEYS, obj.Name, start=0)
            self.tracks.append(t)
        return t

    def remove(self, track):
        if track in self.tracks:
            self.tracks.remove(track)

    # ---- özgün durum
    def remember(self, doc):
        """İzlerin dokunacağı nesnelerin özgün yerleşimini saklar (editör açılırken).

        Sim izleri için bu, simülasyon üretilmeden önce pişirmede saklanan yerleşimdir:
        montaj parçaları da editör kapanınca yerine döner.
        """
        for t in self.tracks:
            if t.kind == SIM:
                for name, data in (t.orig or {}).items():
                    if name not in self._saved:
                        try:
                            self._saved[name] = _placement(data)
                        except Exception:
                            pass
                continue
            o = t.object(doc)
            if o is not None and t.obj_name not in self._saved:
                try:
                    self._saved[t.obj_name] = o.Placement.copy()
                except Exception:
                    pass

    def restore(self, doc):
        """Saklanan özgün yerleşimleri geri yazar (editör kapanırken)."""
        for name, pl in self._saved.items():
            o = _obj(doc, name)
            if o is not None:
                try:
                    o.Placement = pl
                except Exception:
                    pass
        self._saved = {}

    # ---- uygulama
    def prepare(self, doc):
        """Tüm izleri hazırlar (sim izleri FreeCAD'de üretilip pişirilir). Döner: hata listesi."""
        errs = []
        for t in self.tracks:
            if not t.enabled:
                continue
            err = t.prepare(doc)
            if err:
                errs.append("%s: %s" % (t.label(doc), err))
        self.remember(doc)                                # sim izleri pişince sürdükleri parçalar bilinir
        return errs

    def conflicts(self, doc):
        """Aynı nesneyi örtüşen karelerde süren iz çiftleri: (a, b, nesne adları).

        Çatışma hata değil: uygulama sırası listedeki sıradır, sonraki iz kazanır. Yalnız
        kullanıcı farkında olsun diye bildirilir (ör. aynı montajın iki simülasyonu).
        """
        out = []
        ts = [t for t in self.tracks if t.enabled]
        for i, a in enumerate(ts):
            for b in ts[i + 1:]:
                if a.start > b.end(doc) or b.start > a.end(doc):
                    continue                              # zaman aralıkları ayrık
                shared = sorted(set(a.driven_names()) & set(b.driven_names()))
                if shared:
                    out.append((a, b, shared))
        return out

    def apply(self, doc, frame):
        """Bütün etkin izleri bu kareye uygular. Önce sim (montajı çözer), sonra anahtar kareler
        (kullanıcının elle verdiği hareket simülasyonun üstüne yazsın)."""
        for t in self.tracks:
            if t.kind == SIM:
                t.apply(doc, frame)
        for t in self.tracks:
            if t.kind == KEYS:
                t.apply(doc, frame)

    def auto_end(self, doc):
        """İzlerin bittiği en son kare (sahne sonu önerisi)."""
        e = self.start
        for t in self.tracks:
            e = max(e, t.end(doc))
        return max(e, self.start + 1)
