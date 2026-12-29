# The parts for a car of the game: a bumper, a spoiler or a full body kit.
#
# Each part is an empty under the empty of the mod, and it knows its slot in the garage. The objects under it are the part. The export writes
# one mod for each part, thus the player can mix the parts of two kits. The rules are those of the addon: a part replaces the mesh of the car that has the key of its slot in its name.
import re
from collections import namedtuple

import bpy
import numpy as np

from . import proxies
from .car import GEOMETRY, Panel, below, bring, collections_on, hint, is_collision, is_kit, is_mount, make_id, make_root, root_of

NONE = "NONE"
# mesh: the word of the slot in the mesh names of a car (data/proxies.json "meshes"). under: the other stock meshes of the slot, which stay when
# the part comes: (their name in the panel, their words).
Slot = namedtuple("Slot", "id label key mesh under", defaults=(None,))
SLOTS = [
    Slot("bumper_front", "Front bumper", "_bumperf_", "bumperf", ("bumper chassis", ("bumperchassisf",))),
    Slot("grille", "Grille", "_grille_", "grille"),
    Slot("bumper_rear", "Rear bumper", "_bumperr_", "bumperr", ("bumper chassis", ("bumperchassisr",))),
    Slot("fender_front", "Front fenders", "_fendersf_", "fenderfl", ("fender chassis", ("fenderschassisf",))),
    Slot("fender_rear", "Rear fenders", "_fendersr_", "fendersr", ("fender chassis", ("fenderschassisr",))),
    Slot("skirts", "Side skirts", "_skirts_", "skirts"),
    Slot("hood", "Hood", "_hood_", "hood"),
    Slot("boot", "Boot", "_boot_", "boot"),
    Slot("spoiler", "Spoiler", "_spoiler_", "spoiler", ("spoiler base", ("chassisspoiler", "spoilerpartb", "spoilerpartc"))),
    Slot("roof", "Roof", "_roof_", "roof"),
    Slot("mirrors", "Mirrors", "_mirrors_", "mirrorl", ("mirror bases", ("mirrorbasel", "mirrorbaser"))),
    Slot("canard_front", "Front canards", "_canardsf_", "canardsf"),
    Slot("canard_rear", "Rear canards", "_canardsr_", "canardsr"),
    Slot("splitter", "Splitter", "_splitter_", "splitter"),
    Slot("diffuser", "Diffuser", "_diffuser_", "diffuser"),
    Slot("exhaust_tips", "Exhaust", "_exhausts_", "exhausts"),
    Slot("headlights", "Headlights", "_headlights_", "headlights", ("pop-up lights", ("animatedheadlightl", "animatedheadlightr", "animatedheadlights"))),
    Slot("taillights", "Taillights", "_taillights_", "taillights"),
]
BY_ID = {s.id: s for s in SLOTS}
# The place of a slot in the list is its number in the .blend files: do not change the order.
ITEMS = [(s.id, s.label, "Everything under this empty is the part %s" % s.label, i + 1) for i, s in enumerate(SLOTS)]
WAY_OUT = 0.35  # m: how far a part can go over the box of the stock car


class NFSPLUS_PG_part(bpy.types.PropertyGroup):
    """The part that an empty is."""
    slot: bpy.props.EnumProperty(name="Slot", items=[(NONE, "No part", "", 0)] + ITEMS, default=NONE)
    hide: bpy.props.BoolProperty(
        name="Hide", description="The stock car has another mesh behind this part. On: it goes away with your part. Use it when your part has its own, "
                                 "or when the stock one shows through")
    mod_id: bpy.props.StringProperty(
        name="Id", description="The name of the mod folder of this part. Empty: from the id in the panel Mod. Do not change it after the first upload")
    # Read manifest: the keys of the manifest that the toolkit has no fields for, and its folder.
    kept: bpy.props.StringProperty()
    kept_part: bpy.props.StringProperty()
    source: bpy.props.StringProperty()


def slot_of(ob):
    return BY_ID.get(ob.nfsplus_part.slot) if ob.type == "EMPTY" else None


def parts_of(context):
    """The empties of the parts, in the order of the garage."""
    root = context.scene.nfsplus.root
    if root is None or context.scene.objects.get(root.name) is not root:
        return []
    order = {s.id: i for i, s in enumerate(SLOTS)}
    found = [ob for ob in below(root) if slot_of(ob)]
    return sorted(found, key=lambda ob: (order[ob.nfsplus_part.slot], ob.name))


