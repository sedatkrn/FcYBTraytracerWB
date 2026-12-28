# -*- coding: utf-8 -*-
"""Animasyonu kare kare render edip video dosyası yazar.

Akış: her kare için sahne izleri uygulanır (anim.Scene.apply) ve yerleşik motorla render alınır.
Sahne BİR KEZ üçgenlenir: `tess_cache` sayesinde sonraki karelerde yalnız yeni yerleşim uygulanır
(şekiller değişmediği sürece). Render ayarları Render panelindekilerle aynıdır; yalnız çözünürlük
buradan verilir.

Çıktı biçimleri:
  mp4 / webm   PyAV ile (FreeCAD ile birlikte gelir; libx264 / libvpx-vp9)
  gif          Pillow ile
  png          yalnız kare dizisi (kare_0000.png ...)

PyAV ya da Pillow yoksa PNG dizisi her zaman yazılır, kullanıcıya hangi paketin eksik olduğu söylenir.
"""
import os

from .i18n import T

FORMATS = ("mp4", "webm", "gif", "png")


def have(name):
    """'av' ya da 'PIL' kurulu mu?"""
    try:
        __import__(name)
        return True
    except Exception:
        return False


def codecs():
    """PyAV'da kullanılabilen video kodekleri (yoksa boş küme)."""
    try:
        import av
        return set(av.codecs_available)
    except Exception:
        return set()


def available_formats():
    """Bu FreeCAD'de gerçekten yazılabilecek biçimler."""
    out = ["png"]
    cs = codecs()
    if cs and have("PIL"):
        if "libx264" in cs or "mpeg4" in cs:
            out.insert(0, "mp4")
        if "libvpx-vp9" in cs:
            out.append("webm")
    if have("PIL"):
        out.append("gif")
    return out


def _even(n):
    """Video kodekleri çift boyut ister."""
    n = int(n)
    return n - (n % 2)


def animated_camera(doc, scene):
    """Etkin YBT kamerası ve onu süren etkin bir anahtar kare izi varsa kamera nesnesi, yoksa None.

    Video döngüleri kadrajı eskiden yalnız başta bir kez alıyordu: kameraya anahtar kare konsa da kareler sabit
    kadrajla çıkıyordu. Döngüler her karede izleri uyguladıktan sonra kamerayı bu nesneden yeniden okur."""
    try:
        from . import cameraobj, anim
        co = cameraobj.active_camera(doc)
        if co is None:
            return None
        for t in scene.tracks:
            if t.enabled and t.kind == anim.KEYS and t.obj_name == co.Name and t.keys:
                return co
    except Exception:
        pass
    return None


def frame_path(folder, i):
    return os.path.join(folder, "kare_%05d.png" % i)


