# Open part mods: the folder of a mod (manifest.json, FBX, textures) comes into the file as a part with its materials, and Read manifest gives
# it the rest.
import glob
import json
import os
import re

import bpy
import numpy as np

from . import export, kits, looks, manifest, materials, options, palette, proxies, swatches
from .car import GEOMETRY, bring, focus, is_kit, root_of

FAR = 0.3 / 16  # how far a point of UVChannel1 can be from the center of its swatch


class Stop(Exception):
    pass


def read_json(path):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        raise Stop("Blender cannot read the manifest: %s" % e)
    return data if isinstance(data, dict) else {}


def mods_in(folder):
    """[(the folder of a mod, its manifest)]: the folder itself, or the folders in it. Only the part mods."""
    own = os.path.join(folder, "manifest.json")
    paths = [own] if os.path.isfile(own) else sorted(glob.glob(os.path.join(glob.escape(folder), "*", "manifest.json")))
    if not paths:
        raise Stop("There is no manifest.json in this folder, and none in the folders in it")
    found = [(os.path.dirname(x), read_json(x)) for x in paths]
    out = [x for x in found if x[1].get("category") == "parts"]
    if not out:
        raise Stop("This is not a part mod. The toolkit can open only car parts")
    return out


def fbx_of(folder, data):
    """The FBX of a mod: the name of its mesh, else the only one in the folder."""
    found = kits.slot_in(data)
    mesh = os.path.splitext(os.path.basename(str(found[1].get("mesh"))))[0] if found else ""
    files = sorted(x for x in os.listdir(folder) if x.lower().endswith(".fbx"))
    return next((os.path.join(folder, x) for x in files if x.lower() == mesh.lower() + ".fbx"), os.path.join(folder, files[0]) if len(files) == 1 else None)


# ---- the FBX -----------------------------------------------------------------------------------------------------------------------------

def load(context, path):
    """The meshes of LOD 0 of an FBX, with no parent and at their place."""
    before = set(bpy.data.objects)
    try:
        bpy.ops.import_scene.fbx(filepath=path, colors_type="SRGB", use_image_search=False, use_anim=False)
    except RuntimeError as e:
        raise Stop("Blender cannot read %s: %s" % (os.path.basename(path), str(e).strip().split("\n")[-1]))
    new = [ob for ob in bpy.data.objects if ob not in before]
    context.view_layer.update()

    def lower(ob):
        while ob:
            if re.search(r"(?i)_lod[1-9]\d*$", manifest.bare(ob.name)):
                return True
            ob = ob.parent
        return False

    keep = [ob for ob in new if ob.type in GEOMETRY and not lower(ob)]
    for ob, world in [(ob, ob.matrix_world.copy()) for ob in keep]:
        ob.parent = None
        # The FBX has centimeters and another up axis. The two changes cancel out, with a small error.
        ob.matrix_world = world if max(abs(world[i][k] - (i == k)) for i in range(4) for k in range(4)) > 1e-4 else world.Identity(4)
    for ob in new:
        if ob not in keep:
            data = ob.data
            bpy.data.objects.remove(ob)
            if isinstance(data, bpy.types.Mesh) and not data.users:
                bpy.data.meshes.remove(data)
    return keep


# ---- the materials -----------------------------------------------------------------------------------------------------------------------

def cells_of(me):
    """The swatch of each face, by the place of its corners in UVChannel1. None: no swatch, or a heat tint."""
    layer = next((l for l in me.uv_layers if l.name.lower() == "uvchannel1"), None)
    out = np.full(len(me.polygons), None, object)
    if layer is None or not len(me.polygons):
        return out
    uv = np.empty((len(me.loops), 2), np.float32)
    layer.data.foreach_get("uv", uv.ravel())
    start = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", start)
    low, high = np.minimum.reduceat(uv, start), np.maximum.reduceat(uv, start)
    for s in swatches.ALL:
        if not s.heat:
            out[(np.abs(low - s.uv).max(1) < FAR) & (np.abs(high - s.uv).max(1) < FAR)] = s.id
    return out


