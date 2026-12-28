# -*- coding: utf-8 -*-
"""3B görünümde malzeme önizlemesi (gerçek zamanlı): malzemesi atanmış nesneler FreeCAD görünümünde YBT malzemesiyle, render ile
aynı hesapla çizilir. Gölgelendirici viewmat_glsl.py'de malzemeden üretilir (tüm kanallar, prosedürel desenler, bump, stokastik
döşeme, ortam ışığı / yansıması, vernik, cam); bu modül sahneyi tarar ve Coin düğümlerini yönetir.

  * Her nesnenin ViewObject.RootNode'unun başına bir SoGroup eklenir: doku birimleri (SoTextureUnit + SoTexture2) ve GLSL
    SoShaderProgram. Malzeme değişince yalnız kaynak metni değişir, Coin yeniden derler.
  * Dünya koordinatı gölgelendiricide kameranın ters görüş matrisiyle hesaplanır (model kökünün başındaki SoCallback her çizimde
    günceller); Link / Assembly kopyaları da kendi yerlerinde dokulanır.
  * Kenar ve nokta çizgilerine düz renk çizen küçük bir program eklenir (yüz gölgelendiricisi çizgileri boyamasın).
  * Belgeye HİÇBİR ŞEY yazılmaz; önizleme kapanınca tüm düğümler kaldırılır. Eklenen ve dokunulan düğümler ref'lenir:
    nesne / belge silinse de kaldırma güvenlidir.

FreeCAD'in ekran dışı görüntü kaydı (Save picture) gölgelendiriciyi çalıştırmaz: önizleme açıkken resim kaydetmeden önce kapatın.
"""

from . import materials as M

_NAME = "YBT_VIEWMAT"
_SHARED_NAME = "YBT_ViewShared"
_PLAIN_NAME = "YBT_VIEWMAT_PLAIN"
_CB_NAME = "YBT_VIEWMAT_CB"
_FL_NAME = "YBT_VIEWMAT_FLARE"
MAX_LAYERS = 4
MAX_SHADOW_LIGHTS = 8          # gerçek zamanlı gölge veren en çok ışık (Seçenekler > Genel)
DEFAULT_SHADOW_LIGHTS = 3
_PARAM = "User parameter:BaseApp/Preferences/Mod/FCYBTRayTracer"


def shadow_lights():
    """Görünümde gölge veren ışık sayısı (0 = gölge kapalı). Makineye özgü kullanıcı parametresi."""
    try:
        import FreeCAD
        v = int(FreeCAD.ParamGet(_PARAM).GetInt("ViewShadowLights", DEFAULT_SHADOW_LIGHTS))
    except Exception:
        v = DEFAULT_SHADOW_LIGHTS
    return max(0, min(MAX_SHADOW_LIGHTS, v))


def set_shadow_lights(n):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetInt("ViewShadowLights", max(0, min(MAX_SHADOW_LIGHTS, int(n))))
    except Exception:
        pass
    if _st.get("on"):
        _schedule(50)


def probe_enabled():
    """Nesne / zemin yansıması (yansıma sondası) açık mı. Makineye özgü kullanıcı parametresi, varsayılan açık."""
    try:
        import FreeCAD
        return bool(FreeCAD.ParamGet(_PARAM).GetBool("ViewProbe", True))
    except Exception:
        return True


def set_probe_enabled(on):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetBool("ViewProbe", bool(on))
    except Exception:
        pass
    if _st.get("on"):
        _schedule(50)


DEFAULT_FX_SCALE = 0.5


def fx_scale():
    """Düzlemsel yansımanın ve AO'nun çözünürlüğü, görünümün oranı olarak (0.5 = yarım). Makineye özgü parametre."""
    try:
        import FreeCAD
        v = float(FreeCAD.ParamGet(_PARAM).GetFloat("ViewFxScale", DEFAULT_FX_SCALE))
    except Exception:
        v = DEFAULT_FX_SCALE
    return min(1.0, max(0.25, v))


def set_fx_scale(v):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetFloat("ViewFxScale", min(1.0, max(0.25, float(v))))
    except Exception:
        pass
    _redraw()                                     # arabellekler sonraki karede yeni boyutta yeniden ayrılır


MAX_TEX = 1024                 # görünüme yüklenen doku en çok bu kenar boyunda (mip düzeyinden seçilir)

_st = {"on": False, "items": {}, "plain": [], "cbs": [], "iv": None, "tex": {}, "override": {}, "obs": None,
       "timer": None, "diag": 1000.0, "doc": None, "env": None, "docs": set(), "paused": False}
# "docs": önizlemenin AÇIK olduğu belgeler; "on": şu an ETKİN belgede çiziliyor mu. Başka belgeye geçilince önizleme o belgede
# açıksa onun ayarlarıyla baştan kurulur, değilse askıya alınır.


_PLAIN_VS = "void main(){ gl_FrontColor = gl_Color; gl_BackColor = gl_Color; gl_Position = ftransform(); }"
_PLAIN_FS = "void main(){ gl_FragColor = gl_Color; }"


# ------------------------------------------------------------------ Coin düğümleri
def _coin():
    from pivy import coin
    return coin


def _tex_node(tx):
    """Texture -> paylaşılan SoTexture2 (sRGB 8 bit; mip düzeyi MAX_TEX'e sığan)."""
    import numpy as np
    coin = _coin()
    key = id(tx)
    node = _st["tex"].get(key)
    if node is not None:
        return node
    lv = 0
    while lv + 1 < len(tx.levels) and max(tx.levels[lv].shape[:2]) > MAX_TEX:
        lv += 1
    a = np.clip(np.asarray(tx.levels[lv], dtype=np.float64), 0.0, 1.0) ** (1.0 / 2.2)
    a8 = np.ascontiguousarray((a * 255.0 + 0.5).astype(np.uint8)[:, :, :3])
    h, w = a8.shape[:2]
    node = coin.SoTexture2()
    node.image.setValue(coin.SbVec2s(w, h), 3, a8.tobytes())
    node.model = coin.SoTexture2.MODULATE
    wrap = coin.SoTexture2.CLAMP if getattr(tx, "clamp", False) else coin.SoTexture2.REPEAT
    node.wrapS = wrap
    node.wrapT = wrap
    node.ref()
    _st["tex"][key] = (node, tx)                       # tx: id() geçerli kalsın (önbellek nesnesi silinmesin)
    return _st["tex"][key]


def _iv_params():
    """Ters görüş matrisi sütunları: tüm programlarda paylaşılan 3 parametre düğümü (SoCallback her çizimde doldurur)."""
    if _st["iv"] is None:
        coin = _coin()
        ps = []
        for k in range(3):
            p = coin.SoShaderParameter4f()
            p.name = "ivc%d" % k
            p.value = coin.SbVec4f(*[1.0 if j == k else 0.0 for j in range(4)])
            p.ref()
            ps.append(p)
        _st["iv"] = ps
    return _st["iv"]


def _vsh_dbg(msg):
    from . import viewshadow as _v
    _v._dbg(msg)


