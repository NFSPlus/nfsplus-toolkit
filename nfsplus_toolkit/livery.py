# The panel Livery: UVChannel2 of the paint and of the windows, the place of each face in the
# picture of the wrap.
#
# Make UV 2 gives each painted face to one of the five views of the wrap editor (views.py), unrolls each view, and puts the views side by
# side at one scale. The areas that a view sees well stay at their flat place, and the areas that turn away unroll beside them. Thus a decal
# has no stretch, also on the sides of a bumper. The stock cars have such unwraps. The unroll is C++ code in
# nfsplus_dds.dll (dll/nfsplus_unroll.cpp). With no DLL, the views stay flat.
#
# The packer copies the shape of each UV 2 island into the decal space. Two parts at one place of a view thus get the same decal, for example
# the bumpers of an option. Only faces of two views must not touch in UV 2.
#
# The check is the code of the packer in nfsplus_dds.dll (dll/nfsplus_livery.cpp). It gives the regions and the overlaps for each
# UV 2, also for one that the modder made.
import ctypes
import zlib
from concurrent.futures import ThreadPoolExecutor

import bpy
import numpy as np

from . import dds, lights, materials, options, views
from .car import GEOMETRY, below, is_collision, root_of
from .views import FRONT, LEFT, OFF, REAR, RIGHT, TOP

LAYER = "nfsplus_view"  # an integer for each face: 0 not made, TOP to OFF, + PICKED for a view that the modder picked
PICKED = 8
UV = "UVChannel2"
MADE = "nfsplus_uv2"  # a text on the mesh: the checksum of the UV 2 that the button made
MAP = 2048  # the pixels of the wrap in the game

# The regions of the packer (dll/livery_layout.h), with the colors of the image of the mod editor.
REGIONS = ("no decals", "top", "left side", "right side", "front", "rear", "front window", "left windows", "right windows", "rear window", "spoiler")
COLORS = ((0.43, 0.43, 0.43), (0.16, 0.27, 0.88), (0.84, 0.16, 0.16), (0.96, 0.53, 0.12), (0.88, 0.88, 0.16), (0.16, 0.78, 0.24),
          (0.47, 0.84, 0.98), (0.98, 0.67, 0.84), (0.84, 0.51, 0.98), (0.59, 0.98, 0.78), (0.94, 0.94, 0.94))
SHARED = (1.0, 0.0, 1.0)  # an overlap


def kind_of(mat):
    """1 for a paint that can get decals, 2 for a window, 0 for all other materials. The game goes by the name of the section."""
    if mat is None:
        return 0
    name = materials.section_name(mat).lower()
    return 2 if any(t in name for t in materials.TOKENS[3:]) else 1 if any(t in name for t in materials.TOKENS[:3]) else 0


def livery_objects(context):
    """The meshes of the car with paint or windows."""
    root = root_of(context)
    return [ob for ob in below(root) if ob.type == "MESH" and not is_collision(ob) and len(ob.data.polygons) and any(kind_of(s.material) for s in ob.material_slots)] if root else []


def layer_of(me):
    return next((l for l in me.uv_layers if l.name.lower() == UV.lower()), None)


def read_uv(me):
    """UV 2 of each corner, or None when it is missing or empty."""
    layer = layer_of(me)
    if layer is None or len(layer.data) != len(me.loops):
        return None
    out = np.empty(len(me.loops) * 2, np.float32)
    layer.data.foreach_get("uv", out)
    return out.reshape(-1, 2) if out.any() else None


def labels_of(me):
    """The attribute of the views, or None when Make UV 2 did not work on this mesh."""
    a = me.attributes.get(LAYER)
    if a is None or a.domain != "FACE" or a.data_type != "INT" or len(a.data) != len(me.polygons):
        return None
    out = np.empty(len(a.data), np.int32)
    a.data.foreach_get("value", out)
    return out


def write_labels(me, values):
    a = me.attributes.get(LAYER)
    if a is not None and (a.domain != "FACE" or a.data_type != "INT"):
        me.attributes.remove(a)
        a = None
    a = a or me.attributes.new(LAYER, "INT", "FACE")
    a.data.foreach_set("value", values.astype(np.int32))


def checksum(uv):
    return "%08x" % zlib.crc32(np.ascontiguousarray(uv, np.float32).tobytes())


