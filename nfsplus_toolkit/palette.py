# The panel Default materials: a button for each swatch of the game and for the other types, and Convert.
import re

import bmesh
import bpy
import bpy.utils.previews
import numpy as np

from . import materials, swatches, textures
from .car import GEOMETRY, Panel, adopt, below, root_of

# The buttons that are not swatches: key -> (label, type, side, icon).
OTHERS = {
    "paint": ("Car paint", "PAINT", None, "AUTO"),
    "custom": ("New custom", "CUSTOM", None, "MATERIAL"),
    "window_front": ("Window front", "WINDOW", "FRONT", "MOD_LATTICE"),
    "window_rear": ("Window rear", "WINDOW", "REAR", "MOD_LATTICE"),
    "window_left": ("Window left", "WINDOW", "LEFT", "MOD_LATTICE"),
    "window_right": ("Window right", "WINDOW", "RIGHT", "MOD_LATTICE"),
    "glass": ("New glass", "GLASS", None, "MATERIAL"),  # in the group Glass
}
NEW = {"custom": "Custom", "glass": "Glass"}  # a button that always makes a new material -> its name
icons = None


# ---- the icons ------------------------------------------------------------------------------------------------------------

def ball(swatch, size=32):
    """The pixels of a small ball with the look of the swatch, from the bottom row."""
    y, x = (np.mgrid[0:size, 0:size] + 0.5) / size * 2 - 1
    r = x * x + y * y
    z = np.sqrt(np.clip(1 - r, 0, 1))
    up = 2 * z * y  # the direction of the reflection
    shine = 4 + 60 * swatch.smooth ** 3
    light = np.clip(0.42 * x * -1 + 0.62 * y + 0.66 * z, 0, 1)
    highlight = np.clip(2 * light * z - 0.66, 0, 1) ** shine * swatch.smooth
    width = 0.12 + 1.2 * (1 - swatch.smooth)  # the horizon of a room: dark below, light above
    room = 0.12 + 0.88 / (1 + np.exp(-(up - 0.05) / width * 2.2))
    color = np.array(swatch.linear)[None, None, :] * np.ones((size, size, 1))
    if swatch.pattern == "forged":
        cells = np.random.default_rng(5).random((9, 9))[(np.minimum((y + 1) * 4.5, 8)).astype(int), (np.minimum((x + 1 + 0.12 * np.sin(y * 9)) * 4.2, 8)).astype(int)]
        color = color * (0.3 + 3.2 * cells)[..., None]
    elif swatch.pattern:
        n = 3.5 if swatch.pattern == "weave" else 1.8
        color = color * np.where((np.floor(x * n) + np.floor(y * n)) % 2, 3.0, 0.35)[..., None]
    if swatch.heat:
        stops = np.array([[int(c[i:i + 2], 16) / 255 for i in (0, 2, 4)] for c in swatches.HEAT]) ** 2.2
        t = np.clip((x + 1) / 2, 0, 1) * (len(stops) - 1)
        color = np.stack([np.interp(t, np.arange(len(stops)), stops[:, k]) for k in range(3)], -1)
    metal = swatch.metal
    out = color * ((1 - metal) * (0.10 + 0.75 * light)[..., None] + metal * room[..., None])
    out += (1 - metal) * 0.05 * swatch.smooth * room[..., None] + highlight[..., None] * 0.7
    alpha = np.clip((1 - np.sqrt(r)) * size / 2, 0, 1) * (0.35 + 0.55 * min(max(getattr(swatch, "opacity", 1), 1 - max(swatch.linear)), 1) + 0.6 * highlight).clip(0, 1)
    return np.dstack([textures.to_srgb(out), alpha]).astype(np.float32)


def icon(swatch):
    if swatch.id not in icons:
        p = icons.new(swatch.id)
        p.image_size = p.icon_size = (32, 32)
        pixels = ball(swatch).ravel()
        p.image_pixels_float = p.icon_pixels_float = pixels
    return icons[swatch.id].icon_id


# ---- the materials ----------------------------------------------------------------------------------------------------------