def trims_of(me):
    """The trim of each face, by red of VColor1. None: no trim has this number."""
    layer = next((a for a in me.color_attributes if a.name.lower() == "vcolor1" and a.domain == "CORNER"), None)
    out = np.full(len(me.polygons), None, object)
    if layer is None or not len(me.polygons):
        return out
    color = np.empty((len(me.loops), 4), np.float32)
    layer.data.foreach_get("color_srgb", color.ravel())
    start = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_start", start)
    index = np.rint(color[start, 0] * 255).astype(int)
    for t in swatches.TRIMS:
        out[index == t.index] = t.id
    return out


def paint(me, found, rest):
    """A shared material of the panel Default materials for each face. rest(): the material of the faces that have none."""
    used = sorted({x for x in found if x})
    for x in used:
        me.materials.append(palette.material_for(x))
    if any(x is None for x in found):
        me.materials.append(rest())
    at = {x: i for i, x in enumerate(used)}
    me.polygons.foreach_set("material_index", np.array([at.get(x, len(used)) for x in found], np.int32))
    me.update()


class Looks:
    """The materials for the entries of the manifests. Parts with the same entry share its material."""

    def __init__(self):
        self.made = {}

    def new(self, name, e, folder, notes):
        """A material with the name of an entry. Read manifest finds its type later (manifest.Reader.read_types)."""
        base, files, values = e.get("base") or "", dict(e.get("textures") or {}), dict(e.get("vectors") or {})
        lost = sorted({x for x in files.values() if not os.path.isfile(os.path.join(folder, str(x)))})
        key = name.lower(), json.dumps([base, files, values], sort_keys=True), folder if files else ""
        if key in self.made:
            return self.made[key]
        if lost:
            notes.append("%s: these textures are not in the folder: %s" % (name, ", ".join(lost)))
        if name.lower() == "m_carpaint_body":
            mat = palette.material_for("paint")
        else:
            mat = bpy.data.materials.new(name)
            mat.use_nodes = True
        if base.lower() == materials.CUSTOM_BASE.lower() and not lost:
            images = {k: looks.load(os.path.join(folder, files[k]), k != "T_Diffuse") for k in looks.FILES if k in files}
            if all(images.values()):
                mat.nfsplus.type = "CUSTOM"
                looks.give(mat, images)
                bright = values.get(looks.BRIGHT)
                if isinstance(bright, list) and 0 <= bright[0] <= 1:
                    mat.nfsplus.brightness = values.pop(looks.BRIGHT)[0]
                manifest.Reader.keep(mat, {k: v for k, v in files.items() if k not in looks.FILES}, values)
        self.made[key] = mat
        return mat

    def give(self, reader, objects):
        """Materials for the objects of a mod that have none, as in an FBX of the toolkit: an object there is a section."""
        for ob in objects:
            me = ob.data
            if ob.type != "MESH" or any(me.materials):
                continue
            me.materials.clear()
            name = manifest.bare(ob.name)
            found, e = reader.entry_name(name), {}
            for x in reader.chain(found):
                e = {**e, **x, **{k: {**(e.get(k) or {}), **(x.get(k) or {})} for k in ("textures", "vectors")}}
            if not found:
                reader.notes.append("no material in the manifest for %s" % name)
            title = (reader.entries[found].get("name") if found else None) or name
            rest = lambda: self.new(title, e, reader.folder, reader.notes)
            base = (e.get("base") or "").lower()
            if base == swatches.BASE.lower():
                paint(me, cells_of(me), rest)
            elif base == materials.PAINT_BASE.lower() and "trim" in title.lower():
                paint(me, trims_of(me), rest)
            else:
                me.materials.append(rest())


# ---- all ---------------------------------------------------------------------------------------------------------------------------------

