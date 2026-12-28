# The needles of the gauges: the empties MOUNT_NEEDLE_<name>.
#
# The needle stays on the dial at its rest place. The empty is its pivot, and its arrow (Z) is the axis of the turn, toward the driver. Its marks
# give the angle for each value: the first mark is the rest place. The export moves the needle into the frame of the empty and gives it a part of
# the body, because the game turns a part about its own Z axis. The manifest gets the places and the marks, and the FBX does not have these empties.
#
# The hand of a clock is a needle too. Its marks are fixed (a full circle), and the modder sets only the direction of 12 o'clock.
import json
import math
import re
from collections import namedtuple

import bpy
import numpy as np
from bpy_extras import view3d_utils
from mathutils import Matrix, Vector
from mathutils.geometry import intersect_line_plane

from . import options
from .car import adopt, below, bring, is_needle, make_root, root_of
from .materials import slug

NAME = "MOUNT_NEEDLE_"
MOST = 8  # the marks of a gauge (GaugeDef::kMaxPoints)
PARTS = 13  # the parts of a proxy with no data
DRIVER = np.array((0, 0.86, 0.5))  # from a dial toward the driver, about
NEAR = 0.15  # m: the pivot of a needle is not farther away
SNAP = math.cos(math.radians(12))

# What a needle can show: the input and the unit of the addon, the first and the last value, the turn (degrees), the power from the ignition,
# the inertia (s), the name of the empty. The numbers in ITEMS are in the .blend files: add new ones at the end.
Shows = namedtuple("Shows", "id label input unit first last turn ignition response name")
SHOWS = [Shows(*x) for x in (
    ("rpm", "Engine speed, RPM", "rpm", "", 0, 8000, 240, False, 0, "RPM"),
    ("kmh", "Speed, km/h", "kmh", "", 0, 180, 240, False, 0, "SPEED"),
    ("mph", "Speed, mph", "mph", "", 0, 120, 240, False, 0, "SPEED"),
    ("fuel", "Fuel, 0 to 1", "fuel", "fraction", 0, 1, 90, True, 6, "FUEL"),
    ("fuel_percent", "Fuel, %", "fuel", "percent", 0, 100, 90, True, 6, "FUEL"),
    ("coolant_c", "Coolant temperature, °C", "coolant_temp", "c", 50, 130, 90, True, 4, "COOLANT"),
    ("coolant_f", "Coolant temperature, °F", "coolant_temp", "f", 120, 260, 90, True, 4, "COOLANT"),
    ("oil_c", "Oil temperature, °C", "oil_temp", "c", 50, 150, 90, True, 4, "OIL_TEMP"),
    ("oil_f", "Oil temperature, °F", "oil_temp", "f", 120, 300, 90, True, 4, "OIL_TEMP"),
    ("pressure_bar", "Oil pressure, bar", "oil_pressure", "bar", 0, 10, 90, True, 0.5, "OIL_PRESSURE"),
    ("pressure_psi", "Oil pressure, psi", "oil_pressure", "psi", 0, 150, 90, True, 0.5, "OIL_PRESSURE"),
    ("pressure_kpa", "Oil pressure, kPa", "oil_pressure", "kpa", 0, 1000, 90, True, 0.5, "OIL_PRESSURE"),
    ("pressure_kgcm2", "Oil pressure, kg/cm²", "oil_pressure", "kgcm2", 0, 10, 90, True, 0.5, "OIL_PRESSURE"),
    ("boost_bar", "Boost, bar", "boost", "bar", -1, 2, 270, False, 0, "BOOST"),
    ("boost_psi", "Boost, psi", "boost", "psi", -15, 30, 270, False, 0, "BOOST"),
    ("boost_kpa", "Boost, kPa", "boost", "kpa", -100, 200, 270, False, 0, "BOOST"),
    ("boost_kgcm2", "Boost, kg/cm²", "boost", "kgcm2", -1, 2, 270, False, 0, "BOOST"),
    ("voltage", "Voltage, V", "voltage", "v", 8, 16, 90, True, 0.5, "VOLTAGE"),
    ("clock_hour", "Clock, hour hand", "clock", "hour", 0, 12, 360, False, 0, "CLOCK_HOUR"),
    ("clock_minute", "Clock, minute hand", "clock", "minute", 0, 60, 360, False, 0, "CLOCK_MINUTE"),
    ("clock_second", "Clock, second hand (steps)", "clock", "second", 0, 60, 360, False, 0, "CLOCK_SECOND"),
    ("clock_second_smooth", "Clock, second hand (smooth)", "clock", "second_smooth", 0, 60, 360, False, 0, "CLOCK_SECOND"))]
BY_ID = {x.id: x for x in SHOWS}
ITEMS = [(x.id, x.label, "", i) for i, x in enumerate(SHOWS)]
UNITS = {"fuel": "fraction", "coolant_temp": "c", "oil_temp": "c", "oil_pressure": "psi", "boost": "psi", "voltage": "v", "clock": "hour"}  # the default unit of the addon
# The first line that fits the name of the needle.
WORDS = [("clock_minute", r"minute|clock.*min|(?<![a-z])min.?hand"), ("clock_second", r"seconds|clock.*sec|(?<![a-z])sec(ond)?.?hand"), ("clock_hour", r"hour"),
         ("pressure_bar", r"oil.*pres|pres.*oil"), ("oil_c", r"oil"), ("fuel", r"fuel|petrol|gas(?!k)"), ("coolant_c", r"coolant|water|temp"),
         ("boost_bar", r"boost|turbo"), ("voltage", r"volt|batt"), ("mph", r"mph"), ("kmh", r"speed|kmh|kph|velo"), ("rpm", r"rpm|tach|rev"),
         ("clock_hour", r"clock")]  # the last one: "clocks" can be the name of all gauges
