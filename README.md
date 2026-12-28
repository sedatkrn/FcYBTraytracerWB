<p align="center">
  <img src="FC_ybt_raytracer.png" width="128" alt="FC YBT Raytracer">
</p>

<h1 align="center">FC YBT Raytracer</h1>

<p align="center">
  <b>FreeCAD için render tezgâhı</b> — yerleşik ışın izleyici, gerçek zamanlı GLSL önizleme, sahne editörü ve video.
</p>

<p align="center">
  <a href="https://www.freecad.org/"><img src="https://img.shields.io/badge/FreeCAD-1.0%2B-blue" alt="FreeCAD 1.0+"></a>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/s%C3%BCr%C3%BCm-1.9.0-green" alt="sürüm 1.9.0"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/lisans-MIT-lightgrey" alt="lisans MIT"></a>
</p>

<p align="center"><b>TR</b> · <a href="#english">EN</a></p>

---

FreeCAD'in içinde çalışan, **harici program gerektirmeyen** bir ışın izleyici tezgâhı: ışık ve kamera nesneleri,
LightWave tarzı malzeme ve doku düzenleyici, sanal zemin, HDRI ortam, alan derinliği, sahne editörü ve video.
Çekirdek motor yalnız FreeCAD'in kendi Python'u ve numpy ile çalışır; Blender ve Godot köprüleri isteğe bağlıdır.

![Görünümde malzemeler](docs/img/viewport_materials.jpg)

> Yukarıdaki görüntü bir render değil: **FreeCAD'in kendi 3B görünümü**. "Görünümde Malzemeler" açıkken malzemeler,
> dokular, gölgeler, yansıma ve AO render ile aynı hesapla, gerçek zamanlı çizilir.

## Üç render motoru

Aynı sahne, aynı malzemeler; araç çubuğundan motor seçilir.

| Yerleşik ışın izleyici | Blender Cycles köprüsü |
|---|---|
| ![Yerleşik motor](docs/img/render_native.jpg) | ![Cycles köprüsü](docs/img/render_cycles.jpg) |
| numpy + numba, CPU; kurulum gerektirmez | sahne glb olarak aktarılır, Cycles GPU ile render eder |

- **Yerleşik (numpy)** — gölge, cam, kırılma, yansıma, AO, tek sekmeli dolaylı ışık (GI), sanal zemin, HDRI.
  Hiçbir ek program gerekmez; numba ile 2-3 kat, isteğe bağlı OpenCL ile GPU'da çalışır.
- **Blender Cycles köprüsü** (`YBT_CyclesRender`) — sahne glb + json olarak dışa aktarılır, Blender tek süreçte açılır
  ve Cycles ile GPU'da render eder. Malzemeler yerleşik motorla aynı formüle göre çevrilir (Fresnel yansıma,
  ışıma, cam, stokastik döşeme). Animasyonda Blender bir kez açılır, her karede yalnız matrisler değişir.
- **Godot köprüsü** (`YBT_GodotRender`) — aynı glb paketi Godot 4 ile gerçek zamanlı render edilir; hızlı önizleme için.

## Galeri

| | |
|---|---|
| ![Malzeme test sahnesi](docs/img/render_malzeme.jpg) | ![Saydam gövde](docs/img/render_pompa.jpg) |
| Malzeme kütüphanesi: metal, cam, ahşap, dokular | Saydam gövde, kırılma, vidalar |
| ![Ev ve bahçe](docs/img/render_ev.jpg) | ![Yüzük](docs/img/render_yuzuk.jpg) |
| HDRI gökyüzü, mimari malzemeler, çim | Cam / taş kırılması, metal yansıması |

### Animasyon

Sahne Editörü'ndeki Assembly simülasyonu ya da anahtar kareler, **MP4 / WebM / GIF / PNG dizisi** olarak render edilir.

![Zeytin yağ pompası animasyonu](docs/img/zeytin_yag_pompasi.gif)

[▶ Tam videoyu indir (MP4)](docs/img/zeytin_yag_pompasi.mp4)

## Tezgâh ve komutlar

Tezgâh listesinde kendi ikonu, araç çubuğu ve menüsüyle **YBT Raytracer** çıkar:

