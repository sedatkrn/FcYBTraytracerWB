# -*- coding: utf-8 -*-
"""3B görünümün kaydı: animasyonun HIZLI motoru.

"Görünümde Malzemeler" açıkken FreeCAD'in 3B görünümü zaten malzemeleri, dokuları, gölgeyi,
yansımayı, kırılmayı ve AO'yu GLSL ile çiziyor. Bir kareyi oradan almak, aynı kareyi ışın
izleyiciyle hesaplamaktan onlarca kat hızlı:

    1520x952 görünüm kaydı   ~0,42 sn        640x400 ışın izleyici   ~2,1 sn

Kare EKRANDAKİ GL tamponundan alınır (3B görünümün Qt bileşeni `grab()` edilir), ekran dışı
`saveImage` ile DEĞİL: ekran dışı çizimde çok geçişli işler (gölge haritaları, yansıma sondası,
düzlemsel yansıma, AO, cam) çalışmıyor, kare dokuları alıyor ama ışık parlamaları, gölgeler ve
cam kayboluyor. Ekran yakalaması bunların hepsini olduğu gibi verir ve daha hızlıdır
(1343x1279'da 10 ms; aynı kare saveImage ile 673 ms ve eksik).

Bunun bedeli: çözünürlük GÖRÜNÜMÜN boyutudur. Daha büyük kare için FreeCAD penceresini
büyütmek gerekir; istenen boyut görünümden büyükse kare ölçeklenir (bulanıklaşır).
Pencere ekranda görünür olmalıdır (küçültülmüş pencereden kare alınamaz).

Kayıttan önce navigasyon küpü ile eksen işareti geçici olarak kapatılır, sonra geri açılır:
video karelerinde arayüz süsü istemiyoruz.

Sınırlar (ışın izleyiciye göre): gölge ve yansıma görünümün kendi çözünürlük / kalite
anahtarlarıyla (Görünüm Ayarları), AO ekran uzayında, GI yok, sanal zemin yok.
"""
import time

_VIEW_PARAM = "User parameter:BaseApp/Preferences/View"


def _gui():
    import FreeCADGui
    return FreeCADGui


def active_view(doc=None):
    """Belgenin 3B görünümü (yoksa etkin görünüm)."""
    Gui = _gui()
    try:
        gd = Gui.getDocument(doc.Name) if doc is not None else Gui.ActiveDocument
        if gd is not None and getattr(gd, "ActiveView", None) is not None:
            return gd.ActiveView
    except Exception:
        pass
    try:
        return Gui.ActiveDocument.ActiveView
    except Exception:
        return None


def view_size(view):
    """Görünümün piksel boyutu (genişlik, yükseklik)."""
    try:
        w, h = view.getSize()
        return int(w), int(h)
    except Exception:
        return 1280, 720


def view_aspect(view):
    w, h = view_size(view)
    return float(w) / float(max(1, h))


def materials_on():
    """"Görünümde Malzemeler" önizlemesi açık mı? (kapalıysa kayıt düz FreeCAD görünümü olur)"""
    try:
        from . import viewmat
        return bool(viewmat.is_on())
    except Exception:
        return False


def hide_overlays(view):
    """Navigasyon küpünü ve eksen işaretini kapatır. Döner: geri açan çağrılabilir."""
    import FreeCAD
    p = FreeCAD.ParamGet(_VIEW_PARAM)
    old_cube = p.GetBool("ShowNaviCube", True)
    try:
        old_cross = bool(view.isCornerCrossVisible())
    except Exception:
        old_cross = False
    try:
        p.SetBool("ShowNaviCube", False)
        view.setCornerCrossVisible(False)
    except Exception:
        pass

    def restore():
        try:
            p.SetBool("ShowNaviCube", old_cube)
            view.setCornerCrossVisible(old_cross)
        except Exception:
            pass

    return restore


def shaded_mode(view, on=True):
    """Kayıt boyunca çizim kipini "Shaded" yapar (nesnelerin siyah kenar çizgileri kareye girmesin).

    Döner: geri alan çağrılabilir. FreeCAD'de o anki kipi OKUYAN bir API yok (`setOverrideMode`
    var, getter yok), bu yüzden geri dönüş varsayılan olan "As Is"edir: görünümü elle başka bir
    çizim kipine almışsanız kayıttan sonra "As Is" kalır.
    """
    if not on or view is None:
        return lambda: None
    try:
        vw = view.getViewer()
        vw.setOverrideMode("Shaded")
    except Exception:
        return lambda: None

    def restore():
        try:
            from . import viewmat
            vw.setOverrideMode("Shaded" if viewmat.is_on() else "As Is")    # önizleme açıksa Shaded kalsın
        except Exception:
            pass

    return restore


def clear_highlight(doc=None):
    """Seçim ve ÖN SEÇİM vurgusunu kaldırır. Döner: eski seçimi geri koyan çağrılabilir.

    Fare kayıt sırasında bir yüzeyin üstündeyse FreeCAD o yüzeyi ön seçim rengine (açık mavi)
    boyar ve bu renk kareye de girer; seçili nesneler de yeşil çıkar. Video karelerinde ikisi de
    istenmez.
    """
    Gui = _gui()
    saved = []
    try:
        for s in Gui.Selection.getSelectionEx("", 0):
            saved.append((s.DocumentName, s.ObjectName, list(s.SubElementNames)))
    except Exception:
        saved = []
    try:
        Gui.Selection.rmvPreselect()
    except Exception:
        pass
    try:
        Gui.Selection.clearSelection()
    except Exception:
        pass

    def restore():
        try:
            for dname, oname, subs in saved:
                if subs:
                    for sub in subs:
                        Gui.Selection.addSelection(dname, oname, sub)
                else:
                    Gui.Selection.addSelection(dname, oname)
        except Exception:
            pass

    return restore


