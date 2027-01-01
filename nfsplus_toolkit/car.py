# The car in the scene: the data of the mod, the proxy, and the empty <proxy>_lod0 with the objects of the car. A mod with parts for a stock car has an empty for each part under it (kits.py).
import re
from contextlib import contextmanager

import bpy

from . import proxies
from .materials import preview, slug

GEOMETRY = {"MESH", "CURVE", "SURFACE", "FONT"}


def make_id(props):
    """The id of the mod: the one that the modder typed, else car_<make>_<model>. Of parts: the start of the ids, <stock car>_<name>."""
    typed = re.sub(r"[^a-z0-9_]+", "_", props.mod_id.lower()).strip("_")
    if typed:
        return typed
    if props.kind == "PARTS":
        car, name = re.sub(r"^car_|_\d{4}$", "", props.proxy), slug(props.mod_name).lower()
        return "%s_%s" % (car, name) if car and props.mod_name.strip() else ""
    if not (props.make.strip() and props.model.strip()):
        return ""
    return "car_%s_%s" % (slug(props.make).lower(), slug(props.model).lower())


_focus = None


@contextmanager
def focus(root):
    """The export of one part: its empty is the car for all modules."""
    global _focus
    before, _focus = _focus, root
    try:
        yield
    finally:
        _focus = before


def is_kit(context):
    """The mod has parts for a stock car (kits.py), not a full car."""
    return context.scene.nfsplus.kind == "PARTS"


def root_of(context):
    """The empty of the car, or None when it is not in the scene."""
    if _focus:
        return _focus
    root = context.scene.nfsplus.root
    return root if root and context.scene.objects.get(root.name) is root else None


def below(ob):
    """All objects under an object that are in the scene. Blender keeps a deleted object while a list of the toolkit or another file part points
    to it, and the object then still counts as a child."""
    here = set(bpy.context.scene.objects)
    return [x for x in ob.children_recursive if x in here]


def is_mount(ob):
    return ob.type == "EMPTY" and ob.name.upper().startswith("MOUNT_") and len(ob.name) > 6


def is_light(ob):
    """An empty of a light source (road.py)."""
    return is_mount(ob) and re.match(r"(?i)^MOUNT_LIGHT_[^.]", ob.name) is not None


def is_backfire(ob):
    """An empty of a backfire point (exhaust.py). It is not in the FBX."""
    return is_mount(ob) and ob.name.upper().startswith("MOUNT_BACKFIRE")


def is_needle(ob):
    """An empty of a gauge needle (needles.py). It is not in the FBX."""
    return is_mount(ob) and re.match(r"(?i)^MOUNT_NEEDLE_[^.]", ob.name) is not None


def is_collision(ob):
    return ob.type in GEOMETRY and re.match(r"(?i)^collision(_[^.]+)?(\.\d+)?$", ob.name) is not None


def make_root(context):
    props = context.scene.nfsplus
    root = bpy.data.objects.new((props.proxy or "car") + "_lod0", None)
    root.empty_display_type, root.empty_display_size = "PLAIN_AXES", 0.5
    context.scene.collection.objects.link(root)
    props.root = root
    return root


def collections_on(view_layer):
    """The collections that have their check mark in the Outliner. The objects of the others are not in the view layer: they do not show, and
    select_set gives an error."""
    out, left = set(), [view_layer.layer_collection]
    while left:
        layer = left.pop()
        left += layer.children
        if not layer.exclude:
            out.add(layer.collection)
    return out


def move_to_collection(root, objects):
    """Put the objects into the collection of the empty, and only there. The Outliner then shows them under the empty. Blender keeps the
    collection of an object when only its parent changes. With the collection of the empty off, the objects stay in their collections, because
    they must stay in the 3D view."""
    on = collections_on(bpy.context.view_layer)
    homes = [c for c in root.users_collection if not c.library and c in on]
    if not homes:
        return
    for ob in objects:
        if ob.library:
            continue
        for c in ob.users_collection:
            if c not in homes and not c.library:
                c.objects.unlink(ob)
        if not any(c in homes for c in ob.users_collection):
            homes[0].objects.link(ob)


def adopt(context, ob):
    """Put an object under the car. It stays where it is."""
    root = root_of(context)
    if root is None or ob is root or ob.parent is not None:
        return
    context.view_layer.update()
    world = ob.matrix_world.copy()
    ob.parent = root
    ob.matrix_parent_inverse = root.matrix_world.inverted()
    ob.matrix_world = world
    move_to_collection(root, [ob, *below(ob)])


