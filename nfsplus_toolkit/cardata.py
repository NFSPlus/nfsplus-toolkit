# The data of the car: the look of a new car, the chassis, the gearbox, the stock setup, the
# chase camera and the hands of the driver. These are "proxy", "setup", "camera" and "driver" of the manifest.
#
# Each field shows the value of the proxy until the modder changes it. Only the changed values go into the manifest. All points are in
# the frame of Blender (the front to -Y). The manifest has the frame of the car: x left, y up, z forward.
import json
import os
import re

import blf
import bpy

from . import proxies
from .car import CarPanel, root_of

with open(os.path.join(os.path.dirname(__file__), "data", "engines.json"), encoding="utf-8") as _fh:
    ENGINES = json.load(_fh)
ENGINE_OF = {name: item for item, name in ENGINES.items()}
MAX_GEARS = 10
TIRE_MESH = 0.275, 0.254  # the tire meshes of the game: the real width and the value Width of the item, m
PLATE_TEXT = "NFSPLUS"  # the plate of a new car, the same for all mods (team decision 2026-12-26)

# The number fields: key -> (the config, its field in the manifest, the value of the proxy).
FIELDS = {
    "wheelbase": ("chassis", "WheelBase", lambda c: c["wheelbase"]),
    "front_axle": ("chassis", "FrontAxle", lambda c: c["front_axle"]),
    "track_front": ("chassis", "TrackWidthFront", lambda c: c["track_front"]),
    "track_rear": ("chassis", "TrackWidthRear", lambda c: c["track_rear"]),
    "mass": ("chassis", "Mass", lambda c: c["mass"]),
    "front_weight": ("chassis", "FrontWeightBias", lambda c: c["front_weight"]),
    "size": ("chassis", "InertiaBoxVehiclePhysics", lambda c: c["size"]),
    "final_gear": ("transmission", "FinalGear", lambda c: c["final_gear"]),
    "gears": ("transmission", "Gears", lambda c: c["gears"]),
}
VIEWS = {"far": "Far view", "near": "Near view"}
POINTS = {"look_at": "Look at", "pivot": "Pivot", "rest": "Camera"}

# The finishes of the paint menu of the game.
FINISHES = [
    ("GLOSS", "Gloss", (0, 0, 0)), ("METALLIC", "Metallic", (0.133333, 0, 0)), ("CHROME", "Chrome", (0.066667, 0, 0.13)),
    ("SATIN", "Satin metallic", (0.133333, 0, 0.13)), ("CARBON", "Carbon", (0.333333, 0, 0)), ("MATTE_CARBON", "Matte carbon", (0.333333, 0, 0.13)),
    ("FORGED", "Forged carbon", (0.6, 0, 0)), ("CHAMELEON", "Chameleon flake", (0.2, 0.19, 0)), ("SHIFT", "Color shift", (0, 0.07, 0.13)),
    ("IRIDESCENT", "Iridescent", (0.133333, 0.26, 0)), ("SHIFT_CARBON", "Color shift carbon", (0.4, 0.13, 0)),
    ("DAMASCUS", "Damascus", (0.666667, 0.19, 0.13)), ("HONEYCOMB", "Honeycomb carbon", (0.8, 0, 0)),
]

# The stock setup: (the group, [(key, label, unit, the start value, has two axles)]).
SETUP = [
    ("Suspension", [
        ("ride", "Ride height", "mm", 0, True), ("spring", "Spring rate", "N/mm", 40, True), ("arb", "Anti-roll bar", "%", 30, True),
        ("bump", "Bump", "N s/m", 3000, True), ("rebound", "Rebound", "N s/m", 5000, True),
        ("bump_fast", "Fast bump", "N s/m", 3000, True), ("rebound_fast", "Fast rebound", "N s/m", 5000, True),
        ("air_drop", "Air suspension drop", "mm", 80, True)]),
    ("Alignment", [
        ("camber", "Camber", "deg", -1, True), ("toe", "Toe", "deg", 0, True), ("track", "Track width", "mm", 0, True),
        ("spacer", "Wheel spacer", "mm", 0, True), ("steering_lock", "Steering lock", "deg", 40, False), ("caster", "Caster", "deg", 6, False),
        ("kpi", "Kingpin inclination", "deg", 12, False), ("scrub", "Scrub radius", "mm", 0, False),
        ("caster_offset", "Caster offset", "mm", 0, False), ("ackermann", "Ackermann", "%", 30, False)]),
    ("Brakes and tires", [
        ("brake_bias", "Front brake bias", "%", 60, False), ("brake_torque", "Brake torque", "N m", 6000, False),
        ("handbrake", "Hydraulic handbrake", "N m", 1000, False), ("tire_pressure", "Tire pressure", "psi", 32, True)]),
    ("Differential", [
        ("diff_lock", "Power lock", "%", 50, True), ("diff_coast", "Coast lock", "%", 25, True), ("diff_preload", "Preload", "N m", 150, True),
        ("diff_split", "Torque split, front", "%", 40, False)]),
    ("Engine", [
        ("rev_limiter", "Rev limiter", "ms", 100, False), ("backfire", "Backfire", "%", 0, False),
        ("backfire_rich", "Backfire mixture", "%", 50, False), ("backfire_buildup", "Backfire buildup", "%", 0, False)]),
]
ROWS = {row[0]: row for _, rows in SETUP for row in rows}
IDS = {row[0] + end for row in ROWS.values() for end in (("_f", "_r") if row[4] else ("",))}