def _cam_cb(_ud, action):
    """Çizim sırasında (kameradan SONRA): kameranın ters görüş matrisini parametrelere yaz. Yalnız değiştiyse yazılır: aynı
    karede aşağıdaki gölgelendiriciler yeni değeri alır; bildirim tek bir ek çizim ister, değer aynı kalınca döngü durur."""
    from . import viewmirror as _vmr
    try:
        coin = _coin()
        if not action.isOfType(coin.SoGLRenderAction.getClassTypeId()):
            return
        try:
            _watch_ctx()                                  # bağlam değişince (F11) kaynaklar ölü bağlamda kalmasın
        except Exception:
            pass
        vm = coin.SoViewingMatrixElement.get(action.getState()).inverse()
        for j, p in enumerate(_iv_params()):
            v = (vm[0][j], vm[1][j], vm[2][j], vm[3][j])
            old = p.value.getValue().getValue()
            if max(abs(v[k] - old[k]) for k in range(4)) > 1e-9:
                p.value.setValue(coin.SbVec4f(*v))
    except Exception:
        pass
    try:
        _bind_raw()
    except Exception:
        import traceback
        _vsh_dbg("bind_raw EXC " + traceback.format_exc())
    main_pass = _vmr._node_pass(action) and not _vmr.busy()
    bgm = _st.get("bgm")
    if bgm is not None and main_pass and bgm.active():
        from . import viewmat_glsl as _G
        bgm.render(action.getState(), _G.ENV_UNIT, _G.AUX_UNIT)          # nesnelerden önce, derinliğe yazmadan
    amgr = _st.get("ao")
    if amgr is not None and amgr.active():
        if main_pass:
            _ao_pass(action, amgr)
        else:
            amgr.bind()                                 # doku birimi başka bir geçişte de bağlı kalsın
    mgr = _st.get("shadow")
    # gölge atlası yalnız ana geçişte (tüm sahne) çizilir: gecikmiş saydamlık geçişinde başka bir FBO bağlıyken
    # harita çizmek görünümün çerçeve arabelleğini / viewport'unu bozar
    if mgr is not None and mgr.specs and main_pass:
        try:
            mgr.update_camera(coin.SoViewingMatrixElement.get(action.getState()).inverse())
            r = mgr.render()
            if r is not None and r.pop("restore_vp", False):     # gölge haritası çizildi: görünümün viewport'unu geri koy
                from PySide6.QtGui import QOpenGLContext
                vpr = coin.SoViewportRegionElement.get(action.getState())     # pivy eylemi genel SoAction olarak verir
                o_ = vpr.getViewportOriginPixels()
                s_ = vpr.getViewportSizePixels()
                QOpenGLContext.currentContext().functions().glViewport(int(o_[0]), int(o_[1]), int(s_[0]), int(s_[1]))
                from . import viewshadow as _vsh_
                _vsh_._dbg("viewport restore %s %s" % (tuple(o_), tuple(s_)))
        except Exception as ex:
            import traceback
            from . import viewshadow as _vsh_
            _vsh_._dbg("callback EXC " + traceback.format_exc())
            if not _st.get("shadow_err"):
                _st["shadow_err"] = True
                import FreeCAD
                FreeCAD.Console.PrintWarning("YBT görünüm gölgesi devre dışı: %s\n" % ex)
                _schedule(10)                           # gölgesiz gölgelendiricilerle yeniden kur (örnekleyiciler bağsız kalmasın)
            _st["shadow"] = None


def _ao_pass(action, amgr):
    """Ekran uzayı AO geçişleri (derinlik ön geçişi + AO + bulanıklaştırma). Kameranın dünya -> kırpma matrisi Coin'in
    durumundan alınır; satır vektörü düzeni (clip = dünya * V * P)."""
    import numpy as np
    coin = _coin()
    state = action.getState()
    try:
        # pivy'de SbMatrix[i] yalnız 3 bileşen veriyor (4. sütun düşer): satırlar getValue() ile alınır
        V = coin.SoViewingMatrixElement.get(state)
        P = coin.SoProjectionMatrixElement.get(state)
        W = np.array(V.getValue(), dtype=np.float64) @ np.array(P.getValue(), dtype=np.float64)
        eye = np.array(V.inverse().getValue(), dtype=np.float64)[3][:3]
        cen = np.asarray(_st.get("cen") or (0.0, 0.0, 0.0), dtype=np.float64)
        diag = max(float(_st.get("diag") or 1.0), 1e-6)
        far = (float(np.linalg.norm(eye - cen)) + diag) * 1.1          # sahnenin tamamı derinlik tamponuna sığsın
        vpr = coin.SoViewportRegionElement.get(state)
        o_ = vpr.getViewportOriginPixels()
        s_ = vpr.getViewportSizePixels()
        vp = (int(o_[0]), int(o_[1]), int(s_[0]), int(s_[1]))
    except Exception:
        return
    if amgr.render(W, eye, far, vp):
        try:
            from PySide6.QtGui import QOpenGLContext
            QOpenGLContext.currentContext().functions().glViewport(*vp)    # görünümün viewport'u geri
        except Exception:
            pass


def _flare_cb(_ud, action):
    """Kare sonunda (SoAnnotation: saydamlardan sonra) lens flare."""
    m = _st.get("flare")
    if m is None or not m.active():
        return
    try:
        coin = _coin()
        if action.isOfType(coin.SoGLRenderAction.getClassTypeId()):
            m.render(action.getState())
    except Exception:
        pass


def _install_callbacks(gdoc):
    """Her 3B görünümün model kökünün (kamera ve ışıklardan sonra gelen düğüm) başına SoCallback ekler."""
    coin = _coin()
    views = gdoc.mdiViewsOfType("Gui::View3DInventor")
    live = []
    for v in views:
        try:
            live.append(v.getSceneGraph())
        except Exception:
            pass
    keep = []
    for sg, cb in _st["cbs"]:                             # silinmiş görünümün (F11 / Undock) kökü: düğümü bırak
        if any(sg == x for x in live):
            keep.append((sg, cb))
            continue
        try:
            i = sg.findChild(cb)
            if i >= 0:
                sg.removeChild(i)
        except Exception:
            pass
        _remove_flare(sg)
        _unref(cb)
        _unref(sg)
    _st["cbs"] = keep
    for v in views:
        try:
            sg = v.getSceneGraph()                         # FreeCAD'in model kökü: kamera bunun üstünde, görüş matrisi hazır
        except Exception:
            continue
        if any(s is sg or s == sg for s, _cb in _st["cbs"]):
            continue
        try:
            if any(sg.getChild(i).getName().getString() == _CB_NAME for i in range(sg.getNumChildren())):
                continue
        except Exception:
            pass
        cb = coin.SoCallback()
        cb.setName(_CB_NAME)
        cb.setCallback(_cam_cb)
        sg.ref()                                          # belge / görünüm kapansa da düğüm silinmesin (kaldırırken güvenli)
        cb.ref()
        sg.insertChild(cb, 0)
        _st["cbs"].append((sg, cb))
        an = coin.SoAnnotation()                          # flare: sahnenin sonunda, saydam nesnelerden de sonra çizilir
        an.setName(_FL_NAME)
        c2 = coin.SoCallback()
        c2.setCallback(_flare_cb)
        an.addChild(c2)
        sg.addChild(an)
    if _st["cbs"]:
        try:
            from . import viewmirror as _vmr
            _vmr.install(_st["cbs"][0][0], _iv_params())     # düzlemsel yansıma dalı (ilk görünüm)
        except Exception as ex:
            import FreeCAD
            FreeCAD.Console.PrintWarning("YBT düzlemsel yansıma kurulamadı: %s\n" % ex)


def _bg_setup(info):
    """HDRI arka plan geçişinin değerleri (None = çizilmez)."""
    m = _st.get("bgm")
    if m is None:
        if info is None:
            return
        from . import viewbg as _vbg
        m = _vbg.Manager()
        _st["bgm"] = m
    m.info = info


def _install_shared():
    """Ortak dokular (sky + sonda = aux, HDRI = env): Coin'in doku düğümü olarak değil, gölge atlasları gibi Qt ile doğrudan GL'de
    (FreeCAD'in bağlamında, birim 12 / 13) bağlanır. Coin'de nesne başına doku durumu kareyi ~30 ms yavaşlatıyordu."""
    from . import viewmat_glsl as G
    old = _st.get("raw")
    if old:                                                # GL kaynakları bağlam etkinken (_bind_raw) silinir
        _st.setdefault("raw_old", []).extend(old["tex"].values())
    env = _st.get("env")
    lst = []
    if env:
        for spec, key in env["units"]:
            lst.append((G.AUX_UNIT if key[1] == "aux" else G.ENV_UNIT, key, spec[2], spec[3]))
    _st["raw"] = dict(units=lst, tex={}, ctx=None)


def _destroy_raw(widget=None):
    raw = _st.get("raw")
    if not raw:
        return
    if widget is not None:
        try:
            widget.makeCurrent()
        except Exception:
            widget = None
    for t in raw["tex"].values():
        try:
            t.destroy()
        except Exception:
            pass
    raw["tex"] = {}
    if widget is not None:
        try:
            widget.doneCurrent()
        except Exception:
            pass
    _st["raw"] = None


