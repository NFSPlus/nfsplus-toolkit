# The places of the interior mods: the empties MOUNT_SEAT_<x>, MOUNT_HEADUNIT and
# MOUNT_GAUGE. The player puts a seat, a head unit or a gauge of NFS+ there.
#
# A mod at a mount hides the sections of the car that start with the name of the mount. Thus each empty has a list of the stock parts that a mod
# replaces, and the export gives their sections this start. "supports" of the manifest comes from the empties.
import json
import os
import re

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import options
from .car import below, bring, is_mount, make_root, root_of

KINDS = [("steering_wheels", "STEERING_WHEEL", "steering wheel"), ("seats", "SEAT", "seats"), ("headunits", "HEADUNIT", "head unit"), ("gauges", "GAUGE", "gauges")]
LABELS = {"SEAT_FL": "Front left seat", "SEAT_FR": "Front right seat", "SEAT_RL": "Rear left seat", "SEAT_RR": "Rear right seat", "HEADUNIT": "Head unit",
          "GAUGE": "Gauges", "GAUGE_BOOST": "Turbo gauge"}
WHEEL_Y = -0.45  # m: the steering wheel of a car with no mount for it
REAR = 1.0  # m: the rear seats are farther behind the steering wheel
MIDDLE = 0.08  # m: a part on both sides of the center belongs to no seat
SEAT_BACK = 0.09  # m: the origin of a seat mod is in front of its middle (the two seats of aftermarket_seats)
# m: the seat mods look right a little above the lowest point of the stock seat, and not far above the floor when its base is another mesh. The values
# come from the places that the team set by hand in the JZX100 and the GR Corolla.
SEAT_LIFT, FLOOR_LIFT = 0.03, 0.08
# The size of the mods, for the outline: the corners of boxes (the Pioneer head unit and the gauges of the team, their longest sides).
BOXES = {"HEADUNIT": [((-0.089, -0.162, 0), (0.089, 0.005, 0.106))], "GAUGE": [((-0.034, -0.038, 0.012), (0.034, 0.032, 0.081)), ((-0.012, -0.008, -0.009), (0.012, 0.008, 0.012))]}


def is_place(ob):
    return is_mount(ob) and re.match(r"(?i)^MOUNT_(SEAT|HEADUNIT|GAUGE)(_[^.]*)?(\.\d+)?$", ob.name) is not None


def id_of(ob):
    return ob.name.split(".")[0][6:].upper()


def word_of(ob):
    return id_of(ob).split("_")[0]


def places_of(objects):
    order = list(LABELS)
    return sorted(filter(is_place, objects), key=lambda ob: (order.index(id_of(ob)) if id_of(ob) in order else 99, ob.name))


def label_of(ob):
    return LABELS.get(id_of(ob), id_of(ob).replace("_", " ").capitalize())


# ---- the export --------------------------------------------------------------------------------------------------------------------------

def prefixes(p, members):
    """{a stock part: the start of its section names}: the parts in the list of an empty, and the choices of an option for a seat."""
    out = {}
    for ob in places_of(members.inside):
        for x in members.of(ob.nfsplus_place.rows):
            if options.is_part(x):
                out.setdefault(x, id_of(ob).lower() + "_")
    for o in p.options:
        if o.place in options.MOUNTED and o.kind == "LIST":
            for x in (x for c in o.choices for x in members.of(c.show)):
                if options.is_part(x):
                    out.setdefault(x, o.place + "_")
    return out


def mounts_for(word, objects):
    return [ob for ob in objects if is_mount(ob) and re.match(r"MOUNT_%s(_|$)" % word, ob.name.split(".")[0].upper())]


def supports(objects):
    """The kinds of mods that have a place in the car."""
    out = []
    for kind, word, _ in KINDS:
        found = mounts_for(word, objects)
        if found and all(ob.nfsplus_place.fits for ob in found):
            out.append(kind)
    return out