def bring(context, objects, root=None):
    """Put objects under the car, also from a parent that is not in the car. They stay where they are. The number of the new objects.
    root: another empty, for the part of a kit."""
    root = root or root_of(context) or make_root(context)
    context.view_layer.update()
    chosen = set(objects) - {root}
    inverse, n = root.matrix_world.inverted(), 0
    for ob in chosen:
        parent = ob.parent
        while parent and parent not in chosen and parent is not root:
            parent = parent.parent
        if parent or ob.library:  # it comes with its parent, or it is under the car already
            continue
        world = ob.matrix_world.copy()
        ob.parent, ob.parent_type, ob.matrix_parent_inverse = root, "OBJECT", inverse
        ob.matrix_world = world
        n += 1
    inside = set(below(root))
    hidden = [ob for ob in chosen if ob.hide_get()]
    move_to_collection(root, {x for ob in chosen if ob in inside for x in (ob, *below(ob))})
    for ob in chosen & inside:  # a new collection clears the selection
        if context.view_layer.objects.get(ob.name) is ob:
            ob.select_set(ob not in hidden)
    return n


# ---- the data of the mod ---------------------------------------------------------------------------------------------

def search_proxy(self, context, text):
    words = text.lower().split()
    for c in proxies.ALL:
        if (self.all_proxies or self.kind == "PARTS" or not c["missing"]) and all(w in c["name"].lower() or w in c["id"] for w in words):
            yield c["name"]


def proxy_changed(self, context):
    car = proxies.BY_NAME.get(self.proxy_name)
    self.proxy = car["id"] if car else ""
    if car:
        self.drive = "rhd" if car["rhd"] else "lhd"
    root = self.root
    if car and root and root.library is None:
        root.name = car["id"] + "_lod0"


def paint_changed(self, context):
    for mat in bpy.data.materials:
        if mat.nfsplus.type == "PAINT" and not mat.library:
            preview(mat, context)


class NFSPLUS_PG_issue(bpy.types.PropertyGroup):
    level: bpy.props.StringProperty()  # ERROR, WARNING or INFO
    text: bpy.props.StringProperty()
    object: bpy.props.PointerProperty(type=bpy.types.Object)


class NFSPLUS_PG_exception(bpy.types.PropertyGroup):
    type: bpy.props.StringProperty()  # a type of materials.TYPES. "": one material
    material: bpy.props.PointerProperty(name="Material", type=bpy.types.Material, description="The material with its own level")
    level: bpy.props.IntProperty(
        name="Level", min=0, max=10, default=5,
        description="The mesh reduction of this material. 0 keeps each triangle")