OWN = {"name", "part", "input", "unit", "when", "location", "rotation", "values", "angles", "ignition", "rest", "response", "sweep", "hold"}


# ---- the clocks -------------------------------------------------------------------------------------------------------------------------

def full_circle(q):
    """The hand of a clock with its usual marks: 0 at 12 o'clock, and the end one turn later. The modder sets only the direction of 12 o'clock."""
    item = BY_ID[q.shows]
    return item.input == "clock" and [round(m.value, 4) for m in q.marks] == [item.first, item.last] and abs(abs(q.marks[1].angle - q.marks[0].angle) - math.tau) < 1e-3


def close_circle(q):
    q.marks[1].angle = q.marks[0].angle + (math.tau if q.way == "CW" else -math.tau)


# ---- the marks --------------------------------------------------------------------------------------------------------------------------

def angle_at(q, value):
    """The angle of a value (radians, positive is clockwise for the driver), as the addon calculates it."""
    marks = sorted((m.value, m.angle) for m in q.marks)
    return float(np.interp(value, [v for v, _ in marks], [a for _, a in marks])) if marks else 0.0


def value_of(q):
    """The value of the slider."""
    return q.marks[0].value + q.test * (q.marks[-1].value - q.marks[0].value) if q.marks else 0.0


def follow(before, raw, way):
    """The angle of a mark that points in the direction raw: the turn from the mark before it, in the direction of the scale."""
    sign = 1 if way == "CW" else -1
    turn = (raw - before) * sign % math.tau
    return before + sign * (turn if turn < math.tau - 0.14 else 0.0)  # a little behind the mark before it is at that mark


def show(context, ob, angle):
    """Turn the needle in the 3D view."""
    q = ob.nfsplus_needle
    if abs(q.turn - angle) > 1e-7:
        q.turn = angle
        options.preview(context)


def tested(self, context):
    if not options._quiet:
        show(context, self.id_data, angle_at(self, value_of(self)))


def turned(self, context):
    """A new angle of a mark: the needle goes there."""
    if options._quiet:
        return
    q = self.id_data.nfsplus_needle
    if q.circle and len(q.marks) == 2:
        with options.quiet():
            close_circle(q)
    span = q.marks[-1].value - q.marks[0].value if q.marks else 0
    with options.quiet():
        q.test = min(max((self.value - q.marks[0].value) / span, 0), 1) if span else 0
    show(context, self.id_data, self.angle)


def way_changed(self, context):
    """The marks stay at their places on the dial, and the needle goes there on the other side."""
    if options._quiet or not self.marks:
        return
    with options.quiet():
        before = self.marks[0].angle
        for m in list(self.marks)[1:]:
            m.angle = before = follow(before, m.angle, self.way)
    tested(self, context)


def shows_changed(self, context):
    """The start values of another gauge replace only the values that the modder did not change."""
    if options._quiet:
        return
    old, new, ob = BY_ID.get(self.start), BY_ID[self.shows], self.id_data
    with options.quiet():
        self.circle = new.input == "clock"
        if self.circle:  # the values of a clock are fixed. The direction of 12 o'clock stays when it was a clock before
            start = self.marks[0].angle if self.marks and old and old.input == "clock" else 0.0
            self.marks.clear()
            for value in (new.first, new.last):
                m = self.marks.add()
                m.value, m.angle = value, start
            self.way = "CW"
            close_circle(self)
            self.ignition, self.own_rest, self.response, self.sweep, self.hold = new.ignition, False, new.response, 0, 0
        elif old and len(self.marks) > 1:
            first, last = self.marks[0], self.marks[-1]
            if (round(first.value, 3), round(last.value, 3)) == (old.first, old.last):
                first.value, last.value = new.first, new.last
            if abs(abs(last.angle - first.angle) - math.radians(old.turn)) < 1e-4:
                last.angle = first.angle + math.radians(new.turn) * (1 if self.way == "CW" else -1)
            if self.ignition == old.ignition and abs(self.response - old.response) < 1e-4:
                self.ignition, self.response = new.ignition, new.response
        self.start = self.shows
    if old and ob.name.split(".")[0] == NAME + old.name:
        ob.name = NAME + new.name
    tested(self, context)


# ---- the needles of the scene ------------------------------------------------------------------------------------------------------------

def needles_of(objects):
    return sorted(filter(is_needle, objects), key=lambda ob: ob.name)


def id_of(ob):
    return slug(ob.name[len(NAME):]).lower()


def parts_of(ob, members):
    """The meshes of a needle. An object brings the objects under it."""
    return [x for x in members.of(ob.nfsplus_needle.rows) if options.is_part(x)]


def frame_of(ob, cache):
    """The place of an empty with no scale."""
    at, turn, _ = options.world_of(ob, cache).decompose()
    return Matrix.LocRotScale(at, turn, None)


def objects_in(context):
    """The meshes of all needles."""
    members = options.Members(root_of(context))
    return {x for ob in needles_of(members.inside) for x in parts_of(ob, members)}


def turns(members, hidden):
    """{an object: its change of place} of the needles that are not at rest."""
    out, cache = {}, {}
    for ob in needles_of(members.inside):
        if ob.nfsplus_needle.turn and ob not in hidden:
            m = frame_of(ob, cache)
            change = m @ Matrix.Rotation(-ob.nfsplus_needle.turn, 4, "Z") @ m.inverted()
            for x in members.of(ob.nfsplus_needle.rows):
                out.setdefault(x, change)
    return out


