# -*- coding: utf-8 -*-
"""YBT Sahne Editörü: zaman çizelgesi, hareket izleri, oynatma ve video alma.

LightWave'in Scene Editor'ünün sade bir karşılığı: solda öğe listesi, sağda aynı satırlarda
zaman çizelgesi (sim izleri dolu çubuk, anahtar kareler elmas), altta oynatma ve video düğmeleri.

Liste ve çizelge TEK bir ağaç gövdesidir (iki sütun): satırlar kendiliğinden hizalanır ve
birlikte kayar. 1. sütunu bir delegate çizer; fare olayları ağacın üstünde yakalanır.

Hareket modeli `anim.py`, render ve video yazımı `video.py` içindedir. Bu dosya yalnız arayüz.
"""
from . import anim
from .i18n import T

_ROW = 22                 # satır yüksekliği (px)
_NAMES_W = 250            # öğe sütununun genişliği (px)
_PARAM = "User parameter:BaseApp/Preferences/Mod/FCYBTRayTracer"


def _param(name, default=True):
    """Bu bilgisayara özgü editör anahtarı (belgeye yazılmaz)."""
    try:
        import FreeCAD
        return bool(FreeCAD.ParamGet(_PARAM).GetBool(name, default))
    except Exception:
        return default


def _set_param(name, value):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetBool(name, bool(value))
    except Exception:
        pass


def quick_render_on():
    """Hızlı Render (görünümde canlı render) şu an açık mı?"""
    try:
        import FreeCAD
        live = getattr(FreeCAD, "_ybt_quick_live", None)
        return live is not None and live.alive()
    except Exception:
        return False


def _dlg_parent():
    try:
        import FreeCADGui as Gui
        return Gui.getMainWindow()
    except Exception:
        return None


def _active_doc():
    import FreeCAD
    return FreeCAD.ActiveDocument


def _update_gui():
    try:
        import FreeCADGui as Gui
        Gui.updateGui()
    except Exception:
        pass


# --------------------------------------------------------------------- çizim
def _frame_x(frame, scene, x0, w):
    """Kare numarası -> çizelgedeki x (piksel)."""
    n = max(1, scene.frames() - 1)
    return x0 + (float(frame - scene.start) / n) * max(1, w - 1)


def _x_frame(x, scene, x0, w):
    """Çizelgedeki x -> kare numarası."""
    n = max(1, scene.frames() - 1)
    f = scene.start + int(round((float(x - x0) / max(1, w - 1)) * n))
    return max(scene.start, min(scene.end, f))


class _TrackDelegate(object):
    """QStyledItemDelegate; sınıf gövdesi Qt yüklendikten sonra kurulur (bkz. _make_delegate)."""