def _watch_ctx():
    """Görünümün GL bağlamını izler: Qt bağlamı silmeden ÖNCE bütün GL kaynaklarımız onun içinde bırakılır.

    Tam ekrana geçince (F11) ya da görünüm yeniden yerleşince QOpenGLWidget bağlamını silip YENİSİNİ açar. Kaynaklar
    bağlamın adresine (`id(ctx)`) göre saklanıyordu; yeni bağlam çoğu zaman aynı adrese düşüyor, kod eski dokuları kendi
    bağlamınınmış sanıyor ve boyut değişince onları silmeye kalkıyordu: `QOpenGLTexture.destroy()` ölmüş bağlamın
    paylaşım grubuna bakıp FreeCAD'i çökertiyordu (çekirdek dökümü: QOpenGLContext::shareGroup <- areSharing <-
    QOpenGLTexturePrivate::destroy, SoPythonCallBack içinden). Çökmediğinde de eski boyutun AO / yansıma dokusu yeni
    görünümde okunuyor, kameraya yapışık "hayalet gölge" çıkıyordu. Bağlam silinirken kaynaklar unutulur
    (bkz. `_on_ctx_destroyed`), yeni bağlamda her şey sıfırdan kurulur.
    """
    from PySide6.QtGui import QOpenGLContext
    ctx = QOpenGLContext.currentContext()
    if ctx is None:
        return
    seen = _st.setdefault("gl_ctxs", {})
    key = id(ctx)
    if seen.get(key) is ctx:
        return
    seen[key] = ctx
    try:
        ctx.aboutToBeDestroyed.connect(lambda k=key: _on_ctx_destroyed(k))
    except Exception:
        seen.pop(key, None)


def _on_ctx_destroyed(key):
    """Bağlam silinmek üzere: GL kaynaklarımız UNUTULUR, silinmez.

    Bu sinyal bağlamın yıkıcısının içinden gelir; F11'de FreeCAD 3B görünümü (View3DInventor) tamamen silip yeniden kurar,
    yani o an bileşen de yarı silinmiştir. Burada bir bileşeni etkinleştirmek ya da `destroy()` çağırmak FreeCAD'i
    çökertir (yıkıcıdan istisna -> std::terminate). Kaynakların Python sarmalayıcıları bir "mezarlığa" taşınır: böylece
    yıkıcıları hiç çalışmaz (ölü bağlamda silme denenmez), GL nesnelerini de bağlamla birlikte sürücü temizler.
    Sonraki karede her yönetici kendi kaynağını yeni bağlamda sıfırdan kurar. Hiçbir istisna dışarı sızmamalı.
    """
    try:
        _st.setdefault("gl_ctxs", {}).pop(key, None)
        grave = _st.setdefault("gl_grave", [])
        ao = _st.get("ao")
        if ao is not None:
            grave.append(ao.ctx)
            ao.ctx = {}                                   # clear() değil: mezarlıktaki sözlük olduğu gibi kalmalı
            ao._vp = None
            ao._ok = False
        sh = _st.get("shadow")
        if sh is not None:
            grave.append(sh.ctx)
            sh.ctx = {}
        bgm = _st.get("bgm")
        if bgm is not None:
            grave.append(bgm.ctx)
            bgm.ctx = {}
        flm = _st.get("flare")
        if flm is not None:
            grave.append(flm.ctx)
            flm.ctx = {}
        try:
            from . import viewmirror as _vmr
            grave.append(_vmr._st.get("fbo"))
            _vmr._st["fbo"] = None
            _vmr._st["ctx"] = None
            _vmr._st["size"] = None
            _vmr._st["vpk"] = None
        except Exception:
            pass
        raw = _st.get("raw")
        grave.append(_st.pop("raw_old", None))
        if raw:
            grave.append(raw["tex"])
            raw["tex"] = {}
            raw["ctx"] = None                             # birimler kalır: dokular yeni bağlamda yeniden yüklenir
        from PySide6 import QtCore
        QtCore.QTimer.singleShot(150, _ensure_views)      # görünüm yeniden kurulduysa düğümler yeni köke
    except BaseException:
        pass


def _bind_raw():
    """Her karede (GL bağlamı etkin): ortak dokuları (yoksa oluşturup) kendi birimlerine bağlar."""
    from PySide6.QtGui import QOpenGLContext as _QC
    if _st.get("raw_old") and _QC.currentContext() is not None:
        for t_ in _st.pop("raw_old"):
            try:
                t_.destroy()
            except Exception:
                pass
    raw = _st.get("raw")
    if not raw or not raw["units"]:
        return
    import numpy as np
    from PySide6.QtGui import QOpenGLContext, QImage
    from PySide6.QtOpenGL import QOpenGLTexture
    ctx = QOpenGLContext.currentContext()
    if ctx is None:
        return
    f = ctx.functions()
    if raw["ctx"] is not ctx:
        raw["tex"] = {}
        raw["ctx"] = ctx
    for unit, key, img, wrap in raw["units"]:
        t = raw["tex"].get(key)
        if t is None:
            a = np.clip(np.maximum(np.asarray(img, dtype=np.float64), 0.0) / 8.0, 0.0, 1.0) ** (1.0 / 2.2)
            a8 = np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8)
            h, w = a8.shape[:2]
            rgba = np.empty((h, w, 4), dtype=np.uint8)
            rgba[..., :3] = a8
            rgba[..., 3] = 255
            rgba = np.ascontiguousarray(rgba)                  # satır 0 = t 0 (Coin ile aynı; QImage'ı olduğu gibi yükle)
            qi = QImage(rgba.data, w, h, w * 4, QImage.Format_RGBA8888).copy()
            t = QOpenGLTexture(qi)
            # Mipmap YOK: bu atlasin UV'si yon vektorune gore dallanarak (hangi kup yuzu) hesaplaniyor;
            # komsu ekran pikselleri yuz degistirince UV sicriyor, GPU'nun otomatik LOD/turev hesabi bunu
            # devasa bir degisim sanip bulanik (komsu yuzlerin renklerini karistiran) bir mip secerek
            # kup-yuzu sinirlarinda cizgi/dikis sanal goruntusu yaratiyordu (yansimali/egri yuzeylerde).
            t.setMinMagFilters(QOpenGLTexture.Linear, QOpenGLTexture.Linear)
            t.setMaximumLevelOfDetail(0)
            mode = QOpenGLTexture.Repeat if wrap == "repeat" else QOpenGLTexture.ClampToEdge
            t.setWrapMode(QOpenGLTexture.DirectionS, mode)
            t.setWrapMode(QOpenGLTexture.DirectionT, QOpenGLTexture.ClampToEdge)
            raw["tex"][key] = t
        f.glActiveTexture(0x84C0 + unit)
        f.glBindTexture(0x0DE1, t.textureId())
    f.glActiveTexture(0x84C0)


def _ensure_views():
    """Etkin belgenin 3B görünümlerinin kökünde geri çağırma düğümümüz var mı; yoksa yeniden kur.

    F11 (Tam ekran) ya da Undock, FreeCAD'de 3B görünümü (View3DInventor) silip YENİDEN kurar; yeni görünümün model
    kökü de yenidir. Düğümümüz eski kökte kalınca yeni görünümde hiç çalışmıyordu: kameranın ters matrisi, AO, gölge
    ve yansıma son karede donuyor, gölge "kameraya yapışık" görünüyordu (önizlemeyi kapatıp açmak düzeltiyordu).
    Önizleme açıkken düzenli olarak ve bağlam silinince hemen çağrılır; kökler değişmediyse maliyeti yok denecek kadar az.
    """
    if not _st["on"]:
        return
    try:
        import FreeCADGui as Gui
        gd = Gui.ActiveDocument
        if gd is None:
            return
        live = []
        for v in gd.mdiViewsOfType("Gui::View3DInventor"):
            try:
                live.append(v.getSceneGraph())
            except Exception:
                pass
        if not live or all(any(s == sg for s, _cb in _st["cbs"]) for sg in live):
            return
        _remove_callbacks()                               # eski (silinmiş görünümün) kökleri
        _install_callbacks(gd)
        _schedule(30)                                     # yeni görünüm hemen yeniden çizilsin
    except Exception:
        pass


