# The backfire points of the car: the empties MOUNT_BACKFIRE.
#
# The arrow of an empty is the flame. The empty is under its tailpipe, thus it comes with the pipe in the lists of the options: a choice that
# shows the pipe has the point, and a choice that moves the pipe moves the point. The manifest gets the places, and the FBX does not have these empties.
import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

from . import options
from .car import GEOMETRY, below, is_backfire, is_collision, root_of

NAME = "MOUNT_BACKFIRE"
MOST = 4  # the exhaust locators of the game
# The columns are the axes of an empty with rotation 0 in the manifest: the arrow (Z) goes straight back.
BACK = Matrix(((-1, 0, 0), (0, 0, 1), (0, 1, 0)))

# The search looks for the end of a pipe to the rear, then down, to both sides and up (frame of Blender: the front of the car is -Y).
WAYS = (((0, 1, 0),), ((0, 0, -1),), ((1, 0, 0), (-1, 0, 0)), ((0, 0, 1),))
LONG = 0.02  # m: a shorter bump is not a pipe
END = 0.06  # m: the first look at the end of a pipe
SMALL, LARGE = 0.01, 0.13  # m: the half of the width of an opening
BEND = 0.1  # the least of the way in the direction of a pipe: a pipe can turn down at its end
SAME = 0.03  # m: a point at this distance from an opening is its point


# ---- the end of a pipe ----------------------------------------------------------------------------------------------------------------------

def edges(loops, total):
    """The corners of faces, and the next corner of each one."""
    start = np.cumsum(total) - total
    after = np.arange(1, len(loops) + 1)
    after[start + total - 1] = start
    return loops, loops[after]


def ends(s, first, near):
    """The points that are the end of something along a direction: [(point, the length until it joins another end)]. s: the place of each point
    along the direction. first, near: the points at the other ends of the edges of a point."""
    up, top, out = np.full(len(s), -1).tolist(), {}, []

    def find(i):
        while up[i] != i:
            up[i] = up[up[i]]
            i = up[i]
        return i

    order = np.argsort(-s, kind="stable").tolist()
    for v in order:  # from the end toward the car
        up[v] = top[v] = v
        roots = {find(w) for w in near[first[v]:first[v + 1]].tolist() if up[w] >= 0} | {v}
        best = max(roots, key=lambda r: s[top[r]])
        for r in roots - {best}:
            up[r] = best
            out.append((top[r], s[top[r]] - s[v]))
    out += [(top[r], 1.0) for r in {find(v) for v in order}]
    return [x for x in out if x[1] > LONG]


def around(s, v, depth, first, near):
    """The points that are connected to v and not deeper than a distance."""
    seen, todo = {v}, [v]
    while todo:
        x = todo.pop()
        for w in near[first[x]:first[x + 1]].tolist():
            if w not in seen and s[w] > s[v] - depth:
                seen.add(w)
                todo.append(w)
    return np.array(sorted(seen))


def opening(p, d):
    """(the middle, the half of the width) of an open end from its points, or None. An end with a cut at an angle also has its middle."""
    u = np.cross((0, 0, 1.0) if abs(d[2]) < 0.9 else (1.0, 0, 0), d)
    u /= np.linalg.norm(u)
    v = np.cross(d, u)
    x, y, s = p @ u, p @ v, p @ d
    cx, cy, half = (x.min() + x.max()) / 2, (y.min() + y.max()) / 2, max(np.ptp(x), np.ptp(y)) / 2
    if not SMALL < half < LARGE:
        return None
    sector = ((np.arctan2(y - cy, x - cx) / (2 * np.pi) + 1) * 12).astype(int) % 12
    tops = [s[sector == k].max() for k in range(12) if (sector == k).any()]
    at = float(np.mean(tops))
    r = np.hypot(x - cx, y - cy)[s > at - half]
    if len(tops) < 6 or not len(r) or r.min() < 0.35 * half:  # not a ring
        return None
    return u * cx + v * cy + d * at, half