def unused(members, hidden):
    """The meshes of the needles with no gauge for the selected choices: the game does not show them."""
    off, on = set(), set()
    for ob in needles_of(members.inside):
        (off if ob in hidden else on).update(parts_of(ob, members))
    return off - on


_last = ""  # the name of the empty that the panel shows


def current(context):
    """The empty that the panel shows: the active one, or the one of the active needle. With another object, it stays the last one. Thus Add
    selected can take a mesh that is not in the needle."""
    global _last
    ob, root = context.object, root_of(context)
    if root is None:
        return None
    if ob and is_needle(ob):
        now = ob
    else:
        found = needles_of(below(root))
        now = next((x for x in found if ob and any(r.object == ob for r in x.nfsplus_needle.rows)), None)
        now = now or next((x for x in found if x.name == _last and not x.nfsplus_state.hidden), None)
    if now:
        _last = now.name
    return now


# ---- the search for the pivot ----------------------------------------------------------------------------------------------------------------

def unit(v):
    return v / max(np.linalg.norm(v), 1e-12)


def geometry(context, objects):
    """(the vertices, the normals of the triangles times their area) at their place in the car."""
    from .export import place_of
    points, normals = [np.empty((0, 3))], [np.empty((0, 3))]
    for ob in objects:
        me = ob.data
        me.calc_loop_triangles()
        co, tri = np.empty(len(me.vertices) * 3, np.float32), np.empty(len(me.loop_triangles) * 3, np.int32)
        me.vertices.foreach_get("co", co)
        me.loop_triangles.foreach_get("vertices", tri)
        m = np.array(place_of(ob, context.scene.nfsplus))
        co = co.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3]
        a, b, c = (co[tri[k::3]] for k in range(3))
        points.append(co)
        normals.append(np.cross(b - a, c - a) / 2)
    return np.concatenate(points), np.concatenate(normals)


def flat_axis(points, normals, start=DRIVER, cone=0.5):
    """The direction that the front of the needle looks to: the mean of its faces toward the driver."""
    d = unit(np.array(start, float))
    for _ in range(6):
        along = normals @ d
        faces = np.abs(along) > cone * np.linalg.norm(normals, axis=1)
        if not faces.any() or np.linalg.norm(normals[faces]).max() < 1e-12:
            break
        d = unit((normals[faces] * np.sign(along[faces])[:, None]).sum(0))
    return d


def hub_of(points, axis):
    """(the middle of the widest place of the needle, True when the needle has such a place)."""
    c = points.mean(0)
    u = np.cross((0, 0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0, 0), axis)
    u = unit(u)
    v = np.cross(axis, u)
    flat = np.stack([(points - c) @ u, (points - c) @ v], 1)
    long = np.linalg.svd(flat - flat.mean(0), full_matrices=False)[2][0]
    s, w = flat @ long, flat @ (-long[1], long[0])
    middle, half = (w.min() + w.max()) / 2, np.ptp(w) / 2
    wide = s[np.abs(w - middle) > 0.85 * half]
    sure = np.ptp(wide) < 0.6 * np.ptp(s)
    at = (wide.min() + wide.max()) / 2 if sure else s.min()
    flat = at * long + middle * np.array((-long[1], long[0]))
    height = float(np.median((points - c) @ axis))
    return c + flat[0] * u + flat[1] * v + height * axis, bool(sure)


def dial_axis(context, pivot, axis, objects):
    """The normal of the surface behind the pivot, or None."""
    at, back = Vector(pivot + axis * 0.002), Vector(-axis)
    graph, left = context.evaluated_depsgraph_get(), 0.05
    while left > 0:
        hit, place, normal, _, ob, _ = context.scene.ray_cast(graph, at, back, distance=left)
        if not hit:
            return None
        if ob.original not in objects:
            n = np.array(normal) * (1 if np.array(normal) @ axis > 0 else -1)
            return n if n @ axis > SNAP else None
        step = (place - at).length + 1e-4
        at, left = at + back * step, left - step
    return None


def find(context, objects, active):
    """(the pivot, the axis, True when it is not only a guess) of a needle. A needle of another game often has its pivot in its parent or in its
    origin."""
    from .export import place_of
    points, normals = geometry(context, objects)
    axis, root, frames = flat_axis(points, normals), root_of(context), []
    if active.parent and active.parent.type == "EMPTY" and active.parent is not root and not active.parent.name.upper().startswith("MOUNT_"):
        frames.append(np.array(active.parent.matrix_world))
    frames.append(np.array(place_of(active, context.scene.nfsplus)))
    pivot, sure = hub_of(points, axis)
    middle, size = (points.min(0) + points.max(0)) / 2, np.ptp(points, 0).max()
    for m in frames:
        far = m[:3, 3] - middle
        height = far @ axis
        away = np.linalg.norm(far - height * axis)
        if abs(height) < 0.02 and 0.1 * size < away < NEAR:
            pivot, sure = m[:3, 3], True
            break
    for m in frames:
        best = max((unit(m[:3, k]) * s for k in range(3) for s in (1, -1)), key=lambda d: d @ axis)
        if best @ axis > SNAP and np.abs(best).max() < 0.9999:  # an axis of the world says nothing about the dial
            return pivot, best, sure
    dial = dial_axis(context, pivot, axis, set(objects))
    return pivot, axis if dial is None else dial, sure


