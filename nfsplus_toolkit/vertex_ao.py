# Bakes ambient occlusion (AO) into a color attribute of the selected meshes (default VColor1). The panel Vertex AO of the
# toolkit.
#
# Cycles bakes the AO straight into a temporary color attribute (the bake target Color Attributes). The tool needs no
# UVs and no images. Then it writes the RGB of the target attribute. The alpha stays, because the packer reads the light
# group from the alpha of VColor1.
#
# The RGB is a mix of two colors: the dark color where the AO is 0, the light color where the AO is 1. The mix uses the
# stored values (sRGB), thus with black and white each byte is the AO value. The stock interiors (M_Interior_Max) have
# such gray AO in VColor1. The opaque shader reads AO there too (R: for the reflections, G: for all light,
# meshes.md 15.54). The car paint has its AO in G, and R selects a trim (15.41): the export makes both from a gray AO.
#
# Cycles bakes each face corner with its own noise. The tool gives one mean value to the corners of a vertex that have
# the same normal. The packer makes one game vertex from corners with equal attributes, thus the AO adds no game vertices.
# Blur (steps) then blurs the AO on each mesh, as the Blur brush of Vertex Paint. The blur goes over hard edges, and
# all corners of a vertex get one value.
#
# Levels (Black, Midtones, White) then change the AO as the Levels of Photoshop. Example: White 0.7 makes all areas with
# an AO of 0.7 or more white, thus the flat areas become white and the dark stays in the corners.
#
# The bake keeps the raw AO in the Float attribute nfsplus_ao_raw. Blur, Levels and the two colors make the target
# colors from it again at each change, without a new bake. They change only the selected meshes.
#
# The objects that block the AO rays: the objects that Cycles renders. The eye icon does not stop a render, thus
# "Only visible objects" removes from the bake the objects that the viewport does not show. The objects with an ignore
# word in their name (default: glass) do not block the rays, but they get their own AO.
#
# The AO distance is the length of the rays. Cycles keeps it in World > light_settings.distance (10 m by default). Inside
# a closed car body, 10 m makes all rays hit something, thus the result is black. The tool sets its own distance for the
# bake and then puts back all settings that it changed.

import time

import numpy as np

TEMP_NAME = "_nfsplus_ao"
RAW_NAME = "nfsplus_ao_raw"  # The raw AO of each corner (Float, Face Corner). The FBX export does not write it.


def levels(ao, black, white, midtones):
    """The Levels of Photoshop: black and white points (0 to 1) and midtones (gamma, 1 = no change).

    An AO at the black point or below becomes 0. An AO at the white point or above becomes 1. Midtones above 1 make the
    values between them lighter.
    """
    t = np.clip((ao - black) / max(white - black, 1e-4), 0.0, 1.0)
    return t if midtones == 1.0 else t ** (1.0 / midtones)


def ignore_words(text):
    """The comma-separated words of the Ignore field, in lower case."""
    return [w.strip().lower() for w in text.split(",") if w.strip()]


def mix_colors(ao, dark, light, rgba):
    """Writes the mix of dark and light by the AO (0 to 1) into the RGB of rgba (n x 4). The alpha stays."""
    ao = np.clip(ao, 0.0, 1.0)[:, None]
    rgba[:, :3] = np.asarray(dark) + (np.asarray(light) - np.asarray(dark)) * ao
    return rgba