to_car = lambda v: (v[0], v[2], -v[1])  # Blender -> the frame of the car
to_blender = lambda v: (v[0], -v[2], v[1])


def tidy(v, digits=4):
    """A number of the manifest: no rest of the float32 values of Blender, and 2 and not 2.0."""
    v = round(float(v), digits) + 0.0
    return int(v) if v == int(v) else v


def proxy_of(scene):
    return proxies.BY_ID.get(scene.nfsplus.proxy)


# ---- the fields --------------------------------------------------------------------------------------------------------------------------
# x is what the modder sees, x_own is the value of the mod, and x_on tells which one counts.

def stock(scene, key):
    """The value of the proxy for a field, or None."""
    car = proxy_of(scene)
    if not car:
        return None
    if key in FIELDS:
        return FIELDS[key][2](car)
    view, _, point = key.partition("_")
    return to_blender(car["camera"][view][point]) if view in car["camera"] else None


def own(prop, key, size=0, **k):
    """The annotations of a field with a value of the proxy."""
    def fit(v):
        return tuple(list(v)[:size] + [0.0] * (size - len(v))) if size else v

    def get(self):
        if not getattr(self, key + "_on"):
            v = stock(self.id_data, key)
            if v is not None:
                return fit(v)
        v = getattr(self, key + "_own")
        return tuple(v) if size else v

    def put(self, v):
        if key == "gears" and not self.gears_on:
            self.gear_count_own = self.gear_count
        setattr(self, key + "_own", v)
        setattr(self, key + "_on", True)
        changed(self, bpy.context)

    more = {"size": size} if size else {}
    return {key: prop(get=get, set=put, **more, **k), key + "_own": prop(options={"HIDDEN"}, **more),
            key + "_on": bpy.props.BoolProperty(options={"HIDDEN"})}


def changed(self, context):
    from . import guides
    guides.refresh(context)


def gear_count_get(self):
    if not self.gears_on:
        return len(stock(self.id_data, "gears") or [])
    return self.gear_count_own


def gear_count_set(self, n):
    now, old = list(self.gears), self.gear_count
    for i in range(old, n):
        now[i] = now[i] or round((now[i - 1] or 3.5) * 0.8, 3)
    self.gears = now
    self.gear_count_own = n


class NFSPLUS_PG_setup_value(bpy.types.PropertyGroup):
    id: bpy.props.StringProperty()
    value: bpy.props.FloatProperty(name="Value", soft_min=-20000, soft_max=20000, step=10, precision=2, update=changed, description="The stock value of this car. The player can change it in the garage")


def search_engine(self, context, text):
    words = text.lower().split()
    return [name for name in sorted(ENGINE_OF) if all(w in name.lower() for w in words)]


LENGTH = {"subtype": "DISTANCE", "unit": "LENGTH", "precision": 3, "step": 0.5}