def picked_ring(points, axis):
    """(the middle, the axis) of the selected vertices. Fewer than three of them give no axis."""
    p = np.array(points)
    if len(p) > 2:
        _, spread, all_ = np.linalg.svd(p - p.mean(0))
        if spread[1] > 0.05 * spread[0] and spread[2] < 0.2 * spread[1]:
            n = all_[2] * (1 if all_[2] @ DRIVER > 0 else -1)
            axis = n if n @ axis > SNAP else axis
    u = unit(np.cross((0, 0, 1.0) if abs(axis[2]) < 0.9 else (1.0, 0, 0), axis))
    v = np.cross(axis, u)
    return sum((((p @ d).min() + (p @ d).max()) / 2 * d for d in (u, v, axis)), np.zeros(3)), axis


def tip_of(points, pivot, axis):
    """The direction from the pivot to the tip of the needle."""
    far = points - pivot
    far = far - np.outer(far @ axis, axis)
    size = np.linalg.norm(far, axis=1)
    out = far[size >= 0.92 * size.max()].mean(0) if len(size) and size.max() > 1e-6 else np.zeros(3)
    if np.linalg.norm(out) < 1e-6:
        out = np.cross((1.0, 0, 0), axis)
    return unit(out)


def frame(pivot, axis, tip):
    """An empty with Z on the axis and Y to the tip."""
    x = np.cross(tip, axis)
    m = Matrix([[x[k], tip[k], axis[k], pivot[k]] for k in range(3)] + [[0, 0, 0, 1]])
    return m


# ---- the export ----------------------------------------------------------------------------------------------------------------------------------

def condition(ob, p, members, ids):
    """The "when" of a gauge: the choices that show the empty. {} is always."""
    out = {}
    for o in p.options:
        shown = [c for c in o.choices if ob in members.of(c.show)]
        good = [c for c in shown or o.choices if ob not in members.of(c.hide)]
        if len(good) < len(o.choices):
            names = [ids[c.uid] for c in good]
            out[ids[o.uid]] = names[0] if len(names) == 1 else names
    return out


def numbers_of(q):
    """The values and the angles of the manifest, in the order of the values: a positive angle is counter-clockwise there."""
    marks = sorted((m.value, m.angle) for m in q.marks)
    number = lambda v, n: int(round(v, n)) if round(v, n) == int(round(v, n)) else round(v, n)
    return [number(v, 4) for v, _ in marks], [number(-math.degrees(a), 3) for _, a in marks]


class Export:
    """The needles of one export. Two empties at the same place with the same needle share a part, for example for two dials of an option. Else
    each empty gets a copy of its needle."""

    def __init__(self, context, members, first):
        self.p, self.members = context.scene.nfsplus_options, members
        self.places, self.gauges, self.notes, cache, groups = {}, [], [], {}, []
        for ob in needles_of(members.inside):
            mine = parts_of(ob, members)
            if not mine or len(ob.nfsplus_needle.marks) < 2:
                self.notes.append((ob.name, "no needle or no marks: not in the mod"))
                continue
            m = frame_of(ob, cache)
            part = next((n for obs, w, n in groups if obs == set(mine) and (w.translation - m.translation).length < 2e-5
                         and w.to_quaternion().rotation_difference(m.to_quaternion()).angle < 1e-4), None)
            if part is None:
                part = first + len(groups)
                groups.append((set(mine), m, part))
                for x in mine:
                    self.places.setdefault(x, []).append((np.array(m.inverted()), part))
            self.gauges.append((ob, m, part))

    def place(self, ob, piece):
        """The arrays of an object in the frame of each of its empties, on their parts."""
        if ob not in self.places:
            return [piece]
        out = []
        for m, part in self.places[ob]:
            out.append({**piece, "co": (piece["co"] @ m[:3, :3].T + m[:3, 3]).astype(np.float32), "normal": (piece["normal"] @ m[:3, :3].T).astype(np.float32),
                        "part": np.full(len(piece["co"]), part, np.int32)})
        return out

    def entries(self):
        """The "gauges" of the manifest."""
        ids, out = {x.uid: x.id for o in self.p.options for x in (o, *o.choices)}, []
        for ob, m, part in self.gauges:
            q = ob.nfsplus_needle
            item, (values, angles) = BY_ID[q.shows], numbers_of(q)
            x = {"name": id_of(ob), "part": part, "input": item.input}
            if item.unit:
                x["unit"] = item.unit
            when = condition(ob, self.p, self.members, ids)
            if when:
                x["when"] = when
            x["location"] = options.numbers(m.translation, 6)
            x["rotation"] = options.numbers([math.degrees(a) for a in m.to_euler("XYZ")], 4)
            x.update(values=values, angles=angles)
            if q.ignition:
                x["ignition"] = True
                if q.own_rest:
                    x["rest"] = round(q.rest, 4)
            x.update({k: round(getattr(q, k), 3) for k in ("response", "sweep", "hold") if getattr(q, k) > 0})
            out.append({**x, **options.loads(q.kept)})
        return out

    def report(self):
        for ob, _, part in self.gauges:
            q = ob.nfsplus_needle
            marks = ", ".join("%g at %.1f°" % (m.value, math.degrees(m.angle)) for m in q.marks)
            yield "%-63s part %d, %s: %s" % (ob.name, part, BY_ID[q.shows].label, marks)