def _views_timer(on):
    from PySide6 import QtCore
    t = _st.get("vtimer")
    if on:
        if t is None:
            t = QtCore.QTimer()
            t.setInterval(500)
            t.timeout.connect(_ensure_views)
            _st["vtimer"] = t
        t.start()
    elif t is not None:
        t.stop()


def _remove_flare(sg):
    try:
        for i in range(sg.getNumChildren() - 1, -1, -1):
            if sg.getChild(i).getName().getString() == _FL_NAME:
                sg.removeChild(i)
    except Exception:
        pass


def _remove_callbacks():
    try:
        from . import viewmirror as _vmr
        _vmr.uninstall()
    except Exception:
        pass
    for sg, cb in _st["cbs"]:
        try:
            i = sg.findChild(cb)
            if i >= 0:
                sg.removeChild(i)
        except Exception:
            pass
        _remove_flare(sg)
        _unref(cb)
        _unref(sg)
    _st["cbs"] = []


def _unref(node):
    try:
        node.unref()
    except Exception:
        pass


def _light_nodes():
    """Işık değerleri (yLa/yLc/yLb/yLd<k>): tüm programlarda paylaşılan uniform düğümleri; ışık değişince yalnız değerleri yazılır."""
    coin = _coin()
    env = _st.get("env") or {}
    nodes = _st.setdefault("lnodes", {})
    out = []
    for nm, v in (env.get("lvals") or {}).items():
        n = nodes.get(nm)
        if n is None:
            n = coin.SoShaderParameter4f()
            n.name = nm
            n.value = coin.SbVec4f(*v)
            n.ref()
            nodes[nm] = n
        out.append(n)
    return out


def _push_lvals(env):
    coin = _coin()
    nodes = _st.setdefault("lnodes", {})
    for nm, v in (env.get("lvals") or {}).items():
        n = nodes.get(nm)
        if n is None:
            continue
        old = n.value.getValue().getValue()
        if max(abs(old[k] - v[k]) for k in range(4)) > 1e-9:
            n.value.setValue(coin.SbVec4f(*v))


def _program(vs_src, fs_src, ntex, shadow=False):
    coin = _coin()
    prog = coin.SoShaderProgram()
    vs = coin.SoVertexShader()
    vs.sourceType = coin.SoShaderObject.GLSL_PROGRAM
    vs.sourceProgram = vs_src
    fs = coin.SoFragmentShader()
    fs.sourceType = coin.SoShaderObject.GLSL_PROGRAM
    fs.sourceProgram = fs_src
    ivs = list(_iv_params())
    if "uniform vec4 ymp;" in vs_src:
        from . import viewmirror as _vmr0
        ivs.append(_vmr0.plane_param())
    vs.parameter.setValues(0, len(ivs), ivs)
    extra = list(ivs)
    extra += _light_nodes()
    from . import viewmirror as _vmr
    extra += _vmr.params()
    if "uniform sampler2D yaot;" in fs_src and _st.get("ao") is not None:
        extra += _st["ao"].params()
    if shadow and _st.get("shadow") is not None:
        extra += _st["shadow"].params()
    if shadow:
        from . import viewshadow as _vsh
        for nm, u in (("ySA", _vsh.UNIT_A), ("ySP", _vsh.UNIT_P)):
            p = coin.SoShaderParameter1i()
            p.name = nm
            p.value = u
            extra.append(p)
    from . import viewmat_glsl as _G
    for nm, u in (("yaux", _G.AUX_UNIT), ("yenv", _G.ENV_UNIT)):
        if ("uniform sampler2D %s;" % nm) in fs_src:
            p = coin.SoShaderParameter1i()
            p.name = nm
            p.value = u
            extra.append(p)
    _set_samplers(fs, ntex, extra)
    prog.shaderObject.setValues(0, 2, [vs, fs])
    return prog, vs, fs


def _set_samplers(fs, ntex, extra=()):
    coin = _coin()
    ps = list(extra)
    for i in range(ntex):
        p = coin.SoShaderParameter1i()
        p.name = "ytex%d" % i
        p.value = i
        ps.append(p)
    fs.parameter.deleteValues(0)
    if ps:
        fs.parameter.setValues(0, len(ps), ps)


def _plain_program():
    coin = _coin()
    prog = coin.SoShaderProgram()
    prog.setName(_PLAIN_NAME)
    vs = coin.SoVertexShader()
    vs.sourceType = coin.SoShaderObject.GLSL_PROGRAM
    vs.sourceProgram = _PLAIN_VS
    fs = coin.SoFragmentShader()
    fs.sourceType = coin.SoShaderObject.GLSL_PROGRAM
    fs.sourceProgram = _PLAIN_FS
    prog.shaderObject.setValues(0, 2, [vs, fs])
    return prog


def _protect_lines(root):
    """root altındaki kenar / nokta çizimlerine düz program ekler (yüz gölgelendiricisi çizgileri boyamasın)."""
    coin = _coin()
    sa = coin.SoSearchAction()
    sa.setInterest(coin.SoSearchAction.ALL)
    sa.setSearchingAll(True)
    found = []
    for tname in ("SoBrepEdgeSet", "SoBrepPointSet", "SoLineSet", "SoIndexedLineSet", "SoPointSet", "SoMarkerSet"):
        try:
            t = coin.SoType.fromName(tname)
        except Exception:
            continue
        if t.isBad():
            continue
        sa.reset()
        sa.setType(t)
        sa.setInterest(coin.SoSearchAction.ALL)
        sa.setSearchingAll(True)
        sa.apply(root)
        pl = sa.getPaths()
        for k in range(pl.getLength()):
            p = pl[k]
            if p.getLength() >= 2:
                found.append(p.getNodeFromTail(1))
    for par in found:
        try:
            if not par.isOfType(coin.SoGroup.getClassTypeId()):
                continue
            if par.getNumChildren() and par.getChild(0).getName().getString() == _PLAIN_NAME:
                continue
            prog = _plain_program()
            par.ref()
            prog.ref()
            par.insertChild(prog, 0)
            _st["plain"].append((par, prog))
        except Exception:
            pass


def _remove_plain():
    for par, prog in _st["plain"]:
        try:
            i = par.findChild(prog)
            if i >= 0:
                par.removeChild(i)
        except Exception:
            pass
        _unref(prog)
        _unref(par)
    _st["plain"] = []


def _maybe_transparent(m, env):
    """Malzeme görünümde saydam (ya da cam yansımalı) çizilebilir mi: Coin karışımı açılmalı."""
    if not env["flags"].get("glass", True):
        lays = M.layers_of(m, "transp")
        return any(L.get("on", True) for L in lays)
    return float(m.get("transp", 0.0)) > 0.0 or any(L.get("on", True) for L in M.layers_of(m, "transp"))


def _unit_node(key, spec):
    """Doku birimi tanımı -> paylaşılan (önbellekli) SoTexture2."""
    import numpy as np
    coin = _coin()
    if spec[0] == "img":
        return _tex_node(spec[1])[0]
    hit = _st["tex"].get(key)
    if hit is not None:
        return hit[0]
    node = coin.SoTexture2()
    if spec[0] == "rgbm":
        # 3 kanal (alfasız!): alfa kanallı doku Coin'e nesneyi "saydam" saydırır; saydam nesneler derinlik yazmadan, sıralanıp
        # sonra çizilir ve birbirini yanlış örter. HDR aralığı: (doğrusal / 8) ^ (1/2.2) olarak saklanır (0..8, gama hassasiyetli).
        img = np.maximum(np.asarray(spec[2], dtype=np.float64), 0.0)
        a = np.clip(img / 8.0, 0.0, 1.0) ** (1.0 / 2.2)
        a8 = np.ascontiguousarray(np.clip(a * 255.0 + 0.5, 0, 255).astype(np.uint8))
        wrap = coin.SoTexture2.CLAMP if spec[3] == "clamp" else coin.SoTexture2.REPEAT
    else:                                                 # "tab": stokastik döşeme ötelemeleri (texelFetch ile okunur)
        a8 = np.ascontiguousarray(spec[2])
        wrap = coin.SoTexture2.REPEAT
    h, w = a8.shape[:2]
    node.image.setValue(coin.SbVec2s(w, h), a8.shape[2], a8.tobytes())
    node.model = coin.SoTexture2.REPLACE
    node.wrapS = wrap
    node.wrapT = wrap
    node.ref()
    _st["tex"][key] = (node, spec)
    return node


