"""The open world: terrain, biomes, the modern house, and things to gather."""
import math, random, struct
from panda3d.core import TextNode, TransparencyAttrib, Vec3
from engine import Mesh
from data import HANDS

HALF = 340          # terrain reaches from -HALF to HALF
CELL = 2.5
N = int(2 * HALF / CELL)
EDGE = 300          # the player cannot walk past this radius
LAKE = (95, 0, 46)
FLOOR = 2.15        # height of the house floor
POT = Vec3(0.6, 2.0, FLOOR + 1.0)
CABINET = Vec3(4.3, 5.3, FLOOR + 1.6)
BOOK = Vec3(-2.0, 3.6, FLOOR + 1.15)
BED = Vec3(-6.6, 4.2, FLOOR + 0.6)
DOOR = Vec3(0, -6, FLOOR + 1.2)
ISLES = [(48, 48, 3.0, 9.0), (57, 57, 2.8, 14.0), (66, 63, 2.8, 19.0), (80, 74, 8.0, 23.0)]


def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def _hash(i, j):
    n = (i * 374761393 + j * 668265263) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return ((n ^ (n >> 16)) & 0xFFFF) / 65535.0


def noise(x, y):
    i, j = math.floor(x), math.floor(y)
    u, v = x - i, y - j
    u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
    a = _hash(i, j) * (1 - u) + _hash(i + 1, j) * u
    b = _hash(i, j + 1) * (1 - u) + _hash(i + 1, j + 1) * u
    return a * (1 - v) + b * v


# Outer biomes fill compass slices beyond the original map: (name, from, to) in degrees,
# where 0 is east and 90 is north.
OUTER = [("coast", -34, 34), ("snow", 34, 122), ("cherry", 122, 162), ("mushroom", 162, 204),
         ("swamp", 204, 244), ("volcano", 244, 296), ("desert", 296, 326)]
VOLCANO = (0, -232)
PYRAMID = (190, -175, 3.0)
SEA_ISLES = [(262, -38, 15), (272, 28, 17)]
# Lava pools: x, y, radius, surface height
LAVA = [(0, -232, 11, 27.0), (-42, -192, 7, 3.2), (44, -186, 6, 3.2), (55, -238, 8, 3.2), (-58, -240, 7, 3.2)]


# Realms are separate little worlds reached by portal: centre x, centre y, radius.
REALMS = {"main": (0, 0, EDGE), "cave": (0, 1200, 78), "moon": (0, 1700, 88), "candy": (0, 2200, 88)}
PORTALS = [("cave", -15.5, -7, "Crystal Caverns", (.65, .45, 1)), ("moon", -17.5, 0, "The Moon", (.75, .8, 1)),
           ("candy", -15.5, 7, "Candy Land", (1, .5, .7))]
BOSS = (0, 2252)
CRATERS = [(22, 1722, 14), (-30, 1690, 18), (8, 1652, 12), (-18, 1748, 13), (50, 1688, 15), (45, 1752, 10), (-62, 1728, 11)]


def realm_of(y):
    return "main" if y < 700 else "cave" if y < 1450 else "moon" if y < 1950 else "candy"


def from_centre(x, y):
    """Distance from the middle of whichever realm this point is in."""
    c = REALMS[realm_of(y)]
    return math.hypot(x - c[0], y - c[1])


def realm_height(x, y):
    k, d = realm_of(y), from_centre(x, y)
    R = REALMS[k][2]
    if k == "cave":
        h = 1 + 5 * noise(x * .05, y * .05) + 1.5 * noise(x * .15, y * .15)
    elif k == "moon":
        h = 2 + 5 * noise(x * .03, y * .03) + noise(x * .12, y * .12)
        for cx, cy, r in CRATERS:
            q = math.hypot(x - cx, y - cy) / r
            if q < 1.5: h += r * .22 * (smooth((1.5 - q) / .5) if q > 1 else 1 - 2.1 * smooth((1 - q) / .7))
    else:
        h = 1.6 + 3.5 * noise(x * .045, y * .045)
        q = math.hypot(x - 42, y - 2185)
        h += (-3 - h) * smooth((24 - q) / 9)
        q = math.hypot(x - BOSS[0], y - BOSS[1])
        h += (2.5 - h) * smooth((27 - q) / 8)
    h += (3 - h) * smooth((13 - d) / 6)
    return h + smooth((d - R + 6) / 14) * (24 if k == "cave" else 14)


def cave_ceiling(x, y):
    d = from_centre(x, y)
    return 13 + 8 * noise(x * .06 + 50, y * .06) - 3 * noise(x * .2, y * .2) - 9 * smooth((d - 50) / 35)


def slice_weight(x, y, a0, a1):
    """1 inside a compass slice, fading to 0 across its borders."""
    d = (math.degrees(math.atan2(y, x)) - (a0 + a1) / 2 + 180) % 360 - 180
    return smooth(((a1 - a0) / 2 - abs(d)) / 8 + .5)


def raw_height(x, y):
    r = math.hypot(x, y)
    h = 2.0 + (noise(x * .03, y * .03) - .5) * 3.4 + (noise(x * .09 + 40, y * .09) - .5) * 1.1
    out = smooth((r - 142) / 26)
    s = smooth((y - 50) / 60)
    if out: s *= 1 - out * (1 - slice_weight(x, y, 34, 122))
    if s:
        h += s * (6 + 16 * noise(x * .035 + 9, y * .035))
    b = smooth((-y - 55) / 12) * (1 - out)
    if b:
        m = noise(x * .048 + y * .027 + 77, y * .048 - x * .027) * 4
        h += b * (math.floor(m) + smooth((m % 1) * 2.5 - .8)) * 2.3
    h = max(h, 0.9)
    if out:
        w = out * slice_weight(x, y, 122, 162)
        if w: h += w * 5 * noise(x * .025 + 3, y * .025)
        w = out * slice_weight(x, y, 162, 204)
        if w: h += w * 4 * noise(x * .04 + 13, y * .04)
        w = out * slice_weight(x, y, 204, 244)
        if w: h += (max(-.5, -.95 + 2.6 * noise(x * .07 + 31, y * .07)) - h) * w
        w = out * slice_weight(x, y, 244, 296)
        if w: h += (4 + 1.5 * noise(x * .08, y * .08) - h) * w
        w = out * slice_weight(x, y, 296, 326)
        if w: h += w * (1.5 + 2.6 * (math.sin(x * .07 + y * .05 + 5 * noise(x * .02, y * .02)) + 1))
        w = slice_weight(x, y, -34, 34) * smooth((r - 200) / 45)
        if w: h += (-6 - h) * w
    d = math.hypot(x - LAKE[0], y - LAKE[1])
    if d < LAKE[2] + 6:
        h += (-5.5 - h) * smooth((LAKE[2] + 6 - d) / 16)
        h += (2.4 - h) * smooth((13 - d) / 7)
    for ix, iy, ir in SEA_ISLES:
        d = math.hypot(x - ix, y - iy)
        if d < ir + 4: h += (2.2 - h) * smooth((ir + 4 - d) / 9)
    d = math.hypot(x - VOLCANO[0], y - VOLCANO[1])
    if d < 52: h += 32 * smooth((52 - d) / 40) - 11 * smooth((17 - d) / 6)
    for lx, ly, lr, lz in LAVA:
        d = math.hypot(x - lx, y - ly)
        if d < lr + 5: h += (lz - 1.2 - h) * smooth((lr + 5 - d) / 6)
    d = max(abs(x - PYRAMID[0]), abs(y - PYRAMID[1]))
    if d < 30: h += (PYRAMID[2] - h) * smooth((30 - d) / 9)
    h += (2.0 - h) * smooth((32 - r) / 12)
    if r > EDGE - 6:
        w = 1 - slice_weight(x, y, -38, 38)
        h += w * smooth((r - EDGE + 6) / 25) * (22 + 12 * noise(x * .05, y * .05))
    return h


def biome(x, y):
    if y > 700: return realm_of(y)
    w = (noise(x * .06 + 5, y * .06) - .5) * 14
    r = math.hypot(x, y)
    if r > 152 + w:
        a = math.degrees(math.atan2(y, x)) + w * .5
        for name, a0, a1 in OUTER:
            if (a - a0) % 360 < a1 - a0: return name
    if math.hypot(x - LAKE[0], y - LAKE[1]) < LAKE[2] + 9: return "lake"
    if y > 66 + w: return "snow"
    if y < -58 + w: return "bad"
    if x < -50 + w: return "forest"
    return "meadow"


GROUND = {"snow": (.90, .93, .98), "bad": (.76, .42, .24), "forest": (.20, .37, .16),
          "meadow": (.31, .47, .19), "lake": (.35, .47, .22), "coast": (.40, .56, .24),
          "cherry": (.45, .55, .30), "mushroom": (.22, .33, .34), "swamp": (.26, .30, .15),
          "volcano": (.17, .15, .17), "desert": (.88, .70, .42),
          "cave": (.27, .22, .36), "moon": (.60, .60, .64), "candy": (.98, .68, .78)}
BIOME_NAMES = {"snow": "Snowy Peaks", "bad": "Badlands", "forest": "Pine Forest", "meadow": "Home Meadow",
               "lake": "Ice Pearl Lake", "coast": "Tropical Coast", "cherry": "Cherry Grove",
               "mushroom": "Mushroom Hollow", "swamp": "Gloomy Swamp", "volcano": "The Volcano",
               "desert": "Golden Desert", "cave": "Crystal Caverns", "moon": "The Moon", "candy": "Candy Land"}


