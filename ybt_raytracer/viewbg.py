# -*- coding: utf-8 -*-
"""Görünümde HDRI arka planı: "Görünümde Malzemeler" önizlemesi açıkken HDRI, 3B görünümün arkasına çizilir.

Render'daki kural: birincil ışın hiçbir şeye çarpmazsa ``env.lookup(yön, rot) x ENV_INTENSITY`` görünür (yansımadaki
parlaklık sınırı REFL_CAP birincil ışına uygulanmaz), sonra pozlama / ton eşleme ve gama. Burada aynısı tam ekran bir
dörtgenle yapılır: her piksel için kamera ışınının yönü bulunur, HDRI ortak doku biriminden (viewmat_glsl.ENV_UNIT,
yansımaların da okuduğu doku) aynı boylam / enlem eşlemesiyle okunur. Böylece arka plan, malzemelerdeki yansımalarla ve
render ile aynı hizada ve aynı parlaklıkta durur.

Çizim, model kökünün başındaki SoCallback'ten (viewmat._cam_cb) nesnelerden ÖNCE yapılır; derinlik tamponuna yazılmaz,
derinlik sınaması kapalıdır: sonra çizilen her nesne üstüne gelir. FreeCAD'in kendi arka planı (düz renk / gradyan) altta
kalır. Yalnız ana geçişte çizilir (düzlemsel yansımanın aynalı geçişinde ve gecikmiş saydamlık geçişinde değil).

Ortografik kamerada bütün ışınlar paraleldir: render'da arka plan tek renk olur. Görünümde bu işe yaramadığı için
ortografikte arka plan, aynı yöne bakan 45 derece dikey açılı sanal bir perspektif kamerayla çizilir.

Kaynaklar bağlam başına tutulur (viewao ile aynı düzen); bağlam silinirken viewmat._on_ctx_destroyed sözlüğü mezarlığa
taşır, yeni bağlamda program ve dörtgen yeniden kurulur.
"""
import math

_GL_TEXTURE0 = 0x84C0
_GL_DEPTH_TEST = 0x0B71
_GL_CULL_FACE = 0x0B44
_GL_BLEND = 0x0BE2
_GL_FLOAT = 0x1406
_GL_TRIANGLE_STRIP = 0x0005
_GL_DEPTH_WRITEMASK = 0x0B72
_GL_ACTIVE_TEXTURE = 0x84E0

ORTHO_FOV = 45.0            # ortografik kamerada arka plan için sanal dikey bakış açısı (derece)

_VS = """#version 130
in vec2 p;
out vec2 ndc;
void main(){ ndc = p; gl_Position = vec4(p, 0.0, 1.0); }
"""

_FS = """#version 130
in vec2 ndc;
uniform sampler2D env;
uniform vec3 camR;
uniform vec3 camU;
uniform vec3 camF;
uniform vec2 tanh;        // yarım bakış açısının tanjantı (x, y)
uniform vec4 par;         // rot (tur), yoğunluk, pozlama, ton eşleme (0 yok, 1 yumuşak, 2 ACES)
const float PI = 3.14159265358979;
const float PI2 = 6.28318530717959;
vec3 rgbm(vec4 t){ return pow(t.rgb, vec3(2.2)) * 8.0; }
void main(){
  vec3 d = normalize(camF + ndc.x * tanh.x * camR + ndc.y * tanh.y * camU);
  float lon = atan(d.y, d.x) / PI2 + 0.5 - par.x;
  float lat = asin(clamp(d.z, -1.0, 1.0));
  vec2 uv = vec2(lon - floor(lon), clamp(0.5 - lat / PI, 0.0, 1.0));
  // boylam dikişinde (atan atlaması) mip seçimi bozulmasın: gradyan dikişsiz boylamdan (viewmat_glsl.envlook ile aynı)
  // türev doku koordinatından alınır: kopuş fract(lon)'da, yeri ENV_ROT'a göre kayar (lon'un atan kopuşunda değil)
  float lonA = uv.x, lonB = fract(uv.x + 0.5);
  float gA = abs(dFdx(lonA)) + abs(dFdy(lonA)), gB = abs(dFdx(lonB)) + abs(dFdy(lonB));
  float lonS = gA <= gB ? lonA : lonB;
  float cl = sqrt(max(1.0 - d.z * d.z, 0.0));
  vec2 gx = vec2(dFdx(lonS) * cl, dFdx(uv.y)), gy = vec2(dFdy(lonS) * cl, dFdy(uv.y));
  vec3 c = rgbm(textureGrad(env, uv, gx, gy)) * par.y;
  c *= par.z;
  if (par.w > 1.5) c = (c * (2.51 * c + 0.03)) / (c * (2.43 * c + 0.59) + 0.14);
  else if (par.w > 0.5) c = c * (1.0 + c * 0.25) / (1.0 + c);
  float n = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5;   // 8 bitte renk basamakları (şerit) görünmesin
  gl_FragColor = vec4(pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2)) + n / 255.0, 1.0);
}
"""


