# The mounts of interior and car mods. The panel Mounts of the toolkit.
#
# Fit the steering wheel mount: finds the axis of the steering wheel from its rim and puts the empty
# MOUNT_STEERING_WHEEL on it. The Z axis of the empty points along the column toward the driver, its Y axis to the top
# of the wheel. Object Mode: all vertices of the selected meshes. Edit Mode: the selected vertices. No selection: the
# meshes whose names start with steering_wheel_.
#
# Check the part: the packer gives a mount the part of its stock sections (steering_wheel_*) only when all their
# vertices are on one part. The check finds the vertices on another part (the strongest vertex group of parts.py) and
# selects them in Edit Mode.
#
# The fit also runs without Blender, for a test: fit_wheel(points) takes the points in the frame of Blender (Z up, the
# front of the car toward -Y, meters).

import math
import re

import numpy as np

MOUNT_NAME = "MOUNT_STEERING_WHEEL"
PREFIX = "steering_wheel_"
RIM_DEPTH = 0.123  # the face of the rims of the team steering wheel mods, from their origin (steering-wheels.md)
REAR = np.array([0.0, 1.0, 0.0])  # the export of the game: the front of the car toward -Y in Blender
UP = np.array([0.0, 0.0, 1.0])


# ---- the fit ---------------------------------------------------------------------------------------------------------

def _plane(points):
    """The centroid and the normal (the direction of the smallest spread) of the points."""
    c = points.mean(axis=0)
    _, _, vt = np.linalg.svd(points - c, full_matrices=False)
    return c, vt[2]


def _basis(n):
    """Two unit vectors that are perpendicular to n and to each other."""
    a = UP if abs(float(np.dot(UP, n))) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(a, n)
    u /= np.linalg.norm(u)
    return u, np.cross(n, u)


def _circle(points, c, n):
    """The center (3D) and the radius of the circle that fits the points in the plane through c with the normal n."""
    u, v = _basis(n)
    d = points - c
    x, y = d @ u, d @ v
    a = np.column_stack([2.0 * x, 2.0 * y, np.ones_like(x)])
    (cx, cy, k), *_ = np.linalg.lstsq(a, x * x + y * y, rcond=None)
    return c + cx * u + cy * v, math.sqrt(max(k + cx * cx + cy * cy, 0.0))


def _torus(points, c, n, radius, tube=0.015, steps=40):
    """A geometric fit of a torus (the rim: a tube about a circle) to the points, from a start (Gauss-Newton). Returns
    (center, normal, radius, tube, rms) or None."""
    u, v = _basis(n)

    def unpack(x):
        nn = n + x[3] * u + x[4] * v
        return c + x[:3], nn / np.linalg.norm(nn), x[5], x[6]

    def residuals(x):
        cc, nn, r, t = unpack(x)
        d = points - cc
        along = d @ nn
        radial = np.linalg.norm(d - np.outer(along, nn), axis=1)
        return np.sqrt((radial - r) ** 2 + along ** 2) - t

    x = np.array([0.0, 0.0, 0.0, 0.0, 0.0, radius, tube])
    r0 = residuals(x)
    for _ in range(steps):
        jac = np.empty((len(points), len(x)))
        for k in range(len(x)):
            dx = np.zeros_like(x)
            dx[k] = 1e-6
            jac[:, k] = (residuals(x + dx) - r0) / 1e-6
        step, *_ = np.linalg.lstsq(jac, -r0, rcond=None)
        x = x + step
        r0 = residuals(x)
        if np.linalg.norm(step) < 1e-9:
            break
    cc, nn, r, t = unpack(x)
    if not (0.7 * radius < r < 1.3 * radius and 0.0 < t < 0.5 * r and abs(float(np.dot(nn, n))) > 0.98):
        return None
    return cc, nn, r, t, float(np.sqrt(np.mean(r0 ** 2)))