def merge_corners(ao, corner_verts, corner_normals, min_dot=0.999):
    """The mean AO of the corners that have the same vertex and the same normal.

    Cycles bakes each corner with its own noise. The packer makes one game vertex from the corners with equal
    attributes (mesh_pack.cpp, index_of). Different colors on one vertex thus give more game vertices. After this
    merge, only hard edges (different normals) keep different values, and the packer splits these vertices anyway.
    """
    order = np.argsort(corner_verts, kind="stable")
    verts = corner_verts[order]
    starts = np.flatnonzero(np.r_[True, verts[1:] != verts[:-1]])
    sizes = np.diff(np.r_[starts, len(order)])
    group = np.repeat(np.arange(len(starts)), sizes)  # the group of each sorted corner
    count = sizes[group]  # the size of the group of each sorted corner
    first = np.repeat(np.arange(len(order)), count)  # each sorted corner, once for each corner of its group
    offset = np.arange(len(first)) - np.repeat(np.cumsum(count) - count, count)
    second = starts[group[first]] + offset  # the other corners of the group
    i, j = order[first], order[second]
    same = np.einsum("ij,ij->i", corner_normals[i], corner_normals[j]) >= min_dot
    sums = np.bincount(i[same], weights=ao[j[same]], minlength=len(ao))
    counts = np.bincount(i[same], minlength=len(ao))
    return sums / np.maximum(counts, 1)


def blur_corners(ao, corner_verts, loop_starts, loop_totals, steps):
    """Blurs the AO over the surface, as the Blur brush of Vertex Paint does.

    Each step mixes each corner with the two next corners of its face, then gives one mean value to all corners of a
    vertex. The blur thus also goes over hard edges.
    """
    face = np.repeat(np.arange(len(loop_starts)), loop_totals)
    start, total = loop_starts[face], loop_totals[face]
    local = np.arange(len(ao)) - start
    after = start + (local + 1) % total
    before = start + (local - 1) % total
    vertex_count = int(corner_verts.max()) + 1 if len(corner_verts) else 0
    for _ in range(steps):
        ao = (ao + ao[after] + ao[before]) / 3.0
        ao = corners_to_points(ao, corner_verts, vertex_count)[corner_verts]
    return ao


def corners_to_points(ao, corner_verts, vertex_count):
    """The mean AO of the corners of each vertex."""
    sums = np.bincount(corner_verts, weights=ao, minlength=vertex_count)
    counts = np.bincount(corner_verts, minlength=vertex_count)
    return sums / np.maximum(counts, 1)


try:
    import bpy
except ImportError:
    bpy = None

