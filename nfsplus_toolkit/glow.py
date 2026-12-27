# The list Glow of a choice: a choice makes the glow of a material weaker or turns it
# off, for example Fog lights > Off. The material, its textures and its baked images stay the same.
#
# The game has one brightness for all functions of a material, thus the list changes all of them.
import bpy

from . import colors, lights, materials, options
from .car import adopt, make_root, root_of

LIGHT, EMISSION = "EXT_GlobalLightIntensity", "EmissiveStrenght"  # the brightness of a light or a glass, and of an emission


def parameter(mat):
    """The value of the game that is the brightness of a material, or None."""
    kind = materials.resolve(mat)[0]
    return LIGHT if kind in materials.LIT else EMISSION if kind == "GLOW" else None


def functions_of(mat, objects):
    """The labels of the functions that glow. An emission has no function."""
    if parameter(mat) != LIGHT:
        return ["emission"] if parameter(mat) else []
    found = colors.glows_of(mat, objects)
    return [label.lower() for key, label, *_ in materials.LIGHT_COLORS if key in found]


def picked_glows(p):
    """{a material: (the level, the option, the choice)} for the selected choices. The last option wins, as in the game."""
    out = {}
    if not p.show_all and any(len(c.glows) for o in p.options for c in o.choices):
        for o, c in options.picked(p):
            for g in c.glows if c else ():
                if g.material:
                    out[g.material] = g.level, o, c
    return out


def draw_owned(col, found):
    """The note at the brightness of a material that a selected choice changes."""
    level, o, c = found
    col.label(text="%s > %s: %s" % (o.name, c.name, "the glow is off" if not level else "%.2f of the glow" % level), icon="LIGHT")


# ---- the actions of the panel Options --------------------------------------------------------------------------------------------------

def do_glow_add(context, p, op):
    c = options.active_choice(options.active_option(p))
    objects = [ob for ob in context.selected_objects if ob.type == "MESH"]
    root = root_of(context) or make_root(context)
    for ob in objects:
        adopt(context, ob)
    with options.suspended(context):  # the materials of the modder, not those of the selected choices
        users = colors.users_of(colors.meshes_of(context))
        mats = dict.fromkeys(s.material for ob in objects for s in ob.material_slots if s.material and functions_of(s.material, users.get(s.material, ())))
        if len(objects) == 1 and objects[0].active_material in mats:
            mats = [objects[0].active_material]
    if not mats:
        return "The selected objects have no glow"
    have = {g.material for g in c.glows}
    for mat in mats:
        if mat not in have:
            c.glows.add().material = mat
    others = [ob.name for mat in mats for ob in users[mat] if ob not in objects]
    if others:
        op.report({"WARNING"}, "These objects have the same material, thus their glow also changes: %s. Give them a copy of the material to keep it" % ", ".join(others[:5]))


def do_glow_empty(context, p, op):
    options.active_choice(options.active_option(p)).glows.add()


def do_glow_remove(context, p, op):
    options.active_choice(options.active_option(p)).glows.remove(op.index)


def draw_list(layout, c):
    col = layout.column(align=True)
    for i, g in enumerate(c.glows):
        row = col.row(align=True)
        row.alert = g.material is None or parameter(g.material) is None
        split = row.split(factor=0.62, align=True)
        split.prop(g, "material", text="")
        split.prop(g, "level", text="Off" if not g.level else "", slider=True)
        options.button(row, "glow_remove", icon="X", index=i)
    row = col.row(align=True)
    options.button(row, "glow_add", "Add selected", "RESTRICT_SELECT_OFF")
    options.button(row, "glow_empty", icon="ADD")


# ---- the export ----------------------------------------------------------------------------------------------------------------------------

