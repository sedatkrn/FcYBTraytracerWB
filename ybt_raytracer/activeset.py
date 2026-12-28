# -*- coding: utf-8 -*-
"""Render boyunca SABİT kalan ayarlar.

`settings` modülü tüm eklentinin ortak defteridir: panel, malzeme önizlemesi ve Hızlı Render onu render sürerken de
değiştirebilir (arayüz render sırasında canlıdır). Görünümün yansıma sondası da arka plan iş parçacığında kendi
ayarlarıyla render alır; eskiden bunun için render modülünün ayarlarını herkes için değiştiriyordu ve o sırada alınan
asıl render sondanın ayarlarıyla (AO / GI / kenar yumuşatma kapalı) çıkıyordu.

Artık her render başlarken ayarların bir kopyasını alır (`use`) ve bu kopya yalnız o render'ı çalıştıran iş
parçacıklarında geçerlidir. Render motorunun modülleri ayarları modülden değil buradaki `S` üzerinden okur; etkin render
yoksa `S` doğrudan `settings` modülünü gösterir.
"""
import threading
import types

from . import settings as _mod

_tl = threading.local()


def snapshot(**over):
    """Ayarların şu anki kopyası (over: bu kopyada değiştirilecekler)."""
    ns = types.SimpleNamespace(**{k: v for k, v in vars(_mod).items() if not k.startswith("__")})
    for k, v in over.items():
        setattr(ns, k, v)
    return ns


def current():
    """Bu iş parçacığında etkin kopya; yoksa None."""
    st = getattr(_tl, "stack", None)
    return st[-1] if st else None


class use(object):
    """with use(kopya): bu iş parçacığında S o kopyayı gösterir. İç içe kullanılabilir."""

    def __init__(self, ns):
        self.ns = ns

    def __enter__(self):
        st = getattr(_tl, "stack", None)
        if st is None:
            st = _tl.stack = []
        st.append(self.ns)
        return self.ns

    def __exit__(self, *_exc):
        _tl.stack.pop()
        return False


class _Active(object):
    __slots__ = ()

    def __getattr__(self, name):
        st = getattr(_tl, "stack", None)
        return getattr(st[-1] if st else _mod, name)


S = _Active()