def material_for(key):
    """The shared material of a button. It makes it at the first use. "custom" and "glass" always make a new one."""
    swatch, trim, glass = swatches.BY_ID.get(key), swatches.TRIM_BY_ID.get(key), swatches.GLASS_BY_ID.get(key)
    if swatch:
        name, match = swatch.name, lambda p: p.type == "SWATCH" and p.swatch == key
    elif trim:
        name, match = "Trim " + trim.name[0].lower() + trim.name[1:], lambda p: p.type == "TRIM" and p.trim == key
    elif glass:
        name, match = glass.name, lambda p: p.type == "GLASS"
    else:
        name, kind, side, _ = OTHERS[key]
        match = lambda p: p.type == kind and (side is None or p.side == side)
    if key not in NEW:
        for mat in bpy.data.materials:
            if mat.name.split(".")[0] == name and not mat.library and match(mat.nfsplus):
                return mat
    mat = bpy.data.materials.new(NEW.get(key, name))
    mat.use_nodes = True
    if swatch:
        mat.nfsplus.swatch, mat.nfsplus.type = key, "SWATCH"
    elif trim:
        mat.nfsplus.trim, mat.nfsplus.type = key, "TRIM"
    elif glass or key == "glass":
        materials.set_glass(mat.nfsplus, glass or swatches.GLASS_BY_ID["glass_clear"])
        mat.nfsplus.type = "GLASS"
    else:
        if side:
            mat.nfsplus.side = side
        mat.nfsplus.type = kind
    return mat


def write_heat_uvs(ob, faces):
    """The map HeatTint for the faces (their indices) of a mesh in Object Mode."""
    me = ob.data
    active = me.uv_layers.active_index
    layer = me.uv_layers.get(materials.HEAT_UV) or me.uv_layers.new(name=materials.HEAT_UV, do_init=False)
    if layer is None:  # Blender has a limit of 8 UV maps
        return False
    layer_name = layer.name
    if active >= 0:
        me.uv_layers.active_index = active
    loops = np.concatenate([np.arange(me.polygons[f].loop_start, me.polygons[f].loop_start + me.polygons[f].loop_total) for f in faces])
    vert = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", vert)
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    m = np.array(ob.matrix_world)
    points = co.reshape(-1, 3) @ m[:3, :3].T
    uv = np.empty(len(me.loops) * 2, np.float32)
    data = me.uv_layers[layer_name].data
    data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    used, back = np.unique(vert[loops], return_inverse=True)
    uv[loops, 0], uv[loops, 1] = materials.heat_uvs(points[used])[back], 0.5
    data.foreach_set("uv", uv.ravel())
    return True


def slot_of(ob, mat):
    for i, s in enumerate(ob.material_slots):
        if s.material == mat:
            return i
    ob.data.materials.append(mat)
    return len(ob.material_slots) - 1


def give(context, mat):
    """The material to the selected objects, or to the selected faces in Edit Mode. The number of objects."""
    swatch = swatches.BY_ID[mat.nfsplus.swatch] if mat.nfsplus.type == "SWATCH" else None
    n = 0
    if context.mode == "EDIT_MESH":
        objects, changed = list(context.objects_in_mode_unique_data), []
        for ob in objects:
            bm = bmesh.from_edit_mesh(ob.data)
            bm.faces.index_update()
            faces = [f for f in bm.faces if f.select]
            if not faces:
                continue
            slot = slot_of(ob, mat)
            for f in faces:
                f.material_index = slot
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
            changed.append((ob, [f.index for f in faces]))
            ob.active_material_index = slot
            n += 1
        if swatch and swatch.heat and changed:
            bpy.ops.object.mode_set(mode="OBJECT")
            for ob, faces in changed:
                write_heat_uvs(ob, faces)
            bpy.ops.object.mode_set(mode="EDIT")
        return n
    for ob in context.selected_objects:
        if ob.type not in GEOMETRY or ob.library or (ob.data and ob.data.library):
            continue
        if ob.material_slots:
            for s in ob.material_slots:
                s.material = mat
        else:
            ob.data.materials.append(mat)
        if swatch and swatch.heat and ob.type == "MESH" and len(ob.data.polygons):
            write_heat_uvs(ob, range(len(ob.data.polygons)))
        n += 1
    return n