_FS_SKY = """#version 130
in vec2 ndc;
uniform sampler2D aux;      // viewmat_glsl "aux" dokusu: 500. satırda gökyüzü tablosu (z -> renk), render.sky_lin ile aynı
uniform vec3 camR;
uniform vec3 camU;
uniform vec3 camF;
uniform vec2 tanh;
uniform vec4 par;         // (kullanılmaz), (kullanılmaz), pozlama, ton eşleme
vec3 rgbm(vec4 t){ return pow(t.rgb, vec3(2.2)) * 8.0; }
void main(){
  vec3 d = normalize(camF + ndc.x * tanh.x * camR + ndc.y * tanh.y * camU);
  vec3 c = rgbm(texture2D(aux, vec2(clamp(d.z, -1.0, 1.0) * 0.5 * 511.0 / 512.0 + 0.5, 500.5 / 512.0)));
  c *= par.z;
  if (par.w > 1.5) c = (c * (2.51 * c + 0.03)) / (c * (2.43 * c + 0.59) + 0.14);
  else if (par.w > 0.5) c = c * (1.0 + c * 0.25) / (1.0 + c);
  float n = fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))) - 0.5;   // 8 bitte renk basamakları (şerit) görünmesin
  gl_FragColor = vec4(pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2)) + n / 255.0, 1.0);
}
"""


