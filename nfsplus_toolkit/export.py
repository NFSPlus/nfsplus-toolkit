# The export: the objects under the empty of the car become one FBX, the textures, manifest.json and a report in a zip. It works on copies and does not change the scene.
#
# The meshes go through numpy: the evaluated mesh of each object (its modifiers) becomes arrays in the frame of the scene,
# and the arrays of all objects with one material become one section.
import json
import os
import re
import shutil
import tempfile
import textwrap
import time
import zipfile
from contextlib import contextmanager, nullcontext

import bpy
import numpy as np
from bpy_extras.io_utils import axis_conversion
from mathutils import Matrix

from . import cardata, collision, colors, dds, exhaust, glow, interior, kits, lights, livery, materials, needles, options, parts, preview, proxies, reduction, road, swatches, textures
from .car import GEOMETRY, Panel, below, focus, is_backfire, is_collision, is_kit, is_light, is_mount, is_needle, make_id, root_of

UV_NAMES = ("UVChannel0", "UVChannel1", "UVChannel2", "UVChannel3")
BESIDE = np.array((1.4, 3.0, 2.0))  # m from the origin: an object that starts there is not at its place in the car
THUMBNAIL = (512, 368)  # the size of the thumbnails of the overlay
LAMP = re.compile(r"(?i)M_L(ight)?(Bucket|Glass)|M_Light_")  # the light materials of the game
WRAP = "MaskUv"  # the place in the decal space of the wrap. The packer makes it for a full car, but not for a part


class Stop(Exception):
    """An error that the modder can repair."""


def place_of(ob, props):
    """The world matrix of a mesh object in the mod."""
    if not props.ignore_location:
        return ob.matrix_world
    basis = ob.matrix_basis.copy()
    basis.translation = 0, 0, 0
    return ob.matrix_world @ ob.matrix_basis.inverted_safe() @ basis


# ---- the checks -------------------------------------------------------------------------------------------------------

def check(context, folder=""):
    """The list of (level, text, object). ERROR stops the export. folder: the place of the zip in place of the one of the panel."""
    with options.suspended(context):
        return check_scene(context, folder)


def check_scene(context, folder):
    p, out, kit = context.scene.nfsplus, [], is_kit(context)
    add = lambda level, text, ob=None: out.append((level, text, ob))
    needed = [(p.mod_name, "The mod has no name"), (p.author, "The mod has no author")]
    for value, text in needed if kit else needed + [(p.make, "The mod has no make"), (p.model, "The mod has no model")]:
        if not value.strip():
            add("ERROR", text)
    if kit:
        pass
    elif not p.thumbnail:
        add("WARNING", "The mod has no thumbnail")
    elif not os.path.isfile(bpy.path.abspath(p.thumbnail)):
        add("ERROR", "The thumbnail file does not exist")
    if folder:
        pass
    elif p.output.startswith("//") and not bpy.data.filepath:
        add("ERROR", "Save the .blend file, or select a folder for the zip")
    elif not os.path.isdir(bpy.path.abspath(p.output)):
        add("ERROR", "The folder for the zip does not exist")
    if p.texture_format == "DDS" and not dds.available():
        add("WARNING", "This system cannot write DDS files. The zip gets PNG files")
    proxy = proxies.BY_ID.get(p.proxy)
    if kit:
        kits.check(context, add, lambda meshes, add: check_meshes(context, proxy, meshes, add))
        meshes = [ob for part in kits.parts_of(context) for ob in kits.meshes_of(part)]
        options.check(context, add)
        colors.check(context, meshes, add)
        glow.check(context, meshes, add)
        lights.check(context, meshes, add)
        return list({(level, text): (level, text, ob) for level, text, ob in reversed(out)}.values())[::-1]  # parts can share a material
    if not proxy:
        add("ERROR", "Select a proxy")
    root = root_of(context)
    if root is None:
        add("ERROR", "The scene has no car. Select your objects and press Add selected to the car")
        return out
    inside = below(root)
    meshes = [o for o in inside if o.type in GEOMETRY and not is_collision(o)]
    if not meshes:
        add("ERROR", "The car has no objects")
    used, boxes = check_meshes(context, proxy, meshes, add)
    beside = [b for b in boxes if (np.maximum(b[1], -b[2]) > BESIDE).any()]
    if beside and len(beside) < len(boxes) / 2:  # else the full car has the wrong size or place
        add("WARNING", "%d objects are not at their place in the car, for example %s. If you moved the parts apart, "
                       "turn on Ignore locations" % (len(beside), beside[0][0].name), beside[0][0])
        boxes = [b for b in boxes if not any(b is x for x in beside)]
    if boxes:
        size = np.max([b[2] for b in boxes], 0) - np.min([b[1] for b in boxes], 0)
        if size[0] > size[1] * 1.2:
            add("WARNING", "The car lies along X. Its front must look to -Y")
        elif proxy and not 0.5 < size[1] / proxy["size"][2] < 2.0:
            add("WARNING", "The car is %.2f m long, and the proxy %.2f m. Check the scale" % (size[1], proxy["size"][2]))
    for ob in inside:
        if is_mount(ob) and not ob.nfsplus_light.extra and ob.visible_get() and ob.name.upper().split(".")[0][-2:] in {"_L", "_R"} and abs(ob.matrix_world.translation.x) < 0.001:
            add("WARNING", "%s is one of a pair, but it is at X 0" % ob.name, ob)
    for ob in context.scene.objects:
        if (is_mount(ob) or is_collision(ob)) and ob not in inside:
            add("WARNING", "%s is not under the car, thus it does not go into the mod" % ob.name, ob)
    parts.check(context, inside, meshes, add)
    options.check(context, add)
    colors.check(context, meshes, add)
    glow.check(context, meshes, add)
    cardata.check(context, add)
    collision.check(context, add)
    road.check(context, inside, used, add)
    exhaust.check(context, add)
    needles.check(context, inside, add)
    interior.check(context, inside, add)
    lights.check(context, meshes, add)
    livery.check(context, meshes, add)
    return out


