# -*- coding: utf-8 -*-
"""Malzeme resmini 3B görünümde bir gövdenin üzerine sürükleyip bırakarak atama (preset_ui kullanır).

Olay süzgeci yalnız sürükleme SÜRERKEN görünümün bulunduğu PENCEREYE takılır (görünüm bileşenine değil: FreeCAD görünümün
üstünde saydam panel katmanları tutabiliyor, bırakma onlara takılıyordu), bitince kaldırılır: FreeCAD'in kendi fare ve bırakma
davranışına başka zaman dokunulmaz. İmlecin altındaki nesne render'ın gördüğü nesneye çevrilir (Body'nin içindeki işlem
değil Body'nin kendisi, montajda Link'in kendisi), malzeme ona atanır."""
from . import materials as M
from .i18n import T

MIME = "application/x-ybt-material"


def targets(doc):
    """Render'ın çizdiği nesnelerin adları: {nesne adı ya da hedef adı: nesne}."""
    from .freecad_scene import _gather
    out = {}
    for o, tgt, _s, _n in _gather(doc, lambda *_a: None, light=True):
        out[o.Name] = o
        if tgt is not None:
            out.setdefault(tgt.Name, o)
    return out


def _resolve(doc, info, tab):
    """getObjectInfo sonucu -> render nesnesi (en içteki eşleşen); yoksa None."""
    chain = []
    par = info.get("ParentObject")
    if par is not None:
        try:
            chain = list(par.getSubObjectList(info.get("SubName") or ""))
        except Exception:
            chain = [par]
    o = doc.getObject(info.get("Object", "") or "")
    if o is not None:
        chain.append(o)
    for x in reversed(chain):
        if x.Name in tab:
            return tab[x.Name]
    seen, todo = set(), list(chain[-1:])                       # işlem -> onu içeren Body / kapsayıcı
    while todo:
        x = todo.pop()
        for p in getattr(x, "InList", []) or []:
            if p.Name in seen:
                continue
            seen.add(p.Name)
            if p.Name in tab and (x in (getattr(p, "Group", None) or []) or getattr(p, "Tip", None) is x):
                return tab[p.Name]
            todo.append(p)
        if len(seen) > 200:
            break
    return None


def pick(view, doc, x, y, h, dpr, tab):
    """Görünümün (x, y) noktasındaki nesne (Qt koordinatı, y aşağı). Işık simgesi gibi render'a girmeyenler atlanır."""
    p = (int(x * dpr), int((h - 1 - y) * dpr))
    infos = []
    try:
        infos = view.getObjectsInfo(p) or []
    except Exception:
        pass
    if not infos:
        i = view.getObjectInfo(p)
        infos = [i] if i else []
    for i in infos:
        o = _resolve(doc, i, tab)
        if o is not None:
            return o
    return None


def assign(doc, objs, name):
    """Geri alınabilir atama; tanım belgeye gömülür, açık Malzemeler penceresi ve görünüm yenilenir."""
    import FreeCAD
    doc.openTransaction(T("Malzeme ata"))
    try:
        for o in objs:
            M.assign(o, name)
        doc.commitTransaction()
    except Exception:
        doc.abortTransaction()
        raise
    from . import docstore
    docstore.save_materials(doc)
    try:
        d = getattr(FreeCAD, "_ybt_surface_dlg", None)
        if d is not None and d.isVisible():
            d._ybt_api["refresh"]()
    except Exception:
        pass


def _tip(QtCore, QtGui, w):
    """İmlecin yanındaki ad etiketi. QToolTip KULLANILMAZ: ayrı bir pencere olduğu için imlecin altına girince sürüklemeyi
    üstüne alıyor, bırakma gövdeye hiç ulaşmıyordu. Bu etiket görünümün içinde ve fareye saydamdır."""
    lb = QtGui.QLabel(w)
    lb.setAttribute(QtCore.Qt.WA_TransparentForMouseEvents, True)
    lb.setStyleSheet("QLabel { background: #2b2b2d; color: #e6e6e6; border: 1px solid #5b7fa6; padding: 3px 7px; }")
    return lb


