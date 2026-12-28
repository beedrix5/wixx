#!/usr/bin/env python3
"""Wixx: brew magical hands in a modern house. Run ./play.sh"""
import json, math, os, random, sys
from pathlib import Path

try:
    from panda3d.core import *
except ImportError:
    sys.exit("Panda3D is missing. Start the game with ./play.sh, or run: pip install panda3d")

HERE = Path(__file__).resolve().parent
OFFSCREEN = "--offscreen" in sys.argv
SAVE = HERE / "savegame.json"
loadPrcFileData("", """
window-title Wixx
x-wm-class wixx
x-wm-class-name wixx
win-size 1280 720
sync-video 1
framebuffer-multisample 1
multisamples 4
textures-power-2 none
audio-volume 0.6
notify-level-audio error
""" + ("window-type offscreen\naudio-library-name null\n" if OFFSCREEN else ""))

from direct.showbase.ShowBase import ShowBase
from direct.gui.DirectGui import DirectFrame, DirectButton, DirectLabel, DirectWaitBar, DGG
from direct.gui.OnscreenText import OnscreenText

import engine
from engine import Mesh, Particles, make_shader, NLIGHTS
from data import HANDS, INGREDIENTS, RECIPES, POT_SIZE
import world as W
from world import World, Col, smooth, biome, LAKE, EDGE, FLOOR, POT, LAVA, VOLCANO, REALMS, realm_of, from_centre

SHADOW_MASK = BitMask32.bit(1)      # what the shadow camera sees
EYE, RADIUS, HEIGHT, STEP = 1.65, 0.35, 1.8, 0.48
DAY_SECONDS = 540
REGROW = 80
PLACES = [("HOME", 0, 0), ("Forest", -95, 0), ("Peaks", 0, 105), ("Lake", 95, 0),
          ("Badlands", 0, -100), ("Sky Isles", 80, 74), ("Mushroom Hollow", -225, -10), ("Cherry Grove", -180, 140),
          ("Swamp", -165, -160), ("Volcano", 0, -232), ("Pyramid", 190, -175), ("Coast", 215, 0),
          ("PORTAL HOME", *REALMS["cave"][:2]), ("PORTAL HOME", *REALMS["moon"][:2]), ("PORTAL HOME", *REALMS["candy"][:2]),
          ("King Slime", *W.BOSS)]
# Flight hands: speed, seconds of flight on a full energy bar, gather radius
FLIGHT = {"star": (12, 7, 0), "rainbow": (19, 10, 4)}
FLIGHT_RECHARGE = 4      # seconds on the ground to refill
INK, PANEL, ACCENT = (.93, .93, 1, 1), (.07, .07, .13, .93), (.45, .30, .85, 1)


def mix(a, b, t):
    return Vec3(*(p + (q - p) * t for p, q in zip(a, b)))


def hand_mesh(col, side=1):
    """A magic hand pointing along +Y, palm down. side=1 is a right hand."""
    m = Mesh()
    tip = [c * .5 + .5 for c in col]
    m.box(-.4, -.05, -.13, .4, .75, .13, col)
    m.box(-.32, .05, .13, .32, .65, .17, [c * .85 for c in col])
    for i, (x, l) in enumerate(((-.3, .42), (-.1, .52), (.1, .48), (.3, .36))):
        x *= side
        m.at(x, .73, .02, -x * 14, -6).box(-.07, 0, -.08, .07, l, .08, [c * (.92 if i % 2 else 1) for c in col])
        m.at(x - math.sin(math.radians(-x * 14)) * l, .73 + l * .98, -.03, -x * 18, -28)
        m.box(-.066, -.02, -.07, .066, l * .55, .07, [c * .9 for c in col]).box(-.068, l * .55, -.072, .068, l * .72, .072, tip, .45)
    m.at(-.38 * side, .15, 0, 42 * side, -8).box(-.1, 0, -.1, .1, .42, .1, col)
    m.at(-.66 * side, .46, -.05, 18 * side, -14).box(-.09, -.03, -.09, .09, .22, .09, col).box(-.092, .22, -.092, .092, .32, .092, tip, .7)
    # cuff and sleeve
    m.at(0, 0, 0, 0, 90).cyl(0, 0, 0, .3, .33, .22, 10, col).cyl(0, 0, .16, .46, .46, .12, 12, (.92, .75, .3), .15)
    m.cyl(0, 0, .26, .42, .62, 1.7, 12, (.23, .14, .42))
    return m


class Spot:
    """One gatherable plant or gem, possibly behind a gate that needs a certain hand."""
    def __init__(self, game, kind, x, y, z, gate):
        self.kind, self.gate, self.locked = kind, gate, bool(gate)
        self.pos, self.timer, self.col = Vec3(x, y, z), 0, None
        self.root = game.world.root.attachNewNode("spot")
        self.root.setPos(x, y, z)
        self.item = self.root.attachNewNode("item")
        game.item_models[kind].instanceTo(self.item)
        self.gate_np = None
        if gate:
            self.gate_np = self.root.attachNewNode("gate")
            game.gate_models[gate].instanceTo(self.gate_np)
            if gate == "lightning": self.item.setPos(0, -1.3, 0)
            if gate == "time": self.item.setPos(0, -1.25, 0)
            if gate == "music": self.item.setPos(0, 0, .35)
            if gate == "crystal": self.item.setPos(0, 0, .5)
            if gate == "meteor": self.item.setPos(0, 0, .3)
            if gate in ("earth", "lightning", "magma", "time", "crystal", "meteor"):
                self.col = game.world.post(x, y, .75, z - .5, z + {"lightning": 3.5, "time": 2.4}.get(gate, 1.3))
            self.item.hide()
        self.root.setH(random.uniform(0, 360) if gate not in ("lightning", "time") else 0)

    @property
    def ready(self): return not self.locked and self.timer <= 0

    @property
    def reach(self): return self.root.getPos() + self.item.getPos() + Vec3(0, 0, .5)

    def unlock(self, game):
        self.locked = False
        self.item.show()
        if self.gate not in ("lightning", "time"):
            self.gate_np.hide()
            if self.col: game.world.remove_col(self.col)

    def pick(self):
        self.timer = REGROW
        self.item.hide()

    def regrow(self):
        self.timer = 0
        self.item.show()


class Slime:
    def __init__(self, game, x, y):
        self.home = (x, y)
        self.np = game.world.root.attachNewNode("slime")
        game.slime_model.instanceTo(self.np)
        self.pos, self.vel = Vec3(x, y, game.world.ground(x, y)), Vec3(0)
        self.wait, self.dead, self.frozen, self.dance = random.uniform(0, 2), 0, 0, 0

    def update(self, dt, game):
        if self.dead > 0:
            self.dead -= dt
            if self.dead <= 0:
                self.pos = Vec3(*self.home, game.world.ground(*self.home))
                self.np.show()
            return
        if self.frozen > 0:
            self.frozen -= dt
            return
        self.np.setColorScale(1, 1, 1, 1)
        if self.dance > 0:
            self.dance -= dt
            self.np.setH(self.np.getH() + dt * 240)
            self.np.setZ(self.pos.z + abs(math.sin(game.time * 7)) * .5)
            return
        g = game.world.ground(self.pos.x, self.pos.y)
        if self.pos.z <= g and self.vel.z <= 0:
            self.pos.z, self.vel = g, Vec3(0)
            self.wait -= dt
            q = 1 + math.sin(game.time * 5 + self.home[0]) * .07
            if self.wait <= 0:
                self.wait = random.uniform(.6, 2.2)
                a = random.uniform(0, 6.28)
                if (self.pos.xy - Vec2(*self.home)).length() > 9:
                    a = math.atan2(self.home[1] - self.pos.y, self.home[0] - self.pos.x)
                self.vel = Vec3(math.cos(a) * 2.6, math.sin(a) * 2.6, 5)
                self.np.setH(math.degrees(a) - 90)
        else:
            self.vel.z -= 14 * dt
            q = .9 if self.vel.z < 0 else 1.18
        n = self.pos + self.vel * dt
        if game.world.ground(n.x, n.y) < .7 or n.xy.length() < 24: n.x, n.y = self.pos.x, self.pos.y
        self.pos = n
        self.np.setPos(self.pos)
        self.np.setScale(1.1 - q * .1, 1.1 - q * .1, q)
        d = game.pos - self.pos
        if d.length() < 1.0:
            d.z = 0; d.normalize()
            game.push += d * 9
            game.vel.z = max(game.vel.z, 4)
            game.sfx("pop")


class King:
    """The King Slime: chases you around his arena and shakes the ground."""
    MAX = 16

    def __init__(self, game):
        self.np = game.world.root.attachNewNode("king")
        body = self.np.attachNewNode("body")
        game.slime_model.instanceTo(body)
        body.setScale(4.2); body.setColorScale(2.2, .62, 2.6, 1)
        m = Mesh().cyl(0, 0, 0, .75, .85, .4, 12, (1, .78, .2), .25)
        for i in range(6):
            a = i * 1.047
            m.cyl(math.cos(a) * .75, math.sin(a) * .75, .4, .16, 0, .5, 5, (1, .85, .3), .3).ball(math.cos(a) * .75, math.sin(a) * .75, .92, .09, .09, .09, 6, (1, .25, .4), .7)
        m.node(self.np, "crown").setZ(3.75)
        self.home = Vec3(*W.BOSS, game.world.ground(*W.BOSS))
        self.pos, self.vel = Vec3(self.home), Vec3(0)
        self.hp, self.wait, self.dead, self.flash, self.dance, self.air = self.MAX, 2, 0, 0, 0, False

    @property
    def centre(self): return self.pos + Vec3(0, 0, 1.9)

    def awake(self, game): return self.dead <= 0 and (game.pos - self.home).length() < 24

    def hurt(self, game, k):
        if self.dead > 0: return
        n = {"water": 0, "ice": 0, "meteor": 4, "magma": 2, "lightning": 2}.get(k, 1)
        if k == "ice": self.wait = max(self.wait, 1.6)
        if not n: return
        self.hp -= n; self.flash = .15
        game.fx.burst(self.centre, (1, .5, .9), 26, 7, .3); game.sfx("pop")
        if self.hp <= 0:
            self.dead = 150; self.np.hide()
            for _ in range(4): game.fx.burst(self.centre, random.choice([(1, .5, .9), (1, .85, .3), (.6, .5, 1)]), 60, 11, .45, 1.6)
            game.sfx("brew"); game.toast("The King Slime is defeated!")
            game.gain("jelly", 2)

    def update(self, dt, game):
        if self.dead > 0:
            self.dead -= dt
            if self.dead <= 0:
                self.hp, self.pos, self.vel = self.MAX, Vec3(self.home), Vec3(0)
                self.np.show()
            return
        self.flash = max(0, self.flash - dt)
        d = game.pos - self.pos
        awake = self.awake(game)
        if not awake: self.hp = min(self.MAX, self.hp + dt)       # heals when you run away
        g = game.world.ground(self.pos.x, self.pos.y)
        q = 1 + math.sin(game.time * 4) * .04
        if self.dance > 0: self.dance -= dt; self.np.setH(self.np.getH() + dt * 200)
        elif self.pos.z <= g and self.vel.z <= 0:
            if self.air:              # landing shockwave: jump to dodge it
                self.air, q = False, .75
                for i in range(40):
                    a = i * .157
                    game.fx.emit(self.pos + Vec3(math.cos(a) * 2, math.sin(a) * 2, .3), (math.cos(a) * 13, math.sin(a) * 13, .5), (1, .55, .85), .35, .5)
                game.sfx("earth")
                if d.xy.length() < 8.5 and game.grounded:
                    d.z = 0; d.normalize()
                    game.push += d * 17; game.vel.z, game.grounded = 7, False
                    game.toast("Shockwave! Jump just before he lands")
            self.pos.z, self.vel = g, Vec3(0)
            self.wait -= dt
            if awake: self.np.setH(math.degrees(math.atan2(-d.x, d.y)))
            if self.wait <= 0:
                to = (game.pos if awake else self.home) - self.pos
                to.z = 0
                l = min(max(to.length() - (3.6 if awake else 0), 0), 9)       # lands just short of you
                if awake or l > 1:
                    to.normalize()
                    self.vel, self.air = to * (l / 1.25) + Vec3(0, 0, 10), True
                    self.np.setH(math.degrees(math.atan2(-to.x, to.y)))
                self.wait = random.uniform(.7, 1.5) * (.6 if self.hp < self.MAX / 2 else 1)
        else:
            self.vel.z -= 16 * dt
            q = 1.1
        self.pos += self.vel * dt
        self.np.setPos(self.pos)
        self.np.setScale(2 - q, 2 - q, q)
        self.np.setColorScale(*((3, 3, 3, 1) if self.flash > 0 else (1, 1, 1, 1)))
        if d.length() < 2.6 and game.pos.z < self.pos.z + 3.5:
            d.z = 0; d.normalize()
            game.push += d * 4; game.vel.z = max(game.vel.z, 5); game.grounded = False


