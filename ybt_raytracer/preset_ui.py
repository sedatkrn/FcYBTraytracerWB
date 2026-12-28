# -*- coding: utf-8 -*-
"""Görselli malzeme listesi: kütüphanedeki malzemeler küçük resimleriyle (matpreview). Malzemeler penceresinden ya da araç
çubuğundan (open_panel) açılır.

Resmi 3B görünümde bir gövdenin üzerine sürükle = ona ata, çift tıkla = seçili nesnelere ata; Malzemeler penceresinden
açıldıysa tıkla = düzenleyiciye yükle. Resmi olmayan (kullanıcı) malzemeler arka planda çizilir."""
import threading

from . import materials as M
from . import matpreview as P
from . import theme as _theme
from .i18n import T

ICON = 96


_PARAM = "User parameter:BaseApp/Preferences/Mod/FCYBTRayTracer"


def _on_top(v=None):
    """Liste her zaman üstte dursun mu (varsayılan açık); v verilirse kaydeder."""
    try:
        import FreeCAD
        pr = FreeCAD.ParamGet(_PARAM)
        if v is not None:
            pr.SetBool("PresetListOnTop", bool(v))
        return bool(pr.GetBool("PresetListOnTop", True))
    except Exception:
        return True


def open_presets(parent, doc, on_load, on_assign, floor=lambda: "", hint_text=None):
    """Pencereyi kurar ve gösterir. on_load(ad) / on_assign(ad): tıklama / çift tıklama. floor(): sanal zeminin malzeme adı.
    doc: belge ya da belgeyi veren fonksiyon (etkin belgeyi izleyen pencere). Döner: pencere; `refresh_items()` kütüphane değişince listeyi yeniler."""
    from PySide import QtCore, QtGui

    get_doc = doc if callable(doc) else (lambda: doc)

    class List(QtGui.QListWidget):
        def startDrag(self, _acts):
            it = self.currentItem()
            if it is not None:
                from . import matdrop
                matdrop.drag(self, it.data(QtCore.Qt.UserRole), it.icon().pixmap(ICON, ICON), dropped)

    def dropped(obj, name):
        """Bir gövdenin üzerine bırakıldı: ata; önizleme kapalıysa aç (yoksa sonuç görünmezdi)."""
        import FreeCAD
        from . import commands, matdrop, viewmat
        matdrop.assign(obj.Document, [obj], name)
        if not viewmat.is_on():
            commands.toggle_view_materials(True)
        if cb.currentData() == "=":
            refresh_items()                                     # "Bu dosyada kullanılanlar" açık: yeni malzeme görünsün
        FreeCAD.Console.PrintMessage("YBT: %s -> %s\n" % (T(name) if name in M.BUILTIN else name, obj.Label))

    dlg = QtGui.QDialog(parent)
    flags = QtCore.Qt.Window | QtCore.Qt.WindowCloseButtonHint | QtCore.Qt.WindowMinimizeButtonHint
    dlg.setWindowFlags(flags | QtCore.Qt.WindowStaysOnTopHint if _on_top() else flags)
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose, True)
    dlg.setWindowTitle(T("Görselli malzeme listesi"))
    lay = QtGui.QVBoxLayout(dlg)
    lay.setContentsMargins(6, 6, 6, 6)
    row = QtGui.QHBoxLayout()
    cb = QtGui.QComboBox()
    cb.addItem(T("Tümü"), "*")
    for cat, _names in M.CATEGORIES:
        cb.addItem(T(cat), cat)
    cb.addItem(T("Benim malzemelerim"), "+")
    cb.addItem(T("Bu dosyada kullanılanlar"), "=")
    ed = QtGui.QLineEdit()
    ed.setPlaceholderText(T("Ara..."))
    ed.setClearButtonEnabled(True)
    row.addWidget(cb, 1)
    row.addWidget(ed, 1)
    ck_top = QtGui.QCheckBox(T("Her zaman üstte"))
    ck_top.setChecked(_on_top())
    row.addWidget(ck_top)
    lay.addLayout(row)

    def set_top(on):
        _on_top(on)
        g = dlg.geometry()
        dlg.setWindowFlags(flags | QtCore.Qt.WindowStaysOnTopHint if on else flags)      # bayrak değişince pencere gizlenir
        dlg.setGeometry(g)
        dlg.show()
    ck_top.toggled.connect(set_top)
    lst = List()
    lst.setViewMode(QtGui.QListView.IconMode)
    lst.setMovement(QtGui.QListView.Static)
    lst.setDragEnabled(True)                                    # setMovement(Static) sürüklemeyi kapatır: sonra açılır
    lst.setDragDropMode(QtGui.QAbstractItemView.DragOnly)
    lst.setResizeMode(QtGui.QListView.Adjust)
    lst.setIconSize(QtCore.QSize(ICON, ICON))
    lst.setGridSize(QtCore.QSize(ICON + 18, ICON + 40))
    lst.setWordWrap(True)
    lst.setTextElideMode(QtCore.Qt.ElideNone)                  # uzun ad iki satıra sığar, "..." ile kesilmesin
    lst.setUniformItemSizes(True)
    lay.addWidget(lst, 1)
    hint = QtGui.QLabel(hint_text or T("Tıkla: düzenleyiciye yükle  ·  Çift tıkla: seçili nesnelere ata  ·  Gövdeye sürükle: ata"))
    hint.setWordWrap(True)
    hint.setStyleSheet("color: #85858a;")
    lay.addWidget(hint)

    blank = QtGui.QPixmap(ICON, ICON)
    blank.fill(QtGui.QColor(_theme.FIELD))
    st = {"alive": True, "jobs": [], "done": [], "thread": None, "lock": threading.Lock()}
    icons = {}                                                  # özet -> QIcon

    def worker():
        while st["alive"]:
            with st["lock"]:
                if not st["jobs"]:
                    st["thread"] = None
                    return
                k, mat = st["jobs"].pop(0)
            try:
                path = P.make(mat)
            except Exception as ex:
                print("YBT malzeme resmi: %s: %s" % (type(ex).__name__, ex))
                path = None
            st["done"].append((k, path))

    def icon_for(mat):
        """(özet, ikon): resim yoksa boş kutu, çizimi sıraya alınır."""
        k = P.key_of(mat)
        if k not in icons:
            p = P.find(mat)
            pm = QtGui.QPixmap(p) if p else QtGui.QPixmap()
            if pm.isNull():
                icons[k] = QtGui.QIcon(blank)
                with st["lock"]:
                    st["jobs"].append((k, mat))
                    if st["thread"] is None:
                        st["thread"] = threading.Thread(target=worker, daemon=True)
                        st["thread"].start()
            else:
                icons[k] = QtGui.QIcon(pm.scaled(ICON, ICON, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
        return k, icons[k]

    def poll():
        while st["done"]:
            k, path = st["done"].pop(0)
            pm = QtGui.QPixmap(path) if path else QtGui.QPixmap()
            if pm.isNull():
                continue
            icons[k] = QtGui.QIcon(pm.scaled(ICON, ICON, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
            for i in range(lst.count()):
                it = lst.item(i)
                if it.data(QtCore.Qt.UserRole + 1) == k:
                    it.setIcon(icons[k])

    def refresh_items(*_a):
        cur = lst.currentItem().data(QtCore.Qt.UserRole) if lst.currentItem() is not None else None
        doc_ = get_doc()
        lib, user = M.library(doc_), M.load_user()
        flt, sel = ed.text().strip().lower(), cb.currentData()
        shown = lambda n: T(n) if n in M.BUILTIN else n
        if sel == "*":
            names = list(lib)
        elif sel == "+":
            names = [n for n in lib if n in user or n not in M.BUILTIN]
        elif sel == "=":
            used = {M.assigned(o) for o in (doc_.Objects if doc_ is not None else [])} | {floor()}
            names = [n for n in lib if n in used]
        else:
            names = [n for n in dict(M.CATEGORIES).get(sel, []) if n in lib]
        lst.clear()
        for n in sorted(names, key=lambda n: M.sort_key(shown(n))):
            if flt and flt not in shown(n).lower():
                continue
            k, ic = icon_for(lib[n])
            it = QtGui.QListWidgetItem(ic, shown(n))
            it.setData(QtCore.Qt.UserRole, n)
            it.setData(QtCore.Qt.UserRole + 1, k)
            it.setToolTip(shown(n))
            it.setTextAlignment(QtCore.Qt.AlignHCenter | QtCore.Qt.AlignTop)
            it.setSizeHint(QtCore.QSize(ICON + 16, ICON + 38))
            lst.addItem(it)
            if n == cur:
                lst.setCurrentItem(it)

    cb.currentIndexChanged.connect(refresh_items)
    ed.textChanged.connect(refresh_items)
    lst.itemClicked.connect(lambda it: on_load(it.data(QtCore.Qt.UserRole)))
    lst.itemDoubleClicked.connect(lambda it: on_assign(it.data(QtCore.Qt.UserRole)))
    tm = QtCore.QTimer(dlg)
    tm.timeout.connect(poll)
    tm.start(200)
    dlg.finished.connect(lambda *_a: st.__setitem__("alive", False))
    dlg.destroyed.connect(lambda *_a: st.__setitem__("alive", False))
    dlg.refresh_items = refresh_items
    dlg._ybt = dict(cat=cb, search=ed, list=lst, state=st)
    _theme.apply(dlg)
    _theme.fix_combos(dlg)
    refresh_items()
    dlg.resize(4 * (ICON + 18) + 40, 620)
    dlg.show()
    return dlg


def open_panel():
    """Araç çubuğundaki "Malzeme Listesi": FreeCAD'in üstünde duran, etkin belgeyi izleyen bağımsız liste."""
    import FreeCAD
    import FreeCADGui as Gui
    from PySide import QtCore
    old = getattr(FreeCAD, "_ybt_preset_dlg", None)
    try:
        if old is not None and old.isVisible():
            old.setWindowState(old.windowState() & ~QtCore.Qt.WindowMinimized)
            old.raise_()
            old.activateWindow()
            return old
    except Exception:                                           # silinmiş Qt nesnesi
        pass

    def assign_selected(name):
        from . import commands, matdrop, viewmat
        doc = FreeCAD.ActiveDocument
        if doc is None:
            return
        tab, objs = matdrop.targets(doc), []
        for s in Gui.Selection.getSelectionEx(doc.Name, 0):
            for sub in (s.SubElementNames or [""]):
                o = matdrop._resolve(doc, {"ParentObject": s.Object, "SubName": sub, "Object": s.ObjectName}, tab)
                if o is not None and o not in objs:
                    objs.append(o)
        if not objs:
            Gui.getMainWindow().statusBar().showMessage(T("Önce bir gövde seçin ya da malzemeyi gövdenin üzerine sürükleyin."), 5000)
            return
        matdrop.assign(doc, objs, name)
        if not viewmat.is_on():
            commands.toggle_view_materials(True)

    def floor():
        from . import docstore
        return str(docstore.get_setting(FreeCAD.ActiveDocument, "FLOOR_MATERIAL", "") or "")

    dlg = open_presets(Gui.getMainWindow(), lambda: FreeCAD.ActiveDocument, lambda _n: None, assign_selected, floor,
                       T("Gövdenin üzerine sürükle: ata  ·  Çift tıkla: seçili gövdelere ata"))
    tm = QtCore.QTimer(dlg)
    tm.setSingleShot(True)
    tm.timeout.connect(dlg.refresh_items)

    class Obs(object):
        def slotActivateDocument(self, _d):
            tm.start(200)

        def slotDeletedDocument(self, _d):
            tm.start(200)
    ob = Obs()
    FreeCAD.addDocumentObserver(ob)

    def bye(*_a):
        try:
            FreeCAD.removeDocumentObserver(ob)
        except Exception:
            pass
    dlg.finished.connect(bye)
    FreeCAD._ybt_preset_dlg = dlg
    return dlg