# --------------------------------------------------------------------- kare döngüsü
def _qimage_array(img, width=None, height=None):
    """QImage -> (h, w, 3) uint8 dizi. İstenen boyut farklıysa önce ölçeklenir. ~2 ms."""
    import numpy as np
    from PySide6.QtCore import Qt
    if width and height and (img.width() != int(width) or img.height() != int(height)):
        img = img.scaled(int(width), int(height), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
    img = img.convertToFormat(img.Format.Format_RGB888)
    h, w = img.height(), img.width()
    a = np.frombuffer(bytes(img.constBits()), dtype=np.uint8)
    return a.reshape(h, img.bytesPerLine())[:, :w * 3].reshape(h, w, 3).copy()


def record_view_stream(doc, scene, out_path, width, height, fps, view=None, shaded=True,
                       progress=None, cancel=None):
    """Ekrandan yakalanan kareleri DOĞRUDAN video dosyasına yazar; diske kare yazılmaz.

    Diske PNG yazmak kare başına 110-300 ms sürüyordu, oysa yakalama 7 ms ve QImage'ı diziye
    çevirmek 2 ms: kareler bellekten kodlayıcıya verilince kare başına maliyet onda birine iner.
    GIF'te kareler bellekte toplanır, sonunda tek dosya yazılır.
    Döner: (kare_sayısı, iptal_edildi_mi, hata_metni_ya_da_None).
    """
    import time
    import numpy as np
    from . import viewcapture

    Gui = viewcapture._gui()
    viewcapture.activate_window(doc)                      # belgenin sekmesi önde olmalı
    view = view or viewcapture.active_view(doc)
    widget = viewcapture.screen_widget(doc)
    if view is None or widget is None:
        return 0, False, T("3B görünüm bulunamadı.")
    ext = os.path.splitext(out_path)[1].lower()
    gif = ext == ".gif"
    if not gif:
        try:
            import av
        except Exception:
            return 0, False, T("PyAV kurulu değil (video için gerekli).")
    frames = list(range(scene.start, scene.end + 1))
    n = len(frames)
    from . import cameraobj
    cam_obj = animated_camera(doc, scene)
    restore = viewcapture.hide_overlays(view)
    restore_sel = viewcapture.clear_highlight(doc)
    restore_help = viewcapture.hide_helpers(doc)
    restore_mode = viewcapture.shaded_mode(view, shaded)
    Gui.updateGui()
    out = stream = None
    gif_frames = []
    done, cancelled, err = 0, False, None
    try:
        if not gif:
            out = av.open(out_path, "w")
            if ext == ".webm":
                stream = out.add_stream("libvpx-vp9", fps)
            else:
                try:
                    stream = out.add_stream("libx264", fps)
                except Exception:
                    stream = out.add_stream("mpeg4", fps)
            stream.width, stream.height = int(width), int(height)
            stream.pix_fmt = "yuv420p"
        for i, f in enumerate(frames):
            if cancel is not None and cancel():
                cancelled = True
                break
            t0 = time.time()
            scene.apply(doc, f)
            if cam_obj is not None:
                cameraobj.look_through(cam_obj)               # kadraj kamerayla birlikte hareket etsin
            Gui.updateGui()
            a = _qimage_array(widget.grab().toImage(), width, height)
            if gif:
                from PIL import Image
                gif_frames.append(Image.fromarray(a))
            else:
                out.mux(stream.encode(av.VideoFrame.from_ndarray(np.ascontiguousarray(a), format="rgb24")))
            done += 1
            if progress is not None:
                progress(i + 1, n, f, time.time() - t0)
        if not cancelled:
            if gif:
                if not gif_frames:
                    err = T("Yazılacak kare yok.")
                else:
                    gif_frames[0].save(out_path, save_all=True, append_images=gif_frames[1:], optimize=True,
                                       duration=max(1, int(round(1000.0 / max(1, fps)))), loop=0)
            else:
                out.mux(stream.encode(None))
    except Exception as ex:
        err = str(ex)
    finally:
        if out is not None:
            try:
                out.close()
            except Exception:
                pass
        restore()
        restore_mode()
        restore_help()
        restore_sel()
        Gui.updateGui()
    return done, cancelled, err


def render_frames_view(doc, scene, folder, width, height, view=None, shaded=True,
                       progress=None, cancel=None, skip_existing=False):
    """HIZLI motor: her kareyi 3B görünümden (GLSL önizleme) ekran dışı kaydeder.

    Işın izleyiciyle aynı akış, yalnız karenin nasıl çizildiği farklı: izler uygulanır,
    görünüm güncellenir, kare `View3DInventor.saveImage` ile ekran dışı çizilir.
    Navigasyon küpü ve eksen işareti döngü boyunca kapalı tutulur.
    Döner: (yollar, iptal_edildi_mi).
    """
    import time
    from . import viewcapture

    Gui = viewcapture._gui()
    viewcapture.activate_window(doc)                      # belgenin sekmesi önde olmalı
    view = view or viewcapture.active_view(doc)
    widget = viewcapture.screen_widget(doc)
    if view is None or widget is None:
        raise RuntimeError(T("3B görünüm bulunamadı."))
    os.makedirs(folder, exist_ok=True)
    files = []
    frames = list(range(scene.start, scene.end + 1))
    n = len(frames)
    from . import cameraobj
    cam_obj = animated_camera(doc, scene)
    restore = viewcapture.hide_overlays(view)
    restore_sel = viewcapture.clear_highlight(doc)        # ön seçim / seçim vurgusu kareye girmesin
    restore_help = viewcapture.hide_helpers(doc)          # eklem / ışık / kamera simgeleri kareye girmesin
    restore_mode = viewcapture.shaded_mode(view, shaded)  # kenar çizgisiz
    Gui.updateGui()
    try:
        for i, f in enumerate(frames):
            if cancel is not None and cancel():
                return files, True
            path = frame_path(folder, i)
            if skip_existing and os.path.isfile(path) and os.path.getsize(path) > 0:
                files.append(path)
                if progress is not None:
                    progress(i + 1, n, f, 0.0)
                continue
            t0 = time.time()
            scene.apply(doc, f)
            if cam_obj is not None:
                cameraobj.look_through(cam_obj)
            Gui.updateGui()                               # yerleşim değişimi çizilsin (ekrandan yakalıyoruz)
            viewcapture.capture(view, path, width, height, widget=widget)
            files.append(path)
            if progress is not None:
                progress(i + 1, n, f, time.time() - t0)
    finally:
        restore()
        restore_mode()
        restore_help()
        restore_sel()
        Gui.updateGui()
    return files, False


def render_frames(doc, scene, folder, width, height, camera=None, settings=None,
                  progress=None, cancel=None, skip_existing=False, busy=None):
    """Aralıktaki her kareyi `folder` içine PNG olarak yazar. Döner: (yollar, iptal_edildi_mi).

    progress(i, n, kare_no, saniye)  her kareden sonra çağrılır
    cancel()                         True dönerse döngü durur (yazılan kareler kalır)
    skip_existing                    True: zaten yazılmış kareler atlanır (kaldığı yerden devam)
    busy(i, n, kare_no, saniye)      kare HESAPLANIRKEN ~0,15 sn'de bir çağrılır (arayüz canlı kalsın); False
                                     dönerse kare yarıda kesilir ve döngü iptal sayılır
    """
    from .parallel import _Cancelled
    import time
    from . import api

    os.makedirs(folder, exist_ok=True)
    files, cache = [], {}
    from . import cameraobj
    cam_obj = animated_camera(doc, scene)
    from . import quickrender
    quickrender._apply_settings(doc)                      # belgenin render ayarları ve ışık nesneleri (panel hiç açılmamış olabilir)
    frames = list(range(scene.start, scene.end + 1))
    n = len(frames)
    for i, f in enumerate(frames):
        if cancel is not None and cancel():
            return files, True
        path = frame_path(folder, i)
        if skip_existing and os.path.isfile(path) and os.path.getsize(path) > 0:
            files.append(path)
            if progress is not None:
                progress(i + 1, n, f, 0.0)
            continue
        t0 = time.time()
        scene.apply(doc, f)
        if cam_obj is not None:                           # kameranın bu karedeki yerleşimi
            try:
                camera = cameraobj.render_camera(cam_obj)[0]
            except Exception:
                pass
        quickrender._apply_lights(doc)                    # ışık da hareket ediyor olabilir
        tick = None
        if busy is not None:
            def tick(i=i, f=f, t0=t0):
                return busy(i + 1, n, f, time.time() - t0)
        try:
            api.render_document(doc, path, width=width, height=height, camera=camera,
                                tess_cache=cache, settings=settings or {}, tick=tick)
        except _Cancelled:
            return files, True
        files.append(path)
        if progress is not None:
            progress(i + 1, n, f, time.time() - t0)
    return files, False


# --------------------------------------------------------------------- yazma
def write_video(out_path, files, fps, size):
    """PyAV ile mp4 / webm yazar. Döner: hata metni ya da None."""
    try:
        import av
    except Exception:
        return T("PyAV kurulu değil (video için gerekli).")
    try:
        import numpy as np
        from PIL import Image
    except Exception:
        return T("Pillow kurulu değil (video için gerekli).")
    ext = os.path.splitext(out_path)[1].lower()
    try:
        with av.open(out_path, "w") as out:
            if ext == ".webm":
                stream = out.add_stream("libvpx-vp9", fps)
            else:
                try:
                    stream = out.add_stream("libx264", fps)
                except Exception:
                    stream = out.add_stream("mpeg4", fps)
            stream.width, stream.height = int(size[0]), int(size[1])
            stream.pix_fmt = "yuv420p"
            for f in files:
                img = Image.open(f).convert("RGB")
                if img.size != (stream.width, stream.height):
                    img = img.resize((stream.width, stream.height))
                out.mux(stream.encode(av.VideoFrame.from_ndarray(np.array(img), format="rgb24")))
            out.mux(stream.encode(None))
    except Exception as ex:
        return str(ex)
    return None


def write_gif(out_path, files, fps):
    """Pillow ile animasyonlu GIF. Döner: hata metni ya da None."""
    try:
        from PIL import Image
    except Exception:
        return T("Pillow kurulu değil (GIF için gerekli).")
    try:
        imgs = [Image.open(f).convert("RGB") for f in files]
        if not imgs:
            return T("Yazılacak kare yok.")
        imgs[0].save(out_path, save_all=True, append_images=imgs[1:], optimize=True,
                     duration=max(1, int(round(1000.0 / max(1, fps)))), loop=0)
    except Exception as ex:
        return str(ex)
    return None


def write(out_path, files, fps, size):
    """Uzantıya göre doğru yazıcıyı çağırır. Döner: hata metni ya da None."""
    ext = os.path.splitext(out_path)[1].lower()
    if ext == ".gif":
        return write_gif(out_path, files, fps)
    if ext in (".mp4", ".webm", ".avi"):
        return write_video(out_path, files, fps, size)
    return None                                           # png dizisi: kareler zaten yazıldı