class Manager(object):
    """HDRI arka plan geçişi. info: viewmat_glsl.env_setup'ın döndürdüğü 'bg' sözlüğü (None = çizme)."""

    def __init__(self):
        self.info = None
        self.ctx = {}
        self.err = False
        self.nerr = 0

    def active(self):
        return self.info is not None and not self.err

    def _res(self, ctx, sky=False):
        import numpy as np
        from PySide6.QtOpenGL import QOpenGLShaderProgram, QOpenGLShader, QOpenGLBuffer
        key = (id(ctx), bool(sky))
        r = self.ctx.get(key)
        if r is None:
            pr = QOpenGLShaderProgram()
            pr.addShaderFromSourceCode(QOpenGLShader.Vertex, _VS)
            pr.addShaderFromSourceCode(QOpenGLShader.Fragment, _FS_SKY if sky else _FS)
            pr.bindAttributeLocation("p", 0)
            if not pr.link():
                raise RuntimeError("Arka plan programı: %s" % pr.log())
            quad = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
            quad.create()
            quad.bind()
            d = np.array([-1, -1, 1, -1, -1, 1, 1, 1], dtype=np.float32).tobytes()
            quad.allocate(d, len(d))
            quad.release()
            r = dict(prog=pr, quad=quad, ctx=ctx)
            self.ctx[key] = r
        return r

    def render(self, state, unit, aux_unit=None):
        """Çizim sırasında (GL bağlamı etkin, HDRI dokusu 'unit', gökyüzü tablosu 'aux_unit' biriminde bağlı).
        state: Coin eylem durumu. info["kind"] == "sky": HDRI yok, yerleşik gökyüzü gradyanı çizilir."""
        if not self.active():
            return
        import numpy as np
        from pivy import coin
        from PySide6.QtGui import QOpenGLContext
        ctx = QOpenGLContext.currentContext()
        if ctx is None:
            return
        try:
            Vi = np.array(coin.SoViewingMatrixElement.get(state).inverse().getValue(), dtype=np.float64)
            P = np.array(coin.SoProjectionMatrixElement.get(state).getValue(), dtype=np.float64)
            R, U, F = Vi[0][:3], Vi[1][:3], -Vi[2][:3]       # satır vektörü düzeni: kameranın x, y, z eksenleri dünyada
            if abs(P[3][3]) > 0.5:                           # ortografik: sanal perspektif (bkz. modül notu)
                ty = math.tan(math.radians(ORTHO_FOV) / 2.0)
                tx = ty * abs(P[1][1]) / max(abs(P[0][0]), 1e-12)
            else:
                tx, ty = 1.0 / max(abs(P[0][0]), 1e-12), 1.0 / max(abs(P[1][1]), 1e-12)
            inf = self.info
            f = ctx.functions()
            sky = inf.get("kind") == "sky"
            r = self._res(ctx, sky)
            depth_on, blend_on, cull_on = f.glIsEnabled(_GL_DEPTH_TEST), f.glIsEnabled(_GL_BLEND), f.glIsEnabled(_GL_CULL_FACE)
            act = int(f.glGetIntegerv(_GL_ACTIVE_TEXTURE))
            f.glDisable(_GL_DEPTH_TEST)
            f.glDisable(_GL_BLEND)
            f.glDisable(_GL_CULL_FACE)
            f.glDepthMask(False)
            pr = r["prog"]
            pr.bind()
            r["quad"].bind()
            pr.enableAttributeArray(0)
            pr.setAttributeBuffer(0, _GL_FLOAT, 0, 2)
            if sky:
                pr.setUniformValue1i("aux", int(aux_unit))
            else:
                pr.setUniformValue1i("env", int(unit))      # örnekleyici: tamsayı (setUniformValue int için float seçebiliyor)
            pr.setUniformValue("camR", float(R[0]), float(R[1]), float(R[2]))
            pr.setUniformValue("camU", float(U[0]), float(U[1]), float(U[2]))
            pr.setUniformValue("camF", float(F[0]), float(F[1]), float(F[2]))
            pr.setUniformValue("tanh", float(tx), float(ty))
            pr.setUniformValue("par", float(inf["rot"]), float(inf["ei"]), float(inf["exposure"]), float(inf["tm"]))
            f.glDrawArrays(_GL_TRIANGLE_STRIP, 0, 4)
            pr.disableAttributeArray(0)
            r["quad"].release()
            pr.release()
            f.glDepthMask(True)
            if depth_on:
                f.glEnable(_GL_DEPTH_TEST)
            if blend_on:
                f.glEnable(_GL_BLEND)
            if cull_on:
                f.glEnable(_GL_CULL_FACE)
            f.glActiveTexture(act)
            self.nerr = 0
        except Exception as ex:
            import traceback
            import FreeCAD
            self.nerr += 1
            if self.nerr >= 10:
                self.err = True
            if self.nerr in (1, 10):
                FreeCAD.Console.PrintWarning("YBT görünüm HDRI arka planı: %s\n%s\n" % (ex, traceback.format_exc()))

    def release(self, widget=None):
        if widget is not None:
            try:
                widget.makeCurrent()
            except Exception:
                widget = None
        for r in self.ctx.values():
            try:
                r["quad"].destroy()
            except Exception:
                pass
        self.ctx = {}
        if widget is not None:
            try:
                widget.doneCurrent()
            except Exception:
                pass
