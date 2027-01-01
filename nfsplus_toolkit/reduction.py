# The mesh reduction: the slider and its exceptions in the panel Export, and the member "mesh_reduction" of the manifest. The addon of the
# game reads it and makes the lighter mesh. The toolkit changes no mesh.
import re

import bpy

from . import materials


def used(p):
    """The exceptions with something in them."""
    return [e for e in p.exceptions if e.type or e.material]


def alone(p):
    """The materials that need their own section: the swatches and the trims share one."""
    return {e.material for e in p.exceptions if not e.type and e.material}


def label(e):
    return materials.LABELS.get(e.type, e.type) if e.type else e.material.name


# ---- the manifest --------------------------------------------------------------------------------------------------------

def see_through(entries, choices, files):
    """The entries that can have holes: the addon sees only the base of a material. A face behind such an entry stays in the mesh. A texture
    that is not from this export can also have holes."""
    own = {name + ".dds" for name in files.contents.values()}

    def open_(x):
        name = (x.get("textures") or {}).get("T_Material")
        return name is not None and (name in files.holes or name not in own)

    # A stock material with the textures of the game: nobody knows its holes.
    stock = {e["name"] for e in entries if not e.get("textures") and re.match(r"(?i)M_(Engine|Chassis)", e.get("base") or "")}
    changed = {name for c in choices for name, x in (c.get("sections") or {}).items() if isinstance(x, dict) and open_(x)}
    return sorted({e["name"] for e in entries if open_(e)} | stock | changed)


def exceptions(p, listed, owners):
    """The exceptions, each with the names of its entries. One material goes before its type, and an entry is in one exception only.
    listed: [(key, name)] of the entries, owners: key -> material (export.Sections)."""
    rows = used(p)
    names = {i: [] for i in range(len(rows))}
    for key, name in listed:
        mat = owners[key]
        kind = materials.resolve(mat)[0]
        i = next((i for i, e in enumerate(rows) if not e.type and e.material == mat), None)
        if i is None:
            i = next((i for i, e in enumerate(rows) if e.type == kind), None)
        if i is not None:
            names[i].append(name)
    return [{**({"type": e.type} if e.type else {"material": e.material.name}), "level": e.level, "materials": names[i]} for i, e in enumerate(rows)]


def active(p):
    """The game makes a lighter mesh."""
    return bool(p.mesh_reduction or any(e.level for e in used(p)))


def write(p, entries, choices, files, listed, owners):
    """The member of the manifest, or None when each triangle stays."""
    if not active(p):
        return None
    out = {"level": p.mesh_reduction, "see_through": see_through(entries, choices, files)}
    more = exceptions(p, listed, owners)
    return {**out, "exceptions": more} if more else out


def report(p):
    """The line of the report."""
    return ". ".join(["Mesh reduction %d" % p.mesh_reduction] + ["%s: %d" % (label(e), e.level) for e in used(p)])


def read(p, value, names, notes):
    """The slider and the exceptions from a manifest. names: the material of each entry name in lower case. No member: nothing changes."""
    level = value.get("level") if isinstance(value, dict) else value
    if isinstance(level, (int, float)):
        p.mesh_reduction = round(level)
    if not isinstance(value, dict):
        return
    p.exceptions.clear()
    for x in value.get("exceptions") or []:
        kind, name, found = x.get("type"), x.get("material") or "", [None]
        if kind not in materials.LABELS:
            kind = ""
            mat = bpy.data.materials.get(name)
            found = [mat] if mat else list(dict.fromkeys(names[n.lower()] for n in x.get("materials") or [] if n.lower() in names))
            if not found:
                notes.append("The mesh reduction: no material for %s" % (name or ", ".join(x.get("materials") or [])))
        for mat in found:
            e = p.exceptions.add()
            e.type, e.material, e.level = kind, mat, round(x.get("level", 5))


# ---- the operators and the panel -----------------------------------------------------------------------------------------

class NFSPLUS_OT_exception_add(bpy.types.Operator):
    """Give this kind of material its own level of the mesh reduction"""

    bl_idname = "nfsplus.exception_add"
    bl_label = "Add an exception"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    type: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, properties):
        return next((t[2] for t in materials.TYPES if t[0] == properties.type), "One material. The start value is the material of the active object")

    def execute(self, context):
        p, ob = context.scene.nfsplus, context.object
        mat = ob.active_material if ob and not self.type else None
        taken = mat in alone(p)
        e = p.exceptions.add()
        e.type = self.type
        e.material = None if taken else mat
        return {"FINISHED"}


class NFSPLUS_OT_exception_remove(bpy.types.Operator):
    """Remove the exception. The material then has the level of the slider Mesh reduction"""

    bl_idname = "nfsplus.exception_remove"
    bl_label = "Remove the exception"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    index: bpy.props.IntProperty()

    def execute(self, context):
        context.scene.nfsplus.exceptions.remove(self.index)
        return {"FINISHED"}


class NFSPLUS_MT_exception_add(bpy.types.Menu):
    bl_idname = "NFSPLUS_MT_exception_add"
    bl_label = "Add an exception"

    def draw(self, context):
        taken = {e.type for e in context.scene.nfsplus.exceptions}
        self.layout.operator(NFSPLUS_OT_exception_add.bl_idname, text="One material", icon="MATERIAL").type = ""
        self.layout.separator()
        # The types that need an exception most often come first.
        order = ["PAINT", "TRIM", "WINDOW", "GLASS", "LIGHT", "SWATCH", "CUSTOM", "GLOW", "PLATE", "GAME"]
        for kind in order:
            row = self.layout.row()
            row.enabled = kind not in taken
            row.operator(NFSPLUS_OT_exception_add.bl_idname, text=materials.LABELS[kind]).type = kind


def draw(layout, p):
    """The section with the slider and the exceptions. The header shows the values when the section is closed."""
    header, layout = layout.panel("NFSPLUS_reduction", default_closed=True)
    header.label(text="Mesh reduction")
    row = header.row()
    row.alignment = "RIGHT"
    n = len(p.exceptions)
    row.label(text=str(p.mesh_reduction) + (" (%d exception%s)" % (n, "" if n == 1 else "s") if n else ""))
    if not layout:
        return
    col = layout.column()
    col.use_property_split, col.use_property_decorate = True, False
    col.prop(p, "mesh_reduction", text="Level", slider=True)
    if p.exceptions:
        col = layout.column(align=True)
        for i, e in enumerate(p.exceptions):
            split = col.split(factor=0.55, align=True)
            if e.type:
                split.label(text=materials.LABELS.get(e.type, e.type))
            else:
                split.prop(e, "material", text="")
            row = split.row(align=True)
            row.prop(e, "level", text="", slider=True)
            row.operator(NFSPLUS_OT_exception_remove.bl_idname, text="", icon="X").index = i
    layout.menu(NFSPLUS_MT_exception_add.bl_idname, icon="ADD")


CLASSES = (NFSPLUS_OT_exception_add, NFSPLUS_OT_exception_remove, NFSPLUS_MT_exception_add)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
