# -*- coding: utf-8 -*-
"""Sahne Editörü'nün "Video Al..." penceresi: çözünürlük, biçim, dosya yolu ve kare kare render.

Render ayarları Render panelindekilerin aynısıdır (kalite, AO, GI, ışıklar, malzemeler); burada
yalnız çözünürlük, kare aralığı ve çıktı biçimi sorulur. Kamera: sahnede etkin YBT kamerası varsa
o, yoksa 3B görünümün bakışı.
"""
import os

from . import video
from .i18n import T


def _camera(doc):
    """(kamera sözlüğü ya da None, en-boy oranı ya da None)."""
    from . import cameraobj as _cam
    co = _cam.active_camera(doc)
    if co is not None:
        try:
            return _cam.render_camera(co)
        except Exception:
            pass
    try:
        import FreeCADGui as Gui
        from .ui import read_camera
        gd = Gui.ActiveDocument
        if gd is not None and gd.ActiveView is not None:
            return read_camera(gd.ActiveView)
    except Exception:
        pass
    return None, None


def _default_dir(doc):
    from . import paths
    try:
        d = paths.out_dir(getattr(doc, "FileName", "") or "")
        if d:
            return d
    except Exception:
        pass
    return os.path.expanduser("~")


def open_dialog(editor):
    from PySide import QtGui
    from . import theme
    from . import settings as S

    from . import viewcapture

    doc, scene = editor.doc, editor.scene
    cam, cam_aspect = _camera(doc)
    cam_aspect = float(cam_aspect or 16.0 / 9.0)
    view = viewcapture.active_view(doc)
    view_aspect = viewcapture.view_aspect(view) if view is not None else cam_aspect
    aspect = [view_aspect if view is not None else cam_aspect]      # seçili motora göre değişir

    dlg = QtGui.QDialog(editor.dlg)
    dlg.setWindowTitle(T("Video Al"))
    lay = QtGui.QVBoxLayout(dlg)
    lay.setContentsMargins(12, 12, 12, 12)
    lay.setSpacing(8)
    form = QtGui.QFormLayout()
    form.setSpacing(6)

    cb_engine = QtGui.QComboBox()
    cb_engine.addItem(T("Görünüm - hızlı (GLSL önizleme)"), "view")
    cb_engine.addItem(T("Işın izleyici - tam kalite"), "ray")
    cb_engine.addItem(T("Blender Cycles - GPU"), "cycles")
    cb_engine.setCurrentIndex(0 if (view is not None and viewcapture.materials_on()) else 1)
    form.addRow(T("Motor"), cb_engine)

    sp_w = QtGui.QSpinBox()
    sp_w.setRange(16, 8192)
    sp_h = QtGui.QSpinBox()
    sp_h.setRange(16, 8192)

    lock = QtGui.QCheckBox(T("en-boy oranını koru"))
    lock.setChecked(True)

    def w_changed(v):
        if lock.isChecked():
            sp_h.blockSignals(True)
            sp_h.setValue(max(16, int(round(v / aspect[0]))))
            sp_h.blockSignals(False)

    def h_changed(v):
        if lock.isChecked():
            sp_w.blockSignals(True)
            sp_w.setValue(max(16, int(round(v * aspect[0]))))
            sp_w.blockSignals(False)

    sp_w.valueChanged.connect(w_changed)
    sp_h.valueChanged.connect(h_changed)
    wrow = QtGui.QHBoxLayout()
    wrow.addWidget(sp_w)
    wrow.addWidget(QtGui.QLabel("x"))
    wrow.addWidget(sp_h)
    wrow.addStretch(1)
    form.addRow(T("Çözünürlük"), wrow)
    form.addRow("", lock)

    cb_fmt = QtGui.QComboBox()
    names = {"mp4": T("MP4 video (H.264)"), "webm": T("WebM video (VP9)"),
             "gif": T("Animasyonlu GIF"), "png": T("PNG kare dizisi")}
    avail = video.available_formats()
    for f in avail:
        cb_fmt.addItem(names.get(f, f), f)
    form.addRow(T("Biçim"), cb_fmt)

    lbl_range = QtGui.QLabel(T("%d - %d  (%d kare, %d FPS, %.1f sn)")
                             % (scene.start, scene.end, scene.frames(), scene.fps,
                                scene.frames() / float(max(1, scene.fps))))
    form.addRow(T("Aralık"), lbl_range)

    ed_path = QtGui.QLineEdit()
    base = (os.path.splitext(os.path.basename(getattr(doc, "FileName", "") or ""))[0]
            or str(getattr(doc, "Label", "sahne")))
    ed_path.setText(os.path.join(_default_dir(doc), base + "_animasyon." + (avail[0] if avail else "png")))
    b_browse = QtGui.QToolButton()
    b_browse.setText("...")
    prow = QtGui.QHBoxLayout()
    prow.addWidget(ed_path, 1)
    prow.addWidget(b_browse)
    form.addRow(T("Dosya"), prow)

    cb_shaded = QtGui.QCheckBox(T("kenar çizgisiz (Shaded)"))
    cb_shaded.setToolTip(T("Kayıt boyunca çizim kipi Shaded olur: nesnelerin siyah kenar çizgileri "
                           "kareye girmez. Yalnız görünüm motorunda geçerli."))
    cb_shaded.setChecked(True)
    form.addRow("", cb_shaded)

    sp_samples = QtGui.QSpinBox()
    sp_samples.setRange(1, 4096)
    sp_samples.setValue(_cycles_samples())
    sp_samples.setToolTip(T("Cycles piksel başına örnek sayısı. Gürültü giderme açık: 32-64 çoğu sahneye yeter, "
                            "çok camlı sahnelerde 128."))
    lbl_samples = QtGui.QLabel(T("Örnek sayısı"))
    form.addRow(lbl_samples, sp_samples)

    cb_resume = QtGui.QCheckBox(T("yazılmış kareleri atla (kaldığı yerden devam)"))
    form.addRow("", cb_resume)
    lay.addLayout(form)

    note = QtGui.QLabel("")
    note.setWordWrap(True)
    lay.addWidget(note)

    def engine():
        return cb_engine.itemData(cb_engine.currentIndex())

    def engine_changed():
        """Motor değişince kadraj oranı ve önerilen çözünürlük değişir."""
        if engine() == "view":
            aspect[0] = view_aspect
            w0, h0 = viewcapture.view_size(view) if view is not None else (1280, 720)
        else:
            aspect[0] = cam_aspect
            w0 = int(getattr(S, "WIDTH", 480))
            h0 = max(16, int(round(w0 / aspect[0])))
        sp_w.blockSignals(True); sp_h.blockSignals(True)
        sp_w.setValue(w0); sp_h.setValue(h0)
        sp_w.blockSignals(False); sp_h.blockSignals(False)
        lock.setText(T("en-boy oranını koru (%.3f)") % aspect[0])
        cb_shaded.setEnabled(engine() == "view")
        sp_samples.setVisible(engine() == "cycles")
        lbl_samples.setVisible(engine() == "cycles")
        cb_resume.setEnabled(not (engine() == "view" and fmt() != "png"))
        fmt_changed()

    def fmt():
        return cb_fmt.itemData(cb_fmt.currentIndex())

    def fmt_changed():
        p = ed_path.text()
        ed_path.setText(os.path.splitext(p)[0] + ("" if fmt() == "png" else "." + fmt()))
        lines = []
        if engine() == "view":
            if not viewcapture.materials_on():
                lines.append(T("Uyarı: \"Görünümde Malzemeler\" kapalı; kayıt düz FreeCAD görünümü olur."))
            else:
                vw, vh = viewcapture.view_size(view) if view is not None else (0, 0)
                lines.append(T("Kare 3B görünümün ekrandaki hâlinden alınır: malzeme, doku, ışık parlaması, gölge, "
                               "yansıma, kırılma ve AO olduğu gibi gelir (GI ve sanal zemin yok). Kare başına ~10 ms."))
                lines.append(T("Çözünürlük görünümün boyutundan gelir (şu an %dx%d); daha büyüğünü isterseniz kare "
                               "ölçeklenir. Net büyük kare için FreeCAD penceresini büyütün. Kayıt boyunca pencere "
                               "ekranda görünür kalmalı.") % (vw, vh))
        elif engine() == "cycles":
            lines.append(T("Kareler Blender Cycles ile ekran kartında hesaplanır: gerçek yol izleme (cam, yansıma, "
                           "dolaylı ışık), malzemeler ve ışıklar Cycles köprüsünden. Sahne bir kez aktarılır, Blender tek "
                           "seferde açılır; kare başına birkaç saniye (mekanizma, 640x400, 32 örnek: ~2 sn)."))
        else:
            lines.append(T("Her kare ışın izleyiciyle hesaplanır: Render panelindeki tam kalite "
                           "(GI, sanal zemin, kenar yumuşatma). Kare başına birkaç saniye."))
        if fmt() == "png":
            lines.append(T("Kareler bir klasöre PNG olarak yazılır (kare_00000.png ...)."))
        if fmt() in ("mp4", "webm") and (sp_w.value() % 2 or sp_h.value() % 2):
            lines.append(T("Not: video kodekleri çift sayıda piksel ister; boyut 1 piksel kısaltılacak."))
        note.setText("  ".join(lines))

    cb_fmt.currentIndexChanged.connect(lambda *_a: (fmt_changed(),
                                                    cb_resume.setEnabled(not (engine() == "view" and fmt() != "png"))))
    cb_engine.currentIndexChanged.connect(lambda *_a: engine_changed())
    sp_w.valueChanged.connect(lambda *_a: fmt_changed())
    sp_h.valueChanged.connect(lambda *_a: fmt_changed())
    engine_changed()

    def browse():
        if fmt() == "png":
            d = QtGui.QFileDialog.getExistingDirectory(dlg, T("Kare klasörü"), os.path.dirname(ed_path.text()))
            if d:
                ed_path.setText(d)
            return
        f, _flt = QtGui.QFileDialog.getSaveFileName(dlg, T("Video dosyası"), ed_path.text(),
                                                    "*." + fmt())
        if f:
            ed_path.setText(f)

    b_browse.clicked.connect(browse)

    box = QtGui.QDialogButtonBox()
    b_ok = box.addButton(T("Render Et"), QtGui.QDialogButtonBox.AcceptRole)
    box.addButton(QtGui.QDialogButtonBox.Cancel)
    box.rejected.connect(dlg.reject)
    lay.addWidget(box)

    def run():
        out_path = ed_path.text().strip()
        if not out_path:
            return
        f = fmt()
        w, h = int(sp_w.value()), int(sp_h.value())
        if f in ("mp4", "webm", "gif") and engine() == "view":
            w, h = video._even(w), video._even(h)
        elif f in ("mp4", "webm"):
            w, h = video._even(w), video._even(h)
        if f == "png":
            folder = out_path
        else:
            folder = os.path.join(os.path.dirname(out_path) or ".",
                                  "." + os.path.splitext(os.path.basename(out_path))[0] + "_kareler")
        if engine() == "cycles":
            _set_cycles_samples(int(sp_samples.value()))
        dlg.accept()
        _run_render(editor, folder, out_path, f, w, h, cam, bool(cb_resume.isChecked()),
                    engine=engine(), view=view, shaded=bool(cb_shaded.isChecked()),
                    samples=int(sp_samples.value()))

    b_ok.clicked.connect(run)
    theme.apply(dlg)
    dlg.exec_()