def part_with(context, slot):
    return next((ob for ob in parts_of(context) if ob.nfsplus_part.slot == slot), None)


def meshes_of(part):
    return [ob for ob in below(part) if ob.type in GEOMETRY and not is_collision(ob)]


def loose(context):
    """The meshes of the kit that are in no part."""
    parts, root = parts_of(context), root_of(context)
    inside = {ob for part in parts for ob in below(part)}
    return [ob for ob in below(root) if ob.type in GEOMETRY and ob not in inside] if root else []


def car_of(context):
    return proxies.BY_ID.get(context.scene.nfsplus.proxy)


def under_of(part, car):
    """(name, the words) of the other stock meshes of the slot that the car has, or None."""
    under = slot_of(part).under
    words = [w for w in under[1] if w in car["meshes"]] if under and car else []
    return (under[0], words) if words else None


def make_part(context, slot):
    root = root_of(context) or make_root(context)
    part = bpy.data.objects.new(BY_ID[slot].label, None)
    part.empty_display_type, part.empty_display_size, part.nfsplus_part.slot = "PLAIN_AXES", 0.3, slot
    on = collections_on(context.view_layer)
    home = next((c for c in root.users_collection if not c.library and c in on), context.scene.collection)
    home.objects.link(part)
    part.parent = root
    return part


# ---- the export ---------------------------------------------------------------------------------------------------------------------------

def id_of(context, part, typed=True):
    """The id of the mod of a part: the one that the modder typed, else <the id of the kit>_<the key of the slot>."""
    own = re.sub(r"[^a-z0-9_]+", "_", part.nfsplus_part.mod_id.lower()).strip("_") if typed else ""
    base = make_id(context.scene.nfsplus)
    return own or ("%s_%s" % (base, slot_of(part).key.strip("_")) if base else "")


def mesh_of(part, mod_id):
    """The name of the mesh. The mod editor finds a lamp, which needs another layout, by the key of its slot in this name."""
    slot = slot_of(part)
    return mod_id if slot.id not in {"headlights", "taillights"} or slot.id in mod_id else "%s_%s" % (mod_id, slot.id)


def title_of(context, part):
    return "%s - %s" % (context.scene.nfsplus.mod_name.strip(), slot_of(part).label)


def entries_of(context, part, mesh, sections):
    """The "parts" of the manifest."""
    slot, under = slot_of(part), under_of(part, car_of(context)) if part.nfsplus_part.hide else None
    out = [{"slot": slot.id, "replace": slot.key, "mesh": mesh, "materials": sections}]
    return out + [{"slot": slot.id, "replace": "_%s_" % w, "hide": True} for w in (under[1] if under else ())]


# ---- Read manifest ------------------------------------------------------------------------------------------------------------------------

def slot_in(data):
    """(the slot, the entry of its mesh) of the manifest of a part mod, or None when it has no part or more than one."""
    meshes = [x for x in data.get("parts") or [] if not x.get("hide")]
    if len(meshes) != 1:
        return None
    text = str(meshes[0].get("replace")).lower()  # it counts more than "slot", which only selects the place in the garage
    slot = next((s for s in SLOTS if s.key.strip("_") in text), None) or BY_ID.get(meshes[0].get("slot"))
    return (slot, meshes[0]) if slot else None


def take_manifest(context, part, data):
    """The fields of the kit and of a part from a manifest. Returns the notes."""
    p, q, slot, notes = context.scene.nfsplus, part.nfsplus_part, slot_of(part), []
    car = proxies.BY_ID.get((data.get("cars") or [""])[0])
    if car:
        p.proxy_name = car["name"]
    for name, key in (("mod_name", "name"), ("author", "author")):
        if data.get(key):
            setattr(p, name, data[key])
    p.version = max(p.version, int(data.get("version") or 1))  # all parts of a kit have one version
    mod_id, end = str(data.get("id") or ""), "_" + slot.key.strip("_")
    if mod_id.endswith(end) and (not p.mod_id or not any(x is not part and meshes_of(x) for x in parts_of(context))):
        p.mod_id = mod_id[:-len(end)]
    q.mod_id = "" if mod_id == id_of(context, part, typed=False) else mod_id
    hidden = [str(x.get("replace")).strip("_").lower() for x in data.get("parts") or [] if x.get("hide")]
    known = slot.under[1] if slot.under else ()
    q.hide = any(w in known for w in hidden)
    others = [w for w in hidden if w not in known]
    if others:
        notes.append("the next export does not hide these stock meshes: " + ", ".join(others))
    return notes