def check_meshes(context, proxy, meshes, add):
    """The checks of the materials of some objects. Returns {material: an object with it} and [(object, the low and the high corner of its box)]."""
    p, used, boxes, car = context.scene.nfsplus, {}, [], "stock car" if is_kit(context) else "proxy"
    have = {n.lower() for n in proxies.materials_of(proxy)} if proxy else set()
    swaps = {}
    for s in [s for o in context.scene.nfsplus_options.options for c in o.choices for s in c.swaps if s.source and s.target]:
        swaps.setdefault(s.source, []).append(s.target)
    for ob in meshes:
        slots = [s.material for s in ob.material_slots]
        if not any(slots):
            add("ERROR", "%s has no material" % ob.name, ob)
        elif ob.type == "MESH":
            counts = np.zeros(len(ob.data.polygons), np.int32)
            ob.data.polygons.foreach_get("material_index", counts)
            empty = [i for i in np.unique(np.minimum(counts, len(slots) - 1)) if slots[i] is None]
            if empty:
                add("ERROR", "%s has faces with an empty material slot" % ob.name, ob)
        for m in slots:
            if m:
                used.setdefault(m, ob)
                for x in swaps.get(m, ()):
                    used.setdefault(x, ob)
        if not ob.visible_get():  # Blender does not update its place
            continue
        m = np.array(place_of(ob, p))
        corners = np.array([v[:] for v in ob.bound_box]) @ m[:3, :3].T + m[:3, 3]
        boxes.append((ob, corners.min(0), corners.max(0)))
    broken = []
    for mat, ob in used.items():
        base = materials.base_of(mat)
        if not base:
            add("ERROR", "The material %s has the type Game material and no name" % mat.name, ob)
        kind = materials.resolve(mat)[0]
        # For a glass and a light, the addon takes another one of the car.
        if base and proxy and (kind not in materials.LIT and proxies.missing(proxy, [base]) or kind == "GAME" and base.lower() not in have and not LAMP.match(base)):
            add("WARNING", "The %s does not have %s (the material %s)" % (car, base, mat.name), ob)
        if kind in {"CUSTOM", "GLOW", "GLASS", "LIGHT"}:
            broken += [(i.name, mat.name, ob) for i in materials.images(mat) if textures.is_broken(i)]
        elif kind == "PLATE" and (ob.type != "MESH" or not all(n in ob.data.uv_layers for n in UV_NAMES)):
            add("WARNING", "%s is a license plate with no UV maps of the game. Use Add license plate" % ob.name, ob)
    old = next(((m, ob) for m, ob in used.items() if materials.resolve(m)[0] == "LIGHT"), None)
    if old and proxy and proxies.missing(proxy, [materials.LIGHT_BASE]):
        add("WARNING", "The %s has only older lights. Test the colors and the functions of %s in the game" % (car, old[0].name), old[1])
    if broken:
        add("WARNING", "%s, for example %s of %s. The export takes the color of the shader" % (("1 image file does not exist" if len(broken) == 1 else "%d image files do not exist" % len(broken),) + broken[0][:2]), broken[0][2])
    return used, boxes


# ---- the meshes as arrays ----------------------------------------------------------------------------------------------

def _get(collection, name, shape, dtype):
    out = np.empty(int(np.prod(shape)), dtype)
    collection.foreach_get(name, out)
    return out.reshape(shape)


def box_uv(co, normals, total):
    """A UV map from the largest axis of the mean normal of each face, 1 m = 1."""
    mean = np.add.reduceat(normals, np.cumsum(total) - total) if len(total) else normals
    axis = np.repeat(np.abs(mean).argmax(1), total)
    u = np.where(axis == 0, co[:, 1], co[:, 0])
    v = np.where(axis == 2, co[:, 1], co[:, 2])
    return np.stack([u, v], 1)


def uv_sets(me, notes, names=()):
    """The four UV sets of a mesh by the rules of the packer (an array or None), and the maps with one of the names (a dict)."""
    layers = {l.name.lower(): l for l in me.uv_layers}
    data = lambda l: None if l is None else _get(l.data, "uv", (len(me.loops), 2), np.float32)
    out = [data(layers.pop(n.lower(), None)) for n in UV_NAMES]
    layers.pop("maskuv", None)
    layers.pop(materials.HEAT_UV.lower(), None)
    named = {n: data(me.uv_layers[n]) for n in names if n in me.uv_layers}
    if out[0] is None or not out[0].any():  # the set that the modder sees, else the first one with values
        others = [(l.name, data(l)) for l in sorted(layers.values(), key=lambda l: not l.active_render)]
        name, found = next((o for o in others if o[1].any()), (None, None))
        if found is not None:
            if len(others) > 1 and not named:
                notes.append("more than one UV map, the export uses %s as UVChannel0" % name)
            out[0] = found
    return out, {n: a for n, a in named.items() if a.any()}


def vertex_colors(me):
    """VColor1 of each corner (sRGB values), or None."""
    layer = next((a for a in me.color_attributes if a.name.lower() == "vcolor1"), None)
    if layer is None:
        return None
    data = _get(layer.data, "color_srgb", (len(layer.data), 4), np.float32)
    return data[_get(me.loops, "vertex_index", len(me.loops), np.int32)] if layer.domain == "POINT" else data


def read(ob, me, matrix, notes, names=(), kit=False):
    """The arrays of an evaluated mesh in the frame of the scene. names: the UV maps that the materials ask for. kit: also MaskUv, for a part mod."""
    n_loops, n_polys = len(me.loops), len(me.polygons)
    m = np.array(matrix)
    vert = _get(me.loops, "vertex_index", n_loops, np.int32)
    start, total = _get(me.polygons, "loop_start", n_polys, np.int32), _get(me.polygons, "loop_total", n_polys, np.int32)
    co = _get(me.vertices, "co", (len(me.vertices), 3), np.float32) @ m[:3, :3].T + m[:3, 3]
    normal = _get(me.corner_normals, "vector", (n_loops, 3), np.float32) @ np.linalg.inv(m[:3, :3])
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-12)
    (uvs, named), color = uv_sets(me, notes, names), vertex_colors(me)
    wrap = next((l for l in me.uv_layers if l.name.lower() == WRAP.lower()), None) if kit else None
    wrap = None if wrap is None else _get(wrap.data, "uv", (n_loops, 2), np.float32)
    if uvs[0] is None or not uvs[0].any():
        uvs[0] = box_uv(co[vert], normal, total)
        notes.append("no UV map: a box projection")
    if color is None:
        color = np.ones((n_loops, 4), np.float32)
        others = [a.name for a in me.color_attributes]
        if others:
            notes.append("no VColor1: the colors of %s do not count" % ", ".join(others))
    order = np.arange(n_loops)
    if np.linalg.det(m[:3, :3]) < 0:  # a mirrored object: turn each face around, the first corner stays
        poly = np.repeat(np.arange(n_polys), total)
        local = order - start[poly]
        order = start[poly] + (total[poly] - local) % total[poly]
    return {"co": co, "part": np.zeros(len(co), np.int32), "vert": vert[order], "normal": normal[order], "uv": [u[order] if u is not None and (u.any() or u is uvs[0]) else None for u in uvs],
            "named": {n: u[order] for n, u in named.items()}, "color": color[order], "total": total, "material": _get(me.polygons, "material_index", n_polys, np.int32),
            "light": lights.bits_of(me) if lights.bits_of(me) is not None else np.zeros(n_polys, np.int32), "wrap": None if wrap is None else wrap[order]}


