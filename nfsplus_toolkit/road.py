# The light sources of the car: the empties MOUNT_LIGHT_.
#
# HEAD, TAIL and PLATE are lights of the game: the empty gives them only a place. Each other name is an extra light of the addon, and its settings are on the empty. The empty of the left side is
# enough, because the addon mirrors it.
#
# A choice of an option changes the lights through its lists: an extra light in Show is on only with that choice, a second HEAD, TAIL or PLATE
# in Show takes the place of the first one, and a light under a moved object moves with it.
import json
import re

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import lights, materials, options, textures
from .car import adopt, below, is_light, root_of

# The game keeps the direction of its lights, and the empty shows it (frame of Blender).
SHINES = {"HEAD": (0, -1, 0), "TAIL": (0, 0.91, -0.42), "PLATE": (0, 0, -1)}
MIDDLE = 0.05  # a light nearer to X 0 has no other side (m)
GAME = {"HEAD": ("Headlights", "headlight"), "TAIL": ("Taillights", "tail"), "PLATE": ("License plate", "")}
NAME = re.compile(r"(?i)^MOUNT_LIGHT_(.+?)(_[LR])?(\.\d+)?$")
MADE = re.compile(r"(?i)^MOUNT_LIGHT_.+_[VM]\d+(_[LR])?$")  # the empties that the export adds for the choices
OUTSIDE = 0.05  # from the surface of the lamp to the light (m)
RIGHT = "_right"  # the end of the id of a right light with its own direction
MOST, MOST_SHADOWS = 16, 8  # the limits of the addon
FUNCTIONS = [("running", "Running light", "On together with the headlights"), ("brake", "Brake light", ""), ("reverse", "Reverse light", ""),
             ("blinkers", "Blinkers", "The game has one signal for both sides, thus the left and the right light flash together"),
             ("always", "Always on", ""), ("strobe", "Strobe", "")]
# id -> (label, the name of the empty, function, color (sRGB), intensity, flare)
PRESETS = {
    "fog": ("Fog light", "FOG", "running", (1, 1, 1), 20, True),
    "drl": ("Running light", "DRL", "running", (1, 1, 1), 5, False),
    "tail": ("Second taillight", "TAIL_INNER", "running", (1, 0.05, 0.02), 5, False),
    "brake": ("Brake light", "BRAKE", "brake", (1, 0.05, 0.02), 10, False),
    "reverse": ("Reverse light", "REVERSE", "reverse", (1, 1, 1), 10, False),
    "blinker": ("Blinker", "BLINKER", "blinkers", (1, 0.45, 0), 10, False),
}


# ---- the empties ------------------------------------------------------------------------------------------------------------------------

def split_name(ob):
    """(the name, the side "_L", "_R" or "", the number of Blender ".001" or "") of a light mount, or None."""
    m = NAME.match(ob.name) if is_light(ob) else None
    return (m[1].upper(), (m[2] or "").upper(), m[3] or "") if m else None


class Lamp:
    """The empties of one light source: the left one and the right one, or one in the middle."""

    def __init__(self, name, number):
        self.name, self.number, self.sides = name, number, {}

    @property
    def main(self):
        """The empty with the settings."""
        return next((self.sides[s] for s in ("_L", "", "_R") if s in self.sides and self.sides[s].nfsplus_light.extra),
                    next(self.sides[s] for s in ("_L", "", "_R") if s in self.sides))

    @property
    def extra(self):
        return self.name not in GAME and self.main.nfsplus_light.extra


def lamps_of(objects):
    out = {}
    for ob in sorted(filter(is_light, objects), key=lambda ob: ob.name):
        name, side, number = split_name(ob)
        out.setdefault((name, number), Lamp(name, number)).sides[side] = ob
    return list(out.values())


def lamp_with(context, ob):
    root = root_of(context)
    return next((x for x in lamps_of(below(root) if root else ()) if ob in x.sides.values()), None)