def axis(d, normals):
    """The direction of a pipe near d: its wall has normals to all sides, thus their spread has the axis of the pipe as one of its axes."""
    size = np.linalg.norm(normals, axis=1)
    n = normals[size > 1e-12] / size[size > 1e-12, None]
    size = size[size > 1e-12]
    wall = np.abs(n @ d) < 0.7
    if wall.sum() >= 3:
        n, size = n[wall], size[wall]
    if not len(n):
        return d
    _, all_ = np.linalg.eigh((n * size[:, None]).T @ n)
    k = np.abs(all_.T @ d).argmax()
    return all_[:, k] * np.sign(all_[:, k] @ d)


def find_openings(co, loops, total):
    """The open ends of the pipes of a mesh: [(the middle, the direction out of the pipe, a point of the mesh at the end)]. co: the points in the
    frame of the car. loops, total: the points of the faces."""
    _, one, same = np.unique(np.round(co, 4), axis=0, return_index=True, return_inverse=True)  # a pipe can have open seams
    source, co, loops = one, co[one].astype(np.float64), same.reshape(-1)[loops]
    a, b = edges(loops, total)
    start = np.concatenate([a, b])
    near, first = np.concatenate([b, a])[np.argsort(start, kind="stable")], np.concatenate([[0], np.cumsum(np.bincount(start, minlength=len(co)))])
    face, cross = np.repeat(np.arange(len(total)), total), np.cross(co[a], co[b])
    normals = np.stack([np.bincount(face, w, len(total)) for w in cross.T], 1)
    begin = (np.cumsum(total) - total).tolist()
    tree = BVHTree.FromPolygons(co.tolist(), [loops[i:i + n].tolist() for i, n in zip(begin, total.tolist())])
    out = []  # [(the middle, the half of the width, the direction, a point, along the way of the search)]
    for ways in WAYS:
        found = []
        for way in np.array(ways, float):
            for v, long in ends(co @ way, first, near):
                d, half = way, None
                for step in range(8):
                    at = around(co @ d, v, min(long, END if half is None else max(half, 0.012)), first, near)
                    mine = np.zeros(len(co), bool)
                    mine[at] = True
                    new = axis(d, normals[np.unique(face[mine[loops]])])
                    done, d = new @ d > 0.99999, new
                    ring = opening(co[at], d)
                    half = ring[1] if ring else half
                    if done or d @ way < BEND:
                        break
                # A pipe that ends inside of a muffler has a wall behind it. The look starts outside of the pipe, because a bent pipe has its own
                # wall near the line.
                outward = ring and d[1] > -0.3 and not (abs(d[0]) > 0.7 and d[0] * ring[0][0] < 0)  # not the end at the engine
                if outward and d @ way >= BEND and tree.ray_cast(Vector(ring[0] + d * ring[1] / 2), Vector(d), 1.0)[0] is None:
                    found.append((ring[0] @ way, (*ring, d, source[v], bool(d @ way >= 0.5))))
        mine = []
        for _, x in sorted(found, key=lambda x: -x[0]):  # the inner wall and the outer wall of a pipe are one opening
            if not any(is_same(x, y) for y in mine):
                mine.append(x)
        # The next direction is only for a pipe that this one does not see well.
        out = [x for x in out if not any(y[4] and is_same(x, y) for y in mine)]
        out += [y for y in mine if y[4] or not any(is_same(x, y) for x in out)]
        if any(y[4] for y in mine):
            break
    return [(at, d, v) for at, _, d, v, _ in out]


def is_same(a, b):
    """Two ends are in one pipe: they look to the same side, and the line through the second one goes through the first one."""
    far = a[0] - b[0]
    return a[2] @ b[2] > 0 and np.linalg.norm(far - (far @ b[2]) * b[2]) < 0.8 * max(a[1], b[1])


