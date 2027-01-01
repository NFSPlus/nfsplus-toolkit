# The lights: the bake of the glow, the faces that glow evenly, and the glow in the 3D view.
#
# The workflow is the usual one of Blender: select a function, put lights into the lamp, select the mesh, Bake, look, change the power, Bake.
# Each function of a material has one image. The export puts the images into the channels of T_Emissive.
#
# A face can also glow evenly, with no bake. It keeps its function in the mesh attribute "nfsplus_light". The export makes one section for each
# set of functions of a material with no image, with a small texture of one color, thus it needs no UV map. The export also writes the light
# group into the alpha of VColor1, from the function and the place of the face.
import json
import os
import re
import tempfile
import time

import bmesh
import bpy
import mathutils
import numpy as np
from bpy.app.handlers import persistent

from . import materials, proxies, swatches, textures
from .car import adopt

LAYER = "nfsplus_light"
RED, GREEN, BLUE, ALPHA, HEAD, TAIL = 1, 2, 4, 8, 16, 32  # the channels of T_Emissive, and the light group
FUNCTIONS = 15
# The alpha of VColor1: (left, right). Left is +X.
ALPHAS = {HEAD: (0.8, 0.6), TAIL: (0.4, 0.2)}
# id -> (label, light group, channel, the color of the material, text)
KEYS = {
    "headlight": ("Headlight", HEAD, BLUE, "light_headlight", "The low beam and the high beam"),
    "running": ("Running light", HEAD, GREEN, "light_running", "The daytime running light"),
    "blinker_f": ("Front blinker", HEAD, RED, "light_blinker", "The game turns on the correct side"),
    "tail": ("Taillight", TAIL, GREEN, "light_tail", "On together with the headlights"),
    "brake": ("Brake light", TAIL, ALPHA, "light_brake", "A lamp can be a taillight and a brake light"),
    "blinker_r": ("Rear blinker", TAIL, RED, "light_blinker", "The game turns on the correct side"),
    "reverse": ("Reverse light", TAIL, BLUE, "light_reverse", "On in the reverse gear"),
}
ITEMS = [(key, k[0], k[4], n) for n, (key, k) in enumerate(KEYS.items())]
LIT = materials.LIT
# The start value of Brightness: from the lights of the GR Corolla that the team set in the game.
BRIGHTNESS = {"headlight": 0.1, "running": 0.05, "blinker_f": 0.5, "tail": 0.5, "brake": 0.5, "blinker_r": 0.5, "reverse": 0.5}
GLASS_BRIGHTNESS = {"headlight": 0.5, "running": 0.5, "blinker_f": 1.0, "tail": 0.3, "brake": 0.3, "blinker_r": 1.0, "reverse": 0.3}
# The glow in the game by day is 1 - exp(-GLOW * GAINS * Brightness * color * value). The game gives each
# function its own brightness. A glass glows less than a bucket (measured with an opacity of 0.1).
GLOW = 33
GAINS = {"headlight": 1.0, "running": 0.2, "blinker_f": 1.5, "tail": 0.65, "brake": 3.1, "blinker_r": 1.5, "reverse": 1.1}
GLASS_GAIN = 0.025


# ---- the functions of the faces -----------------------------------------------------------------------------------------------------

def bits_of(me):
    """The functions of each face of a mesh in Object Mode, or None."""
    a = me.attributes.get(LAYER)
    if a is None or a.domain != "FACE" or a.data_type != "INT" or not len(a.data):
        return None
    out = np.empty(len(a.data), np.int32)
    a.data.foreach_get("value", out)
    return out


def sets_of(ob):
    """{the number of a material slot: the sets of functions of its faces}."""
    me = ob.data if ob.type == "MESH" else None
    bits = bits_of(me) if me else None
    if bits is None or not bits.any() or not ob.material_slots:
        return {}
    index = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", index)
    index = np.clip(index, 0, len(ob.material_slots) - 1)
    out = {}
    for k in np.unique(index):
        s = ob.material_slots[k].material
        if s and materials.resolve(s)[0] in LIT:
            out[int(k)] = functions_of(s, bits[index == k])
    return out


def split(mat, functions):
    """The functions that make a section of their own: none when the material has images, because the images have the functions then."""
    return functions & FUNCTIONS if functions and materials.resolve(mat)[0] in LIT and not materials.has_light_images(mat) else 0


def split_faces(mat, bits):
    return bits & split(mat, FUNCTIONS)


def functions_of(mat, bits):
    return [int(b) for b in np.unique(split_faces(mat, bits))]


def suffix(functions):
    """The end of the name of a section."""
    return "".join("_" + word for k, (_, _, word) in enumerate(materials.LIGHT_IMAGES) if functions & 1 << k)


def centers(co, vert, total):
    """The middle of each face."""
    if not len(total):
        return np.zeros((0, 3), np.float32)
    return np.add.reduceat(co[vert], np.cumsum(total) - total) / total[:, None]


def groups(bits, y):
    """The light group of each face: from its function, else from its place. The front of the car looks to -Y."""
    return np.where(bits & (HEAD | TAIL), bits & (HEAD | TAIL), np.where(y < 0, HEAD, TAIL))


def lit_faces(mat, bits):
    """The faces that get a light group from the export."""
    if materials.resolve(mat)[0] == "LIGHT" or materials.has_light_images(mat):
        return np.ones(len(bits), bool)
    return (bits & (HEAD | TAIL)) != 0


def alphas(bits, at, painted):
    """The alpha of VColor1 of each face. at: the middle of each face. painted: the alpha of the modder. It stays on a face with no function."""
    out, group = np.ones(len(bits), np.float32), groups(bits, at[:, 1])
    for one, (left, right) in ALPHAS.items():
        out = np.where(group == one, np.where(at[:, 0] >= 0, left, right), out)
    own = (bits & (HEAD | TAIL) == 0) & (painted > 0.1) & (painted < 0.9)
    return np.where(own, painted, out).astype(np.float32)


def given(bits, group, channel):
    """The functions of the faces with one more function. A face has one light group."""
    return np.where(bits & group, bits, 0) | group | channel


def removed(bits, group, channel):
    left = np.where(bits & group, bits & ~channel, bits)
    return np.where(left & FUNCTIONS, left, 0)


# ---- the other side of the car ----------------------------------------------------------------------------------------------------------

def face_centers(ob):
    """The middle of each face of a mesh in the frame of the car."""
    from .export import place_of
    c, m = np.empty(len(ob.data.polygons) * 3, np.float32), np.array(place_of(ob, bpy.context.scene.nfsplus))
    ob.data.polygons.foreach_get("center", c)
    return c.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def across(at, which):
    """[(a face, the faces at the same place on the other side of the car)] for the faces of a mask. at: the middle of each face."""
    tree, out = mathutils.kdtree.KDTree(len(at)), []
    for i, c in enumerate(at.tolist()):
        tree.insert(c, i)
    tree.balance()
    for i in np.flatnonzero(which).tolist():
        x, y, z = at[i].tolist()
        found = [j for _, j, _ in tree.find_range((-x, y, z), 0.0005)]  # a mesh can have a front face and a back face at one place
        if not found:
            _, j, d = tree.find((-x, y, z))
            found = [j] if d < 0.01 else []
        out.append((i, found))
    return out


def one_side(at, which):
    """The faces of a mask with no partner in the mask on the other side, where the mesh has a face for it: [(a face, the faces there)]."""
    left, right = int((which & (at[:, 0] >= 0)).sum()), int((which & (at[:, 0] < 0)).sum())
    if abs(left - right) <= 0.1 * max(left, right):  # the usual lamp: no search
        return []
    found = [(i, js) for i, js in across(at, which) if js and not which[js].any()]
    return found if len(found) > 0.1 * which.sum() else []


def slot_index(ob):
    index = np.empty(len(ob.data.polygons), np.int32)
    ob.data.polygons.foreach_get("material_index", index)
    return np.clip(index, 0, max(len(ob.material_slots) - 1, 0))


def slots_of(ob, kinds):
    return [k for k, s in enumerate(ob.material_slots) if s.material and materials.resolve(s.material)[0] in kinds]


def fill_other_side(ob):
    """A lamp with the light material on one side of the car gets it on the other side, with the same functions."""
    lit, plain = slots_of(ob, {"LIGHT"}), slots_of(ob, PLAIN)
    if not lit or not plain or ob.data.library:
        return
    index, bits = slot_index(ob), bits_of(ob.data)
    found = [(i, j) for i, js in one_side(face_centers(ob), np.isin(index, lit)) for j in js if index[j] in plain]
    if not found:
        return
    source, target = np.array(found).T
    index[target] = index[source]
    ob.data.polygons.foreach_set("material_index", index)
    if bits is not None:
        bits[target] = bits[source]
        ob.data.attributes[LAYER].data.foreach_set("value", bits)
    ob.data.update()