def can_flare(ob):
    """Only the lights to the front have a flare: a fog light or a running light."""
    return ob.nfsplus_light.function in {"running", "always", "strobe"} and direction_of(ob.matrix_world)[2] > 0


def show_game(ob, kind):
    """The empty of a light of the game shows its direction. The modder cannot turn it."""
    ob.empty_display_type, ob.empty_display_size = "SINGLE_ARROW", 0.2
    ob.lock_rotation = (False,) * 3
    aim(ob, Vector(SHINES[kind]))
    ob.lock_rotation = (True,) * 3


def light_id(lamp):
    return lamp.main.nfsplus_light.light_id or (lamp.name + lamp.number.replace(".", "_")).lower()


def beam_id(beam):
    return beam.light_id or "beam"


def direction_of(world):
    """The direction of a light in the frame of the car: the Z axis of its empty."""
    return options.to_car((world.to_3x3() @ Vector((0, 0, 1))).normalized())


def aim(ob, direction):
    """Turn an empty. direction: in the frame of Blender. The empty does not turn when it already has the direction."""
    world = ob.matrix_world.copy()
    if (world.to_3x3() @ Vector((0, 0, 1))).angle(direction, 9) > 0.01:
        ob.matrix_world = Matrix.LocRotScale(world.translation, Vector(direction).to_track_quat("Z", "Y"), world.to_scale())


# ---- the place of a new light -------------------------------------------------------------------------------------------------------------

def lit_center(objects, key):
    """The middle of the faces on the left side that glow evenly with a function."""
    _, group, channel, _, _ = lights.KEYS[key]
    found = []
    for ob in objects:
        bits = lights.bits_of(ob.data) if ob.type == "MESH" and ob.visible_get() else None
        if bits is None:
            continue
        on = (bits & group != 0) & (bits & channel != 0)
        if on.any():
            c = np.empty(len(bits) * 3, np.float32)
            ob.data.polygons.foreach_get("center", c)
            m = np.array(ob.matrix_world)
            c = c.reshape(-1, 3)[on] @ m[:3, :3].T + m[:3, 3]
            found.append(c[c[:, 0] >= 0] if (c[:, 0] >= 0).any() else c)
    return Vector(np.concatenate(found).mean(0).tolist()) if found else None


def place_for(context, kind):
    """The point of a new light in its lamp, or None. kind: a key of GAME, or "" for an extra light."""
    root = root_of(context)
    inside = below(root) if root else []
    if context.mode == "EDIT_MESH":
        at = [o.matrix_world @ f.calc_center_median() for o in context.objects_in_mode if o.type == "MESH" for f in bmesh.from_edit_mesh(o.data).faces if f.select]
        if at:
            left = [v for v in at if v.x >= 0] or at
            return sum(left, Vector()) / len(left)
    boxes = [b for o in context.selected_objects if o.type == "MESH" and len(o.data.vertices) for b in lights.lamps_of(o)]
    boxes = [b for b in boxes if b[0][0] + b[1][0] >= 0] or boxes
    key = GAME[kind][1] if kind else ""
    if key:  # the light of the bake is at the bulb
        bulbs = [o.matrix_world.translation for o in context.visible_objects if o.type == "LIGHT" and o.data.nfsplus_function == key]
        if boxes:
            bulbs = [b for b in bulbs if any((np.array(b) > lo - 0.05).all() and (np.array(b) < hi + 0.05).all() for lo, hi in boxes)]
        bulbs = [b for b in bulbs if b.x >= 0] or bulbs
        if bulbs:
            return sum(bulbs, Vector()) / len(bulbs)
    if kind == "PLATE" and not boxes:
        plates = [o for o in inside if o.type == "MESH" and o.visible_get() and any(s.material and materials.resolve(s.material)[0] == "PLATE" for s in o.material_slots)]
        if plates:
            lo, hi = lights.box_of(plates[0])
            return Vector(((lo[0] + hi[0]) / 2 + 0.1, (lo[1] + hi[1]) / 2, hi[2] + 0.03))
    if boxes:
        lo, hi = np.min([b[0] for b in boxes], 0), np.max([b[1] for b in boxes], 0)
        return Vector(((lo + hi) / 2).tolist())
    return lit_center(inside, key) if key else None if kind else context.scene.cursor.location.copy()