def _make_delegate(QtGui, QtCore, editor):
    from . import theme

    class Delegate(QtGui.QStyledItemDelegate):
        def paint(self, painter, option, index):
            if index.column() != 1:
                QtGui.QStyledItemDelegate.paint(self, painter, option, index)
                return
            track = index.data(QtCore.Qt.UserRole)
            r = option.rect
            sc = editor.scene
            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            painter.fillRect(r, QtGui.QColor(theme.FIELD))
            # ızgara: her 10 karede ince çizgi
            step = editor.grid_step()
            painter.setPen(QtGui.QPen(QtGui.QColor(theme.LINE), 1))
            f = sc.start
            while f <= sc.end:
                x = _frame_x(f, sc, r.x(), r.width())
                painter.drawLine(int(x), r.y(), int(x), r.bottom())
                f += step
            if track is not None:
                self._paint_track(painter, r, track, sc)
            # şu anki kare
            x = _frame_x(editor.frame, sc, r.x(), r.width())
            painter.setPen(QtGui.QPen(QtGui.QColor("#e8b14a"), 2))
            painter.drawLine(int(x), r.y(), int(x), r.bottom())
            painter.restore()

        def _paint_track(self, painter, r, track, sc):
            doc = editor.doc
            y = r.y() + 4
            h = r.height() - 8
            on = track.enabled
            if track.kind == anim.SIM:
                x1 = _frame_x(track.start, sc, r.x(), r.width())
                x2 = _frame_x(track.end(doc), sc, r.x(), r.width())
                col = QtGui.QColor("#5b7fa6") if on else QtGui.QColor("#4a4a50")
                painter.setPen(QtGui.QPen(QtGui.QColor(theme.BORDER), 1))
                painter.setBrush(col)
                painter.drawRoundedRect(QtCore.QRectF(x1, y, max(3.0, x2 - x1), h), 3, 3)
            else:
                ks = track.key_frames()
                if len(ks) > 1:
                    x1 = _frame_x(ks[0], sc, r.x(), r.width())
                    x2 = _frame_x(ks[-1], sc, r.x(), r.width())
                    painter.setPen(QtCore.Qt.NoPen)
                    painter.setBrush(QtGui.QColor("#4c6b52") if on else QtGui.QColor("#44444a"))
                    painter.drawRect(QtCore.QRectF(x1, y + h / 2.0 - 2, max(1.0, x2 - x1), 4))
                painter.setPen(QtGui.QPen(QtGui.QColor(theme.BORDER), 1))
                painter.setBrush(QtGui.QColor("#9fd3a8") if on else QtGui.QColor("#6a6a70"))
                cy = r.y() + r.height() / 2.0
                for k in ks:
                    x = _frame_x(k, sc, r.x(), r.width())
                    d = 4.5
                    painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(x, cy - d), QtCore.QPointF(x + d, cy),
                                                         QtCore.QPointF(x, cy + d), QtCore.QPointF(x - d, cy)]))

        def sizeHint(self, option, index):
            return QtCore.QSize(120, _ROW)

    return Delegate()


def _make_ruler(QtGui, QtCore, editor):
    from . import theme

    class Ruler(QtGui.QWidget):
        """Çizelgenin üstündeki kare cetveli; sürükleyince kare değişir."""

        def __init__(self):
            QtGui.QWidget.__init__(self)
            self.setMinimumHeight(20)
            self.setCursor(QtCore.Qt.SizeHorCursor)

        def _geom(self):
            tree = editor.tree
            x0 = tree.columnWidth(0) - tree.horizontalScrollBar().value() + tree.frameWidth()
            return x0, max(10, tree.viewport().width() - tree.columnWidth(0))

        def paintEvent(self, _ev):
            sc = editor.scene
            x0, w = self._geom()
            p = QtGui.QPainter(self)
            p.fillRect(self.rect(), QtGui.QColor(theme.PANEL))
            p.setPen(QtGui.QPen(QtGui.QColor(theme.TEXT_DIS), 1))
            fnt = p.font()
            fnt.setPointSize(max(7, fnt.pointSize() - 2))
            p.setFont(fnt)
            step = editor.grid_step()
            f = sc.start
            while f <= sc.end:
                x = _frame_x(f, sc, x0, w)
                p.drawLine(int(x), self.height() - 6, int(x), self.height() - 1)
                p.drawText(int(x) + 2, self.height() - 8, str(f))
                f += step
            x = _frame_x(editor.frame, sc, x0, w)
            p.setPen(QtGui.QPen(QtGui.QColor("#e8b14a"), 2))
            p.drawLine(int(x), 0, int(x), self.height())
            p.end()

        def mousePressEvent(self, ev):
            self.mouseMoveEvent(ev)

        def mouseMoveEvent(self, ev):
            x0, w = self._geom()
            try:
                px = ev.position().x()
            except Exception:
                px = ev.x()
            editor.goto(_x_frame(px, editor.scene, x0, w))

    return Ruler()


