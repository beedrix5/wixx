"""Rendering helpers: mesh builder, shaders, particles, synthesised sounds."""
import math, os, random, struct, wave
from array import array
from panda3d.core import (Geom, GeomNode, GeomTriangles, GeomVertexData, GeomVertexFormat,
                          NodePath, OmniBoundingVolume, Shader, TransformState, Vec3, Point3,
                          TransparencyAttrib, ColorBlendAttrib)


class Mesh:
    """Collects flat-shaded triangles. Vertex alpha stores 1 - emissive."""
    def __init__(self):
        self.buf = bytearray()
        self.n = 0
        self.mat = None

    def at(self, x=0, y=0, z=0, h=0, p=0, r=0, k=1):
        self.mat = TransformState.makePosHprScale((x, y, z), (h, p, r), (k, k, k)).getMat()
        return self

    def face(self, pts, col, e=0.0, normal=None, alphas=None):
        if self.mat is not None:
            q = [self.mat.xformPoint(Point3(*p)) for p in pts]
        else:
            q = [Point3(*p) for p in pts]
        if normal is None:
            nx = ny = nz = 0.0
            for i, a in enumerate(q):
                b = q[(i + 1) % len(q)]
                nx += (a[1] - b[1]) * (a[2] + b[2])
                ny += (a[2] - b[2]) * (a[0] + b[0])
                nz += (a[0] - b[0]) * (a[1] + b[1])
            l = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
            normal = (nx / l, ny / l, nz / l)
        c = [max(0, min(255, int(v * 255))) for v in col[:3]]
        rows = [struct.pack("<6f4B", *v, *normal, *c,
                            int(255 * (1 - (alphas[i] if alphas else e)))) for i, v in enumerate(q)]
        for i in range(1, len(q) - 1):
            self.buf += rows[0] + rows[i] + rows[i + 1]
            self.n += 3
        return self

    def box(self, x0, y0, z0, x1, y1, z1, col, e=0.0):
        a, b, c, d = (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)
        A, B, C, D = (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)
        for f in ((A, B, C, D), (d, c, b, a), (a, b, B, A), (b, c, C, B), (c, d, D, C), (d, a, A, D)):
            self.face(f, col, e)
        return self

    def cyl(self, x, y, z, r0, r1, h, n, col, e=0.0, top=None):
        lo, hi = [], []
        for i in range(n):
            a = 2 * math.pi * i / n
            c, s = math.cos(a), math.sin(a)
            lo.append((x + c * r0, y + s * r0, z))
            hi.append((x + c * r1, y + s * r1, z + h))
        for i in range(n):
            j = (i + 1) % n
            self.face((lo[i], lo[j], hi[j], hi[i]), col, e)
        if r1 > 0:
            self.face(hi, top or col, e)
        if r0 > 0:
            self.face(lo[::-1], col, e)
        return self

    def ball(self, x, y, z, rx, ry, rz, n, col, e=0.0, jit=0.0, rng=random):
        m = max(3, n // 2 + 1)
        rings = []
        for j in range(m + 1):
            t = math.pi * j / m
            ring = []
            k0 = 1 + rng.uniform(-jit, jit) if jit else 1
            for i in range(n):
                a = 2 * math.pi * i / n
                k = k0 if j in (0, m) else (1 + rng.uniform(-jit, jit) if jit else 1)
                ring.append((x + rx * k * math.sin(t) * math.cos(a),
                             y + ry * k * math.sin(t) * math.sin(a), z - rz * k * math.cos(t)))
            rings.append(ring)
        for j in range(m):
            for i in range(n):
                k = (i + 1) % n
                f = [rings[j][i], rings[j][k], rings[j + 1][k], rings[j + 1][i]]
                if j == 0: f = [f[0], f[2], f[3]]
                elif j == m - 1: f = [f[0], f[1], f[2]]
                self.face(f, col, e)
        return self

    def node(self, parent, name="mesh"):
        vd = GeomVertexData(name, GeomVertexFormat.getV3n3c4(), Geom.UHStatic)
        vd.uncleanSetNumRows(self.n)
        if self.n:
            vd.modifyArrayHandle(0).copyDataFrom(bytes(self.buf))
        tris = GeomTriangles(Geom.UHStatic)
        tris.addNextVertices(self.n)
        g = Geom(vd)
        g.addPrimitive(tris)
        gn = GeomNode(name)
        gn.addGeom(g)
        return parent.attachNewNode(gn)


NLIGHTS = 8

LIT_V = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
uniform mat4 p3d_ModelMatrix;
uniform mat4 shadow_mat;
uniform float time;
uniform float sway;
attribute vec4 p3d_Vertex;
attribute vec3 p3d_Normal;
attribute vec4 p3d_Color;
varying vec3 wpos; varying vec3 wnor; varying vec4 vcol; varying vec3 spos;
void main() {
  vec4 v = p3d_Vertex;
  vcol = p3d_Color;
  if (sway > 0.0) {
    float w = (1.0 - p3d_Color.a) * sway;
    v.x += sin(time * 1.7 + v.x * 0.35 + v.y * 0.2) * w;
    v.y += cos(time * 1.3 + v.y * 0.4) * w * 0.6;
    vcol.a = 1.0;
  }
  gl_Position = p3d_ModelViewProjectionMatrix * v;
  wpos = (p3d_ModelMatrix * v).xyz;
  wnor = mat3(p3d_ModelMatrix) * p3d_Normal;
  vec4 s = shadow_mat * vec4(wpos + normalize(wnor) * 0.06, 1.0);
  spos = s.xyz * 0.5 + 0.5;
}
"""
LIT_F = """
#version 120
uniform vec4 p3d_ColorScale;
uniform sampler2DShadow shadow_tex;
uniform vec3 sun_dir; uniform vec3 sun_col; uniform vec3 sky_amb; uniform vec3 gnd_amb;
uniform vec3 fog_col; uniform vec3 cam_pos; uniform float fog_k;
uniform vec4 pl_pos[%d]; uniform vec4 pl_col[%d];
varying vec3 wpos; varying vec3 wnor; varying vec4 vcol; varying vec3 spos;
float shade() {
  if (spos.x < 0.01 || spos.x > 0.99 || spos.y < 0.01 || spos.y > 0.99 || spos.z > 1.0) return 1.0;
  float t = 1.0 / 2048.0, z = spos.z - 0.0012, s = 0.0;
  for (int i = -1; i <= 1; i++) for (int j = -1; j <= 1; j++)
    s += shadow2D(shadow_tex, vec3(spos.xy + vec2(i, j) * t, z)).r;
  vec2 q = abs(spos.xy - 0.5) * 2.0;
  return mix(s / 9.0, 1.0, smoothstep(0.85, 0.98, max(q.x, q.y)));
}
void main() {
  vec3 n = normalize(wnor);
  vec3 base = pow(vcol.rgb * p3d_ColorScale.rgb, vec3(2.2));
  vec3 L = mix(gnd_amb, sky_amb, n.z * 0.5 + 0.5);
  float d = dot(n, sun_dir);
  if (d > 0.0) L += sun_col * d * shade();
  for (int i = 0; i < %d; i++) {
    vec3 v = pl_pos[i].xyz - wpos;
    float r = pl_pos[i].w, q = dot(v, v);
    if (q < r * r) {
      float w = 1.0 - q / (r * r);
      L += pl_col[i].rgb * w * w * (0.35 + 0.65 * max(dot(n, v / sqrt(q + 0.0001)), 0.0)) / (1.0 + q * 0.12);
    }
  }
  float e = 1.0 - vcol.a;
  vec3 c = base * L * (1.0 - e) + base * e * 2.2;
  float dist = length(cam_pos - wpos);
  float f = 1.0 - exp(-pow(dist * 0.0068 * fog_k, 2.0));
  c = c * (2.51 * c + 0.03) / (c * (2.43 * c + 0.59) + 0.14);
  c = pow(clamp(c, 0.0, 1.0), vec3(1.0 / 2.2));
  gl_FragColor = vec4(mix(c, fog_col, f), p3d_ColorScale.a);
}
""" % (NLIGHTS, NLIGHTS, NLIGHTS)

DEPTH_V = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
attribute vec4 p3d_Vertex;
void main() { gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex; }
"""
DEPTH_F = """
#version 120
void main() { gl_FragColor = vec4(1.0); }
"""

SKY_V = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
attribute vec4 p3d_Vertex;
varying vec3 dir;
void main() { dir = p3d_Vertex.xyz; gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex; }
"""
NOISE = """
float hash(vec2 p) { return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
}
"""
SKY_F = """
#version 120
uniform vec3 zenith; uniform vec3 fog_col; uniform vec3 real_sun; uniform float night; uniform float time; uniform float clouds;
varying vec3 dir;
""" + NOISE + """
void main() {
  vec3 d = normalize(dir);
  vec3 c = mix(fog_col, zenith, pow(clamp(d.z, 0.0, 1.0), 0.55));
  float s = max(dot(d, real_sun), 0.0);
  c += vec3(1.0, 0.75, 0.45) * (pow(s, 12.0) * 0.18 + pow(s, 900.0) * 2.0) * (1.0 - night);
  float m = max(dot(d, -real_sun), 0.0);
  c += vec3(0.85, 0.9, 1.0) * (smoothstep(0.9990, 0.9994, m) + pow(m, 60.0) * 0.12) * night;
  if (d.z > 0.0) {
    vec2 g = d.xy / (d.z + 0.35) * 90.0;
    float st = step(0.994, hash(floor(g))) * smoothstep(0.45, 0.1, length(fract(g) - 0.5));
    c += st * night * smoothstep(0.02, 0.25, d.z);
    vec2 p = d.xy / (d.z + 0.12) * 1.6 + time * 0.012;
    float n = noise(p) * 0.5 + noise(p * 2.1) * 0.27 + noise(p * 4.3) * 0.15 + noise(p * 8.7) * 0.08;
    float k = smoothstep(0.52, 0.75, n) * smoothstep(0.02, 0.3, d.z) * clouds;
    c = mix(c, mix(vec3(1.0), vec3(0.10, 0.12, 0.2), night), k * 0.75);
  }
  gl_FragColor = vec4(c, 1.0);
}
"""
WATER_V = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix; uniform mat4 p3d_ModelMatrix;
attribute vec4 p3d_Vertex;
varying vec3 wpos;
void main() { wpos = (p3d_ModelMatrix * p3d_Vertex).xyz; gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex; }
"""
WATER_F = """
#version 120
uniform vec3 zenith; uniform vec3 fog_col; uniform vec3 sun_dir; uniform vec3 sun_col; uniform vec3 cam_pos;
uniform float time;
varying vec3 wpos;
""" + NOISE + """
float hgt(vec2 p) { return noise(p * 0.7 + time * 0.35) + 0.5 * noise(p * 1.7 - time * 0.5); }
void main() {
  vec2 p = wpos.xy; float e = 0.12, h = hgt(p);
  vec3 n = normalize(vec3((h - hgt(p + vec2(e, 0))) * 0.9, (h - hgt(p + vec2(0, e))) * 0.9, 1.0));
  vec3 v = normalize(cam_pos - wpos);
  float fr = 0.06 + 0.94 * pow(1.0 - max(dot(n, v), 0.0), 4.0);
  vec3 tint = wpos.y > 1900.0 ? vec3(0.30, 0.13, 0.05) : wpos.x < -40.0 ? vec3(0.13, 0.20, 0.07) : wpos.x > 170.0 ? vec3(0.03, 0.46, 0.52) : vec3(0.05, 0.34, 0.42);
  vec3 body = tint * (0.25 + 0.75 * clamp(sun_col.g, 0.0, 1.0));
  vec3 c = mix(body, mix(fog_col, zenith, 0.4), fr);
  c += sun_col * pow(max(dot(n, normalize(v + sun_dir)), 0.0), 180.0) * 0.8;
  float f = 1.0 - exp(-pow(length(cam_pos - wpos) * 0.0068, 2.0));
  gl_FragColor = vec4(mix(c, fog_col, f), mix(0.72, 0.97, fr));
}
"""
FX_V = """
#version 120
uniform mat4 p3d_ModelViewProjectionMatrix;
attribute vec4 p3d_Vertex; attribute vec4 p3d_Color; attribute vec2 p3d_MultiTexCoord0;
varying vec4 col; varying vec2 uv;
void main() { col = p3d_Color; uv = p3d_MultiTexCoord0; gl_Position = p3d_ModelViewProjectionMatrix * p3d_Vertex; }
"""
FX_F = """
#version 120
varying vec4 col; varying vec2 uv;
void main() {
  float r = length(uv);
  float a = smoothstep(1.0, 0.0, r); a = a * a + 0.7 * smoothstep(0.35, 0.15, r);
  gl_FragColor = vec4(col.rgb * col.a * a, 1.0);
}
"""


def make_shader(v, f):
    s = Shader.make(Shader.SL_GLSL, v.strip(), f.strip())
    if not s:
        raise RuntimeError("shader failed to compile")
    return s


class Particles:
    """Every glowing particle is drawn from one buffer that is rebuilt each frame."""
    MAX = 900

    def __init__(self, parent):
        self.items = []
        self.glows = []          # one-frame sprites: (pos, colour, size, alpha)
        vd = GeomVertexData("fx", GeomVertexFormat.getV3c4t2(), Geom.UHDynamic)
        vd.setNumRows(self.MAX * 4)
        t = GeomTriangles(Geom.UHStatic)
        for i in range(0, self.MAX * 4, 4):
            t.addVertices(i, i + 1, i + 2)
            t.addVertices(i, i + 2, i + 3)
        g = Geom(vd)
        g.addPrimitive(t)
        gn = GeomNode("fx")
        gn.addGeom(g)
        gn.setBounds(OmniBoundingVolume())
        gn.setFinal(True)
        self.gn = gn
        self.size = self.MAX * 4 * 24
        self.np = np = parent.attachNewNode(gn)
        np.setShader(make_shader(FX_V, FX_F))
        np.setAttrib(ColorBlendAttrib.make(ColorBlendAttrib.MAdd, ColorBlendAttrib.OOne, ColorBlendAttrib.OOne))
        np.setDepthWrite(False)
        np.setTwoSided(True)
        np.setBin("fixed", 20)

    def emit(self, pos, vel, col, size=0.15, life=0.7, grav=0.0, end=0.0):
        if len(self.items) < self.MAX - 80:
            self.items.append([pos[0], pos[1], pos[2], vel[0], vel[1], vel[2],
                               col, size, end, life, life, grav])

    def burst(self, pos, col, n=24, speed=4.0, size=0.2, life=0.7, grav=-5.0):
        for _ in range(n):
            v = Vec3(random.gauss(0, 1), random.gauss(0, 1), random.gauss(0, 1))
            v.normalize()
            v *= speed * random.uniform(0.3, 1)
            self.emit(pos, v, col, size * random.uniform(0.6, 1.3), life * random.uniform(0.6, 1.2), grav)

    def glow(self, pos, col, size, alpha=0.5):
        self.glows.append((pos, col, size, alpha))

    def update(self, dt, right, up):
        out = bytearray()
        pack = struct.pack
        rx, ry, rz = right
        ux, uy, uz = up

        def quad(x, y, z, s, col, a):
            c = [max(0, min(255, int(col[i] * 255))) for i in (0, 1, 2)] + [max(0, min(255, int(a * 255)))]
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                out.extend(pack("<3f4B2f", x + (rx * sx + ux * sy) * s, y + (ry * sx + uy * sy) * s,
                                z + (rz * sx + uz * sy) * s, *c, sx, sy))
        keep = []
        for p in self.items:
            p[9] -= dt
            if p[9] <= 0:
                continue
            p[5] += p[11] * dt
            p[0] += p[3] * dt; p[1] += p[4] * dt; p[2] += p[5] * dt
            t = p[9] / p[10]
            quad(p[0], p[1], p[2], p[8] + (p[7] - p[8]) * t, p[6], min(1, t * 1.6))
            keep.append(p)
        self.items = keep
        for pos, col, s, a in self.glows[:self.MAX - len(keep)]:
            quad(pos[0], pos[1], pos[2], s, col, a)
        self.glows = []
        out.extend(bytes(self.size - len(out)))
        self.gn.modifyGeom(0).modifyVertexData().modifyArrayHandle(0).copyDataFrom(bytes(out))


# ---------------------------------------------------------------- sounds
def _tones(notes, dur, step, vol=0.3, decay=5.0):
    def f(t):
        s = 0.0
        for i, n in enumerate(notes):
            u = t - i * step
            if u > 0:
                s += (math.sin(6.2832 * n * u) + 0.3 * math.sin(12.566 * n * u)) * math.exp(-decay * u)
        return s * vol
    return dur, f


def _whoosh(dur, lo, hi, vol):
    st = {"y": 0.0}
    def f(t):
        k = t / dur
        a = min(1, (lo + (hi - lo) * k) / 3500)
        st["y"] += a * (random.uniform(-1, 1) - st["y"])
        return st["y"] * vol * math.sin(math.pi * min(1, k * 1.02)) ** 0.7
    return dur, f


SOUNDS = {
    "water": lambda: _whoosh(0.35, 500, 1500, 0.8),
    "fire": lambda: _whoosh(0.45, 1200, 250, 1.3),
    "wind": lambda: _whoosh(0.7, 300, 1800, 0.9),
    "earth": lambda: _whoosh(0.4, 500, 80, 2.2),
    "zap": lambda: (0.3, lambda t: math.copysign(0.25, math.sin(6.28 * (900 - 2200 * t) * t + 8 * random.random())) * (1 - t / 0.3)),
    "chime": lambda: _tones([880, 1318], 0.6, 0.06, 0.22, 7),
    "pickup": lambda: _tones([660, 990], 0.35, 0.05, 0.25, 10),
    "brew": lambda: _tones([523, 659, 784, 1046, 1318], 1.8, 0.13, 0.17, 3),
    "fizzle": lambda: _tones([220, 185, 146], 0.8, 0.14, 0.3, 6),
    "pop": lambda: (0.16, lambda t: 0.5 * math.sin(6.28 * (260 + 2600 * t) * t) * (1 - t / 0.16)),
    "blink": lambda: (0.4, lambda t: 0.35 * math.sin(6.28 * (700 - 900 * t) * t) * math.sin(math.pi * t / 0.4)),
    "music": lambda: _tones([523, 659, 784, 659, 880, 1046], 1.6, 0.16, 0.2, 5),
    "click": lambda: _tones([1200], 0.08, 0, 0.2, 40),
}


def build_sounds(folder):
    os.makedirs(folder, exist_ok=True)
    for name, mk in SOUNDS.items():
        path = os.path.join(folder, name + ".wav")
        if os.path.exists(path):
            continue
        dur, f = mk()
        data = array("h", (int(32000 * max(-1, min(1, f(i / 22050)))) for i in range(int(dur * 22050))))
        with wave.open(path, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050)
            w.writeframes(data.tobytes())