class NFSPLUS_OT_give(bpy.types.Operator):
    """Give this material to the selected objects. In Edit Mode: to the selected faces"""

    bl_idname = "nfsplus.give"
    bl_label = "Give material"
    bl_options = {"REGISTER", "UNDO"}

    key: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        swatch = next((t[properties.key] for t in (swatches.BY_ID, swatches.TRIM_BY_ID, swatches.GLASS_BY_ID) if properties.key in t), None)
        name = swatch.name if swatch else OTHERS[properties.key][0]
        return "%s: give it to the selected objects. In Edit Mode: to the selected faces" % name

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and bool(context.selected_objects or context.mode == "EDIT_MESH")

    def execute(self, context):
        mat = material_for(self.key)
        n = give(context, mat)
        if not n:
            if not mat.users:
                bpy.data.materials.remove(mat)
            self.report({"WARNING"}, "Select faces" if context.mode == "EDIT_MESH" else "Select an object with faces")
            return {"CANCELLED"}
        self.report({"INFO"}, "%s: %d objects" % (mat.name, n))
        return {"FINISHED"}


class NFSPLUS_OT_heat_flip(bpy.types.Operator):
    """Turn the heat tint of the selected objects around: the hot end becomes the cold end"""

    bl_idname = "nfsplus.heat_flip"
    bl_label = "Turn the heat tint around"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_objects)

    def execute(self, context):
        n = 0
        for me in {o.data for o in context.selected_objects if o.type == "MESH" and not o.data.library}:
            layer = me.uv_layers.get(materials.HEAT_UV)
            if layer:
                uv = np.empty(len(me.loops) * 2, np.float32)
                layer.data.foreach_get("uv", uv)
                uv[0::2] = 1 - uv[0::2]
                layer.data.foreach_set("uv", uv)
                me.update()
                n += 1
        return {"FINISHED"} if n else {"CANCELLED"}


# ---- Convert -------------------------------------------------------------------------------------------------------------------
# A word in the name of a material -> its swatch, for models with no metallic value (Assetto Corsa and old games).
HINTS = [("mirror", "mirror"), ("chrome", "chrome_smooth"), ("rubber", "rubber_rough"), ("tyre", "rubber_rough"), ("tire", "rubber_rough"),
         ("gasket", "rubber_rough"), ("alumin", "aluminum_rough"), ("alloy", "aluminum_rough"), ("steel", "nickel_rough"), ("nickel", "nickel_smooth"),
         ("bolt", "aluminum_rough"), ("screw", "aluminum_rough")]
NEAR = 0.18  # the distance to a swatch that still looks like the material


def guess(mat, files):
    """(type, swatch id or None) for an imported material. files: textures.Textures, for the pixels and the small bakes."""
    kind, _ = materials.resolve(mat)
    if kind != "CUSTOM":
        return kind, None
    low = mat.name.lower()
    node = materials.principled(mat)
    if node:
        inputs = "Base Color", "Metallic", "Roughness", "Alpha"
        if any(files.detailed(node.inputs[n]) for n in inputs) or files.detailed(node.inputs["Normal"], textures.FLAT_NORMAL):
            return "CUSTOM", None
        values = [files.read(mat, node, n, n == "Base Color", []) for n in inputs]
        if any(isinstance(v, np.ndarray) for v in values) or files.normal(mat, node, []) is not None:
            return "CUSTOM", None
        color, metal, rough, alpha = values
        if alpha < 0.6:
            return "GLASS", None
    else:
        color = tuple(float(c) for c in textures.to_srgb(np.array(mat.diffuse_color[:3])))
        metal, rough = mat.metallic, mat.roughness
    gray = max(color) - min(color) < 0.15
    if gray and metal < 0.5:
        for word, swatch in HINTS:
            if word in low:
                return "SWATCH", swatch
    if gray and metal > 0.9 and min(color) > 0.7:
        color = (0.773,) * 3  # a light gray metal is chrome or aluminum for the eye: only its smoothness selects the swatch
    swatch, distance = swatches.nearest(color, metal, 1 - rough)
    return ("SWATCH", swatch.id) if distance < NEAR else ("CUSTOM", None)