if bpy is not None:

    def apply_mesh(me, props):
        """Makes the target colors of a mesh from its raw AO: blur, levels, then the mix of the two colors.

        Returns False when the mesh has no raw AO (no bake yet) or the target name is not a color attribute.
        """
        raw = me.attributes.get(RAW_NAME)
        name = props.attribute.strip()
        if raw is None or raw.domain != 'CORNER' or not name:
            return False
        if name in me.attributes and name not in me.color_attributes:
            return False
        ao = np.empty(len(me.loops), np.float32)
        raw.data.foreach_get("value", ao)
        corner_verts = np.empty(len(me.loops), np.int32)
        me.loops.foreach_get("vertex_index", corner_verts)
        if props.blur > 0:
            loop_starts = np.empty(len(me.polygons), np.int32)
            loop_totals = np.empty(len(me.polygons), np.int32)
            me.polygons.foreach_get("loop_start", loop_starts)
            me.polygons.foreach_get("loop_total", loop_totals)
            ao = blur_corners(ao, corner_verts, loop_starts, loop_totals, props.blur)
        else:
            normals = np.empty(len(me.loops) * 3, np.float32)
            me.corner_normals.foreach_get("vector", normals)
            ao = merge_corners(ao, corner_verts, normals.reshape(-1, 3))
        ao = levels(ao, props.black, props.white, props.midtones)

        attrs = me.color_attributes
        target = attrs.get(name)
        created = target is None
        if created:
            target = attrs.new(name, 'BYTE_COLOR', 'CORNER')
        if target.domain == 'POINT':
            ao = corners_to_points(ao, corner_verts, len(me.vertices))
        rgba = np.empty(len(target.data) * 4, np.float32)
        target.data.foreach_get("color_srgb", rgba)
        rgba = rgba.reshape(-1, 4)
        if created:
            rgba[:, 3] = 1.0
        mix_colors(ao, props.dark, props.light, rgba)
        target.data.foreach_set("color_srgb", rgba.ravel())
        me.update()
        return True

    def baked_meshes(context):
        """The meshes of the selected objects that have a raw AO, each mesh once."""
        meshes = []
        for o in context.selected_objects:
            if o.type == 'MESH' and not o.data.library and RAW_NAME in o.data.attributes and o.data not in meshes:
                meshes.append(o.data)
        return meshes

    def live_update(props, context):
        """A change of Blur, Levels or a color: new colors for the selected baked meshes, without a new bake."""
        for me in baked_meshes(context):
            apply_mesh(me, props)

    class NFSPLUS_PG_vertex_ao(bpy.types.PropertyGroup):
        attribute: bpy.props.StringProperty(
            name="Attribute", default="VColor1",
            description="The color attribute that gets the AO. A mesh without it gets a new one (Face Corner, Byte "
                        "Color, alpha 1)")
        distance: bpy.props.FloatProperty(
            name="Distance", default=0.3, min=0.001, soft_max=2.0, subtype='DISTANCE', unit='LENGTH',
            description="The length of the AO rays. A longer ray finds more occlusion, thus the result is darker")
        samples: bpy.props.IntProperty(
            name="Samples", default=128, min=1, soft_max=1024, max=16384,
            description="The number of AO rays for each corner. More samples give less noise and a longer bake")
        blur: bpy.props.IntProperty(
            name="Blur", default=2, min=0, soft_max=20, max=200, update=live_update,
            description="The number of blur steps after the bake, on each mesh. Each step mixes each vertex with its "
                        "neighbors, as the Blur brush of Vertex Paint. 0: no blur")
        black: bpy.props.FloatProperty(
            name="Black", default=0.0, min=0.0, max=1.0, subtype='FACTOR', update=live_update,
            description="Levels: an AO at this value or below gets the dark color")
        midtones: bpy.props.FloatProperty(
            name="Midtones", default=1.0, min=0.1, max=10.0, update=live_update,
            description="Levels: the gamma of the values between Black and White. Above 1: lighter, below 1: darker")
        white: bpy.props.FloatProperty(
            name="White", default=1.0, min=0.0, max=1.0, subtype='FACTOR', update=live_update,
            description="Levels: an AO at this value or above gets the light color. Lower it to make the open, flat "
                        "areas white and keep the dark only in the corners")
        only_visible: bpy.props.BoolProperty(
            name="Only visible objects", default=True,
            description="Only the objects that the viewport shows block the AO rays. Off: all objects that Cycles "
                        "renders block the rays, also the objects with the eye icon off")
        ignore: bpy.props.StringProperty(
            name="Ignore", default="glass",
            description="Objects with one of these words in their name do not block the AO rays. Separate the words "
                        "with commas. Upper case and lower case are the same")
        dark: bpy.props.FloatVectorProperty(
            name="Dark", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(0.0, 0.0, 0.0),
            update=live_update, description="The color where the AO is 0 (all rays blocked)")
        light: bpy.props.FloatVectorProperty(
            name="Light", subtype='COLOR_GAMMA', size=3, min=0.0, max=1.0, default=(1.0, 1.0, 1.0),
            update=live_update,
            description="The color where the AO is 1 (no ray blocked)")

    class NFSPLUS_OT_bake_vertex_ao(bpy.types.Operator):
        bl_idname = "nfsplus.bake_vertex_ao"
        bl_label = "Bake AO"
        bl_description = "Bake the AO of the selected meshes into the RGB of the color attribute. The alpha stays"
        bl_options = {'REGISTER', 'UNDO'}

        @classmethod
        def poll(cls, context):
            return context.mode == 'OBJECT' and any(o.type == 'MESH' for o in context.selected_objects)

        def execute(self, context):
            scene = context.scene
            props = scene.nfsplus_vertex_ao
            if not hasattr(scene, "cycles"):
                self.report({'ERROR'}, "The bake needs Cycles. Enable the add-on Cycles Render Engine")
                return {'CANCELLED'}
            name = props.attribute.strip()
            if not name:
                self.report({'ERROR'}, "Type the name of the color attribute")
                return {'CANCELLED'}

            targets, meshes, skipped = [], set(), []
            for o in context.selected_objects:
                if o.type != 'MESH':
                    continue
                me = o.data
                if o.library or me.library:
                    skipped.append(f"{o.name} (linked)")
                elif me in meshes:
                    skipped.append(f"{o.name} (shares its mesh)")
                elif name in me.attributes and name not in me.color_attributes:
                    skipped.append(f"{o.name} ({name} is not a color attribute)")
                elif not me.polygons:
                    skipped.append(f"{o.name} (no faces)")
                else:
                    targets.append(o)
                    meshes.add(me)
            if not targets:
                self.report({'ERROR'}, "No mesh to bake. Skipped: " + ", ".join(skipped))
                return {'CANCELLED'}

            words = ignore_words(props.ignore)
            render = scene.render
            cycles = scene.cycles
            saved_scene = (render.engine, cycles.samples, cycles.use_denoising)
            selection = list(context.selected_objects)
            active = context.view_layer.objects.active
            temp_world = None
            world = scene.world
            if world is None:
                temp_world = bpy.data.worlds.new(TEMP_NAME)
                scene.world = temp_world
                world = temp_world
            saved_distance = world.light_settings.distance
            saved_hide_render = {}
            saved_shadow = {}
            saved_colors = {}
            start = time.time()
            try:
                # Set the occluders.
                for o in scene.objects:
                    if o.library:
                        continue
                    if o in targets:
                        hide = False
                    elif props.only_visible and not o.visible_get():
                        hide = True
                    else:
                        hide = o.hide_render
                    if hide != o.hide_render:
                        saved_hide_render[o] = o.hide_render
                        o.hide_render = hide
                    if words and any(w in o.name.lower() for w in words) and o.visible_shadow:
                        saved_shadow[o] = True
                        o.visible_shadow = False

                # Cycles bakes into the active color attribute of each mesh.
                for o in targets:
                    attrs = o.data.color_attributes
                    saved_colors[o.data] = (attrs.active_color_name, attrs.default_color_name)
                    old = attrs.get(TEMP_NAME)
                    if old is not None:
                        attrs.remove(old)
                    attrs.active_color = attrs.new(TEMP_NAME, 'FLOAT_COLOR', 'CORNER')

                render.engine = 'CYCLES'
                cycles.samples = props.samples
                cycles.use_denoising = False
                world.light_settings.distance = props.distance
                for o in context.view_layer.objects:
                    o.select_set(o in targets)
                context.view_layer.objects.active = targets[0]
                bpy.ops.object.bake(type='AO', target='VERTEX_COLORS', use_selected_to_active=False)

                for o in targets:
                    me = o.data
                    temp = me.color_attributes[TEMP_NAME]
                    ao = np.empty(len(temp.data) * 4, np.float32)
                    temp.data.foreach_get("color", ao)
                    raw = me.attributes.get(RAW_NAME)
                    if raw is not None:
                        me.attributes.remove(raw)
                    raw = me.attributes.new(RAW_NAME, 'FLOAT', 'CORNER')
                    raw.data.foreach_set("value", ao[0::4])  # The AO bake writes the same value into R, G and B.
                    apply_mesh(me, props)
            except RuntimeError as error:
                self.report({'ERROR'}, f"The bake failed: {error}")
                return {'CANCELLED'}
            finally:
                for o, hide in saved_hide_render.items():
                    o.hide_render = hide
                for o in saved_shadow:
                    o.visible_shadow = True
                for me, (active_name, default_name) in saved_colors.items():
                    attrs = me.color_attributes
                    temp = attrs.get(TEMP_NAME)
                    if temp is not None:
                        attrs.remove(temp)
                    # Show the result: the target becomes the active color attribute.
                    if name in attrs:
                        attrs.active_color_name = name
                    elif active_name in attrs:
                        attrs.active_color_name = active_name
                    if default_name and default_name in attrs:
                        attrs.default_color_name = default_name
                render.engine, cycles.samples, cycles.use_denoising = saved_scene
                world.light_settings.distance = saved_distance
                if temp_world is not None:
                    scene.world = None
                    bpy.data.worlds.remove(temp_world)
                for o in context.view_layer.objects:
                    o.select_set(o in selection)
                context.view_layer.objects.active = active

            message = f"Baked AO into {name} of {len(targets)} meshes in {time.time() - start:.1f} s"
            if skipped:
                message += ". Skipped: " + ", ".join(skipped)
            self.report({'WARNING'} if skipped else {'INFO'}, message)
            return {'FINISHED'}

    class NFSPLUS_OT_apply_vertex_ao(bpy.types.Operator):
        bl_idname = "nfsplus.apply_vertex_ao"
        bl_label = "Apply"
        bl_description = ("Make the colors of the selected baked meshes again from their raw AO, with the current "
                          "Blur, Levels and colors. No new bake")
        bl_options = {'REGISTER', 'UNDO'}

        @classmethod
        def poll(cls, context):
            return context.mode == 'OBJECT' and bool(baked_meshes(context))

        def execute(self, context):
            props = context.scene.nfsplus_vertex_ao
            done = sum(apply_mesh(me, props) for me in baked_meshes(context))
            self.report({'INFO'}, f"Applied to {done} meshes")
            return {'FINISHED'}

    class NFSPLUS_PT_vertex_ao(bpy.types.Panel):
        bl_label = "Vertex AO"
        bl_idname = "NFSPLUS_PT_vertex_ao"
        bl_space_type = 'VIEW_3D'
        bl_region_type = 'UI'
        bl_category = "NFS+"
        bl_options = {'DEFAULT_CLOSED'}
        bl_order = 11

        def draw(self, context):
            props = context.scene.nfsplus_vertex_ao
            layout = self.layout
            col = layout.column()
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(props, "attribute")
            col.prop(props, "distance")
            col.prop(props, "samples")
            col.prop(props, "only_visible")
            col.prop(props, "ignore")
            count = sum(1 for o in context.selected_objects if o.type == 'MESH')
            layout.operator(NFSPLUS_OT_bake_vertex_ao.bl_idname, text=f"Bake AO ({count} meshes)", icon='RENDER_STILL')

            box = layout.box()
            baked = len(baked_meshes(context))
            box.label(text=f"Look: changes update {baked} baked meshes", icon='MOD_SMOOTH')
            col = box.column()
            col.use_property_split = True
            col.use_property_decorate = False
            col.prop(props, "blur")
            col.prop(props, "black")
            col.prop(props, "midtones")
            col.prop(props, "white")
            col.prop(props, "dark")
            col.prop(props, "light")
            box.operator(NFSPLUS_OT_apply_vertex_ao.bl_idname, text=f"Apply ({baked} meshes)")

    CLASSES = (NFSPLUS_PG_vertex_ao, NFSPLUS_OT_bake_vertex_ao, NFSPLUS_OT_apply_vertex_ao, NFSPLUS_PT_vertex_ao)

    def register():
        for c in CLASSES:
            bpy.utils.register_class(c)
        bpy.types.Scene.nfsplus_vertex_ao = bpy.props.PointerProperty(type=NFSPLUS_PG_vertex_ao)

    def unregister():
        del bpy.types.Scene.nfsplus_vertex_ao
        for c in reversed(CLASSES):
            bpy.utils.unregister_class(c)
