# The collision of the car: the objects COLLISION and COLLISION_<NAME>, a hull of few vertices
# around the model, and the checks of the packer (at most 256 vertices, inside the size of the car).
import re

import bmesh
import bpy
import numpy as np
from mathutils import Matrix

from . import guides, options
from .car import adopt, is_collision, move_to_collection, root_of
from .cardata import SubPanel, proxy_of

MOST = 256  # the most vertices of a hull
FLOOR = 0.13  # the hulls of the game end 0.12 to 0.14 m above the origin
OUTSIDE = 0.05  # the tolerance of the packer for the size of the car


def piece_name(ob):
    """"" for COLLISION, "WING" for COLLISION_WING.001."""
    return ob.name.split(".")[0].upper().removeprefix("COLLISION").removeprefix("_")


def pieces(context):
    """{the name of a piece: its objects}, the base first."""
    out = {}
    for ob in sorted(options.Members(root_of(context)).inside, key=lambda ob: ob.name):
        if is_collision(ob):
            out.setdefault(piece_name(ob), []).append(ob)
    return dict(sorted(out.items()))


def choices_with(context, objects):
    """The choices that have one of the objects in Show."""
    p, members, wanted = context.scene.nfsplus_options, options.Members(root_of(context)), set(objects)
    return [(o, c) for o in p.options for c in o.choices if wanted & set(members.of(c.show))]


# ---- the hull ----------------------------------------------------------------------------------------------------------------------------

def hull_mesh(points):
    """A bmesh with the convex hull of the points."""
    bm = bmesh.new()
    for p in points:
        bm.verts.new(p)
    out = bmesh.ops.convex_hull(bm, input=list(bm.verts), use_existing_faces=False)
    away = {v for key in ("geom_interior", "geom_unused") for v in out[key] if isinstance(v, bmesh.types.BMVert)}
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if v in away or not v.link_faces], context="VERTS")
    bm.normal_update()
    return bm


def planes_of(bm):
    n = np.array([f.normal[:] for f in bm.faces], np.float32)
    at = np.array([f.verts[0].co[:] for f in bm.faces], np.float32)
    return n, (n * at).sum(1)