def is_own(me):
    """The modder made this UV 2, or changed the one of the button."""
    uv = read_uv(me)
    return uv is not None and me.get(MADE) != checksum(uv)


class Piece:
    """The faces of an object that can get decals, in the frame of the car."""

    def __init__(self, ob, world):
        me = self.me = ob.data
        self.ob = ob
        n, m = len(me.loops), np.array(world)
        co, self.vert = np.empty(len(me.vertices) * 3, np.float32), np.empty(n, np.int32)
        me.vertices.foreach_get("co", co)
        me.loops.foreach_get("vertex_index", self.vert)
        self.co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
        self.total, slots = np.empty(len(me.polygons), np.int32), np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("loop_total", self.total)
        me.polygons.foreach_get("material_index", slots)
        kinds = np.array([kind_of(s.material) for s in ob.material_slots], np.int32)
        self.kind = kinds[np.clip(slots, 0, len(kinds) - 1)]
        labels = labels_of(me)
        self.labels = labels if labels is not None else np.zeros(len(self.total), np.int32)

    def corners(self, faces):
        """The mask of the corners of a mask of faces."""
        return np.repeat(faces, self.total)

    def triangles(self):
        """(the corners of each triangle, its face)."""
        self.me.calc_loop_triangles()
        n = len(self.me.loop_triangles)
        loops, face = np.empty(n * 3, np.int32), np.empty(n, np.int32)
        self.me.loop_triangles.foreach_get("loops", loops)
        self.me.loop_triangles.foreach_get("polygon_index", face)
        return loops.reshape(-1, 3), face


def pieces_of(context, objects):
    cache, p = {}, context.scene.nfsplus
    from .export import place_of
    out = []
    for ob in objects:
        world = options.world_of(ob, cache)
        if p.ignore_location:
            world = place_of(ob, p) if ob.visible_get() else world @ ob.matrix_basis.inverted_safe() @ options.Matrix.LocRotScale(None, *ob.matrix_basis.decompose()[1:])
        out.append(Piece(ob, world))
    return out


# ---- Make UV 2 --------------------------------------------------------------------------------------------------------------------------------

def give_views(pieces, forget=False):
    """The view of each painted face. The views that the modder picked stay."""
    if not any((x.kind == 1).any() for x in pieces):
        return
    masks = [x.kind == 1 for x in pieces]
    offsets = np.cumsum([0] + [len(x.co) for x in pieces])
    found = views.label(np.concatenate([x.co for x in pieces]), np.concatenate([x.vert[x.corners(m)] + o for x, m, o in zip(pieces, masks, offsets)]),
                        np.concatenate([x.total[m] for x, m in zip(pieces, masks)]))
    at = 0
    for x, m in zip(pieces, masks):
        n = int(m.sum())
        new = np.zeros(len(x.kind), np.int32)
        new[m] = found[at:at + n]
        at += n
        x.labels = np.where((x.labels >= PICKED) & (x.kind > 0) & (not forget), x.labels, new)


def panes_of(pieces):
    """The windows: [[(piece, the mask of the faces)]]. The outer and the inner glass of one window are together."""
    found = []
    for x in pieces:
        glass = (x.kind == 2) & (x.labels != OFF + PICKED)
        if not glass.any():
            continue
        corners = x.corners(glass)
        vert, total = x.vert[corners], x.total[glass]
        point, face = views.weld(x.co)[vert], np.repeat(np.arange(len(total)), total)
        first = np.cumsum(total) - total
        group = views.roots(int(point.max()) + 1, point, np.repeat(point[first], total))
        _, group = np.unique(group[point[first]], return_inverse=True)
        n, area, _, _ = views.faces_of(x.co, vert, total)
        for g in range(int(group.max()) + 1):
            mine = group == g
            mean = np.abs((n[mine] * area[mine][:, None]).sum(0))
            p = x.co[vert[np.isin(face, np.flatnonzero(mine))]]
            middle = p.mean(0)
            if mean[0] > max(mean[1:]):
                view = LEFT if middle[0] > 0 else RIGHT
            else:
                view = TOP if mean[2] >= mean[1] else FRONT if middle[1] < 0 else REAR
            flat = views.flat(p, view)
            mask = np.zeros(len(x.kind), bool)
            mask[np.flatnonzero(glass)[mine]] = True
            found.append((view, flat.min(0), flat.max(0), x, mask))
    out = []
    for view, low, high, x, mask in sorted(found, key=lambda f: -np.prod(f[2] - f[1])):
        size = np.prod(high - low)
        for group in out:
            shared = np.prod(np.clip(np.minimum(high, group["high"]) - np.maximum(low, group["low"]), 0, None))
            if group["view"] == view and shared > 0.6 * size:
                group["parts"].append((x, mask))
                break
        else:
            out.append({"view": view, "low": low, "high": high, "parts": [(x, mask)]})
    return out


