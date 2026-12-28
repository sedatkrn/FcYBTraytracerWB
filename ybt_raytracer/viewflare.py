# -*- coding: utf-8 -*-
"""Görünümde lens flare: "Görünümde Malzemeler" açıkken ışıkların flare'ı 3B görünümde gerçek zamanlı çizilir.

Render ile ortak olan: hangi ışıkta flare olduğu, ekrandaki yeri, spot konisi, ekran dışına çıkınca sönmesi ve bir nesnenin
arkasında kalınca kaybolması (postfx.sources: kameradan ışığa atılan ışınlar) aynı koddan gelir. Yalnız parçaların çizimi
(postfx._glow, _ring, _streaks, _anamorphic, _ghosts) buradaki GLSL karşılıklarıyla ekran kartında yapılır.

Çizim sırası: düğüm bir SoAnnotation içindedir, yani Coin onu saydam nesnelerden de sonra çizer. O anki kare bir dokuya
kopyalanır, flare parçaları ayrı bir 16 bit kayan noktalı dokuda toplanır, sonra ikisi render'daki formülle (doğrusal
uzayda, parlak yerde kısılan toplama) birleştirilir. Flare yoksa hiçbiri çalışmaz."""
import numpy as np

UNIT_BASE, UNIT_ACC = 8, 9
_FB, _FB_READ, _FB_DRAW, _FB_BIND = 0x8D40, 0x8CA8, 0x8CA9, 0x8CA6
_TEX0, _TEX2D, _ACTIVE = 0x84C0, 0x0DE1, 0x84E0
_DEPTH, _CULL, _BLEND, _SCISSOR = 0x0B71, 0x0B44, 0x0BE2, 0x0C11
_FLOAT, _STRIP, _COLOR, _NEAREST = 0x1406, 0x0005, 0x4000, 0x2600

_VS = """#version 130
in vec2 p;
uniform vec4 rect;       // merkez (px, y aşağı), yarı boy (px)
uniform vec2 size;
void main(){ vec2 q = rect.xy + p * rect.zw; gl_Position = vec4(q.x / size.x * 2.0 - 1.0, 1.0 - q.y / size.y * 2.0, 0.0, 1.0); }
"""
_FS = """#version 130
uniform vec2 size;
uniform vec4 at;         // merkez x, y, S, tür
uniform vec4 par;
uniform vec3 col;
uniform float amp;
float sq(float x){ return x * x; }
void main(){
  vec2 d = vec2(gl_FragCoord.x, size.y - gl_FragCoord.y) - at.xy;
  float r = length(d), S = at.z; int k = int(at.w + 0.5); vec3 c = vec3(0.0);
  if (k == 0) {                                   // merkez parlaması
    float core = exp(-sq(r / max(0.09 * S, 0.8))) * 1.8;
    float halo = (exp(-sq(r / (0.65 * S))) * 0.30 + 0.14 / (1.0 + sq(r / (0.25 * S)))) * sq(clamp(1.0 - r / (3.2 * S), 0.0, 1.0));
    c = core * (0.55 + 0.45 * col) + halo * col;
  } else if (k == 1) {                            // halka
    float rr = 1.7 * S, wd = max(0.07 * S, 1.0);
    c = vec3(exp(-sq((r - rr * 1.025) / wd)), exp(-sq((r - rr) / wd)), exp(-sq((r - rr * 0.975) / wd))) * 0.08 * (0.5 + 0.5 * col);
  } else if (k == 2) {                            // yıldız çizgileri: par = ışın sayısı, açı (rad), uzunluk
    float sec = 6.28318530718 / par.x, a = atan(-d.y, d.x) - par.y;
    a -= sec * floor(a / sec); a = min(a, sec - a);
    float perp = r * sin(a), w0 = max(0.9, 0.010 * S) * (1.0 + 1.2 * r / par.z);
    c = vec3((exp(-sq(perp / w0)) * 0.85 + exp(-sq(perp / (5.0 * w0))) * 0.10) * pow(clamp(1.0 - r / par.z, 0.0, 1.0), 2.2)) * (0.45 + 0.55 * col);
  } else if (k == 3) {                            // yatay sinema çizgisi: par = yarı kalınlık, uzunluk
    c = vec3((exp(-sq(d.y / par.x)) * 0.55 + exp(-sq(d.y / (4.5 * par.x))) * 0.07) * exp(-abs(d.x) / par.y)) * (vec3(0.225, 0.4125, 0.75) + col * 0.25);
  } else {                                        // lens yansıması: disk (4) ya da halka (5)
    float v;
    if (k == 5) v = exp(-sq((r - S * 0.9) / max(0.07 * S, 1.0)));
    else v = (1.0 - smoothstep(S * 0.82, S, r)) * 0.75 + 0.45 * exp(-sq((r - S * 0.9) / max(0.06 * S, 1.0)));
    c = v * col;
  }
  gl_FragColor = vec4(c * amp, 1.0);
}
"""
_FS_MIX = """#version 130
uniform vec2 size;
uniform vec4 org;
uniform sampler2D base;
uniform sampler2D acc;
void main(){
  ivec2 q = ivec2(gl_FragCoord.xy - org.xy);
  vec4 b = texelFetch(base, q, 0); vec3 a = texelFetch(acc, q, 0).rgb;
  if (max(a.r, max(a.g, a.b)) < 1e-4) discard;
  vec3 l = pow(b.rgb, vec3(2.2));
  float n = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5;   // 8 bitte halka izi kalmasın
  gl_FragColor = vec4(pow(clamp(l + a * (1.0 - 0.6 * l), 0.0, 1.0), vec3(1.0 / 2.2)) + n / 255.0, b.a);
}
"""