def out_of_tile_0(uv, total):
    """UV 0 of a glass with each face moved up or down by whole units, so that its lowest point is in tile 1. The color of tile 0 has no
    effect in the headlight group. The textures repeat, thus they look the same."""
    if not len(uv):
        return uv
    low = np.minimum.reduceat(uv[:, 1], np.cumsum(total) - total)
    out = uv.copy()
    # A point at a whole number is on the border of two tiles: it goes to 2, not to 1.
    out[:, 1] += np.repeat(1 - np.floor(low - 1e-4), total)
    return out


def take(a, mask, mat):
    """The polygons of the mask with only their vertices, and with the UVs and the colors that the material needs."""
    loops = np.repeat(mask, a["total"])
    used, vert = np.unique(a["vert"][loops], return_inverse=True)
    kind, value = materials.resolve(mat)
    uvs, color, n = [None if u is None else u[loops] for u in a["uv"]], a["color"][loops], int(loops.sum())
    named = a["named"].get(materials.uv_name(mat)) if kind in {"CUSTOM", "GLOW", "GLASS", "LIGHT"} else None
    if named is not None:
        uvs[0] = named[loops]
    if kind in {"PAINT", "TRIM"} and uvs[1] is None:  # the flakes and the pattern have one scale on all cars
        uvs[1] = box_uv(a["co"][a["vert"][loops]], a["normal"][loops], a["total"][mask]) * swatches.TRIM_SCALE
    if kind == "TRIM":
        uvs[1] = uvs[1] / mat.nfsplus.pattern_size
    # The packer copies UV 0 into UV 1 and UV 3 only when UV 1, 2 and 3 are all empty. A section can have more than one object.
    if uvs[1] is None:
        uvs[1] = uvs[0]
    # UV 3 is the place in the damage mask of the car. Only paint, trims and windows use it. All other materials of the game
    # have 0, 0 there: a point of the mask with no scratches (meshes.md 15.55).
    if uvs[3] is None and materials.has_damage(mat):
        uvs[3] = uvs[0]
    for k in (2, 3):
        if uvs[k] is None or kind == "SWATCH":
            uvs[k] = np.zeros((n, 2), np.float32)
    if kind == "SWATCH":
        swatch, heat = swatches.BY_ID[value], a["named"].get(materials.HEAT_UV)
        uvs[1] = np.empty((n, 2), np.float32)
        uvs[1][:] = swatch.uv
        if swatch.heat:
            corner = vert.reshape(-1)
            t = np.clip(heat[loops][:, 0], 0, 1) if heat is not None else materials.heat_uvs(a["co"][used])[corner]
            uvs[1][:, 0], uvs[1][:, 1] = swatch.heat_uv(t)
    if kind in {"SWATCH", "PAINT", "TRIM"}:
        # A gray ambient occlusion becomes pink, as in the sections of the game: G is the occlusion of all light. Red of the opaque shader
        # is the occlusion of the reflections (meshes.md 15.54). Red of the paint selects a trim (15.41).
        gray = np.ptp(color[:, :3], 1) < 0.02
        color = color.copy()
        color[gray, 0] = color[gray, 2] = 1.0
        if kind == "TRIM":
            color[:, 0], color[:, 2] = swatches.TRIM_BY_ID[value].index / 255, 1.0
    if kind in materials.LIT:
        at = lights.centers(a["co"][used], vert.reshape(-1), a["total"][mask])
        first = np.cumsum(a["total"][mask]) - a["total"][mask]
        color = color.copy()
        color[:, 3] = np.where(np.repeat(lights.lit_faces(mat, a["light"][mask]), a["total"][mask]),
                               np.repeat(lights.alphas(a["light"][mask], at, color[first, 3]), a["total"][mask]), color[:, 3])
        color[:, :3] = 1.0
    if kind == "GLASS":  # green 0 is a soft border on the stock glass, thus an occlusion must not go in. The alpha is the light group
        color[:, :3] = 1.0, 1.0, 0.0 if mat.nfsplus.glass_reflections else 1.0
        if not materials.tile_colors(mat):
            uvs[0] = uvs[1] = out_of_tile_0(uvs[0], a["total"][mask])  # the oldest light glass has its colors in UV 1
    return {"co": a["co"][used], "part": a["part"][used], "vert": vert.reshape(-1), "normal": a["normal"][loops],
            "uv": uvs, "color": color, "total": a["total"][mask], "wrap": None if a["wrap"] is None else a["wrap"][loops]}


def join(pieces):
    offsets = np.cumsum([0] + [len(p["co"]) for p in pieces])
    cat = lambda key: np.concatenate([p[key] for p in pieces])
    # 0.5 is 0 in the game: no region of the wrap (the start value of the packer).
    wrap = [p["wrap"] if p["wrap"] is not None else np.full((len(p["vert"]), 2), 0.5, np.float32) for p in pieces] if any(p["wrap"] is not None for p in pieces) else None
    return {"co": cat("co"), "part": cat("part"), "vert": np.concatenate([p["vert"] + o for p, o in zip(pieces, offsets)]),
            "normal": cat("normal"), "uv": [np.concatenate([p["uv"][k] for p in pieces]) for k in range(4)], "color": cat("color"),
            "total": cat("total"), "wrap": None if wrap is None else np.concatenate(wrap)}