def read(objects, listed):
    """"supports" of a manifest."""
    if isinstance(listed, list):
        for kind, word, _ in KINDS:
            for ob in mounts_for(word, objects):
                ob.nfsplus_place.fits = kind in listed


# ---- the check ------------------------------------------------------------------------------------------------------------------------------

def check(context, inside, add):
    p, members, owner = context.scene.nfsplus_options, options.Members(root_of(context)), {}
    found, named = places_of(inside), [ob.name.lower() for ob in inside if options.is_part(ob)]
    chosen = {o.place for o in p.options if o.place in options.MOUNTED and o.kind == "LIST"}
    for ob in found:
        rows = ob.nfsplus_place.rows
        if any(r.object is None or context.scene.objects.get(r.object.name) is not r.object for r in rows):
            add("WARNING", "%s: an object of the list does not exist" % ob.name, ob)
        start = id_of(ob).lower()
        if word_of(ob) == "SEAT" and ob.nfsplus_place.fits and not len(rows) and start not in chosen and not any(n.startswith(start + "_") for n in named):
            add("WARNING", "%s has no stock seat, thus a seat mod goes into the seat of the car. Select the seat and press Add selected in the panel Mounts" % ob.name, ob)
        for x in members.of(rows):
            if options.is_part(x) and owner.setdefault(x, ob) is not ob:
                add("WARNING", "%s is in the lists of %s and %s. Remove it from one of them" % (x.name, owner[x].name, ob.name), x)
    ids = {ob.name.split(".")[0].upper() for ob in inside if is_mount(ob)}
    for o in p.options:
        if o.place in chosen and o.kind == "LIST" and "MOUNT_" + o.place.upper() not in ids:
            add("WARNING", "%s: the car has no empty MOUNT_%s, thus the garage does not show this option. See the panel Mounts" % (o.name, o.place.upper()))
    missing = [name for _, word, name in KINDS if not mounts_for(word, inside)]
    if missing:
        add("INFO", "No place for mods: %s. The player cannot use these mods in this car. See the panel Mounts" % ", ".join(missing))


# ---- the parts of a seat ----------------------------------------------------------------------------------------------------------------------

def islands(count, edges):
    """For each vertex, the lowest vertex that it is connected with."""
    label = np.arange(count)
    a, b = edges[:, 0], edges[:, 1]
    while len(edges):
        low = np.minimum(label[a], label[b])
        new = label.copy()
        np.minimum.at(new, a, low)
        np.minimum.at(new, b, low)
        np.minimum.at(new, label[a], low)
        np.minimum.at(new, label[b], low)
        new = new[new]
        if (new == label).all():
            break
        label = new
    return label


def arrays_of(context, ob):
    """(the vertices in the car, the first vertex of each face, the edges)."""
    from .export import place_of
    me = ob.data
    co, edges = np.empty(len(me.vertices) * 3, np.float32), np.empty(len(me.edges) * 2, np.int32)
    me.vertices.foreach_get("co", co)
    me.edges.foreach_get("vertices", edges)
    start, loops = np.empty(len(me.polygons), np.int32), np.empty(len(me.loops), np.int32)
    me.polygons.foreach_get("loop_start", start)
    me.loops.foreach_get("vertex_index", loops)
    m = np.array(place_of(ob, context.scene.nfsplus))
    return co.reshape(-1, 3).astype(float) @ m[:3, :3].T + m[:3, 3], loops[start], edges.reshape(-1, 2)


def seats_of(context, ob, line):
    """The seat of each face: 0 front left, 1 front right, 2 rear left, 3 rear right, -1 none (a part on both sides of the center).
    A connected part stays in one piece."""
    co, first, edges = arrays_of(context, ob)
    of, count = islands(len(co), edges), len(co)
    size = np.maximum(np.bincount(of, minlength=count), 1)
    x, y = (np.bincount(of, co[:, k], count) / size for k in (0, 1))
    low, high = np.full(count, np.inf), np.full(count, -np.inf)
    np.minimum.at(low, of, co[:, 0])
    np.maximum.at(high, of, co[:, 0])
    seat = (x < 0) + 2 * (y > line)
    return np.where((low < -MIDDLE) & (high > MIDDLE), -1, seat)[of[first]]