def picked_openings(ob):
    """The same for the selected loops or faces of a mesh in Edit Mode."""
    m, out = ob.matrix_world, []
    left = {v for v in bmesh.from_edit_mesh(ob.data).verts if v.select}
    while left:
        todo, island = [left.pop()], []
        while todo:
            v = todo.pop()
            island.append(v)
            for e in v.link_edges:
                w = e.other_vert(v)
                if e.select and w in left:
                    left.remove(w)
                    todo.append(w)
        if len(island) < 3:
            continue
        p = np.array([m @ v.co for v in island])
        c = (p.min(0) + p.max(0)) / 2
        d = np.linalg.svd(p - p.mean(0))[2][2]
        pipe = [np.array(m @ e.other_vert(v).co) - np.array(m @ v.co) for v in island for e in v.link_edges if not e.select]
        behind = float(np.mean([q @ d for q in pipe])) if pipe else 0.0  # the pipe is on this side of the opening
        d = d * (-np.sign(behind) if abs(behind) > 1e-4 else np.sign(d @ (0, 1, -0.2)) or 1)
        half = np.ptp(p, 0).max() / 2
        if all(np.linalg.norm(c - q) > 0.8 * max(half, w) for q, w, _ in out):
            out.append((c, half, d))
    return [(c, d, 0) for c, _, d in out]