def changes(c, listed, owners, entries):
    """{the name of an entry: its new brightness} of a choice. listed: [(key, name)] of export.Sections, owners: the material of each key,
    entries: {the name of an entry: the entry}. A material that the choice also changes in Materials takes the glow of the new one."""
    levels, swapped, out = {g.material: g.level for g in c.glows if g.material}, {s.source for s in c.swaps if s.source and s.target}, {}
    for key, name in listed:
        mat = owners[key]
        if mat in levels and mat not in swapped and parameter(mat):
            value = (entries[name].get("vectors", {}).get(parameter(mat)) or [0])[0]
            if value:
                out[name] = {"vectors": {parameter(mat): [round(value * levels[mat], 6), 0, 0, 0]}}
    return out


def merge(old, new):
    """The "sections" of a choice: the kept changes of a manifest and those of the toolkit. A change with no base keeps the other values."""
    out = dict(old)
    for name, change in new.items():
        have = {"base": out[name]} if isinstance(out.get(name), str) else out.get(name, {})
        if "base" in change or not have:
            out[name] = change
        else:
            out[name] = {**have, **{k: {**have.get(k, {}), **v} for k, v in change.items()}}
    return out


# ---- Read manifest ---------------------------------------------------------------------------------------------------------------------------

def read(c, sections, owner_of, entry_of):
    """The levels of a choice of a manifest of the toolkit. It takes the brightness out of "sections". owner_of(name): the material of an entry, or
    None. entry_of(name): the entry."""
    levels, swapped = {}, {s.source for s in c.swaps if s.source and s.target}
    for name in list(sections):
        change, mat, entry = sections[name], owner_of(name), entry_of(name) or {}
        what = parameter(mat) if mat else None
        new = change.get("vectors", {}).get(what) if what and isinstance(change, dict) and "base" not in change and mat not in swapped else None
        old = (entry.get("vectors", {}).get(what) or [0])[0]
        if not new or not old:
            continue
        levels[mat] = new[0] / old
        vectors = {k: v for k, v in change["vectors"].items() if k != what}
        change = {k: v for k, v in {**change, "vectors": vectors}.items() if v}
        if change:
            sections[name] = change
        else:
            del sections[name]
    for i in reversed(range(len(c.glows))):
        g = c.glows[i]
        if g.material in levels:
            level = levels.pop(g.material)
            if abs(level - g.level) > 1e-3:
                g.level = level
        elif g.material not in swapped:
            c.glows.remove(i)
    for mat, level in levels.items():
        g = c.glows.add()
        g.material, g.level = mat, level


# ---- the check ------------------------------------------------------------------------------------------------------------------------------------

def check(context, meshes, add):
    users = None
    for o in context.scene.nfsplus_options.options:
        for c in o.choices:
            seen, swapped = set(), {s.source for s in c.swaps if s.source and s.target}
            for g in c.glows:
                users = colors.users_of(meshes) if users is None else users
                mat, label = g.material, "%s > %s" % (o.name.strip() or "An option", c.name.strip() or "?")
                if mat is None:
                    add("WARNING", "%s: a row of Glow has no material" % label)
                    continue
                ob = users.get(mat, [None])[0]
                found = functions_of(mat, users.get(mat, ()))
                if mat in seen:
                    add("WARNING", "%s: %s is in Glow two times. The last one counts" % (label, mat.name), ob)
                elif mat not in users:
                    add("WARNING", "%s: no object of the car has the material %s" % (label, mat.name))
                elif not found:
                    add("WARNING", "%s: %s has no glow" % (label, mat.name), ob)
                elif mat in swapped:
                    add("WARNING", "%s: %s is in Materials and in Glow. Its glow comes from the new material" % (label, mat.name), ob)
                elif len(found) > 1:
                    add("INFO", "%s changes all functions of %s: %s. The game has one brightness for them" % (label, mat.name, ", ".join(found)), ob)
                seen.add(mat)


options.ACTIONS.update({
    "glow_add": (do_glow_add, "Add the materials of the selected objects that glow. They are off in this choice, until you set another value"),
    "glow_empty": (do_glow_empty, "Add an empty row, to pick a material"),
    "glow_remove": (do_glow_remove, "Remove the row. The material then glows as usual in this choice"),
})


def register():
    pass


def unregister():
    pass