def unroll(jobs, together):
    """The unwrap of some groups of faces. jobs: [(the view, [(the number of the piece, the piece, the mask of the faces)])], together: a matrix
    of the pieces, 0 for two that are never on the car together. Returns for each job the places of the corners of each mask in m, in the frame
    of views.flat()."""
    def flat(job):
        view, parts = job
        return [views.flat(x.co[x.vert[x.corners(mask)]], view) for _, x, mask in parts]

    if not dds.available():
        return [flat(job) for job in jobs]
    together = np.ascontiguousarray(together, np.uint8)

    def work(job):
        view, parts = job
        offsets = np.cumsum([0] + [len(x.co) for _, x, _ in parts])
        points = np.ascontiguousarray(np.concatenate([x.co for _, x, _ in parts]), np.float64)
        owner = np.repeat(np.array([i for i, _, _ in parts], np.int32), np.diff(offsets))
        corners = np.ascontiguousarray(np.concatenate([x.vert[x.loops[mask[x.face]]] + o for (_, x, mask), o in zip(parts, offsets)]), np.int32)
        out = np.zeros((len(points), 2))
        if library.dll.nfsplus_unroll(len(points), points.ctypes.data, owner.ctypes.data, len(corners), corners.ctypes.data, view, len(together), together.ctypes.data, out.ctypes.data):
            return flat(job)
        return [out[x.vert[x.corners(mask)] + o] for (_, x, mask), o in zip(parts, offsets)]

    for _, parts in jobs:
        for _, x, _ in parts:
            if not hasattr(x, "loops"):
                x.loops, x.face = x.triangles()
    with dds.Library() as library:
        library.dll.nfsplus_unroll.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        with ThreadPoolExecutor(5) as pool:
            return list(pool.map(work, jobs))


def make_layout(pieces, together, kept=()):
    """UV 2 of all pieces from their views. kept: the pieces with a UV 2 of the modder, the windows do not go there. Returns the size of a pixel in mm."""
    bounds, number, jobs = {}, {id(x): i for i, x in enumerate(pieces)}, []
    for x in pieces:
        x.uv = np.zeros((len(x.vert), 2), np.float32)
        x.view = x.labels % PICKED
    for v in (TOP, LEFT, RIGHT, FRONT, REAR):
        parts = [(i, x, mask) for i, x in enumerate(pieces) for mask in [(x.kind == 1) & (x.view == v)] if mask.any()]
        if parts:
            jobs.append((v, parts))
    panes = panes_of(pieces)
    places_of = unroll(jobs + [(g["view"], [(number[id(x)], x, mask) for x, mask in g["parts"]]) for g in panes], together)
    for (v, _), found in zip(jobs, places_of):
        bounds[v] = np.min([p.min(0) for p in found], 0), np.max([p.max(0) for p in found], 0)
    for g in panes:  # a car with no paint in the view of a window
        bounds.setdefault(g["view"], (g["low"], g["high"]))
    if not bounds:
        return 0
    scale, places = views.arrange(bounds)
    for (v, parts), found in zip(jobs, places_of):
        for (_, x, mask), p in zip(parts, found):
            x.uv[x.corners(mask)] = p * scale + places[v]
    if panes:
        taken = np.zeros((views.CELLS, views.CELLS), bool)
        taken[:3] = taken[-3:] = taken[:, :3] = taken[:, -3:] = True
        triangles = {id(x): x.triangles() for x in pieces}
        for x in pieces:
            loops, face = triangles[id(x)]
            views.fill(taken, x.uv[loops[(x.kind[face] == 1) & (x.view[face] != OFF)]])
        for x in kept:
            loops, face = x.triangles()
            views.fill(taken, read_uv(x.me)[loops[x.kind[face] > 0]])
        for g, found in zip(panes, places_of[len(jobs):]):
            chosen = []
            for (x, mask), p in zip(g["parts"], found):
                loops, face = triangles[id(x)]
                loops = loops[mask[face]]
                x.uv[x.corners(mask)] = p * scale + places[g["view"]]
                chosen.append((x, loops, x.uv[loops]))
            new = views.free_place(taken, np.concatenate([uv for _, _, uv in chosen]))
            at = 0
            for x, loops, uv in chosen:
                x.uv[loops.ravel()] = new[at:at + len(uv)].reshape(-1, 2)
                at += len(uv)
    return 1000 / (scale * MAP)