# --------------------------------------------------------------------- editör
class SceneEditor(object):
    """Sahne editörü penceresi (modeless, belge başına tek kopya)."""

    def __init__(self, doc):
        from PySide import QtGui, QtCore
        from . import theme
        self.QtGui, self.QtCore = QtGui, QtCore
        self.doc = doc
        self.scene = anim.Scene.load(doc)
        self.frame = self.scene.start
        self.playing = False
        self._drag = None
        self._applying = False                            # editörün kendi yazdığı yerleşim: Auto Key tetiklenmesin
        self.auto_key = _param("SceneEditorAutoKey", True)

        dlg = QtGui.QDialog(_dlg_parent())
        self.dlg = dlg
        dlg.setWindowFlags(QtCore.Qt.Window | QtCore.Qt.WindowCloseButtonHint |
                           QtCore.Qt.WindowMinMaxButtonsHint)
        dlg.setWindowTitle(T("YBT Sahne Editörü") + " — " + str(getattr(doc, "Label", "")))
        dlg.resize(900, 440)
        lay = QtGui.QVBoxLayout(dlg)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        # --- üst bar: pencere ve önizleme anahtarları (bu bilgisayara özgü)
        top = QtGui.QHBoxLayout()
        top.setSpacing(10)
        self.cb_top = QtGui.QCheckBox(T("Her zaman üstte"))
        self.cb_top.setToolTip(T("Pencere FreeCAD'in üstünde kalır; kareyi sürüklerken görünüm kapanmaz"))
        self.cb_top.setChecked(_param("SceneEditorOnTop", True))
        self.cb_top.toggled.connect(self.set_on_top)
        top.addWidget(self.cb_top)

        self.cb_auto = QtGui.QCheckBox(T("Otomatik anahtar"))
        self.cb_auto.setToolTip(T("Bir nesneyi taşıyınca / döndürünce o kareye anahtar kendiliğinden yazılır "
                                  "(LightWave'in Auto Key'i). Kapalıyken 'Anahtar kare' düğmesine basmazsan "
                                  "hareketin bir sonraki kare değişiminde silinir."))
        self.cb_auto.setChecked(self.auto_key)
        self.cb_auto.toggled.connect(self.set_auto_key)
        top.addWidget(self.cb_auto)

        self.cb_vpr = QtGui.QCheckBox(T("Görünümde render"))
        self.cb_vpr.setToolTip(T("3B görünümde canlı ışın izleme (Hızlı Render): kare değişince görüntü "
                                 "iri pikselden tam çözünürlüğe doğru yeniden çizilir"))
        self.cb_vpr.setChecked(quick_render_on())
        self.cb_vpr.toggled.connect(self.set_quick_render)
        top.addWidget(self.cb_vpr)
        top.addStretch(1)
        lay.addLayout(top)

        # --- cetvel + ağaç
        self.ruler = _make_ruler(QtGui, QtCore, self)
        lay.addWidget(self.ruler)

        self.tree = QtGui.QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels([T("Öğe"), T("Zaman çizelgesi")])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setColumnWidth(0, _NAMES_W)
        self.tree.header().setStretchLastSection(True)
        self.tree.setSelectionMode(QtGui.QAbstractItemView.SingleSelection)
        self.tree.setItemDelegate(_make_delegate(QtGui, QtCore, self))
        self.tree.viewport().installEventFilter(_make_filter(QtCore, self))
        self.tree.itemChanged.connect(self._item_changed)
        self.tree.itemSelectionChanged.connect(self._sync_selection)
        lay.addWidget(self.tree, 1)

        # --- oynatma satırı
        row = QtGui.QHBoxLayout()
        row.setSpacing(4)

        def btn(text, tip, slot, w=30):
            b = QtGui.QToolButton()
            b.setText(text)
            b.setToolTip(tip)
            b.setFixedWidth(w)
            b.clicked.connect(slot)
            row.addWidget(b)
            return b

        btn("|◀", T("Başa"), lambda: self.goto(self.scene.start))
        btn("◀", T("Bir kare geri"), lambda: self.goto(self.frame - 1))
        self.b_play = btn("▶", T("Oynat / durdur"), self.toggle_play)
        btn("▶|", T("Sona"), lambda: self.goto(self.scene.end))
        row.addSpacing(8)
        btn("◀◆", T("Önceki anahtar kare"), lambda: self.jump_key(-1), w=34)
        btn("◆▶", T("Sonraki anahtar kare"), lambda: self.jump_key(+1), w=34)

        row.addSpacing(10)
        row.addWidget(QtGui.QLabel(T("Kare")))
        self.sp_frame = QtGui.QSpinBox()
        self.sp_frame.setRange(-100000, 100000)
        self.sp_frame.setFixedWidth(70)
        self.sp_frame.valueChanged.connect(self.goto)
        row.addWidget(self.sp_frame)
        self.lbl_time = QtGui.QLabel("0.00 s")
        self.lbl_time.setMinimumWidth(60)
        row.addWidget(self.lbl_time)

        row.addSpacing(10)
        row.addWidget(QtGui.QLabel(T("Aralık")))
        self.sp_start = QtGui.QSpinBox()
        self.sp_start.setRange(0, 100000)
        self.sp_start.setFixedWidth(60)
        self.sp_start.setValue(self.scene.start)
        self.sp_start.valueChanged.connect(self._range_changed)
        row.addWidget(self.sp_start)
        self.sp_end = QtGui.QSpinBox()
        self.sp_end.setRange(1, 100000)
        self.sp_end.setFixedWidth(60)
        self.sp_end.setValue(self.scene.end)
        self.sp_end.valueChanged.connect(self._range_changed)
        row.addWidget(self.sp_end)

        row.addSpacing(10)
        row.addWidget(QtGui.QLabel(T("FPS")))
        self.sp_fps = QtGui.QSpinBox()
        self.sp_fps.setRange(1, 240)
        self.sp_fps.setFixedWidth(55)
        self.sp_fps.setValue(self.scene.fps)
        self.sp_fps.valueChanged.connect(self._fps_changed)
        row.addWidget(self.sp_fps)
        row.addStretch(1)
        lay.addLayout(row)

        # --- iz satırı
        row2 = QtGui.QHBoxLayout()
        row2.setSpacing(6)
        b_add = QtGui.QPushButton(T("Seçili nesneyi ekle"))
        b_add.setToolTip(T("3B görünümde ya da ağaçta seçili nesne için anahtar kare izi açar"))
        b_add.clicked.connect(self.add_selected)
        row2.addWidget(b_add)
        b_key = QtGui.QPushButton(T("Anahtar kare"))
        b_key.setToolTip(T("Seçili izin nesnesinin ŞU ANKİ yerleşimini bu kareye anahtar olarak yazar"))
        b_key.clicked.connect(self.set_key)
        row2.addWidget(b_key)
        b_dkey = QtGui.QPushButton(T("Anahtarı sil"))
        b_dkey.clicked.connect(self.del_key)
        row2.addWidget(b_dkey)
        b_del = QtGui.QPushButton(T("İzi kaldır"))
        b_del.clicked.connect(self.del_track)
        row2.addWidget(b_del)
        row2.addStretch(1)
        self.b_video = QtGui.QPushButton(T("Video Al..."))
        self.b_video.setMinimumWidth(110)
        self.b_video.clicked.connect(self.make_video)
        row2.addWidget(self.b_video)
        lay.addLayout(row2)

        self.lbl_status = QtGui.QLabel("")
        self.lbl_status.setWordWrap(True)
        lay.addWidget(self.lbl_status)

        self.timer = QtCore.QTimer(dlg)
        self.timer.timeout.connect(self._tick)

        self._watch = _PlacementWatch(self)               # Auto Key gözlemcisi
        try:
            import FreeCAD
            FreeCAD.addDocumentObserver(self._watch)
        except Exception:
            self._watch = None

        theme.apply(dlg)
        dlg.finished.connect(lambda *_a: self.close())

        errs = self.scene.prepare(doc)
        self.reload()
        self.goto(self.scene.start)
        if errs:
            self.status(T("Uyarı: ") + "; ".join(errs))
        self._apply_on_top(self.cb_top.isChecked())
        dlg.show()

    # ---- yardımcılar
    def _conflict_text(self):
        """Aynı parçayı süren, zamanda örtüşen izler için kısa uyarı (yoksa boş metin)."""
        try:
            cf = self.scene.conflicts(self.doc)
        except Exception:
            return ""
        if not cf:
            return ""
        a, b, shared = cf[0]
        return T("Uyarı: '%s' ve '%s' aynı parçaları sürüyor (%d parça); örtüşen karelerde listede alttaki kazanır.") % (
            a.label(self.doc), b.label(self.doc), len(shared))

    def grid_step(self):
        n = self.scene.frames()
        for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 500, 1000):
            if n / float(s) <= 24:
                return s
        return 1000

    def status(self, text):
        self.lbl_status.setText(text)

    # ---- pencere / önizleme anahtarları
    def _apply_on_top(self, on):
        """Pencere bayrağını değiştirir. Bayrak değişince Qt pencereyi gizler: yeniden göstermek şart."""
        QtCore = self.QtCore
        dlg = self.dlg
        flags = dlg.windowFlags()
        if on:
            flags |= QtCore.Qt.WindowStaysOnTopHint
        else:
            flags &= ~QtCore.Qt.WindowStaysOnTopHint
        visible = dlg.isVisible()
        geo = dlg.geometry()
        dlg.setWindowFlags(flags)
        dlg.setGeometry(geo)
        if visible:
            dlg.show()

    def set_on_top(self, on):
        _set_param("SceneEditorOnTop", on)
        self._apply_on_top(on)

    def jump_key(self, direction):
        """Önceki / sonraki anahtar kareye atlar. Listede bir anahtar kare izi seçiliyse yalnız
        onun anahtarları, değilse tüm izlerin anahtarları dikkate alınır."""
        t = self.current_track()
        if t is not None and t.kind == anim.KEYS:
            ks = t.key_frames()
        else:
            ks = sorted({k for tr in self.scene.tracks if tr.kind == anim.KEYS for k in tr.key_frames()})
        if not ks:
            self.status(T("Anahtar kare yok."))
            return
        if direction < 0:
            cand = [k for k in ks if k < self.frame]
            self.goto(cand[-1] if cand else ks[-1])       # başa gelince sona sar
        else:
            cand = [k for k in ks if k > self.frame]
            self.goto(cand[0] if cand else ks[0])

    def set_auto_key(self, on):
        self.auto_key = bool(on)
        _set_param("SceneEditorAutoKey", on)
        self.status(T("Otomatik anahtar açık: nesneyi oynatınca o kareye anahtar yazılır.") if on else "")

    def set_quick_render(self, on):
        """Görünümdeki canlı render'ı açar / kapatır (araç çubuğundaki Hızlı Render ile aynı şey).

        Hızlı Render'ın belge gözlemcisi Placement değişimini zaten yakalıyor: kareyi sürükleyince
        ya da oynatınca render kendiliğinden iptal edilip en iri kademeden yeniden başlar."""
        if bool(on) == quick_render_on():
            return
        from . import quickrender
        try:
            quickrender.run()
        except Exception as ex:
            self.status(T("Görünümde render açılamadı: ") + str(ex))
            return
        self.cb_vpr.blockSignals(True)
        self.cb_vpr.setChecked(quick_render_on())
        self.cb_vpr.blockSignals(False)
        if on:
            self.status(T("Görünümde render açık: kare değiştikçe görüntü yeniden çizilir "
                          "(oynatırken yalnız kaba kademe yetişir)."))
        else:
            self.status("")

    # ---- liste
    def reload(self):
        QtGui, QtCore = self.QtGui, self.QtCore
        self.tree.blockSignals(True)
        self.tree.clear()
        for t in self.scene.tracks:
            it = QtGui.QTreeWidgetItem(self.tree)
            kind = T("simülasyon") if t.kind == anim.SIM else T("anahtar kare")
            it.setText(0, "%s  (%s)" % (t.label(self.doc), kind))
            it.setFlags(it.flags() | QtCore.Qt.ItemIsUserCheckable)
            it.setCheckState(0, QtCore.Qt.Checked if t.enabled else QtCore.Qt.Unchecked)
            it.setData(0, QtCore.Qt.UserRole, t)
            it.setData(1, QtCore.Qt.UserRole, t)
            it.setSizeHint(0, QtCore.QSize(10, _ROW))
        self.tree.blockSignals(False)
        self.ruler.update()
        self.tree.viewport().update()

    def current_track(self):
        it = self.tree.currentItem()
        return it.data(0, self.QtCore.Qt.UserRole) if it is not None else None

    def _item_changed(self, it, col):
        t = it.data(0, self.QtCore.Qt.UserRole)
        if t is None or col != 0:
            return
        t.enabled = it.checkState(0) == self.QtCore.Qt.Checked
        if t.enabled:
            err = t.prepare(self.doc)
            if err:
                self.status(T("Uyarı: ") + err)
        self.apply_frame()
        self.tree.viewport().update()

    def _sync_selection(self):
        """İz seçilince FreeCAD'de de o nesne seçili olsun (taşıyıp anahtar koymak için)."""
        t = self.current_track()
        if t is None or t.kind != anim.KEYS:
            return
        o = t.object(self.doc)
        if o is None:
            return
        try:
            import FreeCADGui as Gui
            Gui.Selection.clearSelection()
            Gui.Selection.addSelection(o)
        except Exception:
            pass

    # ---- zaman
    def _range_changed(self, *_a):
        self.scene.start = int(self.sp_start.value())
        self.scene.end = max(self.scene.start + 1, int(self.sp_end.value()))
        if self.sp_end.value() != self.scene.end:
            self.sp_end.setValue(self.scene.end)
        self.goto(self.frame)
        self.ruler.update()
        self.tree.viewport().update()

    def _fps_changed(self, v):
        self.scene.fps = int(v)
        self._update_time()

    def _update_time(self):
        self.lbl_time.setText("%.2f s" % (float(self.frame - self.scene.start) / max(1, self.scene.fps)))

    def goto(self, frame):
        f = max(self.scene.start, min(self.scene.end, int(frame)))
        self.frame = f
        if self.sp_frame.value() != f:
            self.sp_frame.blockSignals(True)
            self.sp_frame.setValue(f)
            self.sp_frame.blockSignals(False)
        self._update_time()
        self.apply_frame()
        self.ruler.update()
        self.tree.viewport().update()

    def apply_frame(self):
        self._applying = True
        try:
            self.scene.apply(self.doc, self.frame)
        except Exception as ex:
            self.status(T("Kare uygulanamadı: ") + str(ex))
        finally:
            self._applying = False

    # ---- oynatma
    def toggle_play(self):
        self.playing = not self.playing
        self.b_play.setText("■" if self.playing else "▶")
        if self.playing:
            self.timer.start(max(10, int(1000.0 / max(1, self.scene.fps))))
        else:
            self.timer.stop()

    def _tick(self):
        f = self.frame + 1
        if f > self.scene.end:
            f = self.scene.start
        self.goto(f)
        _update_gui()

    # ---- izler
    def add_selected(self):
        import FreeCADGui as Gui
        sel = [o for o in Gui.Selection.getSelection() if hasattr(o, "Placement")]
        if not sel:
            self.status(T("Önce 3B görünümde ya da ağaçta bir nesne seçin."))
            return
        for o in sel:
            if anim.is_simulation(o):
                t, err, warn = self.scene.add_simulation(o, self.doc)
                if err:
                    self.status(T("Simülasyon eklenemedi: ") + err)
                elif warn:
                    self.status(T("Uyarı: ") + warn)
            else:
                t = self.scene.add_keys(o)
                t.set_key(self.doc, self.frame)           # ilk anahtar: şu anki yerleşim
        self.scene.remember(self.doc)
        self.save()
        self.reload()
        self.status(T("%d öğe eklendi. Nesneyi taşıyıp başka bir karede 'Anahtar kare'ye basın.") % len(sel))

    def add_simulation(self, sim):
        """Dışarıdan (sağ tuş menüsü) çağrılır."""
        t, err, warn = self.scene.add_simulation(sim, self.doc)
        self.scene.remember(self.doc)
        self.sp_end.blockSignals(True)
        self.sp_end.setValue(self.scene.end)
        self.sp_end.blockSignals(False)
        self.sp_fps.blockSignals(True)
        self.sp_fps.setValue(self.scene.fps)
        self.sp_fps.blockSignals(False)
        self.save()
        self.reload()
        self.goto(self.scene.start)
        if err:
            self.status(T("Simülasyon eklenemedi: ") + err)
        else:
            msg = T("'%s' eklendi: %d kare, %d FPS.") % (sim.Label, t.n_sim, self.scene.fps)
            extra = self._conflict_text()
            if warn:
                msg += "  " + T("Uyarı: ") + warn
            if extra:
                msg += "  " + extra
            self.status(msg)
        self.dlg.raise_()
        self.dlg.activateWindow()

    def set_key(self):
        t = self.current_track()
        if t is None or t.kind != anim.KEYS:
            self.status(T("Önce listeden bir anahtar kare izi seçin (ya da 'Seçili nesneyi ekle')."))
            return
        if t.set_key(self.doc, self.frame):
            self.save()
            self.tree.viewport().update()
            self.status(T("Anahtar kare %d: %s") % (self.frame, t.label(self.doc)))

    def del_key(self):
        t = self.current_track()
        if t is None or t.kind != anim.KEYS:
            return
        if t.del_key(self.frame):
            self.save()
            self.tree.viewport().update()
            self.status(T("Anahtar kare silindi: %d") % self.frame)

    def del_track(self):
        t = self.current_track()
        if t is None:
            return
        self.scene.remove(t)
        self.save()
        self.reload()

    def save(self):
        try:
            self.scene.save(self.doc)
        except Exception:
            pass

    # ---- video
    def make_video(self):
        from . import videoui
        videoui.open_dialog(self)

    # ---- kapanış
    def close(self):
        self.timer.stop()
        if getattr(self, "_watch", None) is not None:
            try:
                import FreeCAD
                FreeCAD.removeDocumentObserver(self._watch)
            except Exception:
                pass
            self._watch = None
        self.save()
        try:
            self.scene.restore(self.doc)                  # nesneler özgün yerine dönsün
            _update_gui()
        except Exception:
            pass
        import FreeCAD
        if getattr(FreeCAD, "_ybt_sceneeditor", None) is self:
            FreeCAD._ybt_sceneeditor = None