class Game(ShowBase):
    def __init__(self, save=True):
        ShowBase.__init__(self)
        self.disableMouse()
        self.use_save = save and not OFFSCREEN
        self.setBackgroundColor(.6, .75, .9)
        font = TextProperties.getDefaultFont()
        if isinstance(font, DynamicTextFont): font.setPixelsPerUnit(48)
        load = OnscreenText("Conjuring the world...", scale=.09, fg=INK, shadow=(0, 0, 0, 1))
        for _ in range(2): self.graphicsEngine.renderFrame()

        self.time, self.clock = 0.0, .36
        self.pos, self.vel, self.push = Vec3(0.6, -1.6, FLOOR), Vec3(0), Vec3(0)
        self.h, self.p = 0.0, -8.0
        self.grounded, self.air_casts, self.glide, self.safe = True, 0, False, Vec3(self.pos)
        self.bag, self.seen, self.owned = {}, set(), ["water", "fire"]
        self.equip = {"L": "water", "R": "fire"}
        self.cool, self.kick = {"L": 0, "R": 0}, {"L": 0, "R": 0}
        self.pot_water = self.pot_fire = False
        self.pot, self.brewing, self.pot_col = [], None, Vec3(.1, .4, .85)
        self.track, self.won, self.tips = None, False, set()
        self.shots, self.ice, self.flying, self.lantern = [], [], [], None
        self.beacons, self.beacon_t = [], 0
        self.grapple, self.bubble, self.lowg, self.region = None, 0, 0, "meadow"
        self.sugar, self.energy, self.tired, self.last_fly = 0, 1.0, False, 0
        self.pads, self.pal, self.recall, self.warp_cool, self.page = [], None, None, 0, None
        self.panel, self.panel_kind, self.keys, self.held = None, None, set(), set()
        self.captured, self.skip_mouse, self.toasts, self.last_mouse = False, 2, [], None
        self.stuck = 0
        self.sounds = {}
        self.bob = 0.0

        self._render_setup()
        self.world = World(self.render, SHADOW_MASK)
        self._models()
        self.spots = [Spot(self, *s) for s in self.world.spots]
        self.slimes = []
        rng = random.Random(3)
        while len(self.slimes) < 24:
            far = len(self.slimes) >= 13
            x, y = (rng.uniform(-270, -90), rng.uniform(-210, 60)) if far else (rng.uniform(-110, 50), rng.uniform(-50, 50))
            if math.hypot(x, y) > 30 and biome(x, y) in (("swamp", "mushroom") if far else ("meadow", "forest")):
                self.slimes.append(Slime(self, x, y))
        self.king = King(self)
        if not OFFSCREEN:
            engine.build_sounds(HERE / "sounds")
            for n in engine.SOUNDS:
                self.sounds[n] = self.loader.loadSfx(Filename.fromOsSpecific(str(HERE / "sounds" / (n + ".wav"))))
        self._hud()
        if self.use_save: self.load_game()
        self.refresh_hands()
        load.destroy()
        self._input()
        self.taskMgr.add(self._tick, "game")

    # ------------------------------------------------------ rendering
    def _render_setup(self):
        r = self.render
        self.cam.setPos(0, 0, 0)
        self.camLens.setFov(75)
        self.camLens.setNearFar(.05, 480)
        self.camNode.setCameraMask(BitMask32.bit(0))
        r.setAntialias(AntialiasAttrib.MMultisample)
        r.setShader(make_shader(engine.LIT_V, engine.LIT_F))
        fb = FrameBufferProperties()
        fb.setRgbColor(True); fb.setDepthBits(24)
        buf = self.graphicsEngine.makeOutput(self.pipe, "shadow", -5, fb, WindowProperties.size(2048, 2048),
                                             GraphicsPipe.BFRefuseWindow, self.win.getGsg(), self.win)
        if not buf: sys.exit("This graphics driver cannot create the shadow buffer the game needs.")
        tex = Texture("shadow")
        tex.setFormat(Texture.FDepthComponent)
        buf.addRenderTexture(tex, GraphicsOutput.RTMBindOrCopy, GraphicsOutput.RTPDepth)
        tex.setMinfilter(Texture.FTShadow); tex.setMagfilter(Texture.FTShadow)
        tex.setWrapU(Texture.WMClamp); tex.setWrapV(Texture.WMClamp)
        self.sun_cam = self.makeCamera(buf, camName="suncam")
        self.sun_cam.reparentTo(r)
        lens = OrthographicLens()
        lens.setFilmSize(110, 110); lens.setNearFar(10, 300)
        n = self.sun_cam.node()
        n.setLens(lens); n.setCameraMask(SHADOW_MASK); n.setScene(r)
        st = NodePath("state")
        st.setShader(make_shader(engine.DEPTH_V, engine.DEPTH_F), 100)
        n.setInitialState(st.getState())
        self.sun_lens = lens
        r.setShaderInput("shadow_tex", tex)
        r.setShaderInput("sway", 0.0)
        r.setShaderInput("fog_k", 1.0); r.setShaderInput("clouds", 1.0)
        self.pl_pos, self.pl_col = PTA_LVecBase4f.emptyArray(NLIGHTS), PTA_LVecBase4f.emptyArray(NLIGHTS)

        self.sky = Mesh().ball(0, 0, 0, 400, 400, 400, 24, (1, 1, 1)).node(r, "sky")
        self.sky.setShader(make_shader(engine.SKY_V, engine.SKY_F))
        self.sky.setTwoSided(True); self.sky.setDepthWrite(False); self.sky.setDepthTest(False)
        self.sky.setBin("background", 0); self.sky.hide(SHADOW_MASK)
        self.sky.node().setBounds(OmniBoundingVolume()); self.sky.node().setFinal(True)

        m = Mesh()
        for x0, y0, x1, y1 in ((30, -60, 160, 60), (160, -330, 900, 330), (-330, -330, -50, 0), (12, 2155, 72, 2215)):    # lake, sea, swamp, chocolate
            m.face(((x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)), (1, 1, 1))
        m.face(((3.2, -10.2, FLOOR + .06), (7.4, -10.2, FLOOR + .06), (7.4, -7.8, FLOOR + .06), (3.2, -7.8, FLOOR + .06)), (1, 1, 1))
        # keep the pool surface just above its tiled floor
        w = m.node(r, "water")
        w.setShader(make_shader(engine.WATER_V, engine.WATER_F))
        w.setTransparency(TransparencyAttrib.MAlpha); w.setTwoSided(True); w.hide(SHADOW_MASK)
        w.setBin("transparent", 5); w.setDepthOffset(2)
        self.fx = Particles(r)
        self.fx.np.hide(SHADOW_MASK)

    def _models(self):
        rng = random.Random(5)
        store = NodePath("store")
        self.item_models, self.gate_models, self.hand_models = {}, {}, {}
        for k in INGREDIENTS:
            m = Mesh(); W.ingredient_mesh(m, k, rng)
            self.item_models[k] = m.node(store, k)
        for g in ("fire", "water", "earth", "lightning", "magma", "music", "time", "crystal", "meteor"):
            m = Mesh(); W.gate_mesh(m, g, rng)
            self.gate_models[g] = m.node(store, g)
        for h, (_, col, _) in HANDS.items():
            self.hand_models[h] = {"R": hand_mesh(col, 1).node(store, h), "L": hand_mesh(col, -1).node(store, h)}
        m = Mesh().ball(0, 0, .4, .55, .55, .45, 10, (.42, .82, .28), .12)
        for s in (-1, 1): m.ball(s * .2, .42, .52, .1, .08, .13, 7, (.05, .08, .05))
        m.ball(0, 0, .85, .2, .2, .08, 7, (.65, 1, .5), .2)
        self.slime_model = m.node(store, "slime")
        self.ice_model = Mesh().cyl(0, 0, -.25, 4.2, 4.5, .35, 11, (.70, .88, 1), .15, top=(.86, .95, 1)).node(store, "ice")
        m = Mesh().cyl(0, 0, -.3, .5, 1.35, .3, 6, (.45, .30, .85), .3, top=(.78, .62, 1))
        for i in range(6): m.cyl(math.cos(i * 1.047) * 1.1, math.sin(i * 1.047) * 1.1, -.55, .02, .14, .3, 5, (.8, .65, 1), .6)
        self.pad_model = m.node(store, "pad")
        self.rig = {}
        for s, x in (("L", -1), ("R", 1)):
            n = self.camera.attachNewNode("rig" + s)
            n.hide(SHADOW_MASK)
            self.rig[s] = n
        self.liquid = Mesh().cyl(0, 0, 0, .56, .56, .01, 18, (1, 1, 1), .25).node(self.world.root, "liquid")
        self.liquid.setPos(POT.x, POT.y, FLOOR + 1.12)
        self.shelf = {}
        for h, p in self.world.slots.items():
            n = self.world.root.attachNewNode("shelf")
            n.setPos(p)
            q = self.hand_models[h]["R"].copyTo(n)
            q.setScale(.165); q.setP(90); q.setZ(.05)
            self.shelf[h] = (n, self.world.text(HANDS[h][0], *self.world.plates[h], 0, .055))

    def update_light(self):
        a = (self.clock - .25) * 2 * math.pi
        real = Vec3(math.cos(a), -.55, math.sin(a)); real.normalize()
        day = smooth((real.z + .08) / .35)
        dusk = max(0, 1 - abs(real.z) / .32) * (1 if real.z > -.1 else .4)
        sun = Vec3(real) if real.z > -.03 else -real
        sun.z = max(sun.z, .16); sun.normalize()
        col = mix((.16, .21, .38), mix((2.05, 1.9, 1.62), (2.3, 1.15, .5), dusk), day)
        col *= min(1, abs(real.z) * 9 + .15)
        fog = mix((.05, .07, .15), (.70, .82, .92), day)
        fog = mix(fog, (.95, .60, .42), dusk * .65)
        zen = mix((.01, .015, .06), (.20, .43, .80), day)
        r = self.render
        si = r.setShaderInput
        realm = realm_of(self.pos.y)
        up, dn, haze = mix((.10, .13, .26), (.52, .62, .80), day), mix((.06, .06, .10), (.36, .33, .28), day), 1
        if realm == "cave":
            col, fog, zen, up, dn, day, haze = Vec3(0), Vec3(.035, .03, .075), Vec3(.02, .015, .05), Vec3(.36, .33, .56), Vec3(.24, .21, .38), 0, 1.5
        elif realm == "moon":
            sun = Vec3(.55, -.45, .62); sun.normalize()
            col, fog, zen, up, dn, day, haze = Vec3(2.1, 2.05, 1.95), Vec3(.03, .035, .06), Vec3(.004, .004, .015), Vec3(.17, .19, .27), Vec3(.12, .12, .14), 0, .8
        elif realm == "candy":
            fog, zen = mix(fog, (1, .74, .86), .3 + .5 * day), mix(zen, (.72, .55, 1), .3 + .5 * day)
        si("fog_k", haze); si("clouds", 0 if realm in ("cave", "moon") else 1)
        si("sun_dir", sun); si("sun_col", col); si("fog_col", fog); si("zenith", zen)
        si("sky_amb", up); si("gnd_amb", dn)
        si("real_sun", real); si("night", 1 - day); si("time", self.time)
        eye = self.camera.getPos(r)
        si("cam_pos", eye)
        self.sky.setPos(eye)
        f = Vec3(round(eye.x / 2) * 2, round(eye.y / 2) * 2, round(eye.z / 2) * 2)
        self.sun_cam.setPos(f + sun * 150); self.sun_cam.lookAt(Point3(f))
        si("shadow_mat", r.getMat(self.sun_cam) * self.sun_lens.getProjectionMat())
        # Point lights: fixed house lamps, then whatever is glowing right now.
        k = 1.5 - .8 * day
        L = [((-4.5, -2, FLOOR + 3.2), (1, .8, .55), 10, k), ((3.8, -2.4, FLOOR + 3.2), (1, .8, .55), 10, k),
             ((4.3, 4.2, FLOOR + 2.6), (1, .85, .65), 6, 1.4)]
        if realm != "main":
            L = [((g[0], g[1], g[2]), g[3], 15, 2.6) for g in sorted(self.world.glow_spots, key=lambda g: (g[0] - eye.x) ** 2 + (g[1] - eye.y) ** 2)[:4]] if realm == "cave" else []
        elif self.pot_fire:
            L.append(((POT.x, POT.y - .9, FLOOR + .6), (1, .45, .12), 7, 2.2 + .4 * math.sin(self.time * 11)))
        if self.lantern:
            L.append((self.lantern[0], (1, .92, .7), 26, 3.5))
        lx, ly, lr, lz = min(LAVA, key=lambda l: math.hypot(l[0] - eye.x, l[1] - eye.y))
        if math.hypot(lx - eye.x, ly - eye.y) < 70:
            L.append(((lx, ly, lz + 3), (1, .35, .08), lr * 3.2, 3))
        for s in "LR":
            if self.equip[s] in ("light", "fire", "star", "lightning", "magma", "rainbow", "cosmos", "crystal"):
                q = self.rig[s].getPos(r)
                L.append((q, HANDS[self.equip[s]][1], 9 if self.equip[s] != "light" else 18, 1.0))
        for sh in self.shots: L.append((sh["p"], HANDS[sh["k"]][1], 8, 2.0))
        for i in range(NLIGHTS):
            if i < len(L):
                p, c, rad, b = L[i]
                self.pl_pos[i] = LVecBase4f(p[0], p[1], p[2], rad)
                self.pl_col[i] = LVecBase4f(c[0] * b, c[1] * b, c[2] * b, 1)
            else:
                self.pl_pos[i] = LVecBase4f(0, 0, -999, .01)
        si("pl_pos", self.pl_pos); si("pl_col", self.pl_col)

    # ------------------------------------------------------ input
    def _input(self):
        if self.buttonThrowers: self.buttonThrowers[0].node().setModifierButtons(ModifierButtons())   # shift+w is still "w"
        for k in ("w", "a", "s", "d", "shift", "space", "arrow_left", "arrow_right", "arrow_up", "arrow_down"):
            self.accept(k, self.keys.add, [k])
            self.accept("shift-" + k, self.keys.add, [k])
            self.accept(k + "-up", self.keys.discard, [k])
        for b, s in (("mouse1", "L"), ("mouse3", "R")):
            for pre in ("", "shift-"): self.accept(pre + b, self._press, [s])
            self.accept(b + "-up", self.held.discard, [s])
        for pre in ("", "shift-"):
            self.accept(pre + "e", self.interact)
            self.accept(pre + "r", self.toggle, ["book"])
            self.accept(pre + "tab", self.toggle, ["bag"])
        self.accept("escape", self.escape)
        self.accept("f11", self.fullscreen)
        self.accept("window-event", self._window)
        self.exitFunc = self.save_game
        if not OFFSCREEN: self.capture(True)

    def _window(self, win):
        self.windowEvent(win)
        if win == self.win and win.isClosed() is False and not win.getProperties().getForeground():
            self.keys.clear(); self.held.clear()
            if self.captured: self.open("pause")

    def fullscreen(self):
        p = WindowProperties()
        full = not self.win.getProperties().getFullscreen()
        p.setFullscreen(full)
        p.setSize(*((self.pipe.getDisplayWidth(), self.pipe.getDisplayHeight()) if full else (1280, 720)))
        self.win.requestProperties(p)
        self.skip_mouse = 5

    def capture(self, on):
        self.captured, self.skip_mouse = on, 3
        if OFFSCREEN: return
        p = WindowProperties()
        p.setCursorHidden(on)
        p.setMouseMode(WindowProperties.M_relative if sys.platform == "darwin" else
                       WindowProperties.M_confined if on else WindowProperties.M_absolute)
        self.win.requestProperties(p)
        if on: self._center()

    def _center(self):
        self.win.movePointer(0, self.win.getXSize() // 2, self.win.getYSize() // 2)

    def _look(self, dt):
        k = self.keys
        self.h += (("arrow_left" in k) - ("arrow_right" in k)) * 110 * dt
        self.p += (("arrow_up" in k) - ("arrow_down" in k)) * 80 * dt
        if self.captured and not OFFSCREEN:
            q = self.win.getPointer(0)
            cx, cy = self.win.getXSize() // 2, self.win.getYSize() // 2
            dx, dy = q.getX() - cx, q.getY() - cy
            # If a desktop ignores re-centring, the pointer sits frozen away from the
            # middle. Real motion never repeats exactly that far out, so ignore it.
            here = (q.getX(), q.getY())
            self.stuck = self.stuck + 1 if here == self.last_mouse and abs(dx) + abs(dy) > 40 else 0
            self.last_mouse = here
            if self.stuck: dx = dy = 0
            if self.skip_mouse > 0:
                self.skip_mouse -= 1
            else:
                self.h -= dx * .11; self.p -= dy * .11
            if (q.getX(), q.getY()) != (cx, cy): self._center()
        self.p = max(-86, min(86, self.p))
        self.h = (self.h + 180) % 360 - 180

    def _press(self, s):
        if not self.panel: self.held.add(s)

    def escape(self):
        if self.panel: self.close()
        else: self.open("pause")

    def toggle(self, kind):
        if self.panel_kind == kind: self.close()
        elif not self.panel: self.open(kind)

    # ------------------------------------------------------ main loop
    def _tick(self, task):
        self.update(min(globalClock.getDt(), .05))
        return task.cont

    def update(self, dt):
        self.time += dt
        if not self.panel or self.panel_kind == "pot":
            self.clock = (self.clock + dt / DAY_SECONDS) % 1
        if not self.panel: self._look(dt)
        self._move(dt)
        for s in "LR":
            self.cool[s] = max(0, self.cool[s] - dt)
            self.kick[s] = max(0, self.kick[s] - dt * 4)
            if s in self.held and self.cool[s] <= 0 and not self.panel: self.cast(s)
        self._camera(dt)
        self._shots(dt)
        self._world(dt)
        self._pot(dt)
        self.update_light()
        self._update_hud(dt)
        q = self.camera.getQuat(self.render)
        self.fx.update(dt, q.getRight(), q.getUp())

    def _move(self, dt):
        k = self.keys if not self.panel else ()
        f, r = ("w" in k) - ("s" in k), ("d" in k) - ("a" in k)
        a = math.radians(self.h)
        want = Vec3(-math.sin(a) * f + math.cos(a) * r, math.cos(a) * f + math.sin(a) * r, 0)
        if want.length() > 0: want.normalize()
        want *= (8.6 if "shift" in k else 5.0) * (1.75 if self.sugar > 0 else 1)
        t = min(1, dt * (12 if self.grounded else 4))
        self.vel.x += (want.x - self.vel.x) * t
        self.vel.y += (want.y - self.vel.y) * t
        if "space" in k and self.grounded:
            self.vel.z, self.grounded = 10.5 if self.lowg > 0 else 9 if self.sugar > 0 or realm_of(self.pos.y) == "moon" else 7.2, False
        self.vel.z -= (6 if self.lowg > 0 or realm_of(self.pos.y) == "moon" else 20) * dt
        if self.glide: self.vel.z = max(self.vel.z, -5.5)
        self.vel.z = max(self.vel.z, -40)
        if self.grapple:
            d, left = self.grapple[0] - self.eye(), self.grapple[1] - dt
            self.grapple[1], self.grounded, self.glide = left, False, True
            if d.length() < 1.9 or left <= 0:
                self.grapple = None
                self.vel = Vec3(self.vel.x * .25, self.vel.y * .25, 7)     # hop up over the edge
            else:
                for i in range(5):
                    self.fx.emit(self.eye() + d * (i + random.random()) / 5 - Vec3(0, 0, .3), (0, 0, 0), (.35, .8, .15), .12, .15)
                d.normalize()
                self.vel = d * 26
        step = (self.vel + self.push) * dt
        self.push *= max(0, 1 - 5 * dt)
        n = max(1, int(step.xy.length() / .25) + 1)
        for _ in range(n): self._slide(step.x / n, step.y / n)
        self._vertical(step.z)
        if self.grounded and want.length() > 0: self.bob += dt * (13 if "shift" in k else 9)
        # deep water: wizards famously cannot swim
        lava = self.world.lava_at(self.pos.x, self.pos.y)
        if lava is not None and self.pos.z < lava - .1:
            self.fx.burst(self.pos + Vec3(0, 0, 1), (1, .4, .1), 50, 6)
            self.sfx("fire")
            self.pos, self.vel, self.push, self.grapple = Vec3(self.safe), Vec3(0), Vec3(0), None
            self.toast("Hot hot HOT! A Bubble Hand would let you walk on lava.")
        elif self.pos.z < -.75:
            self.grapple = None
            self.fx.burst(self.pos + Vec3(0, 0, 1), (.4, .7, 1), 40, 6)
            self.sfx("water")
            self.pos, self.vel, self.push = Vec3(self.safe), Vec3(0), Vec3(0)
            self.toast("Wizards can't swim! Try an Ice Hand or a Bubble Hand.")
        elif self.grounded and lava is None and self.world.ground(self.pos.x, self.pos.y) > -.6:
            self.safe = Vec3(self.pos)

    def _slide(self, dx, dy):
        x, y, z = self.pos.x + dx, self.pos.y + dy, self.pos.z
        for _ in range(3):
            hit = False
            for c in self.world.near(x, y):
                if z + STEP < c.z1 and z + HEIGHT > c.z0:
                    q = c.push(x, y, RADIUS)
                    if q: (x, y), hit = q, True
            if not hit: break
        cx, cy, edge = REALMS[realm_of(self.pos.y)]
        r = math.hypot(x - cx, y - cy)
        if r > edge: x, y = cx + (x - cx) * edge / r, cy + (y - cy) * edge / r
        self.pos.x, self.pos.y = x, y

    def support(self, x, y, z):
        """Highest surface the player can stand on here."""
        g = self.world.ground(x, y)
        for c in self.world.near(x, y):
            if g < c.z1 <= z + STEP and c.push(x, y, RADIUS * .7): g = c.z1
        for i in self.ice:
            if g < .1 <= z + STEP + .3 and math.hypot(x - i[0], y - i[1]) < 4.4: g = .1
        for p in self.pads:
            if g < p[2] <= z + STEP and math.hypot(x - p[0], y - p[1]) < 1.45: g = p[2]
        if self.bubble > 0:
            lava = self.world.lava_at(x, y)
            top = lava + .05 if lava is not None else .05
            if g < top <= z + STEP + .3: g = top
        return g

    def _vertical(self, dz):
        x, y, z0 = self.pos
        z = z0 + dz
        if dz > 0:
            for c in self.world.near(x, y):
                if z0 + HEIGHT <= c.z0 + .05 and z + HEIGHT > c.z0 and c.push(x, y, RADIUS * .7):
                    z, self.vel.z = c.z0 - HEIGHT, 0
            if realm_of(y) == "cave":
                top = W.cave_ceiling(x, y) - HEIGHT - .3
                if z > top: z, self.vel.z = max(z0, min(z, top)), 0
        g = self.support(x, y, z0)
        if z <= g or (self.grounded and self.vel.z <= 0 and z - g < .45):
            if self.vel.z <= 0:
                z, self.vel.z = g, 0
                self.grounded, self.air_casts, self.glide = True, 0, False
            else:
                z = max(z, g)
        else:
            self.grounded = False
        self.pos.z = z

    def forward(self):
        a, b = math.radians(self.h), math.radians(self.p)
        return Vec3(-math.sin(a) * math.cos(b), math.cos(a) * math.cos(b), math.sin(b))

    def eye(self): return self.pos + Vec3(0, 0, EYE)

    def _camera(self, dt):
        z = self.eye().z + math.sin(self.bob) * .035
        old = self.camera.getZ()
        if abs(z - old) < 1 and self.grounded: z = old + (z - old) * min(1, dt * 18)
        self.camera.setPos(self.pos.x, self.pos.y, z)
        self.camera.setHpr(self.h, self.p, 0)
        for s, x in (("L", -1), ("R", 1)):
            k = self.kick[s]
            self.rig[s].setPos(x * (.17 - k * .03), .30 + k * .07, -.145 + math.sin(self.bob + x) * .004 + math.sin(self.time * 1.6 + x) * .002 + k * .03)
            self.rig[s].setHpr(x * 9, 14 + k * 22, x * -14)
            self.fx.glow(self.palm(s), HANDS[self.equip[s]][1], .042 + .005 * math.sin(self.time * 4 + x) + k * .05, .32)

    def palm(self, s):
        return self.render.getRelativePoint(self.rig[s], Point3(0, .035, .055))

    # ------------------------------------------------------ hands and spells
    def refresh_hands(self):
        for s in "LR":
            self.rig[s].getChildren().detach()
            n = self.hand_models[self.equip[s]][s].copyTo(self.rig[s])
            n.setScale(.092)
        for h, (n, label) in self.shelf.items():
            have = h in self.owned
            n.show() if have and h not in self.equip.values() else n.hide()
            label.node().setText(HANDS[h][0] if have else "? ? ?")
            label.node().setTextColor(*((1, .92, .7, 1) if have else (.45, .45, .5, 1)))

    def equip_hand(self, s, h):
        o = "R" if s == "L" else "L"
        if self.equip[o] == h: self.equip[o] = self.equip[s]
        self.equip[s] = h
        self.kick[s] = 1
        self.sfx("click")
        self.refresh_hands(); self.open("cabinet"); self.save_game()

    def cast(self, s):
        h = self.equip[s]
        f, p, col = self.forward(), self.palm(s), HANDS[h][1]
        self.kick[s] = 1
        self.cool[s] = {"water": .16, "fire": .42, "wind": .45, "earth": .7, "ice": .4, "nature": 1.5,
                        "lightning": .6, "light": 1.0, "void": .9, "star": .05,
                        "vine": .6, "magnet": 1.2, "bubble": 1, "magma": .5, "music": 1.4, "gravity": 1, "time": 1.5, "rainbow": .05,
                        "crystal": .35, "candy": 1, "portal": 1.5, "slime": 1, "meteor": 1.6, "cosmos": 4}[h]
        if h in ("water", "fire", "earth", "ice", "magma"):
            d = self.eye() + f * 24 - p
            for c in self.targets():         # gentle aim assist
                v = c[0] - self.eye()
                l = v.length()
                if l < 22 and v.dot(f) > 0 and (v - f * v.dot(f)).length() < c[1] * .8: d = c[0] - p; break
            d.normalize()
            v = {"water": 20, "fire": 26, "earth": 22, "ice": 24, "magma": 24}[h]
            self.shots.append({"k": h, "p": Vec3(p), "v": d * v, "t": 2.6, "g": -5 if h in ("water", "earth", "magma") else 0})
            self.sfx({"ice": "chime", "magma": "fire"}.get(h, h))
        elif h == "wind":
            if self.air_casts >= 3:
                self.sfx("click"); return
            self.air_casts += 1
            self.vel.z, self.grounded, self.glide = 13, False, True
            flat = Vec3(f.x, f.y, 0); self.push += flat * 3.5
            for i in range(26):
                a = i * .48
                self.fx.emit(self.pos + Vec3(math.cos(a), math.sin(a), .1), (math.cos(a) * 3, math.sin(a) * 3, random.uniform(0, 3)), (.6, .8, .75), .3, .7)
            self.sfx("wind")
        elif h == "nature":
            n = 0
            for q in self.spots:
                if not q.locked and q.timer > 0 and (q.pos - self.pos).length() < 14:
                    q.regrow(); n += 1
                    self.fx.burst(q.reach, col, 18, 2.5)
            for i in range(50):
                a, r = random.uniform(0, 6.28), random.uniform(1, 9)
                x, y = self.pos.x + math.cos(a) * r, self.pos.y + math.sin(a) * r
                self.fx.emit((x, y, max(self.world.ground(x, y), self.pos.z - 1) + .1), (0, 0, random.uniform(1, 3)), (.3, .9, .3), .14, 1.2)
            self.sfx("chime")
            self.toast(f"Regrew {n} plant{'s' * (n != 1)}" if n else "Nothing picked nearby to regrow")
        elif h == "lightning":
            q, hit = self.eye() + f * .5, None
            for _ in range(90):
                q += f * .45
                hit = next((t for t in self.targets() if (t[0] - q).length() < t[1]), None)
                if hit or self.world.solid_at(*q): break
            a, L = Vec3(p), (q - p).length()
            for i in range(int(L * 4) + 4):
                t = i / (L * 4 + 3)
                j = Vec3(*(random.gauss(0, .13) for _ in range(3))) * math.sin(math.pi * min(1, t))
                self.fx.emit(a + (q - a) * t + j, (0, 0, 0), (1, .9, .4), .16, .22)
            self.fx.burst(q, col, 16, 5)
            self.sfx("zap")
            if hit: hit[2]("lightning")
        elif h == "light":
            self.lantern = [self.eye() + f * 2.5 + Vec3(0, 0, .8), 60]
            self.beacons, self.beacon_t = [], 25
            for k in INGREDIENTS:
                c = sorted((x for x in self.spots if x.kind == k and x.timer <= 0), key=lambda x: (x.pos - self.pos).length())
                self.beacons += [(x.pos, INGREDIENTS[k][1]) for x in c[:2]]
            self.sfx("chime"); self.toast("Beacons mark the nearest ingredients")
        elif h == "void":
            self.fx.burst(self.pos + Vec3(0, 0, 1), col, 40, 4, .3)
            z0 = self.pos.z
            for _ in range(44):
                old = Vec3(self.pos)
                self._slide(f.x * .32, f.y * .32)
                nz = self.pos.z + f.z * .32
                self.pos.z = max(nz, self.support(self.pos.x, self.pos.y, self.pos.z))
                blocked = any(c.z0 < self.pos.z + HEIGHT and self.pos.z + STEP < c.z1 and c.push(self.pos.x, self.pos.y, RADIUS * .9)
                              for c in self.world.near(self.pos.x, self.pos.y))
                if blocked: self.pos = old; break
            self.vel.z, self.grounded = 1, False
            self.fx.burst(self.pos + Vec3(0, 0, 1), col, 40, 4, .3)
            self.sfx("blink")
        elif h in FLIGHT:
            speed, secs, reach = FLIGHT[h]
            self.energy -= min(.1, self.time - self.last_fly) / secs
            self.last_fly = self.time
            if self.energy <= 0:
                self.energy, self.tired = 0, True
                self.toast("Out of flight energy! Land to recharge")
            if self.tired:
                self.kick[s] = 0; return
            self.vel = f * speed + Vec3(0, 0, .4)
            # Always lift off: flying hands must not double as super fast running shoes.
            high = self.pos.z - self.support(*self.pos)
            if high < 4: self.vel.z = max(self.vel.z, (1.6 - high) * 6)     # hover, never skim
            self.grounded, self.glide = False, True
            if h == "star":
                for _ in range(3):
                    c = random.choice([v[1] for v in HANDS.values()])
                    self.fx.emit(self.pos + Vec3(*(random.gauss(0, .3) for _ in range(3))), -f * 3, c, .22, 1.1)
                if random.random() < .08: self.sfx("chime")
            else:
                side = Vec3(math.cos(math.radians(self.h)), math.sin(math.radians(self.h)), 0)
                for i, c in enumerate(((1, .1, .1), (1, .5, 0), (1, .9, .1), (.1, .9, .2), (.1, .5, 1), (.6, .2, 1))):
                    self.fx.emit(self.pos + side * (i - 2.5) * .28 - f * 1.2, (0, 0, 0), c, .26, 1.3)
                for q in self.spots:
                    if q.ready and (q.reach - self.pos).length() < reach: self.pick(q)
        elif h == "crystal":
            if self.grounded: q = self.pos + Vec3(f.x, f.y, 0) * 1.7 + Vec3(0, 0, .42)
            else: q = self.pos - Vec3(0, 0, .1)
            n = self.pad_model.copyTo(self.render); n.setPos(q); n.setH(random.uniform(0, 60))
            self.pads.append([q.x, q.y, q.z, 25, n])
            if len(self.pads) > 40: self.pads.pop(0)[4].removeNode()
            self.fx.burst(q, col, 16, 3); self.sfx("chime")
            self.near_gates("crystal")
        elif h == "candy":
            self.sugar = 30; self.toast("SUGAR RUSH!"); self.sfx("music")
            self.fx.burst(self.pos + Vec3(0, 0, 1), col, 60, 5, .2)
        elif h == "portal":
            home = realm_of(self.pos.y) == "main" and math.hypot(self.pos.x, self.pos.y) < 26
            if not home:
                self.recall = Vec3(self.safe)
                self.teleport(Vec3(.6, -3, FLOOR), 0); self.toast("Home! Cast again to go back")
            elif self.recall:
                self.teleport(self.recall, self.h); self.recall = None
            else: self.toast("Cast this far from home to warp back"); self.sfx("click")
        elif h == "slime":
            if not self.pal:
                n = self.render.attachNewNode("pal"); self.slime_model.instanceTo(n)
                n.setScale(.55); n.setColorScale(.7, 1.1, 1.5, 1)
                self.pal = [Vec3(self.pos), 60, n]
            self.pal[1] = 60
            self.toast("Your slime pal is ready to gather!"); self.sfx("pop")
            self.fx.burst(self.pal[0] + Vec3(0, 0, .5), col, 30, 3)
        elif h == "meteor":
            q = self.eye() + f
            for _ in range(130):
                if self.world.solid_at(*q) or (self.king.dead <= 0 and (q - self.king.centre).length() < 2.6): break
                q += f * .45
            top = 32
            if realm_of(self.pos.y) == "cave": top = max(2, W.cave_ceiling(q.x, q.y) - q.z - 1)
            self.shots.append({"k": h, "p": q + Vec3(0, 0, top), "v": Vec3(0, 0, -46), "t": 2, "g": 0, "end": q.z})
            self.sfx("fire")
        elif h == "cosmos":
            n = 0
            for q in self.spots:
                if (q.pos - self.pos).length() < 18:
                    if q.locked: q.unlock(self); n += 1; self.fx.burst(q.pos + Vec3(0, 0, .8), INGREDIENTS[q.kind][1], 25, 5, .25)
                    elif q.timer > 0: q.regrow(); n += 1; self.fx.burst(q.reach, col, 12, 3)
            for i in range(120):
                a, e = i * 2.4, i / 120
                q = Vec3(math.cos(a) * 11 * e, math.sin(a) * 11 * e, .3 + 5 * (1 - e))
                self.fx.emit(self.pos + q, (-math.sin(a) * 6, math.cos(a) * 6, 1), random.choice([(.4, .3, 1), (.9, .4, 1), (.3, .8, 1), (1, .9, .6)]), .2, 1.6)
            self.sfx("brew"); self.toast(f"The cosmos answers: {n} thing{'s' * (n != 1)} opened or regrown")
        elif h == "vine":
            q = self.eye()
            for _ in range(140):
                q += f * .35
                if self.world.solid_at(*q): break
            else:
                self.toast("Nothing to grab that way"); self.sfx("click"); return
            # Grabbing something just below its top edge pulls you up onto it.
            tops = [c.z1 for c in self.world.near(q.x, q.y) if c.z0 <= q.z <= c.z1 and c.z1 - q.z < 4 and c.push(q.x, q.y, .05)]
            goal = Vec3(q)
            if tops: goal = Vec3(q.x + f.x, q.y + f.y, max(tops) + EYE + .4)
            self.grapple = [goal, 2.2]
            self.fx.burst(q, col, 20, 3); self.sfx("wind")
        elif h == "magnet":
            got = [q for q in self.spots if q.ready and (q.pos - self.pos).length() < 20]
            for q in got:
                for i in range(14): self.fx.emit(q.reach, (self.eye() - q.reach) * random.uniform(1, 1.8), INGREDIENTS[q.kind][1], .13, .6)
                self.pick(q)
            for i in range(40):
                a = i * .157
                self.fx.emit(self.pos + Vec3(math.cos(a) * 5, math.sin(a) * 5, .6), (-math.cos(a) * 8, -math.sin(a) * 8, .5), col, .16, .55)
            self.sfx("chime")
            if not got: self.toast("Nothing to collect nearby")
        elif h in ("bubble", "gravity"):
            if h == "bubble": self.bubble = 30; self.toast("A bubble carries you over water and lava")
            else: self.lowg = 30; self.toast("You feel as light as a feather")
            self.fx.burst(self.pos + Vec3(0, 0, 1), col, 50, 3, .25, 1, 0); self.sfx("blink")
        elif h == "music":
            for i in range(70):
                a = i * .4
                self.fx.emit(self.eye() + Vec3(0, 0, -.5), (math.cos(a) * random.uniform(5, 13), math.sin(a) * random.uniform(5, 13), 1),
                             random.choice([v[1] for v in HANDS.values()]), .15, 1.1)
            self.sfx("music")
            for q in self.slimes:
                if q.dead <= 0 and (q.pos - self.pos).length() < 18: q.dance = 8
            if (self.king.pos - self.pos).length() < 18: self.king.dance = 3
            self.near_gates("music")
        elif h == "time":
            self.clock = (self.clock + .125) % 1
            for i in range(80):
                a = i * .16
                self.fx.emit(self.pos + Vec3(math.cos(a) * 2.5, math.sin(a) * 2.5, .1 + i * .03), (-math.sin(a) * 4, math.cos(a) * 4, .4), col, .15, 1)
            self.sfx("blink"); self.toast("Three hours fly by")
            self.near_gates("time")

    def teleport(self, to, h):
        for _ in range(2):
            self.fx.burst(self.pos + Vec3(0, 0, 1), (.3, .9, .8), 45, 4, .3)
            self.pos = Vec3(to)
        self.vel, self.push, self.grapple, self.h, self.warp_cool = Vec3(0), Vec3(0), None, h, 1
        self.safe = Vec3(to)
        self.sfx("blink"); self.save_game()

    def explode(self, p):
        for c in ((1, .5, .1), (1, .85, .3), (.5, .4, .4)): self.fx.burst(p + Vec3(0, 0, .4), c, 40, 11, .5, .9)
        self.sfx("earth")
        for t in self.targets():
            if (t[0] - p).length() < 5 + t[1]: t[2]("meteor")
        d = self.pos - p
        if d.length() < 5: self.push += Vec3(d.x, d.y, 0) * 2.5; self.vel.z, self.grounded = 8, False

    def near_gates(self, k):
        """Area spells wake every matching gate around the player."""
        for s in self.spots:
            if s.locked and s.gate == k and (s.pos - self.pos).length() < 13: self.hit_gate(s, k)

    def targets(self):
        """(centre, radius, callback(hand)) for everything a spell can affect."""
        out = [(POT + Vec3(0, 0, -.2), 1.0, self.hit_pot)]
        for s in self.spots:
            if s.locked and (s.pos - self.pos).length() < 50:
                tall = s.gate in ("lightning", "time")
                out.append((s.pos + Vec3(0, 0, 1.6 if tall else .6), 1.6 if tall else 1.25, lambda k, s=s: self.hit_gate(s, k)))
        if self.king.dead <= 0 and (self.king.pos - self.pos).length() < 50:
            out.append((self.king.centre, 2.3, lambda k: self.king.hurt(self, k)))
        for s in self.slimes:
            if s.dead <= 0 and (s.pos - self.pos).length() < 50:
                out.append((s.pos + Vec3(0, 0, .5), .85, lambda k, s=s: self.hit_slime(s, k)))
        return out

    def hit_pot(self, k):
        if k == "magma": k = "fire"
        if k == "water" and not self.pot_water:
            self.pot_water = True; self.pot_col = Vec3(.1, .4, .85)
            self.toast("The pot is full of water"); self.sfx("pickup"); self.save_game()
        elif k == "fire" and not self.pot_fire:
            self.pot_fire = True
            self.toast("The hearth is lit"); self.sfx("pickup"); self.save_game()

    def hit_gate(self, s, k):
        if not s.locked: return
        if k == "magma" and s.gate == "fire" or k == "meteor" and s.gate in ("fire", "earth", "magma"): k = s.gate
        if k == s.gate:
            s.unlock(self)
            self.fx.burst(s.pos + Vec3(0, 0, .8), INGREDIENTS[s.kind][1], 45, 5, .28)
            self.sfx("earth" if k == "earth" else "chime")
            self.toast({"fire": "The brambles burn away!", "water": "The dry sprout blooms!",
                        "earth": "The boulder shatters!", "lightning": "The obelisk awakens!",
                        "magma": "The obsidian melts away!", "music": "The giant clam opens!", "time": "The hourglass turns!",
                        "crystal": "The echo stone sings!", "meteor": "The vault cracks open!"}[k])
        else:
            self.toast({"fire": "Brambles block the root. Something hot, perhaps?", "water": "The sprout is parched. It needs water.",
                        "earth": "The cracked boulder needs a heavier hit: an Earth Hand.",
                        "lightning": "The obelisk hums, waiting for lightning.",
                        "magma": "Solid obsidian. Only a Magma Hand could melt it.", "music": "The clam is fast asleep. It would open for music.",
                        "time": "The hourglass is stuck. It needs a Time Hand.",
                        "crystal": "The echo stone is silent. A Crystal Hand would wake it.",
                        "meteor": "The vault is sealed tight. Only a Meteor Hand could crack it."}[s.gate])

    def hit_slime(self, s, k):
        if s.dead > 0: return
        if k == "water":
            s.vel = self.forward() * 5 + Vec3(0, 0, 4); s.pos.z += .05; return
        if k == "ice":
            s.frozen = 5; s.np.setColorScale(.6, .9, 2.2, 1); return
        s.dead = 45; s.np.hide()
        self.fx.burst(s.pos + Vec3(0, 0, .5), (.4, .9, .3), 40, 5, .25)
        self.sfx("pop")
        self.gain("goo")

    def _shots(self, dt):
        keep, targets = [], self.targets() if self.shots else []
        for s in self.shots:
            k, col, end = s["k"], HANDS[s["k"]][1], False
            s["t"] -= dt
            s["v"].z += s["g"] * dt
            for _ in range(4):
                s["p"] += s["v"] * (dt / 4)
                p = s["p"]
                if k == "meteor":
                    if p.z > s["end"] + .3: continue
                    self.explode(Vec3(p)); end = True; break
                hit = next((t for t in targets if (t[0] - p).length() < t[1]), None)
                if hit: hit[2](k); end = True
                elif k == "ice" and p.z < .1 and self.world.ground(p.x, p.y) < 0:
                    self.freeze(p); end = True
                elif self.world.solid_at(*p) or p.z < (self.world.lava_at(p.x, p.y) or -99) or (p.z < 0 and self.world.ground(p.x, p.y) < 0): end = True
                if end: break
            for _ in range(2):
                self.fx.emit(s["p"], Vec3(*(random.gauss(0, .5) for _ in range(3))), col, .17, .4, 1.5 if k in ("fire", "magma") else -3)
            self.fx.glow(s["p"], col, 2.2 if k == "meteor" else .34, .9)
            if k == "meteor": self.fx.burst(s["p"], (1, .5, .1), 6, 2, .6, .5, 2)
            if end: self.fx.burst(s["p"], col, 9 if k == "water" else 24, 3.5, .17)
            elif s["t"] > 0: keep.append(s)
        self.shots = keep

    def freeze(self, p):
        for i in self.ice:
            if math.hypot(i[0] - p.x, i[1] - p.y) < 2: i[2] = 60; return
        n = self.ice_model.copyTo(self.render)
        n.setPos(p.x, p.y, 0); n.setH(random.uniform(0, 360))
        self.ice.append([p.x, p.y, 60, n])
        self.fx.burst(p, (.7, .9, 1), 30, 5)

    # ------------------------------------------------------ world upkeep
    def _world(self, dt):
        for s in self.spots:
            if s.timer > 0:
                s.timer -= dt
                if s.timer <= 0: s.regrow()
            elif not s.locked:
                d = (s.pos - self.pos).length()
                if d < 45:
                    if s.kind in ("moonpearl", "starfrag", "gear", "siren", "cloudfruit"): s.item.setH(self.time * 40)
                    if random.random() < dt * 1.6:
                        self.fx.emit(s.reach + Vec3(random.gauss(0, .3), random.gauss(0, .3), 0), (0, 0, .7), INGREDIENTS[s.kind][1], .08, 1.3)
        for s in self.slimes: s.update(dt, self)
        for i in self.ice:
            i[2] -= dt
            if i[2] < 5: i[3].setZ(-.35 * (1 - i[2] / 5))
            if i[2] <= 0: i[3].removeNode()
        self.ice = [i for i in self.ice if i[2] > 0]
        if self.lantern:
            self.lantern[1] -= dt
            self.fx.glow(self.lantern[0], (1, .9, .6), .9, .9)
            if self.lantern[1] <= 0: self.lantern = None
        if self.beacon_t > 0:
            self.beacon_t -= dt
            for p, c in self.beacons:
                for i in range(9): self.fx.glow(p + Vec3(0, 0, 1 + i * 2.2), c, 1.2, .35)
        d = (self.pos - Vec3(0, -6, FLOOR))
        o = 1.2 * smooth((4 - d.length()) / 1.8)
        for (n, x0), s in zip(self.world.doors, (-1, 1)):
            n.setX(n.getX() + (x0 + s * o - n.getX()) * min(1, dt * 8))
        for h, (n, _) in self.shelf.items():
            if h in self.owned: n.setH(self.time * 35)
        for name, label, col in (("bubble", "bubble", (.4, .9, 1)), ("lowg", "moon jump", (.5, .5, 1)), ("sugar", "sugar rush", (1, .5, .7))):
            t = getattr(self, name)
            if t > 0:
                setattr(self, name, t - dt)
                a = self.time * 5
                for i in range(2): self.fx.emit(self.pos + Vec3(math.cos(a + i * 3.14) * .8, math.sin(a + i * 3.14) * .8, .15), (0, 0, .6), col, .13, .6)
                if t > 5 >= t - dt: self.toast(f"Your {label} is fading!")
        if self.grounded and self.time - self.last_fly > .3:
            self.energy = min(1, self.energy + dt / FLIGHT_RECHARGE)
            if self.energy > .35: self.tired = False
        self.king.update(dt, self)
        for p in self.pads:
            p[3] -= dt
            if p[3] < 2: p[4].setScale(max(.05, p[3] / 2))
            if p[3] <= 0: p[4].removeNode()
        self.pads = [p for p in self.pads if p[3] > 0]
        if self.pal:
            p, n = self.pal[0], self.pal[2]
            self.pal[1] -= dt
            goal = min((q for q in self.spots if q.ready and (q.pos - self.pos).length() < 16 and abs(q.pos.z - self.pos.z) < 7),
                       key=lambda q: (q.pos - p).length(), default=None)
            to = (goal.pos if goal else self.pos) - p
            if to.length() > 45: p = Vec3(self.pos)
            elif to.length() > (.8 if goal else 2.2):
                n.setH(math.degrees(math.atan2(-to.x, to.y)))
                to.normalize(); p = p + to * 10 * dt
            elif goal: self.pick(goal)
            p.z = goal.pos.z if goal else max(self.world.ground(p.x, p.y), min(self.pos.z, p.z)) if not self.grounded else self.pos.z
            self.pal[0] = p
            n.setPos(p + Vec3(0, 0, abs(math.sin(self.time * 9)) * .45))
            if self.pal[1] <= 0:
                self.fx.burst(p, (.5, .9, 1), 30, 3); n.removeNode(); self.pal = None
                self.toast("Your slime pal hops away. Bye!")
        self.warp_cool -= dt
        for p, c, dest, label, face in self.world.portals:
            d = (p - self.pos - Vec3(0, 0, .9)).length()
            if d < 60:
                self.fx.glow(p + Vec3(0, 0, .15), c, 2.1 + .1 * math.sin(self.time * 3), .5)
                a = random.uniform(0, 6.28)
                q = Vec3(math.cos(a) * math.cos(math.radians(face)), math.cos(a) * math.sin(math.radians(face)), math.sin(a)) * 1.3
                if random.random() < dt * 25: self.fx.emit(p + q, -q * 1.1, c, .12, 1)
            if d < 1.15 and self.warp_cool <= 0:
                h = -90 if label == "Home" else 180
                self.teleport(Vec3(dest.x, dest.y, self.world.ground(dest.x, dest.y)), h)
                break
        b = biome(self.pos.x, self.pos.y)
        if b != self.region:
            self.region_t = getattr(self, "region_t", 0) + dt
            if self.region_t > .8:            # ignore flicker along borders
                self.region, self.region_t = b, 0
                self.toast("~ " + W.BIOME_NAMES[b] + " ~")
        else: self.region_t = 0
        # drifting particles: (rate, colour, size, velocity, life)
        air = {"snow": (40, (.6, .65, .7), .05, (.6, .2, -2.5), 3), "cherry": (14, (.75, .35, .5), .07, (1.1, .5, -1.0), 6),
               "mushroom": (12, (.35, .5, .9), .07, (.1, .2, .5), 5), "volcano": (16, (1, .35, .08), .05, (.5, .3, 1.6), 4),
               "swamp": (8, (.6, .9, .2), .07, (.3, -.2, .15), 4),
               "cave": (12, (.5, .4, 1), .06, (.1, .1, .25), 5), "candy": (10, (1, .6, .8), .07, (.4, .2, -.7), 6)}.get(b)
        inside = abs(self.pos.x) < 9 and abs(self.pos.y) < 7
        if air and not inside and random.random() < dt * air[0]:
            up = random.uniform(2, 6) if air[3][2] < 0 else random.uniform(-1.5, 2.5)
            self.fx.emit(self.eye() + Vec3(random.uniform(-11, 11), random.uniform(-11, 11), up), air[3], air[1], air[2], air[4], 0, air[2])
        vx, vy = VOLCANO
        if math.hypot(self.pos.x - vx, self.pos.y - vy) < 190 and random.random() < dt * 16:      # eruption sparks
            self.fx.emit((vx + random.gauss(0, 4), vy + random.gauss(0, 4), 28), (random.gauss(0, 3), random.gauss(0, 3), random.uniform(9, 17)), (1, .38, .08), .7, 3.2, -8, .2)

    def _pot(self, dt):
        b = POT + Vec3(0, 0, .12)
        if self.pot_fire:
            for _ in range(2):
                if random.random() < dt * 45:
                    self.fx.emit(b + Vec3(random.gauss(0, .2), random.gauss(0, .2), -.85), (0, 0, random.uniform(.5, 1.1)), (1, .4, .08), .2, .5)
        self.liquid.show() if self.pot_water else self.liquid.hide()
        if self.pot_water:
            self.liquid.setColorScale(*self.pot_col, 1)
            if self.pot_fire and random.random() < dt * 9:
                self.fx.emit(b + Vec3(random.gauss(0, .2), random.gauss(0, .2), .05), (0, 0, .5), self.pot_col * .5, .16, 1.6, 0, .4)
        if self.brewing:
            self.brewing[1] -= dt
            t = self.brewing[1]
            a = self.time * 9
            for i in range(3):
                q = a + i * 2.094
                self.fx.emit(b + Vec3(math.cos(q) * .5, math.sin(q) * .5, .1), (0, 0, 1.8), self.pot_col, .16, .9)
            if t <= 0: self.finish_brew(self.brewing[0])
        keep = []
        for f in self.flying:                 # finished hand floats to the cabinet
            f[1] += dt / 3.2
            t = f[1]
            a, c = POT + Vec3(0, 0, .3), self.world.slots[f[0]]
            if t < .4: p = a + Vec3(0, 0, smooth(t / .4) * .75)
            else: p = a + Vec3(0, 0, .75) + (c - a - Vec3(0, 0, .75)) * smooth((t - .4) / .6)
            f[2].setPos(p); f[2].setH(self.time * 200)
            col = HANDS[f[0]][1]
            self.fx.emit(p, (random.gauss(0, .5), random.gauss(0, .5), .2), col, .12, .8, -1)
            self.fx.glow(p, col, .55, .5)
            if t >= 1:
                f[2].removeNode()
                self.fx.burst(c, col, 40, 2.5, .15); self.sfx("chime")
                self.toast(f"{HANDS[f[0]][0]} is stored in your cabinet")
                self.refresh_hands()
                if len(self.owned) == len(HANDS): self.open("win")
            else: keep.append(f)
        self.flying = keep

    # ------------------------------------------------------ brewing
    def gain(self, kind, n=1):
        self.bag[kind] = self.bag.get(kind, 0) + n
        self.seen.add(kind)
        h = self.next_hand()
        need = RECIPES[h].get(kind, 0) if h else 0
        left = need - self.have(kind)
        self.toast(f"+{n} {INGREDIENTS[kind][0]}" + (f"  ({left} more for {HANDS[h][0]})" if left > 0 else
                   f"  (enough for {HANDS[h][0]})" if need else ""))
        self.save_game()

    def add_to_pot(self, k):
        if self.bag.get(k, 0) > 0 and len(self.pot) < POT_SIZE and self.pot_water and not self.brewing:
            self.bag[k] -= 1; self.pot.append(k)
            c = Vec3(*INGREDIENTS[k][1])
            self.pot_col = self.pot_col * .5 + c * .5
            self.fx.burst(POT + Vec3(0, 0, .2), c, 20, 2, .14)
            self.sfx("water")
        self.open("pot")

    def empty_pot(self):
        if self.brewing: return
        for k in self.pot: self.bag[k] = self.bag.get(k, 0) + 1
        self.pot = []
        self.pot_col = Vec3(.1, .4, .85)
        self.open("pot")

    def fill_recipe(self, h):
        """Put a known recipe straight into the pot."""
        self.empty_pot()
        if self.pot_water and not self.brewing and self.can_brew(h):
            for k, n in RECIPES[h].items():
                for _ in range(n): self.add_to_pot(k)

    def can_brew(self, h): return all(self.bag.get(k, 0) >= n for k, n in RECIPES[h].items())

    def brew(self):
        if not (self.pot and self.pot_water and self.pot_fire) or self.brewing: return
        self.close()
        have = {k: self.pot.count(k) for k in self.pot}
        self.brewing = [next((h for h, r in RECIPES.items() if r == have), None), 2.6]
        self.sfx("wind")

    def finish_brew(self, h):
        self.brewing = None
        p = POT + Vec3(0, 0, .3)
        if not h or h in self.owned:
            for k in self.pot: self.bag[k] = self.bag.get(k, 0) + 1
            self.pot = []
            self.pot_col = Vec3(.1, .4, .85)
            self.fx.burst(p, (.35, .4, .3), 40, 3, .4); self.sfx("fizzle")
            self.toast("You already own that hand. Ingredients returned." if h else "Fizzle... not a real recipe. Ingredients returned.")
            return
        self.pot, self.pot_water = [], False
        self.owned.append(h)
        if self.track == h: self.track = None
        self.fx.burst(p, HANDS[h][1], 90, 6, .3, 1.2); self.sfx("brew")
        n = self.world.root.attachNewNode("newhand")
        q = self.hand_models[h]["R"].copyTo(n); q.setScale(.22); q.setP(90)
        n.setPos(p)
        self.flying.append([h, 0, n])
        self.toast(f"You brewed the {HANDS[h][0]}!")
        self.save_game()

    # ------------------------------------------------------ interaction
    def focus(self):
        """The thing the player is looking at: (prompt, action)."""
        e, f, best, out = self.eye(), self.forward(), .80, None

        def test(p, prompt, act, reach=3.0):
            nonlocal best, out
            v = p - e
            l = v.length()
            if l < reach:
                v.normalize()
                d = v.dot(f)
                if d > best: best, out = d, (prompt, act)
        test(POT, "Use the pot", lambda: self.open("pot"), 3.2)
        for dx in (-1.6, 0, 1.6): test(W.CABINET + Vec3(dx, 0, 0), "Open hand cabinet", lambda: self.open("cabinet"), 3.4)
        test(W.BOOK, "Read recipe book", lambda: self.open("book"), 2.8)
        test(W.BED, "Sleep until morning", self.sleep)
        for s in self.spots:
            if s.ready and (s.pos - self.pos).length() < 4:
                test(s.reach, "Pick " + INGREDIENTS[s.kind][0], lambda s=s: self.pick(s), 3.4)
            elif s.locked and (s.pos - self.pos).length() < 4:
                test(s.pos + Vec3(0, 0, .7), {"fire": "Brambles (burn with Fire)", "water": "Dry sprout (needs Water)",
                     "earth": "Cracked boulder (needs Earth Hand)", "lightning": "Obelisk (needs Lightning Hand)",
                     "magma": "Obsidian lump (needs Magma Hand)", "music": "Sleeping clam (needs Music Hand)", "time": "Hourglass shrine (needs Time Hand)",
                     "crystal": "Echo stone (needs Crystal Hand)", "meteor": "Sealed vault (needs Meteor Hand)"}[s.gate], None, 3.6)
        return out

    def pick(self, s):
        s.pick()
        self.fx.burst(s.reach, INGREDIENTS[s.kind][1], 22, 2.5, .13); self.sfx("pickup")
        self.gain(s.kind)

    def sleep(self):
        self.clock = .30
        for s in self.spots:
            if s.timer > 0: s.regrow()
        self.toast("Good morning! Everything has regrown."); self.sfx("chime")

    def interact(self):
        if self.panel:
            if self.panel_kind != "pause": self.close()
            return
        f = self.focus()
        if f and f[1]: f[1]()

    # ------------------------------------------------------ HUD
    def _hud(self):
        for name, col in (("done", (.55, 1, .55, 1)), ("need", (1, .85, .5, 1))):
            p = TextProperties(); p.setTextColor(*col)
            TextPropertiesManager.getGlobalPtr().setProperties(name, p)
        def text(parent, x, y, s, align=TextNode.ALeft, **k):
            t = OnscreenText("", parent=parent, pos=(x, y), scale=s, align=align, fg=k.pop("fg", INK),
                             shadow=(0, 0, 0, .8), mayChange=True, **k)
            t.textNode.setCardColor(.03, .03, .08, .5)
            t.textNode.setCardAsMargin(.4, .4, .25, .2)
            t.textNode.setCardDecal(True)
            return t
        self.t_quest = text(self.a2dTopLeft, .06, -.09, .045)
        self.t_bag = text(self.a2dTopRight, -.05, -.09, .042, TextNode.ARight)
        self.t_left = text(self.a2dBottomLeft, .06, .10, .048)
        self.t_right = text(self.a2dBottomRight, -.06, .10, .048, TextNode.ARight)
        self.t_prompt = text(self.aspect2d, 0, -.22, .055, TextNode.ACenter)
        self.t_toast = text(self.aspect2d, 0, .62, .055, TextNode.ACenter)
        self.t_keys = text(self.a2dBottomCenter, 0, .04, .034, TextNode.ACenter, fg=(1, 1, 1, .9))
        self.t_keys.setText("WASD move   Shift run   Space jump   E use   R recipes   Tab bag   Esc menu")
        self.cross = OnscreenText("+", parent=self.aspect2d, pos=(0, -.015), scale=.06, fg=(1, 1, 1, .75), shadow=(0, 0, 0, .5))
        self.compass = self.a2dTopCenter.attachNewNode("compass")
        DirectFrame(parent=self.compass, frameColor=(.03, .03, .08, .45), frameSize=(-.62, .62, -.095, -.025))
        self.marks = [(OnscreenText(n, parent=self.compass, pos=(0, -.072), scale=.038, mayChange=True, shadow=(0, 0, 0, 1),
                                    fg=(1, .85, .4, 1) if n == "HOME" else INK), x, y) for n, x, y in PLACES]

        def bar(parent, y, w, col, text):
            return DirectWaitBar(parent=parent, pos=(0, 0, y), range=1, value=1, frameSize=(-w, w, -.024, .024), frameColor=(.03, .03, .08, .6),
                                 barColor=col, text=text, text_scale=.036, text_fg=INK, text_shadow=(0, 0, 0, 1), text_pos=(0, -.011))
        self.bar_fly = bar(self.a2dBottomCenter, .15, .32, (.75, .55, 1, 1), "Flight energy")
        self.bar_king = bar(self.a2dTopCenter, -.15, .55, (1, .35, .65, 1), "King Slime")

    def toast(self, s):
        if self.toasts and self.toasts[-1][0] == s: self.toasts[-1][1] = 3
        else: self.toasts = (self.toasts + [[s, 3.0]])[-4:]

    def next_hand(self):
        return self.track or next((h for h in RECIPES if h not in self.owned), None)

    def have(self, k): return self.bag.get(k, 0) + self.pot.count(k)

    def quest(self):
        tip = ""
        if len(self.owned) == 2 and not self.pot_water:
            tip = "Fill the pot: aim at it and\ncast WATER (left mouse)"
        elif len(self.owned) == 2 and not self.pot_fire:
            tip = "Light the hearth: aim at the pot\nand cast FIRE (right mouse)"
        if tip and not self.track and not any(self.bag.values()): return tip
        h = self.next_hand()
        if not h: return f"All {len(HANDS)} hands collected.\nThe world is yours, Archmage!"
        s = f"{'Tracking' if self.track else 'Next'}: {HANDS[h][0]}\n"
        ready = True
        for k, n in RECIPES[h].items():
            got = self.have(k)
            if got >= n:
                s += f"\1done\1  {n}/{n} {INGREDIENTS[k][0]} - done\2\n"
            else:
                ready = False
                s += f"\1need\1  {got}/{n} {INGREDIENTS[k][0]} - {n - got} more\2\n       {INGREDIENTS[k][2]}\n"
        if ready:
            miss = " and ".join(w for w, ok in (("water", self.pot_water), ("fire", self.pot_fire)) if not ok)
            s += "\1done\1Ready! Brew it in the pot at HOME\2\n" + (f"\1need\1The pot still needs {miss}\2\n" if miss else "")
        return s + ("\n" + tip if tip else "")

    def _update_hud(self, dt):
        self.t_quest.setText(self.quest())
        self.t_left.setText("Left click\n" + HANDS[self.equip["L"]][0])
        self.t_right.setText("Right click\n" + HANDS[self.equip["R"]][0])
        self.t_bag.setText("\n".join(f"{INGREDIENTS[k][0]}  x{n}" for k, n in self.bag.items() if n))
        f = None if self.panel else self.focus()
        self.t_prompt.setText("" if not f else ("[E]  " if f[1] else "") + f[0])
        self.bar_fly["value"] = self.energy
        self.bar_fly["barColor"] = (.9, .3, .3, 1) if self.tired else (.75, .55, 1, 1)
        self.bar_king["value"] = max(0, self.king.hp / King.MAX)
        fly = not self.panel and (self.energy < 1 or any(h in FLIGHT for h in self.equip.values()))
        self.bar_fly.show() if fly else self.bar_fly.hide()
        self.bar_king.show() if self.king.awake(self) and not self.panel else self.bar_king.hide()
        for t in self.toasts: t[1] -= dt
        self.toasts = [t for t in self.toasts if t[1] > 0]
        self.t_toast.setText("" if self.panel else "\n".join(t[0] for t in self.toasts))
        for t in (self.cross, self.t_quest, self.t_bag, self.t_keys):
            t.hide() if self.panel else t.show()
        used = []           # labels never overlap: HOME wins, then the nearest place
        for t, x, y in sorted(self.marks, key=lambda m: -1 if m[0].getText() == "HOME" else math.hypot(m[1] - self.pos.x, m[2] - self.pos.y)):
            dx, dy = x - self.pos.x, y - self.pos.y
            rel = (math.degrees(math.atan2(-dx, dy)) - self.h + 180) % 360 - 180
            if realm_of(y) == realm_of(self.pos.y) and abs(rel) < 62 and math.hypot(dx, dy) > 14 and all(abs(rel - u) > 21 for u in used):
                used.append(rel); t.show(); t.setX(-rel / 62 * .55)
            else: t.hide()

    # ------------------------------------------------------ panels
    def close(self):
        if self.panel: self.panel.destroy()
        self.panel = self.panel_kind = self.page = None
        self.capture(True)

    def open(self, kind):
        if self.panel: self.panel.destroy()
        self.panel_kind = kind
        self.held.clear(); self.keys.clear()
        if self.captured or OFFSCREEN: self.capture(False)
        self.panel = DirectFrame(frameColor=PANEL, frameSize=(-1.45, 1.45, -.9, .86), relief=DGG.FLAT, state=DGG.NORMAL)
        self.panel.setScale(min(1, self.getAspectRatio() / 1.5))
        getattr(self, "_p_" + kind)()

    def _label(self, s, x, y, size=.045, col=INK, align=TextNode.ALeft, wrap=None):
        return DirectLabel(parent=self.panel, text=s, text_fg=col, text_align=align, text_scale=size, pos=(x, 0, y),
                           frameColor=(0, 0, 0, 0), text_wordwrap=wrap)

    def _button(self, s, x, y, cmd, args=(), w=.2, on=True, col=ACCENT, k=1):
        c = col if on else (.2, .2, .26, 1)
        return DirectButton(parent=self.panel, text=s, text_scale=.042 * k, text_pos=(0, -.013 * k), text_fg=INK if on else (.5, .5, .55, 1),
                            pos=(x, 0, y), frameSize=(-w, w, -.042 * k, .042 * k), relief=DGG.FLAT, command=cmd, extraArgs=list(args),
                            frameColor=(c, tuple(v * .8 for v in c[:3]) + (1,), tuple(min(1, v * 1.25) for v in c[:3]) + (1,), c),
                            state=DGG.NORMAL if on else DGG.DISABLED, rolloverSound=None, clickSound=None)

    def _chip(self, col, x, y, s=.028):
        DirectFrame(parent=self.panel, frameColor=(*col, 1), frameSize=(-s, s, -s, s), pos=(x, 0, y))

    def _title(self, s, sub=""):
        self._label(s, 0, .73, .085, (1, .87, .5, 1), TextNode.ACenter)
        if sub: self._label(sub, 0, .645, .042, (.75, .75, .88, 1), TextNode.ACenter)
        self._button("Close", 1.28, .76, self.close, w=.11, col=(.4, .22, .32, 1))

    def _p_pot(self):
        ok = self.pot_water and self.pot_fire
        self._title("The Pot", ("Water: ready" if self.pot_water else "Water: EMPTY, cast Water at the pot") + "     " +
                    ("Fire: lit" if self.pot_fire else "Fire: OUT, cast Fire at the pot"))
        self._label("Your ingredients (click to add)", -1.37, .53, .045)
        have = [k for k in INGREDIENTS if self.bag.get(k, 0)]
        for i, k in enumerate(have):
            x, y = -1.34 + (i // 14) * .60, .44 - (i % 14) * .088
            self._chip(INGREDIENTS[k][1], x, y, .024)
            self._button(f"{INGREDIENTS[k][0]}  x{self.bag[k]}", x + .30, y, self.add_to_pot, [k], .255, self.pot_water and len(self.pot) < POT_SIZE, k=.88)
        if not have: self._label("Nothing yet. Go out and explore!", -1.37, .42, .04, (.7, .7, .8, 1))
        self._label(f"In the pot ({len(self.pot)}/{POT_SIZE})", -.02, .53, .045)
        for i, k in enumerate(self.pot):
            self._chip(INGREDIENTS[k][1], 0, .43 - i * .08); self._label(INGREDIENTS[k][0], 0.06, .418 - i * .08, .042)
        self._button("BREW", .22, -.12, self.brew, w=.2, on=bool(self.pot) and ok, col=(.85, .4, .12, 1))
        self._button("Empty", .22, -.23, self.empty_pot, w=.2, on=bool(self.pot))
        need = ("Add water first" if not self.pot_water else "Light the fire first" if not self.pot_fire else
                "Add ingredients" if not self.pot else "")
        if need: self._label(need, .22, -.05, .042, (1, .7, .5, 1), TextNode.ACenter)
        if not self.pot_water: self._button("Fill with water", .22, -.40, self._ready_pot, ["water"], .24, col=(.12, .40, .80, 1))
        if not self.pot_fire: self._button("Light the fire", .22, -.51, self._ready_pot, ["fire"], .24, col=(.85, .30, .08, 1))
        todo = [h for h in RECIPES if h not in self.owned]
        todo = sorted(todo, key=lambda h: not self.can_brew(h))[:15]      # ready ones first
        self._label("Quick fill" if todo else "Every hand brewed!", .66, .53, .045)
        for i, h in enumerate(todo):
            y = .44 - i * .078
            self._chip(HANDS[h][1], .69, y, .024)
            self._button(HANDS[h][0], 1.03, y, self.fill_recipe, [h], .28, self.pot_water and self.can_brew(h), k=.82)

    def _ready_pot(self, k):
        self.hit_pot(k)
        self.fx.burst(POT, HANDS[k][1], 40, 3, .2)
        self.open("pot")

    def _p_cabinet(self):
        self._title("Hand Cabinet", f"{len(self.owned)} of {len(HANDS)} hands. Choose which to wear")
        for i, h in enumerate(HANDS):
            x, y = -1.36 + (i // 12) * 1.42, .54 - (i % 12) * .115
            own = h in self.owned
            self._chip(HANDS[h][1] if own else (.18, .18, .22), x, y, .036)
            self._label(HANDS[h][0] if own else "Empty shelf", x + .07, y, .046, INK if own else (.45, .45, .5, 1))
            self._label(HANDS[h][2] if own else "Brew more hands in the pot", x + .07, y - .04, .03, (.68, .68, .8, 1))
            if own:
                for s, q, n in (("L", .86, "Left"), ("R", 1.14, "Right")):
                    on = self.equip[s] == h
                    self._button("Worn" if on else n, x + q, y, self.equip_hand, [s, h], .125, not on, k=.85)

    def _p_book(self):
        self._title("Recipe Book", "Track a recipe to show it on screen")
        names = list(RECIPES)
        pages = (len(names) + 11) // 12
        if self.page is None: self.page = names.index(self.next_hand()) // 12 if self.next_hand() else 0
        for p in range(pages):
            self._button(f"Page {p + 1}", (p - (pages - 1) / 2) * .34, -.80, self._turn, [p], .14, p != self.page)
        for i, h in enumerate(names[self.page * 12:self.page * 12 + 12]):
            r = RECIPES[h]
            x, y = -1.36 + (i // 6) * 1.42, .50 - (i % 6) * .205
            own = h in self.owned
            self._chip(HANDS[h][1], x, y - .01, .04)
            self._label(HANDS[h][0], x + .08, y, .046, (.6, .95, .6, 1) if own else INK)
            self._label(HANDS[h][2], x + .08, y - .042, .031, (.68, .68, .8, 1))
            parts = [f"{n} {INGREDIENTS[k][0]}" + ("" if own else f" ({min(self.have(k), n)}/{n})") for k, n in r.items()]
            self._label("  +  ".join(parts[:2]) + ("  +\n" + "  +  ".join(parts[2:]) if parts[2:] else ""), x + .08, y - .08, .031, (1, .87, .6, 1))
            if own: self._label("Brewed", x + 1.12, y - .01, .04, (.6, .95, .6, 1), TextNode.ACenter)
            else: self._button("Tracking" if self.next_hand() == h else "Track", x + 1.12, y, self._track, [h], .14, self.next_hand() != h, k=.85)

    def _turn(self, p):
        self.page = p; self.open("book")

    def _track(self, h):
        self.track = h; self.sfx("click"); self.open("book")

    def _p_bag(self):
        self._title("Ingredients", "Where everything grows, and what you carry")
        for i, (k, (n, c, where)) in enumerate(INGREDIENTS.items()):
            x, y = -1.38 + (i // 10) * .95, .52 - (i % 10) * .135
            self._chip(c, x, y, .03)
            self._label(f"{n}  x{self.bag.get(k, 0)}", x + .06, y, .042)
            self._label(where, x + .06, y - .042, .029, (.72, .72, .85, 1))

    def _p_pause(self):
        self._title("Wixx", "Your game saves automatically")
        for i, s in enumerate(("Mouse: look (arrow keys also work)", "Left / right click: cast with that hand, hold to repeat",
                               "WASD: move     Shift: run     Space: jump", "E: use or pick up     R: recipe book     Tab: ingredients",
                               "F11: fullscreen", "The compass at the top points to home and every region.")):
            self._label(s, 0, .48 - i * .08, .045, align=TextNode.ACenter)
        self._button("Resume", 0, -.15, self.close, w=.3)
        self._button("Save now", 0, -.27, self._save_now, w=.3, col=(.15, .50, .32, 1))
        self._button("New game", 0, -.39, self._confirm_new, w=.3, col=(.35, .3, .4, 1))
        self._button("Save and quit", 0, -.51, self.userExit, w=.3, col=(.5, .22, .28, 1))

    def _save_now(self):
        try:
            self.save_game()
            msg, col = "Game saved!", (.55, 1, .55, 1)
        except OSError as e:
            msg, col = f"Could not save: {e.strerror}", (1, .5, .4, 1)
        self.sfx("chime")
        self.open("pause")
        self._label(msg, .36, -.285, .045, col)

    def _confirm_new(self):
        self._label("This erases your saved progress.", 0, -.64, .042, (1, .7, .6, 1), TextNode.ACenter)
        self._button("Erase and restart", 0, -.73, self.new_game, w=.3, col=(.8, .2, .2, 1))

    def _p_win(self):
        self.won = True
        self._title("Archmage!", f"You brewed all {len(HANDS)} hands")
        self._label("The Cosmos Hand rests in your cabinet.\n\nPut it on near a cluster of plants or vaults,\nand everything opens at once.", 0, .3, .065, align=TextNode.ACenter)
        self._button("Keep playing", 0, -.35, self.close, w=.3)

    def new_game(self):
        self.use_save = False
        if SAVE.exists(): SAVE.unlink()
        self.exitFunc = None
        if os.environ.get("WIXX_LAUNCHER"): sys.exit(42)      # the launcher starts a fresh game
        os.execv(sys.executable, [sys.executable, str(HERE / "main.py")])

    # ------------------------------------------------------ sound and saving
    def sfx(self, n):
        s = self.sounds.get(n)
        if s: s.setPlayRate(random.uniform(.94, 1.06)); s.play()

    def state(self):
        bag = dict(self.bag)
        for k in self.pot: bag[k] = bag.get(k, 0) + 1
        return {"owned": self.owned, "equip": self.equip, "bag": bag, "clock": self.clock, "track": self.track,
                "water": self.pot_water, "fire": self.pot_fire,
                "pos": list(self.safe), "look": self.h,
                "recall": list(self.recall) if self.recall else None}

    def save_game(self):
        if not self.use_save: return
        tmp = SAVE.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state()))
        tmp.replace(SAVE)

    def load_game(self):
        if not SAVE.exists(): return
        try: self.restore(json.loads(SAVE.read_text()))
        except (ValueError, KeyError, TypeError, AttributeError):
            bad = SAVE.with_suffix(".broken.json")
            SAVE.replace(bad)
            print("Save file was unreadable; moved to", bad)

    def restore(self, d):
        owned = [h for h in d["owned"] if h in HANDS]
        equip = {s: d["equip"][s] for s in "LR"}
        if not all(h in owned for h in equip.values()): raise ValueError("bad equip")
        bag = {k: int(n) for k, n in d["bag"].items() if k in INGREDIENTS}
        self.owned, self.equip, self.bag = owned, equip, bag
        self.clock, self.track = float(d["clock"]), d["track"] if d["track"] in RECIPES else None
        self.pot_water, self.pot_fire = bool(d["water"]), bool(d["fire"])
        if "pos" in d:           # older saves have no position
            self.safe = Vec3(*map(float, d["pos"]))
            self.pos, self.h = Vec3(self.safe), float(d["look"])
        self.recall = Vec3(*map(float, d["recall"])) if d.get("recall") else None


if __name__ == "__main__":
    Game().run()