def fit_wheel(points, place="HUB", flip=False):
    """The mount of a steering wheel from its points (N x 3, Blender frame, m). Returns a dict, or raises ValueError.

    place: "HUB" puts the mount at the back of the hub (the end of the column). "RIM" puts it RIM_DEPTH in front of the
    face of the rim (the rims of the team steering wheel mods then are where the stock rim is).
    """
    p = np.asarray(points, dtype=float).reshape(-1, 3)
    if len(p) < 12:
        raise ValueError("too few vertices (%d): select the steering wheel" % len(p))
    center, normal = _plane(p)
    rim = p
    for _ in range(3):
        d = p - center
        radial = np.linalg.norm(d - np.outer(d @ normal, normal), axis=1)
        rim = p[radial >= 0.8 * np.percentile(radial, 98)]
        if len(rim) < 12:
            raise ValueError("the rim has too few vertices (%d)" % len(rim))
        c, normal = _plane(rim)
        center, radius = _circle(rim, c, normal)
    # The rim as a torus: the spokes and the grips move the plane of the rim vertices, not the tube (the 350Z: the plane
    # fit 1.1 degrees and 6 mm off the torus, the torus 1.5 mm rms).
    tube, rms = None, None
    torus = _torus(rim, center, normal, radius)
    if torus:
        center, normal, radius, tube, rms = torus
    # The Z axis toward the driver (the rear of the car).
    z = normal if float(np.dot(normal, REAR)) >= 0.0 else -normal
    if flip:
        z = -z
    y = UP - np.dot(UP, z) * z
    if np.linalg.norm(y) < 1e-6:
        raise ValueError("the axis of the wheel is vertical")
    y /= np.linalg.norm(y)
    x = np.cross(y, z)
    d = p - center
    along = d @ z
    radial = np.linalg.norm(d - np.outer(along, z), axis=1)
    rim_along = (rim - center) @ z
    face = float(rim_along.max())
    hub = along[radial < 0.5 * radius]
    hub_back = float(hub.min()) if len(hub) else None
    if place == "HUB" and hub_back is not None:
        offset, where = hub_back, "the back of the hub"
    else:
        offset, where = face - RIM_DEPTH, "%.1f cm in front of the rim face" % (RIM_DEPTH * 100.0)
    return {
        "location": center + offset * z,
        "matrix": np.column_stack([x, y, z]),  # the columns are the axes of the empty
        "center": center,
        "radius": radius,
        "tube": tube,  # None: no torus fit (the circle of the rim vertices)
        "rim_rms": rms,
        "face": face - offset,  # the face of the rim, from the mount along Z
        "hub_back": None if hub_back is None else hub_back - offset,
        "rim_face_point": center + face * z,  # the face of the rim on the axis (SteeringWheelOrigin of the game)
        "where": where,
        "column_deg": math.degrees(math.asin(max(-1.0, min(1.0, float(z[2]))))),
        "side": "left (lhd)" if center[0] > 0.0 else "right (rhd)",
        "vertices": len(p),
        "rim_vertices": len(rim),
    }


def euler_xyz(m):
    """The XYZ Euler angles (degrees) of a rotation matrix, as Blender shows them."""
    sy = -m[2, 0]
    ry = math.asin(max(-1.0, min(1.0, sy)))
    if abs(sy) < 0.99999:
        rx = math.atan2(m[2, 1], m[2, 2])
        rz = math.atan2(m[1, 0], m[0, 0])
    else:
        rx = math.atan2(-m[1, 2], m[1, 1])
        rz = 0.0
    return tuple(math.degrees(a) for a in (rx, ry, rz))


def part_number(name):
    """The part of a vertex group PART_<n> (as the packer: the text after the last "part_"), else -1."""
    low = name.lower()
    at = low.rfind("part_")
    if at < 0:
        return -1
    digits = low[at + 5:]
    return int(digits) if re.fullmatch(r"\d{1,4}", digits) else -1


def report(r):
    loc = r["location"]
    rx, ry, rz = euler_xyz(r["matrix"])
    lines = [
        "%s at (%.4f, %.4f, %.4f) m, rotation (%.2f, %.2f, %.2f) deg" % (MOUNT_NAME, loc[0], loc[1], loc[2], rx, ry, rz),
        "the mount: %s. The rim face is %.1f cm in front of it" % (r["where"], r["face"] * 100.0),
        ("the rim: radius %.1f cm, tube %.1f cm, %d of %d vertices, %.1f mm off the torus (rms)"
         % (r["radius"] * 100.0, r["tube"] * 100.0, r["rim_vertices"], r["vertices"], r["rim_rms"] * 1000.0))
        if r["tube"] is not None
        else "the rim: radius %.1f cm, %d of %d vertices, no torus fit (the plane of the rim vertices)"
        % (r["radius"] * 100.0, r["rim_vertices"], r["vertices"]),
        "the column: %.1f deg from the horizontal, the %s side" % (r["column_deg"], r["side"]),
    ]
    if r["hub_back"] is None:
        lines.append("no hub vertices near the axis: the mount is in front of the rim face")
    f = r["rim_face_point"]
    lines.append("the rim face on the axis (game frame, SteeringWheelOrigin): (%.4f, %.4f, %.4f) m" % (f[0], f[2], -f[1]))
    return lines