class NFSPLUS_PG_data(bpy.types.PropertyGroup):
    __annotations__ = {
        # -- a new car
        "paint_on": bpy.props.BoolProperty(name="Paint", description="On: a new car has this color. Off: the color of the proxy"),
        "finish": bpy.props.EnumProperty(
            name="Finish", items=[("PROXY", "As the proxy", "")] + [(k, n, "") for k, n, _ in FINISHES] + [("OWN", "Values of the manifest", "")],
            description="The finish of the paint of a new car, as in the paint menu of the game"),
        "finish_own": bpy.props.FloatVectorProperty(size=3, options={"HIDDEN"}),
        "tint_on": bpy.props.BoolProperty(name="Window tint", description="On: a new car has this tint. Off: the tint of the proxy"),
        "tint": bpy.props.FloatVectorProperty(name="Window tint", subtype="COLOR", size=3, min=0, max=1, default=(0.99, 0.99, 0.99), description="The tint of the windows of a new car. White: clear glass"),
        "engine": bpy.props.StringProperty(
            name="Engine", search=search_engine, search_options={"SUGGESTION"},
            description="The engine of a new car: a car of the game, or the id of an engine mod, for example engine_toyota_1jz. Empty: the engine of the proxy"),
        # -- the chassis
        **own(bpy.props.FloatProperty, "wheelbase", name="Wheelbase", min=0.5, max=10, description="The distance between the front and the rear axle", **LENGTH),
        **own(bpy.props.FloatProperty, "front_axle", name="Front axle", min=0.1, max=10, description="The distance from the origin of the car to the front axle", **LENGTH),
        **own(bpy.props.FloatProperty, "track_front", name="Track front", min=0.5, max=5, description="The width over the front tires: from the outer side of the left tire to the outer side of the right tire, with the tire width of the proxy", **LENGTH),
        **own(bpy.props.FloatProperty, "track_rear", name="Track rear", min=0.5, max=5, description="The width over the rear tires: from the outer side of the left tire to the outer side of the right tire, with the tire width of the proxy", **LENGTH),
        **own(bpy.props.FloatProperty, "mass", name="Mass (kg)", min=50, max=50000, precision=0, step=1000, description="The mass of the car"),
        **own(bpy.props.FloatProperty, "front_weight", name="Front weight", subtype="PERCENTAGE", min=1, max=99, precision=1, step=50, description="The part of the mass on the front axle"),
        **own(bpy.props.FloatVectorProperty, "size", 3, name="Size", min=0.1, max=30, subtype="XYZ_LENGTH", unit="LENGTH", precision=3, step=0.5,
              description="The width, the height and the length of the real car. The collision works only in the width and the length of this box"),
        "wheels_seen": bpy.props.FloatVectorProperty(size=2, options={"HIDDEN"}),  # the diameter and the width of Fit to wheels
        "guides": bpy.props.BoolProperty(name="Show the guides", update=changed, description="Draw the four wheels, the size of the car and its origin in the 3D view"),
        # -- the gearbox
        "drive": bpy.props.EnumProperty(name="Drive", items=[
            ("PROXY", "As the proxy", ""), ("RWD", "Rear", "Rear-wheel drive"), ("FWD", "Front", "Front-wheel drive"), ("AWD", "All wheels", "All-wheel drive")]),
        "split": bpy.props.FloatProperty(name="To the front (%)", min=1, max=99, default=40, precision=0, step=100, description="The part of the torque that goes to the front axle"),
        **own(bpy.props.FloatProperty, "final_gear", name="Final drive", min=0.5, max=20, precision=3, step=1),
        **own(bpy.props.FloatVectorProperty, "gears", MAX_GEARS, name="Gear ratio", min=0, max=19.9, precision=3, step=1),
        "gear_count": bpy.props.IntProperty(name="Gears", min=1, max=MAX_GEARS, get=gear_count_get, set=gear_count_set, description="The number of the forward gears"),
        "gear_count_own": bpy.props.IntProperty(options={"HIDDEN"}),
        # -- the stock setup
        "wheels_on": bpy.props.BoolProperty(name="Stock wheels", update=changed, description="The size of the wheels that the car has before the player changes them"),
        "rear_same": bpy.props.BoolProperty(name="Rear as front", default=True, update=changed),
        "values": bpy.props.CollectionProperty(type=NFSPLUS_PG_setup_value),
        # -- the driver
        "hands": bpy.props.FloatVectorProperty(name="Hands", size=3, min=-0.3, max=0.3, subtype="XYZ_LENGTH", unit="LENGTH", precision=3, step=0.2,
                                               description="Moves the hands of the driver on the steering wheel"),
        # JSON: the values of a manifest that have no field here
        "kept": bpy.props.StringProperty(options={"HIDDEN"}),
    }
    for _axle in ("front", "rear"):
        __annotations__.update({
            "rim_" + _axle: bpy.props.IntProperty(name="Rim (in)", min=10, max=26, default=17, update=changed),
            "rim_width_" + _axle: bpy.props.FloatProperty(name="Rim width (in)", min=3, max=15, default=7.5, step=50, precision=1, update=changed),
            "tire_" + _axle: bpy.props.IntProperty(name="Tire (mm)", min=105, max=405, default=225, step=10, update=changed),
            "aspect_" + _axle: bpy.props.IntProperty(name="Aspect (%)", min=20, max=90, default=45, step=5, update=changed),
        })
    for _view in VIEWS:
        for _point, _text in (("look_at", "The point in the middle of the picture"), ("pivot", "The point that the camera turns about"),
                              ("rest", "The place of the camera behind the car")):
            __annotations__.update(own(bpy.props.FloatVectorProperty, _view + "_" + _point, 3, name=POINTS[_point], min=-20, max=20, description=_text, **{**LENGTH, "subtype": "XYZ_LENGTH"}))