class Col:
    """Solid box (r is None) or upright cylinder."""
    __slots__ = ("x0", "y0", "x1", "y1", "z0", "z1", "r", "x", "y")

    def __init__(s, x0, y0, z0, x1, y1, z1, r=None):
        s.x0, s.y0, s.z0, s.x1, s.y1, s.z1, s.r = x0, y0, z0, x1, y1, z1, r
        s.x, s.y = (x0 + x1) / 2, (y0 + y1) / 2

    def push(s, x, y, rad):
        """Return a corrected (x, y) if a circle overlaps this shape, else None."""
        if s.r is not None:
            dx, dy = x - s.x, y - s.y
            d, m = math.hypot(dx, dy), s.r + rad
            if d >= m: return None
            if d < 1e-5: return s.x + m, y
            return s.x + dx / d * m, s.y + dy / d * m
        cx, cy = max(s.x0, min(x, s.x1)), max(s.y0, min(y, s.y1))
        dx, dy = x - cx, y - cy
        d = math.hypot(dx, dy)
        if d >= rad: return None
        if d > 1e-5: return cx + dx / d * rad, cy + dy / d * rad
        o = [(x - s.x0, (s.x0 - rad, y)), (s.x1 - x, (s.x1 + rad, y)),
             (y - s.y0, (x, s.y0 - rad)), (s.y1 - y, (x, s.y1 + rad))]
        return min(o)[1]


def ingredient_mesh(m, kind, rng):
    """Adds a gatherable plant or gem at the mesh's current transform."""
    g = (.20, .48, .16)
    if kind == "sunpetal":
        m.cyl(0, 0, 0, .025, .02, .6, 5, g)
        for i in range(8):
            a = i * math.pi / 4
            c, s = math.cos(a), math.sin(a)
            m.face(((0, 0, .6), (c * .2 + s * .09, s * .2 - c * .09, .66), (c * .34, s * .34, .72),
                    (c * .2 - s * .09, s * .2 + c * .09, .66)), (1, .76, .1), .25)
            m.face(((0, 0, .59), (c * .2 - s * .09, s * .2 + c * .09, .65), (c * .34, s * .34, .71),
                    (c * .2 + s * .09, s * .2 - c * .09, .65)), (.9, .6, .1), .15)
        m.ball(0, 0, .64, .1, .1, .07, 7, (.45, .22, .05))
    elif kind == "feather":
        for i in range(5):
            a = i * 1.257
            c, s = math.cos(a), math.sin(a)
            p = [(c * .05, s * .05, 0), (c * .2 - s * .08, s * .2 + c * .08, .5), (c * .36, s * .36, .95),
                 (c * .2 + s * .08, s * .2 - c * .08, .5)]
            m.face(p, (.80, .96, .93), .2).face(p[::-1], (.62, .85, .84), .2)
    elif kind == "glowcap":
        for x, y, k in ((0, 0, 1), (.24, .1, .65), (-.14, .2, .5)):
            m.cyl(x, y, 0, .06 * k, .045 * k, .34 * k, 6, (.88, .86, .76))
            m.cyl(x, y, .3 * k, .23 * k, .05 * k, .2 * k, 9, (.12, .75, .62), .7)
    elif kind == "dewbloom":
        m.cyl(0, 0, 0, .03, .02, .45, 5, g)
        m.ball(0, 0, .6, .17, .17, .2, 8, (.28, .52, 1), .45)
        for i in range(5):
            a = i * 1.257
            m.ball(math.cos(a) * .2, math.sin(a) * .2, .46, .1, .1, .05, 5, (.6, .8, 1), .1)
    elif kind == "ember":
        for i in range(5):
            a = i * 1.257
            m.cyl(math.cos(a) * .1, math.sin(a) * .1, 0, .09, .01, .3 + .13 * (i % 3), 5, (1, .3, .05), .6)
        m.ball(0, 0, .06, .24, .24, .14, 7, (.3, .1, .06))
    elif kind == "frostlily":
        for i in range(6):
            a = i * math.pi / 3
            c, s = math.cos(a), math.sin(a)
            p = [(0, 0, .12), (c * .22 + s * .1, s * .22 - c * .1, .3), (c * .36, s * .36, .5),
                 (c * .22 - s * .1, s * .22 + c * .1, .3)]
            m.face(p, (.45, .74, 1), .3).face(p[::-1], (.4, .62, .95), .2)
        m.ball(0, 0, .26, .08, .08, .12, 6, (1, 1, .85), .7)
    elif kind == "crystal":
        for x, y, h, r in ((0, 0, .75, .13), (.18, .06, .5, .09), (-.13, .13, .42, .08), (.02, -.18, .36, .08)):
            m.cyl(x, y, 0, r * .7, r, h * .7, 6, (.65, .28, .95), .35)
            m.cyl(x, y, h * .7, r, 0, h * .3, 6, (.85, .55, 1), .45)
    elif kind == "moonpearl":
        m.ball(0, 0, .1, .34, .28, .1, 9, (.75, .62, .68))
        m.ball(0, 0, .3, .17, .17, .17, 10, (.95, .95, 1), .55)
    elif kind == "cloudfruit":
        m.cyl(0, 0, 0, .05, .03, .9, 5, (.72, .6, .66))
        for x, y, z in ((.18, 0, .75), (-.13, .13, .9), (-.05, -.18, .65)):
            m.ball(x, y, z, .15, .15, .14, 7, (1, .62, .8), .3)
        m.ball(0, 0, 1.08, .32, .32, .16, 7, (.98, .98, 1), .15)
    elif kind == "starfrag":
        p = []
        for i in range(10):
            a = i * math.pi / 5 + math.pi / 2
            r = .36 if i % 2 == 0 else .15
            p.append((math.cos(a) * r, 0, .75 + math.sin(a) * r))
        for i in range(10):
            j = (i + 1) % 10
            m.face((p[i], p[j], (0, -.1, .75)), (1, .9, .35), .8)
            m.face((p[j], p[i], (0, .1, .75)), (1, .9, .35), .8)
    elif kind == "goo":
        m.ball(0, 0, .13, .25, .25, .15, 8, (.42, .85, .25), .25)
        m.ball(.2, .12, .06, .1, .1, .07, 6, (.42, .85, .25), .25)
    elif kind == "sporecap":
        m.cyl(0, 0, 0, .09, .06, .5, 7, (.88, .84, .80)).cyl(0, 0, .4, .34, .08, .3, 10, (.62, .18, .75), .35)
        for i in range(5):
            a = i * 1.257
            m.ball(math.cos(a) * .22, math.sin(a) * .22, .53, .05, .05, .04, 5, (1, .8, 1), .8)
    elif kind == "blossom":
        m.cyl(0, 0, 0, .04, .02, .7, 5, (.36, .22, .20))
        for x, y, z in ((0, 0, .75), (.17, .06, .55), (-.12, .14, .48)):
            for i in range(5):
                a = i * 1.257
                m.ball(x + math.cos(a) * .09, y + math.sin(a) * .09, z, .075, .075, .04, 5, (1, .62, .78), .2)
            m.ball(x, y, z + .02, .04, .04, .04, 5, (1, .9, .4), .5)
    elif kind == "boglily":
        m.cyl(0, 0, .02, .42, .45, .05, 11, (.22, .42, .16))
        for k, (n, rr, z) in enumerate(((7, .24, .2), (5, .13, .3))):
            for i in range(n):
                a = i * 6.283 / n + k * .4
                c, q = math.cos(a), math.sin(a)
                p = [(0, 0, .08), (c * rr * .7 + q * .07, q * rr * .7 - c * .07, z * .7), (c * rr, q * rr, z + .14),
                     (c * rr * .7 - q * .07, q * rr * .7 + c * .07, z * .7)]
                m.face(p, (.80, .95, .45), .3).face(p[::-1], (.62, .8, .35), .15)
        m.ball(0, 0, .18, .07, .07, .1, 6, (1, .85, .3), .5)
    elif kind == "scarab":
        m.ball(0, 0, .3, .2, .28, .14, 8, (.95, .66, .08), .3).ball(0, .27, .3, .11, .09, .09, 6, (.10, .35, .45))
        m.box(-.012, -.27, .3, .012, .2, .45, (.10, .35, .45))
        for q in (-1, 1):
            for y in (-.15, 0, .15): m.box(min(0, q * .32), y, .2, max(0, q * .32), y + .03, .24, (.10, .35, .45))
    elif kind == "fireopal":
        m.ball(0, 0, .08, .3, .3, .14, 7, (.14, .12, .14))
        m.cyl(0, 0, .12, .08, .22, .2, 7, (1, .35, .1), .6).cyl(0, 0, .32, .22, .1, .14, 7, (1, .65, .3), .7)
    elif kind == "seashell":
        for i in range(7):
            a = math.radians(-66 + i * 22)
            c, q, c1, q1 = math.sin(a - .19), math.cos(a - .19), math.sin(a + .19), math.cos(a + .19)
            p = [(0, 0, .05), (c * .4, .05, .05 + q * .42), (c1 * .4, .05, .05 + q1 * .42)]
            col = (1, .80, .70) if i % 2 else (1, .93, .85)
            m.face(p, col, .15).face(p[::-1], col, .15)
    elif kind == "obsidian":
        m.cyl(0, 0, .1, .02, .24, .35, 5, (.16, .10, .22), .1).cyl(0, 0, .45, .24, .02, .3, 5, (.24, .14, .34), .15)
        m.ball(0, -.12, .45, .1, .16, .12, 6, (.8, .3, 1), .8)
    elif kind == "siren":
        m.ball(0, 0, .45, .2, .2, .2, 11, (.55, 1, .9), .55)
        for i in range(6):
            a = i * 1.047
            m.ball(math.cos(a) * .32, math.sin(a) * .32, .45 + math.sin(a * 2) * .06, .04, .04, .04, 5, (.8, 1, 1), .8)
    elif kind == "gear":
        for i in range(8):
            a = i * math.pi / 4
            c, q = math.cos(a), math.sin(a)
            m.box(c * .28 - .06, -.05, .55 + q * .28 - .06, c * .28 + .06, .05, .55 + q * .28 + .06, (.80, .60, .25), .1)
        for i in range(10):
            a, b2 = i * .6283, (i + 1) * .6283
            for y, w in ((-.045, 1), (.045, -1)):
                f = [(math.cos(a) * .25, y, .55 + math.sin(a) * .25), (math.cos(b2) * .25, y, .55 + math.sin(b2) * .25), (0, y, .55)]
                m.face(f[::w], (.92, .72, .34), .15)


    elif kind == "geode":
        m.ball(0, 0, .2, .3, .26, .24, 8, (.36, .33, .40), 0, .1, rng)
        for i in range(6):
            a = i * 1.047
            m.cyl(math.cos(a) * .1, math.sin(a) * .1, .32, .07, 0, .2 + .06 * (i % 3), 5, (.70, .48, 1), .55)
    elif kind == "glowmoss":
        for i in range(9):
            a, q = i * 2.4, .05 * i
            m.ball(math.cos(a) * q, math.sin(a) * q, .06, .13, .13, .09 + .02 * (i % 3), 6, (.30, .95, .50), .6)
            m.cyl(math.cos(a) * q, math.sin(a) * q, .1, .012, .008, .25, 4, (.4, .9, .5), .4).ball(math.cos(a) * q, math.sin(a) * q, .37, .04, .04, .04, 5, (.8, 1, .7), .9)
    elif kind == "echo":
        for i in range(3):
            a = i * 2.094
            m.at(math.cos(a) * .12, math.sin(a) * .12, .2, math.degrees(a), 0, 18).cyl(0, 0, 0, .06, .13, .4, 5, (.45, .85, 1), .5).cyl(0, 0, .4, .13, 0, .35, 5, (.75, .97, 1), .7)
    elif kind == "moonrock":
        m.ball(0, 0, .2, .32, .26, .24, 8, (.78, .78, .84), .1, .13, rng)
        for i in range(4): m.ball(math.cos(i * 1.6) * .22, math.sin(i * 1.6) * .18, .3, .07, .07, .05, 6, (.52, .52, .58))
    elif kind == "comet":
        m.ball(0, 0, .5, .2, .2, .2, 9, (.35, .70, 1), .7)
        for i in range(5):
            a = i * 1.257
            m.at(0, 0, .5, math.degrees(a), 0, 115).cyl(0, 0, .12, .07, 0, .5, 5, (.75, .92, 1), .6)
    elif kind == "lollipop":
        m.cyl(0, 0, 0, .025, .025, .65, 6, (1, 1, 1))
        for i in range(12):
            a0, a1 = i * .5236, (i + 1) * .5236
            c = (1, .30, .48) if i % 2 else (1, .95, .97)
            p = [(0, -.05, .85), (math.cos(a0) * .25, -.03, .85 + math.sin(a0) * .25), (math.cos(a1) * .25, -.03, .85 + math.sin(a1) * .25)]
            q = [(x, -y, z) for x, y, z in p[::-1]]
            m.face(p, c, .2).face(q, c, .2)
    elif kind == "gumdrop":
        for x, y, k, c in ((0, 0, 1, (.55, .95, .35)), (.28, .1, .7, (1, .75, .2)), (-.1, .26, .75, (.75, .45, 1))):
            m.cyl(x, y, 0, .18 * k, .12 * k, .22 * k, 9, c, .2).ball(x, y, .22 * k, .12 * k, .12 * k, .09 * k, 8, c, .25)
    elif kind == "jelly":
        m.ball(0, 0, .3, .25, .25, .25, 9, (1, .65, .92), .4)