| Komut | İş |
|---|---|
| **Render** | ayar paneli ve tam render |
| **Hızlı Render** | kaba kademeden netleşen ilerlemeli önizleme; sahne değişince kendi yenilenir |
| **Godot Render** / **Cycles Render** | sahneyi köprüyle dışarıdaki motora verir |
| **Yeni Sahne** | belgeye YBT sahne nesnesi ekler |
| **Yönlü / Nokta / Spot Işık** | ağaçta gerçek ışık nesneleri (renk, güç, sönme, gölge) |
| **Kamera**, **Kameradan Bak**, **Kamerayı Güncelle** | ağaçta kamera nesnesi, görüş piramidi, alan derinliği |
| **Kamera / Işık Özellikleri** | seçili nesnenin ayar penceresi |
| **Malzemeler** | yüzey ve doku düzenleyici |
| **Malzeme Listesi** | 253 hazır malzeme, resimleriyle; resmi 3B görünümde bir gövdenin üzerine sürükleyip bırakınca atanır |
| **Görünümde Malzemeler** | 3B görünümde gerçek zamanlı GLSL önizleme (basılı kalan düğme) |
| **Görünüm Ayarları** | önizlemenin makineye özgü anahtarları (gölge sayısı, yansıma, AO, HDRI arka planı ve çözünürlüğü) |
| **Sahne Editörü** | zaman çizelgesi, hareket izleri, oynatma, video |
| **Seçenekler** | içerik klasörü, hızlandırıcı (numba / GPU), varsayılanlar |

Kamera ya da ışık seçilince **rig gizmosu** açılır: LightWave tarzı Taşı / Döndür / Hedef tutamakları, sol altta
canlı X/Y/Z ve H/P/B değer paneli, Ctrl ile bir nesneye kalıcı hedef kilidi.

Aynı komutlar her tezgâhta *Macro* menüsünde ve araç çubuğunda da bulunur.

## Özellikler

### Işık ve gölge
- Yönlü, nokta ve spot ışık nesneleri: renk, güç, sönme türü, referans uzaklık, ışık başına gölge; panelden en çok 3 ışık da kullanılabilir
- **"FreeCAD ışık ayarlarını kullan"** seçeneği
- Ortam ışığı: sabit renk, **gökyüzü ışığı** (renk geçişi sahneyi de aydınlatır) ya da HDRI
- **Dolaylı ışık (GI)**: tek sekmeli difüz sıçrama, renk sızması, bilateral süzgeç
- Ortam tıkanıklığı (AO), nokta/spot ışıklarda gölge süzgeci
- **Lens flare ve bloom**: merkez parlaması, halka, yıldız çizgileri, anamorfik çizgi, hayaletler; hazır stiller; nesne arkasında söner, camda zayıflar — ayar değişince render tekrarlanmaz

### Yüzey ve optik
- Saydamlık, Fresnel yansıması ve **kırılma** (Snell, ayarlanabilir IOR), cam emilimi, vernik (clearcoat)
- **Yumuşak yüzeyler**: küre/simit/silindir pürüzsüz gölgelenir, keskin kenarlar korunur
- Parlaklığa bağlı bulanık ortam yansıması
- **Alan derinliği** (odak uzaklığı, diyafram)
- Kenar yumuşatma (yalnız kenar piksellerinde 2x2 / 3x3 / 4x4)

### Malzeme ve doku
- **Malzemeler (Surface) penceresi**: renk, diffuse, specular, glossiness, metal, yansıma, saydamlık, IOR, kendi ışığı (luminosity), bump, vernik; hazır kütüphane, kendi malzemelerin, kopyala/yapıştır, **boya kovası**
- **LightWave tarzı Doku Düzenleyici**: her kanal için çok katmanlı doku (görüntü ya da prosedürel), blend modları, projeksiyon (küp / düzlemsel / silindirik / küresel), ölçek-konum-dönme, otomatik boyutlandır, döşeme (tekrar / ayna / **stokastik** — tekrarı gizler), katman önizlemesi
- **23 prosedürel doku**: türbülans, fraktal, damar, ince damar, akik kuşağı, mermer, ahşap, dama, ızgara, nokta, tuğla, dalga, hücre, çatlak, çekiç izi, fırça izi, dokuma, karo, petek, kalas, tırtıl, baklava sac, düz çizgi
- Doku nesnenin **yerel çerçevesinde** izdüşer: nesne dönünce doku da döner
- **Önizlemede tıkla-seç**: render üzerinde bir parçaya tıklayın, malzeme listesinde seçilsin
- **Benzer nesneler**: aynı şekle sahip kopyalar ×N olarak işaretlenir, tek hamlede malzeme atanır
- **"Render'a dahil et"** kutusu ve **"Kadraj dışındaki nesneleri atla"** seçeneği