class _Item(object):
    """Bir nesnenin RootNode'una eklenen düğümler."""

    def __init__(self, obj, vo, lc, lh, dcols=None, inst=None):
        coin = _coin()
        self.name = obj.Name
        self.root = vo.RootNode                           # ViewObject değil kök düğüm tutulur (ref'li): nesne / belge
        self.root.ref()                                   # silinse de düğüm yaşar, kaldırma güvenli olur
        self.lc, self.lh = lc, lh
        self.dcols = dcols
        self.inst = inst
        self.grp = coin.SoGroup()
        self.grp.ref()
        self.grp.setName(_NAME)
        self.mat_node = None
        self.prog = None
        self.sig = None

    def apply(self, mat, diag):
        if self.root is None:
            return
        coin = _coin()
        from . import viewmat_glsl as G
        env = _st.get("env")
        if env is None:
            return
        vs_src, fs_src, units, dropped = G.build(mat if mat is not None else M.DEFAULT, self.lc, self.lh, diag, env,
                                                 self.inst, self.dcols)
        sig = (vs_src, fs_src, tuple(k for k, _s in units))
        if sig == self.sig:
            return
        self.sig = sig
        g = self.grp
        g.removeAllChildren()
        cx = coin.SoComplexity()                             # trilineer mip süzme (yansımada bulanıklık düzeyi de buna dayanır)
        cx.textureQuality = 1.0
        cx.value.setIgnored(True)
        cx.type.setIgnored(True)
        g.addChild(cx)
        for i, (key, spec) in enumerate(units):
            u = coin.SoTextureUnit()
            u.unit = i
            g.addChild(u)
            g.addChild(_unit_node(key, spec))
        if units:
            u = coin.SoTextureUnit()
            u.unit = 0
            g.addChild(u)
        m = M.normalize(mat) if mat is not None else dict(M.DEFAULT)
        if _maybe_transparent(m, env):                       # saydam olabilir: Coin karışımı açsın (renk gölgelendiricide)
            sm = coin.SoMaterial()
            sm.transparency = 0.01
            for f_ in (sm.ambientColor, sm.diffuseColor, sm.specularColor, sm.emissiveColor, sm.shininess):
                f_.setIgnored(True)                      # yalnız saydamlık geçersiz kılınsın (seçim rengi gelmeye devam etsin)
            sm.setOverride(True)
            g.addChild(sm)
        self.prog, _vs, _fs = _program(vs_src, fs_src, len(units), shadow=bool(env.get("shadow")))
        g.addChild(self.prog)
        root = self.root
        if root.findChild(g) < 0:
            root.insertChild(g, 0)
        if dropped:
            import FreeCAD
            FreeCAD.Console.PrintWarning("YBT görünüm malzemesi: %s: doku birimi sınırı (%d) aşıldı, %d katman görünümde yok\n"
                                         % (self.name, G.MAX_UNITS, dropped))

    def remove(self):
        try:
            root = self.root
            i = root.findChild(self.grp)
            if i >= 0:
                root.removeChild(i)
        except Exception:
            pass
        self.grp.removeAllChildren()
        _unref(self.root)
        self.root = None


# ------------------------------------------------------------------ sahne
def _local_bounds(shp):
    """Şeklin kendi (yerleşimsiz) koordinatlarında sınır kutusu: (merkez, yarı boyut)."""
    import FreeCAD
    from .freecad_scene import _view_of
    s = _view_of(shp)                                     # kopyasız: yalnız sınır kutusu okunur
    s.Placement = FreeCAD.Placement()
    b = s.BoundBox
    return ((b.XMin + b.XMax) / 2.0, (b.YMin + b.YMax) / 2.0, (b.ZMin + b.ZMax) / 2.0), \
        (max(b.XLength, 1e-6) / 2.0, max(b.YLength, 1e-6) / 2.0, max(b.ZLength, 1e-6) / 2.0)


def _disp_colors(o, tgt, shp):
    """Nesnenin ekran renkleri (yüz başına olanlar dahil, tekrarsız), vurgu algılamada karşılaştırmak için."""
    try:
        from .freecad_scene import _display_colors, _nfaces
        base, dc, _how = _display_colors(o, tgt, _nfaces(shp))
        cols = [tuple(base)] + [tuple(c) for c in (dc or ())]
        out = []
        for c in cols:
            c = tuple(round(float(x), 3) for x in c[:3])
            if c not in out:
                out.append(c)
        return out
    except Exception:
        return None


def _targets(doc):
    """Önizlenecek nesneler: render'ın gerçekten çizeceği görünür yapraklar (Link / Assembly / Body dahil).
    Döner [(nesne, hedef, yerel merkez, yerel yarı boyut)] ve sahne köşegeni."""
    import FreeCAD
    from .freecad_scene import _gather
    items = _gather(doc, lambda *_a: None, light=True)
    out, seen = [], set()
    inst = {}
    for o, _tgt, shp, _sub in items:                        # nesnenin tüm kopyalarının dünya sınır kutuları (stokastik tablo)
        try:
            b = shp.BoundBox
            inst.setdefault(o.Name, []).append(((b.XMin, b.YMin, b.ZMin), (b.XMax, b.YMax, b.ZMax)))
        except Exception:
            pass
    bb = FreeCAD.BoundBox()
    for o, tgt, shp, _sub in items:
        try:
            bb.add(shp.BoundBox)
        except Exception:
            pass
        if o.Name in seen or getattr(shp, "is_mesh", False):
            continue
        if not M.included(o):
            continue
        seen.add(o.Name)
        try:
            lc, lh = _local_bounds(shp)
        except Exception:
            continue
        out.append((o, tgt, lc, lh, _disp_colors(o, tgt, shp), inst.get(o.Name)))
    diag = bb.DiagonalLength if bb.isValid() else 1000.0
    cen = (bb.Center.x, bb.Center.y, bb.Center.z) if bb.isValid() else (0.0, 0.0, 0.0)
    return out, max(diag, 1e-6), cen


_SC_KEYS = ("TESS_FACTOR", "CULL_OFFSCREEN", "CULL_MARGIN", "INVISIBLE_ALPHA")


def _sc_key(doc):
    from . import settings as S
    return (doc.Name, _st.get("geo_gen", 0)) + tuple(repr(getattr(S, k, None)) for k in _SC_KEYS)


def _bump_geo(shape=False):
    """Sahne önbelleğini geçersiz kıl. shape=True: şekil değişti, üçgenleme önbelleği de atılır (önbellek sözleşmesi:
    şekiller sabit, yalnız yerleşim değişir)."""
    _st["geo_gen"] = _st.get("geo_gen", 0) + 1
    if shape:
        _st["tess"] = {}


def _get_sc(doc):
    """Belgenin render sahnesi (gölge ve yansıma sondası paylaşır). Yenilemeler arası saklanır: yalnız geometri,
    renk, malzeme ya da ilgili ayar değişince yeniden toplanır. Yeniden toplamada da üçgenleme önbellekten gelir
    (şekil değişmedikçe), yerleşim yeniden uygulanır."""
    key = _sc_key(doc)
    if _st.get("sc") is None or _st.get("sc_key") != key:
        from .freecad_scene import collect_scene
        _st["sc"] = collect_scene(doc, tess_cache=_st.setdefault("tess", {}))[0]
        _st["sc_key"] = key
    return _st["sc"]