def wheel(d, axle):
    axle = "front" if d.rear_same else axle
    return [getattr(d, k + axle) for k in ("rim_", "rim_width_", "tire_", "aspect_")]


def camber(d, axle):
    """The camber of the stock setup, degrees. 0 when the mod has none."""
    return next((x.value for x in d.values if x.id == "camber_" + axle[0]), 0.0)


def drawn_width(d, axle):
    """The width of the tire that the game draws, m: its tire mesh is 0.275 m wide and follows the rim."""
    if not d.wheels_on:
        return tire_size(d, axle)[1]
    _, rim, tire, _ = wheel(d, axle)
    return TIRE_MESH[0] * rim * 25.4 * tire / (rim * 25.4 + 25) / 1000 / TIRE_MESH[1]


def tire_size(d, axle):
    """(the diameter, the width) of a tire in m: the stock wheels of the mod, else the tires of the proxy."""
    if d.wheels_on:
        rim, _, width, aspect = wheel(d, axle)
        return rim * 0.0254 + 2 * width * aspect / 1e5, width / 1000
    car = proxy_of(d.id_data)
    width, diameter = car["tires"][axle == "rear"] if car else (0.225, 0.65)
    return diameter, width


# ---- the manifest ------------------------------------------------------------------------------------------------------------------------

def merge(over, under):
    """The keys of both. A value of over wins, objects merge."""
    out = dict(over)
    for k, v in under.items():
        if k not in out:
            out[k] = v
        elif isinstance(v, dict) and isinstance(out[k], dict):
            out[k] = merge(out[k], v)
    return out


def engine_item(d):
    """The item of the engine field. "" for the engine of the proxy."""
    text = d.engine.strip()
    return ENGINE_OF.get(text) or re.sub(r"[^a-z0-9_]+", "_", text.lower()).strip("_")


def write(context):
    """The keys "proxy", "setup", "camera" and "driver" of the manifest. Only the keys with values."""
    scene, out = context.scene, {}
    d, car = scene.nfsplus_data, proxy_of(scene)
    item, configs = {}, {"chassis": {}, "transmission": {}}
    if engine_item(d) and car and car["engine"]:
        item["SubItems"] = {car["engine"]: engine_item(d)}
    if car:
        item["DefaultLicensePlateText"] = PLATE_TEXT
    if d.paint_on:
        item["DefaultPaint"] = [tidy(v, 6) for v in scene.nfsplus.paint_color]
    if d.finish != "PROXY":
        item["Material"] = [tidy(v, 6) for v in (d.finish_own if d.finish == "OWN" else next(v for k, _, v in FINISHES if k == d.finish))]
    if d.tint_on:
        item["WindowsTint"] = [tidy(v, 6) for v in d.tint]
    if d.drive != "PROXY":
        configs["transmission"]["TorqueSplit"] = {"RWD": 0, "FWD": 1}.get(d.drive, tidy(d.split / 100))
    for key, (config, name, _) in FIELDS.items():
        if getattr(d, key + "_on"):
            v = getattr(d, key)
            configs[config][name] = [tidy(x) for x in (v[:d.gear_count] if key == "gears" else v)] if key in {"gears", "size"} else tidy(v)
    proxy = {k: v for k, v in (("item", item), *configs.items()) if v}
    setup = {x.id: tidy(x.value) for x in sorted(d.values, key=lambda x: order_of(x.id))}
    if d.wheels_on:
        front, rear = ([tidy(v) for v in wheel(d, a)] for a in ("front", "rear"))
        setup.update({"wheels": front} if front == rear else {"wheels_front": front, "wheels_rear": rear})
    camera = {}
    for view in VIEWS:
        points = {n: [tidy(v) for v in to_car(getattr(d, "%s_%s" % (view, n)))] for n in POINTS if getattr(d, "%s_%s_on" % (view, n))}
        if points:
            camera[view] = points
    driver = {"hands": [tidy(v, 3) for v in d.hands]} if any(abs(v) > 0.0004 for v in d.hands) else {}
    for key, value in (("proxy", proxy), ("setup", setup), ("camera", camera), ("driver", driver)):
        if value:
            out[key] = value
    return merge(out, json.loads(d.kept) if d.kept else {})