def build(name, a):
    """A mesh from the arrays."""
    me = bpy.data.meshes.new(name)
    me.vertices.add(len(a["co"]))
    me.vertices.foreach_set("co", a["co"].astype(np.float32).ravel())
    me.loops.add(len(a["vert"]))
    me.loops.foreach_set("vertex_index", a["vert"].astype(np.int32))
    me.polygons.add(len(a["total"]))
    me.polygons.foreach_set("loop_start", np.concatenate([[0], np.cumsum(a["total"])[:-1]]).astype(np.int32))
    me.polygons.foreach_set("use_smooth", np.ones(len(a["total"]), bool))
    me.update(calc_edges=True)
    if "uv" in a:
        for layer_name, uv in zip(UV_NAMES, a["uv"]):
            me.uv_layers.new(name=layer_name, do_init=False).data.foreach_set("uv", uv.astype(np.float32).ravel())
        if a["wrap"] is not None:
            me.uv_layers.new(name=WRAP, do_init=False).data.foreach_set("uv", a["wrap"].astype(np.float32).ravel())
        me.color_attributes.new("VColor1", "BYTE_COLOR", "CORNER").data.foreach_set("color_srgb", a["color"].astype(np.float32).ravel())
        me.normals_split_custom_set(a["normal"].astype(np.float32))
    return me


# ---- the temporary scene -----------------------------------------------------------------------------------------------

class Workspace:
    """A temporary scene for the copies and the result. The names of the result are exact: an object of the modder with the
    same name gets another name until the end."""

    def __enter__(self):
        self.scene = bpy.data.scenes.new("nfsplus_export")
        self.made, self.renamed = [], []
        return self

    def add(self, name, data=None):
        other = bpy.data.objects.get(name)
        if other and not other.library:
            self.renamed.append((other, name))
            other.name = "nfsplus_%d" % len(self.renamed)
        ob = bpy.data.objects.new(name, data)
        self.scene.collection.objects.link(ob)
        self.made.append(ob)
        return ob

    def __exit__(self, *_):
        for ob in self.made:
            data = ob.data
            bpy.data.objects.remove(ob)
            if data and not data.users:
                {bpy.types.Mesh: bpy.data.meshes, bpy.types.Armature: bpy.data.armatures}[type(data)].remove(data)
        for ob, name in self.renamed:
            ob.name = name
        bpy.data.scenes.remove(self.scene)


@contextmanager
def copies(work, objects, at_origin=False):
    """[(object, its evaluated copy)] in the temporary scene. Blender does not update the place and the modifiers of an object
    that is hidden in the viewport, but it does for the copy."""
    made = []
    try:
        for ob in objects:
            cp = ob.copy()
            cp.hide_viewport = False
            if at_origin:
                cp.location = 0, 0, 0
            for m in cp.modifiers:
                if m.type == "ARMATURE":  # the parts go out as vertex groups, not in a pose
                    m.show_viewport = False
            work.scene.collection.objects.link(cp)
            made.append(cp)
        layer = work.scene.view_layers[0]
        layer.update()
        graph = layer.depsgraph
        yield [(ob, cp.evaluated_get(graph)) for ob, cp in zip(objects, made)]
    finally:
        for cp in made:
            bpy.data.objects.remove(cp)


def uv_names(ob):
    """The UV maps that the materials of an object ask for."""
    mats = [s.material for s in ob.material_slots if s.material]
    return {n for n in map(materials.uv_name, mats) if n} | {materials.HEAT_UV for m in mats if m.nfsplus.type == "SWATCH"}


def evaluated(work, objects, notes, at_origin=False, moving=None, kit=False):
    """(object, arrays) of each object, with its modifiers. moving: the parts of the proxy (parts.Moving)."""
    with copies(work, objects, at_origin) as pairs:
        for ob, ev in pairs:
            mine = notes.setdefault(ob.name, [])
            me = ev.to_mesh()
            if me and len(me.polygons):
                arrays = read(ev, me, ev.matrix_world, mine, uv_names(ob), kit)
                yield ob, moving.split(ev, me, arrays) if moving else arrays
            else:
                mine.append("no faces: not in the mod")
            ev.to_mesh_clear()


def prefix_of(name, mounts):
    """The start "<mount>_" of an object name. A mounted mod hides the sections with it, thus it must stay."""
    low = name.lower()
    return next((m + "_" for m in mounts if low.startswith(m + "_")), "")


# The change from Blender to the FBX file: the axes and centimeters. The empty of the car gets its inverse, thus the empty has
# no transform in the file. The FBX export of Blender writes a mesh with an armature in the space of the world, also when it
# has a parent. With another transform of the empty, the packer would apply that transform two times (test 2026-12-25).
TO_FBX = Matrix.Scale(100.0, 4) @ axis_conversion(to_forward="-Z", to_up="Y").to_4x4()


def put_under(lod, ob, world=Matrix.Identity(4)):
    ob.parent = lod
    ob.matrix_parent_inverse = TO_FBX
    ob.matrix_basis = world


def write_fbx(context, scene, path):
    with context.temp_override(scene=scene, view_layer=scene.view_layers[0]):
        bpy.ops.export_scene.fbx(
            filepath=path, use_selection=False, object_types={"EMPTY", "MESH", "ARMATURE"}, axis_forward="-Z", axis_up="Y",
            colors_type="SRGB", mesh_smooth_type="OFF", use_mesh_modifiers=False, add_leaf_bones=False, bake_anim=False,
            use_custom_props=False, path_mode="STRIP")


def write_thumbnail(source, path):
    """The image, cut to the aspect of the thumbnails in its center, 512 x 368."""
    image = bpy.data.images.load(source, check_existing=False)
    try:
        w, h = image.size
        if not w or not h:
            raise Stop("Blender cannot read the thumbnail")
        scale = max(THUMBNAIL[0] / w, THUMBNAIL[1] / h)
        w, h = max(THUMBNAIL[0], round(w * scale)), max(THUMBNAIL[1], round(h * scale))
        image.scale(w, h)
        pixels = np.empty(w * h * 4, np.float32)
        image.pixels.foreach_get(pixels)
        x, y = (w - THUMBNAIL[0]) // 2, (h - THUMBNAIL[1]) // 2
        cut = pixels.reshape(h, w, 4)[y:y + THUMBNAIL[1], x:x + THUMBNAIL[0]]
        out = bpy.data.images.new("nfsplus_thumbnail", THUMBNAIL[0], THUMBNAIL[1], alpha=True)
        try:
            out.pixels.foreach_set(np.ascontiguousarray(cut).ravel())
            out.filepath_raw, out.file_format = path, "PNG"
            out.save()
        finally:
            bpy.data.images.remove(out)
    finally:
        bpy.data.images.remove(image)