def _probe_update(doc):
    """Yansıma sondası: gerekirse arka planda pişirmeyi başlatır; hazır olan sondayı döndürür (yoksa None)."""
    from . import viewprobe as vp
    from . import settings as S
    if not probe_enabled() or not bool(S.REFLECTIONS):
        vp.reset()
        return None
    try:
        sc = _get_sc(doc)
        lights = None
        if str(getattr(S, "LIGHT_MODE", "objects")) == "objects":
            from . import lightobj
            lights = lightobj.collect(doc) or None
        vp.request(sc, lights, S)
    except Exception as ex:
        import FreeCAD
        FreeCAD.Console.PrintWarning("YBT yansıma sondası: %s\n" % ex)
        return vp.current()
    if vp.busy() or vp.has_want():
        _probe_poll()
    return vp.current()


def _probe_poll(ms=400):
    from PySide import QtCore
    t = _st.get("ptimer")
    if t is None:
        t = QtCore.QTimer()
        t.setSingleShot(True)
        t.timeout.connect(_probe_tick)
        _st["ptimer"] = t
    t.start(ms)


def _probe_tick():
    from . import viewprobe as vp
    if not _st["on"]:
        return
    fresh = False
    if not vp.busy():
        fresh = vp.take_result()
        vp.launch_due()
    if vp.busy() or vp.has_want():
        _probe_poll()
    if fresh:
        refresh()


def _shadow_scene(doc):
    """Gölge haritaları için render üçgenleri (opak / cam). Gölge kapalıysa None."""
    from . import settings as S
    n = shadow_lights()
    if n <= 0 or not bool(S.SHADOWS) or _st.get("shadow_err"):
        _st["shadow_tri"] = None
        return None
    import numpy as np
    try:
        sc = _get_sc(doc)
    except Exception:
        _st["shadow_tri"] = None
        return None
    tri = np.asarray(sc.tri, dtype=np.float64) + sc.center
    alpha = np.asarray(sc.alpha) if bool(S.GLASS) else np.ones(len(tri))
    gl = alpha < 0.999
    flat = tri.reshape(-1, 3)
    _st["shadow_tri"] = (tri[~gl], tri[gl])
    return dict(lo=flat.min(0), hi=flat.max(0), has_glass=bool(gl.any()), nmax=n)


def _apply_shadow(sh_info):
    env = _st.get("env")
    if not env or not env.get("shadow") or _st.get("shadow_tri") is None:
        mgr = _st.get("shadow")
        if mgr is not None:
            mgr.specs = None
        return
    from . import viewshadow as _vsh
    mgr = _st.get("shadow")
    if mgr is None:
        mgr = _vsh.Manager()
        _st["shadow"] = mgr
    specs, layout = env["shadow"]
    mgr.set_scene(_st["shadow_tri"][0], _st["shadow_tri"][1], specs, layout)


def _material_for(o, tgt):
    ov = _st["override"]
    for x in (o, tgt):
        if x is not None and x.Name in ov:
            return ov[x.Name]
    name = M.assigned(o) or M.assigned(tgt)
    return M.get(name, doc=getattr(o, "Document", None)) if name else None


def view_widget(view=None):
    """3B görünümün çizim yüzeyi (fare / bırakma olaylarını alan bileşen). view None: etkin belgenin görünümü.

    Doğrudan görünümden alınır. Tür araması (findChildren(QOpenGLWidget)) güvenilmez: başka bir eklenti bileşene daha önce
    dokunduysa PySide onu düz QWidget olarak tanır, arama atlar ve ana penceredeki 100x30'luk yardımcı bileşeni döndürür."""
    try:
        try:
            import PySide6.QtOpenGLWidgets                # noqa: F401  (yüklüyse bileşen OpenGL türüyle tanınır)
        except Exception:
            pass
        import FreeCADGui as Gui
        if view is None:
            gd = Gui.ActiveDocument
            view = gd.ActiveView
            if not hasattr(view, "graphicsView"):
                view = gd.mdiViewsOfType("Gui::View3DInventor")[0]
        return view.graphicsView().viewport()
    except Exception:
        return None


def _gl_widget():
    """Etkin 3B görünümün OpenGL bileşeni (GL kaynaklarını bırakırken bağlamı etkinleştirmek için)."""
    w = view_widget()
    if w is not None and hasattr(w, "makeCurrent"):
        return w
    try:
        import FreeCADGui as Gui
        try:
            from PySide6.QtOpenGLWidgets import QOpenGLWidget
        except Exception:
            from PySide2.QtWidgets import QOpenGLWidget
        ws = [w for w in Gui.getMainWindow().findChildren(QOpenGLWidget) if w.isVisible()]
        return max(ws, key=lambda w: w.width() * w.height()) if ws else None
    except Exception:
        return None


def mirror_enabled():
    """Zemin / düz yüzey düzlemsel yansıması açık mı. Makineye özgü kullanıcı parametresi, varsayılan açık."""
    try:
        import FreeCAD
        return bool(FreeCAD.ParamGet(_PARAM).GetBool("ViewMirror", True))
    except Exception:
        return True


def set_mirror_enabled(on):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetBool("ViewMirror", bool(on))
    except Exception:
        pass
    if _st.get("on"):
        _schedule(50)


def ao_enabled():
    """Görünümde ortam tıkanıklığı açık mı. Makineye özgü kullanıcı parametresi, varsayılan açık (render'ın AO'su ayrıca
    açık olmalı: Render panelindeki AO kutusu ve AO_STRENGTH belirleyicidir)."""
    try:
        import FreeCAD
        return bool(FreeCAD.ParamGet(_PARAM).GetBool("ViewAO", True))
    except Exception:
        return True


def set_ao_enabled(on):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetBool("ViewAO", bool(on))
    except Exception:
        pass
    if _st.get("on"):
        _schedule(50)


def bg_enabled():
    """Görünümde HDRI arka planı açık mı. Makineye özgü kullanıcı parametresi, varsayılan açık (render'da HDRI seçili ve
    Render panelindeki "Arka planda göster" açık olmalı: arka plan yalnız render'da da görünecekse çizilir)."""
    try:
        import FreeCAD
        return bool(FreeCAD.ParamGet(_PARAM).GetBool("ViewHdriBackground", True))
    except Exception:
        return True


def set_bg_enabled(on):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetBool("ViewHdriBackground", bool(on))
    except Exception:
        pass
    if _st.get("on"):
        _schedule(50)


DEFAULT_ENV_TEX = 2048
ENV_TEX_CHOICES = (1024, 2048)


def env_tex_width():
    """HDRI'nin görünüme yüklendiği dokunun en çok genişliği (px): arka planı ve yüzeylerdeki ortam yansımalarını
    etkiler. 2048 = envmap'in kendi üst sınırı, yani render'ın kullandığıyla aynı. Makineye özgü kullanıcı parametresi."""
    try:
        import FreeCAD
        v = int(FreeCAD.ParamGet(_PARAM).GetInt("ViewEnvTexWidth", DEFAULT_ENV_TEX))
    except Exception:
        v = DEFAULT_ENV_TEX
    return min(ENV_TEX_CHOICES, key=lambda c: abs(c - v))


def set_env_tex_width(v):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetInt("ViewEnvTexWidth", int(min(ENV_TEX_CHOICES, key=lambda c: abs(c - int(v)))))
    except Exception:
        pass
    if _st.get("on"):
        _schedule(50)


def _ao_setup(doc, diag):
    """Ekran uzayı AO: render üçgenlerini ve erişim yarıçapını yöneticiye verir, env bayrağına AO_STRENGTH yazar (0 = kapalı)."""
    from . import settings as S
    env = _st.get("env")

    def off():
        if env:
            env["flags"]["ao"] = 0.0
    mgr = _st.get("ao")
    if not (bool(S.AO) and ao_enabled() and float(S.AO_STRENGTH) > 0.0 and float(S.AO_RADIUS) > 0.0):
        if mgr is not None:
            mgr.tri = None
        return off()
    if mgr is not None and mgr.err:
        return off()
    import numpy as np
    try:
        sc = _get_sc(doc)
        tri = np.asarray(sc.tri, dtype=np.float64) + sc.center
    except Exception:
        return off()
    if mgr is None:
        from . import viewao as _vao
        mgr = _vao.Manager()
        _st["ao"] = mgr
    mgr.set_scene(tri, float(S.AO_RADIUS) * diag)
    if env:
        env["flags"]["ao"] = float(S.AO_STRENGTH) if mgr.active() else 0.0