def order_of(id):
    keys = list(ROWS)
    base = id if id in ROWS else id[:-2]
    return (keys.index(base) if base in keys else len(keys), id)


def numbers(v, n):
    return isinstance(v, list) and len(v) == n and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)


def read(context, data):
    """The values of a manifest into the fields. The rest goes into kept, and the export writes it again."""
    scene, rest = context.scene, json.loads(json.dumps({k: data[k] for k in ("proxy", "setup", "camera", "driver") if isinstance(data.get(k), dict)}))
    d, car = scene.nfsplus_data, proxy_of(scene)
    clear(d)

    def take(path, valid):
        """Remove a value of the manifest and give it back, if it is valid."""
        at = rest
        for k in path[:-1]:
            at = at.get(k)
            if not isinstance(at, dict):
                return None
        return at.pop(path[-1]) if path[-1] in at and valid(at[path[-1]]) else None

    text = lambda v: isinstance(v, str)
    number = lambda v: numbers([v], 1)
    three = lambda v: numbers(v, 3)
    item = ("proxy", "item")
    engine = take((*item, "SubItems", car["engine"]), text) if car and car["engine"] else None
    d.engine = ENGINES.get(engine, engine) if engine else ""
    take((*item, "DefaultLicensePlateText"), lambda v: True)  # the export writes its own
    paint, finish, tint = (take((*item, k), three) for k in ("DefaultPaint", "Material", "WindowsTint"))
    if paint:
        scene.nfsplus.paint_color, d.paint_on = paint, True
    if finish:
        d.finish_own = finish
        d.finish = next((k for k, _, v in FINISHES if all(abs(a - b) < 0.001 for a, b in zip(v, finish))), "OWN")
    if tint:
        d.tint, d.tint_on = tint, True
    split = take(("proxy", "transmission", "TorqueSplit"), number)
    if split is not None:
        d.drive = "RWD" if split <= 0 else "FWD" if split >= 1 else "AWD"
        d.split = split * 100 if 0 < split < 1 else 40
    for key, (config, name, _) in FIELDS.items():
        if key == "gears":
            v = take(("proxy", config, name), lambda v: isinstance(v, list) and 0 < len(v) <= MAX_GEARS and numbers(v, len(v)))
            if v:
                d.gears = v + [0] * (MAX_GEARS - len(v))
                d.gear_count_own = len(v)
        else:
            v = take(("proxy", config, name), three if key == "size" else number)
            if v is not None:
                setattr(d, key, v)
    both, front, rear = (take(("setup", k), lambda v: numbers(v, 4)) for k in ("wheels", "wheels_front", "wheels_rear"))
    front, rear = front or both, rear or both
    if front and rear:
        d.wheels_on, d.rear_same = True, front == rear
        for axle, v in (("front", front), ("rear", rear)):
            for k, x in zip(("rim_", "rim_width_", "tire_", "aspect_"), v):
                setattr(d, k + axle, x if k == "rim_width_" else round(x))
    elif front or rear:  # one axle: no field for that
        rest["setup"]["wheels_front" if front else "wheels_rear"] = front or rear
    wanted = [k for k in rest.get("setup", {}) if k in IDS]
    values = [(k, take(("setup", k), number)) for k in wanted]
    for k, v in values:
        if v is not None:
            x = d.values.add()
            x.id, x.value = k, v
    for view in VIEWS:
        for n in POINTS:
            v = take(("camera", view, n), three)
            if v:
                setattr(d, "%s_%s" % (view, n), to_blender(v))
    d.hands = take(("driver", "hands"), three) or (0, 0, 0)

    def full(x):
        return {k: y for k, y in ((k, full(v) if isinstance(v, dict) else v) for k, v in x.items()) if y != {}}

    rest = full(rest)
    d.kept = json.dumps(rest) if rest else ""
    changed(d, context)