def check(context, meshes, add):
    """A lamp that is ready only on one side of the car. With Both sides off, this is the plan of the modder."""
    if not context.scene.nfsplus_lights.mirror:
        return
    for ob in meshes:
        lit = slots_of(ob, LIT) if ob.type == "MESH" and len(ob.data.polygons) else []
        if not lit:
            continue
        index, bits, at = slot_index(ob), bits_of(ob.data), face_centers(ob)
        side = lambda found: "left" if at[found[0][0], 0] >= 0 else "right"
        found = one_side(at, np.isin(index, slots_of(ob, {"LIGHT"})))
        if found:
            add("WARNING", "%s has the light material only on the %s side of the car. Select it and press Bake or Glow evenly" % (ob.name, side(found)), ob)
            continue
        for label, group, channel, *_ in KEYS.values() if bits is not None else ():
            found = one_side(at, np.isin(index, lit) & (bits & group != 0) & (bits & channel != 0))
            if found:
                add("WARNING", "%s: the %s glows evenly only on the %s side of the car. In Edit Mode, select these faces and press Glow evenly again"
                    % (ob.name, label.lower(), side(found)), ob)


# ---- the materials ----------------------------------------------------------------------------------------------------------------------
PLAIN = {"SWATCH", "CUSTOM", "GLOW", "TRIM"}  # a lamp with one of these can become a light



def light_material(mat, group, among):
    """The material with the type Light for faces that get a function: the same look, with the name "<name> front light" or "<name> rear
    light". Each lamp has its own material, because a bake needs its own image. among: the light materials of the meshes that the modder
    selected together. One of them that was made from the same material is used again."""
    if mat and materials.resolve(mat)[0] in LIT:
        return mat
    end = "front light" if group == HEAD else "rear light"
    name = "%s %s" % (re.sub(r"\.\d{3}$", "", mat.name), end) if mat else end.capitalize()
    found = next((m for m in among if m.nfsplus.light_source == (mat.name if mat else "") and re.sub(r"\.\d{3}$", "", m.name) == name), None)
    if found:
        return found
    if mat is None:
        out = bpy.data.materials.new(name)
        out.use_nodes = True
    else:
        out = mat.copy()
        out.name = name
    kind, value = materials.resolve(mat) if mat else ("CUSTOM", "")
    out.nfsplus.type, out.nfsplus.kept, out.nfsplus.light_source = "LIGHT", "", mat.name if mat else ""
    look = swatches.BY_ID.get(value) if kind == "SWATCH" else swatches.TRIM_BY_ID.get(value) if kind == "TRIM" else None
    node = materials.principled(out)
    if look and node:  # the look was in the preview of the swatch, not in the shader of the modder
        for key, v in (("Base Color", (*look.linear, 1)), ("Metallic", look.metal), ("Roughness", 1 - look.smooth)):
            for link in list(node.inputs[key].links):
                out.node_tree.links.remove(link)
            node.inputs[key].default_value = v
    return out


def light_materials(objects):
    return list(dict.fromkeys(s.material for o in objects for s in o.material_slots if s.material and materials.resolve(s.material)[0] == "LIGHT"))


def start_brightness(mat, key):
    """The brightness for a function, when the material has no value yet."""
    if not mat.nfsplus.is_property_set("light_brightness"):
        mat.nfsplus.light_brightness = (GLASS_BRIGHTNESS if materials.resolve(mat)[0] == "GLASS" else BRIGHTNESS)[key]


def slot_for(ob, k, cache, group, among):
    """The number of the slot with the light material for the faces of slot k."""
    if k not in cache:
        mat = ob.material_slots[k].material if k < len(ob.material_slots) else None
        new = light_material(mat, group, among)
        among.append(new)  # the next mesh of the selection can use it
        if new == mat:
            cache[k] = k
        else:
            at = next((i for i, s in enumerate(ob.material_slots) if s.material == new), None)
            if at is None:
                ob.data.materials.append(new)
                at = len(ob.material_slots) - 1
            cache[k] = at
    return cache[k]


def selected_faces(context, ob, bm):
    """The numbers of the selected faces, with Both sides also of the same faces on the other side of the car."""
    from .export import place_of
    bm.faces.ensure_lookup_table()
    bm.faces.index_update()
    which = np.array([f.select for f in bm.faces], bool)
    if which.any() and context.scene.nfsplus_lights.mirror:
        m = np.array(place_of(ob, context.scene.nfsplus))
        at = np.array([f.calc_center_median() for f in bm.faces]) @ m[:3, :3].T + m[:3, 3]
        for _, js in across(at, which.copy()):
            which[js] = True
    return np.flatnonzero(which).tolist()


def apply(context, change, light, every=False, group=0):
    """Changes the functions of the selected faces (selected_faces), or of all faces of the selected objects. light: the faces with a function get a light
    material, with every: all of the faces. group: the light group, or 0 for the group of the place. (the number of faces, the light materials)."""
    done, among = set(), light_materials(context.objects_in_mode if context.mode == "EDIT_MESH" else context.selected_objects)
    n = 0
    if context.mode == "EDIT_MESH":
        work = []
        for ob in context.objects_in_mode_unique_data:
            bm = bmesh.from_edit_mesh(ob.data)
            chosen = selected_faces(context, ob, bm)
            if chosen:
                work.append((ob, bm, bm.faces.layers.int.get(LAYER), chosen))
        old = [np.array([bm.faces[i][layer] if layer else 0 for i in chosen], np.int32) for _, bm, layer, chosen in work]
        new = change(np.concatenate(old)) if old else []
        at = 0
        for ob, bm, layer, chosen in work:
            layer = layer or bm.faces.layers.int.new(LAYER)  # a new layer makes the old references to faces wrong
            bm.faces.ensure_lookup_table()
            faces, cache = [bm.faces[i] for i in chosen], {}
            side = group or (HEAD if np.mean([(ob.matrix_world @ f.calc_center_median()).y for f in faces]) < 0 else TAIL)
            for f in faces:
                f[layer] = int(new[at])
                at += 1
                if light and (f[layer] or every):
                    f.material_index = slot_for(ob, f.material_index, cache, side, among)
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
            if cache:
                ob.active_material_index = next(iter(cache.values()))
                done |= {ob.material_slots[k].material for k in cache.values()}
            n += len(faces)
        return n, done
    objects = list({ob.data: ob for ob in context.selected_objects if ob.type == "MESH" and not ob.data.library and len(ob.data.polygons)}.values())
    old = [bits_of(ob.data) if bits_of(ob.data) is not None else np.zeros(len(ob.data.polygons), np.int32) for ob in objects]
    new = change(np.concatenate(old)) if old else []
    at = 0
    for ob, before in zip(objects, old):
        me = ob.data
        mine = np.asarray(new[at:at + len(before)], np.int32)
        at += len(before)
        layer = me.attributes.get(LAYER)
        if layer is not None and (layer.domain != "FACE" or layer.data_type != "INT"):
            me.attributes.remove(layer)
            layer = None
        layer = layer or me.attributes.new(LAYER, "INT", "FACE")
        layer.data.foreach_set("value", mine)
        if light and (every or mine.any()):
            index, cache = np.empty(len(me.polygons), np.int32), {}
            me.polygons.foreach_get("material_index", index)
            if ob.material_slots:
                index = np.clip(index, 0, len(ob.material_slots) - 1)
            now = index.copy()
            side = group or (HEAD if np.mean([(ob.matrix_world @ mathutils.Vector(v)).y for v in ob.bound_box]) < 0 else TAIL)
            chosen = np.ones(len(mine), bool) if every else mine != 0
            for k in np.unique(index[chosen]):
                now[(index == k) & chosen] = slot_for(ob, int(k), cache, side, among)
            me.polygons.foreach_set("material_index", now)
            ob.active_material_index = next(iter(cache.values()))
            done |= {ob.material_slots[k].material for k in cache.values()}
        me.update()
        n += len(before)
    return n, done


# ---- the lights of Blender ----------------------------------------------------------------------------------------------------------------
NEAR = 0.3  # m: a mesh at this distance from the lamp blocks the light
FREE = 2.0  # m: a light with no function counts for the lamps at this distance
PIXELS = 4000  # a lamp with fewer pixels in its image gets a larger image or a new UV map
FAULTS = 0.001  # the part of the surface with the light of another place, from where the lamp gets a new UV map
LEFT = "nfsplus_faults"  # the property of a material with this part after a new UV map
ISLAND = 4  # pixels: the smallest island of a new UV map
MADE = materials.BAKED