def in_front(context, at, front):
    """The point in front of the surface that a viewer sees there, thus the lamp does not hide the light."""
    way = Vector((0, 1 if front else -1, 0))
    hit, where, *_ = context.scene.ray_cast(context.evaluated_depsgraph_get(), Vector((at.x, -20 * way.y, at.z)), way)
    return Vector((at.x, (where.y if hit else at.y) - way.y * OUTSIDE, at.z))


def new_empty(context, name, at, front):
    ob = bpy.data.objects.new(name, None)
    ob.empty_display_type, ob.empty_display_size = "SINGLE_ARROW", 0.3
    ob.show_in_front, ob.show_name = True, True
    ob.matrix_world = Matrix.LocRotScale(at, Vector((0, -1 if front else 1, 0)).to_track_quat("Z", "Y"), None)
    context.scene.collection.objects.link(ob)
    adopt(context, ob)
    return ob


def select(context, ob):
    for o in context.selected_objects:
        o.select_set(False)
    if context.view_layer.objects.get(ob.name) is ob:
        ob.hide_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob


# ---- the export --------------------------------------------------------------------------------------------------------------------------------

def hexa(color):
    return "".join("%02x" % round(min(max(c, 0), 1) * 255) for c in color)


def entry_of(lamp, mounts, world):
    q = lamp.main.nfsplus_light
    way = [round(v, 3) + 0.0 for v in direction_of(world)]
    number = lambda v: round(float(v), 4)
    out = {"id": light_id(lamp), "function": q.function, "color": hexa(q.color), "intensity": number(q.intensity), "radius": number(q.radius),
           "angle": number(q.angle), "size": [number(v) for v in q.size], "direction": way, "emissive": q.emissive, "shadows": q.shadows}
    if can_flare(lamp.main):
        out["flare"] = "head" if q.flare else False
        if q.flare:
            out["flare_intensity"] = number(q.flare_intensity)
    if q.volumetric >= 0:
        out["volumetric"] = number(q.volumetric)
    if q.attenuation >= 0:
        out["attenuation_offset"] = number(q.attenuation)
    return {**options.loads(q.kept), **out, "mounts": mounts}