def clear(d):
    for key in [*FIELDS, *("%s_%s" % (v, n) for v in VIEWS for n in POINTS)]:
        setattr(d, key + "_on", False)
    for k in ("paint_on", "tint_on", "wheels_on"):
        setattr(d, k, False)
    d.finish, d.drive, d.engine, d.kept, d.hands = "PROXY", "PROXY", "", "", (0, 0, 0)
    d.values.clear()


# ---- the checks --------------------------------------------------------------------------------------------------------------------------

def check(context, add):
    d, car = context.scene.nfsplus_data, proxy_of(context.scene)
    if not car:
        return
    if not 0 < d.front_axle < d.wheelbase:
        add("WARNING", "The front axle is %.3f m from the origin, and the wheelbase is %.3f m. The origin must be between the axles" % (d.front_axle, d.wheelbase))
    if d.gears_on and d.gear_count > len(car["gears"]):
        add("WARNING", "The proxy has room for %d gears. The game does not use the others" % len(car["gears"]))
    if d.gears_on and any(not 0 < v < 20 for v in d.gears[:d.gear_count]):
        add("WARNING", "A gear ratio is 0")
    if engine_item(d) and not car["engine"]:
        add("WARNING", "The engine of this proxy is not known. A new car gets the engine of the proxy")
    ids = [x.id for x in d.values]
    for id in sorted({x for x in ids if ids.count(x) > 1}):
        add("WARNING", "The setup value %s is there two times" % label_of(id))


def label_of(id):
    row = ROWS.get(id) or ROWS[id[:-2]]
    return row[1] + (" " + {"_f": "front", "_r": "rear"}[id[-2:]] if row[4] else "")


# ---- the operators -----------------------------------------------------------------------------------------------------------------------

class NFSPLUS_OT_data_reset(bpy.types.Operator):
    """Use the value of the proxy"""

    bl_idname = "nfsplus.data_reset"
    bl_label = "As the proxy"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    keys: bpy.props.StringProperty(options={"HIDDEN"})

    def execute(self, context):
        for key in self.keys.split():
            setattr(context.scene.nfsplus_data, key + "_on", False)
        changed(None, context)
        return {"FINISHED"}


class NFSPLUS_OT_setup_value(bpy.types.Operator):
    """Add or remove a value of the stock setup"""

    bl_idname = "nfsplus.setup_value"
    bl_label = "Setup value"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    id: bpy.props.StringProperty(options={"HIDDEN"})
    remove: bpy.props.BoolProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        return "Remove this value. The car then has the value of the game" if properties.remove else "Give the car a stock value"

    def execute(self, context):
        values = context.scene.nfsplus_data.values
        ends = ("_f", "_r") if self.id in ROWS and ROWS[self.id][4] else ("",)
        ids = {self.id + e for e in ends}
        if self.remove:
            for i in reversed([i for i, x in enumerate(values) if x.id in ids]):
                values.remove(i)
        else:
            row = ROWS.get(self.id) or ROWS[self.id[:-2]]
            for id in sorted(ids - {x.id for x in values}):
                x = values.add()
                x.id, x.value = id, row[3]
        return {"FINISHED"}


class NFSPLUS_MT_setup(bpy.types.Menu):
    bl_idname = "NFSPLUS_MT_setup"
    bl_label = "Add a value"

    def draw(self, context):
        have = {x.id for x in context.scene.nfsplus_data.values}
        flow = self.layout.row()
        for group, rows in SETUP:
            col = flow.column()
            col.label(text=group)
            for key, label, _, _, two in rows:
                item = col.row()
                item.enabled = not (key + "_f" if two else key) in have
                op = item.operator(NFSPLUS_OT_setup_value.bl_idname, text=label)
                op.id, op.remove = key, False


# ---- the panels --------------------------------------------------------------------------------------------------------------------------

def field(layout, d, key, **k):
    """A field with the value of the proxy or of the mod, and the button that brings the value of the proxy back."""
    row = layout.row(align=True)
    row.active = getattr(d, key + "_on")
    row.prop(d, key, **k)
    back(row, d, key)
    return row