def name_material(ob):
    """The meshes of an export of the game have no materials, but their names are the materials: M_GrilleA_Max.001. Gives the object this
    material, or returns None."""
    found = re.match(r"M_[A-Za-z0-9_]+?_Max(?![A-Za-z0-9])", ob.name)
    if not found or ob.library or ob.data.library:
        return None
    mat = bpy.data.materials.get(found[0])
    if mat is None:
        mat = bpy.data.materials.new(found[0])
        mat.use_nodes = True
    if len(ob.data.materials):
        ob.data.materials[0] = mat
    else:
        ob.data.materials.append(mat)
    return mat


class NFSPLUS_OT_convert(bpy.types.Operator):
    """Give a start type to each material of the selected objects that has the type Auto. A plain color gets the nearest swatch, a
    material with textures becomes Custom. The nodes of the materials stay. A mesh of the game with no material gets the one of its name"""

    bl_idname = "nfsplus.convert"
    bl_label = "Convert materials"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and (bool(context.selected_objects) or root_of(context) is not None)

    def execute(self, context):
        root = root_of(context)
        objects = context.selected_objects or below(root)
        if root in objects:
            objects = list(objects) + list(below(root))
        made = [name_material(o) for o in objects if o.type == "MESH" and not any(s.material for s in o.material_slots)]
        found, done = {s.material: None for o in objects if o.type in GEOMETRY for s in o.material_slots if s.material}, {}
        scene = bpy.data.scenes.new("nfsplus_convert")  # for the bakes
        try:
            files = textures.Textures("", scene, 16)
            kinds = {mat: guess(mat, files) for mat in found if mat.nfsplus.type == "AUTO" and not mat.library}
        finally:
            bpy.data.scenes.remove(scene)
        for mat, (kind, swatch) in kinds.items():
            if kind == "SWATCH":
                mat.nfsplus.swatch = swatch
            if kind == "GLASS":
                materials.set_glass(mat.nfsplus, *materials.glass_guess(mat))
            if kind in {"SWATCH", "CUSTOM", "GLASS"}:
                mat.nfsplus.type = kind
            done.setdefault(kind, []).append(mat.name)
        if any(made):
            done.setdefault("GAME", []).extend(sorted({m.name for m in made if m and m not in kinds}))
        for kind, names in done.items():
            print("NFS+: %s: %s" % (materials.LABELS.get(kind, kind), ", ".join(names)))
        parts = ["%d %s" % (len(names), {"SWATCH": "swatch" if len(names) == 1 else "swatches", "CUSTOM": "custom"}.get(kind, materials.LABELS.get(kind, kind).lower()))
                 for kind, names in done.items()]
        self.report({"INFO"}, "Materials: " + (", ".join(parts) or "nothing to convert"))
        return {"FINISHED"}


# ---- the license plate ----------------------------------------------------------------------------------------------------------
# The plate mesh of the game (meshes.md 15.49), made from its numbers: a plate with 16 quads for the text. UVChannel1 shows the
# plate image. The whole part of u in UVChannel2 and UVChannel3 is the number of the character: UVChannel3 has the characters moved by a half.
PLATE_SIZE = (0.3150, 0.1587)  # m: the size where UVChannel1 goes from 0 to 1