def split(context, ob, labels, names):
    """Make an object for each label. The old object keeps the label -1, else its first label. Returns {label: object}."""
    import bmesh
    found = sorted(set(labels.tolist()))
    if len(found) < 2:
        return {found[0]: ob} if found else {}
    if ob.data.users > 1:
        ob.data = ob.data.copy()
    source, out = ob.data.copy(), {found[0]: ob}
    for label in found:
        x = ob
        if label != found[0]:
            x = ob.copy()
            x.data = source.copy()
            x.name = x.data.name = ob.name.split(".")[0] + names[label]
            for c in ob.users_collection:
                c.objects.link(x)
            out[label] = x
        bm = bmesh.new()
        bm.from_mesh(x.data)
        bm.faces.ensure_lookup_table()
        bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.flatnonzero(labels != label)], context="FACES")
        bm.to_mesh(x.data)
        bm.free()
    bpy.data.meshes.remove(source)
    p, new = context.scene.nfsplus_options, [x for x in out.values() if x is not ob]
    lists = [rows for o in p.options for c in o.choices for rows in (c.show, c.hide, *(m.rows for m in c.moves), *(s.rows for s in c.swaps))] + [r.rows for r in p.refs]
    with options.quiet():
        for rows in lists:  # a new object stays in the choices of the old one
            if any(r.object == ob for r in rows):
                for x in new:
                    rows.add().object = x
    return out


def floor_below(context, at, objects):
    """The height of the floor around a point under a seat, or None. The parts of the seat itself do not count."""
    graph, down, found = context.evaluated_depsgraph_get(), Vector((0, 0, -1)), []
    for dx in (-0.15, 0, 0.15):
        for dy in (-0.15, 0, 0.15):
            start, end = Vector((at[0] + dx, at[1] + dy, at[2] + 0.1)), at[2] - 0.35
            while start.z > end:
                hit, place, normal, _, ob, _ = context.scene.ray_cast(graph, start, down, distance=start.z - end)
                if not hit:
                    break
                if normal.z > 0.5 and ob.original not in objects:
                    found.append(place.z)
                    break
                start = place + down * 1e-4
    return float(np.percentile(found, 25)) if len(found) > 4 else None  # some rays hit other parts of the seat


def seat_place(context, points, normals, centers, objects):
    """The place of a seat mod in the place of a stock seat. points, normals: from needles.geometry."""
    area, order = np.linalg.norm(normals, axis=1), np.argsort(centers[:, 0])
    total = np.cumsum(area[order])
    middle = centers[order[min(np.searchsorted(total, total[-1] / 2), len(order) - 1)], 0]  # half of the area is on each side
    near = points[np.abs(points[:, 0] - middle) < 0.3]  # not the door panels with the same material
    near = near if len(near) else points
    low, high = near.min(0), near.max(0)
    top = near[near[:, 2] > high[2] - 0.35 * (high[2] - low[2])]  # the backrest is even, and the base has the controls on one side
    at = [(top[:, 0].min() + top[:, 0].max()) / 2, (low[1] + high[1]) / 2 - SEAT_BACK, low[2]]
    floor = floor_below(context, at, objects)
    height = at[2] + SEAT_LIFT
    return Matrix.Translation((at[0], at[1], height if floor is None else min(height, floor + FLOOR_LIFT)))