def collect(doc, S):
    """Flare'ı AÇIK ışıklar, dünya uzayında (render.render'daki `flares` listesinin aynısı)."""
    from . import envmap, postfx
    if not bool(getattr(S, "FLARE", True)):
        return []
    lts = []
    if str(getattr(S, "LIGHT_MODE", "objects")) == "objects":
        from . import lightobj
        lts = lightobj.collect(doc)[:16]
    out = []
    for lt in lts:
        p = lt.get("flare")
        if not p or not p.get("on"):
            continue
        f = dict(name=str(lt.get("oname", "")), P=None, dir=None, col=np.array(lt["color"], dtype=np.float64) ** 2.2, power=float(lt["power"]),
                 params=dict(p), spot=None, radius=float(lt.get("radius", 0.0)), soft=float(lt.get("soft", 0.5)))
        if "wpos" in lt:
            f["P"] = np.array(lt["wpos"], dtype=np.float64)
            if lt.get("kind") == "spot":
                ax = np.array(lt["axis"], dtype=np.float64)
                half = np.radians(max(0.5, min(float(lt.get("cone", 45.0)), 178.0)) / 2.0)
                inn = max(0.0, half - np.radians(max(0.0, float(lt.get("edge", 10.0)))))
                f["spot"] = (ax / max(np.linalg.norm(ax), 1e-12), float(np.cos(half)), float(np.cos(inn)))
        else:
            d = np.array(lt["wdir"], dtype=np.float64)
            f["dir"] = d / max(np.linalg.norm(d), 1e-12)
        out.append(f)
    if bool(getattr(S, "FLARE_SUN", False)) and bool(S.ENV_LIGHT) and bool(S.ENV_SUN):
        env = envmap.get_env(S)
        if env is not None and env.sun is not None:
            a = np.radians(float(S.ENV_ROT))
            sd = np.array(env.sun["dir"], dtype=np.float64)
            sd = np.array([np.cos(a) * sd[0] - np.sin(a) * sd[1], np.sin(a) * sd[0] + np.cos(a) * sd[1], sd[2]])
            out.append(dict(name=postfx.SUN_NAME, P=None, dir=sd / max(np.linalg.norm(sd), 1e-12), col=np.maximum(env.sun["power"], 0.0),
                            power=1.0, params=postfx.sun_params(), spot=None, radius=0.0, soft=float(S.SOFT_SHADOW)))
    return out


def elements(src, w, h, k):
    """Kaynak -> çizilecek parçalar [(tür, x, y, S, par, renk, şiddet, dikdörtgen)] (postfx.draw_flare ile aynı ölçüler)."""
    from . import postfx
    p = src["params"]
    I = float(p.get("intensity", 100.0)) / 100.0 * float(src["gain"]) * k * (float(src["vis"]) if p.get("occlude", True) else 1.0)
    if I <= 1e-4:
        return []
    x, y, col = float(src["x"]), float(src["y"]), np.asarray(src["col"], dtype=np.float64)
    S_ = max(1.0, float(p.get("size", 8.0)) / 100.0 * h)
    o = []

    def add(kind, cx, cy, s, par, c, amp, rx, ry=None, qx=None):
        o.append((kind, cx, cy, s, par, c, amp, (cx if qx is None else qx, cy, rx, rx if ry is None else ry)))
    if p.get("glow", True):
        add(0, x, y, S_, (0, 0, 0), col, I, 3.2 * S_)
    if p.get("ring", False):
        add(1, x, y, S_, (0, 0, 0), col, I, 1.7 * S_ * 1.06 + 3 * max(0.07 * S_, 1.0))
    if p.get("streaks", False):
        L = max(2.0, float(p.get("streak_len", 30.0)) / 100.0 * h)
        add(2, x, y, S_, (max(2, int(p.get("streak_n", 6))), np.radians(float(p.get("streak_angle", 0.0))), L), col, I, L)
    if p.get("anam", False):
        hw = max(0.9, 0.0045 * h)
        add(3, x, y, S_, (hw, max(float(p.get("anam_len", 60.0)) / 100.0 * w, 4.0) / 3.0, 0), col, I, w / 2.0, 14 * hw, w / 2.0)
    if p.get("ghosts", False):
        for gx, gy, rg, amp, tint, ring in postfx.ghost_list(x, y, S_, col, w, h, p.get("ghost_n", 6), int(src.get("seed", 0))):
            add(5 if ring else 4, gx, gy, rg, (0, 0, 0), tint, amp * I, rg * 1.15)
    return o