class Export:
    """The light mounts and the lights of a mod. worlds: {mount: its place}."""

    def __init__(self, scene, worlds, members):
        self.names = {}  # empty -> its name in the FBX
        self.more = []  # (name, place) of the empties for the choices
        self.lights, self.notes = [], []
        self.ids = {}  # the empty of an extra light -> the ids of its lights
        self.changes = {c.uid: {"lights": {}, "mounts": {}} for o in scene.nfsplus_options.options for c in o.choices}
        self.choices = [c for o in scene.nfsplus_options.options for c in o.choices]
        self.shown = {c.uid: set(members.of(c.show)) for c in self.choices}
        self.hidden = {c.uid: set(members.of(c.hide)) for c in self.choices}
        self.moves = {c.uid: [(set(members.of(m.rows)), options.matrix_of(m)) for m in c.moves] for c in self.choices}
        self.worlds, used = worlds, set()
        lamps = lamps_of(worlds)
        for lamp in lamps:
            if lamp.extra:
                name, n = lamp.name + lamp.number.replace(".", "_"), 2
                while name in used:
                    name, n = "%s_%d" % (lamp.name, n), n + 1
                used.add(name)
                self.add_extra(lamp, name)
        for name in sorted({x.name for x in lamps if not x.extra}):
            self.add_game([x for x in lamps if x.name == name and not x.extra], name)
        beam = scene.nfsplus_beam
        if beam.use or any(o.kind == "COLOR" and o.beam for o in scene.nfsplus_options.options):
            self.lights.insert(0, {**options.loads(beam.kept), "id": beam_id(beam), "game": "head", "color": hexa(beam.color), "flare_intensity": round(beam.flare, 3)})

    def moved(self, c, ob):
        """The place of an empty with a choice, or None."""
        found = [m for objects, m in self.moves[c.uid] if ob in objects]  # the last entry of an object counts
        return found[-1] @ self.worlds[ob] if found else None

    def add_moves(self, first, ob, name, side):
        """first: the name that the lights use. ob: the empty that is there with a choice."""
        for c in self.choices:
            shown = ob[c.uid] if isinstance(ob, dict) else ob
            world = self.moved(c, shown)
            if world is not None:
                target = "MOUNT_LIGHT_%s_M%d%s" % (name, len(self.more) + 1, side)
                self.more.append((target, world))
                self.changes[c.uid]["mounts"][first] = target
            elif self.names[shown] != first:
                self.changes[c.uid]["mounts"][first] = self.names[shown]

    def add_extra(self, lamp, name):
        only = next(iter(lamp.sides.values())) if len(lamp.sides) == 1 else None
        sides = {"": only} if only and abs(self.worlds[only].translation.x) < MIDDLE else lamp.sides
        for side, ob in sides.items():
            self.names[ob] = "MOUNT_LIGHT_%s%s" % (name, side)
            self.add_moves(self.names[ob], ob, name, side)
        both = ["_L", "_R"] if set(sides) & {"_L", "_R"} else [""]
        entries = [entry_of(lamp, ["MOUNT_LIGHT_%s%s" % (name, s) for s in both], self.worlds[lamp.main])]
        if {"_L", "_R"} <= set(sides):  # the addon mirrors the direction only for a side with no empty
            left, right = (direction_of(self.worlds[lamp.sides[s]]) for s in ("_L", "_R"))
            if max(abs(a - b) for a, b in zip(left, right)) > 0.02:
                entries = [entry_of(lamp, ["MOUNT_LIGHT_%s%s" % (name, s)], self.worlds[lamp.sides[s]]) for s in ("_L", "_R")]
                entries[1]["id"] += RIGHT
        objects = set(lamp.sides.values())
        self.ids.update({ob: [x["id"] for x in entries] for ob in objects})
        on = [c for c in self.choices if objects & self.shown[c.uid]]
        rows = {c.uid: g for c in self.choices for g in c.glows if g.kind == "LAMP" and g.lamp in objects}  # the list Glow
        for entry in entries:
            if on:
                entry["on"] = False
            for c in self.choices:
                change, g = {}, rows.get(c.uid)
                if c in on or objects & self.hidden[c.uid]:
                    change["on"] = c in on
                if g and not g.on:
                    change["on"] = False
                elif g:
                    change.update({"color": hexa(textures.to_srgb(np.array(g.color, float)))}, **({"on": True} if on or "on" in change else {}))
                if change:
                    self.changes[c.uid]["lights"][entry["id"]] = change
            self.lights.append(entry)

    def add_game(self, lamps, name):
        """The mounts of the game with one name: the first one, and the ones that a choice shows in its place."""
        for side in ("_L", "_R", ""):
            obs = [x.sides[side] for x in lamps if side in x.sides]
            listed = {ob: [c.uid for c in self.choices if ob in self.shown[c.uid]] for ob in obs}
            obs.sort(key=lambda ob: (bool(listed[ob]), ob.name))
            if not obs:
                continue
            first = "MOUNT_LIGHT_%s%s" % (name, side)
            self.names[obs[0]] = first
            for i, ob in enumerate(obs[1:], 2):
                if listed[ob]:
                    self.names[ob] = "MOUNT_LIGHT_%s_V%d%s" % (name, i, side)
                    self.more.append((self.names[ob], self.worlds[ob]))
                else:
                    self.notes.append((ob.name, "the second %s: not in the mod. Put it into Show of a choice" % first))
            self.add_moves(first, {c.uid: next((ob for ob in obs if c.uid in listed[ob]), obs[0]) for c in self.choices}, name, side)

    def of_color(self, scene, o):
        """The ids of the lights that get the color of an option."""
        return ([beam_id(scene.nfsplus_beam)] if o.beam else []) + [x for r in o.lamps for x in self.ids.get(r.object, ())]

    def of_choice(self, uid):
        return {k: v for k, v in self.changes[uid].items() if v}