# ---- Blender ---------------------------------------------------------------------------------------------------------

try:
    import bpy
    import bmesh
    from mathutils import Matrix

    from .car import adopt
except ImportError:  # the test without Blender
    bpy = None

if bpy:

    def _wheels(context):
        """The mesh objects of the steering wheel: by their name, or by their vertex group."""
        return [o for o in context.scene.objects if o.type == "MESH" and (o.name.lower().startswith(PREFIX) or "STEERING_WHEEL" in o.vertex_groups)]

    def _targets(context):
        """The mesh objects to use: the selected ones, else the ones of the steering wheel."""
        if context.mode == "EDIT_MESH":
            return [o for o in context.objects_in_mode if o.type == "MESH"]
        objs = [o for o in context.selected_objects if o.type == "MESH"]
        if not objs:
            objs = _wheels(context)
        return objs

    def _points(context, objs):
        pts = []
        for o in objs:
            mw = o.matrix_world
            if context.mode == "EDIT_MESH":
                bm = bmesh.from_edit_mesh(o.data)
                pts += [tuple(mw @ v.co) for v in bm.verts if v.select]
            else:
                pts += [tuple(mw @ v.co) for v in o.data.vertices]
        return pts

    class NFSPLUS_OT_fit_wheel_mount(bpy.types.Operator):
        """Put the empty MOUNT_STEERING_WHEEL on the axis of the steering wheel (the fit of its rim)"""

        bl_idname = "nfsplus.fit_wheel_mount"
        bl_label = "Fit the steering wheel mount"
        bl_options = {"REGISTER", "UNDO"}

        def execute(self, context):
            objs = _targets(context)
            if not objs:
                self.report({"ERROR"}, "Select the steering wheel (meshes or vertices)")
                return {"CANCELLED"}
            s = context.scene
            try:
                r = fit_wheel(_points(context, objs), s.nfsplus_mount_place, s.nfsplus_mount_flip)
            except ValueError as e:
                self.report({"ERROR"}, str(e))
                return {"CANCELLED"}
            empty = bpy.data.objects.get(MOUNT_NAME)
            if empty is None:
                empty = bpy.data.objects.new(MOUNT_NAME, None)
                empty.empty_display_type = "ARROWS"
                empty.empty_display_size = 0.15
                context.scene.collection.objects.link(empty)
                adopt(context, empty)
            m = Matrix.Identity(4)
            for i in range(3):
                for j in range(3):
                    m[i][j] = float(r["matrix"][i, j])
                m[i][3] = float(r["location"][i])
            empty.matrix_world = m
            s.nfsplus_mount_report = "\n".join(report(r))
            for line in report(r):
                print("NFS+ mounts: " + line)
            self.report({"INFO"}, report(r)[0])
            return {"FINISHED"}

    class NFSPLUS_OT_check_wheel_part(bpy.types.Operator):
        """Find the vertices of the steering wheel meshes that are not on the part of most of them, and select them"""

        bl_idname = "nfsplus.check_wheel_part"
        bl_label = "Check the part"
        bl_options = {"REGISTER", "UNDO"}

        def execute(self, context):
            if context.mode == "EDIT_MESH":
                bpy.ops.object.mode_set(mode="OBJECT")
            objs = _wheels(context)
            if not objs:
                objs = [o for o in context.selected_objects if o.type == "MESH"]
            if not objs:
                self.report({"ERROR"}, "No mesh steering_wheel_*: select the steering wheel meshes")
                return {"CANCELLED"}
            from .parts import Moving, of_proxy
            moving = Moving(of_proxy(context), objs)
            parts = {}  # object name -> the part of each vertex
            count = {}
            for o in objs:
                group_part = {g.index: moving.part(g.name) or 0 for g in o.vertex_groups}
                per = []
                for v in o.data.vertices:
                    best, part = -1.0, 0
                    for g in v.groups:
                        p = group_part.get(g.group, -1)
                        if p >= 0 and g.weight > best:
                            best, part = g.weight, p
                    per.append(part)
                    count[part] = count.get(part, 0) + 1
                parts[o.name] = per
            main = max(count, key=count.get)
            lines = ["the part of the steering wheel: %d (%d vertices)" % (main, count[main])]
            stray = 0
            for o in objs:
                other = {}
                for p in parts[o.name]:
                    if p != main:
                        other[p] = other.get(p, 0) + 1
                for p, n in sorted(other.items()):
                    lines.append("%s: %d vertices on part %d" % (o.name, n, p))
                    stray += n
            if main == 0:
                lines.append("warning: part 0 does not move. Use Steering wheel in the panel Moving parts")
            for line in lines:
                print("NFS+ mounts: " + line)
            context.scene.nfsplus_mount_report = "\n".join(lines)
            if not stray:
                self.report({"INFO"}, "All %d vertices are on part %d" % (count[main], main))
                return {"FINISHED"}
            # Edit Mode with the stray vertices selected (P > Selection moves them into a mesh of their own).
            for o in context.selected_objects:
                o.select_set(False)
            for o in objs:
                o.select_set(True)
            context.view_layer.objects.active = objs[0]
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_mode(type="VERT")
            for o in objs:
                bm = bmesh.from_edit_mesh(o.data)
                per = parts[o.name]
                for f in bm.faces:
                    f.select = False
                for e in bm.edges:
                    e.select = False
                for v in bm.verts:
                    v.select = per[v.index] != main
                bm.select_flush_mode()
                bmesh.update_edit_mesh(o.data)
            self.report({"WARNING"}, "%d vertices are not on part %d: they are selected" % (stray, main))
            return {"FINISHED"}

    class NFSPLUS_PT_mounts(bpy.types.Panel):
        bl_label = "Mounts"
        bl_idname = "NFSPLUS_PT_mounts"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "NFS+"
        bl_options = {"DEFAULT_CLOSED"}
        bl_order = 5

        def draw(self, context):
            from . import exhaust, interior, needles, road
            header, body = self.layout.panel("NFSPLUS_mounts_lights")
            header.label(text="Lights")
            if body:
                road.draw(body, context)
            header, body = self.layout.panel("NFSPLUS_mounts_exhaust")
            header.label(text="Exhaust")
            if body:
                exhaust.draw(body, context)
            header, body = self.layout.panel("NFSPLUS_mounts_needles", default_closed=True)
            header.label(text="Gauge needles")
            if body:
                needles.draw(body, context)
            header, body = self.layout.panel("NFSPLUS_mounts_interior", default_closed=True)
            header.label(text="Interior mods")
            if body:
                interior.draw(body, context)
            header, body = self.layout.panel("NFSPLUS_mounts_wheel", default_closed=True)
            header.label(text="Steering wheel")
            if body:
                self.draw_wheel(body, context.scene)

        @staticmethod
        def draw_wheel(layout, s):
            col = layout.column(align=True)
            col.prop(s, "nfsplus_mount_place", text="")
            col.prop(s, "nfsplus_mount_flip")
            col.operator(NFSPLUS_OT_fit_wheel_mount.bl_idname)
            col.operator(NFSPLUS_OT_check_wheel_part.bl_idname)
            empty = s.objects.get(MOUNT_NAME)
            if empty:
                layout.prop(empty.nfsplus_place, "fits")
            if s.nfsplus_mount_report:
                box = layout.box()
                for line in s.nfsplus_mount_report.split("\n"):
                    box.label(text=line)

    _classes = (NFSPLUS_OT_fit_wheel_mount, NFSPLUS_OT_check_wheel_part, NFSPLUS_PT_mounts)

    def register():
        bpy.types.Scene.nfsplus_mount_place = bpy.props.EnumProperty(
            name="Place",
            items=[
                ("HUB", "Back of the hub", "The end of the column: where the hub of the stock steering wheel ends"),
                ("RIM", "12.3 cm in front of the rim", "The rims of the team steering wheel mods go where the stock rim is"),
            ],
            default="HUB",
        )
        bpy.types.Scene.nfsplus_mount_flip = bpy.props.BoolProperty(
            name="Flip Z", description="The car faces +Y in this file: turn the Z axis of the mount", default=False
        )
        bpy.types.Scene.nfsplus_mount_report = bpy.props.StringProperty(default="")
        for c in _classes:
            bpy.utils.register_class(c)

    def unregister():
        for c in reversed(_classes):
            bpy.utils.unregister_class(c)
        del bpy.types.Scene.nfsplus_mount_place
        del bpy.types.Scene.nfsplus_mount_flip
        del bpy.types.Scene.nfsplus_mount_report