def write_uv(x):
    """UV 2 and the views of a piece go into its mesh. False: the mesh has no place for one more UV map."""
    me = x.me
    layer = layer_of(me)
    if layer is None:
        active, render = me.uv_layers.active_index, next((l.name for l in me.uv_layers if l.active_render), None)
        layer = me.uv_layers.new(name=UV, do_init=False)
        if layer is None:
            return False
        name = layer.name
        me.uv_layers.active_index = max(active, 0)
        if render:
            me.uv_layers[render].active_render = True
        layer = me.uv_layers[name]
    layer.data.foreach_set("uv", x.uv.ravel())
    write_labels(me, x.labels)
    me[MADE] = checksum(x.uv)
    me.update()
    return True


def make(context, replace=False, forget=False, change=None):
    """UV 2 of the car. replace: also of the objects with a UV 2 of the modder. change(pieces): new views of some faces.
    Returns (the pieces, the kept objects, the objects with no place, mm for a pixel)."""
    objects = livery_objects(context)
    kept = [] if replace else [ob for ob in objects if is_own(ob.data)]
    objects = [ob for ob in objects if ob not in kept]
    for ob in objects:
        if ob.data.users - ob.data.use_fake_user > 1:  # two objects have two places in UV 2
            ob.data = ob.data.copy()
    pieces = pieces_of(context, objects)
    if change is None or any(labels_of(x.me) is None for x in pieces):
        give_views(pieces, forget)
    if change:
        change(pieces)
    size = make_layout(pieces, seen_together(context, [x.ob for x in pieces]), pieces_of(context, kept)) if pieces else 0
    full = [x.ob for x in pieces if not write_uv(x)]
    return pieces, kept, full, size


# ---- the check with the code of the packer -------------------------------------------------------------------------------------------

class Overlap(ctypes.Structure):
    _fields_ = [(n, ctypes.c_int) for n in ("a", "b", "pixels", "region_a", "region_b", "mirrored_a", "mirrored_b")] + [("low", ctypes.c_float * 2), ("high", ctypes.c_float * 2), ("meters", ctypes.c_float)]


class Result:
    """The regions of the packer. objects: the objects with a UV 2, and for each of them the triangles in the frame of the car (points),
    their regions, their places in the view (m), and shared: the triangles with an overlap."""

    def __init__(self):
        self.objects, self.points, self.regions, self.places, self.shared, self.kinds, self.overlaps, self.wrong = [], [], [], [], [], [], [], set()


def seen_together(context, objects):
    """A matrix: 0 when no choice of an option shows both objects."""
    p, members = context.scene.nfsplus_options, options.Members(root_of(context))
    out = np.ones((len(objects), len(objects)), bool)
    for o in p.options:
        if o.kind == "COLOR" or not len(o.choices):
            continue
        shows = [set(members.of(c.show)) for c in o.choices]
        listed = set().union(*shows)
        seen = np.array([[(ob in show or ob not in listed) for show in shows] for ob in objects], bool)
        hides = [set(members.of(c.hide)) for c in o.choices]
        seen &= np.array([[ob not in hide for hide in hides] for ob in objects], bool)
        out &= (seen[:, None] & seen[None]).any(2)
    return out