def manifest_text(data):
    """JSON with tabs. A list of numbers stays in one line, as the mod editor writes it."""
    text = json.dumps(data, indent="\t", ensure_ascii=False)
    return re.sub(r"\[\s+((?:-?[\d.e+-]+,?\s+)+)\]", lambda m: "[%s]" % " ".join(m.group(1).split()), text) + "\n"


def copy_files(data, source, folder, notes):
    """The files of the read manifest that the new manifest still names, for example an _EA texture."""
    def texts(x):
        if isinstance(x, str):
            yield x
        for y in x.values() if isinstance(x, dict) else x if isinstance(x, list) else ():
            yield from texts(y)

    for name in sorted({t for t in texts(data) if re.fullmatch(r"[^/\\:]+\.(dds|png|json|mesh|wav|ttf|otf)", t)}):
        if source and not os.path.exists(os.path.join(folder, name)) and name != data["parts"][0]["mesh"]:
            if os.path.isfile(os.path.join(source, name)):
                shutil.copyfile(os.path.join(source, name), os.path.join(folder, name))
            elif name not in {t.get("file") for t in data.get("live_textures", [])}:
                notes.append("the file %s is not in the folder of the manifest" % name)


def note_lines(notes):
    """One line for each note, with the objects that have it."""
    objects = {}
    for name, texts in sorted(notes.items()):
        for text in texts:
            if name not in objects.setdefault(text, []):
                objects[text].append(name)
    return ["%s: %s" % (text, ", ".join(names[:6]) + (" and %d more" % (len(names) - 6) if len(names) > 6 else ""))
            for text, names in objects.items()]


def run(context, progress=lambda x: None, folder=""):
    """Write the zip. Returns (path, the lines of the report). folder: as in check."""
    with options.suspended(context):
        return write_mod(context, progress, folder)


class Sections:
    """The sections of the mod. A section has the meshes of one material and of one group of objects (options.Plan)."""

    def __init__(self, context, meshes, mount_ids):
        self.plan = options.Plan(context, lambda ob: prefix_of(ob.name, mount_ids) or parts.prefix_of(ob))
        changed = {s.source for o in self.plan.p.options for c in o.choices for s in c.swaps if s.target}
        changed |= reduction.alone(context.scene.nfsplus)
        self.names = None  # not ready: key() makes new keys
        self.owners, self.full = {}, {}  # the key of a material -> its material, (start, key) -> the name of the section
        self.alone = lambda mat: mat in changed
        self.functions = {ob: lights.sets_of(ob) for ob in meshes}
        for ob in meshes:
            for s in ob.material_slots:
                if s.material:
                    self.owners.setdefault(self.key(s.material), s.material)
            for key, mat in self.keys(ob):
                self.owners.setdefault(key, mat)
        used = set()
        self.names = {key: materials.unique(materials.fit_name(materials.section_name(self.owners[key], "", self.alone(self.owners[key])) + lights.suffix(key[2])), used)
                      for key in sorted(self.owners, key=lambda k: (k[0], k[1].lower(), k[2]))}
        self.plan.name_groups(self.names.values())

    def key(self, mat, functions=0):
        """The materials with the same key share their sections: all swatches, and all trims. The faces of a light with other functions are
        another section, when the light has no image."""
        kind = materials.resolve(mat)[0]
        if kind in {"SWATCH", "TRIM"} and not self.alone(mat):
            return kind, "", 0
        key = "", mat.name_full, lights.split(mat, functions)
        return key if key in self.owners or not key[2] or not self.names else (*key[:2], 0)

    def keys(self, ob):
        """[(key, material)] of the faces of an object."""
        found = self.functions.get(ob) or {}
        return list(dict.fromkeys((self.key(s.material, b), s.material) for k, s in enumerate(ob.material_slots) if s.material for b in found.get(k, [0])))

    def name(self, start, key):
        """The name of a section. The packer and the addon find the entry of its material by its end."""
        if (start, key) not in self.full:
            self.full[start, key] = materials.fit_name(start + self.names[key])
        return self.full[start, key]

    def of(self, ob, mat=None):
        """The names of the sections of an object."""
        keys = {key: None for key, m in self.keys(ob) if mat is None or m == mat}
        start = self.plan.start(ob)
        return [self.full[start, k] for k in keys if (start, k) in self.full]

    def entries(self):
        """[(key, name)] of the manifest: one entry for each material. A section finds it by the longest end of its name after a _. A section that finds another entry gets its own one."""
        places = {}
        for (_, key), name in self.full.items():
            places.setdefault(key, []).append(name)
        out = {(names[0] if len(names) == 1 else self.names[key]).lower(): (key, names[0] if len(names) == 1 else self.names[key]) for key, names in places.items()}
        while True:
            wrong = [(key, name) for key, names in places.items() for name in names if self.found(name, out) != key]
            if not wrong:
                return sorted(out.values(), key=lambda x: x[1].lower())
            out.update({name.lower(): (key, name) for key, name in wrong})

    @staticmethod
    def found(name, entries):
        low = name.lower()
        for end in [low] + [low[i + 1:] for i, c in enumerate(low) if c == "_"]:
            if end in entries:
                return entries[end][0]