def kept_gauges(kept, given, notes):
    """The gauges of a read manifest that still have their needle: an object with the vertex group PART_<n>. given: these numbers."""
    out = [g for g in kept or [] if isinstance(g, dict) and g.get("part") in given]
    lost = [str(g.get("part")) for g in kept or [] if g not in out]
    if lost:
        notes.append("the manifest has gauges for the parts %s, and no object has these vertex groups: they are not in the mod" % ", ".join(lost))
    return out


# ---- Read manifest ---------------------------------------------------------------------------------------------------------------------------------

def read(context, gauges, notes):
    """The values of the gauges that the toolkit wrote into the empties. Returns the other gauges."""
    root, rest = root_of(context), []
    have = {id_of(ob): ob for ob in needles_of(below(root) if root else ())}
    for g in gauges or []:
        name = g.get("name") if isinstance(g, dict) else None
        if not name:
            rest.append(g)
        elif name not in have:
            notes.append("the scene has no empty for the needle %s of the manifest" % name)
        elif not fill(have[name].nfsplus_needle, g):
            notes.append("the toolkit cannot read the needle %s of the manifest. It stays as it is" % name)
    return rest


def fill(q, g):
    kind = g.get("input") or "rpm"
    want = kind, g.get("unit") or UNITS.get(kind, "")
    item = next((x for x in SHOWS if (x.input, x.unit) == want), None)
    values, angles = g.get("values"), g.get("angles")
    if item is None or not isinstance(values, list) or not isinstance(angles, list) or not 2 <= len(values) == len(angles) <= MOST:
        return False
    with options.quiet():
        q.shows = q.start = item.id
        old, new = numbers_of(q), (values, angles)
        if any(len(a) != len(b) or any(abs(x - y) > 2e-3 for x, y in zip(a, b)) for a, b in zip(old, new)):
            q.marks.clear()
            for v, a in zip(values, angles):
                m = q.marks.add()
                m.value, m.angle = v, -math.radians(a)
            q.way = "CCW" if q.marks[-1].angle < q.marks[0].angle else "CW"
        q.ignition, q.own_rest = bool(g.get("ignition")), g.get("rest") is not None
        if q.own_rest:
            q.rest = g["rest"]
        for k in ("response", "sweep", "hold"):
            setattr(q, k, g.get(k) or 0)
        kept = {k: v for k, v in g.items() if k not in OWN}
        q.kept = json.dumps(kept) if kept else ""
        q.circle = full_circle(q)
        q.turn = q.test = 0
    return True


# ---- the check ---------------------------------------------------------------------------------------------------------------------------------------

def check(context, inside, add):
    p, members = context.scene.nfsplus_options, options.Members(root_of(context))
    ids, users, found = {x.uid: x.uid for o in p.options for x in (o, *o.choices)}, {}, needles_of(inside)
    for ob in found:
        q, mine = ob.nfsplus_needle, parts_of(ob, members)
        if any(r.object is None or context.scene.objects.get(r.object.name) is not r.object for r in q.rows):
            add("WARNING", "%s: an object of the needle does not exist" % ob.name, ob)
        elif not mine:
            add("WARNING", "%s has no needle. Select its mesh and press Add selected in the panel Mounts" % ob.name, ob)
        values = [m.value for m in q.marks]
        if len(values) < 2:
            add("WARNING", "%s needs two marks: the rest place and the end of the dial" % ob.name, ob)
        elif len(set(round(v, 4) for v in values)) < len(values):
            add("WARNING", "%s has two marks with the same value" % ob.name, ob)
        elif sorted(values) not in (values, values[::-1]):
            add("WARNING", "%s: the values of the marks must go only up or only down" % ob.name, ob)
        elif np.ptp([m.angle for m in q.marks]) < 1e-3:
            add("WARNING", "%s does not turn: its marks have the same angle. Use Record in the panel Mounts" % ob.name, ob)
        when = condition(ob, p, members, ids)
        if any(v == [] for v in when.values()):
            add("WARNING", "%s: no choice shows this needle" % ob.name, ob)
        for x in mine:
            for other, its in users.get(x, ()):
                both = [set(a if isinstance(a, list) else [a]) & set(b if isinstance(b, list) else [b]) for a, b in ((when[k], its[k]) for k in when.keys() & its.keys())]
                if all(both):
                    add("WARNING", "%s turns on %s and on %s at the same time. Put each one into Show of its choice, or remove one" % (x.name, other.name, ob.name), ob)
                    break
            users.setdefault(x, []).append((ob, when))
    for o in p.options:
        for c in o.choices:
            moved = {x for m in c.moves for x in members.of(m.rows)}
            for ob in found:
                if ob in moved or moved & set(parts_of(ob, members)):
                    add("WARNING", "%s > %s: the game cannot move the needle %s. Make a copy of the needle and its empty at the new place, and put each one into Show"
                        % (o.name, c.name, ob.name), ob)


# ---- the operators --------------------------------------------------------------------------------------------------------------------------------------

def select(context, ob):
    for o in context.selected_objects:
        o.select_set(False)
    if context.view_layer.objects.get(ob.name) is ob:
        ob.hide_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob


def guess(objects):
    text = " ".join(ob.name.lower() for ob in objects)
    return next((key for key, words in WORDS if re.search(words, text)), "rpm")


def new_needle(context, world, objects):
    item = BY_ID[guess(objects)]
    ob = bpy.data.objects.new(NAME + item.name, None)
    ob.empty_display_type, ob.empty_display_size, ob.show_in_front = "SINGLE_ARROW", 0.05, True
    context.scene.collection.objects.link(ob)
    ob.matrix_world = world
    adopt(context, ob)
    q = ob.nfsplus_needle
    with options.quiet():
        q.shows = q.start = item.id
        q.ignition, q.response = item.ignition, item.response
        for x in objects:
            q.rows.add().object = x
        for value, turn in ((item.first, 0), (item.last, item.turn)):
            m = q.marks.add()
            m.value, m.angle = value, math.radians(turn)
        q.circle = full_circle(q)
    return ob