class NFSPLUS_PG_mod(bpy.types.PropertyGroup):
    # The numbers are in the .blend files: do not change them.
    kind: bpy.props.EnumProperty(name="Mod", items=[
        ("CAR", "Car", "A full car. It takes the place of a car of the game", "AUTO", 0),
        ("PARTS", "Car parts", "Parts for a car of the game: a bumper, a spoiler or a full body kit", "MOD_BUILD", 1)])
    mod_name: bpy.props.StringProperty(name="Name", description="The name of the mod in the game, for example Toyota Mark II or Nismo R-Tune")
    title: bpy.props.StringProperty(
        name="Title", description="The name in the launcher. Empty: the launcher shows the name of the mod")
    author: bpy.props.StringProperty(name="Author")
    version: bpy.props.IntProperty(name="Version", default=1, min=1, description="Raise it for each upload")
    make: bpy.props.StringProperty(name="Make", description="The brand of the car, for example Toyota")
    model: bpy.props.StringProperty(name="Model", description="The model of the car, for example Mark II (JZX100)")
    mod_id: bpy.props.StringProperty(
        name="Id", description="The name of the mod folder. Empty: from the make and the model. Do not change it after the first upload")
    thumbnail: bpy.props.StringProperty(name="Thumbnail", subtype="FILE_PATH", description="The rendered picture of the car. The export makes it 512 x 368")
    proxy: bpy.props.StringProperty()
    proxy_name: bpy.props.StringProperty(
        name="Proxy", search=search_proxy, update=proxy_changed,
        description="The car of the game that carries the mod")
    all_proxies: bpy.props.BoolProperty(
        name="Show all cars",
        description="Off: only the cars that have all materials for a car mod. On: also the cars without some of them")
    drive: bpy.props.EnumProperty(
        name="Driver side", items=[("lhd", "Left", "The driver sits on the left"), ("rhd", "Right", "The driver sits on the right")],
        description="The side of the steering wheel of your car")
    root: bpy.props.PointerProperty(
        name="Car", type=bpy.types.Object, poll=lambda self, ob: ob.type == "EMPTY" and not is_mount(ob),
        description="The empty of the car. The export takes the objects under it and nothing else")
    new_brightness: bpy.props.BoolProperty(options={"HIDDEN"})  # materials.py keep_brightness did its work in this file
    ignore_location: bpy.props.BoolProperty(
        name="Ignore locations",
        description="For a car with its parts moved apart in Blender. The export puts each object at location 0, thus the origin of "
                    "each object must be the origin of the car. The mounts and the collision keep their place")
    output: bpy.props.StringProperty(name="Folder", default="//", subtype="DIR_PATH", description="The folder that gets the zip")
    texture_size: bpy.props.EnumProperty(
        name="Largest texture", items=[(str(n), "%d x %d" % (n, n), "") for n in (512, 1024, 2048, 4096)], default="2048",
        description="The export makes larger images smaller")
    texture_format: bpy.props.EnumProperty(
        name="Textures", items=[
            ("DDS", "DDS", "The files that the game loads (BC7 with all mips)"),
            ("PNG", "PNG", "Images that you can edit. The mod editor or \"Convert images to DDS\" then makes the DDS files")],
        description="The format of the textures in the zip")
    mesh_reduction: bpy.props.IntProperty(
        name="Mesh reduction", min=0, max=10, default=5,
        description="How much detail the game version of your meshes loses. 5 looks the same as your model on the cars that we tested, 10 saves the most. "
                    "0 keeps each triangle. Your model in Blender and the FBX in the zip do not change")
    exceptions: bpy.props.CollectionProperty(type=NFSPLUS_PG_exception)  # the materials with their own mesh reduction (reduction.py)
    paint_color: bpy.props.FloatVectorProperty(
        name="Preview color", subtype="COLOR", size=3, min=0, max=1, default=(0.05, 0.12, 0.35), update=paint_changed,
        description="The color of the paint in Blender. A new car also has it when Paint is on in Car data > New car. The player can change it")
    issues: bpy.props.CollectionProperty(type=NFSPLUS_PG_issue)
    result: bpy.props.StringProperty()
    exported: bpy.props.StringProperty()  # the mesh of the last export, and what the game made of it (preview.py)
    measured: bpy.props.StringProperty()


# ---- the operators ----------------------------------------------------------------------------------------------------

class NFSPLUS_OT_add_to_car(bpy.types.Operator):
    """Move the selected objects into the empty of the car, also in the Outliner. Their place in the 3D view does not change"""

    bl_idname = "nfsplus.add_to_car"
    bl_label = "Add selected to the car"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_objects)

    def execute(self, context):
        n = bring(context, context.selected_objects)
        self.report({"INFO"}, "%d objects are now in %s" % (n, root_of(context).name))
        return {"FINISHED"}


class NFSPLUS_OT_new_car(bpy.types.Operator):
    """Make the empty of the car. Everything under it goes into the mod"""

    bl_idname = "nfsplus.new_car"
    bl_label = "New car"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and root_of(context) is None

    def execute(self, context):
        self.report({"INFO"}, "Made " + make_root(context).name)
        return {"FINISHED"}


class NFSPLUS_OT_select_car(bpy.types.Operator):
    """Select all objects of the car"""

    bl_idname = "nfsplus.select_car"
    bl_label = "Select the car"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and root_of(context) is not None

    def execute(self, context):
        root = root_of(context)
        for ob in context.view_layer.objects:
            ob.select_set(ob is root or ob in below(root))
        context.view_layer.objects.active = root
        return {"FINISHED"}


# ---- the panels -------------------------------------------------------------------------------------------------------

class Panel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "NFS+"

    def column(self):
        col = self.layout.column()
        col.use_property_split = True
        col.use_property_decorate = False
        return col