def box_of(ob):
    a = np.array([ob.matrix_world @ mathutils.Vector(v) for v in ob.bound_box])
    return a.min(0), a.max(0)


def is_near(at, boxes, d=NEAR):
    return any((at > low - d).all() and (at < high + d).all() for low, high in boxes)


def lights_for(context, objects, key):
    """The visible lights for a function, as in each bake of Blender: the distance does not matter. A light with no function counts only near the
    lamps, because it can be for another lamp."""
    boxes = [b for o in objects for b in lamps_of(o)]
    return [o for o in context.visible_objects if o.type == "LIGHT" and o.data.energy > 0 and (o.data.nfsplus_function == key
            or o.data.nfsplus_function == "any" and o.data.type != "SUN" and is_near(np.array(o.matrix_world.translation), boxes, FREE))]


def lamps_of(ob):
    """The boxes of the lamps of a mesh. A mesh with the left and the right lamp has two boxes."""
    if ob.type != "MESH" or not len(ob.data.vertices):
        return [box_of(ob)]
    co = np.empty(len(ob.data.vertices) * 3, np.float32)
    ob.data.vertices.foreach_get("co", co)
    m = np.array(ob.matrix_world)
    co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    sides = [co] if (co[:, 0] >= 0).all() or (co[:, 0] < 0).all() or np.ptp(co[:, 0]) < 0.6 else [co[co[:, 0] >= 0], co[co[:, 0] < 0]]
    return [(c.min(0), c.max(0)) for c in sides]


def targets(context):
    """The meshes to bake: the selected ones. With only a light selected: the meshes of the last bake or of Add light."""
    p = context.scene.nfsplus_lights
    found = [o for o in (context.objects_in_mode if context.mode == "EDIT_MESH" else context.selected_objects) if o.type == "MESH" and len(o.data.polygons)]
    if found:
        return found
    names = json.loads(p.targets) if p.targets else []
    return [o for o in (context.view_layer.objects.get(n) for n in names) if o and o.type == "MESH" and o.visible_get()]


def remember(context, objects):
    context.scene.nfsplus_lights.targets = json.dumps([o.name for o in objects])


def lamp_material(objects):
    """The material that the panel shows for the lamp."""
    mats = [s.material for o in objects for s in o.material_slots if s.material]
    return next((m for m in mats if materials.resolve(m)[0] == "LIGHT"), None) or next((m for m in mats if materials.resolve(m)[0] == "GLASS" and m.nfsplus.is_property_set("light_brightness")), None)


class ObjectMode:
    """Object Mode for an operator. Edit Mode comes back at the end."""

    def __enter__(self):
        self.edit = bpy.context.mode == "EDIT_MESH"
        if self.edit:
            bpy.ops.object.mode_set(mode="OBJECT")

    def __exit__(self, *_):
        if self.edit:
            bpy.ops.object.mode_set(mode="EDIT")


class NFSPLUS_OT_add_light(bpy.types.Operator):
    """Put a point light into the middle of the selected lamp, or of the selected faces. It is a normal light of Blender: move it, copy it, change its power. The bake takes all lights in the lamp"""

    bl_idname = "nfsplus.add_light"
    bl_label = "Add light"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        p, objects = context.scene.nfsplus_lights, targets(context)
        label, _, _, color, _ = KEYS[p.function]
        at = np.array(context.scene.cursor.location)
        if objects:
            at = np.mean(lamps_of(objects[0])[0], 0)
            remember(context, objects)
        if context.mode == "EDIT_MESH":
            chosen = [(o.matrix_world @ f.calc_center_median(), (o.matrix_world.to_3x3() @ f.normal).normalized())
                      for o in objects for f in bmesh.from_edit_mesh(o.data).faces if f.select]
            if chosen:
                at = np.mean([np.array(c) + np.array(n) * 0.01 for c, n in chosen], 0)
            bpy.ops.object.mode_set(mode="OBJECT")
        data = bpy.data.lights.new(label, "POINT")
        data.energy, data.shadow_soft_size, data.nfsplus_function = 1.0, 0.005, p.function
        rgb = materials.LIGHT_COLORS[[c[0] for c in materials.LIGHT_COLORS].index(color)][3]
        data.color = [c / max(rgb) for c in rgb]
        ob = bpy.data.objects.new(label, data)
        ob.location = at
        ob.show_in_front = True
        context.scene.collection.objects.link(ob)
        adopt(context, ob)
        for o in context.selected_objects:
            o.select_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        return {"FINISHED"}


# ---- the bake -------------------------------------------------------------------------------------------------------------------------------

def light_layer(ob, mat):
    """The name of the UV map that the export uses as UV 0 (export.uv_sets)."""
    layers = ob.data.uv_layers
    named = materials.uv_name(mat)
    if named and named in layers:
        return named
    return next((l.name for l in layers if l.name.lower() == "uvchannel0"), None) or next((l.name for l in layers if l.active_render), None)


def islands(vert, uv, first, total):
    """The number of the UV island of each face. Faces are in one island when they share a corner: the same vertex at the same place."""
    node = np.unique(np.c_[vert, np.round(uv * 1e5)].astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)
    label, face = np.arange(len(first)), np.repeat(np.arange(len(first)), total)
    while len(label):
        low = np.full(node.max() + 1, len(first))
        np.minimum.at(low, node, label[face])
        new = np.minimum.reduceat(low[node], first)
        new = new[new]  # a label is a face of the same island: its label is as good or better
        if (new == label).all():
            break
        label = new
    return np.unique(label, return_inverse=True)[1].reshape(-1)


def enlarge(me, mat, slots, name, size):
    """Small islands get at least ISLAND pixels in both directions. An island between the pixels gets no light in a bake."""
    n, loops = len(me.polygons), len(me.loops)
    first, total, index = (np.empty(n, np.int32) for _ in range(3))
    vert, uv = np.empty(loops, np.int32), np.empty(loops * 2, np.float32)
    for key, a in (("loop_start", first), ("loop_total", total), ("material_index", index)):
        me.polygons.foreach_get(key, a)
    me.loops.foreach_get("vertex_index", vert)
    layer = me.uv_layers[name].data
    layer.foreach_get("uv", uv)
    uv = uv.reshape(-1, 2)
    mine = np.array([m == mat for m in slots])[np.clip(index, 0, len(slots) - 1)]
    corner = np.repeat(mine, total)
    if not mine.any():
        return
    count, part = total[mine], uv[corner]
    label = np.repeat(islands(vert[corner], part, np.cumsum(count) - count, count), count)
    low, high = np.full((label.max() + 1, 2), np.inf), np.full((label.max() + 1, 2), -np.inf)
    np.minimum.at(low, label, part)
    np.maximum.at(high, label, part)
    middle, scale = (low + high) / 2, np.maximum(ISLAND / size / np.maximum(high - low, 1e-7), 1)
    uv[corner] = ((part - middle[label]) * scale[label] + middle[label]).astype(np.float32)
    layer.foreach_set("uv", uv.ravel())


def uv_selected(corner, layer):
    """Blender 5.0 moved the selection from the UV to the corner."""
    return corner.uv_select_vert if hasattr(corner, "uv_select_vert") else corner[layer].select