def openings_of(context):
    """[(the middle, the direction, the object)] of the tailpipes that the modder selected."""
    if context.mode == "EDIT_MESH":
        return [(c, d, ob) for ob in context.objects_in_mode if ob.type == "MESH" for c, d, _ in picked_openings(ob)]
    co, loops, total, owner, objects = [], [], [], [], [o for o in context.selected_objects if o.type in GEOMETRY and not is_collision(o)]
    graph, n = context.evaluated_depsgraph_get(), 0
    for i, ob in enumerate(objects):
        ev = ob.evaluated_get(graph)
        me = ev.to_mesh()
        if me and len(me.polygons):
            c, l, t = np.empty(len(me.vertices) * 3, np.float32), np.empty(len(me.loops), np.int32), np.empty(len(me.polygons), np.int32)
            me.vertices.foreach_get("co", c)
            me.loops.foreach_get("vertex_index", l)
            me.polygons.foreach_get("loop_total", t)
            m = np.array(ob.matrix_world)
            co.append(c.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
            loops.append(l + n)
            total.append(t)
            owner.append(np.full(len(co[-1]), i))
            n += len(co[-1])
        ev.to_mesh_clear()
    if not n:
        return []
    owner = np.concatenate(owner)
    return [(c, d, objects[owner[v]]) for c, d, v in find_openings(np.concatenate(co), np.concatenate(loops), np.concatenate(total))]


# ---- the empties ------------------------------------------------------------------------------------------------------------------------------

def points_of(objects):
    return sorted(filter(is_backfire, objects), key=lambda ob: ob.name)


def new_point(context, world, parent):
    """An empty at a place, under its tailpipe."""
    ob = bpy.data.objects.new(NAME, None)
    ob.empty_display_type, ob.empty_display_size = "SINGLE_ARROW", 0.25
    ob.show_in_front = True
    homes = [c for c in parent.users_collection if not c.library]
    (homes[0] if homes else context.scene.collection).objects.link(ob)
    ob.parent = parent
    ob.matrix_parent_inverse = parent.matrix_world.inverted_safe()
    ob.matrix_basis = world
    return ob


def aimed(at, direction):
    return Matrix.LocRotScale(Vector(at), Vector(direction).to_track_quat("Z", "Y"), None)


def tailpipe(ob, members):
    """The part that a point is on, or None."""
    return next((q for q in options.parents(ob) if q in members.inside and options.is_part(q)), None)


def label_of(ob):
    x = ob.matrix_world.translation.x
    name = ob.parent.name if ob.parent and options.is_part(ob.parent) else ob.name
    return "%s, %s" % (name, "middle" if abs(x) < 0.05 else "left" if x > 0 else "right")


# ---- the export --------------------------------------------------------------------------------------------------------------------------------

def lists(p, members):
    """(the points of the car, {the uid of a choice: its points}). The game uses only one list: the one of a choice, else the one of the car. Thus
    the list of a choice also has the points of the car, and a choice with no pipe gets an empty list when another choice of its option has points.
    A choice that only hides a point of the car has a list too, but not when another option has points: the last list would replace them."""
    points = points_of(members.inside)
    shown = {c.uid: set(members.of(c.show)) for o in p.options for c in o.choices}
    car = [ob for ob in points if not any(ob in obs for obs in shown.values())]
    out, always = {}, car or options.loads(p.kept).get("backfire")
    alone = len(car) == len(points)
    for o in p.options:
        has = any(ob in shown[c.uid] for c in o.choices for ob in points)
        for c in o.choices:
            hidden, mine = set(members.of(c.hide)), [ob for ob in points if ob in shown[c.uid]]
            if mine or has and not always or alone and hidden & set(car):
                out[c.uid] = [ob for ob in car + mine if ob not in hidden]
    return car, out


def shift_of(ob, members, scene, cache):
    """The change from the place of a point in the scene to its place in the mod: with Ignore locations, its tailpipe goes to the origin."""
    part = tailpipe(ob, members)
    if part is None or not scene.nfsplus.ignore_location:
        return Matrix()
    world, basis = options.world_of(part, cache), part.matrix_basis.copy()
    basis.translation = 0, 0, 0
    return world @ part.matrix_basis.inverted_safe() @ basis @ world.inverted_safe()


def entries(context, members, sections_of):
    """(the "backfire" list of the car or None, {the uid of a choice: its list}). sections_of(object): the names of its sections."""
    p, cache = context.scene.nfsplus_options, {}
    moves = any(len(c.moves) for o in p.options for c in o.choices)

    def entry(ob):
        world = shift_of(ob, members, context.scene, cache) @ options.world_of(ob, cache)
        out = {"position": options.numbers(options.to_car(world.translation))}
        turn = options.numbers(options.angles_of((world.to_3x3().normalized() @ BACK.transposed()).to_quaternion()), 2)
        if any(turn):
            out["rotation"] = turn
        part = tailpipe(ob, members)
        names = sections_of(part) if part and moves else None
        if names:  # the point moves with this section
            out["section"] = names[0]
        return out

    car, choices = lists(p, members)
    return [entry(ob) for ob in car[:MOST]] or None, {uid: [entry(ob) for ob in obs[:MOST]] for uid, obs in choices.items()}


# ---- Read manifest ------------------------------------------------------------------------------------------------------------------------------

def place_from(x):
    """The place of a point of a manifest in the frame of Blender, or None."""
    at, turn = x.get("position"), x.get("rotation") or (0, 0, 0)
    if not all(isinstance(v, (list, tuple)) and len(v) == 3 and all(isinstance(n, (int, float)) for n in v) for v in (at, turn)):
        return None
    return Matrix.LocRotScale(Vector((at[0], -at[2], at[1])), (options.rotation_of(turn).to_matrix() @ BACK).to_quaternion(), None)


def nearest(at, objects, cache):
    """The object with a vertex nearest to a point."""
    best, found = 1.0, None
    for ob in objects:
        if ob.type != "MESH" or not len(ob.data.vertices):
            continue
        m = np.array(options.world_of(ob, cache))
        box = np.array([v[:] for v in ob.bound_box]) @ m[:3, :3].T + m[:3, 3]
        if np.linalg.norm(np.maximum(np.maximum(box.min(0) - at, at - box.max(0)), 0)) > best:
            continue
        co = np.empty(len(ob.data.vertices) * 3, np.float32)
        ob.data.vertices.foreach_get("co", co)
        far = float(np.linalg.norm(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3] - at, axis=1).min())
        if far < best:
            best, found = far, ob
    return found


def is_at(x, at):
    """True when a point of a manifest is at a place (frame of Blender)."""
    return (place_from(x).translation - at).length < 2e-3