class _NoScene(object):
    center, count, diag = np.zeros(3), 0, 1.0


class Manager(object):
    def __init__(self):
        self.flares, self.k = [], 1.0
        self.get_scene = None                             # () -> render sahnesi (gizlenme için); None = gizlenme yok
        self.ctx = {}
        self.err, self.nerr = False, 0
        self._key, self._src = None, []
        self.gen = 0

    def active(self):
        return bool(self.flares) and not self.err

    def set(self, flares, k, get_scene):
        self.flares, self.k, self.get_scene = flares, float(k), get_scene
        self.gen += 1

    def _sources(self, Vi, P, w, h):
        from . import postfx
        key = (Vi.tobytes(), P.tobytes(), w, h, self.gen)
        if key == self._key:
            return self._src
        sc = cl = None
        if any(f["params"].get("occlude", True) for f in self.flares) and self.get_scene is not None:
            try:
                sc = self.get_scene()
                ch = sc.__dict__.setdefault("_cache", {})
                if sc.count and "clusters" not in ch:
                    from .accel import _Clusters
                    ch["clusters"] = _Clusters(sc)
                cl = ch.get("clusters")
            except Exception:
                sc = cl = None
        if cl is None:
            sc = _NoScene                                 # gizlenme sınanmaz, yalnız konum hesaplanır
        fwd, eye = -Vi[2][:3], Vi[3][:3] - sc.center
        view = dict(pos=eye, right=Vi[0][:3], up=Vi[1][:3], fwd=fwd, persp=abs(P[3][3]) < 0.5, half_x=1.0 / max(abs(P[0][0]), 1e-12),
                    half_y=1.0 / max(abs(P[1][1]), 1e-12), w=w, h=h, o_ortho=eye - fwd * (float(np.linalg.norm(eye)) + sc.diag))
        fl = [dict(f, P=None if f["P"] is None else f["P"] - sc.center) for f in self.flares]
        self._src, self._key = postfx.sources(sc, cl, view, fl), key
        return self._src

    def _res(self, ctx, w, h):
        from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLFramebufferObject as FBO, QOpenGLFramebufferObjectFormat, QOpenGLShader, QOpenGLShaderProgram
        r = self.ctx.get(id(ctx))
        if r is None:
            pr = []
            for fs in (_FS, _FS_MIX):
                q = QOpenGLShaderProgram()
                q.addShaderFromSourceCode(QOpenGLShader.Vertex, _VS)
                q.addShaderFromSourceCode(QOpenGLShader.Fragment, fs)
                q.bindAttributeLocation("p", 0)
                if not q.link():
                    raise RuntimeError("lens flare programı: %s" % q.log())
                pr.append(q)
            b = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
            b.create()
            b.bind()
            d = np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype=np.float32).tobytes()
            b.allocate(d, len(d))
            b.release()
            r = self.ctx[id(ctx)] = dict(prog=pr, quad=b, fbo=None, size=None, ctx=ctx)
        if r["size"] != (w, h):
            fm = QOpenGLFramebufferObjectFormat()
            fm.setInternalTextureFormat(0x881A)           # RGBA16F
            r["fbo"], r["size"] = (FBO(w, h, FBO.NoAttachment), FBO(w, h, fm)), (w, h)
        return r

    def render(self, state):
        """Kare sonunda (saydamlardan sonra), GL bağlamı etkinken. state: Coin eylem durumu."""
        if not self.active():
            return
        from pivy import coin
        from PySide6.QtGui import QOpenGLContext
        ctx = QOpenGLContext.currentContext()
        if ctx is None:
            return
        f = ctx.functions()
        prev = prog = None
        try:
            Vi = np.array(coin.SoViewingMatrixElement.get(state).inverse().getValue(), dtype=np.float64)
            if np.linalg.det(Vi[:3, :3]) < 0.0:           # düzlemsel yansımanın aynalı geçişi
                return
            P = np.array(coin.SoProjectionMatrixElement.get(state).getValue(), dtype=np.float64)
            vr = coin.SoViewportRegionElement.get(state)
            o_, s_ = vr.getViewportOriginPixels(), vr.getViewportSizePixels()
            x0, y0, w, h = int(o_[0]), int(o_[1]), int(s_[0]), int(s_[1])
            if w < 8 or h < 8:
                return
            els = [e for s in self._sources(Vi, P, w, h) for e in elements(s, w, h, self.k)]
            if not els:
                return
            prev = int(f.glGetIntegerv(_FB_BIND))
            prog = int(f.glGetIntegerv(0x8B8D))
            act = int(f.glGetIntegerv(_ACTIVE))
            on = [(c, f.glIsEnabled(c)) for c in (_DEPTH, _CULL, _BLEND, _SCISSOR)]
            r = self._res(ctx, w, h)
            base, acc = r["fbo"]
            ex = ctx.extraFunctions()
            f.glDisable(_SCISSOR)
            f.glBindFramebuffer(_FB_READ, prev)
            f.glBindFramebuffer(_FB_DRAW, base.handle())
            ex.glBlitFramebuffer(x0, y0, x0 + w, y0 + h, 0, 0, w, h, _COLOR, _NEAREST)
            f.glBindFramebuffer(_FB, acc.handle())
            f.glViewport(0, 0, w, h)
            f.glClearColor(0.0, 0.0, 0.0, 0.0)
            f.glClear(_COLOR)
            f.glDisable(_DEPTH)
            f.glDisable(_CULL)
            f.glDepthMask(False)
            f.glEnable(_BLEND)
            f.glBlendFunc(1, 1)
            r["quad"].bind()
            q = r["prog"][0]
            q.bind()
            q.enableAttributeArray(0)
            q.setAttributeBuffer(0, _FLOAT, 0, 2)
            q.setUniformValue("size", float(w), float(h))
            for kind, cx, cy, s, par, c, amp, rc in els:
                q.setUniformValue("rect", *[float(v) for v in rc])
                q.setUniformValue("at", float(cx), float(cy), float(s), float(kind))
                q.setUniformValue("par", float(par[0]), float(par[1]), float(par[2]), 0.0)
                q.setUniformValue("col", float(c[0]), float(c[1]), float(c[2]))
                q.setUniformValue1f("amp", float(amp))
                f.glDrawArrays(_STRIP, 0, 4)
            f.glDisable(_BLEND)
            f.glBindFramebuffer(_FB, prev)
            f.glViewport(x0, y0, w, h)
            f.glActiveTexture(_TEX0 + UNIT_BASE)
            f.glBindTexture(_TEX2D, base.texture())
            f.glActiveTexture(_TEX0 + UNIT_ACC)
            f.glBindTexture(_TEX2D, acc.texture())
            q = r["prog"][1]
            q.bind()
            q.enableAttributeArray(0)
            q.setAttributeBuffer(0, _FLOAT, 0, 2)
            q.setUniformValue("size", float(w), float(h))
            q.setUniformValue("rect", w / 2.0, h / 2.0, w / 2.0, h / 2.0)
            q.setUniformValue("org", float(x0), float(y0), 0.0, 0.0)
            q.setUniformValue1i("base", UNIT_BASE)
            q.setUniformValue1i("acc", UNIT_ACC)
            f.glDrawArrays(_STRIP, 0, 4)
            q.disableAttributeArray(0)
            r["quad"].release()
            for u in (UNIT_BASE, UNIT_ACC):
                f.glActiveTexture(_TEX0 + u)
                f.glBindTexture(_TEX2D, 0)
            f.glActiveTexture(act)
            f.glDepthMask(True)
            f.glBlendFunc(0x0302, 0x0303)
            for c, v in on:
                (f.glEnable if v else f.glDisable)(c)
            f.glUseProgram(prog)
            self.nerr = 0
        except Exception as ex_:
            import traceback
            import FreeCAD
            try:
                if prev is not None:
                    f.glBindFramebuffer(_FB, prev)
                    f.glUseProgram(prog)
            except Exception:
                pass
            self.nerr += 1
            self.err = self.nerr >= 5
            if self.nerr in (1, 5):
                FreeCAD.Console.PrintWarning("YBT görünüm lens flare: %s\n%s\n" % (ex_, traceback.format_exc()))

    def release(self, widget=None):
        try:
            if widget is not None:
                widget.makeCurrent()
        except Exception:
            widget = None
        for r in self.ctx.values():
            try:
                r["quad"].destroy()
                r["fbo"] = None
            except Exception:
                pass
        self.ctx = {}
        self._key = None
        if widget is not None:
            try:
                widget.doneCurrent()
            except Exception:
                pass