def flare_enabled():
    """Görünümde lens flare açık mı. Makineye özgü kullanıcı parametresi, varsayılan açık (ışığın kendi flare'ı ve Render
    panelindeki lens flare kutusu da açık olmalı)."""
    try:
        import FreeCAD
        return bool(FreeCAD.ParamGet(_PARAM).GetBool("ViewFlare", True))
    except Exception:
        return True


def set_flare_enabled(on):
    try:
        import FreeCAD
        FreeCAD.ParamGet(_PARAM).SetBool("ViewFlare", bool(on))
    except Exception:
        pass
    if _st.get("on"):
        _schedule(50)


def _flare_setup(doc):
    """Flare'ı açık ışıkları yöneticiye verir (yoksa kapatır)."""
    from . import settings as S
    from . import viewflare as _vf
    fl = _vf.collect(doc, S) if flare_enabled() else []
    m = _st.get("flare")
    if m is None:
        if not fl:
            return
        m = _st["flare"] = _vf.Manager()
    m.set(fl, getattr(S, "FLARE_INTENSITY", 1.0), lambda: _get_sc(doc))


def refresh_flare():
    """Yalnız lens flare ayarı değişti (Render paneli)."""
    if not _st["on"]:
        return
    try:
        import FreeCAD
        _flare_setup(FreeCAD.ActiveDocument)
        _redraw()
    except Exception:
        pass


def _mirror_setup(doc, targets, diag, cen):
    """Yansıtıcı ve saydam olmayan malzemeli nesnelerden en büyük düz yüzü düzlemsel yansıma düzlemi seçer."""
    from . import viewmirror as _vmr
    from . import settings as S
    env = _st["env"]
    ok = False
    if mirror_enabled() and bool(S.REFLECTIONS):
        cands = []
        for o, tgt, _lc, _lh, _dc, _inst in targets:
            mat = _material_for(o, tgt)
            if mat is None:
                continue
            m = M.normalize(mat)
            if float(m.get("refl", 0.0)) > 0.0 and float(m.get("transp", 0.0)) < 0.05:
                cands.append((o, m))
        _vmr.set_exposure(float(getattr(S, "EXPOSURE", 1.0)))
        ok = _vmr.setup(cands, diag, cen)
    if not ok:
        _vmr.clear()
    env["flags"]["mirror"] = ok


def is_on():
    return bool(_st["on"])


def refresh(doc=None):
    """Nesne listesini ve malzemeleri yeniden okuyup düğümleri günceller (açık değilse bir şey yapmaz)."""
    if not _st["on"]:
        return
    import FreeCAD
    import FreeCADGui as Gui
    doc = doc or FreeCAD.ActiveDocument
    if doc is None:
        return
    if doc.Name not in _st["docs"] or (_st["doc"] is not None and _st["doc"] != doc.Name):
        _schedule_follow()                            # belge değişmiş: önizleme önce o belgeye göre kurulsun / kapansın
        return
    try:
        gdoc = Gui.getDocument(doc.Name)
    except Exception:
        return
    from . import docstore
    if _st.get("cfg_doc") != doc.Name or docstore.owner() != doc.Name:
        _st["cfg_doc"] = doc.Name
        try:                                          # render ile aynı ayarlar: kullanıcı varsayılanları + belgede saklı ayarlar (HDRI vb.)
            from . import commands
            commands._load_panel_settings(doc)
        except Exception as ex:
            FreeCAD.Console.PrintWarning("YBT görünüm malzemesi: belge ayarları okunamadı (%s)\n" % ex)
    _st["doc"] = doc.Name
    _install_callbacks(gdoc)
    try:
        targets, diag, cen = _targets(doc)
    except Exception as ex:
        FreeCAD.Console.PrintWarning("YBT görünüm malzemesi: sahne taranamadı (%s)\n" % ex)
        return
    _st["diag"] = diag
    _st["cen"] = cen
    sh_info = _shadow_scene(doc)
    _st["sh_info"] = sh_info
    probe = _probe_update(doc)
    _st["probe_cur"] = probe
    try:
        from . import viewmat_glsl as G
        _st["env"] = G.env_setup(doc, cen, shadow=sh_info, probe=probe, bg=bg_enabled(), env_tex=env_tex_width())
        _bg_setup(_st["env"].get("bg"))
        _push_lvals(_st["env"])
        _mirror_setup(doc, targets, diag, cen)
        _ao_setup(doc, diag)
        for k_ in [k for k in _st["tex"] if isinstance(k, tuple) and len(k) > 2 and k[0] == "rgbm" and k[1] == "aux"
                   and k != _st["env"]["aux_key"]]:
            _unref(_st["tex"].pop(k_)[0])
        _install_shared()
        _apply_shadow(sh_info)
        _flare_setup(doc)
    except Exception as ex:
        import traceback
        FreeCAD.Console.PrintWarning("YBT görünüm malzemesi: ortam / ışıklar okunamadı (%s)\n%s" % (ex, traceback.format_exc()))
        _st["env"] = None
    keep = set()
    for o, tgt, lc, lh, dcols, inst in targets:
        mat = _material_for(o, tgt)
        if mat is None:
            continue                                  # malzemesi olmayan nesne FreeCAD'in kendi görünümüyle kalır
        vo = getattr(o, "ViewObject", None)
        if vo is None:
            continue
        it = _st["items"].get(o.Name)
        if it is None or it.lc != lc or it.lh != lh or it.dcols != dcols or it.inst != inst:
            if it is not None:
                it.remove()
            it = _Item(o, vo, lc, lh, dcols, inst)
            _st["items"][o.Name] = it
        try:
            it.apply(mat, diag)
            keep.add(o.Name)
            _protect_lines(vo.RootNode)
        except Exception as ex:
            FreeCAD.Console.PrintWarning("YBT görünüm malzemesi: %s: %s\n" % (o.Label, ex))
    for nm in list(_st["items"]):
        if nm not in keep:
            _st["items"].pop(nm).remove()
    _redraw(doc)


def refresh_lights(doc=None):
    """Yalnız ışık değişti (sürükleme): sahneyi yeniden taramadan, gölgelendiricileri yeniden derlemeden ışık uniform'ları ve
    gölge haritası güncellenir. Yapı değiştiyse (ışık eklendi / kaldırıldı / tür) tam yenileme."""
    if not _st["on"]:
        return
    import FreeCAD
    doc = doc or FreeCAD.ActiveDocument
    old = _st.get("env")
    if doc is None or old is None or _st.get("cen") is None or _st["doc"] != doc.Name:
        refresh()
        return
    try:
        from . import viewmat_glsl as G
        new = G.env_setup(doc, _st["cen"], shadow=_st.get("sh_info"), probe=_st.get("probe_cur"), bg=bg_enabled(),
                           env_tex=env_tex_width())
        if new["code"] != old["code"] or [k for _s, k in new["units"]] != [k for _s, k in old["units"]]:
            refresh(doc)
            return
        new["flags"]["mirror"] = bool(old["flags"].get("mirror"))
        _st["env"] = new
        _bg_setup(new.get("bg"))                      # ENV_ROT / yoğunluk / pozlama değişmiş olabilir
        _push_lvals(new)
        _apply_shadow(_st.get("sh_info"))
        _flare_setup(doc)
        try:
            _probe_update(doc)                        # ışık imzası değişti: sürükleme bitince (gecikmeli) yeniden pişer
        except Exception:
            pass
        _redraw(doc)
    except Exception:
        refresh()


def update_material(names, mat):
    """Canlı düzenleme: adlı nesnelerde (kaydedilmemiş) mat malzemesini göster. names boş / mat None: geçersiz kıl."""
    ov = _st["override"]
    ov.clear()
    if mat is not None:
        for n in names or ():
            ov[n] = mat
    if not _st["on"]:
        return
    if mat is None:
        refresh()
        return
    hit = False
    for n in names or ():
        it = _st["items"].get(n)
        if it is not None:
            try:
                it.apply(mat, _st["diag"])
                hit = True
            except Exception:
                pass
    if not hit and names:
        refresh()                                     # henüz malzemesi olmayan nesneye ilk atama: listeye girsin
    else:
        _redraw()