def read(context, car_list, choice_lists, match, notes):
    """The lists of a manifest into the empties. car_list: the list of the car or None. choice_lists: [(the uid of the choice, its name, its list)].
    match(section): the objects of a section. An empty of the scene gets the new place. The preview of the options must be off.
    Returns the list of the car that stays in the kept keys: a choice with a list does not use it, thus the scene cannot show it."""
    p, rest = context.scene.nfsplus_options, None
    good = lambda points: [x for x in points if isinstance(x, dict) and place_from(x)]
    choice_lists = [(uid, label, good(points)) for uid, label, points in choice_lists]
    old = lists(p, options.Members(root_of(context)))[0]
    known = [options.world_of(ob, {}).translation.copy() for ob in old]
    if car_list is not None:
        car_list = good(car_list)
        apart = any(not any(is_at(y, place_from(x).translation) for y in points) for x in car_list for _, _, points in choice_lists)
        if not car_list or apart and not old:
            rest = car_list
        if car_list and rest is None or old:
            read_list(context, 0, "The car", car_list, old, match, notes)
            known += [place_from(x).translation for x in car_list]
    for uid, label, points in choice_lists:
        members = options.Members(root_of(context))
        choice = next(c for o in p.options for c in o.choices if c.uid == uid)
        mine = points_of(members.of(choice.show))
        read_list(context, uid, label, [x for x in points if not any(is_at(x, at) for at in known)], mine, match, notes)
    return rest


def read_list(context, uid, label, points, have, match, notes):
    """The points of one list. have: its empties in the scene."""
    p, members, cache = context.scene.nfsplus_options, options.Members(root_of(context)), {}
    choice = next((c for o in p.options for c in o.choices if c.uid == uid), None)
    shown = {c.uid: set(members.of(c.show)) for o in p.options for c in o.choices}
    others = set().union(*(obs for k, obs in shown.items() if k != uid), set())
    parts = [ob for ob in (shown[uid] if uid else members.inside) if options.is_part(ob) and ob not in others]
    if len(points) != len(have):  # a new point or a removed one: the nearest places are together
        far = sorted(((place_from(x).translation - options.world_of(ob, cache).translation).length, i, k) for i, x in enumerate(points) for k, ob in enumerate(have))
        pairs = {}
        for _, i, k in far:
            if i not in pairs and k not in pairs.values():
                pairs[i] = k
        points = [points[i] for i in sorted(pairs)] + [x for i, x in enumerate(points) if i not in pairs]
        have = [have[pairs[i]] for i in sorted(pairs)] + [ob for k, ob in enumerate(have) if k not in pairs.values()]
    for x, ob in zip(points, have):
        parent = options.world_of(ob.parent, cache) @ ob.matrix_parent_inverse if ob.parent else Matrix()
        ob.matrix_basis = parent.inverted_safe() @ shift_of(ob, members, context.scene, cache).inverted_safe() @ place_from(x)
    for x in points[len(have):]:
        world, named = place_from(x), [ob for ob, _ in match(x["section"])] if x.get("section") else []
        part = nearest(np.array(world.translation), [ob for ob in parts if ob in named] or parts, cache)
        ob = new_point(context, world, part or root_of(context))
        if part:
            ob.matrix_parent_inverse = options.world_of(part, cache).inverted_safe()
            members.inside.add(ob)
            ob.matrix_basis = shift_of(ob, members, context.scene, cache).inverted_safe() @ world
        elif choice:
            choice.show.add().object = ob
    for ob in have[len(points):]:
        notes.append("%s: the manifest does not have the backfire point %s. The toolkit removed it" % (label, ob.name))
        bpy.data.objects.remove(ob)


def is_silent(context, uid):
    """True: the lists of the scene give no flames for this choice."""
    return lists(context.scene.nfsplus_options, options.Members(root_of(context)))[1].get(uid) == []


# ---- the check ------------------------------------------------------------------------------------------------------------------------------------