def hide_helpers(doc):
    """Yardımcı simgeleri kayıt boyunca gizler. Döner: geri açan çağrılabilir.

    Kareye girmemesi gerekenler: Assembly'nin eklem simgeleri (kırmızı kilit, dönel eklem okları),
    YBT ışık ve kamera simgeleri. Işık nesnesini gizlemek AYDINLATMAYI DEĞİŞTİRMEZ: görünümün
    gölgelendiricisi ışık değerlerini nesnenin görünürlüğünden bağımsız okur (ölçüldü: ortalama
    parlaklık 121,1 -> 121,0, fark yalnız simgenin kendisi).
    """
    if doc is None:
        return lambda: None
    targets = []
    try:
        from . import lightobj, cameraobj
    except Exception:
        lightobj = cameraobj = None
    for o in doc.Objects:
        try:
            tid = str(getattr(o, "TypeId", ""))
            hit = tid in ("Assembly::JointGroup", "Assembly::SimulationGroup", "Assembly::SnapshotGroup")
            if not hit and lightobj is not None:
                hit = lightobj._is_light(o) or cameraobj.is_camera(o)
            if not hit and tid == "App::FeaturePython":
                # eklem nesneleri JointGroup'un içinde durur
                hit = any(str(getattr(p, "TypeId", "")) == "Assembly::JointGroup" for p in o.InList)
            if hit and o.ViewObject is not None and o.ViewObject.Visibility:
                targets.append(o)
        except Exception:
            continue
    saved = []
    for o in targets:
        try:
            saved.append((o, o.ViewObject.Visibility))
            o.ViewObject.Visibility = False
        except Exception:
            pass

    def restore():
        for o, vis in saved:
            try:
                o.ViewObject.Visibility = vis
            except Exception:
                pass

    return restore


def look_through_camera(doc):
    """Sahnede etkin YBT kamerası varsa görünümü onun bakışına getirir (kadraj render'la aynı olsun)."""
    try:
        from . import cameraobj
        co = cameraobj.active_camera(doc)
        if co is not None:
            cameraobj.look_through(co)
            for _ in range(3):
                _gui().updateGui()
            return co
    except Exception:
        pass
    return None


def screen_widget(doc=None):
    """3B görünümün ekrandaki Qt bileşeni (QGraphicsView'in viewport'u). Yoksa None."""
    try:
        import FreeCADGui as Gui
        from PySide6.QtWidgets import QMdiArea, QGraphicsView
    except Exception:
        return None
    try:
        mdi = Gui.getMainWindow().findChild(QMdiArea)
        subs = [s for s in mdi.subWindowList() if s.widget() is not None]
        name = None
        if doc is not None:
            name = str(getattr(doc, "Label", "") or getattr(doc, "Name", ""))
        pick = None
        if name:
            for s in subs:
                if name in (s.windowTitle() or ""):
                    pick = s
                    break
        if pick is None:                                  # belge eşleşmedi: en büyük 3B görünüm
            cands = [s for s in subs if s.widget().findChild(QGraphicsView) is not None]
            if not cands:
                return None
            pick = max(cands, key=lambda s: s.width() * s.height())
        gv = pick.widget().findChild(QGraphicsView)
        return gv.viewport() if gv is not None else None
    except Exception:
        return None


def activate_window(doc):
    """Belgenin 3B görünümünü öne getirir. Döner: pencere öne alındı mı.

    Ekrandan yakalama, görünümün GERÇEKTEN çizilen pencere olmasını ister: belge arkadaki bir
    sekmedeyse o pencere küçük ve bayat kalır, kareler bozuk çıkar.
    """
    try:
        import FreeCADGui as Gui
        from PySide6.QtWidgets import QMdiArea, QGraphicsView
    except Exception:
        return False
    try:
        mdi = Gui.getMainWindow().findChild(QMdiArea)
        name = str(getattr(doc, "Label", "") or getattr(doc, "Name", ""))
        for sub in mdi.subWindowList():
            if sub.widget() is None or sub.widget().findChild(QGraphicsView) is None:
                continue
            if name and name in (sub.windowTitle() or ""):
                prev = mdi.activeSubWindow()
                was_max = any(x.isMaximized() for x in mdi.subWindowList())
                if prev is not sub:
                    mdi.setActiveSubWindow(sub)
                # Başka bir belge ekranı kaplıyorsa öne almak yetmez: pencere küçük kalır ve
                # yakalama o küçük, çizilmeyen pencereden gelir.
                if was_max and not sub.isMaximized():
                    sub.showMaximized()
                Gui.updateGui()
                return True
    except Exception:
        pass
    return False


def capture(view, path, width=None, height=None, doc=None, widget=None):
    """Ekrandaki 3B görünümü yakalayıp PNG olarak yazar. Döner: geçen süre (sn).

    İstenen boyut görünümden farklıysa kare ölçeklenir (küçültme nettir, büyütme bulanıklaşır).
    """
    from PySide6.QtCore import Qt
    w = widget if widget is not None else screen_widget(doc)
    if w is None:
        raise RuntimeError("3B görünümün bileşeni bulunamadı")
    t0 = time.time()
    img = w.grab().toImage()
    if width and height and (img.width() != int(width) or img.height() != int(height)):
        img = img.scaled(int(width), int(height), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    img.save(str(path))
    return time.time() - t0