def unwrap(context, objects, mat, size):
    """A new UV map for the faces of a material: no face is on top of another one, and each island has its own pixels."""
    active, selected, back = context.view_layer.objects.active, context.selected_objects, []
    objects = list({ob.data: ob for ob in objects if ob.type == "MESH" and not ob.data.library}.values())
    for ob in selected:
        ob.select_set(False)
    names = {}
    for ob in objects:
        me = ob.data
        names[ob] = light_layer(ob, mat) or me.uv_layers.new(name="UVMap").name
        back.append((me, me.uv_layers.active.name))
        me.uv_layers.active = me.uv_layers[names[ob]]
        ob.select_set(True)
    context.view_layer.objects.active = objects[0]
    tools = context.tool_settings
    mode, sync = tuple(tools.mesh_select_mode), tools.use_uv_select_sync
    tools.mesh_select_mode, tools.use_uv_select_sync = (False, False, True), False

    def select(test):
        n = 0
        for ob in objects:
            bm = bmesh.from_edit_mesh(ob.data)
            layer, slots = bm.loops.layers.uv.active, [s.material for s in ob.material_slots]
            for f in bm.faces:
                f.hide_set(False)
                on = bool(slots) and slots[min(f.material_index, len(slots) - 1)] == mat and test(f, layer)
                f.select_set(on)
                n += on
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)
        return n

    def move(by):
        by = mathutils.Vector(by)
        for ob in objects if by.length else ():
            bm = bmesh.from_edit_mesh(ob.data)
            layer = bm.loops.layers.uv.active
            for f in bm.faces:
                for c in f.loops if f.select else ():
                    c[layer].uv += by
            bmesh.update_edit_mesh(ob.data, loop_triangles=False, destructive=False)

    try:
        bpy.ops.object.mode_set(mode="EDIT")
        select(lambda f, layer: True)
        for k, angle in enumerate((1.15, 0.8, 0.5, 0.2)):
            bpy.ops.uv.smart_project(angle_limit=angle, island_margin=0.002)
            move((2 * k, 0))  # next to the islands of the passes before
            # Smart UV Project can put a fold of the mesh on top of its other faces: these faces get their own islands.
            select(lambda f, layer: True)
            bpy.ops.uv.select_all(action="DESELECT")
            bpy.ops.uv.select_overlap()
            if not select(lambda f, layer: all(uv_selected(c, layer) for c in f.loops)):
                break
        select(lambda f, layer: True)
        bpy.ops.uv.select_all(action="SELECT")
        bpy.ops.uv.average_islands_scale()
        pack = dict(rotate=True, rotate_method="ANY", margin_method="ADD", margin=1.5 / size, shape_method="CONCAVE")
        bpy.ops.uv.pack_islands(**pack)
        bpy.ops.object.mode_set(mode="OBJECT")
        for ob in objects:
            enlarge(ob.data, mat, [s.material for s in ob.material_slots], names[ob], size)
        bpy.ops.object.mode_set(mode="EDIT")
        select(lambda f, layer: True)
        bpy.ops.uv.select_all(action="SELECT")
        bpy.ops.uv.pack_islands(**pack)
    finally:
        bpy.ops.object.mode_set(mode="OBJECT")
        tools.mesh_select_mode, tools.use_uv_select_sync = mode, sync
        for me, name in back:
            me.uv_layers.active = me.uv_layers[name]
        for ob in objects:
            ob.select_set(False)
        for ob in selected:
            ob.select_set(True)
        context.view_layer.objects.active = active


def into_tile_0(uv, total):
    """The bake writes only from 0 to 1, and the textures repeat: each face moves by whole units."""
    first = np.cumsum(total) - total
    low = np.floor(np.add.reduceat(uv, first) / total[:, None])
    return uv - np.repeat(low, total, 0)


def near_faces(arrays, box):
    """The faces that touch a box (low, high) with NEAR around it."""
    if not len(arrays["total"]):
        return np.zeros(0, bool)
    co, first = arrays["co"][arrays["vert"]], np.cumsum(arrays["total"]) - arrays["total"]
    return ((np.minimum.reduceat(co, first) < box[1] + NEAR) & (np.maximum.reduceat(co, first) > box[0] - NEAR)).all(1)


def exposure_of(a, bulbs):
    """The factor for the first bake of a function: the middle of the lit walls becomes gray 0.5 (0.21 before the sRGB curve), as in the textures
    that the team baked by hand. The next bakes keep the factor, thus the power of a light works as usual."""
    walls = a[~bulbs & (a > 1e-7)]
    if not len(walls):
        return 1.0
    return 0.21 / float(np.median(walls[walls >= 0.02 * np.percentile(walls, 99)]))


def denoise_nodes(scene, image):
    """The nodes of the compositor: the image, Denoise, the output. Returns the node group to remove, or None: since Blender 5.0, the nodes are a
    group outside of the scene."""
    group = bpy.data.node_groups.new("nfsplus_denoise", "CompositorNodeTree") if hasattr(scene, "compositing_node_group") else None
    if group:
        scene.compositing_node_group = group
        group.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    else:
        scene.use_nodes = True
    tree = group or scene.node_tree
    tree.nodes.clear()
    source, node = tree.nodes.new("CompositorNodeImage"), tree.nodes.new("CompositorNodeDenoise")
    out = tree.nodes.new("NodeGroupOutput" if group else "CompositorNodeComposite")
    source.image = image
    if "HDR" in node.inputs:
        node.inputs["HDR"].default_value = True
    else:
        node.use_hdr = True
    tree.links.new(source.outputs[0], node.inputs[0])
    tree.links.new(node.outputs[0], out.inputs[0])
    return group


