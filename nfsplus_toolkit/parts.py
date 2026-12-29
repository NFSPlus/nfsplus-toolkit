# The moving parts of the body: the steering wheel, the doors and the windows.
#
# The game moves the parts of the body mesh by their numbers, and each proxy car has other numbers. The modder gives a face a vertex group with a name, for example DOOR_L. The export finds the number of the proxy.
# A vertex group PART_<n> gives a number directly.
#
# A face is in a group when all its vertices are in it. Thus two groups can share the vertices of their border.
import bmesh
import bpy
import numpy as np

from . import proxies
from .car import CarPanel, is_collision, is_mount
from .mounts import MOUNT_NAME, PREFIX, part_number

# (the key in proxies.json, the vertex group, the label, the vertex group of the broken state). The later group wins: a window is in a door.
ROLES = [
    ("steering_wheel", "STEERING_WHEEL", "Steering wheel", ""),
    ("door_l", "DOOR_L", "Left door", ""),
    ("door_r", "DOOR_R", "Right door", ""),
    ("door_rl", "DOOR_REAR_L", "Rear left door", ""),
    ("door_rr", "DOOR_REAR_R", "Rear right door", ""),
    ("windshield", "WINDSHIELD", "Windshield", "WINDSHIELD_BROKEN"),
    ("rear_window", "REAR_WINDOW", "Rear window", "REAR_WINDOW_BROKEN"),
    ("window_l", "WINDOW_L", "Left window", "WINDOW_BROKEN_L"),
    ("window_r", "WINDOW_R", "Right window", "WINDOW_BROKEN_R"),
    ("window_rl", "WINDOW_REAR_L", "Rear left window", "WINDOW_REAR_BROKEN_L"),
    ("window_rr", "WINDOW_REAR_R", "Rear right window", "WINDOW_REAR_BROKEN_R"),
    ("quarter_l", "QUARTER_L", "Left quarter", "QUARTER_BROKEN_L"),
    ("quarter_r", "QUARTER_R", "Right quarter", "QUARTER_BROKEN_R"),
]
LABELS = {group: label for _, group, label, _ in ROLES} | {broken: label for _, _, label, broken in ROLES if broken}
ROLE_OF = {name: (key, state) for key, group, _, broken in ROLES for state, name in enumerate((group, broken)) if name}
ORDER = list(LABELS)
# The rows of the panel.
ROWS = [("steering_wheel",), ("door_l", "door_r"), ("door_rl", "door_rr"), ("window_l", "window_r"), ("window_rl", "window_rr"),
        ("quarter_l", "quarter_r"), ("windshield", "rear_window")]
BY_KEY = {r[0]: r for r in ROLES}
INSIDE = 0.51  # a modifier gives the vertices next to a group a weight up to 0.5


def of_proxy(context):
    """The parts of the selected proxy: {key: [the whole part, the broken part]}. None: a mesh of its own in the game."""
    car = proxies.BY_NAME.get(context.scene.nfsplus.proxy_name)
    return car.get("parts", {}) if car else {}