def head_place(points, normals, centers):
    """The middle of the lower edge of the face of a head unit. Y looks to the driver."""
    from . import needles
    axis = needles.flat_axis(points, normals, (0, 1, 0.2), 0.85)  # the face, not the top of the housing
    up = needles.unit(np.array((0, 0, 1.0)) - axis * axis[2])
    side = np.cross(axis, up)
    x, y, z = points @ side, points @ axis, points @ up
    area, depth = np.linalg.norm(normals, axis=1), centers @ axis
    face = (normals @ axis > 0.9 * area) & (depth > y.max() - 0.04)
    if face.any():
        order = np.argsort(depth[face])
        total = np.cumsum(area[face][order])
        depth = float(depth[face][order][np.searchsorted(total, total[-1] / 2)])
    else:
        depth = float(y.max())
    at = side * (x.min() + x.max()) / 2 + axis * depth + up * z.min()
    return Matrix([[side[k], axis[k], up[k], at[k]] for k in range(3)] + [[0, 0, 0, 1]])


# ---- the operators --------------------------------------------------------------------------------------------------------------------------------

_last = ""  # the name of the empty that the panel shows


def current(context):
    """The empty that the panel shows: the active one, or the one of the active part. With another object, it stays the last one."""
    global _last
    ob, root = context.object, root_of(context)
    if root is None:
        return None
    if ob and is_place(ob):
        now = ob
    else:
        found = places_of(below(root))
        now = next((x for x in found if ob and any(r.object == ob for r in x.nfsplus_place.rows)), None) or next((x for x in found if x.name == _last), None)
    if now:
        _last = now.name
    return now


def give(ob, objects):
    """Add stock parts to the list of an empty. An object is in one list only."""
    for other in places_of(bpy.context.scene.objects):
        rows = other.nfsplus_place.rows
        for i in reversed(range(len(rows))):
            if rows[i].object in objects:
                rows.remove(i)
    for x in objects:
        ob.nfsplus_place.rows.add().object = x


def new_place(context, name, world):
    ob = bpy.data.objects.new("MOUNT_" + name, None)
    ob.empty_display_type, ob.empty_display_size = "ARROWS", 0.05 if name.startswith("GAUGE") else 0.1
    context.scene.collection.objects.link(ob)
    ob.matrix_world = world
    bring(context, [ob])
    return ob