class _PlacementWatch(object):
    """Belge gözlemcisi: izlenen bir nesnenin yerleşimi DEĞİŞİNCE o kareye anahtar yazar.

    LightWave'in Auto Key'i. Olmadığında şöyle bir tuzak var: editör her kare değişiminde
    anahtarlardaki yerleşimi geri yazıyor, dolayısıyla nesneyi elle taşıyıp anahtar koymayı
    unutursan çizelgeye dokunduğun anda hareketin siliniyor.

    `editor._applying` bayrağı, editörün KENDİ yazdığı yerleşimin anahtar olarak geri
    kaydedilmesini önler (yoksa her oynatma anahtarları ezerdi).
    """

    def __init__(self, editor):
        self.ed = editor

    def slotChangedObject(self, obj, prop):
        ed = self.ed
        try:
            if prop != "Placement" or ed._applying or not ed.auto_key:
                return
            if obj.Document is not ed.doc:
                return
            t = ed.scene.find(anim.KEYS, obj.Name)
            if t is None or not t.enabled:
                return
            if t.set_key(ed.doc, ed.frame):
                ed.save()
                ed.tree.viewport().update()
                ed.status(T("Otomatik anahtar: kare %d, %s") % (ed.frame, t.label(ed.doc)))
        except Exception:
            pass