def gate_mesh(m, gate, rng):
    if gate == "fire":        # bramble
        for _ in range(13):
            m.at(rng.uniform(-.4, .4), rng.uniform(-.4, .4), 0, rng.uniform(0, 360), rng.uniform(-50, 50), rng.uniform(-50, 50))
            m.cyl(0, 0, 0, .07, .015, rng.uniform(.9, 1.5), 4, (.22, .12, .10))
            m.cyl(0, 0, .5, .16, 0, .12, 3, (.4, .15, .13))
        m.mat = None
    elif gate == "water":     # dry sprout
        m.cyl(0, 0, 0, .04, .02, .35, 5, (.55, .42, .22))
        m.ball(0, 0, .4, .09, .09, .12, 6, (.62, .48, .26))
        m.cyl(0, 0, -.02, .5, .45, .04, 9, (.45, .32, .2))
    elif gate == "earth":     # cracked boulder
        m.ball(0, 0, .5, .95, .9, .85, 8, (.5, .4, .38), 0, .13, rng)
        for i in range(4):
            a = i * 1.57 + .3
            m.ball(math.cos(a) * .75, math.sin(a) * .75, .6, .15, .15, .25, 4, (.8, .4, 1), .7)
    elif gate == "lightning": # obelisk
        m.box(-.7, -.7, -.5, .7, .7, .3, (.25, .25, .32))
        m.cyl(0, 0, .3, .5, .3, 3.0, 4, (.17, .17, .25))
        m.cyl(0, 0, 3.3, .3, 0, .5, 4, (.8, .7, .3), .3)
    elif gate == "magma":     # obsidian lump
        for _ in range(8):
            m.at(rng.uniform(-.35, .35), rng.uniform(-.35, .35), -.1, rng.uniform(0, 360), rng.uniform(-35, 35), rng.uniform(-35, 35))
            m.cyl(0, 0, 0, .35, .22, rng.uniform(.5, 1.0), 5, (.10, .08, .14)).cyl(0, 0, .5, .24, 0, .8, 5, (.16, .11, .22))
        m.mat = None
        for i in range(5):
            m.ball(math.cos(i * 1.26) * .5, math.sin(i * 1.26) * .5, .4, .06, .06, .16, 4, (1, .35, .08), .9)
    elif gate == "music":     # sleeping giant clam
        for i in range(12):
            a0, a1 = i * .5236, (i + 1) * .5236
            k0, k1 = 1.0 + .12 * (i % 2), 1.0 + .12 * ((i + 1) % 2)
            p0, p1 = (math.cos(a0) * k0, math.sin(a0) * k0, .4), (math.cos(a1) * k1, math.sin(a1) * k1, .4)
            m.face(((0, 0, .85), p0, p1), (.85, .55, .75) if i % 2 else (.70, .42, .68), .05)
            m.face(((0, 0, -.1), p1, p0), (.65, .45, .65))
    elif gate == "crystal":   # silent echo stone
        m.cyl(0, 0, -.2, .75, .6, .35, 7, (.30, .26, .38))
        for i in range(5):
            a = i * 1.257
            m.at(math.cos(a) * .45, math.sin(a) * .45, .1, math.degrees(a), 0, -10).cyl(0, 0, 0, .16, .12, .9, 5, (.33, .40, .52)).cyl(0, 0, .9, .12, 0, .35, 5, (.45, .60, .75), .15)
        m.mat = None
    elif gate == "meteor":    # sealed moon vault
        m.cyl(0, 0, -.4, 1.15, 1.05, .7, 8, (.45, .46, .52)).ball(0, 0, .3, .95, .95, .6, 10, (.62, .64, .72))
        for i in range(8):
            a = i * .7854
            m.box(math.cos(a) * .98 - .06, math.sin(a) * .98 - .06, .05, math.cos(a) * .98 + .06, math.sin(a) * .98 + .06, .3, (.3, .7, 1), .8)
        m.cyl(0, 0, .85, .25, .2, .12, 8, (.95, .75, .3), .2)
    elif gate == "time":      # hourglass shrine
        for z in (0, 2.3): m.cyl(0, 0, z - .2, .8, .8, .3, 8, (.62, .47, .28))
        m.cyl(0, 0, .1, .5, .07, 1.1, 10, (.95, .85, .6), .2).cyl(0, 0, 1.2, .07, .5, 1.1, 10, (.7, .85, .9), .15)
        for i in range(4): m.cyl(math.cos(i * 1.571) * .65, math.sin(i * 1.571) * .65, .1, .06, .06, 2.0, 6, (.80, .62, .30))