class NFSPLUS_OT_add_place(bpy.types.Operator):
    """Add a place for a mod of the player"""

    bl_idname = "nfsplus.add_place"
    bl_label = "Add a place"
    bl_options = {"REGISTER", "UNDO"}

    TEXTS = {"SEAT": "Select the meshes of one or more seats. Each seat gets an empty at the place of a seat mod. A mesh with the left and the right seat becomes two "
                     "objects. In Edit Mode: the selected faces are the seat",
             "HEADUNIT": "Select the meshes of the stock head unit. The empty goes to the lower edge of its face. In Edit Mode: the selected faces are the head unit",
             "GAUGE": "The first place of all gauges. Put the 3D cursor on the dash first (Shift + right click). In Edit Mode: the middle of the selected vertices. "
                      "Press it again to move the place",
             "GAUGE_BOOST": "A place of its own for the turbo gauge. Put the 3D cursor there first (Shift + right click). In Edit Mode: the middle of the selected "
                            "vertices. Press it again to move the place"}
    kind: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        return cls.TEXTS[properties.kind]

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"}

    def execute(self, context):
        edit = context.mode == "EDIT_MESH"
        chosen = [ob for ob in (context.objects_in_mode_unique_data if edit else context.selected_objects) if ob.type == "MESH"]
        if edit:
            bpy.ops.object.mode_set(mode="OBJECT")
        text = self.gauge(context, chosen if edit else []) if self.kind.startswith("GAUGE") else self.stock(context, chosen, edit)
        if text:
            self.report({"ERROR"}, text)
            if edit:
                bpy.ops.object.mode_set(mode="EDIT")
            return {"CANCELLED"}
        options.preview(context)
        return {"FINISHED"}

    def gauge(self, context, chosen):
        from .export import place_of
        root = root_of(context) or make_root(context)
        with options.suspended(context):
            context.view_layer.update()
            points = [place_of(ob, context.scene.nfsplus) @ v.co for ob in chosen for v in ob.data.vertices if v.select]
        if chosen and not points:
            return "Select the vertices at the place of the gauge"
        at = Vector([(min(c) + max(c)) / 2 for c in zip(*points)]) if points else context.scene.cursor.location.copy()
        if not points and at.length < 0.05:
            return "Put the 3D cursor on the dash first (Shift + right click), then press the button again"
        old = next((ob for ob in below(root) if is_place(ob) and id_of(ob) == self.kind), None)
        if old:
            old.matrix_world = Matrix.Translation(at) @ old.matrix_world.to_quaternion().to_matrix().to_4x4()
        self.done(context, [old or new_place(context, self.kind, Matrix.Translation(at))], "")

    def stock(self, context, chosen, edit):
        from . import needles
        chosen = [ob for ob in chosen if options.is_part(ob) and len(ob.data.polygons)]
        if edit:
            chosen = [ob for ob in chosen if any(f.select for f in ob.data.polygons)]
        if not chosen:
            return "Select the meshes of the %s" % ("seats" if self.kind == "SEAT" else "head unit")
        root, cut = root_of(context) or make_root(context), 0
        bring(context, chosen)
        with options.suspended(context):
            context.view_layer.update()
            work = {ob: np.array([0 if f.select or not edit else -1 for f in ob.data.polygons]) for ob in chosen}
            names = {0: "_part"}
            if self.kind == "SEAT":
                wheel = next((ob.matrix_world.translation.y for ob in mounts_for("STEERING_WHEEL", below(root))), WHEEL_Y)
                work = {ob: np.where(labels < 0, -1, seats_of(context, ob, wheel + REAR)) for ob, labels in work.items()}
                every = np.concatenate(list(work.values()))
                if not (every >= 0).any():
                    return "The selected meshes go over the middle of the car. A seat mod fits only a seat on one side"
                if ((every == 0) | (every == 1)).any():  # the rear seats stay in the car
                    work = {ob: np.where(labels > 1, -1, labels) for ob, labels in work.items()}
                names = {0: "_FL", 1: "_FR", 2: "_RL", 3: "_RR"}
            mirrored = [ob.name for ob, labels in work.items() if any(m.type in {"MIRROR", "ARRAY"} for m in ob.modifiers)]
            if mirrored:
                return "Apply the modifier Mirror or Array first: " + ", ".join(mirrored[:3])
            seats = {}
            for ob, labels in work.items():
                cut += len(set(labels.tolist())) > 1
                for label, x in split(context, ob, labels, names).items():
                    if label >= 0:
                        seats.setdefault(label, []).append(x)
            context.view_layer.update()
            made = []
            for label, objects in sorted(seats.items()):
                name = "HEADUNIT" if self.kind == "HEADUNIT" else "SEAT" + names[label]
                points, normals = needles.geometry(context, objects)
                centers = np.concatenate([centers_of(context, ob) for ob in objects])
                ob = next((x for x in below(root) if is_place(x) and id_of(x) == name), None)
                if ob is None:
                    ob = new_place(context, name, head_place(points, normals, centers) if name == "HEADUNIT" else seat_place(context, points, normals, centers, set(objects)))
                give(ob, objects)
                made.append(ob)
        self.done(context, made, ". %d meshes were split" % cut if cut else "")

    def done(self, context, made, more):
        for x in context.selected_objects:
            x.select_set(False)
        for ob in made:
            ob.hide_set(False)
            ob.select_set(True)
            context.view_layer.objects.active = ob
        self.report({"INFO"}, ", ".join(label_of(ob) for ob in made) + more)


def centers_of(context, ob):
    """The centers of the triangles, in the order of needles.geometry."""
    co = arrays_of(context, ob)[0]
    ob.data.calc_loop_triangles()
    tri = np.empty(len(ob.data.loop_triangles) * 3, np.int32)
    ob.data.loop_triangles.foreach_get("vertices", tri)
    return co[tri.reshape(-1, 3)].mean(1)