def _make_filter(QtCore, editor):
    class Filter(QtCore.QObject):
        """Ağacın 1. sütununda fare: sürükleyerek kare değiştir, anahtarı/izi kaydır."""

        def eventFilter(self, obj, ev):
            t = ev.type()
            if t not in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseMove,
                         QtCore.QEvent.MouseButtonRelease):
                return False
            tree = editor.tree
            try:
                pos = ev.position().toPoint()
            except Exception:
                pos = ev.pos()
            x0 = tree.columnWidth(0) - tree.horizontalScrollBar().value()
            if pos.x() < x0:
                return False
            w = max(10, tree.viewport().width() - x0)
            frame = _x_frame(pos.x(), editor.scene, x0, w)
            if t == QtCore.QEvent.MouseButtonPress:
                it = tree.itemAt(pos)
                track = it.data(1, QtCore.Qt.UserRole) if it is not None else None
                editor._drag = None
                if track is not None:
                    tree.setCurrentItem(it)
                    near = _near_key(track, frame, editor.scene, x0, w)
                    if near is not None:
                        editor._drag = ("key", track, near)
                        return True
                    if track.kind == anim.SIM and track.start <= frame <= track.end(editor.doc):
                        editor._drag = ("bar", track, frame - track.start)    # çubuğu tutulan noktadan kaydır
                        return True
                editor.goto(frame)
                editor._drag = ("scrub", None, 0)
                return True
            if t == QtCore.QEvent.MouseMove and editor._drag:
                mode, track, ref = editor._drag
                if mode == "scrub":
                    editor.goto(frame)
                elif mode == "bar":
                    ns = max(0, int(frame) - int(ref))
                    if ns != track.start:
                        track.start = ns
                        editor.scene.end = max(editor.scene.end, track.end(editor.doc))
                        editor.tree.viewport().update()
                        editor.ruler.update()
                elif mode == "key" and frame != ref:
                    local_old, local_new = ref - track.start, frame - track.start
                    if local_new not in track.keys:
                        track.keys[local_new] = track.keys.pop(local_old)
                        editor._drag = ("key", track, frame)
                        editor.tree.viewport().update()
                return True
            if t == QtCore.QEvent.MouseButtonRelease and editor._drag:
                if editor._drag[0] in ("key", "bar"):
                    if editor._drag[0] == "bar":
                        editor.sp_end.blockSignals(True)
                        editor.sp_end.setValue(editor.scene.end)
                        editor.sp_end.blockSignals(False)
                    editor.save()
                    editor.goto(editor.frame)
                    cf = editor._conflict_text()
                    if cf:
                        editor.status(cf)
                editor._drag = None
                return True
            return False

    f = Filter(editor.tree)
    editor._filter = f                                    # referans kalsın (Qt yok etmesin)
    return f