# ---- the checks ---------------------------------------------------------------------------------------------------------------------------

def check(context, add, check_meshes):
    """The checks of the parts. check_meshes(meshes, add): the checks that a car also has. It gives (materials, [(object, low, high)])."""
    p, car, parts, seen = context.scene.nfsplus, car_of(context), parts_of(context), {}
    if not car:
        add("ERROR", "Select the stock car")
    if not parts:
        add("ERROR", "The mod has no parts. Select the objects of a part and press Add selected as")
    ids = {part: id_of(context, part) for part in parts}
    for part in parts:
        slot, meshes = slot_of(part), meshes_of(part)
        name = slot.label
        other = next((x for x in parts if ids[x] == ids[part] and slot_of(x) is not slot), None)
        if other:
            add("ERROR", "The part %s has the same id as the part %s" % (name, slot_of(other).label), part)
        if slot.id in seen:
            add("ERROR", "Two empties are the part %s: %s and %s. Put the objects under one of them" % (name, seen[slot.id].name, part.name), part)
        seen.setdefault(slot.id, part)
        if not meshes:
            add("ERROR", "The part %s has no objects" % name, part)
            continue
        used, boxes = check_meshes(meshes, add)
        check_place(p, car, name, part, boxes, add)
        check_wrap(meshes, add)
        for ob in below(part):
            if is_mount(ob) or is_collision(ob):
                add("WARNING", "%s is not in the mod: a part has no mounts and no collision" % ob.name, ob)
    free = loose(context)
    if free:
        add("WARNING", "%d objects are in no part, thus they are not in the mod: %s" % (len(free), ", ".join(ob.name for ob in free[:4])), free[0])


def check_place(p, car, name, part, boxes, add):
    """The part must be near the stock car. The origin of the car is about its center on the ground."""
    if not car or not boxes:
        return
    low, high = np.min([b[1] for b in boxes], 0), np.max([b[2] for b in boxes], 0)
    size = high - low
    if size.max() < 0.05 or size.max() > 1.5 * car["size"][2]:
        add("WARNING", "The part %s is %.2f m long. Check the scale" % (name, size.max()), boxes[0][0])
    elif np.maximum(low, -high).max() > max(car["size"][2] / 2 + WAY_OUT, 1):
        add("WARNING", "The part %s is not at its place on the car. The origin of the scene is the origin of the car" % name, boxes[0][0])


def check_wrap(meshes, add):
    """A stock part has the wrap of the player with UVChannel2 and MaskUv. The packer makes no MaskUv for a part."""
    from . import livery
    wrong = []
    for ob in meshes:
        if ob.type != "MESH" or not any(livery.kind_of(s.material) == 1 for s in ob.material_slots):
            continue
        names = {l.name.lower() for l in ob.data.uv_layers}
        if not {"uvchannel2", "maskuv"} <= names:
            wrong.append(ob)
    if wrong:
        add("WARNING", "%s has paint, but it does not have the UV maps UVChannel2 and MaskUv of the stock part. The wrap of the player can be wrong on it"
            % (wrong[0].name if len(wrong) == 1 else "%s and %d more" % (wrong[0].name, len(wrong) - 1)), wrong[0])


# ---- the operators -----------------------------------------------------------------------------------------------------------------------------

class NFSPLUS_OT_part_add(bpy.types.Operator):
    """Put the selected objects into a part, also in the Outliner. Their place in the 3D view does not change"""

    bl_idname = "nfsplus.part_add"
    bl_label = "Add selected as"
    bl_options = {"REGISTER", "UNDO"}

    slot: bpy.props.EnumProperty(name="Part", items=ITEMS)

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT" and bool(context.selected_objects)

    def execute(self, context):
        root = root_of(context)
        chosen = [ob for ob in context.selected_objects if ob is not root and not slot_of(ob)]
        if not any(ob.type in GEOMETRY for top in chosen for ob in (top, *below(top))):
            self.report({"ERROR"}, "Select the objects of the part")
            return {"CANCELLED"}
        part = part_with(context, self.slot) or make_part(context, self.slot)
        n = bring(context, chosen, part)
        self.report({"INFO"}, "%d objects are now in %s" % (n, part.name))
        return {"FINISHED"}