def denoise(a):
    """The image h x w with no noise: the Denoise node of the compositor. The denoiser of the bake also takes the empty pixels between the
    islands, and that makes dark lines on the seams."""
    if not a.max() > 0:
        return a
    h, w = a.shape
    level = float(a.max())
    image = bpy.data.images.new("nfsplus_noise", w, h, alpha=True, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    px = np.ones((h, w, 4), np.float32)
    px[..., :3] = (a / level)[..., None]
    image.pixels.foreach_set(px.ravel())
    image.update()
    scene, result, group = bpy.data.scenes.new("nfsplus_denoise"), None, None
    try:
        with tempfile.TemporaryDirectory(prefix="nfsplus_") as folder:
            r = scene.render
            r.resolution_x, r.resolution_y, r.resolution_percentage, r.use_sequencer = w, h, 100, False
            r.image_settings.file_format, r.image_settings.color_mode, r.image_settings.color_depth = "OPEN_EXR", "RGBA", "32"
            r.filepath = os.path.join(folder, "glow.exr")
            group = denoise_nodes(scene, image)
            bpy.ops.render.render(write_still=True, scene=scene.name)
            result = bpy.data.images.load(r.filepath)
            result.colorspace_settings.name = "Non-Color"
            flat = np.empty(w * h * 4, np.float32)
            result.pixels.foreach_get(flat)
    finally:
        for i in (image, result):
            if i:
                bpy.data.images.remove(i)
        bpy.data.scenes.remove(scene)
        if group:
            bpy.data.node_groups.remove(group)
    return np.maximum(flat.reshape(h, w, 4)[..., 0], 0) * level


class Bake:
    """The temporary scene of the bake of one material: its faces with their UV map, and the things around them."""

    def __init__(self, work, mat, pieces, around, lamps, size):
        from . import export
        self.export, self.work, self.size, self.mat = export, work, size, mat
        a = export.join(pieces)
        a["uv"] = [into_tile_0(a["uv"][0], a["total"])] * 4
        self.bits = np.concatenate([p["light"] for p in pieces])
        self.around_bits = np.concatenate([p["light"] for p in around]) if around else np.zeros(0, np.int32)
        self.a, self.centers, self.places = a, centers(a["co"], a["vert"], a["total"]), [m.translation.x for m, _ in lamps]
        self.around_a = export.join(around) if around else None
        self.image = bpy.data.images.new("nfsplus_glow", size, size, alpha=True, float_buffer=True)
        self.image.colorspace_settings.name = "Non-Color"
        self.materials = [self.shader("nfsplus_wall"), self.shader("nfsplus_bulb", 0 if lamps else 1), self.shader("nfsplus_mask", 1)]
        self.target = work.add("nfsplus_bucket", export.build("nfsplus_bucket", a))
        self.around = work.add("nfsplus_around", export.build("nfsplus_around", self.around_a)) if around else None
        for ob in (self.target, self.around):
            for m in self.materials if ob else ():
                ob.data.materials.append(m)
        for k, (matrix, data) in enumerate(lamps):
            work.add("nfsplus_lamp_%d" % k, data).matrix_world = matrix
        s = work.scene
        s.render.engine = "CYCLES"
        s.cycles.device, s.cycles.max_bounces, s.cycles.diffuse_bounces = "CPU", 4, 4
        s.cycles.use_adaptive_sampling = False
        s.render.use_persistent_data = True  # the next function of the same light starts faster

    def shader(self, name, glow=None):
        """A white wall, or with `glow` a bulb. A bulb lets the light go through, thus a light can be inside of it."""
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
        tree = mat.node_tree
        tree.nodes.clear()
        out = tree.nodes.new("ShaderNodeOutputMaterial")
        if glow is None:
            node = tree.nodes.new("ShaderNodeBsdfDiffuse")
            node.inputs["Color"].default_value = 0.8, 0.8, 0.8, 1
        else:
            node, path = tree.nodes.new("ShaderNodeMixShader"), tree.nodes.new("ShaderNodeLightPath")
            emission, clear = tree.nodes.new("ShaderNodeEmission"), tree.nodes.new("ShaderNodeBsdfTransparent")
            emission.inputs["Strength"].default_value = glow
            tree.links.new(path.outputs["Is Shadow Ray"], node.inputs[0])
            tree.links.new(emission.outputs[0], node.inputs[1])
            tree.links.new(clear.outputs[0], node.inputs[2])
        tree.links.new(node.outputs[0], out.inputs["Surface"])
        image = tree.nodes.new("ShaderNodeTexImage")
        image.image, tree.nodes.active = self.image, image
        return mat

    def give(self, ob, index):
        ob.data.polygons.foreach_set("material_index", index.astype(np.int32))
        ob.data.update()

    def bake(self, kind, samples, margin):
        s, layer = self.work.scene, self.work.scene.view_layers[0]
        s.cycles.samples, s.cycles.use_denoising = samples, False  # denoise() comes after
        layer.update()
        for ob in layer.objects:
            ob.select_set(ob is self.target, view_layer=layer)
        layer.objects.active = self.target
        with bpy.context.temp_override(scene=s, view_layer=layer, object=self.target, active_object=self.target, selected_objects=[self.target]):
            bpy.ops.object.bake(type=kind, margin=margin, margin_type="EXTEND", use_clear=True)
        px = np.empty(self.size * self.size * 4, np.float32)
        self.image.pixels.foreach_get(px)
        px = px.reshape(self.size, self.size, 4)[..., :3]
        return px if kind == "POSITION" else px.mean(-1)

    def overlap(self):
        """True if faces are on top of each other in the UV map. The other side of the car can use the same place: only one side counts."""
        uv, total, first = self.a["uv"][0], self.a["total"], np.cumsum(self.a["total"]) - self.a["total"]
        x = self.centers[:, 0]
        mine = x >= 0 if (x >= 0).any() else x < 0
        following = np.arange(len(uv)) + 1
        following[first + total - 1] = first
        area = np.abs(np.add.reduceat(uv[:, 0] * uv[following, 1] - uv[following, 0] * uv[:, 1], first)) / 2
        self.give(self.target, np.where(mine, 2, 0))
        self.only(mine)
        covered = (self.bake("EMIT", 1, 0) > 0.5).mean()
        self.pixels = covered * self.size ** 2
        self.faults = self.lost(mine, area)
        return area[mine].sum() > covered * 1.25 + 0.002

    def lost(self, mine, area):
        """The part of the surface that shows the light of another place: the pixel of the face belongs to a face that is not near it. It is a
        fold of the mesh on top of another face, or an island that is smaller than a pixel."""
        a, first = self.a, np.cumsum(self.a["total"]) - self.a["total"]
        co, following = a["co"][a["vert"]], np.arange(len(a["vert"])) + 1
        following[first + a["total"] - 1] = first
        surface = np.linalg.norm(np.add.reduceat(np.cross(co, co[following]), first), axis=1) / 2
        good = mine & (area > 1e-12)
        if not good.any() or not surface[mine].sum() > 0:
            return 1.0
        pixel = np.sqrt(surface / np.maximum(area, 1e-12)) / self.size  # the length of a pixel on the surface
        pixel = np.maximum(np.where(good, pixel, 0), np.median(pixel[good]))
        at = np.add.reduceat(a["uv"][0], first) / a["total"][:, None]
        x, y = np.clip((at * self.size).astype(int), 0, self.size - 1).T
        off = np.linalg.norm(self.bake("POSITION", 1, 2)[y, x] - self.centers, axis=1)
        return float(surface[mine & (off > 4 * pixel)].sum() / surface[mine].sum())

    def only(self, faces):
        """Bake only these faces: the other ones leave the image. The left and the right lamp can share one place in the UV map, and the lamp
        with no light must not write over the other one."""
        uv = np.where(np.repeat(faces, self.a["total"])[:, None], self.a["uv"][0], -5).astype(np.float32).ravel()
        for layer in self.target.data.uv_layers:
            layer.data.foreach_set("uv", uv)

    def bulbs(self, channel):
        """The pixels of the faces that glow evenly with a function."""
        on = (self.bits & channel) != 0
        if not on.any():
            return np.zeros((self.size, self.size), bool)
        self.give(self.target, np.where(on, 2, 0))
        self.only(on)
        return self.bake("EMIT", 1, max(4, self.size // 64)) > 0.5

    def glow(self, channel, samples):
        """The light of a function on the walls (h x w), from 0 with no upper end."""
        on, x = (self.bits & channel) != 0, self.centers[:, 0]
        self.give(self.target, on)
        sources = list(self.places) + x[on].tolist()
        if self.around:
            more = (self.around_bits & channel) != 0
            self.give(self.around, more)
            sources += centers(self.around_a["co"], self.around_a["vert"], self.around_a["total"])[more, 0].tolist()
        # A light near the middle of the car is for both sides.
        left, right = any(s > -0.05 for s in sources), any(s < 0.05 for s in sources)
        self.only((x >= 0) & left | (x < 0) & right)
        # A wide margin: next to empty pixels, the denoiser makes dark lines on the borders of the islands.
        return denoise(self.bake("COMBINED", samples, max(16, self.size // 32)))

    def close(self):
        for m in self.materials:
            bpy.data.materials.remove(m)
        bpy.data.images.remove(self.image)


def bake_image(mat, k, label, a, exposure):
    """The image of a function of a material, packed into the .blend file. It has the light itself: the export and the view multiply it by the
    exposure and by Strength (materials.light_level)."""
    key, size = materials.LIGHT_IMAGES[k][0], a.shape[0]
    old = getattr(mat.nfsplus, key)
    if old and not old.library and MADE in old and old.users <= 1:
        bpy.data.images.remove(old)
    image = bpy.data.images.new("%s %s" % (mat.name, label), size, size, float_buffer=True)
    image.colorspace_settings.name = "Non-Color"
    px = np.ones((size, size, 4), np.float32)
    px[..., :3] = a[..., None]
    image.pixels.foreach_set(px.ravel())
    image.update()
    image.pack()
    image[MADE] = exposure
    setattr(mat.nfsplus, key, image)


def lamp_materials(objects, group):
    """The light materials of the meshes. A mesh with none gets them: its plain materials become lights. Glass and paint stay."""
    found, among = [], light_materials(objects)
    for o in objects:
        if bpy.context.scene.nfsplus_lights.mirror:
            fill_other_side(o)
        mine = [s.material for s in o.material_slots if s.material and materials.resolve(s.material)[0] == "LIGHT"]
        if not mine:
            if not o.material_slots:
                o.data.materials.append(None)
            for s in o.material_slots:
                if s.material is None or materials.resolve(s.material)[0] in {"SWATCH", "CUSTOM", "GLOW"}:
                    s.material = light_material(s.material, group, among + found + mine)
                    mine.append(s.material)
        found += mine
    return [m for m in dict.fromkeys(found) if not m.library]


def mirrored(lamps):
    """The lights with their copies on the other side of the car. A light with a light of the modder on the other side gets no copy."""
    flip, out = mathutils.Matrix.Scale(-1, 4, (1, 0, 0)), list(lamps)
    places = [np.array(m.translation) for m, _ in lamps]
    for m, data in lamps:
        at = np.array(m.translation) * (-1, 1, 1)
        if abs(at[0]) > 0.01 and min(np.linalg.norm(at - q) for q in places) > 0.03:
            out.append((flip @ m @ flip, data))
    return out


def bake_lights(context, mats, key, even=False, new_uv=False, size=0):
    """Bakes a function into its image of each material. even: only the faces that glow evenly, no light. new_uv: with a new UV map, and then all
    other functions of the material again. size: a larger image for a lamp that is small in its UV map. [(material, it has light, what is wrong with the UV map, the number of lights)]."""
    from . import export
    from .car import GEOMETRY, is_collision
    p, out = context.scene.nfsplus_lights, []
    label, group, channel, _, _ = KEYS[key]
    number = [RED, GREEN, BLUE, ALPHA].index(channel)
    visible = [o for o in context.visible_objects if o.type in GEOMETRY and not is_collision(o)]
    clear = {m for m in bpy.data.materials if materials.resolve(m)[0] in {"GLASS", "WINDOW"}}
    for mat in mats:
        mine = [o for o in visible if any(s.material == mat for s in o.material_slots)]
        if new_uv or any(o.type == "MESH" and not o.data.uv_layers for o in mine):
            unwrap(context, mine, mat, size or int(p.size))
        boxes = [b for o in mine for b in lamps_of(o)]
        lamps = [] if even else lights_for(context, mine, key)
        for o in lamps:
            o.data.nfsplus_function = key  # the next function does not take it
        lamps = [(o.matrix_world.copy(), o.data) for o in lamps]
        lamps = mirrored(lamps) if p.mirror else lamps
        near = [o for o in visible if o in mine or not even and any((box_of(o)[0] < b[1] + NEAR).all() and (box_of(o)[1] > b[0] - NEAR).all() for b in boxes)]
        pieces, around = [], []
        with export.Workspace() as work:
            for ob, arrays in export.evaluated(work, near, {}):
                slots = [s.material for s in ob.material_slots]
                index = np.clip(arrays["material"], 0, max(len(slots) - 1, 0))
                close = np.any([near_faces(arrays, b) for b in boxes], 0)
                for k in np.unique(index):
                    one = slots[k] if slots else None
                    mask = (index == k) & (close | (one == mat))
                    if one in clear or not mask.any():
                        continue
                    bits = arrays["light"][mask] if one and materials.resolve(one)[0] in LIT else np.zeros(mask.sum(), np.int32)
                    (pieces if one == mat else around).append(export.take(arrays, mask, one or mat) | {"light": bits})
            if not pieces:
                continue
            bake = Bake(work, mat, pieces, around, lamps, size or int(p.size))
            try:
                made, wrong = {}, bake.overlap() and "OVERLAP" or ""
                small = bake.pixels < PIXELS and p.auto_uv and not new_uv
                if new_uv:
                    mat[LEFT] = bake.faults  # what no new UV map can repair: the next bake does not try it again
                again = bool((wrong or small or bake.faults > max(FAULTS, 1.5 * mat.get(LEFT, 0))) and p.auto_uv and not new_uv and uv_is_free(mat))
                larger = 0 if again or not small or size else next((s for s in (1024, 2048) if bake.pixels * (s / bake.size) ** 2 >= PIXELS), 2048)
                larger = larger if larger > bake.size else 0
                again = again or bool(larger)
                # The other functions of faces that glow evenly also need an image now: a material with an image has one section.
                for k in range(4) if not again else ():
                    if k != number and getattr(mat.nfsplus, materials.LIGHT_IMAGES[k][0]) is None and (bake.bits & 1 << k).any():
                        made[k] = bake.bulbs(1 << k) * 4.0, 1.0
                white, a = np.zeros((bake.size, bake.size), bool) if again else bake.bulbs(channel), None
                if not again and not even and (lamps or (bake.bits & channel).any() or (bake.around_bits & channel).any()):
                    a = bake.glow(channel, p.samples)
                if a is not None and a.max() > 1e-7 or white.any():
                    a = np.zeros(white.shape, np.float32) if a is None else np.maximum(a, 0)
                    old = getattr(mat.nfsplus, materials.LIGHT_IMAGES[number][0])
                    exposure = float(old[MADE]) if old and MADE in old and old.is_float and not even else exposure_of(a, white)
                    made[number] = np.where(white, 4 / exposure, a), exposure
            finally:
                bake.close()
        if again:  # a new UV map when no other texture needs the old one, else a larger image
            out += bake_lights(context, [mat], key, even, not larger, larger)
            continue
        for k, (a, exposure) in made.items():
            bake_image(mat, k, label if k == number else materials.LIGHT_IMAGES[k][1], a, exposure)
        if number in made:
            mat.nfsplus.light_ea = None
            start_brightness(mat, key)
        out.append((mat, number in made, wrong, len(lamps)))
        for k, (name, *_) in enumerate(materials.LIGHT_IMAGES) if new_uv else ():
            old = getattr(mat.nfsplus, name)
            if k not in made and old and MADE in old:  # the image is for the old UV map
                other = next((q for q, x in KEYS.items() if x[1] == group and x[2] == 1 << k), None)
                if other:
                    bake_lights(context, [mat], other)
    return out


def uv_is_free(mat):
    """No texture of the shader and no own image of the modder needs the UV map of a light material."""
    whole, images = materials.light_images(mat)
    glow = {i for i in [whole, *images] if i}
    return not whole and all(MADE in i for i in images if i) and not set(materials.images(mat)) - glow


def clear_even(objects, group, channel):
    """All faces of the meshes glow evenly, and there are lights: then the modder wants the light of the bake. True if it changed something."""
    found = [(o.data, bits_of(o.data)) for o in {o.data: o for o in objects}.values()]
    if any(b is None or not (b & channel).all() for _, b in found):
        return False
    for me, bits in found:
        me.attributes[LAYER].data.foreach_set("value", removed(bits, group, channel).astype(np.int32))
        me.update()
    return True


class NFSPLUS_OT_bake_lights(bpy.types.Operator):
    """Bake the lights in the selected mesh into the glow of the function. The result is on the mesh immediately. Change the lights and bake again until it looks good"""

    bl_idname = "nfsplus.bake_lights"
    bl_label = "Bake"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and bool(targets(context))

    def execute(self, context):
        p, clock = context.scene.nfsplus_lights, time.time()
        label, group, channel, _, _ = KEYS[p.function]
        if "cycles" not in context.preferences.addons:
            self.report({"ERROR"}, "Turn on the add-on Cycles")
            return {"CANCELLED"}
        with ObjectMode():
            objects = targets(context)
            faces = any((bits_of(o.data) & channel).any() for o in context.visible_objects if o.type == "MESH" and bits_of(o.data) is not None)
            if not faces and not lights_for(context, objects, p.function):
                self.report({"ERROR"}, "%s: there is no light for it. Press Add light and move the light into the lamp" % label)
                return {"CANCELLED"}
            mats = lamp_materials(objects, group)
            if not mats:
                self.report({"ERROR"}, "The mesh has only glass or paint. Select the inside of the lamp")
                return {"CANCELLED"}
            remember(context, objects)
            if lights_for(context, objects, p.function) and clear_even(objects, group, channel):
                self.report({"INFO"}, "The mesh glowed evenly before. Now it gets the light of the bake")
            done = bake_lights(context, mats, p.function)
        touch()
        if p.show == "OFF":
            p.show = "ONE"
        if not any(lit for _, lit, _, _ in done):
            self.report({"WARNING"}, "%s: no light comes to the mesh. Look if a light is inside of another part" % label)
            return {"CANCELLED"}
        names = [m.name for m, lit, wrong, _ in done if lit and wrong]
        if names:
            self.report({"WARNING"}, "The UV map of %s has faces on top of each other. If the glow looks wrong, press New UV map in Settings" % ", ".join(names))
        n = len(lights_for(context, objects, p.function))
        self.report({"INFO"}, "%s: %s, %.1f s" % (label, "%d light%s" % (n, "" if n == 1 else "s") if n else "no lights, only the faces that glow evenly", time.time() - clock))
        return {"FINISHED"}


class NFSPLUS_OT_light_uv(bpy.types.Operator):
    """Unwrap the lamp again, thus no face is on top of another one, and bake its functions again. The other textures of the material then move"""

    bl_idname = "nfsplus.light_uv"
    bl_label = "New UV map"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and lamp_material(targets(context)) is not None

    def execute(self, context):
        p = context.scene.nfsplus_lights
        with ObjectMode():
            if lights_for(context, targets(context), p.function):
                clear_even(targets(context), *KEYS[p.function][1:3])
            bake_lights(context, [m for m in light_materials(targets(context)) if not m.library], p.function, new_uv=True)
        touch()
        return {"FINISHED"}


class NFSPLUS_OT_even_light(bpy.types.Operator):
    """Make the selected faces glow evenly in full brightness, for example a bulb or an LED strip, on both sides of the car (Settings > Both sides). In Object Mode: all faces of the selected objects. This needs no lights"""

    bl_idname = "nfsplus.even_light"
    bl_label = "Glow evenly"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and bool(context.selected_objects or context.mode == "EDIT_MESH")

    def execute(self, context):
        p = context.scene.nfsplus_lights
        label, group, channel, _, _ = KEYS[p.function]
        n, mats = apply(context, lambda bits: given(bits, group, channel), True, group=group)
        if not n:
            self.report({"WARNING"}, "Select faces" if context.mode == "EDIT_MESH" else "Select a mesh object")
            return {"CANCELLED"}
        baked = [m for m in mats if materials.has_light_images(m) and not m.nfsplus.light_ea]
        for m in mats:
            start_brightness(m, p.function)
        if baked:  # the image of the function needs these faces
            with ObjectMode():
                objects = [o for o in context.visible_objects if o.type == "MESH" and any(s.material in baked for s in o.material_slots)]
                lit = any(getattr(m.nfsplus, materials.LIGHT_IMAGES[[RED, GREEN, BLUE, ALPHA].index(channel)][0]) for m in baked)
                bake_lights(context, baked, p.function, even=not (lit and lights_for(context, objects, p.function)))
        if p.show == "OFF":
            p.show = "ONE"
        touch()
        self.report({"INFO"}, "%s: %d faces glow evenly" % (label, n))
        return {"FINISHED"}


class NFSPLUS_OT_remove_light(bpy.types.Operator):
    """Remove the function from the selected mesh: its baked image and its faces that glow evenly. The lights of Blender stay"""

    bl_idname = "nfsplus.remove_light"
    bl_label = "Remove"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and bool(targets(context))

    def execute(self, context):
        p = context.scene.nfsplus_lights
        label, group, channel, _, _ = KEYS[p.function]
        with ObjectMode():
            objects, n = targets(context), 0
            image = materials.LIGHT_IMAGES[[RED, GREEN, BLUE, ALPHA].index(channel)][0]
            for o in objects:
                bits = bits_of(o.data)
                if bits is not None:
                    new = removed(bits, group, channel)
                    n += int((new != bits).sum())
                    o.data.attributes[LAYER].data.foreach_set("value", new.astype(np.int32))
                    o.data.update()
                for s in o.material_slots:
                    if s.material and getattr(s.material.nfsplus, image):
                        setattr(s.material.nfsplus, image, None)
                        n += 1
        touch()
        self.report({"INFO"}, "%s: removed" % label if n else "The mesh has no " + label.lower())
        return {"FINISHED"} if n else {"CANCELLED"}


# ---- the glow in the 3D view --------------------------------------------------------------------------------------------------------------
_handle = _shader = None
_shapes = {}  # the name of an object -> [(slot, functions, light group, batch)]
_edited = {}  # the name of an object in Edit Mode -> its new shapes, from read_edited
_changed = set()  # the names of the objects in Edit Mode that read_edited must read
_glows = {}  # (the name of a material, functions) -> its texture on the graphics card
VERTEX = "void main() { uv_ = uv; gl_Position = matrix * vec4(pos, 1.0); gl_Position.z -= 0.00005 * gl_Position.w; }"
FRAGMENT = """void main() {
    vec4 on = texture(glow, uv_);
    // The values have the sRGB curve, and Blender adds it again to the result. Without this line, the view is much brighter than the file.
    on = mix(on / 12.92, pow((max(on, vec4(0.0)) + 0.055) / 1.055, vec4(2.4)), step(vec4(0.04045), on));
    on = max(on - vec4(red.a, green.a, blue.a, alpha.a), vec4(0.0));  // the dark values that the game does not show
    vec3 c = on.r * red.rgb + on.g * green.rgb + on.b * blue.rgb + on.a * alpha.rgb;
    float most = max(c.r, max(c.g, c.b));
    float a = 1.0 - exp(-%.1f * most);  // the exposure of the game by day. The color stays
    color = vec4(c * (a / max(most, 1e-6)), 0.7 + 0.3 * a);  // the surface behind the glow gets darker, as at night
}""" % GLOW


def redraw_views():
    for w in bpy.context.window_manager.windows if bpy.context.window_manager else ():
        for a in w.screen.areas:
            if a.type == "VIEW_3D":
                a.tag_redraw()


def read_edited():
    """The shapes of the meshes in Edit Mode. It is a timer and not a part of draw: a read of the edit data while Blender draws makes Blender
    crash. It also waits for a tool that works with the mesh."""
    if any(len(getattr(w, "modal_operators", ())) for w in bpy.context.window_manager.windows):
        return 0.3
    names = list(_changed)
    _changed.clear()
    for name in names:
        ob = bpy.data.objects.get(name)
        if ob and ob.type == "MESH" and ob.mode == "EDIT":
            ob.update_from_editmode()
            try:
                _edited[name] = shapes_of(ob, ob.to_mesh())  # a copy: the mesh itself gives no UV map in Edit Mode
            finally:
                ob.to_mesh_clear()
    redraw_views()


def read_later(name):
    _changed.add(name)
    if not bpy.app.timers.is_registered(read_edited):
        bpy.app.timers.register(read_edited, first_interval=0.1)


def touch():
    _shapes.clear()
    _edited.clear()
    _glows.clear()
    redraw_views()


@persistent
def geometry_changed(scene, graph):
    if _shapes:
        for u in graph.updates:
            if u.is_updated_geometry and isinstance(u.id, bpy.types.Object) and u.id.name in _shapes:
                if u.id.mode == "EDIT":
                    read_later(u.id.name)  # the old glow stays until then
                else:
                    _shapes.pop(u.id.name)


def shader():
    global _shader
    if _shader is None:
        import gpu
        info, between = gpu.types.GPUShaderCreateInfo(), gpu.types.GPUStageInterfaceInfo("nfsplus_glow")
        between.smooth("VEC2", "uv_")
        info.push_constant("MAT4", "matrix")
        for name in ("red", "green", "blue", "alpha"):
            info.push_constant("VEC4", name)
        info.sampler(0, "FLOAT_2D", "glow")
        info.vertex_in(0, "VEC3", "pos")
        info.vertex_in(1, "VEC2", "uv")
        info.vertex_out(between)
        info.fragment_out(0, "VEC4", "color")
        info.vertex_source(VERTEX)
        info.fragment_source(FRAGMENT)
        _shader = gpu.shader.create_from_info(info)
    return _shader


def shapes_of(ob, me):
    """[(slot, functions, light group, points, uvs)] of the faces of a mesh that can glow, in the frame of the object."""
    lit = {k: s.material for k, s in enumerate(ob.material_slots) if s.material and materials.resolve(s.material)[0] in LIT}
    whole = {k for k, mat in lit.items() if materials.has_light_images(mat)}
    if not lit or not whole and LAYER not in me.attributes:
        return []
    world = np.array(ob.matrix_world)
    me.calc_loop_triangles()
    n = len(me.loop_triangles)
    verts, loops, face = np.empty(n * 3, np.int32), np.empty(n * 3, np.int32), np.empty(n, np.int32)
    for name, a in (("vertices", verts), ("loops", loops), ("polygon_index", face)):
        me.loop_triangles.foreach_get(name, a)
    slots, co = np.empty(len(me.polygons), np.int32), np.empty(len(me.vertices) * 3, np.float32)
    me.polygons.foreach_get("material_index", slots)
    me.vertices.foreach_get("co", co)
    bits = bits_of(me)
    slots = np.clip(slots, 0, len(ob.material_slots) - 1)[face]
    bits = bits[face] if bits is not None else np.zeros(n, np.int32)
    points, uv = co.reshape(-1, 3)[verts].reshape(-1, 3, 3), np.zeros((n, 3, 2), np.float32)
    for k, mat in lit.items():
        layer = me.uv_layers.get(light_layer(ob, mat) or "")
        if layer:
            a = np.empty(len(me.loops) * 2, np.float32)
            layer.data.foreach_get("uv", a)
            uv = np.where((slots == k)[:, None, None], a.reshape(-1, 2)[loops].reshape(-1, 3, 2), uv)
    if ob.mode == "EDIT":
        hidden = np.empty(len(me.polygons), bool)
        me.polygons.foreach_get("hide", hidden)
        slots = np.where(hidden[face], -1, slots)
    if not len(slots):
        return []
    group = groups(bits, points.mean(1) @ world[1, :3] + world[1, 3])
    out = []
    for k in set(slots.tolist()) & set(lit):
        shown = np.where(k in whole, 0, bits & FUNCTIONS)
        for b in np.unique(shown[slots == k]):
            for g in (HEAD, TAIL):
                mine = (slots == k) & (shown == b) & (group == g)
                if mine.any() and (b or k in whole):
                    out.append((k, int(b), g, points[mine].reshape(-1, 3), uv[mine].reshape(-1, 2)))
    return out


def channels(mat, functions):
    """The four channels as an array h x w x 4, for the view."""
    whole, images = materials.light_images(mat)
    if functions or not (whole or any(images)):
        return np.array([[[float(bool(functions & 1 << k)) for k in range(4)]]], np.float32)
    used = [i if i and not textures.is_broken(i) and i.size[0] else None for i in ([whole] if whole else images)]
    pixels = [None if i is None else np.empty(i.size[0] * i.size[1] * 4, np.float32) for i in used]
    for i, a in zip(used, pixels):
        if i:
            i.pixels.foreach_get(a)
    n = max([512] + [i.size[0] for i in used if i])
    n = 2048 if n > 1024 else 1024 if n > 512 else 512
    pixels = [np.zeros((n, n, 4), np.float32) if a is None else textures.fit(a.reshape(i.size[1], i.size[0], 4), n, n) for i, a in zip(used, pixels)]
    if whole:
        return pixels[0].astype(np.float32)
    return np.stack([a[..., 0] if i is None else materials.light_level(mat, k, i, a[..., :3].mean(-1)) for k, (i, a) in enumerate(zip(used, pixels))], -1).astype(np.float32)


def glow_of(mat, functions):
    import gpu
    key = mat.name, functions
    if key not in _glows:
        a = np.ascontiguousarray(channels(mat, functions))
        _glows[key] = gpu.types.GPUTexture((a.shape[1], a.shape[0]), format="RGBA16F", data=gpu.types.Buffer("FLOAT", a.size, a.ravel()))
    return _glows[key]


def colors_of(mat, group, show, player=None, level=1):
    """The color of each channel in the view with the brightness, and the value that the game subtracts. A function that is off is black.
    player: the color options (colors.player_colors). level: the glow of the selected choices (glow.picked_glows)."""
    from .colors import value_of
    out = [(0, 0, 0, 0)] * 4
    glass = materials.resolve(mat)[0] == "GLASS"
    low = textures.LIMIT if mat.nfsplus.light_ea and not glass else 0  # the export lifts all images but not a ready _EA texture
    bright = mat.nfsplus.light_brightness * level * (GLASS_GAIN if glass else 1)
    for key, (_, one, channel, name, _) in KEYS.items():
        if one == group and key in show:
            k = [RED, GREEN, BLUE, ALPHA].index(channel)
            option = (player or {}).get((mat, name))
            out[k] = (*(float(c) * bright * GAINS[key] for c in (value_of(option) if option else getattr(mat.nfsplus, name))), low)
    return out


def draw():
    context = bpy.context
    p = context.scene.nfsplus_lights
    show = {"OFF": (), "ONE": (p.function,), "ALL": tuple(KEYS)}[p.show]
    if not show or not context.space_data.overlay.show_overlays:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    from . import colors, glow
    player, dim = colors.player_colors(context.scene.nfsplus_options), glow.picked_glows(context.scene.nfsplus_options)
    program, graph = shader(), context.evaluated_depsgraph_get()
    view = context.region_data.perspective_matrix
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.blend_set("ALPHA_PREMULT")
    for ob in context.visible_objects:
        if ob.type != "MESH":
            continue
        if ob.mode == "EDIT":
            found = _edited.pop(ob.name, None)
            if found is None and ob.name not in _shapes:
                read_later(ob.name)
        else:
            found = shapes_of(ob, ob.evaluated_get(graph).data) if ob.name not in _shapes else None
        if found is not None:
            _shapes[ob.name] = [(k, b, g, batch_for_shader(program, "TRIS", {"pos": points, "uv": uv})) for k, b, g, points, uv in found]
        for k, functions, group, batch in _shapes.get(ob.name, ()):
            mat = ob.material_slots[k].material if k < len(ob.material_slots) else None
            four = colors_of(mat, group, show, player, dim.get(mat, (1,))[0]) if mat else []
            if any(max(c[:3]) > 0 for c in four):
                program.bind()
                program.uniform_float("matrix", view @ ob.matrix_world)
                for name, c in zip(("red", "green", "blue", "alpha"), four):
                    program.uniform_float(name, c)
                program.uniform_sampler("glow", glow_of(mat, functions))
                batch.draw(program)
    gpu.state.blend_set("NONE")
    gpu.state.depth_test_set("NONE")


def redraw(self, context):
    touch()


class NFSPLUS_PG_lights(bpy.types.PropertyGroup):
    function: bpy.props.EnumProperty(name="Function", items=ITEMS, default="headlight", update=redraw, description="The light of the car that you make now. Each function has its own glow")
    show: bpy.props.EnumProperty(name="Show", items=[("OFF", "Off", "No glow in the 3D view"), ("ONE", "One", "The glow of the selected function"), ("ALL", "All", "The glow of all functions")],
                                 default="ONE", update=redraw, description="The glow in the 3D view. It does not change the mod")
    size: bpy.props.EnumProperty(name="Image size", items=[(str(n), str(n), "") for n in (256, 512, 1024, 2048)], default="512",
                                 description="The size of the baked image. 512 is enough for a headlight, 1024 for a wide taillight")
    samples: bpy.props.IntProperty(name="Samples", default=64, min=1, soft_max=1024, max=4096, description="More samples give less noise and need more time")
    mirror: bpy.props.BoolProperty(name="Both sides", default=True, description="A light also counts for the lamp on the other side of the car, thus you place it one time. Glow evenly also takes the same faces on the other side")
    auto_uv: bpy.props.BoolProperty(name="Automatic UV and size", default=True,
                                    description="For a lamp that is very small in its UV map, or that has faces on top of each other. It gets a new UV map when no other texture needs the old one, else a larger image")
    targets: bpy.props.StringProperty(options={"HIDDEN"})  # JSON: the names of the meshes of the last bake


class NFSPLUS_PT_lights(bpy.types.Panel):
    bl_label = "Lights"
    bl_idname = "NFSPLUS_PT_lights"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "NFS+"
    bl_order = 4
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout, p, objects = self.layout, context.scene.nfsplus_lights, targets(context)
        _, _, channel, color, _ = KEYS[p.function]
        k = [RED, GREEN, BLUE, ALPHA].index(channel)
        key = materials.LIGHT_IMAGES[k][0]
        layout.prop(p, "function", text="")
        layout.operator(NFSPLUS_OT_add_light.bl_idname, icon="LIGHT_POINT")
        ob = context.object
        if ob and ob.type == "LIGHT" and ob.select_get():
            col = layout.column()
            col.use_property_split, col.use_property_decorate = True, False
            col.prop(ob.data, "energy")
            col.prop(ob.data, "nfsplus_function", text="For")
        col = layout.column(align=True)
        if objects:
            col.label(text=objects[0].name + (" and %d more" % (len(objects) - 1) if len(objects) > 1 else ""), icon="MESH_DATA")
        else:
            col.label(text="Select the inside of the lamp", icon="INFO")
        row = col.row(align=True)
        row.scale_y = 1.4
        row.operator(NFSPLUS_OT_bake_lights.bl_idname, icon="RENDER_STILL")
        mat = lamp_material(objects)
        if mat:
            col = layout.column()
            col.use_property_split, col.use_property_decorate = True, False
            if getattr(mat.nfsplus, key) and not mat.nfsplus.light_ea:
                col.prop(mat.nfsplus, "light_strength_" + "rgba"[k])
            from . import colors, glow
            player = colors.owner(context, mat, color)
            if player:
                colors.draw_owned(col, player, "Color")
            else:
                col.prop(mat.nfsplus, color, text="Color")
            col.prop(mat.nfsplus, "light_brightness", text="Brightness")
            dim = glow.picked_glows(context.scene.nfsplus_options).get(mat)
            if dim:
                glow.draw_owned(col, dim)
        col = layout.column()
        col.use_property_split, col.use_property_decorate = True, False
        col.row().prop(p, "show", expand=True)
        row = layout.row(align=True)
        row.operator(NFSPLUS_OT_even_light.bl_idname)
        row.operator(NFSPLUS_OT_remove_light.bl_idname, icon="X")
        header, body = layout.panel("NFSPLUS_light_bake", default_closed=True)
        header.label(text="Settings")
        if body:
            body.use_property_split, body.use_property_decorate = True, False
            col = body.column()
            for name in ("size", "samples", "mirror", "auto_uv"):
                col.prop(p, name)
            col.operator(NFSPLUS_OT_light_uv.bl_idname)
            if mat:
                col.prop(mat.nfsplus, key, text="Your image")
                col.prop(mat.nfsplus, "light_ea")
        car = proxies.BY_ID.get(context.scene.nfsplus.proxy)
        if car and proxies.missing(car, [materials.LIGHT_BASE]):
            layout.label(text="The proxy has older lights: test them in the game", icon="INFO")


CLASSES = (NFSPLUS_PG_lights, NFSPLUS_OT_add_light, NFSPLUS_OT_bake_lights, NFSPLUS_OT_light_uv, NFSPLUS_OT_even_light, NFSPLUS_OT_remove_light, NFSPLUS_PT_lights)


def register():
    global _handle
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Light.nfsplus_function = bpy.props.EnumProperty(
        name="Function", items=[("any", "Any", "The first bake with this light sets the function", 100)] + ITEMS, default="any", description="The bake of this function takes the light")
    bpy.types.Scene.nfsplus_lights = bpy.props.PointerProperty(type=NFSPLUS_PG_lights)
    if not bpy.app.background:
        _handle = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_VIEW")
        bpy.app.handlers.depsgraph_update_post.append(geometry_changed)


def unregister():
    global _handle, _shader
    if _handle:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, "WINDOW")
        bpy.app.handlers.depsgraph_update_post.remove(geometry_changed)
    _handle = _shader = None
    if bpy.app.timers.is_registered(read_edited):
        bpy.app.timers.unregister(read_edited)
    _shapes.clear()
    _edited.clear()
    _changed.clear()
    _glows.clear()
    del bpy.types.Scene.nfsplus_lights, bpy.types.Light.nfsplus_function
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