def simple_hull(points, most):
    """At most `most` of the points, so that their hull is near the hull of all points. Also the largest distance (m) that stays outside.
    A model on both sides of the car gets the same vertices on both sides."""
    points = np.unique(np.round(points.astype(np.float32), 3), axis=0)
    even = abs(float(points[:, 0].min() + points[:, 0].max())) < 0.1
    if even:
        points = np.unique(np.concatenate([points, points * np.array((-1, 1, 1), np.float32)]), axis=0)
    corners = vertices_of(points).astype(np.float32)  # the point farthest from a plane is always one of these. A car has about 2000
    points = corners if len(corners) else points
    chosen = []

    def add(p):
        for q in (p, p * np.array((-1, 1, 1), np.float32)) if even else (p,):
            if not any(np.abs(q - c).max() < 0.002 for c in chosen):
                chosen.append(q)

    for d in [(x, y, z) for x in (1, -1) for y in (1, -1) for z in (1, -1)] + [(0, 1, 0), (0, -1, 0), (0, 0, 1)]:
        if len(chosen) + 2 <= max(most, 8):
            add(points[np.argmax(points @ np.array(d, np.float32))])
    rest, far = points, 0.0
    while True:
        bm = hull_mesh(chosen)
        n, c = planes_of(bm)
        bm.free()
        if not len(n):
            return None, 0.0
        out = np.concatenate([(part @ n.T - c).max(1) for part in np.array_split(rest, max(1, len(rest) // 200000))])
        rest, out = rest[out > 0.0005], out[out > 0.0005]
        far = float(out.max()) if len(out) else 0.0
        if far < 0.005 or len(chosen) + (2 if even else 1) > most:
            return np.array(chosen), far
        before = len(chosen)
        add(rest[np.argmax(out)])
        if len(chosen) == before:
            return np.array(chosen), far


def vertices_of(points):
    """The vertices of the hull of the points, as the packer counts them (0.01 mm)."""
    bm = hull_mesh(np.unique(np.round(points, 5), axis=0))
    out = np.array([v.co[:] for v in bm.verts]) if len(bm.faces) else np.empty((0, 3))
    bm.free()
    return out


# ---- the operators -----------------------------------------------------------------------------------------------------------------------

def put_piece(context, name, points):
    """The object of a piece with a new mesh. An object with this name keeps its place in the lists of the options."""
    full, root = "COLLISION" + ("_" + name if name else ""), root_of(context)
    old = pieces(context).get(name, [])
    bm = hull_mesh(points)
    me = bpy.data.meshes.new(full)
    bm.to_mesh(me)
    bm.free()
    if old:
        ob, before = old[0], old[0].data
        ob.data = me
        if before.users == 0:
            bpy.data.meshes.remove(before)
        for more in old[1:]:
            bpy.data.objects.remove(more)
    else:
        ob = bpy.data.objects.new(full, me)
        context.scene.collection.objects.link(ob)
        adopt(context, ob)
    move_to_collection(root, [ob])
    ob.parent, ob.matrix_parent_inverse, ob.matrix_basis = root, root.matrix_world.inverted(), Matrix()
    ob.display_type, ob.hide_render = "WIRE", True
    ob.hide_set(False)
    return ob


class HullOperator:
    bl_options = {"REGISTER", "UNDO"}

    most: bpy.props.IntProperty(name="Vertices", min=8, max=MOST, default=40, description="The most vertices of the hull. The cars of the game have 21 to 37")
    floor: bpy.props.FloatProperty(name="Lowest point", min=-0.5, max=1, default=FLOOR, subtype="DISTANCE", unit="LENGTH",
                                   description="The hull does not go below this height. The cars of the game have 0.12 to 0.14 m")

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and root_of(context) is not None

    def make(self, context, name, points):
        if len(points) < 4:
            self.report({"ERROR"}, "There are no visible parts")
            return None
        points[:, 2] = np.maximum(points[:, 2], self.floor)
        chosen, far = simple_hull(points, self.most)
        if chosen is None:
            self.report({"ERROR"}, "The parts are flat. A hull needs a volume")
            return None
        ob = put_piece(context, name, chosen)
        self.report({"INFO"}, "%s: %d vertices, the model is at most %.0f mm outside" % (ob.name, len(ob.data.vertices), far * 1000))
        return ob


class NFSPLUS_OT_hull_base(HullOperator, bpy.types.Operator):
    """Make the hull COLLISION around the parts of the car that show now. Hide a high wing first: give it a piece of its own"""

    bl_idname = "nfsplus.hull_base"
    bl_label = "Collision of the car"

    def execute(self, context):
        return {"FINISHED"} if self.make(context, "", guides.car_points(context)) else {"CANCELLED"}


class NFSPLUS_OT_hull_piece(HullOperator, bpy.types.Operator):
    """Make a piece of the collision around the selected objects, for example a wing or wide fenders. The car gets one hull around all its pieces"""

    bl_idname = "nfsplus.hull_piece"
    bl_label = "Piece from the selected"

    name: bpy.props.StringProperty(name="Name", description="The name of the piece, for example WING")
    only: bpy.props.BoolProperty(name="Only for this choice", default=True, description="Put the piece into Show of the choice. Off: the piece is always on")

    @classmethod
    def poll(cls, context):
        return super().poll(context) and any(options.is_part(ob) for ob in context.selected_objects)

    def invoke(self, context, event):
        ob = next(ob for ob in context.selected_objects if options.is_part(ob))
        self.name = re.sub(r"\W+", "_", ob.name.split(".")[0]).strip("_").upper()[:24]
        return context.window_manager.invoke_props_dialog(self)

    def draw(self, context):
        col = self.layout.column()
        col.use_property_split = True
        col.prop(self, "name")
        col.prop(self, "most")
        o, c = self.choice(context)
        if c:
            col.prop(self, "only", text="Only for %s > %s" % (o.name or "?", c.name or "?"))

    @staticmethod
    def choice(context):
        """The choice of the active option, when it shows one of the selected objects."""
        members, chosen = options.Members(root_of(context)), set(context.selected_objects)
        return next(((o, c) for o, c in options.picked(context.scene.nfsplus_options) if c and chosen & set(members.of(c.show))), (None, None))

    def execute(self, context):
        name = re.sub(r"[^A-Z0-9_]+", "_", self.name.upper()).strip("_")
        if not name:
            self.report({"ERROR"}, "The piece needs a name")
            return {"CANCELLED"}
        _, choice = self.choice(context)
        with guides.alone(context):
            points = guides.points_of(context, [ob for ob in context.selected_objects if options.is_part(ob)], context.scene.nfsplus.ignore_location)
        ob = self.make(context, name, points)
        if ob is None:
            return {"CANCELLED"}
        if self.only and choice and not any(r.object is ob for r in choice.show):
            choice.show.add().object = ob
        return {"FINISHED"}


class NFSPLUS_OT_show_collision(bpy.types.Operator):
    """Show or hide the collision objects"""

    bl_idname = "nfsplus.show_collision"
    bl_label = "Show the collision"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obs = [ob for list_ in pieces(context).values() for ob in list_ if context.view_layer.objects.get(ob.name) is ob]
        hide = any(not ob.hide_get() for ob in obs)
        for ob in obs:
            ob.hide_set(hide)
        return {"FINISHED"}


# ---- the checks --------------------------------------------------------------------------------------------------------------------------

def check(context, add):
    """The checks of the packer: the hull of the base, and the hull with the pieces of each choice."""
    found, car = pieces(context), proxy_of(context.scene)
    if not car:
        return
    if not found:
        add("WARNING", "The car has no collision, thus it gets the one of the proxy. Use Collision of the car in the panel Car data")
        return
    d, points = context.scene.nfsplus_data, {}
    with guides.alone(context):
        for name, obs in found.items():
            points[name] = guides.points_of(context, obs)
    used = {name: choices_with(context, obs) for name, obs in found.items() if name}
    always = [name for name in found if not used.get(name)]
    sets = [("The collision", always)]
    for o in context.scene.nfsplus_options.options:
        for c in o.choices:
            own = [name for name, with_it in used.items() if any(x.uid == c.uid for _, x in with_it)]
            if own:
                sets.append(("%s > %s: the collision" % (o.name, c.name), always + own))
    too_many = False
    for label, names in sets:
        if not names:
            continue
        hull = vertices_of(np.concatenate([points[n] for n in names]))
        ob = found[names[-1]][0]
        if len(hull) < 4:
            add("WARNING", "%s is flat. It needs a volume" % label, ob)
            continue
        if len(hull) > MOST and not too_many:  # the choices then also have too many
            too_many = names is always
            add("WARNING", "%s has %d vertices, and the addon takes at most %d. Make the pieces again with fewer vertices" % (label, len(hull), MOST), ob)
        wide, long = np.abs(hull[:, 0]).max() - d.size[0] / 2, np.abs(hull[:, 1]).max() - d.size[2] / 2
        if max(wide, long) > OUTSIDE:
            add("WARNING", "%s goes %.2f m over the %s of the car (Car data > Chassis). Other cars go into the car there. Center the car, or make the size larger"
                % (label, max(wide, long), "width" if wide > long else "length"), ob)


# ---- the panel ---------------------------------------------------------------------------------------------------------------------------

class NFSPLUS_PT_data_collision(SubPanel, bpy.types.Panel):
    bl_label = "Collision"
    bl_idname = "NFSPLUS_PT_data_collision"
    bl_order = 4

    def draw(self, context):
        layout, found = self.layout, pieces(context) if root_of(context) else {}
        row = layout.row(align=True)
        row.operator(NFSPLUS_OT_hull_base.bl_idname, icon="MESH_CUBE")
        hidden = found and all(ob.hide_get() for list_ in found.values() for ob in list_)
        if found:
            row.operator(NFSPLUS_OT_show_collision.bl_idname, text="", icon="HIDE_ON" if hidden else "HIDE_OFF")
        layout.operator(NFSPLUS_OT_hull_piece.bl_idname, icon="ADD")
        col = layout.column(align=True)
        for name, obs in found.items():
            with_it = choices_with(context, obs)
            line = col.split(factor=0.45)
            line.label(text=name or "The car", icon="MESH_CUBE")
            line.label(text="%d vertices, %s" % (sum(len(ob.data.vertices) for ob in obs if ob.type == "MESH"),
                                                  with_it[0][1].name + (" and %d more" % (len(with_it) - 1) if len(with_it) > 1 else "") if with_it else "always"))


CLASSES = (NFSPLUS_OT_hull_base, NFSPLUS_OT_hull_piece, NFSPLUS_OT_show_collision, NFSPLUS_PT_data_collision)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