### Sahne
- **Sanal zemin**: sahnenin altına otomatik yerleşir; renk, opaklık, yansıma, yükseklik ofseti, **7 hazır doku** ya da kendi görüntünüz
- **Ortam / HDRI**: hazır gökyüzü ya da `.hdr` / PNG / JPG (equirectangular); arka plan, yansıma ve gökyüzü aydınlatması; haritadaki güneş otomatik gölgeli ışık olur
- Part, Body, App::Part, App::Link, Assembly, BIM (Arch) kapsayıcıları; **Mesh nesneleri** (STL/OBJ) doğrudan
- **Belgeyle saklama**: panel ayarları ve kullanılan malzemeler FCStd içine yazılır

### Görünümde malzemeler (gerçek zamanlı)
Araç çubuğundaki basılı kalan düğme açıkken, malzemesi atanmış nesneler FreeCAD'in 3B görünümünde GLSL ile,
render ile **aynı hesapla** çizilir: tüm yüzey ayarları, her kanaldaki doku katmanları, bump, vernik,
ortam yansıması, **gölgeler**, **ortam tıkanıklığı (AO)**, **düzlemsel yansıma** (zemin), **küp yansıma sondası**
ve **kırılma**. **HDRI arka planda** da çizilir: render ile aynı döndürme, yoğunluk ve pozlama, yansımalarla aynı
hizada (Görünüm Ayarları'ndan kapatılabilir; ortografik kamerada 45 derecelik sanal bir perspektifle çizilir).
Işıkların **lens flare**'ı da görünümde çizilir. Önizleme belgeye özeldir: her belge kendi açık / kapalı durumunu korur.
Malzemeler penceresinde bir değer değişince görünüm hemen güncellenir; belgeye hiçbir şey yazılmaz.
Görünümde olmayanlar: GI, sanal zemin, render'ın kenar yumuşatması.

### Sahne Editörü ve video
- Zaman çizelgesi, öğe listesi, oynatma, FPS ve render aralığı
- **Assembly simülasyonu izi**: ağaçta bir `Simulation`'a sağ tuş > **"YBT sahnesine ekle"**; kareler bir kez pişirilir, oynatmada çözücü çalışmaz. Aynı sahnede birden çok simülasyon
- **Anahtar kare izi**: Placement'ı olan her şey (gövde, kamera, ışık); hareket **vidalı (ScLERP)** ara değerlenir, **otomatik anahtar**, anahtar kare atlama
- **Video Al**: çıktı **MP4** (libx264), **WebM** (VP9), **GIF** ya da **PNG dizisi**; ilerleme, iptal, "yazılmış kareleri atla"

Video üç motorla alınabilir:

| Motor | Hız | Kapsam |
|---|---|---|
| **Görünüm (GLSL)** | ~45 ms/kare | gerçek zamanlı önizlemenin aynısı |
| **Işın izleyici** | tam kalite | GI, sanal zemin, kenar yumuşatma dahil |
| **Blender Cycles (GPU)** | ~2 sn/kare | yol izleme, gürültü giderme |

### Hız
- **Çok çekirdekli render** (Linux'ta süreçler arasında dinamik iş kuyruğu; sonuç tek çekirdekle birebir aynı)
- Ekran karoları, otomatik boyutlu ışık ızgarası, küme hiyerarşisi, sahne ve üçgenleme önbelleği
- **numba** (isteğe bağlı, tek tıkla kurulur): ışın araması derlenir, render **2-3 kat** hızlanır, görüntü piksel piksel aynı
- **OpenCL GPU** (isteğe bağlı, deneysel): küme ağacı araması GPU'da; 64 bit kipi CPU ile birebir

## Kurulum

Depoyu FreeCAD'in `Mod/` klasörüne kopyalayın ve FreeCAD'i yeniden başlatın:

```bash
git clone https://github.com/sedatkrn/FcYBTraytracerWB \
  ~/.local/share/FreeCAD/Mod/FcYBTraytracerWB
```

(Windows: `%APPDATA%\FreeCAD\Mod\`. FreeCAD sürümüne göre yol `.../FreeCAD/v1-1/Mod/` olabilir.)

Tezgâh listesinde **YBT Raytracer** çıkar. Eski makro kopyası makro klasöründe duruyorsa silin.
Ayarlar *Edit > Preferences > Advanced* içinde `User parameter:BaseApp/Preferences/Mod/FCYBTRayTracer` altındadır:
`SeparateWorkbench` = false ayrı tezgâhı gizler, `ShowInAllWorkbenches` = false Macro araç çubuğuna eklemez.

### Gereksinimler

FreeCAD 1.0 veya üstü (1.1 / 26.x ile denendi) ve numpy (FreeCAD ile gelir). Başka zorunlu bağımlılık yoktur.

| İsteğe bağlı | Ne için | Nereden |
|---|---|---|
| [numba](https://numba.pydata.org/) | 2-3 kat hızlı render | Seçenekler > Genel > Hızlandırıcı > *Numba'yı kur* (~45 MB) |
| pyopencl + OpenCL sürücüsü | GPU'da ışın araması (deneysel) | Seçenekler > Genel > *GPU desteğini kur* |
| [Blender](https://www.blender.org/) | Cycles köprüsü | sistemde kurulu olması yeter (`YBT_BLENDER` ile yol verilebilir) |
| [Godot 4](https://godotengine.org/) | Godot köprüsü | sistemde kurulu olması yeter |

Paketler `<FreeCAD kullanıcı verisi>/YBTRayTracer/pylibs` klasörüne gider; FreeCAD'in kendi Python'una dokunulmaz.
numba kurulmazsa her şey numpy ile çalışmaya devam eder.

## İçerik klasörü

**⚙ Seçenekler…** penceresinin **Genel** sekmesinde tek bir **İçerik klasörü** seçilir (LightWave'in Content
Directory'si gibi); altında sabit adlı alt klasörler oluşur: `materials/`, `textures/`, `hdri/`, `settings/`,
`renders/`. Dosya seçiciler bu klasörlerden açılır; belgeye gömülü bir doku ya da HDRI yolu bu bilgisayarda yoksa
aynı dosya adı ilgili klasörde aranır (belgeyi başka bilgisayara taşırken işe yarar).
Ayar makineye özgüdür, belgeye yazılmaz.

## Dil / Language

Panelin sağ üstündeki "Dil / Language" kutusundan Türkçe veya English seçilir; seçim hatırlanır
(ilk açılışta FreeCAD arayüz dili Türkçeyse Türkçe, değilse English).

## Arayüzsüz kullanım ve animasyon

Panel açmadan, makrodan ya da FreeCAD Python konsolundan:

```python
from ybt_raytracer import api
api.render_document(App.ActiveDocument, "/tmp/sahne.png", width=1280, floor=True, aa=3)

# turntable: kamera sahnenin çevresinde döner (sahne bir kez hazırlanır)
doc = App.ActiveDocument
scene = api.prepare_scene(doc)
for i, cam in enumerate(api.orbit_cameras(scene, frames=72, elevation=20)):
    api.render_document(doc, "/tmp/kare_%04d.png" % i, width=960, camera=cam, scene=scene)

# hareketli parçalar: şekiller bir kez üçgenlenir, her karede yalnız yerleşim uygulanır
cache = {}
for i in range(72):
    nesne.Placement = ...; doc.recompute()
    api.render_document(doc, "/tmp/kare_%04d.png" % i, width=960, camera=cam, tess_cache=cache)
```

Ayarlar `settings.py` adlarıyla (küçük harf) anahtar sözcük olarak verilir ve yalnız o çağrı için geçerlidir
(`floor=True, shadows=False, aa=4, tess_factor=0.002, cull_offscreen=True ...`).
Kamera: `api.make_camera(pos, target, fov=40)`, `api.fit_camera(scene)`, `api.orbit_cameras(...)`.
Arayüzsüz FreeCAD'de (`freecadcmd`) kamera verilmezse sahneyi sığdıran izometrik kamera kullanılır.
Hazır örnek: [`examples/FC_ybt_turntable.FCMacro`](examples/FC_ybt_turntable.FCMacro).

## Sınırlar

- Mesh nesnelerinde köşe renkleri (vertex colors) kullanılmaz; nesnenin tek rengi/malzemesi uygulanır.
- Kırılma kapalı gövdelerde doğru çalışır; cam altında ışık odaklanması (kostik) yok, gölge camdan yarı saydam geçer.
- Dolaylı ışık tek sekmelidir; kapalı iç mekânlarda derin köşeler koyu kalabilir (ortam ışığı dolgu olarak kullanılır).
- Sahne hazırlığı (üçgenleme, karo/ızgara/küme ağacı) tek çekirdekte.
- Godot ve Cycles köprüleri prosedürel doku katmanlarını henüz aktarmaz (malzeme düz renk çıkar); Godot gri kanal dokularını da aktarmaz.
- Görünüm motoruyla video alırken çözünürlük görünümün boyutudur ve pencere ekranda açık kalmalıdır.
- HDRI dosyaları büyükse (8k) ilk okuma birkaç saniye sürer; küçültülmüş hali önbelleğe alınır.

## Yol haritası

Çok sekmeli dolaylı aydınlatma, son kalite yol izleme kipi, çift taraflı yüzey ve renk filtresi,
pürüzlü yansıma, Godot köprüsünde tam doku aktarımı, daha hızlı sahne hazırlığı.

## Kod yapısı

```
ybt_raytracer/
  settings.py        ayarlar
  core.py            Scene + kesişim
  accel.py           karo, ışık ızgarası, küme hızlandırıcılar
  nbtrace.py         numba çekirdekleri        clgpu.py    OpenCL (GPU) hızlandırıcı
  render.py          ışın izleme döngüsü       dof.py      alan derinliği
  postfx.py          lens flare, bloom         output.py   PNG yazıcı
  envmap.py          HDRI / ortam              skygrad.py  gökyüzü geçişi
  freecad_scene.py   FreeCAD -> üçgen, kamera, ışıklar
  materials.py / matlib.py  malzeme kütüphanesi       textures.py / procedural.py  dokular
  preset_ui.py / matdrop.py  malzeme listesi, sürükle-bırak   matpreview.py  küçük resimler
  ui.py / about.py   ayar paneli, hakkında               surface_ui.py  malzeme penceresi
  cameraobj.py / lightobj.py / sceneobj.py     ağaçtaki YBT nesneleri
  camera_ui.py / light_ui.py / rig_gizmo.py    özellik pencereleri, gizmo
  viewmat*.py viewao.py viewshadow.py viewmirror.py viewprobe.py viewbg.py viewflare.py   görünümde malzemeler (GLSL)
  viewsettings.py    görünüm ayarları          viewcapture.py  görünümün kaydı
  anim.py            zaman çizelgesi, izler    sceneeditor.py  Sahne Editörü
  video.py / videoui.py   kare döngüsü, mp4/webm/gif
  godot_bridge.py + godot_template/            Godot 4 köprüsü
  cycles_bridge.py + blender_template/         Blender Cycles köprüsü
  api.py             arayüzsüz API
examples/FC_ybt_turntable.FCMacro
CHANGELOG.md
```

Ayrıntılı geliştirici notları: [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md).

## Lisans

MIT, bkz. [LICENSE](LICENSE).

**Doku lisansı:** `ybt_raytracer/textures/mimari_*.png` (mimari malzemeler): CC BY 4.0, ayrıntı
`ybt_raytracer/textures/LICENSE-TEXTURES.txt`.

**Simge atıfları:**
- `ybt_raytracer/icons/godot_render.png`: Godot Engine logosu, © Godot Engine contributors, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- `ybt_raytracer/icons/cycles_render.png`: Blender logosu, © Blender Foundation; Blender'ın logo kullanım koşulları geçerlidir. Bu proje Blender Foundation ile bağlantılı değildir.

---

<a name="english"></a>

# English

A **dependency-free** ray-tracing **workbench** for FreeCAD: light and camera objects, a LightWave-style material and
texture editor, virtual floor, HDRI environment, depth of field, a scene editor and video output. The core engine
needs nothing but FreeCAD's own Python and numpy; the Blender and Godot bridges are optional.

![Materials in viewport](docs/img/viewport_materials.jpg)

> The image above is not a render: it is **FreeCAD's own 3D view**. With "Materials in Viewport" on, materials,
> textures, shadows, reflections and AO are drawn in real time with the same maths as the render.

## Three render engines

| Built-in ray tracer | Blender Cycles bridge |
|---|---|
| ![Built-in engine](docs/img/render_native.jpg) | ![Cycles bridge](docs/img/render_cycles.jpg) |
| numpy + numba, CPU; nothing to install | scene exported as glb, Cycles renders it on the GPU |

- **Built-in (numpy)** — shadows, glass, refraction, reflection, AO, single-bounce indirect light (GI), virtual floor,
  HDRI. No extra program needed; 2-3x faster with numba, optionally on the GPU via OpenCL.
- **Blender Cycles bridge** (`YBT_CyclesRender`) — the scene is exported as glb + json, Blender opens in a single
  process and renders with Cycles on the GPU. Materials are converted with the same formula as the built-in engine
  (Fresnel reflection, emission, glass, stochastic tiling). For animation Blender opens once and only the matrices
  change per frame.
- **Godot bridge** (`YBT_GodotRender`) — the same glb package rendered in real time by Godot 4, for quick previews.

## Gallery

| | |
|---|---|
| ![Material test scene](docs/img/render_malzeme.jpg) | ![Transparent housing](docs/img/render_pompa.jpg) |
| Material library: metal, glass, wood, textures | Transparent body, refraction, screws |
| ![House and garden](docs/img/render_ev.jpg) | ![Ring](docs/img/render_yuzuk.jpg) |
| HDRI sky, architectural materials, grass | Glass / gem refraction, metal reflection |

### Animation

An Assembly simulation or keyframes in the Scene Editor are rendered to **MP4 / WebM / GIF / a PNG sequence**.

![Oil pump animation](docs/img/zeytin_yag_pompasi.gif)

[▶ Download the full video (MP4)](docs/img/zeytin_yag_pompasi.mp4)

## Workbench and commands

**YBT Raytracer** appears in the workbench list with its own icon, toolbar and menu:

| Command | What it does |
|---|---|
| **Render** | settings panel and full render |
| **Quick Render** | progressive preview that refines from a coarse pass; refreshes itself when the scene changes |
| **Godot Render** / **Cycles Render** | hand the scene to the external engine through the bridge |
| **New Scene** | adds the YBT scene object to the document |
| **Distant / Point / Spot Light** | real light objects in the tree (colour, power, falloff, shadows) |
| **Camera**, **Look Through**, **Update Camera** | camera object, view frustum, depth of field |
| **Camera / Light Properties** | property window of the selected object |
| **Materials** | surface and texture editor |
| **Material List** | 253 built-in materials with pictures; drag a picture onto a body in the 3D view to assign it |
| **Materials in Viewport** | real-time GLSL preview in the 3D view (toggle button) |
| **View Settings** | per-machine switches for the preview (shadow count, reflections, AO, HDRI background and resolution) |
| **Scene Editor** | timeline, motion tracks, playback, video |
| **Options** | content directory, accelerator (numba / GPU), defaults |

Selecting a camera or light opens a **rig gizmo**: LightWave-style Move / Rotate / Target handles, a live X/Y/Z and
H/P/B value panel in the lower left, and a persistent target lock onto an object with Ctrl.

The same commands are also in the *Macro* menu and toolbar of every workbench.

## Features

### Light and shadow
- Distant, point and spot light objects: colour, power, falloff type, reference distance, per-light shadows; up to 3 panel lights can be used instead
- **"Use FreeCAD light settings"** option
- Ambient light: constant colour, **sky light** (the gradient lights the scene too) or HDRI
- **Indirect light (GI)**: single-bounce diffuse, colour bleeding, bilateral filter
- Ambient occlusion (AO), shadow filter for point/spot lights
- **Lens flare and bloom**: central glow, ring, star streaks, anamorphic streak, ghosts; preset styles; the flare hides behind objects and dims behind glass — changing a setting does not re-render

### Surface and optics
- Transparency, Fresnel reflection and **refraction** (Snell's law, adjustable IOR), glass absorption, clearcoat
- **Smooth surfaces**: spheres/tori/cylinders shaded smoothly, sharp edges preserved
- Glossiness-dependent blurred environment reflection
- **Depth of field** (focal distance, aperture)
- Edge-only anti-aliasing (2x2 / 3x3 / 4x4)

### Materials and textures
- **Materials (Surface) window**: colour, diffuse, specular, glossiness, metal, reflection, transparency, IOR, luminosity, bump, clearcoat; built-in library, your own materials, copy/paste, **paint bucket**
- **LightWave-style Texture Editor**: multi-layer textures per channel (image or procedural), blend modes, projection (cubic / planar / cylindrical / spherical), scale-position-rotation, automatic sizing, tiling (repeat / mirror / **stochastic** — hides repetition), layer preview
- **23 procedural textures**: turbulence, fractal noise, veins, thin veins, agate bands, marble, wood, checker, grid, dots, bricks, ripples, cells, cracks, hammer marks, brush marks, weave, tiles, hexagons, planks, knurl, tread plate, straight lines
- Textures project in the object's **local frame**: rotate the object and the texture rotates with it
- **Click-to-select on the preview**: click a part in the render and it is selected in the material list
- **Similar objects**: copies of the same shape are marked ×N, so one action assigns a material to all of them
- **"Include in render"** checkbox and **"Skip objects outside the frame"** option

### Scene
- **Virtual floor**: placed under the scene automatically; colour, opacity, reflection, height offset, **7 built-in textures** or your own image
- **Environment / HDRI**: built-in sky or an equirectangular `.hdr` / PNG / JPG; background, reflections and sky lighting; the sun in the map becomes a shadow-casting light
- Part, Body, App::Part, App::Link, Assembly and BIM (Arch) containers; **Mesh objects** (STL/OBJ) used directly
- **Stored with the document**: panel settings and the materials in use are written into the FCStd

### Materials in viewport (real time)
With the toolbar toggle on, objects with a material are drawn in FreeCAD's 3D view with GLSL, using the **same maths
as the render**: all surface settings, texture layers on every channel, bump, clearcoat, environment reflection,
**shadows**, **ambient occlusion**, **planar reflection** (floor), a **cube reflection probe** and **refraction**.
The **HDRI is drawn in the background** too, with the same rotation, intensity and exposure as the render and aligned
with the reflections (it can be switched off in View Settings; with an orthographic camera it is drawn through a
virtual 45 degree perspective). Changing a value in the Materials window updates the view immediately; nothing is
written to the document. The **lens flare** of the lights is drawn too, and each document keeps its own on / off state. Not in the viewport: GI, virtual floor, the render's anti-aliasing.

### Scene Editor and video
- Timeline, item list, playback, FPS and render range
- **Assembly simulation track**: right-click a `Simulation` in the tree > **"Add to YBT scene"**; frames are baked once, the solver does not run during playback. Several simulations per scene
- **Keyframe track**: anything with a Placement (body, camera, light); motion is interpolated as a **screw (ScLERP)**, with **auto key** and jump-to-keyframe
- **Make Video**: output as **MP4** (libx264), **WebM** (VP9), **GIF** or a **PNG sequence**; progress, cancel, "skip written frames"

Video can be captured with three engines:

| Engine | Speed | Covers |
|---|---|---|
| **Viewport (GLSL)** | ~45 ms/frame | identical to the real-time preview |
| **Ray tracer** | full quality | GI, virtual floor, anti-aliasing included |
| **Blender Cycles (GPU)** | ~2 s/frame | path tracing, denoising |

### Speed
- **Multi-core rendering** (dynamic work queue between processes on Linux; output identical to single-core)
- Screen tiles, auto-sized light grid, cluster hierarchy, scene and tessellation caches
- **numba** (optional, one-click install): the ray search is compiled, renders are **2-3x faster**, pixel-identical
- **OpenCL GPU** (optional, experimental): cluster-tree search on the GPU; the 64-bit mode matches the CPU exactly

## Install

Copy the repository into FreeCAD's `Mod/` folder and restart FreeCAD:

```bash
git clone https://github.com/sedatkrn/FcYBTraytracerWB \
  ~/.local/share/FreeCAD/Mod/FcYBTraytracerWB
```

(Windows: `%APPDATA%\FreeCAD\Mod\`. Depending on the version the path may be `.../FreeCAD/v1-1/Mod/`.)

**YBT Raytracer** then appears in the workbench list. Remove any old macro copy from the macro folder.
Options live in the parameter editor under `User parameter:BaseApp/Preferences/Mod/FCYBTRayTracer`:
`SeparateWorkbench` = false hides the separate workbench, `ShowInAllWorkbenches` = false stops adding the commands
to the Macro toolbar.

### Requirements

FreeCAD 1.0+ (tested with 1.1 / 26.x) and numpy (bundled with FreeCAD). Nothing else is required.

| Optional | For | Where |
|---|---|---|
| [numba](https://numba.pydata.org/) | 2-3x faster renders | Options > General > Accelerator > *Install numba* (~45 MB) |
| pyopencl + an OpenCL driver | ray search on the GPU (experimental) | Options > General > *Install GPU support* |
| [Blender](https://www.blender.org/) | Cycles bridge | just needs to be installed (`YBT_BLENDER` can point at it) |
| [Godot 4](https://godotengine.org/) | Godot bridge | just needs to be installed |

Packages go into `<FreeCAD user data>/YBTRayTracer/pylibs`; FreeCAD's own Python is not touched.
Without numba everything still works with numpy.

## Content directory

In the **General** tab of **⚙ Options…** you pick one **Content directory** (like LightWave's); fixed sub-folders are
created under it: `materials/`, `textures/`, `hdri/`, `settings/`, `renders/`. File pickers open in these folders; if a
texture or HDRI path stored in the document does not exist on this computer, a file with the same name is looked up in
the matching folder. The setting is per machine and is not written into the document.

## Headless API and animation

Without opening the panel, from a macro or FreeCAD's Python console:

```python
from ybt_raytracer import api
api.render_document(App.ActiveDocument, "/tmp/scene.png", width=1280, floor=True, aa=3)

# turntable: the camera orbits the scene (the scene is prepared once)
doc = App.ActiveDocument
scene = api.prepare_scene(doc)
for i, cam in enumerate(api.orbit_cameras(scene, frames=72, elevation=20)):
    api.render_document(doc, "/tmp/frame_%04d.png" % i, width=960, camera=cam, scene=scene)

# moving parts: shapes are tessellated once, only the placement is applied per frame
cache = {}
for i in range(72):
    obj.Placement = ...; doc.recompute()
    api.render_document(doc, "/tmp/frame_%04d.png" % i, width=960, camera=cam, tess_cache=cache)
```

Settings are passed as keyword arguments named like `settings.py` (lower case) and apply to that call only.
Cameras: `api.make_camera(pos, target, fov=40)`, `api.fit_camera(scene)`, `api.orbit_cameras(...)`.
In headless FreeCAD (`freecadcmd`) an isometric camera fitting the scene is used when no camera is given.
Ready-made example: [`examples/FC_ybt_turntable.FCMacro`](examples/FC_ybt_turntable.FCMacro).

## Limitations

- Mesh vertex colours are not used; the object's single colour/material applies.
- Refraction works correctly on closed bodies; no caustics, shadows pass through glass as partial shade.
- Indirect light is single-bounce; deep corners of closed interiors can stay dark (use ambient light as fill).
- Scene preparation (tessellation, tile/grid/cluster build) is single-threaded.
- The Godot and Cycles bridges do not transfer procedural texture layers yet (the material comes out in a flat colour); Godot does not transfer greyscale-channel textures either.
- When capturing video with the viewport engine the resolution is the view's size and the window must stay on screen.
- Large (8k) HDRI files take a few seconds on first load; a reduced copy is cached.

## Roadmap

Multi-bounce indirect lighting, a final-quality path-tracing mode, double-sided surfaces and colour filter,
glossy reflection, full texture transfer in the Godot bridge, faster scene preparation.

## License

MIT, see [LICENSE](LICENSE). Texture and icon credits are listed in the Turkish section above.
