# The guides of the car data: the wheels, the size and the origin in the 3D view, the buttons
# that measure the model, and the view through the chase camera.
import math
from contextlib import contextmanager

import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import cardata, options
from .cardata import POINTS, VIEWS, proxy_of, tire_size, to_blender, to_car
from .car import root_of

CAMERA = "NFS+ chase camera"
FIELD_OF_VIEW = math.radians(70)  # the horizontal angle of the game at rest


# ---- the points of the model -------------------------------------------------------------------------------------------------------------

@contextmanager
def alone(context):
    """The scene with no preview of the options, as the export sees it."""
    context.view_layer.update()
    with options.suspended(context):
        yield


def shown_parts(context):
    """The parts of the car with the selected choices."""
    members = options.Members(root_of(context))
    hidden = options.resolve(context.scene.nfsplus_options, members)[0]
    return [ob for ob in members.inside if options.is_part(ob) and ob not in hidden]


def points_of(context, objects, at_origin=False):
    """The vertices of the objects at their place in the car, with their modifiers."""
    from .export import Workspace, copies
    out = [np.empty((0, 3), np.float32)]
    with Workspace() as work, copies(work, objects, at_origin) as pairs:
        for _, ev in pairs:
            me = ev.to_mesh()
            if me and len(me.vertices):
                co = np.empty(len(me.vertices) * 3, np.float32)
                me.vertices.foreach_get("co", co)
                m = np.array(ev.matrix_world, np.float32)
                out.append(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
            ev.to_mesh_clear()
    return np.concatenate(out)


def car_points(context):
    with alone(context):
        return points_of(context, shown_parts(context), context.scene.nfsplus.ignore_location)


def size_of(points):
    """(the width, the height, the length, the y of the middle). The mirrors and the wings are high on the car, thus the lower part gives
    the width, the length and the middle."""
    top = float(points[:, 2].max())
    low = points[points[:, 2] < top * 0.55]
    (x0, y0, _), (x1, y1, _) = (f(low if len(low) else points).tolist() for f in (lambda v: v.min(0), lambda v: v.max(0)))
    return x1 - x0, top, y1 - y0, (y0 + y1) / 2


def wheels_of(points):
    """(the front axle, the rear axle), each (the x of the wheel center, y, the diameter, the width), of the points of the wheels.
    None: the points are not a front and a rear wheel."""
    y = points[:, 1]
    if not len(points) or np.ptp(y) < 1.0:
        return None
    out = []
    for end in (y < (y.min() + y.max()) / 2, y >= (y.min() + y.max()) / 2):
        found = []
        for side in (points[:, 0] > 0, points[:, 0] < 0):
            w = points[end & side]
            if len(w) > 7:
                lo, hi = w.min(0), w.max(0)
                found.append((abs(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, max(hi[1] - lo[1], hi[2] - lo[2]), hi[0] - lo[0], abs((hi[1] - lo[1]) / (hi[2] - lo[2] + 1e-6) - 1)))
        if not found or max(f[4] for f in found) > 0.2:  # a wheel is as long as it is high
            return None
        out.append(tuple(float(np.mean([f[k] for f in found])) for k in range(4)))
    return out


# ---- the lines in the 3D view ------------------------------------------------------------------------------------------------------------

def lines(scene):
    """The guides: [(the color, the ends of the lines)]."""
    d, wheels, box = scene.nfsplus_data, [], []
    car = proxy_of(scene)
    if not car:
        return []
    front = -d.front_axle
    for axle, y in (("front", front), ("rear", front + d.wheelbase)):
        diameter, width = tire_size(d, axle)[0], cardata.drawn_width(d, axle)
        # The track of the game has the tire of the proxy in it.
        center = (getattr(d, "track_" + axle) - car["tires"][axle == "rear"][0]) / 2
        r, n = diameter / 2, 32
        ring = [(math.sin(2 * math.pi * i / n) * r, -math.cos(2 * math.pi * i / n) * r) for i in range(n + 1)]
        lean = math.radians(cardata.camber(d, axle))  # negative: the top leans in
        for side in (-1, 1):
            place = lambda x, a: (side * (center + x * math.cos(lean) + a[1] * math.sin(lean)), y + a[0], r + a[1] * math.cos(lean) - x * math.sin(lean))
            for x in (-width / 2, width / 2):
                for a, b in zip(ring, ring[1:]):
                    wheels += [place(x, a), place(x, b)]
            for a in ring[:-1:4]:
                wheels += [place(-width / 2, a), place(width / 2, a)]
        wheels += [(-center, y, r), (center, y, r)]
    w, h, l = d.size[0] / 2, d.size[1], d.size[2] / 2
    corners = [(x, y, z) for x in (-w, w) for y in (-l, l) for z in (0, h)]
    for i, a in enumerate(corners):
        box += [v for k in (1, 2, 4) if not i & k for v in (a, corners[i | k])]
    origin = [(-0.15, 0, 0), (0.15, 0, 0), (0, 0.15, 0), (0, -0.6, 0), (0, -0.6, 0), (-0.08, -0.5, 0), (0, -0.6, 0), (0.08, -0.5, 0), (0, 0, 0), (0, 0, 0.15)]
    return [((1.0, 1.0, 1.0, 0.9), wheels), ((0.55, 0.55, 0.55, 0.9), box), ((1.0, 0.75, 0.2, 1.0), origin)]


def draw():
    import gpu
    from gpu_extras.batch import batch_for_shader
    context = bpy.context
    if not context.scene.nfsplus_data.guides or not context.space_data.overlay.show_overlays:
        return
    shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
    shader.bind()
    shader.uniform_float("viewportSize", gpu.state.viewport_get()[2:])
    shader.uniform_float("lineWidth", 1.5 * context.preferences.system.pixel_size)
    gpu.state.blend_set("ALPHA")
    for color, ends in lines(context.scene):
        shader.uniform_float("color", color)
        batch_for_shader(shader, "LINES", {"pos": ends}).draw(shader)
    gpu.state.blend_set("NONE")


def refresh(context):
    place_camera(context.scene)
    for window in context.window_manager.windows if context.window_manager else ():
        for area in window.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


# ---- the chase camera --------------------------------------------------------------------------------------------------------------------

def place_camera(scene):
    ob = scene.objects.get(CAMERA)
    if ob and ob.get("view") in VIEWS:
        d, view = scene.nfsplus_data, ob["view"]
        place, target = Vector(getattr(d, view + "_rest")), Vector(getattr(d, view + "_look_at"))
        ob.matrix_world = Matrix.Translation(place) @ (target - place).to_track_quat("-Z", "Y").to_matrix().to_4x4()


def looking(context):
    """The view that the 3D view shows now, or None."""
    ob, space = context.scene.objects.get(CAMERA), context.space_data
    if ob and space and space.type == "VIEW_3D" and space.camera is ob and space.region_3d.view_perspective == "CAMERA":
        return ob.get("view")


class NFSPLUS_OT_camera_view(bpy.types.Operator):
    """Look at the car as the chase camera of the game does while the car stands. Click again to go back"""

    bl_idname = "nfsplus.camera_view"
    bl_label = "Look through the chase camera"
    bl_options = {"REGISTER", "INTERNAL"}

    view: bpy.props.StringProperty(options={"HIDDEN"})

    def execute(self, context):
        scene, space, now = context.scene, context.space_data, looking(context)
        ob = scene.objects.get(CAMERA)
        in_view = space and space.type == "VIEW_3D"
        if now == self.view:
            space.region_3d.view_perspective = "PERSP"
            space.use_local_camera = False
            data = ob.data
            bpy.data.objects.remove(ob)
            bpy.data.cameras.remove(data)
            return {"FINISHED"}
        if ob is None:
            data = bpy.data.cameras.new(CAMERA)
            data.sensor_fit, data.angle, data.clip_start = "HORIZONTAL", FIELD_OF_VIEW, 0.05
            ob = bpy.data.objects.new(CAMERA, data)
            ob.hide_render = ob.hide_select = True
            scene.collection.objects.link(ob)
        ob["view"] = self.view
        place_camera(scene)
        if in_view:
            space.use_local_camera, space.camera = True, ob
            space.region_3d.view_perspective = "CAMERA"
        return {"FINISHED"}


class NFSPLUS_OT_fit_camera(bpy.types.Operator):
    """Move the camera points of the proxy for the size of your car: a longer car gets a camera farther behind, a higher car a higher one"""

    bl_idname = "nfsplus.fit_camera"
    bl_label = "Fit the camera to the size"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        d, car = context.scene.nfsplus_data, proxy_of(context.scene)
        if not car["camera"]:
            self.report({"WARNING"}, "The camera points of this proxy are not known")
            return {"CANCELLED"}
        up, back = d.size[1] - car["size"][1], (d.size[2] - car["size"][2]) / 2
        for view, points in car["camera"].items():
            for n in POINTS:
                x, y, z = to_blender(points[n])
                setattr(d, "%s_%s" % (view, n), (x, y + (back if n == "rest" else 0), z + (up if n != "pivot" else 0)))
        self.report({"INFO"}, "The camera is %.2f m farther behind and %.2f m higher than on the proxy" % (back, up))
        return {"FINISHED"}


# ---- the measures ------------------------------------------------------------------------------------------------------------------------

class NFSPLUS_OT_fit_wheels(bpy.types.Operator):
    """Select the four wheels of your model. This sets the wheelbase, the front axle and the track"""

    bl_idname = "nfsplus.fit_wheels"
    bl_label = "Fit to the selected wheels"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and any(ob.type == "MESH" for ob in context.selected_objects)

    def execute(self, context):
        d, car = context.scene.nfsplus_data, proxy_of(context.scene)
        context.view_layer.update()
        found = wheels_of(points_of(context, [ob for ob in context.selected_objects if ob.type == "MESH"]))
        if not found:
            self.report({"ERROR"}, "The selected objects are not the front and the rear wheels")
            return {"CANCELLED"}
        front, rear = found
        if not front[1] < 0 < rear[1]:
            self.report({"ERROR"}, "The origin is not between the axles. Center the car first")
            return {"CANCELLED"}
        d.front_axle, d.wheelbase = round(-front[1], 4), round(rear[1] - front[1], 4)
        d.track_front, d.track_rear = (round(2 * w[0] + t[0], 4) for w, t in zip(found, car["tires"]))
        d.wheels_seen, d.guides = (front[2], front[3]), True
        self.report({"INFO"}, "Wheelbase %.3f m, wheels %.3f m high and %.0f mm wide" % (d.wheelbase, front[2], front[3] * 1000))
        return {"FINISHED"}


class NFSPLUS_OT_fit_size(bpy.types.Operator):
    """Set the width, the height and the length from the parts of the car that show now, without the mirrors and the wings"""

    bl_idname = "nfsplus.fit_size"
    bl_label = "Size from the car"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and root_of(context) is not None

    def execute(self, context):
        points = car_points(context)
        if not len(points):
            self.report({"ERROR"}, "The car has no visible parts")
            return {"CANCELLED"}
        *size, middle = size_of(points)
        d = context.scene.nfsplus_data
        d.size, d.guides = [round(v, 3) for v in size], True
        if abs(middle) > 0.05:
            self.report({"WARNING"}, "The car is %.2f m away from the origin. Use Center the car first" % abs(middle))
        return {"FINISHED"}


class NFSPLUS_OT_center_car(bpy.types.Operator):
    """Move the car along its length, so that its middle is at the origin, as on the cars of the game. The mounts, the collision, the axles and the camera move with it"""

    bl_idname = "nfsplus.center_car"
    bl_label = "Center the car"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and root_of(context) is not None

    def execute(self, context):
        points = car_points(context)
        if not len(points):
            self.report({"ERROR"}, "The car has no visible parts")
            return {"CANCELLED"}
        by = -size_of(points)[3]
        if abs(by) < 0.001:
            self.report({"INFO"}, "The car is in the center")
            return {"FINISHED"}
        with alone(context):
            shared = move_car(context, Vector((0, by, 0)))
        text = "The car moved by %.3f m to the %s" % (abs(by), "rear" if by > 0 else "front")
        if shared:
            text += ". %d meshes got their own copy" % shared
        self.report({"INFO"}, text)
        return {"FINISHED"}


def move_car(context, by):
    """Move everything under the empty. With Ignore locations the place of a part is in its mesh, thus the mesh moves."""
    scene, root, shared = context.scene, root_of(context), 0
    d, chosen, ignore = scene.nfsplus_data, scene.nfsplus_options, scene.nfsplus.ignore_location
    in_mesh, by_place, open_ = [], [], [root]
    while open_:
        for child in open_.pop().children:
            if scene.objects.get(child.name) is not child:  # a deleted object (car.below)
                continue
            if ignore and options.is_part(child):
                in_mesh.append(child)
                open_.append(child)
            else:  # the objects under it move with it
                by_place.append(child)
    groups = {}  # the objects that share a mesh with the same rotation
    for ob in in_mesh:
        turn = ob.matrix_world.to_3x3()
        groups.setdefault((ob.data, tuple(round(v, 5) for r in turn for v in r)), (turn, []))[1].append(ob)
    for (data, _), (turn, obs) in groups.items():
        if data.users - data.use_fake_user > len(obs):  # another object uses it: with another rotation, or outside of the car
            data, shared = data.copy(), shared + 1
            for ob in obs:
                ob.data = data
        data.transform(Matrix.Translation(turn.inverted_safe() @ by), shape_keys=True)
    for ob in by_place:
        frame = ob.matrix_world @ ob.matrix_basis.inverted_safe()  # the space of its location
        ob.location += frame.to_3x3().inverted_safe() @ by
    for o in chosen.options:
        for c in o.choices:
            for m in c.moves:
                m.pivot = Vector(m.pivot) + by
    if d.front_axle_on:
        d.front_axle -= by.y
    for view in VIEWS:
        for n in POINTS:
            key = "%s_%s" % (view, n)
            if getattr(d, key + "_on"):
                setattr(d, key, Vector(getattr(d, key)) + by)
    move_kept(chosen, by)
    context.view_layer.update()
    return shared


def move_kept(chosen, by):
    """The backfire points of a manifest that has no fields here."""
    import json
    change = to_car(by)
    for owner in [chosen] + [x for o in chosen.options for x in (o, *o.choices)]:
        kept = options.loads(owner.kept)
        points = [x for x in kept.get("backfire") or [] if isinstance(x, dict) and len(x.get("position") or ()) == 3]
        for x in points:
            x["position"] = [round(a + b, 4) for a, b in zip(x["position"], change)]
        if points:
            owner.kept = json.dumps(kept)


CLASSES = (NFSPLUS_OT_camera_view, NFSPLUS_OT_fit_camera, NFSPLUS_OT_fit_wheels, NFSPLUS_OT_fit_size, NFSPLUS_OT_center_car)
_handle = None


def register():
    global _handle
    for c in CLASSES:
        bpy.utils.register_class(c)
    if not bpy.app.background:
        _handle = bpy.types.SpaceView3D.draw_handler_add(draw, (), "WINDOW", "POST_VIEW")


def unregister():
    global _handle
    if _handle:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, "WINDOW")
        _handle = None
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