def clear_override():
    if _st["override"]:
        _st["override"].clear()
        refresh()


def _redraw(doc=None):
    try:
        import FreeCADGui as Gui
        gdoc = Gui.getDocument(doc.Name) if doc is not None else Gui.ActiveDocument
        for v in gdoc.mdiViewsOfType("Gui::View3DInventor"):
            v.redraw()
    except Exception:
        pass


def _clear_nodes():
    for it in list(_st["items"].values()):
        it.remove()
    _st["items"].clear()
    _remove_plain()
    _remove_callbacks()


# ------------------------------------------------------------------ belge gözlemcisi
_WATCH = ("YBTMaterial", "YBTInclude", "Shape", "Visibility", "LinkedObject", "Group", "Mesh", "ElementCount",
          "ShapeAppearance", "Transparency", "Placement")
_SHAPE_PROPS = ("Shape", "Mesh", "ElementCount")


def _is_light(obj):
    try:
        from . import lightobj
        return bool(lightobj._is_light(obj))
    except Exception:
        return False


class _Obs(object):
    def slotChangedObject(self, obj, prop):
        if _is_light(obj):
            if prop in _LIGHT_STRUCT:
                _schedule()
            else:
                _schedule_lights()
        elif prop in _WATCH:
            _bump_geo(prop in _SHAPE_PROPS)
            _schedule()

    def slotCreatedObject(self, obj):
        _bump_geo(True)
        _schedule()

    def slotDeletedObject(self, obj):
        _bump_geo(True)
        _schedule()

    def slotUndoDocument(self, doc):
        _bump_geo(True)
        _schedule()

    def slotRedoDocument(self, doc):
        _bump_geo(True)
        _schedule()

    def slotActivateDocument(self, doc):
        _schedule_follow()

    def slotDeletedDocument(self, doc):
        name = getattr(doc, "Name", None)
        _st["docs"].discard(name)                         # aynı ad yeni belgeye verilebilir: açık sayılmasın
        if name == _st["doc"]:
            _clear_nodes()                                # düğümler ref'li: kaldırma, belge silinirken de güvenli
            _st["doc"] = None
        _schedule_follow()


_LIGHT_STRUCT = ("Visibility", "Label", "LightKind", "Kind", "Group")


def _schedule_lights(ms=40):
    from PySide import QtCore
    t = _st.get("ltimer")
    if t is None:
        t = QtCore.QTimer()
        t.setSingleShot(True)
        t.timeout.connect(lambda: refresh_lights() if not (_st["timer"] is not None and _st["timer"].isActive()) else None)
        _st["ltimer"] = t
    t.start(ms)


def _schedule(ms=250):
    from PySide import QtCore
    t = _st["timer"]
    if t is None:
        t = QtCore.QTimer()
        t.setSingleShot(True)
        t.timeout.connect(lambda: refresh())
        _st["timer"] = t
    t.start(ms)


def _schedule_follow(ms=30):
    from PySide import QtCore
    t = _st.get("ftimer")
    if t is None:
        t = QtCore.QTimer()
        t.setSingleShot(True)
        t.timeout.connect(lambda: _follow())
        _st["ftimer"] = t
    t.start(ms)


def _follow():
    """Etkin belge değişti: önizleme o belgede açıksa onun ayarlarıyla kurulur, değilse çizim durur (düğme de eşitlenir)."""
    import FreeCAD
    doc = FreeCAD.ActiveDocument
    name = doc.Name if doc is not None else None
    want = name in _st["docs"] and not _st["paused"]
    if _st["on"] and (not want or _st["doc"] != name):
        _suspend()                                        # önceki belgenin ortamı, sondası ve gölgesi yenisine taşınmasın
    if want and not _st["on"]:
        _resume()
    if not _st["docs"]:
        _unwatch()
    try:
        from . import commands
        commands.sync_view_materials_action(_st["on"])
    except Exception:
        pass


def _draw_style(on, name=None):
    """Önizleme açıkken 3B görünüm "Shaded" çizilir: nesnelerin siyah kenar çizgileri malzemeyi bozmaz.

    FreeCAD'de o anki çizim kipini OKUYAN bir API yok (`setOverrideMode` var, getter yok); bu yüzden kapatınca
    varsayılan olan "As Is"e dönülür (Video Al'daki `viewcapture.shaded_mode` ile aynı sınırlama).
    """
    try:
        import FreeCADGui as Gui
        gd = Gui.getDocument(name) if name else Gui.ActiveDocument
        for v in gd.mdiViewsOfType("Gui::View3DInventor"):
            v.getViewer().setOverrideMode("Shaded" if on else "As Is")
    except Exception:
        pass


def start():
    """Önizlemeyi ETKİN belgede açar (öteki belgelerin durumu değişmez)."""
    import FreeCAD
    doc = FreeCAD.ActiveDocument
    if doc is None:
        return
    if _st["paused"]:                                     # başka tezgâhtayken malzeme listesinden açıldı
        _st["paused"] = False
        for n in _st["docs"]:
            _draw_style(True, n)
    if _st["on"] and _st["doc"] == doc.Name:
        refresh()
        return
    _st["docs"].add(doc.Name)
    _draw_style(True, doc.Name)
    if _st["obs"] is None:
        _st["obs"] = _Obs()
        FreeCAD.addDocumentObserver(_st["obs"])
    _follow()


def stop():
    """Önizlemeyi ETKİN belgede kapatır."""
    import FreeCAD
    doc = FreeCAD.ActiveDocument
    name = doc.Name if doc is not None else _st["doc"]
    if name in _st["docs"]:
        _st["docs"].discard(name)
        _draw_style(False, name)
    _follow()


def pause():
    """Tezgâhtan çıkılınca: çizim durur, hangi belgelerde açık olduğu unutulmaz (bkz. unpause)."""
    if _st["paused"] or not _st["docs"]:
        return
    _st["paused"] = True
    for n in _st["docs"]:
        _draw_style(False, n)
    _follow()


def unpause():
    if not _st["paused"]:
        return
    _st["paused"] = False
    for n in _st["docs"]:
        _draw_style(True, n)
    _follow()


def _unwatch():
    import FreeCAD
    if _st["obs"] is not None:
        try:
            FreeCAD.removeDocumentObserver(_st["obs"])
        except Exception:
            pass
        _st["obs"] = None


def _resume():
    _st["on"] = True
    _views_timer(True)
    refresh()


def _suspend():
    """Çizimi durdurur, düğümleri ve GL kaynaklarını bırakır."""
    _st["on"] = False
    _views_timer(False)
    if _st["timer"] is not None:
        _st["timer"].stop()
    if _st.get("ltimer") is not None:
        _st["ltimer"].stop()
    if _st.get("ptimer") is not None:
        _st["ptimer"].stop()
    try:
        from . import viewprobe as _vp
        _vp.reset()
    except Exception:
        pass
    _clear_nodes()
    _st["override"].clear()
    _st["doc"] = None
    _st["cfg_doc"] = None
    _st["sc"] = None
    _bump_geo(True)
    _destroy_raw(_gl_widget())
    try:
        from . import viewmirror as _vmr
        _vmr.release(_gl_widget())
    except Exception:
        pass
    mgr = _st.pop("shadow", None)
    if mgr is not None:
        try:
            mgr.release(_gl_widget())
        except Exception:
            pass
    amgr = _st.pop("ao", None)
    if amgr is not None:
        try:
            amgr.release(_gl_widget())
        except Exception:
            pass
    flm = _st.pop("flare", None)
    if flm is not None:
        try:
            flm.release(_gl_widget())
        except Exception:
            pass
    bgm = _st.pop("bgm", None)
    if bgm is not None:
        try:
            bgm.release(_gl_widget())
        except Exception:
            pass
    _st["shadow_err"] = False
    _redraw()


def toggle():
    if _st["on"]:
        stop()
    else:
        start()
    return _st["on"]