class NFSPLUS_OT_part_remove(bpy.types.Operator):
    """Remove the part from the mod. Its objects stay in the scene"""

    bl_idname = "nfsplus.part_remove"
    bl_label = "Remove the part"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        part = context.scene.objects.get(self.name)
        if part is None or not slot_of(part):
            return {"CANCELLED"}
        context.view_layer.update()
        for ob in list(part.children):
            world = ob.matrix_world.copy()
            ob.parent = part.parent
            ob.matrix_parent_inverse = part.parent.matrix_world.inverted() if part.parent else part.matrix_world.inverted()
            ob.matrix_world = world
        bpy.data.objects.remove(part)
        return {"FINISHED"}


class NFSPLUS_OT_part_select(bpy.types.Operator):
    """Select the objects of the part"""

    bl_idname = "nfsplus.part_select"
    bl_label = "Select the part"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty()  # empty: the objects in no part

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        part = context.scene.objects.get(self.name) if self.name else None
        chosen = set(meshes_of(part) if part else loose(context))
        for ob in context.view_layer.objects:
            ob.select_set(ob in chosen)
        shown = context.selected_objects
        if shown:
            context.view_layer.objects.active = shown[0]
        return {"FINISHED"}


# ---- the panel ---------------------------------------------------------------------------------------------------------------------------------

class NFSPLUS_PT_kit(Panel, bpy.types.Panel):
    bl_label = "Car parts"
    bl_idname = "NFSPLUS_PT_kit"
    bl_order = 1

    @classmethod
    def poll(cls, context):
        return is_kit(context)

    def draw(self, context):
        p, layout, car, parts = context.scene.nfsplus, self.layout, car_of(context), parts_of(context)
        self.column().prop(p, "proxy_name", text="Stock car", icon="VIEWZOOM")
        if p.proxy_name and not car:
            layout.label(text="No car with this name", icon="ERROR")
        row = layout.row()
        row.scale_y = 1.5
        row.operator_menu_enum(NFSPLUS_OT_part_add.bl_idname, "slot", text="Add selected as", icon="IMPORT")
        active, taken = context.object, set()
        for part in parts:
            self.draw_part(layout, part, car, active, taken)
        free = loose(context)
        if free:
            row = layout.row()
            row.label(text="%d objects in no part" % len(free), icon="ERROR")
            row.operator(NFSPLUS_OT_part_select.bl_idname, text="", icon="RESTRICT_SELECT_OFF").name = ""

    @staticmethod
    def draw_part(layout, part, car, active, taken):
        slot, meshes = slot_of(part), meshes_of(part)
        header, body = layout.panel("NFSPLUS_part_" + part.name, default_closed=True)
        header.label(text=slot.label, icon="LAYER_ACTIVE" if active is part or active in meshes else "LAYER_USED")
        sub = header.row(align=True)
        sub.alignment = "RIGHT"
        sub.alert = not meshes or slot.id in taken
        sub.label(text=str(len(meshes)))
        sub.operator(NFSPLUS_OT_part_select.bl_idname, text="", icon="RESTRICT_SELECT_OFF", emboss=False).name = part.name
        taken.add(slot.id)
        if not body:
            return
        body.operator(NFSPLUS_OT_part_add.bl_idname, text="Add selected", icon="IMPORT").slot = slot.id
        under = under_of(part, car)
        if under:
            body.prop(part.nfsplus_part, "hide", text="Hide the stock %s" % under[0])
        if car and slot.mesh not in car["meshes"]:
            body.label(text="The stock car does not have this part", icon="INFO")
        if part.nfsplus_part.kept or part.nfsplus_part.kept_part:
            body.label(text="With values from its manifest", icon="FILE_TEXT")
        col = body.column()
        col.use_property_split, col.use_property_decorate = True, False
        hint(col, part.nfsplus_part, "mod_id", id_of(bpy.context, part))
        body.operator(NFSPLUS_OT_part_remove.bl_idname, icon="X").name = part.name


CLASSES = (NFSPLUS_PG_part, NFSPLUS_OT_part_add, NFSPLUS_OT_part_remove, NFSPLUS_OT_part_select, NFSPLUS_PT_kit)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Object.nfsplus_part = bpy.props.PointerProperty(type=NFSPLUS_PG_part)


def unregister():
    del bpy.types.Object.nfsplus_part
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