class NFSPLUS_OT_add_needle(bpy.types.Operator):
    """Put an empty at the pivot of the selected needle. The needle must be at its rest place on the dial. In Edit Mode: the pivot is the middle of the selected vertices, for example the edge of the hub. Press it again in Edit Mode to correct the pivot"""

    bl_idname = "nfsplus.add_needle"
    bl_label = "Add needle"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"}

    def execute(self, context):
        import bmesh
        from .export import place_of
        edit, ring = context.mode == "EDIT_MESH", []
        objects = [ob for ob in (context.objects_in_mode if edit else context.selected_objects) if ob.type == "MESH" and len(ob.data.polygons)]
        if not objects:
            self.report({"ERROR"}, "Select the needle first")
            return {"CANCELLED"}
        active = context.object if context.object in objects else objects[0]
        if edit:
            chosen = [(ob, [v.co.copy() for v in bmesh.from_edit_mesh(ob.data).verts if v.select]) for ob in objects]
            if not any(co for _, co in chosen):
                self.report({"ERROR"}, "Select the vertices around the pivot, for example the edge of the hub")
                return {"CANCELLED"}
            bpy.ops.object.mode_set(mode="OBJECT")
        root = root_of(context) or make_root(context)
        context.view_layer.update()
        old = next((ob for ob in needles_of(below(root)) if not ob.nfsplus_state.hidden and any(r.object in objects for r in ob.nfsplus_needle.rows)), None)
        if old and not edit:
            select(context, old)
            self.report({"INFO"}, "This needle already has its empty")
            return {"FINISHED"}
        with options.suspended(context):
            if old:
                objects = [x for x in parts_of(old, options.Members(root)) if x.type == "MESH"]
            points, normals = geometry(context, objects)
            if edit:
                ring = [place_of(ob, context.scene.nfsplus) @ co for ob, all_ in chosen for co in all_]
                (pivot, axis), sure = picked_ring(ring, flat_axis(points, normals)), True
            else:
                pivot, axis, sure = find(context, objects, active)
            world = frame(pivot, axis, tip_of(points, pivot, axis))
            bring(context, objects)  # after the search: a parent that is not in the car can have the pivot
            if old:
                old.matrix_world = world
            ob = old or new_needle(context, world, objects)
        with options.quiet():
            ob.nfsplus_needle.turn = ob.nfsplus_needle.test = 0
        context.view_layer.update()
        options.preview(context)
        select(context, ob)
        if sure:
            self.report({"INFO"}, "%s: %s" % (ob.name, "the new pivot" if old else "the pivot is at the arrow"))
        else:
            self.report({"WARNING"}, "The needle has no hub, thus the pivot can be at the wrong end. Move the empty, or select the vertices around the pivot in Edit Mode and press Add needle")
        return {"FINISHED"}


class NFSPLUS_OT_needle(bpy.types.Operator):
    """Change a needle"""

    bl_idname = "nfsplus.needle"
    bl_label = "Needle"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    TEXTS = {"select": "Select the empty of this needle. It is the pivot, and its arrow is the axis of the turn",
             "mark_add": "Add a mark between the first and the last one, for a dial with a scale that is not even",
             "mark_remove": "Remove the mark", "object_add": "Add the selected meshes to the needle, for example its glow", "object_remove": "Remove the object from the needle. It stays in the car"}
    action: bpy.props.StringProperty(options={"HIDDEN"})
    name: bpy.props.StringProperty(options={"HIDDEN"})
    index: bpy.props.IntProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        return cls.TEXTS[properties.action]

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        ob = context.scene.objects.get(self.name)
        if ob is None or not is_needle(ob):
            return {"CANCELLED"}
        q = ob.nfsplus_needle
        with options.quiet():
            if self.action == "select":
                select(context, ob)
            elif self.action == "mark_add":
                at, before = max(len(q.marks) - 1, 0), list(q.marks)[-2:]
                value, angle = (sum(getattr(m, k) for m in before) / max(len(before), 1) for k in ("value", "angle"))
                m = q.marks.add()
                m.value, m.angle = value, angle
                q.marks.move(len(q.marks) - 1, at)
            elif self.action == "mark_remove":
                q.marks.remove(self.index)
            elif self.action == "object_remove":
                q.rows.remove(self.index)
            elif self.action == "object_add":
                have = {r.object for r in q.rows}
                new = [x for x in context.selected_objects if options.is_part(x) and x not in have]
                if not new:
                    self.report({"WARNING"}, "Select a mesh that is not in the list")
                    return {"CANCELLED"}
                bring(context, new)
                for x in new:
                    q.rows.add().object = x
        options.preview(context)
        return {"FINISHED"}