def _cycles_samples():
    try:
        import FreeCAD
        from .commands import _PARAM
        return int(FreeCAD.ParamGet(_PARAM).GetInt("CyclesVideoSamples", 64))
    except Exception:
        return 64


def _set_cycles_samples(n):
    try:
        import FreeCAD
        from .commands import _PARAM
        FreeCAD.ParamGet(_PARAM).SetInt("CyclesVideoSamples", int(n))
    except Exception:
        pass


def _run_render(editor, folder, out_path, fmt, w, h, cam, resume, engine="ray", view=None, shaded=True, samples=64):
    """Kare döngüsünü ilerleme penceresiyle çalıştırır, sonra video dosyasını yazar."""
    import time
    from PySide import QtGui, QtCore
    import FreeCAD

    doc, scene = editor.doc, editor.scene
    n = scene.frames()
    prog = QtGui.QProgressDialog(T("Kareler render ediliyor..."), T("İptal"), 0, n, editor.dlg)
    prog.setWindowModality(QtCore.Qt.WindowModal)
    prog.setMinimumDuration(0)
    prog.setValue(0)
    prog.show()
    QtGui.QApplication.processEvents()

    t_start = time.time()
    state = {"done": 0}

    def on_progress(i, total, frame_no, secs):
        state["done"] = i
        el = time.time() - t_start
        left = (el / max(1, i)) * (total - i)
        prog.setLabelText(T("Kare %d / %d  (%.1f sn/kare, kalan ~%s)")
                          % (i, total, secs, _hhmm(left)))
        prog.setValue(i)
        QtGui.QApplication.processEvents()

    def on_busy(i, total, frame_no, secs):
        """Kare hesaplanırken: arayüz donmasın (masaüstü 'yanıt vermiyor' demesin), iptal kare ortasında da işlesin."""
        if state.get("busy_i") != i:
            state["busy_i"] = i
            state["busy_t"] = 0.0
        if secs - state.get("busy_t", 0.0) >= 1.0 or secs < 0.2:
            state["busy_t"] = secs
            prog.setLabelText(T("Kare %d / %d hesaplanıyor... %d sn") % (i, total, int(secs)))
        QtGui.QApplication.processEvents()
        return not prog.wasCanceled()

    errs = scene.prepare(doc)
    if errs:
        editor.status(T("Uyarı: ") + "; ".join(errs))
    try:
        if engine == "view" and fmt != "png":
            # Akış: kareler diske yazılmadan doğrudan videoya kodlanır (kare başına ~10 kat hızlı).
            from . import viewcapture
            viewcapture.look_through_camera(doc)          # kadraj etkin YBT kamerasıyla aynı olsun
            done, cancelled, err = video.record_view_stream(doc, scene, out_path, w, h, scene.fps,
                                                            view=view, shaded=shaded, progress=on_progress,
                                                            cancel=prog.wasCanceled)
            prog.close()
            editor.goto(editor.frame)
            if err:
                QtGui.QMessageBox.critical(editor.dlg, T("Video Al"), T("Video yazılamadı: ") + err)
                return
            if cancelled:
                editor.status(T("İptal edildi (%d kare yazıldı: %s)") % (done, out_path))
                return
            el = time.time() - t_start
            editor.status(T("Bitti: %s  (%d kare, %s)") % (out_path, done, _hhmm(el)))
            FreeCAD.Console.PrintMessage(T("YBT Sahne Editörü: animasyon yazıldı: %s (%d kare, %.1f sn)\n")
                                         % (out_path, done, el))
            return
        if engine == "view":
            from . import viewcapture
            viewcapture.look_through_camera(doc)
            files, cancelled = video.render_frames_view(doc, scene, folder, w, h, view=view,
                                                        shaded=shaded, progress=on_progress,
                                                        cancel=prog.wasCanceled, skip_existing=resume)
        elif engine == "cycles":
            from . import commands, cycles_bridge, lightobj
            from . import settings as S
            exe = commands._blender_exe()
            if exe is None:
                prog.close()
                return
            commands._load_panel_settings(doc)
            lightobj.apply_to_settings(doc)
            lights = list(S._OBJ_LIGHTS) if getattr(S, "_OBJ_LIGHTS", None) else None

            def on_busy_txt(txt):
                prog.setLabelText(txt)
                QtGui.QApplication.processEvents()
                return not prog.wasCanceled()
            files, cancelled = cycles_bridge.render_animation(doc, scene, folder, w, h, cam, samples=samples,
                                                              device="GPU", progress=on_progress, busy=on_busy_txt,
                                                              skip_existing=resume, blender=exe, lights=lights)
            scene.restore(doc)                                # hareket çıkarılırken uygulanan kareler
            scene.remember(doc)
        else:
            files, cancelled = video.render_frames(doc, scene, folder, w, h, camera=cam,
                                                   progress=on_progress, cancel=prog.wasCanceled,
                                                   skip_existing=resume, busy=on_busy)
    except Exception as ex:
        prog.close()
        import traceback
        FreeCAD.Console.PrintError("YBT Sahne Editörü:\n" + traceback.format_exc())
        QtGui.QMessageBox.critical(editor.dlg, T("Video Al"), T("Render hatası: ") + str(ex))
        editor.goto(editor.frame)
        return

    if cancelled:
        prog.close()
        editor.status(T("İptal edildi (%d kare yazıldı: %s)") % (len(files), folder))
        editor.goto(editor.frame)
        return

    if fmt != "png":
        prog.setLabelText(T("Video yazılıyor..."))
        prog.setRange(0, 0)
        QtGui.QApplication.processEvents()
        err = video.write(out_path, files, scene.fps, (w, h))
        prog.close()
        if err:
            QtGui.QMessageBox.critical(editor.dlg, T("Video Al"), T("Video yazılamadı: ") + err
                                       + "\n\n" + T("Kareler burada kaldı: ") + folder)
            editor.goto(editor.frame)
            return
        try:                                              # geçici kare klasörünü temizle
            for f in files:
                os.remove(f)
            os.rmdir(folder)
        except Exception:
            pass
    else:
        prog.close()

    el = time.time() - t_start
    editor.status(T("Bitti: %s  (%d kare, %s)") % (out_path, len(files), _hhmm(el)))
    FreeCAD.Console.PrintMessage(T("YBT Sahne Editörü: animasyon yazıldı: %s (%d kare, %.1f sn)\n")
                                 % (out_path, len(files), el))
    editor.goto(editor.frame)


def _hhmm(secs):
    secs = int(max(0, secs))
    if secs < 60:
        return "%d sn" % secs
    if secs < 3600:
        return "%d dk %d sn" % (secs // 60, secs % 60)
    return "%d sa %d dk" % (secs // 3600, (secs % 3600) // 60)
