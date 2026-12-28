# -*- coding: utf-8 -*-
"""Hakkında penceresi (render panelinin sağ üst köşesindeki "i" düğmesi): sürüm, bağlantılar, bu bilgisayardaki
hızlandırıcılar ve hata bildirimi için kopyalanabilir sistem bilgisi. Ağa bağlanmaz; bağlantılar tarayıcıda açılır."""
import os
import platform

from . import __version__
from .i18n import T

REPO = "https://github.com/sedatkrn/FcYBTraytracerWB"


def _safe(fn, default="?"):
    try:
        return str(fn())
    except Exception as e:
        return "%s (%s)" % (default, e)


def _freecad():
    import FreeCAD
    v = FreeCAD.Version()
    return ".".join(str(x) for x in v[:3])


def _os():
    try:
        return platform.freedesktop_os_release().get("PRETTY_NAME", "Linux")
    except Exception:
        return "%s %s" % (platform.system(), platform.release())


def _blender():
    import FreeCAD
    from . import cycles_bridge
    p = cycles_bridge.find_blender(FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Mod/FCYBTRayTracer").GetString("BlenderPath", ""))
    return T("bulundu") if p else T("bulunamadı")


def _numba():
    from . import nbtrace
    s = nbtrace.status()
    return s if s.startswith("numba") else T("yok (render numpy ile, daha yavaş)")


def _opencl():
    from . import clgpu
    return T("yok") if clgpu._device() is None else clgpu.status().split(" (")[0]


def info():
    """[(etiket, değer)]: penceredeki tablo ve kopyalanan metin."""
    import numpy
    from . import materials
    return [("FreeCAD", _safe(_freecad)), (T("İşletim sistemi"), _safe(_os)), ("Python / numpy", "%s / %s" % (platform.python_version(), numpy.__version__)),
            (T("İşlemci çekirdeği"), str(os.cpu_count())), ("Numba", _safe(_numba)), ("OpenCL", _safe(_opencl)), ("Blender (Cycles)", _safe(_blender)),
            (T("Hazır malzeme"), str(len(materials.BUILTIN)))]


def as_text(rows=None):
    return "\n".join(["FC YBT Raytracer v%s" % __version__] + ["%s: %s" % r for r in (rows or info())])


def open_dialog(parent=None):
    from PySide import QtCore, QtGui
    from . import theme
    dlg = QtGui.QDialog(parent)
    dlg.setWindowTitle(T("FC YBT Raytracer hakkında"))
    v = QtGui.QVBoxLayout(dlg)
    v.setContentsMargins(18, 16, 18, 14)
    v.setSpacing(10)
    top = QtGui.QHBoxLayout()
    top.setSpacing(14)
    ic = QtGui.QLabel()
    pm = QtGui.QPixmap(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png"))
    ic.setPixmap(pm.scaled(72, 72, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
    top.addWidget(ic, 0, QtCore.Qt.AlignTop)
    head = QtGui.QLabel("<span style='font-size:17px; font-weight:bold'>FC YBT Raytracer</span><br>%s %s<br><br>%s"
                        % (T("Sürüm"), __version__, T("FreeCAD için ışın izleyici, malzeme düzenleyici ve gerçek zamanlı görünüm.")))
    head.setWordWrap(True)
    top.addWidget(head, 1)
    v.addLayout(top)

    rows = info()
    g = QtGui.QGridLayout()
    g.setHorizontalSpacing(16)
    g.setVerticalSpacing(3)
    for i, (a, b) in enumerate(rows):
        la, lb = QtGui.QLabel(a), QtGui.QLabel(b)
        la.setStyleSheet("color: #9a9ca2;")
        lb.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        g.addWidget(la, i, 0)
        g.addWidget(lb, i, 1)
    g.setColumnStretch(1, 1)
    v.addLayout(g)

    a_ = "<a style='color:#7db4f0' href='%s'>%s</a>"
    links = QtGui.QLabel("  ·  ".join(a_ % (REPO + u, T(t)) for u, t in (
        ("", "GitHub sayfası"), ("/releases", "Sürümler"), ("/issues", "Hata bildir"))))
    links.setOpenExternalLinks(True)
    v.addWidget(links)
    cr = QtGui.QLabel("%s: Sedat Kuran (sedatkrn)  ·  %s<br>%s" % (
        T("Geliştiren"), T("MIT lisansı"),
        T("Mimari dokular CC BY 4.0. Godot logosu © Godot Engine contributors (CC BY 4.0), Blender logosu © Blender Foundation.")))
    cr.setWordWrap(True)
    cr.setStyleSheet("color: #9a9ca2;")
    v.addWidget(cr)

    bb = QtGui.QHBoxLayout()
    b_copy = QtGui.QPushButton(T("Bilgileri kopyala"))
    b_copy.setToolTip(T("Hata bildirirken yapıştırmak için sürüm ve sistem bilgisini panoya alır"))
    b_ok = QtGui.QPushButton(T("Kapat"))
    b_ok.setDefault(True)

    def copy():
        QtGui.QApplication.clipboard().setText(as_text(rows))
        b_copy.setText(T("Kopyalandı"))
    b_copy.clicked.connect(copy)
    b_ok.clicked.connect(dlg.accept)
    bb.addWidget(b_copy)
    bb.addStretch(1)
    bb.addWidget(b_ok)
    v.addLayout(bb)
    theme.apply(dlg)
    dlg.setMinimumWidth(430)
    dlg.setAttribute(QtCore.Qt.WA_DeleteOnClose)
    dlg.setModal(True)
    dlg.show()
    return dlg