class NFSPLUS_OT_place(bpy.types.Operator):
    """Change the place of a mod"""

    bl_idname = "nfsplus.place"
    bl_label = "Place of a mod"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    TEXTS = {"select": "Select the empty of this place. A mod goes to its origin", "add": "Add the selected meshes. The game hides them when the player uses a mod here",
             "remove": "Remove the object from the list. It then stays in the car when the player uses a mod here"}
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
        if ob is None or not is_place(ob):
            return {"CANCELLED"}
        rows = ob.nfsplus_place.rows
        if self.action == "select":
            from .needles import select
            select(context, ob)
        elif self.action == "remove":
            rows.remove(self.index)
        else:
            have = {r.object for r in rows}
            new = [x for x in context.selected_objects if options.is_part(x) and x not in have]
            if not new:
                self.report({"WARNING"}, "Select a mesh that is not in the list")
                return {"CANCELLED"}
            bring(context, new)
            give(ob, new)
        return {"FINISHED"}


# ---- the data ----------------------------------------------------------------------------------------------------------------------------------------

class NFSPLUS_PG_place_row(bpy.types.PropertyGroup):
    object: bpy.props.PointerProperty(name="Stock part", type=bpy.types.Object, poll=lambda self, ob: options.is_part(ob))


class NFSPLUS_PG_place(bpy.types.PropertyGroup):
    """The settings of a mount for the mods of the player, on its empty."""
    rows: bpy.props.CollectionProperty(type=NFSPLUS_PG_place_row)
    fits: bpy.props.BoolProperty(name="The player can use mods here", default=True,
                                 description="Off: the garage does not show these mods for this car. The empty stays, for example for the place of the driver")


# ---- the outline of a mod ------------------------------------------------------------------------------------------------------------------------------