def hint(layout, data, name, text):
    """A text field that shows, while it is empty, the value that the export uses. Old Blender versions show nothing."""
    if "placeholder" in bpy.types.UILayout.bl_rna.functions["prop"].parameters:
        layout.prop(data, name, placeholder=text)
    else:
        layout.prop(data, name)


class CarPanel(Panel):
    """A panel that only a full car needs."""

    @classmethod
    def poll(cls, context):
        return not is_kit(context)


class NFSPLUS_PT_mod(Panel, bpy.types.Panel):
    bl_label = "Mod"
    bl_idname = "NFSPLUS_PT_mod"
    bl_order = 0

    def draw(self, context):
        p = context.scene.nfsplus
        row = self.layout.row()
        row.scale_y = 1.2
        row.prop(p, "kind", expand=True)
        col = self.column()
        if is_kit(context):
            for name in ("mod_name", "author", "version"):
                col.prop(p, name)
            hint(col, p, "mod_id", make_id(p))
            return
        for name in ("mod_name", "author", "version", "make", "model"):
            col.prop(p, name)
        hint(col, p, "title", p.mod_name)
        hint(col, p, "mod_id", make_id(p))
        col.prop(p, "thumbnail")


class NFSPLUS_PT_car(CarPanel, bpy.types.Panel):
    bl_label = "Car"
    bl_idname = "NFSPLUS_PT_car"
    bl_order = 1

    def draw(self, context):
        p, layout, root = context.scene.nfsplus, self.layout, root_of(context)
        row = layout.row(align=True)
        row.scale_y = 1.5
        row.operator(NFSPLUS_OT_add_to_car.bl_idname, icon="IMPORT")
        if root:
            row.operator(NFSPLUS_OT_select_car.bl_idname, text="", icon="RESTRICT_SELECT_OFF")
            inside = below(root)
            layout.label(text="%d objects, %d mounts" % (sum(o.type in GEOMETRY for o in inside), sum(is_mount(o) for o in inside)))
        car = proxies.BY_ID.get(p.proxy)
        # Closed after the first setup: the name of the proxy stays in the header.
        header, body = layout.panel("NFSPLUS_proxy", default_closed=True)
        header.label(text=car["name"] if car else "Proxy and driver side")
        if not car:
            header.label(text="", icon="ERROR")
            if not body:
                self.column().prop(p, "proxy_name", icon="VIEWZOOM")
        if body:
            self.draw_proxy(body, context, car, root)

    def draw_proxy(self, layout, context, car, root):
        p = context.scene.nfsplus
        col = layout.column()
        col.use_property_split, col.use_property_decorate = True, False
        col.prop(p, "proxy_name", icon="VIEWZOOM")
        col.prop(p, "all_proxies")
        col.row().prop(p, "drive", expand=True)
        col.prop(p, "root")
        if root is None:
            layout.operator(NFSPLUS_OT_new_car.bl_idname, icon="ADD")
        if car:
            box = layout.box().column(align=True)
            rows = [("Driver side", "right" if car["rhd"] else "left"), ("Wheelbase", "%.3f m" % car["wheelbase"]),
                    ("Track front", "%.3f m" % car["track_front"]), ("Track rear", "%.3f m" % car["track_rear"]),
                    ("Width", "%.2f m" % car["size"][0]), ("Height", "%.2f m" % car["size"][1]), ("Length", "%.2f m" % car["size"][2]),
                    ("Mass", "%.0f kg" % car["mass"]), ("Gears", str(len(car["gears"])) if car["gears"] else "not known")]
            for name, text in rows:
                split = box.split(factor=0.4)
                split.label(text=name)
                split.label(text=text)
            if car["missing"]:
                box.label(text="The proxy does not have:", icon="ERROR")
                for base in car["missing"]:
                    box.label(text="    " + (base + "..." if base.endswith("_") else base))
        elif p.proxy_name:
            layout.label(text="No proxy with this name", icon="ERROR")


CLASSES = (NFSPLUS_PG_issue, NFSPLUS_PG_exception, NFSPLUS_PG_mod, NFSPLUS_OT_add_to_car, NFSPLUS_OT_new_car, NFSPLUS_OT_select_car,
           NFSPLUS_PT_mod, NFSPLUS_PT_car)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.nfsplus = bpy.props.PointerProperty(type=NFSPLUS_PG_mod)


def unregister():
    del bpy.types.Scene.nfsplus
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