class Moving:
    """The parts of the meshes of one export."""

    def __init__(self, table, objects):
        self.table = table
        # With no broken windshield, the whole one stays: the stock cars have the same mesh in both states.
        self.keep = not any(g.name == "WINDSHIELD_BROKEN" for ob in objects for g in ob.vertex_groups)
        self.fixed = set()  # the groups that the proxy cannot move

    def part(self, name):
        """The number of a vertex group. -1: another group. None: the faces of a broken state that the proxy does not have."""
        if name not in ROLE_OF:
            return part_number(name)
        key, state = ROLE_OF[name]
        found = self.table.get(key)
        if found and state < len(found):
            return found[state]
        if state:
            return None
        self.fixed.add(name)
        return 0

    def split(self, ob, me, arrays):
        """The arrays of export.read with the part of each vertex. The vertices of a border become two."""
        groups = {g.index: g.name for g in ob.vertex_groups if g.name in ROLE_OF or part_number(g.name) >= 0}
        if not groups:
            return arrays
        order = sorted(groups, key=lambda i: (ORDER.index(groups[i]) if groups[i] in ORDER else -1, i))
        column, member = {g: k for k, g in enumerate(order)}, np.zeros((len(order), len(me.vertices)), bool)
        for v in me.vertices:
            for g in v.groups:
                if g.weight > INSIDE and g.group in column:
                    member[column[g.group], v.index] = True
        total, vert = arrays["total"], arrays["vert"]
        start = np.cumsum(total) - total
        code = np.zeros(len(total), np.int64)  # of each face: 0, or 1 + the place of its group in order
        numbers, copies = [0], []
        for k, g in enumerate(order):
            number = self.part(groups[g])
            faces = np.logical_and.reduceat(member[k][vert], start)
            code[faces] = k + 1
            numbers.append(-1 if number is None else number)
            broken = self.table.get("windshield") or []
            if groups[g] == "WINDSHIELD" and self.keep and len(broken) > 1:
                copies.append((k + 1, broken[1]))
        if not code.any():
            return arrays
        numbers = np.array(numbers)
        face = np.flatnonzero(numbers[code] >= 0)
        code_of = code[face]
        for k, number in copies:
            more = np.flatnonzero(code == k)
            numbers = np.append(numbers, number)
            face, code_of = np.concatenate([face, more]), np.concatenate([code_of, np.full(len(more), len(numbers) - 1)])
        size = total[face]
        loops = np.repeat(start[face] - (np.cumsum(size) - size), size) + np.arange(size.sum())
        used, corner = np.unique(vert[loops] * len(numbers) + np.repeat(code_of, size), return_inverse=True)
        return {**arrays, "co": arrays["co"][used // len(numbers)], "part": numbers[used % len(numbers)].astype(np.int32), "vert": corner.reshape(-1),
                "normal": arrays["normal"][loops], "uv": [None if u is None else u[loops] for u in arrays["uv"]],
                "named": {n: u[loops] for n, u in arrays["named"].items()}, "color": arrays["color"][loops], "total": size, "material": arrays["material"][face],
                "light": arrays["light"][face]}


# ---- the buttons ---------------------------------------------------------------------------------------------------------------------------

def groups_of(ob):
    return [g for g in ob.vertex_groups if g.name in ROLE_OF or part_number(g.name) >= 0]


def wheel_vertices(ob):
    """The number of the vertices of the steering wheel in an object."""
    group = ob.vertex_groups.get("STEERING_WHEEL")
    return sum(any(g.group == group.index and g.weight > INSIDE for g in v.groups) for v in ob.data.vertices) if group else 0


def prefix_of(ob):
    """The start of the section names of a steering wheel. The packer finds the part of the mount by it, and a steering wheel mod
    hides these sections."""
    return PREFIX if ob.type == "MESH" and 0 < wheel_vertices(ob) == len(ob.data.vertices) else ""


def add_group(ob, name):
    """A Mirror modifier gives the other side the group of the other side, but only when the object has it."""
    other = name[:-1] + {"L": "R", "R": "L"}.get(name[-1], "")
    if other in LABELS and any(m.type == "MIRROR" for m in ob.modifiers) and other not in ob.vertex_groups:
        ob.vertex_groups.new(name=other)
    return ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)


def give_object(ob, name):
    for g in groups_of(ob):
        if g.name != name:
            ob.vertex_groups.remove(g)
    if name:
        add_group(ob, name).add(range(len(ob.data.vertices)), 1.0, "REPLACE")


def give_faces(ob, name):
    """The selected faces of a mesh in Edit Mode. The number of the faces."""
    bm = bmesh.from_edit_mesh(ob.data)
    faces = [f for f in bm.faces if f.select]
    if not faces:
        return 0
    if name:
        add_group(ob, name)
    layer = bm.verts.layers.deform.verify()
    chosen = {v for f in faces for v in f.verts}
    for g in groups_of(ob):
        if g.name == name:
            for v in chosen:
                v[layer][g.index] = 1.0
            continue
        # A vertex stays in its old group when a face that is not selected needs it.
        stay = {v for v in chosen if any(not f.select and all(w[layer].get(g.index, 0) > INSIDE for w in f.verts) for f in v.link_faces)}
        for v in chosen - stay:
            if g.index in v[layer]:
                del v[layer][g.index]
    bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
    return len(faces)


class NFSPLUS_OT_give_part(bpy.types.Operator):
    """Put the selected objects into this vertex group. In Edit Mode: the selected faces"""

    bl_idname = "nfsplus.give_part"
    bl_label = "Give a moving part"
    bl_options = {"REGISTER", "UNDO"}

    group: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, properties):
        if not properties.group:
            return "Take the selected objects out of their moving part: they stay on the body. In Edit Mode: the selected faces"
        return "Put the selected objects into the vertex group %s. In Edit Mode: the selected faces" % properties.group

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"}

    def execute(self, context):
        label = LABELS.get(self.group, "the body")
        if context.mode == "EDIT_MESH":
            n = sum(give_faces(ob, self.group) for ob in context.objects_in_mode_unique_data)
            if not n:
                self.report({"ERROR"}, "Select faces")
                return {"CANCELLED"}
            self.report({"INFO"}, "%d faces: %s" % (n, label))
            return {"FINISHED"}
        objects = [ob for ob in context.selected_objects if ob.type == "MESH" and not is_collision(ob)]
        if not objects:
            self.report({"ERROR"}, "Select mesh objects")
            return {"CANCELLED"}
        for ob in objects:
            give_object(ob, self.group)
        self.report({"INFO"}, "%d objects: %s" % (len(objects), label))
        return {"FINISHED"}