def lines_of(ob):
    """The edges of the boxes of a mod at an empty."""
    out, m = [], Matrix.LocRotScale(*ob.matrix_world.decompose()[:2], None)
    for low, high in BOXES.get(word_of(ob), ()):
        corners = [m @ Vector((x, y, z)) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
        out += [v for i, a in enumerate(corners) for k in (1, 2, 4) if not i & k for v in (a, corners[i | k])]
    return out


def example_seat():
    """(the points, the triangles, a color for each point) of the example seat. It has the size and the origin of
    the Recaro of the seat mod."""
    with open(os.path.join(os.path.dirname(__file__), "data", "seat.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    points, tri = np.array(data["points"], np.float32).reshape(-1, 3) / 1000, np.array(data["triangles"], np.int32).reshape(-1, 3)
    a, b, c = (points[tri[:, k]] for k in range(3))
    faces, normals = np.cross(b - a, c - a), np.zeros_like(points)
    for k in range(3):
        np.add.at(normals, tri[:, k], faces)
    normals /= np.maximum(np.linalg.norm(normals, axis=1), 1e-12)[:, None]
    # Light from the upper left of the driver, and a weak one from the other side.
    light = 0.16 + 0.55 * np.clip(normals @ (0.35, 0.45, 0.82), 0, 1) + 0.18 * np.clip(normals @ (-0.7, -0.6, 0.3), 0, 1)
    colors = np.ones((len(points), 4), np.float32)
    colors[:, :3] = light[:, None]
    return points, tri, colors


_seat = None  # the batch of the example seat


def shown_seats(context):
    """The empties with the example seat: the selected ones, or all of them."""
    every = context.scene.nfsplus_show_seats
    return [ob for ob in (context.visible_objects if every else context.selected_objects) if is_place(ob) and word_of(ob) == "SEAT"]


def draw_mods():
    """The example seat, and the outlines of the head unit and the gauges. They are not objects, thus they never go into the mod."""
    import gpu
    from gpu_extras.batch import batch_for_shader
    global _seat
    context = bpy.context
    if not context.space_data.overlay.show_overlays:
        return
    seats = shown_seats(context)
    if seats:
        shader = gpu.shader.from_builtin("SMOOTH_COLOR")
        if _seat is None:
            points, tri, colors = example_seat()
            _seat = batch_for_shader(shader, "TRIS", {"pos": points, "color": colors}, indices=tri)
        gpu.state.depth_test_set("LESS_EQUAL")
        gpu.state.depth_mask_set(True)
        for ob in seats:
            with gpu.matrix.push_pop():
                gpu.matrix.multiply_matrix(Matrix.LocRotScale(*ob.matrix_world.decompose()[:2], None))
                _seat.draw(shader)
        gpu.state.depth_mask_set(False)
        gpu.state.depth_test_set("NONE")
    ends = [v for ob in context.selected_objects if is_place(ob) for v in lines_of(ob)]
    if not ends:
        return
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    shader.bind()
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", 1.5 * context.preferences.system.pixel_size)
    shader.uniform_float("color", (1.0, 1.0, 1.0, 0.8))
    gpu.state.blend_set("ALPHA")
    batch_for_shader(shader, "LINES", {"pos": ends}).draw(shader)
    gpu.state.blend_set("NONE")


# ---- the panel ---------------------------------------------------------------------------------------------------------------------------------------------

def draw(layout, context):
    """The section Interior mods of the panel Mounts (mounts.py)."""
    root, now, col = root_of(context), current(context), layout.column(align=True)
    for pair in ((("SEAT", "Add seat"), ("HEADUNIT", "Add head unit")), (("GAUGE", "Gauges"), ("GAUGE_BOOST", "Turbo gauge"))):
        row = col.row(align=True)
        for kind, text in pair:
            row.operator(NFSPLUS_OT_add_place.bl_idname, text=text, icon="ADD" if kind in {"SEAT", "HEADUNIT"} else "CURSOR").kind = kind
    col = layout.column(align=True)
    for ob in places_of(below(root)) if root else ():
        b = col.operator(NFSPLUS_OT_place.bl_idname, text=label_of(ob), icon="EMPTY_ARROWS", depress=ob == now)
        b.action, b.name = "select", ob.name
    if now is None:
        return
    q = now.nfsplus_place
    if word_of(now) != "GAUGE":
        col = layout.column(align=True)
        col.label(text="A mod here replaces:")
        for i, r in enumerate(q.rows):
            row = col.row(align=True)
            row.alert = r.object is None or context.scene.objects.get(r.object.name) is not r.object
            row.prop(r, "object", text="")
            b = row.operator(NFSPLUS_OT_place.bl_idname, text="", icon="X")
            b.action, b.name, b.index = "remove", now.name, i
        b = col.operator(NFSPLUS_OT_place.bl_idname, text="Add selected", icon="RESTRICT_SELECT_OFF")
        b.action, b.name = "add", now.name
    if word_of(now) == "SEAT":
        layout.prop(context.scene, "nfsplus_show_seats")
    layout.prop(q, "fits")


CLASSES = (NFSPLUS_PG_place_row, NFSPLUS_PG_place, NFSPLUS_OT_add_place, NFSPLUS_OT_place)
_handle = None


def register():
    global _handle
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.nfsplus_place = bpy.props.PointerProperty(type=NFSPLUS_PG_place)
    bpy.types.Scene.nfsplus_show_seats = bpy.props.BoolProperty(
        name="Always show the example seat", description="A seat of NFS+ at each seat place, also when its empty is not selected. It is only a picture: it never goes into the mod")
    if not bpy.app.background:
        _handle = bpy.types.SpaceView3D.draw_handler_add(draw_mods, (), "WINDOW", "POST_VIEW")


def unregister():
    global _handle, _seat
    _seat = None
    if _handle:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, "WINDOW")
        _handle = None
    del bpy.types.Object.nfsplus_place
    del bpy.types.Scene.nfsplus_show_seats
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