def open_mods(context, mods):
    """Each mod becomes a part. mods: [(folder, manifest)]. Returns (the names of the parts, the notes)."""
    p, notes, opened, other = context.scene.nfsplus, [], [], []
    root = root_of(context)
    if not is_kit(context) and root and any(ob.type in GEOMETRY for ob in root.children_recursive):
        raise Stop("This file has a car. Open the parts in a new file")
    cars = list(dict.fromkeys(str((d.get("cars") or [""])[0]) for _, d in mods))
    if len(cars) > 1:
        raise Stop("These mods are for %d cars. Open the mods of one car: %s" % (len(cars), ", ".join(cars[:4])))
    if cars[0] not in proxies.BY_ID:
        raise Stop("The toolkit does not know the car of the mod: %s" % (cars[0] or "none"))
    filled = [x for x in kits.parts_of(context) if kits.meshes_of(x)] if is_kit(context) else []
    if filled and p.proxy != cars[0]:
        raise Stop("The parts in this file are for another car. Open the mod in a new file")
    p.kind, p.proxy_name = "PARTS", proxies.BY_ID[cars[0]]["name"]
    shared = Looks()
    for folder, data in mods:
        name, found = os.path.basename(folder), kits.slot_in(data)
        path = fbx_of(folder, data)
        part = kits.part_with(context, found[0].id) if found else None
        if not found or not path or part and kits.meshes_of(part):
            notes.append("%s: %s" % (name, "the manifest does not have exactly one part" if not found else "there is no FBX for its mesh in the folder" if not path
                                     else "the file has the part %s already" % found[0].label))
            continue
        meshes = load(context, path)
        if not meshes:
            notes.append("%s: the FBX has no meshes" % name)
            continue
        part = part or kits.make_part(context, found[0].id)
        bring(context, meshes, part)
        with focus(part):
            reader = manifest.Reader(context, {k: v for k, v in data.items() if k != "toolkit"}, folder, opened=True)
            shared.give(reader, meshes)
            reader.run_part(part)
        if "toolkit" in data:  # the sections of two parts have the same names
            for ob in meshes:
                ob.name = "%s %s" % (found[0].label, manifest.bare(ob.name))
        notes += ["%s: %s" % (found[0].label, x) for x in reader.notes]
        if data.get("id") != name:
            other.append((name, data.get("id")))
        opened.append(found[0].label)
    if other:
        notes.append("the folder of %s has another name than the id of its mod, and the game uses the id. Folder: %s. Id: %s"
                     % (("1 part" if len(other) == 1 else "%d parts" % len(other), *other[0])))
    return opened, notes


def run(op, context, mods):
    """The work of an operator."""
    try:
        with options.suspended(context), options.quiet():
            opened, notes = open_mods(context, mods() if callable(mods) else mods)
    except Stop as e:
        op.report({"ERROR"}, str(e))
        return {"CANCELLED"}
    looks.take(context)
    options.preview(context)
    text = "Opened: " + ", ".join(opened) if opened else "No part is new in this file"
    context.scene.nfsplus.result = text
    export.show(context, [("WARNING", n, None) for n in dict.fromkeys(notes)])
    for n in notes:
        print("NFS+: " + n)
    op.report({"INFO"} if opened else {"WARNING"}, text)
    return {"FINISHED"}


class NFSPLUS_OT_open_mods(bpy.types.Operator):
    """Open part mods from their folders, with the meshes, the materials, the options and the data. Select the folder of one mod, or a folder
    with the folders of more mods for the same car"""

    bl_idname = "nfsplus.open_mods"
    bl_label = "Open this folder"
    bl_options = {"REGISTER", "UNDO"}

    directory: bpy.props.StringProperty(subtype="DIR_PATH")
    filter_folder: bpy.props.BoolProperty(default=True, options={"HIDDEN"})
    filter_glob: bpy.props.StringProperty(default="manifest.json", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def invoke(self, context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context):
        return run(self, context, lambda: mods_in(os.path.normpath(bpy.path.abspath(self.directory))))


def register():
    bpy.utils.register_class(NFSPLUS_OT_open_mods)


def unregister():
    bpy.utils.unregister_class(NFSPLUS_OT_open_mods)