def merged(mine, kept):
    """The "lights" of the manifest: the ones of the toolkit, then the ones of the read manifest that the toolkit has no empty for."""
    have = {x["id"].lower() for x in mine}
    return mine + [x for x in kept or [] if str(x.get("id", "")).lower() not in have]


# ---- Read manifest --------------------------------------------------------------------------------------------------------------------------

def color_of(value, old):
    if isinstance(value, str) and re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
        value = value.lstrip("#")
        return [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    return value[:3] if isinstance(value, list) and len(value) >= 3 else old


def read(context, data):
    """The "lights" of a manifest into the empties. Returns the lights that stay in the kept keys: the scene has no empty for them."""
    root, rest, ours = root_of(context), [], "toolkit" in data
    lamps = lamps_of(below(root) if root else ())
    ids = {light_id(l) for l in lamps if l.extra}
    for x in data.get("lights") or []:
        x = dict(x)
        if ours and x.get("id", "").endswith(RIGHT) and x["id"][:-len(RIGHT)].lower() in ids:
            continue  # the export makes it again
        if x.get("game") == "head":
            q = context.scene.nfsplus_beam
            if not ours or not any(o.beam for o in context.scene.nfsplus_options.options):  # else a color option made the entry
                q.use = True
            q.light_id = x.pop("id", "")
            q.color, q.flare = color_of(x.pop("color", None), q.color), x.pop("flare_intensity", 3)
            x.pop("game")
            q.kept = json.dumps(x) if x else ""
            continue
        names = {re.sub(r"(?i)^MOUNT_LIGHT_|_[LR]$", "", "MOUNT_" + re.sub(r"(?i)^MOUNT_", "", m)).upper() for m in x.get("mounts") or []}
        lamp = next((l for l in lamps if l.extra and light_id(l) == str(x.get("id", "")).lower()), None)
        if lamp is None and len(names) == 1:
            lamp = next((l for l in lamps if l.name in names - set(GAME) and not l.number and not l.extra), None)
        if lamp is None:
            rest.append(x)
            continue
        fill(lamp, x, ours)
    return rest


def fill(lamp, x, ours):
    ob, front = lamp.main, any(w in lamp.name for w in ("HEAD", "FRONT"))
    q = ob.nfsplus_light
    q.extra, q.light_id = True, "" if x.get("id") == light_id(lamp) and not q.light_id else x.get("id", "")
    way = x.pop("direction", None) or (0, 0, 1 if front else -1)
    if any(way):
        aim(ob, Vector((way[0], -way[2], way[1])))
    if x.get("function", "running") in {f[0] for f in FUNCTIONS}:
        q.function = x.get("function", "running")
    q.color, q.size = color_of(x.get("color"), (1, 1, 1)), x.get("size", (0.07, 0.02))
    q.intensity, q.radius, q.angle = x.get("intensity", 10), x.get("radius", 6), x.get("angle", 80)
    q.emissive, q.shadows = x.get("emissive", True), x.get("shadows", False)
    q.flare_intensity, q.volumetric, q.attenuation = x.get("flare_intensity", 3), x.get("volumetric", -1), x.get("attenuation_offset", -1)
    known = {"id", "mounts", "function", "color", "size", "intensity", "radius", "angle", "emissive", "shadows", "flare", "flare_intensity", "volumetric",
             "attenuation_offset"} | ({"on"} if ours else set())  # the lists of the options make "on"
    q.flare = can_flare(ob) and bool(x.get("flare", False))
    if not can_flare(ob):  # a flare that a person wrote stays in the manifest
        known -= {"flare", "flare_intensity"} if x.get("flare") and not ours else set()
    kept = {k: v for k, v in x.items() if k not in known}
    q.kept = json.dumps(kept) if kept else ""


def forget(choice, objects):
    """Remove the keys of a choice that the lists of the toolkit make again."""
    ids = {light_id(l) + end for l in lamps_of(objects) if l.extra for end in ("", RIGHT)}
    changes = choice.get("lights") or {}
    for name in [n for n in changes if n.lower() in ids]:
        changes[name] = {k: v for k, v in changes[name].items() if k != "on" and not (k == "color" and isinstance(v, str))}  # glow.read_lamps has them
        if not changes[name]:
            del changes[name]
    mounts = choice.get("mounts") or {}
    for name in [n for n, target in mounts.items() if MADE.match(target)]:
        del mounts[name]
    for k in ("lights", "mounts"):
        if k in choice and not choice[k]:
            del choice[k]


# ---- the check ---------------------------------------------------------------------------------------------------------------------------------

def check(context, inside, used, add):
    """used: the materials of the car."""
    lamps = lamps_of(inside)
    kinds = {materials.resolve(m)[0] for m in used}
    have = {x.name for x in lamps}
    wanted = [k for k, need in (("HEAD", "LIGHT"), ("TAIL", "LIGHT"), ("PLATE", "PLATE")) if need in kinds and k not in have]
    if wanted:
        add("INFO", "No mount for the lights: %s. The light then comes from the place on the proxy. See Lights in the panel Mounts"
            % ", ".join(GAME[k][0].lower() for k in wanted))
    extra = [x for x in lamps if x.extra]
    count = lambda some: sum(2 if set(x.sides) & {"_L", "_R"} else 1 for x in some)
    if count(extra) > MOST:
        add("WARNING", "The car has %d extra lights, and the game shows at most %d" % (count(extra), MOST), extra[-1].main)
    shadows = [x for x in extra if x.main.nfsplus_light.shadows]
    if count(shadows) > MOST_SHADOWS:
        add("WARNING", "%d extra lights have shadows, and the game takes at most %d" % (count(shadows), MOST_SHADOWS), shadows[-1].main)


# ---- the operators and the panel --------------------------------------------------------------------------------------------------------------

class NFSPLUS_OT_road_light(bpy.types.Operator):
    bl_idname = "nfsplus.road_light"
    bl_label = "Add a light source"
    bl_options = {"REGISTER", "UNDO"}

    kind: bpy.props.StringProperty(options={"HIDDEN"})  # a key of GAME or of PRESETS

    @classmethod
    def description(cls, context, properties):
        if properties.kind in GAME:
            return "Place the %s of the game: the light on the road and its flare. Select the lamp first. The button selects the empty if the car already has one" % GAME[properties.kind][0].lower()
        return "Add a light that the car of the game does not have. Select its lamp first, else it goes to the 3D cursor"

    def execute(self, context):
        root, kind = root_of(context), self.kind if self.kind in GAME else ""
        lamps = lamps_of(below(root) if root else ())
        old = next((x for x in lamps if x.name == kind), None)
        if kind and old:
            if context.mode != "OBJECT":
                bpy.ops.object.mode_set(mode="OBJECT")
            select(context, old.main)
            show_game(old.main, kind)
            self.report({"INFO"}, "%s: the car has this light. Move its empty" % GAME[kind][0])
            return {"FINISHED"}
        at = place_for(context, kind)
        if at is None:
            self.report({"ERROR"}, "Select the lamp of the %s first" % GAME[kind][0].lower() if kind != "PLATE" else "Select the license plate or its lamp first")
            return {"CANCELLED"}
        if context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        front = kind == "HEAD" or not kind and at.y < 0
        at = in_front(context, at, front)
        middle = abs(at.x) < MIDDLE and not kind
        at.x = 0.0 if middle else max(abs(at.x), 0.01)  # the left side. The addon mirrors it
        if kind:
            ob = new_empty(context, "MOUNT_LIGHT_%s_L" % kind, at, front)
            show_game(ob, kind)
        else:
            label, name, function, color, intensity, flare = PRESETS[self.kind]
            have, n = {x.name for x in lamps}, 2
            stem = name
            while stem in have:
                stem, n = "%s_%d" % (name, n), n + 1
            ob = new_empty(context, "MOUNT_LIGHT_%s_L" % stem, at, front)
            q = ob.nfsplus_light
            q.extra, q.function, q.color, q.intensity, q.flare = True, function, color, intensity, flare
        select(context, ob)
        self.report({"INFO"}, "%s: %s" % (GAME[kind][0] if kind else label, "one light in the middle. Move it to a side, and the game mirrors it" if middle else "this is the left side, the game mirrors it"))
        return {"FINISHED"}


class NFSPLUS_MT_road_light(bpy.types.Menu):
    bl_idname = "NFSPLUS_MT_road_light"
    bl_label = "Extra light"

    def draw(self, context):
        for key, preset in PRESETS.items():
            self.layout.operator(NFSPLUS_OT_road_light.bl_idname, text=preset[0]).kind = key


def mirror_get(self):
    found = split_name(self.id_data)
    return bool(found and found[1])


def mirror_set(self, value):
    found = split_name(self.id_data)
    if found and bool(found[1]) != value:
        self.id_data.name = "MOUNT_LIGHT_%s%s" % (found[0], "" if not value else "_L" if self.id_data.matrix_world.translation.x >= 0 else "_R")


class NFSPLUS_PG_light(bpy.types.PropertyGroup):
    """The settings of an extra light, on its empty."""
    extra: bpy.props.BoolProperty(options={"HIDDEN"})
    light_id: bpy.props.StringProperty(options={"HIDDEN"})  # the id in a manifest that the toolkit read. Empty: from the name of the empty
    kept: bpy.props.StringProperty(options={"HIDDEN"})  # JSON: the fields with no setting here
    function: bpy.props.EnumProperty(name="Function", items=FUNCTIONS, default="running", description="When the light is on")
    mirror: bpy.props.BoolProperty(name="Both sides", get=mirror_get, set=mirror_set, description="The game also shows the light on the other side of the car. A light in the middle has no other side")
    color: bpy.props.FloatVectorProperty(name="Color", subtype="COLOR_GAMMA", size=3, min=0, max=1, default=(1, 1, 1))
    intensity: bpy.props.FloatProperty(name="Intensity", default=10, min=0, soft_max=100, step=100)
    radius: bpy.props.FloatProperty(name="Range", default=6, min=0.1, soft_max=50, unit="LENGTH", description="The light ends at this distance")
    angle: bpy.props.FloatProperty(name="Angle", default=80, min=1, max=179, description="The angle of the light, in degrees. A small angle gives a narrow beam")
    size: bpy.props.FloatVectorProperty(name="Size", size=2, default=(0.02, 0.02), min=0.001, soft_max=1, unit="LENGTH", precision=3, description="The width and the height of the lamp")
    flare: bpy.props.BoolProperty(name="Flare", description="The star of the headlights, in the color of the light")
    flare_intensity: bpy.props.FloatProperty(name="Flare brightness", default=3, min=0, soft_max=10)
    emissive: bpy.props.BoolProperty(name="Glowing rectangle", description="Shows the light source as a rectangle. The material of the lamp makes a better glow")
    shadows: bpy.props.BoolProperty(name="Shadows", description="At most %d lights of a car can have shadows" % MOST_SHADOWS)
    volumetric: bpy.props.FloatProperty(name="Glow in fog", default=-1, min=-1, soft_max=5, description="-1: the value of the game. 0: off")
    attenuation: bpy.props.FloatProperty(name="Attenuation offset", default=4, min=-1, soft_max=10, description="Makes the light more even along its range. -1: the value of the game")


class NFSPLUS_PG_beam(bpy.types.PropertyGroup):
    use: bpy.props.BoolProperty(name="Own beam color", description="Off: the headlight beams have the warm white of the game")
    color: bpy.props.FloatVectorProperty(name="Beam color", subtype="COLOR_GAMMA", size=3, min=0, max=1, default=(0.92, 0.96, 1.0), description="The color of the headlights on the road and of their flares")
    flare: bpy.props.FloatProperty(name="Flare brightness", default=3, min=0, soft_max=10, description="3 is about the brightness of the game")
    light_id: bpy.props.StringProperty(options={"HIDDEN"})
    kept: bpy.props.StringProperty(options={"HIDDEN"})


class NFSPLUS_OT_road_select(bpy.types.Operator):
    """Select this light. Turn its arrow to aim it"""

    bl_idname = "nfsplus.road_select"
    bl_label = "Select the light"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        ob = context.scene.objects.get(self.name)
        if ob is None:
            return {"CANCELLED"}
        select(context, ob)
        return {"FINISHED"}


def draw(layout, context):
    """The section Lights of the panel Mounts (mounts.py)."""
    root, ob = root_of(context), context.object
    lamps = lamps_of(below(root) if root else ())
    have = {x.name for x in lamps}
    col = layout.column(align=True)
    for kind, (label, _) in GAME.items():
        col.operator(NFSPLUS_OT_road_light.bl_idname, text=label, icon="CHECKMARK" if kind in have else "ADD").kind = kind
    col.menu(NFSPLUS_MT_road_light.bl_idname, icon="ADD")
    for x in lamps:
        if x.extra:
            op = col.operator("nfsplus.road_select", text=x.name.replace("_", " ").capitalize() + x.number, icon="EMPTY_SINGLE_ARROW", depress=ob in x.sides.values())
            op.name = x.main.name
    beam = context.scene.nfsplus_beam
    col = layout.column()
    col.prop(beam, "use")
    if beam.use:
        col.use_property_split, col.use_property_decorate = True, False
        col.prop(beam, "color")
        col.prop(beam, "flare")
    lamp = next((x for x in lamps if ob in x.sides.values()), None)
    if lamp is None:
        return
    if not lamp.extra:
        if lamp.name in GAME:
            layout.label(text="The game sets the power and the direction", icon="INFO")
        return
    q = lamp.main.nfsplus_light
    col = layout.column()
    col.use_property_split, col.use_property_decorate = True, False
    flare = can_flare(lamp.main)
    for name in ("function", "color", "intensity", "radius", "angle"):
        col.prop(q, name)
    if len(lamp.sides) == 1:
        col.prop(q, "mirror")
    if flare:
        col.prop(q, "flare")
        if q.flare:
            col.prop(q, "flare_intensity")
    header, body = layout.panel("NFSPLUS_road_more", default_closed=True)
    header.label(text="More")
    if body:
        body.use_property_split, body.use_property_decorate = True, False
        for name in ("size", "shadows", "volumetric", "attenuation", "emissive"):
            body.prop(q, name)


CLASSES = (NFSPLUS_PG_light, NFSPLUS_PG_beam, NFSPLUS_OT_road_light, NFSPLUS_OT_road_select, NFSPLUS_MT_road_light)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.nfsplus_light = bpy.props.PointerProperty(type=NFSPLUS_PG_light)
    bpy.types.Scene.nfsplus_beam = bpy.props.PointerProperty(type=NFSPLUS_PG_beam)


def unregister():
    del bpy.types.Scene.nfsplus_beam
    del bpy.types.Object.nfsplus_light
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