def label_part(context, texts):
    """The part of a row that the longest label needs, for a split."""
    scale = context.preferences.system.ui_scale
    blf.size(0, 11 * scale)
    return min(0.68, max(0.4, (max(blf.dimensions(0, t)[0] for t in texts) + 8 * scale) / max(1, context.region.width - 50 * scale)))


def back(row, d, *keys):
    if any(getattr(d, k + "_on") for k in keys):
        row.operator(NFSPLUS_OT_data_reset.bl_idname, text="", icon="LOOP_BACK").keys = " ".join(keys)


class NFSPLUS_PT_data(CarPanel, bpy.types.Panel):
    bl_label = "Car data"
    bl_idname = "NFSPLUS_PT_data"
    bl_order = 7
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        if not proxy_of(context.scene):
            self.layout.label(text="Select a proxy car in the panel Car", icon="INFO")


class SubPanel(CarPanel):
    bl_parent_id = "NFSPLUS_PT_data"
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return super().poll(context) and proxy_of(context.scene) is not None


class NFSPLUS_PT_data_look(SubPanel, bpy.types.Panel):
    bl_label = "New car"
    bl_idname = "NFSPLUS_PT_data_look"
    bl_order = 0

    def draw(self, context):
        d, p = context.scene.nfsplus_data, context.scene.nfsplus
        col = self.column()
        col.prop(d, "engine")
        for name, owner, key, on in (("Paint", p, "paint_color", "paint_on"), ("Window tint", d, "tint", "tint_on")):
            row = col.row(heading=name)
            row.prop(d, on, text="")
            sub = row.row()
            sub.active = getattr(d, on)
            sub.prop(owner, key, text="")
            if on == "paint_on":
                col.prop(d, "finish")


class NFSPLUS_PT_data_chassis(SubPanel, bpy.types.Panel):
    bl_label = "Chassis"
    bl_idname = "NFSPLUS_PT_data_chassis"
    bl_order = 1

    def draw(self, context):
        d, layout = context.scene.nfsplus_data, self.layout
        layout.prop(d, "guides", toggle=True, icon="HIDE_OFF" if d.guides else "HIDE_ON")
        if root_of(context):
            col = layout.column(align=True)
            col.operator("nfsplus.center_car", icon="PIVOT_BOUNDBOX")
            col.operator("nfsplus.fit_size", icon="CUBE")
            col.operator("nfsplus.fit_wheels", icon="MESH_CIRCLE")
        col = self.column()
        for key in ("wheelbase", "front_axle", "track_front", "track_rear"):
            field(col, d, key)
        col.separator()
        field(col, d, "mass")
        field(col, d, "front_weight")
        col.separator()
        row = col.row(align=True)
        row.active = d.size_on
        sub = row.column(align=True)
        for i, name in enumerate(("Width", "Height", "Length")):
            sub.prop(d, "size", index=i, text=name)
        back(row, d, "size")


class NFSPLUS_PT_data_gearbox(SubPanel, bpy.types.Panel):
    bl_label = "Gearbox"
    bl_idname = "NFSPLUS_PT_data_gearbox"
    bl_order = 2

    def draw(self, context):
        d, car = context.scene.nfsplus_data, proxy_of(context.scene)
        col = self.column()
        col.prop(d, "drive")
        if d.drive == "PROXY":
            split = car["torque_split"]
            text = "Rear" if split <= 0 else "Front" if split >= 1 else "All wheels, %.0f %% to the front" % (split * 100)
            row = col.row()
            row.active = False
            row.label(text="     The proxy: " + text)
        elif d.drive == "AWD":
            col.prop(d, "split", slider=True)
        field(col, d, "final_gear")
        row = col.row(align=True)
        row.active = d.gears_on
        row.prop(d, "gear_count")
        back(row, d, "gears")
        sub = col.column(align=True)
        sub.active = d.gears_on
        for i in range(d.gear_count):
            sub.prop(d, "gears", index=i, text="%d" % (i + 1))
        if d.gear_count > len(car["gears"]):
            col.label(text="The proxy has room for %d gears" % len(car["gears"]), icon="ERROR")