def check(context, add):
    p, members = context.scene.nfsplus_options, options.Members(root_of(context))
    car, choices = lists(p, members)
    kept = [options.loads(x.kept).get("backfire") is not None for x in (p, *(c for o in p.options for c in o.choices))]
    if not car and not any(choices.values()) and not any(kept):
        add("INFO", "No backfire points. The flames come out at the place of the exhaust of the proxy. See Exhaust in the panel Mounts")
    if len(car) > MOST:
        add("WARNING", "The car has %d backfire points, and the game has %d" % (len(car), MOST), car[MOST])
    having = []
    for o in p.options:
        mine = [c for c in o.choices if any(ob not in car for ob in choices.get(c.uid, ()))]
        if mine:
            having.append(o)
        for c in o.choices:
            label, points = "%s > %s" % (o.name, c.name), choices.get(c.uid)
            if points and len(points) > MOST:
                add("WARNING", "%s has %d backfire points, and the game has %d" % (label, len(points), MOST), points[MOST])
            if mine and points == []:
                add("INFO", "%s has no backfire point, thus it has no flames" % label)
    if len(having) > 1:
        add("WARNING", "The options %s have backfire points. The game uses only the points of %s" % (" and ".join(o.name for o in having), having[-1].name))


# ---- the operators and the panel --------------------------------------------------------------------------------------------------------------

def select(context, objects):
    for o in context.selected_objects:
        o.select_set(False)
    for ob in objects:
        if context.view_layer.objects.get(ob.name) is ob:
            ob.hide_set(False)
            ob.select_set(True)
            context.view_layer.objects.active = ob


class NFSPLUS_OT_add_backfire(bpy.types.Operator):
    """Put a backfire point at each open end of the selected tailpipe. In Edit Mode: at the selected edge loop. The arrow is the flame: turn it to aim the flame. The nitrous flames come from the same points"""

    bl_idname = "nfsplus.add_backfire"
    bl_label = "Add backfire points"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode in {"OBJECT", "EDIT_MESH"}

    def execute(self, context):
        context.view_layer.update()
        edit = context.mode == "EDIT_MESH"
        if not edit and not any(o.type in GEOMETRY for o in context.selected_objects):
            self.report({"ERROR"}, "Select the tailpipe first")
            return {"CANCELLED"}
        found = openings_of(context)
        if not found:
            self.report({"ERROR"}, "Select the edge loop at the end of the pipe" if edit else "The mesh has no open end of a pipe. In Edit Mode, select the edge loop at its end")
            return {"CANCELLED"}
        if edit:
            bpy.ops.object.mode_set(mode="OBJECT")
        have, out, n = points_of(context.scene.objects), [], 0
        for at, direction, pipe in found:
            old = next((ob for ob in have if not ob.nfsplus_state.hidden and (ob.matrix_world.translation - Vector(at)).length < SAME), None)
            if old is None:
                n += 1
            out.append(old or new_point(context, aimed(at, direction), pipe))
        context.view_layer.update()
        select(context, out)
        self.report({"INFO"}, "%d backfire point%s" % (n, "" if n == 1 else "s") if n else "The tailpipe already has its backfire point")
        return {"FINISHED"}


class NFSPLUS_OT_select_backfire(bpy.types.Operator):
    """Select this backfire point. Turn its arrow to aim the flame"""

    bl_idname = "nfsplus.select_backfire"
    bl_label = "Select the backfire point"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        ob = context.scene.objects.get(self.name)
        if ob is None:
            return {"CANCELLED"}
        select(context, [ob])
        return {"FINISHED"}


def draw(layout, context):
    """The section Exhaust of the panel Mounts (mounts.py)."""
    root, col = root_of(context), layout.column(align=True)
    col.operator(NFSPLUS_OT_add_backfire.bl_idname, icon="ADD")
    for ob in points_of(below(root)) if root else ():
        if not ob.nfsplus_state.hidden:
            col.operator(NFSPLUS_OT_select_backfire.bl_idname, text=label_of(ob), icon="EMPTY_SINGLE_ARROW", depress=ob.select_get()).name = ob.name


CLASSES = (NFSPLUS_OT_add_backfire, NFSPLUS_OT_select_backfire)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