def measure(context):
    """The regions and the overlaps of the car as the packer finds them, or None when this system cannot load the DLL. The meshes have their
    modifiers. A paint and a window of one object are two sections."""
    from . import export
    if not dds.available():
        return None
    out, sections = Result(), []
    objects = livery_objects(context)
    with options.suspended(context):
        context.view_layer.update()
        with export.Workspace() as work:
            for ob, a in export.evaluated(work, objects, {}, context.scene.nfsplus.ignore_location):
                uv = a["uv"][2]
                if uv is None:
                    continue
                kinds = np.array([kind_of(s.material) for s in ob.material_slots], np.int32)
                kind = kinds[np.clip(a["material"], 0, len(kinds) - 1)]
                first = np.cumsum(a["total"]) - a["total"]
                # The triangles of each face from its first corner.
                n = np.repeat(np.arange(len(kind)), np.maximum(a["total"] - 2, 0))
                step = np.arange(len(n)) - np.repeat(np.cumsum(np.maximum(a["total"] - 2, 0)) - np.maximum(a["total"] - 2, 0), np.maximum(a["total"] - 2, 0))
                corners = np.stack([first[n], first[n] + step + 1, first[n] + step + 2], 1)
                for k in (1, 2):
                    mine = corners[kind[n] == k].ravel()
                    if len(mine):
                        sections.append((ob, k, a["co"][a["vert"][mine]].astype(np.float32), a["normal"][mine], uv[mine]))
        together = seen_together(context, [s[0] for s in sections])
    if not sections:
        return out
    frame = lambda p: np.stack([p[:, 0], p[:, 2], -p[:, 1]], 1).astype(np.float64)
    points = np.concatenate([s[2] for s in sections])
    count = [len(s[2]) for s in sections]
    arrays = [np.array([s[1] for s in sections], np.int32), np.array(count, np.int32), np.array(count, np.int32) // 3, frame(points),
              frame(np.concatenate([s[3] for s in sections])), np.concatenate([s[4] for s in sections]).astype(np.float64),
              np.concatenate([np.arange(c, dtype=np.uint32) for c in count]), np.ascontiguousarray(together).astype(np.uint8)]
    regions, places = np.zeros(len(points) // 3, np.uint8), np.zeros((len(points), 2), np.float32)
    shared, wrong, found = np.zeros((MAP, MAP), np.uint8), np.zeros(len(sections), np.uint8), (Overlap * 256)()
    with dds.Library() as library:
        library.dll.nfsplus_livery.argtypes = [ctypes.c_int] + [ctypes.c_void_p] * 13 + [ctypes.c_int]
        n = library.dll.nfsplus_livery(len(sections), *(x.ctypes.data for x in arrays), regions.ctypes.data, places.ctypes.data, shared.ctypes.data, wrong.ctypes.data, found, len(found))
    out.overlaps = [(sections[o.a][0], sections[o.b][0], o) for o in found[:max(min(n, len(found)), 0)]]
    out.wrong = {s[0] for s, w in zip(sections, wrong) if w}
    at = 0
    for (ob, k, p, _, uv), c in zip(sections, count):
        middle = uv.reshape(-1, 3, 2)
        spots = np.concatenate([middle.mean(1, keepdims=True), middle * 0.8 + middle.mean(1, keepdims=True) * 0.2], 1)
        cell = np.clip(np.floor(np.stack([spots[..., 0], 1 - spots[..., 1]], -1) * MAP).astype(int), 0, MAP - 1)
        mine = regions[at // 3:(at + c) // 3]
        out.objects.append(ob)
        out.kinds.append(k)
        out.points.append(p)
        out.regions.append(mine)
        out.places.append(places[at:at + c])
        out.shared.append((shared[cell[..., 1], cell[..., 0]].any(1)) & (mine > 0))
        at += c
    return out


def check(context, meshes, add):
    mine = [ob for ob in meshes if ob.type in GEOMETRY and any(kind_of(s.material) == 1 for s in ob.material_slots)]
    if not mine:
        return
    empty = [ob for ob in mine if ob.type != "MESH" or read_uv(ob.data) is None and labels_of(ob.data) is None]
    if len(empty) == len(mine):
        add("WARNING", "The paint has no UV 2, thus the car gets no wrap. Press Make UV 2 in the panel Livery")
        return
    if empty:
        add("WARNING", "%d painted objects have no UV 2 and get no wrap, for example %s. Press Make UV 2 in the panel Livery" % (len(empty), empty[0].name), empty[0])
    r = measure(context)
    if r is None:
        return
    show_result(context, r)
    for a, b, o in r.overlaps[:5]:
        where = REGIONS[o.region_a] if o.region_a == o.region_b else "%s and %s" % (REGIONS[o.region_a], REGIONS[o.region_b])
        if a is b and any(m.type == "MIRROR" and m.show_viewport for m in a.modifiers):
            add("WARNING", "%s: both halves of the Mirror modifier have the same place in UV 2, thus a decal shows on both. Apply the modifier and press Make UV 2" % a.name, a)
        elif a is b:
            add("WARNING", "UV 2 of %s: two parts have the same place, thus a decal shows on both (%s)" % (a.name, where), a)
        else:
            add("WARNING", "UV 2: %s and %s have the same place, thus a decal shows on both (%s)" % (a.name, b.name, where), a)
    if len(r.overlaps) > 5:
        add("WARNING", "UV 2 has %d more places with two parts. Show the views in the panel Livery: they are magenta" % (len(r.overlaps) - 5))
    for ob in r.wrong:
        add("WARNING", "UV 2 of %s: a part of one side of the car lies on the picture of the other side" % ob.name, ob)
    panes, off = {}, lambda ob: labels_of(ob.data) is not None and (labels_of(ob.data) == OFF + PICKED).any()
    for ob, k, regions in zip(r.objects, r.kinds, r.regions):
        if k == 2:
            for s in ob.material_slots:
                if kind_of(s.material) == 2:
                    panes.setdefault(s.material, []).append((ob, regions.any()))
    for mat, found in panes.items():
        if not any(good for _, good in found) and not all(off(ob) for ob, _ in found):
            add("INFO", "The windows with %s get no decals. If this is wrong, make sure that their normals point out of the car" % mat.name, found[0][0])


# ---- the views in the 3D view ---------------------------------------------------------------------------------------------------------------

_result, _batches, _shader, _handle = None, None, None, None

VERTEX = """void main() {
    vec4 at = view * vec4(pos, 1.0);
    eye_ = at.xyz;
    place_ = place;
    color_ = tint;
    gl_Position = projection * at;
    gl_Position.z -= 0.00005 * gl_Position.w;
}"""
FRAGMENT = """void main() {
    vec3 n = normalize(cross(dFdx(eye_), dFdy(eye_)));
    float light = 0.35 + 0.65 * abs(n.z);
    vec2 cell = floor(place_ * 10.0);  // squares of 10 cm, as the decals of the game lie on the car
    float square = mod(cell.x + cell.y, 2.0);
    color = vec4(color_ * light * (0.8 + 0.2 * square), alpha);
}"""


def shader():
    global _shader
    if _shader is None:
        import gpu
        info, between = gpu.types.GPUShaderCreateInfo(), gpu.types.GPUStageInterfaceInfo("nfsplus_livery")
        between.smooth("VEC3", "eye_")
        between.smooth("VEC2", "place_")
        between.flat("VEC3", "color_")
        info.push_constant("MAT4", "view")
        info.push_constant("MAT4", "projection")
        info.push_constant("FLOAT", "alpha")
        info.vertex_in(0, "VEC3", "pos")
        info.vertex_in(1, "VEC2", "place")
        info.vertex_in(2, "VEC3", "tint")
        info.vertex_out(between)
        info.fragment_out(0, "VEC4", "color")
        info.vertex_source(VERTEX)
        info.fragment_source(FRAGMENT)
        _shader = gpu.shader.create_from_info(info)
    return _shader


def show_result(context, result):
    """The 3D view shows this result while Show the views is on."""
    global _result, _batches
    _result, _batches = result, None
    if result is not None:
        cache = {}
        result.worlds = [options.world_of(ob, cache).copy() for ob in result.objects]
        result.names = [ob.name for ob in result.objects]
    lights.redraw_views()


def tints(regions, shared):
    out = np.array(COLORS, np.float32)[regions]
    out[shared] = SHARED
    return np.repeat(out, 3, 0)


def draw():
    global _batches
    context = bpy.context
    if not context.scene.nfsplus_livery.show or _result is None or not context.space_data.overlay.show_overlays:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    program, r = shader(), _result
    if _batches is None:
        _batches = []
        for p, place, regions, shared, kind in zip(r.points, r.places, r.regions, r.shared, r.kinds):
            seen = (regions > 0) | (kind == 1)  # not the inner glass: it is at the same place as the outer glass
            corners = np.repeat(seen, 3)
            _batches.append(batch_for_shader(program, "TRIS", {"pos": p[corners], "place": place[corners], "tint": tints(regions[seen], shared[seen])}) if seen.any() else None)
    gpu.state.depth_test_set("LESS_EQUAL")
    gpu.state.blend_set("ALPHA")
    region = context.region_data
    program.bind()
    program.uniform_float("projection", region.window_matrix)
    program.uniform_float("alpha", 0.55 if context.mode == "EDIT_MESH" else 1.0)
    for name, world, batch in zip(r.names, r.worlds, _batches):
        ob = context.scene.objects.get(name)
        if batch and ob and ob.visible_get():
            program.uniform_float("view", region.view_matrix @ ob.matrix_world @ world.inverted_safe())
            batch.draw(program)
    gpu.state.blend_set("NONE")
    gpu.state.depth_test_set("NONE")


def show_changed(self, context):
    if self.show and context.mode in {"OBJECT", "EDIT_MESH"}:
        with lights.ObjectMode():
            show_result(context, measure(context))
    lights.redraw_views()


class NFSPLUS_PG_livery(bpy.types.PropertyGroup):
    show: bpy.props.BoolProperty(name="Show the views", update=show_changed,
                                 description="Paint the car in the 3D view with its views. The squares are 10 cm in the wrap: where they are long and thin, a decal is too. "
                                             "Magenta: two parts have the same place. Turn it off and on after a change of a mesh")
    both: bpy.props.BoolProperty(name="Both sides", default=True, description="Also take the same faces on the other side of the car")


# ---- the operators and the panel ----------------------------------------------------------------------------------------------------------

def finish(op, context, pieces, kept, full, size, text, show=False):
    if show and not context.scene.nfsplus_livery.show:
        context.scene.nfsplus_livery.show = True  # it also measures
    elif context.scene.nfsplus_livery.show:
        show_result(context, measure(context))
    if kept:
        op.report({"WARNING"}, "%d objects keep the UV 2 that you made, for example %s. Check shows if they overlap" % (len(kept), kept[0].name))
    if full:
        op.report({"WARNING"}, "%s has 8 UV maps already. Remove one" % full[0].name)
    op.report({"INFO"}, text + ": a pixel of the wrap is %.1f mm" % size)


class NFSPLUS_OT_make_uv2(bpy.types.Operator):
    """Make UVChannel2 of the paint and the windows: the place of each face in the wrap. The views that you picked for faces stay"""

    bl_idname = "nfsplus.make_uv2"
    bl_label = "Make UV 2"
    bl_options = {"REGISTER", "UNDO"}

    replace: bpy.props.BoolProperty(name="Replace them", description="Also make the UV 2 of these objects new", options={"SKIP_SAVE"})
    forget: bpy.props.BoolProperty(name="Forget the views that I picked", description="Give each face its automatic view again", options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"} and root_of(context) is not None

    def invoke(self, context, event):
        with lights.ObjectMode():
            self.own = sum(is_own(ob.data) for ob in livery_objects(context))
        return context.window_manager.invoke_props_dialog(self, width=380) if self.own else self.execute(context)

    def draw(self, context):
        col = self.layout.column()
        if getattr(self, "own", 0):
            col.label(text="%d objects have a UV 2 that you made or changed" % self.own, icon="INFO")
            col.prop(self, "replace")
        col.prop(self, "forget")

    def execute(self, context):
        with lights.ObjectMode(), options.suspended(context):
            pieces, kept, full, size = make(context, self.replace, self.forget)
            if not pieces and not kept:
                self.report({"WARNING"}, "The car has no paint and no windows. Give the body the material type Paint first")
                return {"CANCELLED"}
            if not pieces:
                self.report({"WARNING"}, "You made the UV 2 of all objects. Turn on Replace them to make a new one")
                return {"CANCELLED"}
            finish(self, context, pieces, kept, full, size, "UV 2 of %d objects" % len(pieces), True)
        return {"FINISHED"}


VIEWS = (("TOP", "Top", "COLLECTION_COLOR_05", "the top view, as the hood, the roof and the trunk"),
         ("SIDE", "Side", "COLLECTION_COLOR_01", "the side view of their side of the car"),
         ("FRONT", "Front", "COLLECTION_COLOR_03", "the front view"),
         ("REAR", "Rear", "COLLECTION_COLOR_04", "the rear view"),
         ("OFF", "No decals", "X", "no view: they keep the color of the paint and get no decals"),
         ("AUTO", "Automatic", "FILE_REFRESH", "the view that Make UV 2 finds"))


class NFSPLUS_OT_livery_view(bpy.types.Operator):
    bl_idname = "nfsplus.livery_view"
    bl_label = "Set the view"
    bl_options = {"REGISTER", "UNDO"}

    view: bpy.props.EnumProperty(name="View", items=[(key, name, "") for key, name, _, _ in VIEWS])

    @classmethod
    def description(cls, context, properties):
        return "Give the selected faces %s. In Object Mode: all faces of the selected objects" % next(text for key, _, _, text in VIEWS if key == properties.view)

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" or context.mode == "OBJECT" and bool(context.selected_objects)

    def execute(self, context):
        edit, count = context.mode == "EDIT_MESH", 0
        chosen = list(context.objects_in_mode if edit else context.selected_objects)
        with lights.ObjectMode(), options.suspended(context):
            mine = [ob for ob in chosen if ob in livery_objects(context)]
            own = [ob for ob in mine if is_own(ob.data)]
            if not mine or own:
                self.report({"WARNING"}, "%s has a UV 2 that you made. Press Make UV 2 and turn on Replace them" % own[0].name if own else "Select paint or windows of the car")
                return {"CANCELLED"}

            def change(pieces):
                nonlocal count
                for x in pieces:
                    if x.ob in mine:
                        picked = np.ones(len(x.kind), bool)
                        if edit:
                            x.me.polygons.foreach_get("select", picked)
                        x.picked = picked & (x.kind > 0 if self.view in {"OFF", "AUTO"} else x.kind == 1)
                    else:
                        x.picked = np.zeros(len(x.kind), bool)
                if context.scene.nfsplus_livery.both:
                    other_side(pieces)
                for x in pieces:
                    count += int(x.picked.sum())
                    if self.view == "SIDE":
                        new = np.where(middles(x)[:, 0] >= 0, LEFT, RIGHT)
                    else:
                        new = {"TOP": TOP, "FRONT": FRONT, "REAR": REAR, "OFF": OFF, "AUTO": 0}[self.view]
                    x.labels = np.where(x.picked, new + (PICKED if self.view != "AUTO" else 0), x.labels)
                if self.view == "AUTO":
                    give_views(pieces)

            pieces, kept, full, size = make(context, change=change)
            if not count:
                self.report({"WARNING"}, "Select painted faces")
                return {"CANCELLED"}
            finish(self, context, pieces, [], full, size, "%d faces" % count)
        return {"FINISHED"}


def middles(x):
    first = np.cumsum(x.total) - x.total
    return np.add.reduceat(x.co[x.vert], first) / x.total[:, None] if len(first) else np.zeros((0, 3))


def other_side(pieces):
    """Also pick the same faces on the other side of the car, in all objects."""
    at = [middles(x) for x in pieces]
    offsets = np.cumsum([0] + [len(a) for a in at])
    picked, kind = np.concatenate([x.picked for x in pieces]), np.concatenate([x.kind for x in pieces])
    if not picked.any():
        return
    for _, there in lights.across(np.concatenate(at), picked):
        picked[there] = True
    picked &= kind > 0
    for x, a, b in zip(pieces, offsets, offsets[1:]):
        x.picked = picked[a:b]


class NFSPLUS_PT_livery(bpy.types.Panel):
    bl_label = "Livery"
    bl_idname = "NFSPLUS_PT_livery"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "NFS+"
    bl_order = 4
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout, p = self.layout, context.scene.nfsplus_livery
        row = layout.row(align=True)
        row.scale_y = 1.4
        row.operator(NFSPLUS_OT_make_uv2.bl_idname, icon="UV")
        row.prop(p, "show", text="", icon="HIDE_OFF" if p.show else "HIDE_ON")
        col = layout.column(align=True)
        col.label(text="View of the selected " + ("faces" if context.mode == "EDIT_MESH" else "objects"))
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for key, name, icon, _ in VIEWS:
            grid.operator(NFSPLUS_OT_livery_view.bl_idname, text=name, icon=icon).view = key
        layout.prop(p, "both")


CLASSES = (NFSPLUS_PG_livery, NFSPLUS_OT_make_uv2, NFSPLUS_OT_livery_view, NFSPLUS_PT_livery)


@bpy.app.handlers.persistent
def forget_result(*_):
    show_result(bpy.context, None)


def register():
    global _handle
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.nfsplus_livery = bpy.props.PointerProperty(type=NFSPLUS_PG_livery)
    bpy.app.handlers.load_post.append(forget_result)
    if not bpy.app.background:
        _handle = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_VIEW")


def unregister():
    global _handle, _shader, _result, _batches
    if _handle:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, "WINDOW")
    _handle = _shader = _result = _batches = None
    bpy.app.handlers.load_post.remove(forget_result)
    del bpy.types.Scene.nfsplus_livery
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