class NFSPLUS_PT_data_setup(SubPanel, bpy.types.Panel):
    bl_label = "Stock setup"
    bl_idname = "NFSPLUS_PT_data_setup"
    bl_order = 3

    def draw(self, context):
        d, layout = context.scene.nfsplus_data, self.layout
        layout.prop(d, "wheels_on")
        if d.wheels_on:
            col = layout.column(align=True)
            axles = ("front",) if d.rear_same else ("front", "rear")
            for name, text in (("", ""), ("rim_", "Rim (in)"), ("rim_width_", "Rim width (in)"), ("tire_", "Tire (mm)"), ("aspect_", "Aspect (%)")):
                row = col.split(factor=0.4, align=True)
                row.label(text=text)
                cells = row.row(align=True)
                for axle in axles:
                    if name:
                        cells.prop(d, name + axle, text="")
                    else:
                        cells.label(text="Both axles" if d.rear_same else axle.capitalize())
            layout.prop(d, "rear_same")
            text = "Diameter " + " / ".join("%.3f m" % tire_size(d, a)[0] for a in axles)
            if d.wheels_seen[0]:
                text += ", your model %.3f m" % d.wheels_seen[0]
            layout.label(text=text)
        have = {x.id: x for x in d.values}
        shown = [row for row in ROWS.values() if row[0] in have or row[0] + "_f" in have or row[0] + "_r" in have]
        if shown:
            names = {row[0]: "%s (%s)" % (row[1], row[2]) for row in shown}
            part = label_part(context, [names[row[0]] for row in shown if not row[4]] or [""])
            for key, _, _, _, two in shown:
                # A value with two axles has its numbers on a line of their own. In one line, a narrow sidebar cuts the numbers.
                col = layout.column(align=True)
                row = col.row(align=True)
                line = row if two else row.split(factor=part, align=True)
                line.label(text=names[key])
                cells = col.row(align=True) if two else line
                for id, axle in ((key + "_f", "Front"), (key + "_r", "Rear")) if two else ((key, ""),):
                    if id in have:
                        cells.prop(have[id], "value", text=axle)
                    else:
                        op = cells.operator(NFSPLUS_OT_setup_value.bl_idname, text=axle + ": default")
                        op.id, op.remove = id, False
                op = row.operator(NFSPLUS_OT_setup_value.bl_idname, text="", icon="X", emboss=not two)
                op.id, op.remove = key, True
        layout.menu(NFSPLUS_MT_setup.bl_idname, icon="ADD")


class NFSPLUS_PT_data_camera(SubPanel, bpy.types.Panel):
    bl_label = "Camera and driver"
    bl_idname = "NFSPLUS_PT_data_camera"
    bl_order = 5

    def draw(self, context):
        from . import guides
        d, layout = context.scene.nfsplus_data, self.layout
        layout.operator("nfsplus.fit_camera", icon="CUBE")
        for view, title in VIEWS.items():
            col = layout.column(align=True)
            row = col.row(align=True)
            row.label(text=title)
            keys = ["%s_%s" % (view, n) for n in POINTS]
            now = guides.looking(context) == view
            row.operator("nfsplus.camera_view", text="Look through", icon="VIEW_CAMERA", depress=now).view = view
            back(row, d, *keys)
            head = col.split(factor=0.3, align=True)
            head.label(text="")
            head.label(text="Y")
            head.label(text="Height")
            for n, label in POINTS.items():
                key = "%s_%s" % (view, n)
                line = col.split(factor=0.3, align=True)
                line.active = getattr(d, key + "_on")
                line.label(text=label)
                if abs(getattr(d, key)[0]) > 1e-4:
                    line.prop(d, key, index=0, text="")
                line.prop(d, key, index=1, text="")
                line.prop(d, key, index=2, text="")
        col = self.column()
        sub = col.column(align=True)
        for i, name in enumerate(("Hands apart", "Up", "To the driver")):
            sub.prop(d, "hands", index=i, text=name)


CLASSES = (NFSPLUS_PG_setup_value, NFSPLUS_PG_data, NFSPLUS_OT_data_reset, NFSPLUS_OT_setup_value, NFSPLUS_MT_setup, NFSPLUS_PT_data,
           NFSPLUS_PT_data_look, NFSPLUS_PT_data_chassis, NFSPLUS_PT_data_gearbox, NFSPLUS_PT_data_setup, NFSPLUS_PT_data_camera)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.nfsplus_data = bpy.props.PointerProperty(type=NFSPLUS_PG_data)


def unregister():
    del bpy.types.Scene.nfsplus_data
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