def plate_mesh():
    """The mesh: X is the width, Z the height, the front looks to +Y (the rear of a car)."""
    w, h = PLATE_SIZE
    # For a person behind the car, -X is on the right: u grows to -X.
    v0, v1, u0, step = 0.174, 0.682, 0.049, (0.952 - 0.049) / 16
    outside, edge = (0.99, 0.02), 0.004  # a face with no text
    columns, rows = [edge] + [u0 + k * step for k in range(17)] + [1 - edge], [edge, v0, v1, 1 - edge]
    quads = [((columns[i], rows[j], columns[i + 1], rows[j + 1]), i - 1 if j == 1 and 1 <= i <= 16 else None) for i in range(18) for j in range(3)]
    half = 0.0175  # the width of a half character in UVChannel2
    vertices, faces, uvs = [], [], [[], [], [], []]
    for (a, b, c, d), k in quads:
        n = len(vertices)
        corners = [(a, b), (c, b), (c, d), (a, d)]
        vertices += [((0.5 - u) * w, 0.0, (v - 0.5) * h) for u, v in corners]
        faces.append((n, n + 1, n + 2, n + 3))
        for u, v in corners:
            uvs[0].append((0.78 + 0.043 * u, 0.257 + 0.043 * v))
            uvs[1].append((u, v))
            for set_, shift in ((2, 0), (3, 1)):
                place = None if k is None else k - shift
                if place is None or place < 0 or place >= 16 - 2 * shift:
                    uvs[set_].append(outside)
                    continue
                tile, right = place // 2 + 1, place % 2
                s = (u - a) / (c - a)
                uvs[set_].append((tile + 0.005 + half * (right + s), 0.5 + 0.495 * (v - v0) / (v1 - v0)))
    me = bpy.data.meshes.new("License plate")
    me.from_pydata(vertices, [], faces)
    for k, uv in enumerate(uvs):
        me.uv_layers.new(name="UVChannel%d" % k, do_init=False).data.foreach_set("uv", np.array(uv, np.float32).ravel())
    me.uv_layers.active_index = 1
    me.uv_layers[1].active_render = True
    me.update()
    return me


class NFSPLUS_OT_add_plate(bpy.types.Operator):
    """Add a license plate at the 3D cursor. The game shows the plate and the text of the player on it. Move, turn and scale it, but do
    not change its UV maps"""

    bl_idname = "nfsplus.add_plate"
    bl_label = "Add license plate"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        mat = next((m for m in bpy.data.materials if m.nfsplus.type == "PLATE" and not m.library), None)
        if mat is None:
            mat = bpy.data.materials.new("License plate")
            mat.use_nodes = True
            mat.nfsplus.type = "PLATE"
        me = plate_mesh()
        me.materials.append(mat)
        ob = bpy.data.objects.new("License plate", me)
        context.collection.objects.link(ob)
        ob.location = context.scene.cursor.location
        if ob.location.y < -0.5:  # the front of the car
            ob.rotation_euler.z = np.pi
        adopt(context, ob)
        for o in context.selected_objects:
            o.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        return {"FINISHED"}


# ---- the panel -----------------------------------------------------------------------------------------------------------------------

class NFSPLUS_PT_palette(Panel, bpy.types.Panel):
    bl_label = "Default materials"
    bl_idname = "NFSPLUS_PT_palette"
    bl_order = 2

    def draw(self, context):
        layout = self.layout
        layout.operator(NFSPLUS_OT_convert.bl_idname, icon="SHADERFX")
        grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for key, (label, _, _, icon_name) in OTHERS.items():
            if key == "glass":
                continue
            grid.operator(NFSPLUS_OT_give.bl_idname, text=label, icon=icon_name).key = key
        layout.operator(NFSPLUS_OT_add_plate.bl_idname, icon="FILE_TEXT")
        for key, name, rows in [("glass", "Glass", swatches.GLASS), ("trims", "Paint trims (carbon, chrome)", swatches.TRIMS)] + swatches.GROUPS:
            header, body = layout.panel("NFSPLUS_swatches_" + key, default_closed=key != "plastic")
            header.label(text=name)
            if body:
                grid = body.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
                for s in rows:
                    grid.operator(NFSPLUS_OT_give.bl_idname, text=s.short, icon_value=icon(s)).key = s.id
                if key == "glass":
                    body.operator(NFSPLUS_OT_give.bl_idname, text=OTHERS[key][0], icon=OTHERS[key][3]).key = key


CLASSES = (NFSPLUS_OT_give, NFSPLUS_OT_heat_flip, NFSPLUS_OT_convert, NFSPLUS_OT_add_plate, NFSPLUS_PT_palette)


def register():
    global icons
    icons = bpy.utils.previews.new()
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
    bpy.utils.previews.remove(icons)