def make_filter(QtCore, QtGui, doc, view, w, on_drop):
    """Pencereye gelen sürükleme olaylarından 3B görünümün (w) üzerinde olanları karşılayan süzgeç."""
    from . import viewmat
    tab = targets(doc)
    st = {"hover": None, "tip": None}

    def unhover():
        if st["hover"] is not None:
            st["hover"] = None
            try:
                viewmat.clear_override()
            except Exception:
                pass

    def hide_tip():
        lb, st["tip"] = st["tip"], None
        if lb is not None:
            try:
                lb.hide()
                lb.deleteLater()
            except Exception:
                pass

    def finish():
        hide_tip()
        unhover()

    def hover(w, pos, name):
        o = pick(view, doc, pos.x(), pos.y(), w.height(), w.devicePixelRatioF(), tab)
        nm = o.Name if o is not None else None
        if nm != st["hover"]:
            unhover()
            st["hover"] = nm
            if nm is not None and viewmat.is_on() and nm in viewmat._st["items"]:      # bırakmadan önce canlı göster
                viewmat.update_material([nm], M.get(name, doc=doc))
        if st["tip"] is None:
            st["tip"] = _tip(QtCore, QtGui, w)
        lb = st["tip"]
        lb.setText(o.Label if o is not None else T("Bir gövdenin üzerine bırakın"))
        lb.adjustSize()
        lb.move(max(0, min(pos.x() + 18, w.width() - lb.width())), max(0, pos.y() - lb.height() - 12))
        lb.show()
        return o

    class Filter(QtCore.QObject):
        def eventFilter(self, _win, e):
            t = e.type()
            if t not in (QtCore.QEvent.DragEnter, QtCore.QEvent.DragMove, QtCore.QEvent.DragLeave, QtCore.QEvent.Drop):
                return False
            try:
                if t == QtCore.QEvent.DragLeave:
                    finish()
                    return True
                if not e.mimeData().hasFormat(MIME):
                    return False
                name = bytes(e.mimeData().data(MIME)).decode("utf-8")
                pos = e.position().toPoint() if hasattr(e, "position") else e.pos()
                pos = w.mapFrom(w.window(), pos)
                e.setDropAction(QtCore.Qt.CopyAction)
                if t == QtCore.QEvent.DragEnter:
                    e.accept()
                    return True
                if not w.rect().contains(pos):                  # ağaç, araç çubuğu ... : bırakılamaz
                    finish()
                    e.ignore()
                    return True
                o = hover(w, pos, name)
                e.accept()
                if t == QtCore.QEvent.Drop:
                    finish()
                    if o is not None:                           # atama sürükleme döngüsü bitince yapılır
                        QtCore.QTimer.singleShot(0, lambda: on_drop(o, name))
                return True
            except Exception as ex:
                import FreeCAD
                FreeCAD.Console.PrintWarning("YBT malzeme bırakma: %s\n" % ex)
                return True
    flt = Filter()
    flt.finish = finish
    return flt


def drag(source, name, pixmap, on_drop):
    """Sürüklemeyi başlatır (bitene dek döner). on_drop(nesne, malzeme adı)."""
    import FreeCAD
    import FreeCADGui as Gui
    from PySide import QtCore, QtGui
    from . import viewmat
    doc, gd = FreeCAD.ActiveDocument, Gui.ActiveDocument
    if doc is None or gd is None:
        return
    vs = gd.mdiViewsOfType("Gui::View3DInventor")
    view = gd.ActiveView if any(v is gd.ActiveView or v == gd.ActiveView for v in vs) else (vs[0] if vs else None)
    w = viewmat.view_widget(view)
    if view is None or w is None:
        return
    win = w.window().windowHandle()
    if win is None:
        return
    flt = make_filter(QtCore, QtGui, doc, view, w, on_drop)
    win.installEventFilter(flt)
    try:
        dr = QtGui.QDrag(source)
        md = QtCore.QMimeData()
        md.setData(MIME, QtCore.QByteArray(name.encode("utf-8")))
        dr.setMimeData(md)
        dr.setPixmap(pixmap.scaled(56, 56, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
        dr.setHotSpot(QtCore.QPoint(-6, -6))                    # imlecin ucu gövdeyi göstersin, resim onu örtmesin
        dr.exec(QtCore.Qt.CopyAction)
    finally:
        flt.finish()
        try:
            win.removeEventFilter(flt)
        except Exception:                                       # görünüm bu arada kapandı
            pass