def _near_key(track, frame, scene, x0, w, px=6):
    """Fareye `px` pikselden yakın anahtar kare (yoksa None)."""
    if track.kind != anim.KEYS:
        return None
    mx = _frame_x(frame, scene, x0, w)
    best, bd = None, px + 1
    for k in track.key_frames():
        d = abs(_frame_x(k, scene, x0, w) - mx)
        if d < bd:
            best, bd = k, d
    return best


# --------------------------------------------------------------------- giriş noktaları
def open_editor(doc=None, sim=None):
    """Sahne editörünü açar (tek kopya). `sim` verilirse o simülasyonu iz olarak ekler."""
    import FreeCAD
    doc = doc or _active_doc()
    if doc is None:
        FreeCAD.Console.PrintError(T("YBT Sahne Editörü: açık belge yok.\n"))
        return None
    ed = getattr(FreeCAD, "_ybt_sceneeditor", None)
    if ed is not None and getattr(ed, "doc", None) is not doc:
        try:
            ed.dlg.close()
        except Exception:
            pass
        ed = None
    if ed is None:
        ed = SceneEditor(doc)
        FreeCAD._ybt_sceneeditor = ed
    else:
        ed.dlg.show()
        ed.dlg.raise_()
        ed.dlg.activateWindow()
    if sim is not None:
        ed.add_simulation(sim)
    return ed