class World:
    def __init__(self, render, noshadow):
        self.rng = rng = random.Random(7)
        self.grid = {}
        self.ice = []
        self.root = render.attachNewNode("world")
        self.noshadow = noshadow
        self.H = [[raw_height(i * CELL - HALF, j * CELL - HALF) for j in range(N + 1)] for i in range(N + 1)]
        self.RH = {}
        for k in ("cave", "moon", "candy"):
            cx, cy, _ = REALMS[k]
            self.RH[k] = [[realm_height(cx + (i - 40) * CELL, cy + (j - 40) * CELL) for j in range(81)] for i in range(81)]
        self._terrain()
        self._islands()
        self._landmarks()
        self._scatter()
        self._grass()
        self._house()
        self._realms()
        self.spots = self._spots()

    # ---------------------------------------------------------- queries
    def ground(self, x, y):
        if y > 700:
            k = realm_of(y)
            cx, cy, _ = REALMS[k]
            H, u, v = self.RH[k], max(0, min(79.999, (x - cx) / CELL + 40)), max(0, min(79.999, (y - cy) / CELL + 40))
        else:
            H, u, v = self.H, max(0, min(N - .001, (x + HALF) / CELL)), max(0, min(N - .001, (y + HALF) / CELL))
        i, j = int(u), int(v)
        u, v = u - i, v - j
        a, c = H[i][j], H[i + 1][j + 1]
        if u > v:
            b = H[i + 1][j]
            return a + (b - a) * u + (c - b) * v
        d = H[i][j + 1]
        return a + (d - a) * v + (c - d) * u

    def add_col(self, c):
        r = c.r or 0
        c0, c1 = (c.x - r, c.y - r) if c.r else (c.x0, c.y0), (c.x + r, c.y + r) if c.r else (c.x1, c.y1)
        for i in range(int((c0[0] - 1) // 6), int((c1[0] + 1) // 6) + 1):
            for j in range(int((c0[1] - 1) // 6), int((c1[1] + 1) // 6) + 1):
                self.grid.setdefault((i, j), []).append(c)
        return c

    def remove_col(self, c):
        for l in self.grid.values():
            if c in l: l.remove(c)

    def near(self, x, y):
        return self.grid.get((int(x // 6), int(y // 6)), ()) 

    def post(self, x, y, r, z0, z1):
        return self.add_col(Col(x, y, z0, x, y, z1, r))

    def solid_at(self, x, y, z):
        if z < self.ground(x, y) or (700 < y < 1450 and z > cave_ceiling(x, y)): return True
        for c in self.near(x, y):
            if c.z0 < z < c.z1 and c.push(x, y, .02): return True
        return False

    # ---------------------------------------------------------- landscape
    def _terrain(self):
        chunks, H, rnd, pack = {}, self.H, self.rng.random, struct.pack
        for i in range(N):
            x = i * CELL - HALF
            H0, H1 = H[i], H[i + 1]
            for j in range(N):
                y = j * CELL - HALF
                m = chunks.setdefault((i // 24, j // 24), Mesh())
                b = biome(x + CELL / 2, y + CELL / 2)
                h00, h10, h11, h01 = H0[j], H1[j], H1[j + 1], H0[j + 1]
                far = x * x + y * y > (EDGE + 6) ** 2
                for up in (0, 1):
                    if up: t, gx, gy = (h00, h11, h01), (h11 - h01) / CELL, (h01 - h00) / CELL
                    else: t, gx, gy = (h00, h10, h11), (h10 - h00) / CELL, (h11 - h10) / CELL
                    z, col = (t[0] + t[1] + t[2]) / 3, GROUND[b]
                    steep = max(t) - min(t)
                    if b in ("lake", "coast") and z < 1.5: col = (.85, .76, .52)
                    elif b == "bad": col = ((.80, .47, .27), (.72, .36, .21), (.86, .56, .34))[int(z / 2.3) % 3]
                    elif b == "swamp" and z < .5: col = (.20, .19, .11)
                    elif b == "volcano" and z > 22: col = (.30, .15, .13)
                    if steep > 2.6 and b not in ("bad", "volcano", "desert"): col = (.46, .45, .47)
                    if far and b not in ("snow", "coast", "volcano", "desert"): col = (.42, .45, .42)
                    k = (.93 + .13 * rnd()) * 255
                    l = 1 / math.sqrt(gx * gx + gy * gy + 1)
                    tail = pack("<3f4B", -gx * l, -gy * l, l, min(255, int(col[0] * k)), min(255, int(col[1] * k)), min(255, int(col[2] * k)), 255)
                    x1, y1 = x + CELL, y + CELL
                    if up: m.buf += pack("<3f", x, y, t[0]) + tail + pack("<3f", x1, y1, t[1]) + tail + pack("<3f", x, y1, t[2]) + tail
                    else: m.buf += pack("<3f", x, y, t[0]) + tail + pack("<3f", x1, y, t[1]) + tail + pack("<3f", x1, y1, t[2]) + tail
                    m.n += 3
        for m in chunks.values():
            m.node(self.root, "terrain")

    def _landmarks(self):
        m, rng = Mesh(), self.rng
        # lava
        for x, y, r, z in LAVA:
            R = r + 3
            q = .8                      # small tiles, dark crust with bright cracks
            n = int(R / q) + 1
            for i in range(-n, n):
                for j in range(-n, n):
                    if math.hypot(i + .5, j + .5) * q > R: continue
                    u, v = x + i * q, y + j * q
                    c = 1 - min(1, abs(noise(u * .55, v * .55) - .5) * 4)
                    m.face(((u, v, z), (u + q, v, z), (u + q, v + q, z), (u, v + q, z)),
                           (.45 + .55 * c, .07 + .45 * c * c, .03 + .08 * c), .85, normal=(0, 0, 1))
        # stepped pyramid, climbable to the shrine on top
        px, py, pz = PYRAMID
        for i in range(14):
            w, z0, z1 = 16 - i * 1.0, pz + i * .45, pz + (i + 1) * .45
            c = .94 + .06 * (i % 2)
            m.box(px - w, py - w, z0 - (1 if i == 0 else 0), px + w, py + w, z1, (.90 * c, .72 * c, .42 * c))
            self.add_col(Col(px - w, py - w, pz - 1, px + w, py + w, z1))
        # ruined columns around it
        for i in range(10):
            a = i * .628
            x, y = px + math.cos(a) * 27, py + math.sin(a) * 27
            z, h = self.ground(x, y), rng.uniform(1.2, 5)
            m.cyl(x, y, z - .5, .75, .75, .8, 8, (.80, .64, .40)).cyl(x, y, z, .55, .5, h, 9, (.88, .72, .48))
            self.post(x, y, .6, z - .5, z + h)
        # torii gates mark the way into the cherry grove
        for r in (166, 200, 234):
            a = math.radians(142)
            x, y = math.cos(a) * r, math.sin(a) * r
            z = self.ground(x, y) - .3
            m.at(x, y, z, 52)
            red = (.80, .16, .12)
            for q in (-2.2, 2.2):
                m.cyl(q, 0, 0, .24, .2, 4.6, 9, red)
                wx, wy = x + math.cos(math.radians(52)) * q, y + math.sin(math.radians(52)) * q
                self.post(wx, wy, .25, z, z + 4.6)
            m.box(-3.1, -.2, 4.5, 3.1, .2, 4.9, red).box(-3.4, -.28, 4.9, 3.4, .28, 5.1, (.12, .1, .12)).box(-2.5, -.12, 3.6, 2.5, .12, 3.9, red)
            m.mat = None
        m.node(self.root, "landmarks")

    def _realms(self):
        rng = self.rng
        self.glow_spots = []        # cave crystals that light their surroundings
        for k, H in self.RH.items():
            cx, cy, R = REALMS[k]
            chunks = {}
            for i in range(80):
                for j in range(80):
                    x, y = cx + (i - 40) * CELL, cy + (j - 40) * CELL
                    if from_centre(x, y) > R + 14: continue
                    m = chunks.setdefault((i // 27, j // 27), Mesh())
                    a, b, c, d = (x, y, H[i][j]), (x + CELL, y, H[i + 1][j]), (x + CELL, y + CELL, H[i + 1][j + 1]), (x, y + CELL, H[i][j + 1])
                    for t in ((a, b, c), (a, c, d)):
                        col, z, e = GROUND[k], (t[0][2] + t[1][2] + t[2][2]) / 3, 0
                        if k == "candy":
                            n = noise(x * .06 + 8, y * .06)
                            col = (.99, .86, .70) if z < .8 else (.72, .93, .78) if n > .62 else (.86, .74, .98) if n < .3 else col
                        elif k == "cave" and noise(x * .1, y * .1 + 9) > .68: col = (.20, .36, .36)
                        q = rng.uniform(.92, 1.07)
                        m.face(t, [v * q for v in col], e)
                    if k == "cave":
                        p = [(x + u * CELL, y + v * CELL, cave_ceiling(x + u * CELL, y + v * CELL)) for u, v in ((0, 0), (0, 1), (1, 1), (1, 0))]
                        q = rng.uniform(.8, 1.1)
                        m.face(p, (.20 * q, .16 * q, .28 * q))
            taken = set()
            for _ in range(700):
                a, q = rng.uniform(0, 6.283), (R - 4) * math.sqrt(rng.random())
                x, y = cx + math.cos(a) * q, cy + math.sin(a) * q
                z, cell = self.ground(x, y), (int(x // 5), int(y // 5))
                if q < 11 or z < .6 or cell in taken or rng.random() > {"cave": .6, "moon": .25, "candy": .6}[k]: continue
                if k == "candy" and math.hypot(x - BOSS[0], y - BOSS[1]) < 22: continue
                taken.add(cell)
                m = chunks.setdefault((int(x // 60) + 90, int(y // 60)), Mesh())
                s = rng.uniform(.7, 1.5)
                if k == "cave":
                    c = rng.choice([(.65, .35, 1), (.25, .75, 1), (1, .40, .80), (.30, 1, .75)])
                    if rng.random() < .4:
                        top = cave_ceiling(x, y)      # stone pillar from floor to roof
                        m.cyl(x, y, z - .5, 1.1 * s, .55 * s, (top - z) * .5 + .5, 8, (.25, .20, .32)).cyl(x, y, (z + top) / 2, .55 * s, 1.3 * s, (top - z) * .5 + .5, 8, (.22, .18, .30))
                        self.post(x, y, .75 * s, z - 1, top + 1)
                    else:
                        for i in range(5):
                            m.at(x, y, z - .2, i * 72 + s * 90, 0, 12 + 12 * (i % 3))
                            h = s * (3.2 if i == 0 else rng.uniform(1.2, 2.2))
                            m.cyl(0, 0, 0, .22 * s, .3 * s, h * .75, 6, c, .55).cyl(0, 0, h * .75, .3 * s, 0, h * .3, 6, [min(1, v + .2) for v in c], .65)
                        m.mat = None
                        self.post(x, y, .5 * s, z - 1, z + 1.6 * s)
                        self.glow_spots.append((x, y, z + 1.5, c))
                elif k == "moon":
                    m.ball(x, y, z + .3 * s, s, s * .9, s * .75, 7, (.50, .50, .55), 0, .17, rng)
                    self.post(x, y, s * .85, z - 1, z + s * .95)
                else:
                    t = rng.random()
                    if t < .5:            # giant lollipop
                        h, w = 3.4 * s, 1.25 * s
                        c = rng.choice([(1, .30, .45), (.40, .80, 1), (.75, .45, 1), (1, .70, .15)])
                        m.at(x, y, z, rng.uniform(0, 360)).cyl(0, 0, -.3, .1, .1, h, 7, (1, 1, 1))
                        for i in range(16):
                            a0, a1 = i * .3927, (i + 1) * .3927
                            p = [(0, -.2, h + w * .8), (math.cos(a0) * w, -.12, h + w * .8 + math.sin(a0) * w), (math.cos(a1) * w, -.12, h + w * .8 + math.sin(a1) * w)]
                            cc = c if i % 2 else (1, .96, .96)
                            m.face(p, cc, .08).face([(u, -v, g) for u, v, g in p[::-1]], cc, .08)
                            m.face((p[1], (p[1][0], .12, p[1][2]), (p[2][0], .12, p[2][2]), p[2]), c, .05)
                        self.post(x, y, .2, z - 1, z + h)
                    elif t < .75:         # candy cane
                        m.at(x, y, z - .2, rng.uniform(0, 360), 0, 0, s)
                        px, pz = 0, 0
                        for i in range(16):
                            a = max(0, i - 8) * .42
                            nx, nz = px + math.sin(a) * .34, pz + math.cos(a) * .34
                            lx, lz = math.cos(a) * .16, -math.sin(a) * .16
                            c = (.95, .15, .22) if i % 2 else (1, 1, 1)
                            ring = lambda X, Z: [(X - lx, -.16, Z - lz), (X + lx, -.16, Z + lz), (X + lx, .16, Z + lz), (X - lx, .16, Z - lz)]
                            A, B = ring(px, pz), ring(nx, nz)
                            for v in range(4): m.face((A[v], A[(v + 1) % 4], B[(v + 1) % 4], B[v]), c, .05)
                            px, pz = nx, nz
                        self.post(x, y, .25 * s, z - 1, z + 3 * s)
                    else:                 # gumdrop hill
                        c = rng.choice([(.55, .92, .40), (1, .72, .25), (.98, .42, .55), (.65, .50, 1)])
                        m.cyl(x, y, z - .5, 1.5 * s, 1.1 * s, 1.5 * s, 12, c, .06).ball(x, y, z + 1.5 * s - .5, 1.1 * s, 1.1 * s, .6 * s, 11, c, .06)
                        self.post(x, y, 1.25 * s, z - 1, z + 2 * s - .5)
                    m.mat = None
            for m in chunks.values(): m.node(self.root, k)
        # portals: three on the lawn, one home from the middle of every realm
        self.portals = []
        m = Mesh()
        def ring(x, y, col, label, dest, face):
            z = self.ground(x, y)
            m.cyl(x, y, z - .3, 1.7, 1.5, .42, 14, (.36, .36, .42))
            m.at(x, y, z + 1.75, face)
            for i in range(20):
                a = i * .31416
                m.at(x + math.cos(math.radians(face)) * math.cos(a) * 1.45, y + math.sin(math.radians(face)) * math.cos(a) * 1.45, z + 1.75 + math.sin(a) * 1.45, face, 0, 0)
                m.box(-.22, -.16, -.22, .22, .16, .22, [v * .55 for v in col] if i % 2 else (.90, .88, .95), .15)
            m.mat = None
            for q in (0, 180): self.text(label, x, y, z + 3.6, face + q, .34)
            self.portals.append((Vec3(x, y, z + 1.6), Vec3(*col), dest, label, face))
        for k, x, y, name, col in PORTALS:
            ring(x, y, col, name, Vec3(REALMS[k][0], REALMS[k][1] - 4, 0), 90)
            ring(REALMS[k][0], REALMS[k][1], (.4, .8, 1), "Home", Vec3(x + 4, y, 0), 0)
        # a crown of candy canes around the king's arena, and the Earth above the Moon
        for i in range(12):
            a = i * .5236
            x, y = BOSS[0] + math.cos(a) * 20, BOSS[1] + math.sin(a) * 20
            z = self.ground(x, y)
            for v in range(6): m.cyl(x, y, z - .3 + v * .5, .22, .22, .5, 8, (.95, .15, .25) if v % 2 else (1, 1, 1), .05)
            m.ball(x, y, z + 2.9, .4, .4, .4, 8, (1, .85, .25), .4)
            self.post(x, y, .25, z - 1, z + 3)
        m.node(self.root, "portals")
        e = Mesh()
        e.ball(0, 0, 0, 24, 24, 24, 26, (.15, .38, .85), .35)
        for i in range(16):
            a, b = rng.uniform(0, 6.28), rng.uniform(-1, 1)
            e.ball(math.cos(a) * 21.5 * math.cos(b), math.sin(a) * 21.5 * math.cos(b), 21.5 * math.sin(b), 6, 6, 5, 8, rng.choice([(.25, .62, .28), (.9, .94, 1)]), .35)
        n = e.node(self.root, "earth")
        n.setPos(-90, REALMS["moon"][1] + 190, 105)
        n.setShaderInput("fog_k", 0.0)

    def lava_at(self, x, y):
        for lx, ly, lr, lz in LAVA:
            if math.hypot(x - lx, y - ly) < lr + 3: return lz
        return None

    def _islands(self):
        m, rng = Mesh(), self.rng
        for x, y, r, z in ISLES:
            m.cyl(x, y, z - .5, r * .95, r, .5, 14, (.45, .68, .28))
            m.cyl(x, y, z - 1.5, r * .7, r * .95, 1.0, 14, (.5, .37, .26))
            m.cyl(x, y, z - 2 - r * .8, 0, r * .7, .5 + r * .8, 14, (.42, .32, .25))
            for _ in range(6):
                a = rng.uniform(0, 6.28)
                m.ball(x + math.cos(a) * r, y + math.sin(a) * r, z - 1.6, 1.3, 1.1, .5, 7, (.97, .98, 1), .15)
            self.post(x, y, r, z - 1.6, z)
        m.node(self.root, "isles")

    def _tree(self, m, x, y, kind):
        rng, z = self.rng, self.ground(x, y) - .15
        k = rng.uniform(.8, 1.35)
        m.at(x, y, z, rng.uniform(0, 360), 0, 0, k)
        if kind in ("pine", "snowpine"):
            m.cyl(0, 0, 0, .28, .2, 1.4, 6, (.34, .23, .15))
            g = (.13, .33, .18) if kind == "pine" else (.30, .45, .42)
            for i in range(4):
                m.cyl(0, 0, 1.1 + i * 1.15, 1.75 - i * .38, .12 if i < 3 else 0, 1.7, 8, [c * (1 + i * .08) for c in g])
                if kind == "snowpine":
                    m.cyl(0, 0, 2.0 + i * 1.15, .85 - i * .18, .1 if i < 3 else 0, .85, 8, (.93, .96, 1))
            h = 6
        elif kind == "round":
            m.cyl(0, 0, 0, .3, .2, 2.4, 6, (.42, .30, .20))
            g = rng.choice([(.33, .55, .18), (.42, .60, .20), (.26, .48, .20), (.75, .52, .18)])
            m.ball(0, 0, 3.4, 1.5, 1.5, 1.3, 8, g, 0, .1, rng)
            m.ball(.9, .3, 2.8, .9, .9, .8, 7, [c * .9 for c in g], 0, .1, rng)
            m.ball(-.7, -.6, 2.9, .95, .9, .8, 7, [c * .95 for c in g], 0, .1, rng)
            h = 4.6
        elif kind == "cherry":
            m.cyl(0, 0, 0, .3, .2, 2.2, 6, (.30, .20, .20))
            for x1, y1, z1, q in ((0, 0, 3.3, 1.6), (1.1, .4, 2.8, 1.05), (-1, -.5, 2.9, 1.1), (.1, 1.1, 2.7, .9)):
                g = rng.choice([(.98, .66, .78), (1, .76, .85), (.93, .54, .70)])
                m.ball(x1, y1, z1, q, q, q * .72, 8, g, .06, .1, rng)
            h = 4.4
        elif kind == "shroom":
            H1, R1 = rng.uniform(2.2, 6.5), rng.uniform(1.6, 3.2)
            c = rng.choice([(.72, .20, .30), (.36, .28, .78), (.15, .55, .60), (.80, .45, .20)])
            m.cyl(0, 0, 0, .5, .32, H1, 9, (.86, .82, .74))
            m.cyl(0, 0, H1 - .1, R1 * .9, R1, .2, 14, (.90, .80, .72)).cyl(0, 0, H1 + .1, R1, R1 * .62, .65, 14, c, .08)
            for i in range(6):
                a = i * 1.047
                m.ball(math.cos(a) * R1 * .55, math.sin(a) * R1 * .55, H1 + .74, .24, .24, .08, 7, (1, .95, .8), .5)
            self.post(x, y, .5 * k, z, z + H1 * k)
            m.mat = None
            self.post(x, y, R1 * .75 * k, z + (H1 - .1) * k, z + (H1 + .75) * k)
            return
        elif kind == "dead":
            m.cyl(0, 0, 0, .32, .12, 3.6, 6, (.24, .20, .17))
            for i in range(5):
                m.at(x, y, z + (1.4 + i * .45) * k, i * 137, 0, 55, k).cyl(0, 0, 0, .1, .02, 1.5, 5, (.24, .20, .17))
                m.at(x, y, z + (1.6 + i * .45) * k, i * 137, 0, 0, k).box(.7, -.02, -.9, .78, .02, 0, (.30, .42, .16))
            h = 3.6
        elif kind == "palm":
            for i in range(6):
                m.cyl(i * i * .035, 0, i * .75, .2 - i * .015, .19 - i * .015, .8, 7, (.55, .42, .28) if i % 2 else (.48, .36, .24))
            for i in range(8):
                a = i * .785
                c, q = math.cos(a), math.sin(a)
                p = [(.9, 0, 4.5), (.9 + c * 1.1 + q * .35, q * 1.1 - c * .35, 4.85), (.9 + c * 2.4, q * 2.4, 3.9), (.9 + c * 1.1 - q * .35, q * 1.1 + c * .35, 4.85)]
                m.face(p, (.22, .55, .20)).face(p[::-1], (.17, .44, .16))
            for i in range(3): m.ball(.9 + math.cos(i * 2.1) * .2, math.sin(i * 2.1) * .2, 4.3, .15, .15, .16, 6, (.40, .26, .15))
            h = 4.5
        elif kind == "spire":
            for i in range(4):
                a = i * 1.7
                m.cyl(math.cos(a) * .4, math.sin(a) * .4, -.3, .42, .05, rng.uniform(1.5, 3.8), 5, (.13, .11, .14))
            m.ball(.5, -.3, .3, .2, .2, .2, 5, (1, .3, .06), .9)
            h = 2
        else:
            g = (.30, .50, .26)
            m.cyl(0, 0, 0, .28, .26, 2.4, 8, g).ball(0, 0, 2.4, .26, .26, .25, 8, g)
            for s in (-1, 1):
                z1 = 1.0 if s < 0 else 1.4
                m.box(min(0, s * .7), -.12, z1, max(0, s * .7), .12, z1 + .24, g)
                m.cyl(s * .7, 0, z1, .15, .13, .9, 7, g)
            h = 2.6
        m.mat = None
        self.post(x, y, .32 * k, z, z + h * k)

    def _scatter(self):
        rng, chunks = self.rng, {}
        placed = set()
        for _ in range(6200):
            x, y = rng.uniform(-318, 318), rng.uniform(-318, 318)
            r = math.hypot(x, y)
            if r < 27 or r > 318: continue
            b = biome(x, y)
            z = self.ground(x, y)
            cell = int(x // 3.5), int(y // 3.5)
            if z < (.2 if b == "swamp" else 1.0) or any((cell[0] + i, cell[1] + j) in placed for i in (-1, 0, 1) for j in (-1, 0, 1)): continue
            if b == "desert" and max(abs(x - PYRAMID[0]), abs(y - PYRAMID[1])) < 30: continue
            if b == "volcano" and (z > 20 or any(math.hypot(x - l[0], y - l[1]) < l[2] + 6 for l in LAVA)): continue
            m = chunks.setdefault((int(x // 60), int(y // 60)), Mesh())
            q = rng.random()
            rock = {"snow": (.60, .64, .72), "bad": (.62, .34, .22), "volcano": (.20, .18, .20), "desert": (.78, .60, .38),
                    "swamp": (.32, .34, .28), "mushroom": (.38, .40, .50)}.get(b, (.5, .5, .48))
            dens = {"forest": .95, "snow": .5, "meadow": .22, "lake": .15, "bad": .4, "coast": .4, "cherry": .75,
                    "mushroom": .7, "swamp": .65, "volcano": .4, "desert": .2}[b]
            if q > dens: continue
            placed.add(cell)
            if b == "bad" and q > .14 or q > dens * .92:
                s = rng.uniform(.5, 1.5)
                m.ball(x, y, z + s * .25, s, s * .85, s * .7, 7, rock, 0, .16, rng)
                self.post(x, y, s * .85, z - 1, z + s * .85)
            else:
                self._tree(m, x, y, {"forest": "pine" if rng.random() < .65 else "round", "snow": "snowpine",
                                     "bad": "cactus", "desert": "cactus", "cherry": "cherry",
                                     "mushroom": "shroom", "swamp": "dead", "volcano": "spire", "coast": "palm"}.get(b, "round"))
        for m in chunks.values():
            m.node(self.root, "props")

    def _grass(self):
        rng, chunks = self.rng, {}
        up = (0, 0, 1)
        for i in range(23000):
            r, a = (150 if i < 9000 else 290) * math.sqrt(rng.random()), rng.uniform(0, 6.283)
            x, y = r * math.cos(a), r * math.sin(a)
            b = biome(x, y)
            if b not in ("meadow", "forest", "lake", "cherry", "mushroom", "swamp", "coast") or (abs(x) < 11.5 and -21 < y < 9): continue
            z = self.ground(x, y)
            if z < (.1 if b == "swamp" else 1.65 if b == "coast" else 1.35): continue
            m = chunks.setdefault((int(x // 50), int(y // 50)), Mesh())
            base = [c * rng.uniform(.95, 1.25) for c in GROUND[b]]
            for _ in range(3):
                gx, gy, t = x + rng.uniform(-.35, .35), y + rng.uniform(-.35, .35), rng.uniform(0, 3.14)
                c, s, h = math.cos(t) * .05, math.sin(t) * .05, rng.uniform(.25, .6)
                m.face(((gx - c, gy - s, z - .05), (gx + c, gy + s, z - .05), (gx + s * 2, gy - c * 2, z + h)),
                       base, normal=up, alphas=(0, 0, .12))
            if rng.random() < .09:
                f = rng.choice([(1, 1, 1), (.95, .5, .6), (.7, .55, 1)]) if b != "cherry" else (1, .7, .82)
                for k in range(2):
                    c, s = (.09, 0) if k else (0, .09)
                    m.face(((x - c, y - s, z + .4), (x + s, y - c, z + .42), (x + c, y + s, z + .4), (x - s, y + c, z + .42)),
                           f, normal=up, alphas=(.08,) * 4)
        for m in chunks.values():
            n = m.node(self.root, "grass")
            n.setShaderInput("sway", 1.0)
            n.setTwoSided(True)
            n.hide(self.noshadow)

    # ---------------------------------------------------------- the house
    def _house(self):
        F = FLOOR
        m, glass = Mesh().at(0, 0, F), Mesh().at(0, 0, F)
        white, oak, dark = (.93, .93, .91), (.72, .52, .33), (.13, .14, .16)
        grey, conc, warm = (.55, .57, .60), (.66, .66, .65), (1, .86, .62)

        def solid(x0, y0, z0, x1, y1, z1, col, e=0.0, mesh=m):
            mesh.box(x0, y0, z0, x1, y1, z1, col, e)
            self.add_col(Col(x0, y0, z0 + F, x1, y1, z1 + F))

        # slab, plank floor, deck
        solid(-8.3, -6.3, -.7, 8.3, 6.3, -.02, conc)
        for i in range(24):
            y = -6 + i * .5
            for k, x in enumerate((-8, -8 + 5 + (i % 3) * 1.6, 8)[:-1]):
                x1 = 8 if k else -3 + (i % 3) * 1.6
                q = self.rng.uniform(.9, 1.06)
                m.face(((x, y, 0), (x1, y, 0), (x1, y + .5, 0), (x, y + .5, 0)), [c * q for c in (.76, .60, .43)])
        solid(-8.3, -11, -.7, 8.3, -6.3, -.04, (.5, .36, .26))
        for i in range(12):
            m.box(-8.3, -11 + i * .39, -.04, 8.3, -10.98 + i * .39, -.035, (.3, .2, .14))
        # walls
        H = 3.6
        solid(-8, 5.99, 0, 8, 6.25, H, white)
        solid(-8.25, -6.25, 0, -8, 6.25, H, white)
        solid(8, -6.25, 0, 8.25, 6.25, 1.0, white)
        solid(8, -6.25, 2.9, 8.25, 6.25, H, white)
        solid(8, -6.25, 1, 8.25, -3.2, 2.9, white)
        solid(8, 3.2, 1, 8.25, 6.25, 2.9, white)
        solid(8.09, -3.2, 1, 8.15, 3.2, 2.9, (.7, .9, 1), mesh=glass)
        # south glass front
        solid(-8, -6.25, 3.0, 8, -6, H, white)
        for x0, x1 in ((-8, -1.3), (1.3, 8)):
            solid(x0, -6.16, 0, x1, -6.10, 3, (.7, .9, 1), mesh=glass)
            m.box(x0, -6.2, 0, x1, -6.05, .08, dark)
        for x in (-8, -5.7, -3.5, -1.36, 1.3, 3.5, 5.7, 7.92):
            m.box(x, -6.22, 0, x + .08, -6.03, 3, dark)
        # roofs and upper volume
        solid(-9.2, -8.4, H, 9.2, 7, H + .32, white)
        m.box(-9.25, -8.45, H + .1, 9.25, 7.05, H + .2, dark)
        m.box(-8, -8.2, H - .03, 8, -8.1, H, warm, .9)
        solid(-7.5, -3.5, H + .32, 1.5, 6, H + 3.2, oak)
        for i in range(30):
            m.box(-7.5 + i * .3, -3.54, H + .32, -7.46 + i * .3, -3.5, H + 3.2, (.5, .35, .22))
        for x0, x1 in ((-6.6, -3.6), (-2.4, .6)):
            m.box(x0, -3.6, H + .9, x1, -3.52, H + 2.6, dark)
            m.box(x0 + .1, -3.63, H + 1.0, x1 - .1, -3.59, H + 2.5, (1, .82, .55), .55)
        solid(-7.9, -4, H + 3.2, 1.9, 6.4, H + 3.4, white)
        for i in range(4):
            m.box(3 + i * 1.4, -1, H + .34, 4.2 + i * 1.4, 2.5, H + .42, (.08, .12, .28))   # solar panels
        # ceiling lights
        for x, y in ((-4.5, -2), (3.8, -2.4), (4.3, 3.4), (-6, 4)):
            m.box(x - 1.1, y - .07, H - .06, x + 1.1, y + .07, H - .01, warm, 1)
        # lounge: rug, sofa, table, tv
        m.box(-7.3, -4.6, 0, -2.9, -.2, .02, (.30, .36, .44)).box(-7.1, -4.4, .02, -3.1, -.4, .025, (.80, .78, .72))
        solid(-4.2, -4.2, .12, -3.1, -.6, .48, grey)
        solid(-3.35, -4.2, .48, -3.1, -.6, .95, grey)
        for y in (-4.2, -.85): solid(-4.2, y, .48, -3.35, y + .25, .7, grey)
        for y in (-3.85, -2.35): m.box(-4.18, y, .48, -3.4, y + 1.4, .6, (.63, .65, .68))
        m.at(-3.65, -3.6, F + .62, 20, 0, -20).box(-.08, -.25, 0, .08, .25, .45, (.95, .6, .2)).at(0, 0, F)
        solid(-6.3, -3.1, .3, -5.3, -1.7, .38, oak)
        for x in (-6.2, -5.45):
            for y in (-3.0, -1.85): m.box(x, y, 0, x + .05, y + .05, .3, dark)
        m.box(-6.0, -2.7, .38, -5.7, -2.3, .43, (.5, .16, .5)).box(-5.97, -2.67, .43, -5.72, -2.35, .47, (.15, .4, .45))
        solid(-8, -4, .15, -7.55, -.8, .5, oak)
        m.box(-7.99, -3.7, .95, -7.92, -1.1, 2.4, dark).box(-7.92, -3.64, 1.01, -7.91, -1.16, 2.34, (.10, .16, .30), .5)
        for i in range(7):       # a spell visualiser on the tv
            h = .2 + .9 * abs(math.sin(i * 1.7))
            m.box(-7.91, -3.4 + i * .3, 1.15, -7.90, -3.22 + i * .3, 1.15 + h, (.4 + .08 * i, .3, 1 - .08 * i), .8)
        # bedroom nook
        solid(-8, 1.4, 0, -4.4, 1.52, 2.5, oak)
        solid(-7.95, 3.2, .1, -5.4, 5.2, .5, oak)
        solid(-7.9, 3.25, .5, -5.45, 5.15, .68, (.94, .94, .95))
        m.box(-7.0, 3.2, .52, -5.4, 5.2, .72, (.28, .20, .50)).box(-7.98, 3.1, 0, -7.9, 5.3, 1.3, dark)
        for y in (3.4, 4.35): m.box(-7.8, y, .68, -7.2, y + .65, .82, white)
        for i in range(5):       # stars on the blanket
            m.box(-6.7 + (i % 3) * .5, 3.5 + i * .3, .72, -6.6 + (i % 3) * .5, 3.6 + i * .3, .725, (1, .85, .3), .3)
        solid(-7.95, 5.4, 0, -7.3, 5.95, .55, oak)
        m.cyl(-7.6, 5.7, .55, .12, .16, .3, 10, warm, .9)
        # kitchen
        solid(7.35, -5, 0, 8, 2.8, .9, (.24, .30, .33))
        m.box(7.3, -5, .9, 8, 2.8, .95, (.92, .92, .92))
        for i in range(9): m.box(7.33, -4.95 + i * .87, .1, 7.36, -4.93 + i * .87, .85, dark)
        m.box(7.45, -.4, .951, 7.9, .5, .955, (.4, .42, .44)).cyl(7.85, .05, .95, .025, .025, .35, 6, grey)
        m.box(7.42, -3.4, .951, 7.92, -2.5, .955, (.05, .05, .06))
        for y in (-3.2, -2.75): m.cyl(7.66, y, .955, .15, .15, .004, 12, (1, .25, .1), .7)
        solid(7.2, 3.2, 0, 8, 4.4, 2.1, (.78, .80, .82))
        m.box(7.16, 3.3, .9, 7.2, 3.34, 1.8, dark).box(7.18, 3.7, 1.3, 7.2, 4.1, 1.6, (.2, .6, .9), .7)
        solid(4.0, -4.2, 0, 5.1, -1.2, .92, (.92, .92, .92))
        m.box(3.9, -4.3, .92, 5.2, -1.1, .98, (.17, .18, .2))
        for y in (-3.6, -2.7, -1.8):
            m.cyl(3.4, y, 0, .2, .2, .03, 10, dark).cyl(3.4, y, 0, .03, .03, .62, 6, dark).cyl(3.4, y, .62, .2, .2, .07, 10, oak)
            self.post(3.4, y, .2, F, F + .68)
        m.cyl(4.6, -2.6, .98, .28, .36, .12, 10, white)
        for i, c in enumerate(((.9, .2, .15), (.95, .75, .2), (.4, .75, .2))):
            m.ball(4.6 + math.cos(i * 2.1) * .14, -2.6 + math.sin(i * 2.1) * .14, 1.12, .1, .1, .1, 7, c)
        for y in (-3.6, -1.8):   # pendant lamps
            m.cyl(4.55, y, 2.35, .01, .01, 1.25, 4, dark).cyl(4.55, y, 2.1, .22, .08, .25, 10, dark).ball(4.55, y, 2.12, .1, .1, .08, 7, warm, 1)
        # hearth, pot, hood
        px, py = POT.x, POT.y
        m.cyl(px, py, 0, 1.0, 1.0, .22, 20, (.35, .36, .38)).cyl(px, py, .22, .8, .8, .02, 20, dark)
        self.post(px, py, .95, F, F + .22)
        for i in range(5):
            a = i * 1.257
            m.at(px + math.cos(a) * .25, py + math.sin(a) * .25, F + .3, math.degrees(a) + 90, 0, 90)
            m.cyl(0, 0, -.3, .06, .05, .6, 6, (.3, .2, .13))
        m.at(0, 0, F)
        for i in range(3):
            a = i * 2.094 + .5
            m.cyl(px + math.cos(a) * .42, py + math.sin(a) * .42, .22, .04, .05, .4, 6, dark)
        iron = (.16, .16, .19)
        m.cyl(px, py, .5, .35, .62, .22, 16, iron).cyl(px, py, .72, .62, .62, .35, 16, iron, top=(.05, .05, .06))
        for i in range(16):      # rim
            a0, a1 = i * math.pi / 8, (i + 1) * math.pi / 8
            f = lambda a, r, z: (px + math.cos(a) * r, py + math.sin(a) * r, z)
            m.face((f(a0, .55, 1.18), f(a0, .69, 1.18), f(a1, .69, 1.18), f(a1, .55, 1.18)), (.32, .32, .37))
            m.face((f(a0, .69, 1.06), f(a1, .69, 1.06), f(a1, .69, 1.18), f(a0, .69, 1.18)), iron)
            m.face((f(a1, .55, 1.07), f(a0, .55, 1.07), f(a0, .55, 1.18), f(a1, .55, 1.18)), iron)
        self.post(px, py, .62, F, F + 1.18)
        m.cyl(px, py, 2.75, .95, .35, .35, 18, (.72, .74, .77)).cyl(px, py, 3.1, .3, .3, .5, 14, (.72, .74, .77))
        # lectern with recipe book
        bx, by = BOOK.x, BOOK.y
        m.cyl(bx, by, 0, .28, .28, .05, 12, dark).cyl(bx, by, 0, .05, .05, 1.0, 8, dark)
        m.at(bx, by, F + 1.0, 0, 25).box(-.4, -.3, 0, .4, .3, .05, oak).box(-.33, -.22, .05, .33, .22, .09, (.45, .12, .20))
        m.box(-.31, -.2, .09, -.01, .2, .12, (.96, .93, .82)).box(.01, -.2, .09, .31, .2, .12, (.96, .93, .82))
        for i in range(5):
            m.box(-.26, .1 - i * .06, .12, -.06, .115 - i * .06, .122, (.3, .2, .4)).box(.06, .1 - i * .06, .12, .26, .115 - i * .06, .122, (.3, .2, .4))
        m.at(0, 0, F)
        self.post(bx, by, .3, F, F + 1.15)
        # hand cabinet: 8 x 3 lit cubbies
        solid(1.9, 5.3, 0, 6.7, 5.99, .3, oak)
        m.box(1.9, 5.92, .3, 6.7, 5.99, 3.2, (.24, .22, .34))
        for x in (1.9, 6.62): m.box(x, 5.3, .3, x + .08, 5.99, 3.2, oak)
        m.box(1.9, 5.3, 3.12, 6.7, 5.99, 3.2, oak)
        for z in (1.18, 2.12): m.box(1.98, 5.3, z, 6.62, 5.99, z + .06, oak)
        for i in range(1, 8): m.box(1.96 + i * .58, 5.32, .3, 2.0 + i * .58, 5.95, 3.12, oak)
        for z in (1.15, 2.09, 3.09): m.box(2.0, 5.85, z, 6.6, 5.9, z + .03, warm, 1)
        for z in (.17, 1.11, 2.05): m.box(1.9, 5.27, z, 6.7, 5.31, z + .15, (.42, .28, .17))
        self.add_col(Col(1.9, 5.3, F, 6.7, 6, F + 3.2))
        self.slots, self.plates = {}, {}
        for i, h in enumerate(HANDS):
            x, z = 2.27 + (i % 8) * .58, (2.18, 1.24, .30)[i // 8]
            self.slots[h] = Vec3(x, 5.62, F + z + .34)
            self.plates[h] = Vec3(x, 5.25, F + z - .075)
            m.cyl(x, 5.62, z, .13, .13, .05, 12, (.3, .3, .34))
        # potted plants, broom, path, pool, loungers
        for x, y in ((-7.4, -5.4), (1.9, -5.5), (-3.9, 5.5), (-6.8, -10.3), (6.8, -7)):
            m.cyl(x, y, 0, .2, .28, .45, 10, white, top=(.25, .17, .1))
            for i in range(9):
                a = i * .7
                m.at(x, y, F + .4, math.degrees(a), -25 - (i % 3) * 16)
                q = ((-.09, 0, .3), (.09, 0, .3), (0, 0, 1.05), )
                m.face(((0, 0, 0),) + q[1:2] + q[2:] + q[:1], (.18, .45, .2)).face((q[0], q[2], q[1], (0, 0, 0)), (.14, .38, .17))
            m.at(0, 0, F)
            self.post(x, y, .25, F, F + .5)
        m.at(1.75, -6.5, F, 0, 12).cyl(0, 0, .45, .025, .025, 1.5, 6, (.45, .28, .15)).cyl(0, 0, 0, .2, .05, .5, 8, (.80, .62, .28)).at(0, 0, F)
        for i in range(9):
            m.box(-1.1, -12.2 - i * 1.3, -.2, 1.1, -11.2 - i * 1.3, -.1, (.78, .78, .77))
        m.box(3, -10.4, -.04, 7.6, -7.6, .1, conc).box(3.2, -10.2, .1, 7.4, -7.8, .101, (.2, .6, .7))
        self.add_col(Col(3, -10.4, F - .1, 7.6, -7.6, F + .1))
        for x in (-6, -4.2):
            solid(x, -9.6, .2, x + .8, -7.8, .3, oak)
            m.at(x, -7.8, F + .3, 0, 40).box(0, 0, -.08, .8, .8, 0, oak).at(0, 0, F)
            m.box(x + .05, -9.55, .3, x + .75, -7.8, .36, (.95, .95, .93))
        m.node(self.root, "house")
        g = glass.node(self.root, "glass")
        self._glassy(g)
        self.doors = []
        for x0 in (-1.28, 0):
            d = Mesh().box(0, 0, 0, 1.28, .05, 3, (.7, .9, 1))
            n = self.root.attachNewNode("door")
            self._glassy(d.node(n))
            f = Mesh().box(0, -.01, 0, .05, .06, 3, dark).box(1.23, -.01, 0, 1.28, .06, 3, dark).box(0, -.01, 0, 1.28, .06, .06, dark)
            f.node(n)
            n.setPos(x0, -6.02, F)
            self.doors.append((n, x0))
        self._sign(-3.2, -14.5, [("<  Lake", 1), ("Forest  >", -1), ("Peaks behind house", 0), ("Badlands ahead", 0)])

    def _glassy(self, n):
        n.setTransparency(TransparencyAttrib.MAlpha)
        n.setColorScale(1, 1, 1, .17)
        n.setDepthWrite(False)
        n.setBin("transparent", 10)
        n.hide(self.noshadow)

    def text(self, s, x, y, z, h=0, size=.1, col=(1, 1, 1, 1)):
        t = TextNode("label")
        t.setText(s); t.setAlign(TextNode.ACenter); t.setTextColor(*col)
        n = self.root.attachNewNode(t)
        n.setPos(x, y, z); n.setH(h); n.setScale(size)
        n.setShaderOff(1); n.hide(self.noshadow); n.setDepthOffset(1)
        return n

    def _sign(self, x, y, lines):
        z = self.ground(x, y)
        m = Mesh().cyl(x, y, z, .07, .07, 2.7, 7, (.13, .14, .16))
        # The reader walks out of the door facing south, so the text faces north.
        for i, (s, d) in enumerate(lines):
            zz = z + 2.4 - i * .36
            m.box(x - .95, y - .04, zz - .14, x + .95, y + .09, zz + .16, (.72, .52, .33))
            self.text(s, x, y + .1, zz - .05, 180, .17, (.1, .07, .05, 1))
        m.node(self.root, "sign")
        self.post(x, y, .1, z, z + 2.7)

    # ---------------------------------------------------------- gatherables
    def _spots(self):
        """List of (ingredient, x, y, z, gate)."""
        rng, out = random.Random(21), []

        def clear(x, y, d):
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    for c in self.near(x + i * 3, y + j * 3):
                        if c.push(x, y, .9): return False
            return all(math.hypot(x - o[1], y - o[2]) > d for o in out)

        def put(kind, count, cx, cy, r0, r1, want=None, gate=None, d=5, ok=None):
            n = tries = 0
            while n < count and tries < 6000:
                tries += 1
                r, a = rng.uniform(r0, r1), rng.uniform(0, 6.283)
                x, y = cx + r * math.cos(a), cy + r * math.sin(a)
                if from_centre(x, y) > REALMS[realm_of(y)][2] - 8 or (want and biome(x, y) != want) or not clear(x, y, d) or (ok and not ok(x, y)): continue
                z = self.ground(x, y)
                if z < (.05 if want == "swamp" else .5): continue
                out.append((kind, x, y, z, gate)); n += 1
            if n < count: print("warning: only placed", n, "of", count, kind)
        put("sunpetal", 16, 0, 0, 20, 58, "meadow")
        put("feather", 12, 0, 62, 5, 32)
        put("glowcap", 14, -92, 0, 0, 45, "forest")
        put("dewbloom", 10, LAKE[0], LAKE[1], 40, 53, "lake", "water")
        put("ember", 10, 0, -88, 0, 50, "bad", "fire")
        put("crystal", 9, 0, -100, 0, 55, "bad", "earth")
        put("frostlily", 11, 0, 105, 0, 45, "snow")
        put("moonpearl", 5, LAKE[0], LAKE[1], 1, 7.5, None, None, 3)
        for a, r in ((0, 5), (1.6, 5), (3.1, 5), (4.7, 5), (0, 0)):
            x, y, _, z = ISLES[3]
            out.append(("cloudfruit", x + r * math.cos(a), y + r * math.sin(a), z, None))
        put("starfrag", 2, 0, -125, 0, 18, "bad", "lightning", 14)
        put("starfrag", 1, 0, 125, 0, 15, "snow", "lightning")
        put("starfrag", 1, -120, 0, 0, 18, "forest", "lightning")
        dry = lambda x, y: self.lava_at(x, y) is None and self.ground(x, y) < 24
        put("sporecap", 20, -215, 0, 0, 80, "mushroom")
        put("blossom", 20, -170, 132, 0, 75, "cherry")
        put("boglily", 20, -155, -150, 0, 75, "swamp")
        put("scarab", 18, 165, -152, 0, 75, "desert")
        put("fireopal", 16, 0, -225, 14, 70, "volcano", ok=dry)
        put("obsidian", 11, 0, -225, 14, 66, "volcano", "magma", ok=dry)
        put("seashell", 20, 205, 0, 0, 70, "coast")
        for x, y, r in SEA_ISLES: put("siren", 3, x, y, 0, r - 7, None, "music", 4)
        put("gear", 4, 175, -160, 0, 70, "desert", "time", 14,
            lambda x, y: max(abs(x - PYRAMID[0]), abs(y - PYRAMID[1])) > 24)
        for k, a in (("cave", (("geode", 14, None), ("glowmoss", 14, None), ("echo", 8, "crystal"))),
                     ("moon", (("moonrock", 16, None), ("comet", 6, "meteor"))),
                     ("candy", (("lollipop", 14, None), ("gumdrop", 14, None)))):
            cx, cy, R = REALMS[k]
            for kind, n, gate in a:
                put(kind, n, cx, cy, 9, R - 9, k, gate, 6, lambda x, y: math.hypot(x - BOSS[0], y - BOSS[1]) > 22)
        out.append(("gear", PYRAMID[0], PYRAMID[1], PYRAMID[2] + 14 * .45, "time"))
        return out