class NFSPLUS_OT_select_part(bpy.types.Operator):
    """Select the objects that have this vertex group. In Edit Mode: select its faces"""

    bl_idname = "nfsplus.select_part"
    bl_label = "Select a moving part"
    bl_options = {"REGISTER", "UNDO"}

    group: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"}

    def execute(self, context):
        if context.mode == "EDIT_MESH":
            for ob in context.objects_in_mode_unique_data:
                bm, group = bmesh.from_edit_mesh(ob.data), ob.vertex_groups.get(self.group)
                layer = bm.verts.layers.deform.active
                for f in bm.faces:
                    f.select_set(False)
                for f in bm.faces if group and layer else ():
                    if all(v[layer].get(group.index, 0) > INSIDE for v in f.verts):
                        f.select_set(True)
                bm.select_flush_mode()
                bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
            return {"FINISHED"}
        found = [ob for ob in context.view_layer.objects if ob.type == "MESH" and self.group in ob.vertex_groups and ob.visible_get()]
        for ob in context.view_layer.objects:
            ob.select_set(ob in found)
        if found:
            context.view_layer.objects.active = found[0]
        self.report({"INFO"}, "%d objects" % len(found))
        return {"FINISHED"}


def check(context, inside, meshes, add):
    """The checks before the export."""
    moving = Moving(of_proxy(context), meshes)
    for ob in meshes:
        for g in groups_of(ob):
            before = len(moving.fixed)
            moving.part(g.name)
            if len(moving.fixed) > before:
                add("WARNING", "%s: the body of this proxy has no part for %s. It stays on the body" % (ob.name, g.name), ob)
    still = [ob for ob in meshes if ob.name.lower().startswith("steering_wheel_") and not any(moving.part(g.name) for g in groups_of(ob))]
    if not moving.table.get("steering_wheel"):
        return
    if still:
        add("WARNING", "%s does not turn with the steering. Give it Steering wheel in the panel Moving parts" % still[0].name, still[0])
    wheels = [ob for ob in meshes if wheel_vertices(ob)]
    for ob in wheels:
        if not prefix_of(ob) and not ob.name.lower().startswith(PREFIX):
            add("WARNING", "%s: only some of its faces are the steering wheel. Put them into an object of their own (P > Selection)" % ob.name, ob)
    if wheels and not any(is_mount(o) and o.name.split(".")[0].upper() == MOUNT_NAME for o in inside):
        add("WARNING", "The steering wheel turns about the column of the proxy. Select it and use Fit the steering wheel mount in the panel Mounts", wheels[0])


class NFSPLUS_PT_parts(CarPanel, bpy.types.Panel):
    bl_label = "Moving parts (WIP)"
    bl_idname = "NFSPLUS_PT_parts"
    bl_order = 9
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        return super().poll(context) and context.mode in {"OBJECT", "EDIT_MESH"}

    def draw(self, context):
        layout, table = self.layout, of_proxy(context)
        if not table:
            layout.label(text="Select a proxy car in the panel Car", icon="INFO")
        col = layout.column(align=True)
        for keys in ROWS:
            if keys[0] in {"door_rl", "window_rl"} and not any(k in table for k in keys):
                continue  # only two proxies have rear doors
            self.row(col, table, keys, 0)
        col.separator()
        col.operator("nfsplus.give_part", text="Body: does not move", icon="X").group = ""
        header, body = layout.panel("NFSPLUS_parts_broken", default_closed=True)
        header.label(text="Broken windows")
        if body:
            col = body.column(align=True)
            col.label(text="Shards that show after a hit", icon="INFO")
            for keys in ROWS:
                if BY_KEY[keys[0]][3] and (keys[0] != "window_rl" or keys[0] in table):
                    self.row(col, table, keys, 1)
        if table:  # the game has these as meshes of their own
            closed = ["The hood and the boot stay closed"] if table.get("door_l") else ["The hood, the boot and the doors", "stay closed on this proxy"]
            col = layout.column(align=True)
            col.scale_y = 0.8
            for i, text in enumerate(closed):
                col.label(text=text, icon="BLANK1" if i else "INFO")
        ob = context.object
        names = [g.name for g in groups_of(ob)] if ob and ob.type == "MESH" else []
        if names:
            layout.label(text=", ".join(names), icon="GROUP_VERTEX")

    @staticmethod
    def row(col, table, keys, state):
        row = col.row(align=True)
        for key in keys:
            _, group, label, broken = BY_KEY[key]
            name = broken if state else group
            pair = row.row(align=True)
            give = pair.row(align=True)
            give.enabled = len(table.get(key) or []) > state
            give.operator("nfsplus.give_part", text=label).group = name
            pair.operator("nfsplus.select_part", text="", icon="RESTRICT_SELECT_OFF").group = name


CLASSES = (NFSPLUS_OT_give_part, NFSPLUS_OT_select_part, NFSPLUS_PT_parts)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