class NFSPLUS_OT_needle_record(bpy.types.Operator):
    """The needle follows the mouse. Click on the mark of the dial. Ctrl: steps of 5 degrees. C: the other direction. Esc: cancel"""

    bl_idname = "nfsplus.needle_record"
    bl_label = "Record"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})
    index: bpy.props.IntProperty(options={"HIDDEN"})
    PASS = {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE", "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM",
            "NDOF_MOTION", "NUMPAD_1", "NUMPAD_3", "NUMPAD_5", "NUMPAD_7", "NUMPAD_PERIOD"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and context.area is not None and context.area.type == "VIEW_3D"

    def invoke(self, context, event):
        ob = context.scene.objects.get(self.name)
        self.region = next((r for r in context.area.regions if r.type == "WINDOW"), None)
        if ob is None or not is_needle(ob) or not 0 <= self.index < len(ob.nfsplus_needle.marks) or self.region is None:
            return {"CANCELLED"}
        q = ob.nfsplus_needle
        with options.suspended(context):
            meshes = [x for x in parts_of(ob, options.Members(root_of(context))) if x.type == "MESH"]
            if not meshes:
                self.report({"ERROR"}, "Add the mesh of the needle first")
                return {"CANCELLED"}
            points = geometry(context, meshes)[0]
        self.frame = frame_of(ob, {})
        pivot, axis = np.array(self.frame.translation), np.array(self.frame.col[2][:3])
        self.tip = self.frame.to_3x3().inverted() @ Vector(tip_of(points, pivot, axis))
        self.before, self.way = [m.angle for m in q.marks], q.way
        show(context, ob, q.marks[self.index].angle)
        context.window_manager.modal_handler_add(self)
        self.tell(context, ob)
        return {"RUNNING_MODAL"}

    def aim(self, context, ob, event):
        """The mark takes the direction from the pivot to the mouse."""
        view, at = context.area.spaces.active.region_3d, (event.mouse_x - self.region.x, event.mouse_y - self.region.y)
        start, ray = (f(self.region, view, at) for f in (view3d_utils.region_2d_to_origin_3d, view3d_utils.region_2d_to_vector_3d))
        hit = intersect_line_plane(start, start + ray, self.frame.translation, self.frame.col[2].to_3d())
        if hit is None:
            return
        d, q = self.frame.inverted() @ hit, ob.nfsplus_needle
        if math.hypot(d.x, d.y) < 1e-6:
            return
        raw = math.atan2(self.tip.y, self.tip.x) - math.atan2(d.y, d.x)  # positive is clockwise
        if event.ctrl:
            raw = math.radians(5) * round(raw / math.radians(5))
        angle = follow(q.marks[self.index - 1].angle, raw, q.way) if self.index else (raw + math.pi) % math.tau - math.pi
        q.marks[self.index].angle = angle

    def modal(self, context, event):
        ob = context.scene.objects.get(self.name)
        if ob is None or context.area is None:
            return self.end(context, {"CANCELLED"})
        if event.type == "MOUSEMOVE" or event.type in {"LEFT_CTRL", "RIGHT_CTRL"}:
            self.aim(context, ob, event)
        elif event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            if event.type == "LEFTMOUSE":
                self.aim(context, ob, event)
            return self.end(context, {"FINISHED"})
        elif event.type in {"RIGHTMOUSE", "ESC"} and event.value == "PRESS":
            q = ob.nfsplus_needle
            with options.quiet():
                q.way = self.way
                for m, angle in zip(q.marks, self.before):
                    m.angle = angle
            show(context, ob, q.marks[self.index].angle)
            return self.end(context, {"CANCELLED"})
        elif event.type == "C" and event.value == "PRESS" and not ob.nfsplus_needle.circle:
            ob.nfsplus_needle.way = "CCW" if ob.nfsplus_needle.way == "CW" else "CW"
            self.aim(context, ob, event)
        elif event.type in self.PASS:
            return {"PASS_THROUGH"}
        self.tell(context, ob)
        return {"RUNNING_MODAL"}

    def tell(self, context, ob):
        m = ob.nfsplus_needle.marks[self.index]
        if ob.nfsplus_needle.circle:
            context.area.header_text_set("%.1f°.  Click on the 12 of the clock.  Ctrl: steps of 5°.  Esc: cancel" % math.degrees(m.angle))
            context.area.tag_redraw()
            return
        context.area.header_text_set("%g: %.1f°.  Click on the mark of the dial.  Ctrl: steps of 5°.  C: the other direction.  Esc: cancel" % (m.value, math.degrees(m.angle)))
        context.area.tag_redraw()

    def end(self, context, result):
        if context.area:
            context.area.header_text_set(None)
            context.area.tag_redraw()
        return result


# ---- the data ------------------------------------------------------------------------------------------------------------------------------------------------

def changed(self, context):
    if not options._quiet:
        options.preview(context)


class NFSPLUS_PG_needle_row(bpy.types.PropertyGroup):
    object: bpy.props.PointerProperty(name="Needle", type=bpy.types.Object, update=changed, poll=lambda self, ob: options.is_part(ob))


class NFSPLUS_PG_needle_mark(bpy.types.PropertyGroup):
    value: bpy.props.FloatProperty(name="Value", precision=2, step=100, description="The number on the dial")
    angle: bpy.props.FloatProperty(name="Angle", subtype="ANGLE", precision=1, step=100, update=turned,
                                   description="The turn of the needle from its rest place, clockwise for the driver. A negative angle is counter-clockwise")


class NFSPLUS_PG_needle(bpy.types.PropertyGroup):
    """The settings of a needle, on its empty."""
    rows: bpy.props.CollectionProperty(type=NFSPLUS_PG_needle_row)
    shows: bpy.props.EnumProperty(name="Shows", items=ITEMS, default="rpm", update=shows_changed, description="The value that turns the needle, and the unit of the dial")
    start: bpy.props.StringProperty(options={"HIDDEN"})  # the gauge that gave the start values
    marks: bpy.props.CollectionProperty(type=NFSPLUS_PG_needle_mark)
    circle: bpy.props.BoolProperty(options={"HIDDEN"})  # the hand of a clock (full_circle): the second mark follows the first one
    way: bpy.props.EnumProperty(name="Direction", update=way_changed, items=[("CW", "Clockwise", "The needle turns clockwise for the driver when the value goes up", 0),
                                                                            ("CCW", "Counter-clockwise", "The needle turns counter-clockwise for the driver when the value goes up", 1)])
    test: bpy.props.FloatProperty(name="Preview", min=0, max=1, subtype="FACTOR", update=tested, options={"SKIP_SAVE"},
                                  description="Turn the needle in the 3D view. The mod always has the needle at its rest place")
    turn: bpy.props.FloatProperty(options={"HIDDEN"})  # the angle in the 3D view
    ignition: bpy.props.BoolProperty(name="Power from the ignition", description="With the engine off, the needle goes to its rest value. Usual for the fuel and the temperatures")
    own_rest: bpy.props.BoolProperty(name="Own rest value", description="Off: the needle goes to the lowest value")
    rest: bpy.props.FloatProperty(name="Rest value", precision=2, description="The value of the needle with the engine off")
    response: bpy.props.FloatProperty(name="Inertia", min=0, max=60, soft_max=10, unit="TIME_ABSOLUTE", description="The seconds to 90 % of a change. 0: the needle follows at once")
    sweep: bpy.props.FloatProperty(name="Opening sweep", min=0, max=10, unit="TIME_ABSOLUTE", description="When the ignition turns on, the needle goes over the full dial and back in this time. 0: no sweep")
    hold: bpy.props.FloatProperty(name="Peak hold", min=0, max=600, soft_max=30, unit="TIME_ABSOLUTE", description="The needle keeps the highest value for this time. 0: no hold")
    kept: bpy.props.StringProperty(options={"HIDDEN"})  # JSON: the fields with no setting here


# ---- the panel -----------------------------------------------------------------------------------------------------------------------------------------------------

def button(layout, action, ob, text="", icon="NONE", index=0, **k):
    b = layout.operator(NFSPLUS_OT_needle.bl_idname, text=text, icon=icon, **k)
    b.action, b.name, b.index = action, ob.name, index


def draw(layout, context):
    """The section Needles of the panel Mounts (mounts.py)."""
    root, col, now = root_of(context), layout.column(align=True), current(context)
    col.operator(NFSPLUS_OT_add_needle.bl_idname, icon="ADD")
    found = [ob for ob in needles_of(below(root)) if not ob.nfsplus_state.hidden] if root else []
    for ob in found:
        tail = ob.name[len(NAME):].partition(".")[2]
        button(col, "select", ob, BY_ID[ob.nfsplus_needle.shows].label + (" " + str(int(tail) + 1) if tail.isdigit() else ""), "EMPTY_SINGLE_ARROW", depress=ob == now)
    if now is None:
        return
    q = now.nfsplus_needle
    layout.prop(q, "shows", text="")
    col = layout.column(align=True)
    for i, r in enumerate(q.rows):
        row = col.row(align=True)
        row.alert = r.object is None or context.scene.objects.get(r.object.name) is not r.object
        row.prop(r, "object", text="")
        button(row, "object_remove", now, icon="X", index=i)
    button(col, "object_add", now, "Add selected", "RESTRICT_SELECT_OFF")
    if q.circle:
        return draw_clock(layout, now, q)
    col = layout.column(align=True)
    for i, m in enumerate(q.marks):
        row = col.row(align=True)
        row.prop(m, "value", text="")
        row.prop(m, "angle", text="")
        op = row.operator(NFSPLUS_OT_needle_record.bl_idname, text="", icon="REC")
        op.name, op.index = now.name, i
        end = row.row(align=True)
        end.enabled = len(q.marks) > 2
        button(end, "mark_remove", now, icon="X", index=i)
    if len(q.marks) < MOST:
        button(col, "mark_add", now, "Add a mark", "ADD")
    layout.row(align=True).prop(q, "way", expand=True)
    if q.marks:
        layout.prop(q, "test", text="Preview: %g" % round(value_of(q), 2), slider=True)
    header, body = layout.panel("NFSPLUS_needle_more", default_closed=True)
    header.label(text="More")
    if body:
        body.use_property_split, body.use_property_decorate = True, False
        body.prop(q, "ignition")
        if q.ignition:
            body.prop(q, "own_rest")
            if q.own_rest:
                body.prop(q, "rest")
        for name in ("response", "sweep", "hold"):
            body.prop(q, name)


def draw_clock(layout, ob, q):
    """The settings of a clock hand: the direction of 12 o'clock."""
    row = layout.row(align=True)
    row.label(text="12 o'clock")
    row.prop(q.marks[0], "angle", text="")
    op = row.operator(NFSPLUS_OT_needle_record.bl_idname, text="", icon="REC")
    op.name, op.index = ob.name, 0
    layout.prop(q, "test", text="Preview: %.1f" % value_of(q), slider=True)
    header, body = layout.panel("NFSPLUS_needle_more", default_closed=True)
    header.label(text="More")
    if body:
        body.use_property_split, body.use_property_decorate = True, False
        body.prop(q, "response")


CLASSES = (NFSPLUS_PG_needle_row, NFSPLUS_PG_needle_mark, NFSPLUS_PG_needle, NFSPLUS_OT_add_needle, NFSPLUS_OT_needle, NFSPLUS_OT_needle_record)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.nfsplus_needle = bpy.props.PointerProperty(type=NFSPLUS_PG_needle)


def unregister():
    del bpy.types.Object.nfsplus_needle
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