def write_mod(context, progress, folder=""):
    clock, p, wrote, report, triangles = time.time(), context.scene.nfsplus, [], [], 0
    issues = check(context, folder)
    errors = [text for level, text, _ in issues if level == "ERROR"]
    if errors:
        raise Stop("%d error%s: %s" % (len(errors), "" if len(errors) == 1 else "s", errors[0]))
    options.fix_ids(context.scene.nfsplus_options)
    context.view_layer.update()
    # A kit is one mod for each part. Each mod has its folder in the zip, as the folder of the mods has.
    parts_ = kits.parts_of(context) if is_kit(context) else [None]
    jobs = [(part, kits.id_of(context, part) if part else make_id(p)) for part in parts_]
    zip_path = os.path.join(folder or bpy.path.abspath(p.output), make_id(p) + ".zip")
    with tempfile.TemporaryDirectory(prefix="nfsplus_") as top, dds.Library() if p.texture_format == "DDS" and dds.available() else nullcontext() as library:
        for i, (part, mod_id) in enumerate(jobs):
            place = os.path.join(top, mod_id) if part else top
            os.makedirs(place, exist_ok=True)
            with focus(part) if part else nullcontext():
                lines, counts, n = write_folder(context, place, mod_id, part, library, issues, lambda x: progress((i + x) / len(jobs)))
            report += lines + [""] * (part is not None)
            wrote.append(counts)
            triangles += n
        # A new file, then a replace: a failed export does not damage the last zip.
        with zipfile.ZipFile(zip_path + ".new", "w", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
            for place, _, names in sorted(os.walk(top)):
                for name in sorted(names):
                    path = os.path.join(place, name)
                    z.write(path, os.path.relpath(path, top))
        os.replace(zip_path + ".new", zip_path)
    counts = wrote[0] if jobs[0][0] is None else "%d part%s: %s" % (len(jobs), "" if len(jobs) == 1 else "s", ", ".join(kits.slot_of(part).label for part, _ in jobs))
    report.append("%s, %.1f s" % (counts, time.time() - clock))
    preview.exported(p, os.path.basename(zip_path), triangles)
    return zip_path, report


def write_folder(context, folder, mod_id, part, library, issues, progress):
    """The files of one mod. part: the empty of the part of a kit, or None for a car. Returns (the lines of the report, the counts,
    the triangles)."""
    p, root, kit = context.scene.nfsplus, root_of(context), part is not None
    proxy, chosen = proxies.BY_ID[p.proxy], context.scene.nfsplus_options
    inside = sorted(below(root), key=lambda o: o.name)
    meshes = [o for o in inside if o.type in GEOMETRY and not is_collision(o)]
    mounts = [o for o in inside if is_mount(o) and not is_backfire(o) and not is_needle(o)] if not kit else []
    mount_ids = sorted({o.name.split(".")[0][6:].lower() for o in mounts}, key=len, reverse=True)
    notes, groups, pieces, sections = {}, {}, {}, Sections(context, meshes, mount_ids)
    supports = interior.supports(inside)  # before the export gives other names to the objects
    moving, dials, given = None, None, set()  # a part of a kit does not move, and it has no needles
    if not kit:
        moving = parts.Moving(proxy.get("parts") or {}, meshes)
        dials = needles.Export(context, sections.plan.members, 0)
        given = {parts.part_number(g.name) for ob in meshes if ob not in dials.places for g in ob.vertex_groups}  # the groups PART_<n> of the modder
        dials = needles.Export(context, sections.plan.members, max(moving.table.get("count") or needles.PARTS, 1 + max(given, default=0)))
    place = dials.place if dials else lambda ob, piece: [piece]
    title = kits.title_of(context, part) if kit else p.mod_name
    report = ["NFS+ Toolkit %s, Blender %s" % (version(), bpy.app.version_string), "%s (%s), %s %s" % (title, mod_id, "for" if kit else "proxy", proxy["id"]), ""]

    with Workspace() as work:
        for i, (ob, arrays) in enumerate(evaluated(work, meshes, notes, p.ignore_location, moving, kit)):
            progress(0.4 * i / max(len(meshes), 1))
            slots = [s.material for s in ob.material_slots]
            index = np.clip(arrays["material"], 0, len(slots) - 1)
            for k in np.unique(index):
                for b in lights.functions_of(slots[k], arrays["light"][index == k]):
                    mask = (index == k) & (lights.split_faces(slots[k], arrays["light"]) == b)
                    groups.setdefault(sections.name(sections.plan.start(ob), sections.key(slots[k], b)), (slots[k], []))[1].extend(place(ob, take(arrays, mask, slots[k])))
        for ob, arrays in evaluated(work, [o for o in inside if is_collision(o) and not kit], {}):
            pieces.setdefault(ob.name.split(".")[0].upper(), []).append({"co": arrays["co"], "vert": arrays["vert"], "total": arrays["total"]})

        lod = work.add((kits.mesh_of(part, mod_id) if kit else proxy["id"]) + "_lod0")
        lod.matrix_world = TO_FBX.inverted()
        rig, bones = None, sorted({int(n) for _, g in groups.values() for a in g for n in np.unique(a["part"])})
        if bones and bones[-1] > 0:
            rig = work.add("PARTS", bpy.data.armatures.new("PARTS"))
            put_under(lod, rig)
            add_bones(context, work.scene, rig, bones)
        files, entries = textures.Textures(folder, work.scene, int(p.texture_size), library), []
        report.append("%-63s %-32s %9s %9s" % ("section", "base", "vertices", "faces"))
        listed = sections.entries()
        for i, (key, name) in enumerate(listed):
            progress(0.4 + 0.15 * i / len(listed))
            mat = sections.owners[key]
            entries.append(materials.entry(mat, name, files, notes.setdefault("material " + mat.name, []), key[2]))
        order, triangles = sorted(groups, key=str.lower), 0
        for i, name in enumerate(order):
            progress(0.55 + 0.15 * i / len(order))
            mat, list_ = groups.pop(name)
            a = join(list_)
            triangles += int(a["total"].sum()) - 2 * len(a["total"])
            ob = work.add(name, build(name, a))
            put_under(lod, ob)
            if rig:
                for n in np.unique(a["part"]):
                    ob.vertex_groups.new(name="PART_%d" % n).add(np.flatnonzero(a["part"] == n).tolist(), 1.0, "REPLACE")
                ob.modifiers.new("PARTS", "ARMATURE").object = rig
            report.append("%-63s %-32s %9d %9d" % (name, materials.base_of(mat), len(a["co"]), len(a["total"])))
        for name, list_ in pieces.items():
            offsets = np.cumsum([0] + [len(x["co"]) for x in list_])
            a = {"co": np.concatenate([x["co"] for x in list_]), "vert": np.concatenate([x["vert"] + o for x, o in zip(list_, offsets)]),
                 "total": np.concatenate([x["total"] for x in list_])}
            put_under(lod, work.add(name, build(name, a)))
            report.append("%-63s %-32s %9d" % (name, "collision", len(a["co"])))
        with copies(work, mounts) as pairs:
            places = [ev.matrix_world.copy() for _, ev in pairs]
        roads, seen = road.Export(context.scene, {ob: w for ob, w in zip(mounts, places) if is_light(ob)}, sections.plan.members), set()
        for name, text in roads.notes:
            notes.setdefault(name, []).append(text)
        listed_mounts = [(ob, roads.names.get(ob) if is_light(ob) else ob.name.split(".")[0].upper(), w) for ob, w in zip(mounts, places)]
        listed_mounts = [x for x in listed_mounts if x[1] and x[1] not in {n for n, _ in roads.more}] + [(None, *x) for x in roads.more]
        for ob, name, world in listed_mounts:
            if name in seen:
                notes.setdefault(ob.name, []).append("the second %s: not in the mod" % name)
                continue
            seen.add(name)
            m = work.add(name)
            at = world.translation
            put_under(lod, m, Matrix.LocRotScale(at, world.to_quaternion(), None))
            report.append("%-63s (%.4f, %.4f, %.4f)" % (m.name, at.x, at.y, at.z))
        report += dials.report() if dials else []
        for name, text in dials.notes if dials else ():
            notes.setdefault(name, []).append(text)
        progress(0.7)
        work.scene.view_layers[0].update()
        write_fbx(context, work.scene, os.path.join(folder, mod_id + ".fbx"))
        progress(0.9)

        data = {"id": mod_id, "name": p.mod_name.strip(), "title": title if kit else p.title.strip() or p.mod_name.strip(), "author": p.author.strip(), "version": p.version}
        if kit:
            data.update(category="parts", cars=[proxy["id"]], parts=kits.entries_of(context, part, kits.mesh_of(part, mod_id) + ".mesh", entries))
        else:
            ui = {"make": p.make.strip(), "model": p.model.strip()}
            if p.thumbnail:
                write_thumbnail(bpy.path.abspath(p.thumbnail), os.path.join(folder, "_thumbnail.png"))
                ui["thumbnail"] = "_thumbnail.png"
            data.update({"category": "cars", "cars": [proxy["id"]], "drive": p.drive, "supports": supports,
                         "parts": [{"replace": proxy["id"] + "_mesh", "mesh": proxy["id"] + ".mesh", "materials": entries}], "ui": ui})

        by_name = {x["name"]: x for x in entries}

        def change_of(choice, kept):
            """The "sections" of a choice for its lists Materials and Glow: the entries of the source get the values of the target."""
            out = {}
            for s in choice.swaps:
                if not s.source or not s.target:
                    continue
                kind, value = materials.resolve(s.target)
                mine = notes.setdefault("material " + s.target.name, [])
                # With a list of objects, only their sections. Else the entry, thus all sections of the material.
                places = [(key, name) for key, name in listed if sections.owners[key] == s.source] if not len(s.rows) else list(dict.fromkeys(
                    (key, sections.full[sections.plan.start(ob), key]) for ob in sections.plan.members.of(s.rows) if options.is_part(ob)
                    for key, mat in sections.keys(ob) if mat == s.source and (sections.plan.start(ob), key) in sections.full))
                for key, name in places:
                    x = materials.swatch_entry(swatches.BY_ID[value], "", files) if kind == "SWATCH" else materials.entry(s.target, "", files, mine, key[2])
                    x.pop("name")
                    out[name] = {k: v for k, v in x.items() if v}
            return glow.merge(kept, {**glow.changes(choice, listed, sections.owners, by_name), **out})

        lost = notes.setdefault("the options", [])
        source = part.nfsplus_part if kit else chosen  # the values of the read manifest
        of_choice, of_color = lambda uid: {}, lambda o, kept: colors.fields_of(o, colors.sections_of(o, listed, sections.owners), [], kept)
        if not kit:
            data.update(cardata.write(context))
            fires, choice_fires = exhaust.entries(context, sections.plan.members, sections.of)
            of_choice = lambda uid: {**roads.of_choice(uid), **({"backfire": choice_fires[uid]} if uid in choice_fires else {})}
            of_color = lambda o, kept: colors.fields_of(o, colors.sections_of(o, listed, sections.owners), roads.of_color(context.scene, o), kept)
        made = options.option_entries(chosen, sections.plan, sections.of, change_of, lost, of_choice, of_color)
        if made:
            data["options"] = made
        if not kit and fires:
            data["backfire"] = fires
        data.update({k: v for k, v in options.translate(options.loads(source.kept), options.refs_of(chosen, sections.plan, sections.of), lost).items() if k not in data})
        kept_part = options.loads(source.kept_part)
        if not kit:
            sources = road.merged(roads.lights, options.loads(chosen.kept).get("lights"))
            if sources:
                data["lights"] = sources
            gauges = dials.entries() + needles.kept_gauges(kept_part.pop("gauges", None), given, lost)
            if gauges:
                data["parts"][0]["gauges"] = gauges
        data["parts"][0].update({k: v for k, v in kept_part.items() if k not in data["parts"][0]})
        lighter = reduction.write(p, entries, [c for o in made for c in o.get("choices", [])], files, listed, sections.owners)
        if lighter:
            data["mesh_reduction"] = lighter
        copy_files(data, source.source, folder, lost)
        data["toolkit"] = {"version": version()}
        with open(os.path.join(folder, "manifest.json"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(manifest_text(data))
        lines = ["%s: %s" % (level, text) for level, text, _ in issues] + note_lines(notes)
        counts = "%d objects → %d sections" % (len(meshes), len(order))
        report += ["", counts + ": the objects with the same material and the same options are one section", "%d triangles, %d textures, %d options" % (triangles, len(files.names), len(made)), reduction.report(p)] + ([""] + lines if lines else [])
        with open(os.path.join(folder, "report.txt"), "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(report) + "\n")
    progress(1)
    return report, counts, triangles


def add_bones(context, scene, rig, numbers):
    """The bones PART_<n>. The packer reads only their names."""
    with context.temp_override(scene=scene, view_layer=scene.view_layers[0], object=rig, active_object=rig, selected_objects=[rig]):
        scene.view_layers[0].objects.active = rig
        bpy.ops.object.mode_set(mode="EDIT")
        for n in numbers:
            bone = rig.data.edit_bones.new("PART_%d" % n)
            bone.head, bone.tail = (0, 0, 0), (0, 0.1, 0)
        bpy.ops.object.mode_set(mode="OBJECT")


def version():
    import tomllib
    with open(os.path.join(os.path.dirname(__file__), "blender_manifest.toml"), "rb") as fh:
        return tomllib.load(fh)["version"]


# ---- the operators and the panel -----------------------------------------------------------------------------------------

def show(context, issues):
    p = context.scene.nfsplus
    p.issues.clear()
    for level, text, ob in sorted(issues, key=lambda i: i[0] != "ERROR"):
        item = p.issues.add()
        item.level, item.text, item.object = level, text, ob


class NFSPLUS_OT_check(bpy.types.Operator):
    """Look for problems of the mod. Nothing is written"""

    bl_idname = "nfsplus.check"
    bl_label = "Check"

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        issues = check(context)
        show(context, issues)
        errors = sum(i[0] == "ERROR" for i in issues)
        context.scene.nfsplus.result = "%d errors, %d warnings" % (errors, len(issues) - errors) if issues else "No problems"
        return {"FINISHED"}


class NFSPLUS_OT_export(bpy.types.Operator):
    """Write the zip of the mod: the FBX, the textures, the manifest and a report"""

    bl_idname = "nfsplus.export"
    bl_label = "Export the mod"

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        path = export(self, context)
        if not path:
            return {"CANCELLED"}
        self.report({"INFO"}, "Wrote " + path)
        return {"FINISHED"}


def export(operator, context, folder=""):
    """The export of a button: its progress, its result and its errors. Returns the path of the zip, or None."""
    p, wm = context.scene.nfsplus, context.window_manager
    show(context, check(context, folder))
    wm.progress_begin(0, 1)
    try:
        path, report = run(context, wm.progress_update, folder)
    except (Stop, OSError) as e:
        p.result = "Not exported"
        operator.report({"ERROR"}, str(e))
        return None
    finally:
        wm.progress_end()
    for line in report:
        print("NFS+: " + line)
    p.result = "%s, %.1f MB\n%s" % (os.path.basename(path), os.path.getsize(path) / 1e6, report[-1])
    return path


class NFSPLUS_OT_preview(bpy.types.Operator):
    """Export the mod into the preview folder of NFS+ Unbound. The game loads it, also when you are in your car now"""

    bl_idname = "nfsplus.preview"
    bl_label = "Preview in the game"

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        problem = preview.problem()
        if problem:
            self.report({"ERROR"}, problem)
            return {"CANCELLED"}
        path = export(self, context, preview.folder())
        if not path:
            return {"CANCELLED"}
        preview.watch(path, context.scene)
        return {"FINISHED"}


class NFSPLUS_OT_select_issue(bpy.types.Operator):
    """Select the object"""

    bl_idname = "nfsplus.select_issue"
    bl_label = "Select"
    bl_options = {"REGISTER", "UNDO"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        ob = context.scene.nfsplus.issues[self.index].object
        if ob is None or context.view_layer.objects.get(ob.name) is not ob:
            self.report({"WARNING"}, "The object is not in this view layer")
            return {"CANCELLED"}
        for o in context.selected_objects:
            o.select_set(False)
        ob.hide_set(False)
        ob.select_set(True)
        context.view_layer.objects.active = ob
        return {"FINISHED"}


class NFSPLUS_PT_export(Panel, bpy.types.Panel):
    bl_label = "Export"
    bl_idname = "NFSPLUS_PT_export"
    bl_order = 8

    def draw(self, context):
        p, layout = context.scene.nfsplus, self.layout
        col = self.column()
        col.prop(p, "output")
        col.prop(p, "texture_format")
        col.prop(p, "texture_size")
        col.prop(p, "ignore_location")
        reduction.draw(layout, p)
        row = layout.row(align=True)
        row.operator(NFSPLUS_OT_check.bl_idname, icon="CHECKMARK")
        row.operator(NFSPLUS_OT_export.bl_idname, text="Export the parts" if is_kit(context) else "Export the mod", icon="EXPORT")
        layout.operator(NFSPLUS_OT_preview.bl_idname, icon="PLAY")
        if p.result:
            col = layout.column(align=True)
            mesh = preview.mesh_line(p) if "\n" in p.result else ""  # under the result of an export
            for line in p.result.split("\n") + mesh.splitlines():
                col.label(text=line)
        # A label does not wrap its text: about 7 pixels for each character.
        chars = max(16, int((context.region.width / context.preferences.system.ui_scale - 90) / 7))

        def wrapped(row, text, icon):
            col = row.column(align=True)
            col.scale_y = 0.8
            for k, line in enumerate(textwrap.wrap(text, chars)):
                col.label(text=line, icon="BLANK1" if k else icon)

        shown = preview.lines_of(make_id(p) + ".zip")
        if shown:
            col = layout.box().column()
            for icon, text in shown:
                wrapped(col, text, icon)
        if p.issues:
            col = layout.box().column()
            for i, issue in enumerate(p.issues):
                row = col.row(align=True)
                wrapped(row, issue.text, {"ERROR": "CANCEL", "WARNING": "ERROR"}.get(issue.level, "INFO"))
                if issue.object:
                    row.operator(NFSPLUS_OT_select_issue.bl_idname, text="", icon="RESTRICT_SELECT_OFF", emboss=False).index = i
        kept = [] if is_kit(context) else [*options.loads(context.scene.nfsplus_options.kept), *options.loads(context.scene.nfsplus_options.kept_part)]
        if kept:
            header, body = layout.panel("NFSPLUS_kept", default_closed=True)
            header.label(text="From the manifest: %d" % len(kept))
            options.button(header, "kept_clear", icon="X")
            if body:
                body.label(text=", ".join(kept))
        layout.operator("nfsplus.read_manifest", text="Read manifest...", icon="FILE_REFRESH")
        if is_kit(context) or not root_of(context):  # also in a new file
            layout.operator("nfsplus.open_mods", text="Open part mods...", icon="FILE_FOLDER")
        layout.operator(dds.NFSPLUS_OT_images_to_dds.bl_idname, text="Convert images to DDS...", icon="IMAGE_DATA")


CLASSES = (NFSPLUS_OT_check, NFSPLUS_OT_export, NFSPLUS_OT_preview, NFSPLUS_OT_select_issue, NFSPLUS_PT_export)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
