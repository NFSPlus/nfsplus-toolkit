# The list Glow of a choice: a choice changes the glow of a material or an extra light,
# for example Fog lights > Off. The material, its textures and its baked images stay the same.
#
# A row is one of these:
# - All functions: the brightness of the material. The game has one brightness for all its functions.
# - One function: its color. The game has one color for each function, and black is off.
# - An extra light of the panel Mounts: on or off, and its color.
import json

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import colors, lights, materials, options, road, textures
from .car import adopt, below, is_light, make_root, root_of

LIGHT, EMISSION = "EXT_GlobalLightIntensity", "EmissiveStrenght"  # the brightness of a light or a glass, and of an emission


def parameter(mat):
    """The value of the game that is the brightness of a material, or None."""
    kind = materials.resolve(mat)[0]
    return LIGHT if kind in materials.LIT else EMISSION if kind == "GLOW" else None


def is_level(g):
    """A row that changes the brightness of a material."""
    return g.kind == "MATERIAL" and (g.what == options.ALL or parameter(g.material) != LIGHT)


COLORS = {name: key for key, _, name, _ in materials.LIGHT_COLORS}  # the parameter of the game -> the property of the material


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
                if g.material and is_level(g):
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
    lamps = dict.fromkeys(road.lamp_with(context, ob) or ob for ob in context.selected_objects if is_light(ob) and ob.nfsplus_light.extra)
    root = root_of(context) or make_root(context)
    for ob in objects:
        adopt(context, ob)
    have = {g.lamp for g in c.glows if g.kind == "LAMP"}
    for ob in [getattr(x, "main", x) for x in lamps]:
        if ob not in have:
            g = c.glows.add()
            g.kind, g.lamp, g.color = "LAMP", ob, textures.to_linear(np.array(ob.nfsplus_light.color[:], float)).tolist()
            have.add(ob)
    with options.suspended(context):  # the materials of the modder, not those of the selected choices
        users = colors.users_of(colors.meshes_of(context))
        mats = dict.fromkeys(s.material for ob in objects for s in ob.material_slots if s.material and functions_of(s.material, users.get(s.material, ())))
        if len(objects) == 1 and objects[0].active_material in mats:
            mats = [objects[0].active_material]
    if not mats:
        return None if lamps else "The selected objects have no glow"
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


def draw_switch(row, g):
    row.prop(g, "on", text="On" if g.on else "Off", toggle=True)
    if g.on:
        row.prop(g, "color", text="")


def draw_list(layout, context, c):
    col = layout.column(align=True)
    for i, g in enumerate(c.glows):
        row = col.row(align=True)
        if g.kind == "LAMP":
            row.alert = g.lamp is None or context.scene.objects.get(g.lamp.name) is not g.lamp
            row.prop(g, "lamp", text="")
            options.button(row, "glow_remove", icon="X", index=i)
            split = col.split(factor=0.5, align=True)
            split.label(text="Extra light")
            draw_switch(split.row(align=True), g)
            col.separator(factor=0.5)
            continue
        row.alert = g.material is None or parameter(g.material) is None
        if g.material and parameter(g.material) == LIGHT:
            row.prop(g, "material", text="")
            options.button(row, "glow_remove", icon="X", index=i)
            split = col.split(factor=0.5, align=True)
            split.prop(g, "what", text="")
            if g.what == options.ALL:
                split.prop(g, "level", text="Off" if not g.level else "", slider=True)
            else:
                draw_switch(split.row(align=True), g)
            col.separator(factor=0.5)
            continue
        split = row.split(factor=0.62, align=True)
        split.prop(g, "material", text="")
        split.prop(g, "level", text="Off" if not g.level else "", slider=True)
        options.button(row, "glow_remove", icon="X", index=i)
    row = col.row(align=True)
    options.button(row, "glow_add", "Add selected", "RESTRICT_SELECT_OFF")
    options.button(row, "glow_empty", icon="ADD")


# ---- the export ----------------------------------------------------------------------------------------------------------------------------

def changes(c, listed, owners, entries):
    """{the name of an entry: its new brightness and its new colors} of a choice. listed: [(key, name)] of export.Sections, owners: the material of each key,
    entries: {the name of an entry: the entry}. A material that the choice also changes in Materials takes the glow of the new one."""
    levels, swapped, out = {g.material: g.level for g in c.glows if g.material and is_level(g)}, options.swapped(c), {}
    own = {(g.material, g.what): colors.value_of(g) for g in c.glows if g.kind == "MATERIAL" and g.material and not is_level(g)}
    for key, name in listed:
        mat = owners[key]
        if mat in levels and mat not in swapped and parameter(mat):
            value = (entries[name].get("vectors", {}).get(parameter(mat)) or [0])[0]
            if value:
                out[name] = {"vectors": {parameter(mat): [round(value * levels[mat], 6), 0, 0, 0]}}
        for what_name, what in COLORS.items():
            if (mat, what) in own and mat not in swapped and (not key[2] or key[2] & colors.CHANNELS[what]):
                out.setdefault(name, {"vectors": {}})["vectors"][what_name] = [*(round(float(v), 6) for v in own[mat, what]), 1]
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

def color_in(value):
    """The color of a function in the manifest, when a row can show it. Else None."""
    good = isinstance(value, list) and len(value) == 4 and value[3] == 1 and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in value)
    return tuple(value[:3]) if good else None


def take_colors(change, mat):
    """[(property, color)] of the functions that a change of a material sets. It takes them out of the change."""
    vectors, out = change.get("vectors") or {}, []
    for name, what in COLORS.items():
        color = color_in(vectors.get(name)) if parameter(mat) == LIGHT else None
        if color is not None:
            out.append((what, color))
            del vectors[name]
    return out


def set_row(g, color, on=True):
    """A row with this color. Off keeps the old color, for the next On."""
    with options.quiet():
        if not on or not any(color or (1,)):
            g.on = False
        else:
            if color and (not g.on or max(abs(a - b) for a, b in zip(g.color, color)) > 1e-4):
                g.color = color
            g.on = True


def new_row(c, color, on=True, **fields):
    g = c.glows.add()
    with options.quiet():
        for k, v in fields.items():
            setattr(g, k, v)
    set_row(g, color, on)


def read(c, sections, owner_of, entry_of):
    """The rows of a choice of a manifest of the toolkit. It takes their values out of "sections". owner_of(name): the material of an entry, or
    None. entry_of(name): the entry."""
    levels, own, swapped = {}, {}, options.swapped(c)
    for name in list(sections):
        change, mat, entry = sections[name], owner_of(name), entry_of(name) or {}
        what = parameter(mat) if mat else None
        if not what or not isinstance(change, dict) or "base" in change or mat in swapped:
            continue
        change = {**change, "vectors": dict(change.get("vectors") or {})}
        old = (entry.get("vectors", {}).get(what) or [0])[0]
        if old and change["vectors"].get(what):
            levels[mat] = change["vectors"].pop(what)[0] / old
        own.update({(mat, key): color for key, color in take_colors(change, mat)})
        change = {k: v for k, v in change.items() if v}
        if change:
            sections[name] = change
        else:
            del sections[name]
    for i in reversed(range(len(c.glows))):
        g = c.glows[i]
        if g.kind != "MATERIAL" or g.material in swapped:
            continue
        if not is_level(g):
            if (g.material, g.what) in own:
                set_row(g, own.pop((g.material, g.what)))
            else:
                c.glows.remove(i)
        elif g.material in levels:
            level = levels.pop(g.material)
            if abs(level - g.level) > 1e-3:
                g.level = level
        else:
            c.glows.remove(i)
    for mat, level in levels.items():
        g = c.glows.add()
        g.material, g.level = mat, level
    for (mat, what), color in own.items():
        new_row(c, color, material=mat, what=what)


def read_lamps(o, changes, base, lamps, remove=True):
    """The rows of the extra lights of an option. changes: {the uid of a choice: its "lights"}, base: {the id of a light: is it on with no
    choice}, lamps: {the id of a light: the objects of its lamp, the one with the settings first}. remove: a row that the changes do not need goes out."""
    lists = {c.uid: ({r.object for r in c.show}, {r.object for r in c.hide}) for c in o.choices}
    for c in o.choices:
        if c.uid not in changes:
            continue
        wanted = {}
        for name, objects in lamps.items():
            if not any(name in x for x in changes.values()):
                continue  # this option does not change the light
            mine = changes[c.uid].get(name, {})
            on = mine.get("on", base.get(name, True))
            show, hide = lists[c.uid]
            listed = bool(show & set(objects)) or not (hide & set(objects) or any(s & set(objects) for s, _ in lists.values()))
            color = colors.from_hex(mine.get("color"))
            if color or on != listed:
                wanted[objects[0]] = color, on
        for i in reversed(range(len(c.glows))):
            g = c.glows[i]
            if g.kind == "LAMP":
                if g.lamp in wanted:
                    color, on = wanted.pop(g.lamp)
                    same = color and colors.to_hex(color) == colors.to_hex(g.color)  # the manifest has 8 bits for each channel
                    set_row(g, None if same else color, on)
                elif remove:
                    c.glows.remove(i)
        for ob, (color, on) in wanted.items():
            new_row(c, color or textures.to_linear(np.array(ob.nfsplus_light.color[:], float)).tolist(), on, kind="LAMP", lamp=ob)


# ---- the check ------------------------------------------------------------------------------------------------------------------------------------

def check(context, meshes, add):
    users, every = None, context.scene.nfsplus_options.options
    below_this = lambda o: every[[x.uid for x in every].index(o.uid) + 1:]
    for o in every:
        for c in o.choices:
            seen, swapped = set(), options.swapped(c)
            for g in c.glows:
                users = colors.users_of(meshes) if users is None else users
                mat, label = g.material, "%s > %s" % (o.name.strip() or "An option", c.name.strip() or "?")
                if g.kind == "LAMP":
                    if g.lamp is None or context.scene.objects.get(g.lamp.name) is not g.lamp:
                        add("WARNING", "%s: a light of Glow does not exist" % label)
                    elif g.lamp in seen:
                        add("WARNING", "%s: %s is in Glow two times. The last one counts" % (label, g.lamp.name), g.lamp)
                    seen.add(g.lamp)
                    continue
                if mat is None:
                    add("WARNING", "%s: a row of Glow has no material" % label)
                    continue
                ob = users.get(mat, [None])[0]
                found = functions_of(mat, users.get(mat, ()))
                row = mat if is_level(g) else (mat, g.what)
                if row in seen:
                    add("WARNING", "%s: %s is in Glow two times. The last one counts" % (label, mat.name), ob)
                elif mat not in users:
                    add("WARNING", "%s: no object of the car has the material %s" % (label, mat.name))
                elif not found:
                    add("WARNING", "%s: %s has no glow" % (label, mat.name), ob)
                elif mat in swapped:
                    add("WARNING", "%s: %s is in Materials and in Glow. Its glow comes from the new material" % (label, mat.name), ob)
                elif not is_level(g):
                    if colors.LABELS[g.what].lower() not in found:
                        add("WARNING", "%s: %s has no %s. Bake it in the panel Lights, or select another function" % (label, mat.name, colors.LABELS[g.what].lower()), ob)
                    later = next((x for x in below_this(o) if any((t.material, t.what) == (mat, g.what) for t in x.targets) and not len(x.when)), None)
                    if later:
                        add("WARNING", "%s: the color option %s comes later and gives this light its color. Move it above %s" % (label, later.name, o.name), ob)
                elif len(found) > 1:
                    add("INFO", "%s changes all functions of %s: %s. To change only one, select it in the row" % (label, mat.name, ", ".join(found)), ob)
                seen.add(row)


# ---- the files of older versions ---------------------------------------------------------------------------------------------------------------------

def upgrade_lights(context):
    """The extra lights of a manifest that an older version read: their settings go to their empties."""
    p = context.scene.nfsplus_options
    kept, root = options.loads(p.kept), root_of(context)
    lamps = {x.name for x in road.lamps_of(below(root) if root else ()) if not x.extra} - set(road.GAME)
    if lamps & {x.group(1).upper() for l in kept.get("lights") or [] for x in map(road.NAME.match, l.get("mounts") or []) if x}:
        with options.suspended(context):  # Blender does not update the place of a hidden empty, and road.read turns the empty
            context.view_layer.update()
            rest = road.read(context, {"lights": kept.pop("lights")})
        kept.update({"lights": rest} if rest else {})
        p.kept = json.dumps(kept) if kept else ""


def upgrade_lamps(o, lamps):
    """The changes of the extra lights in the kept keys of the choices of an option."""
    all_kept = {c.uid: options.loads(c.kept) for c in o.choices}
    changes = {uid: {n.lower(): v for n, v in (k.get("lights") or {}).items() if n.lower() in lamps and isinstance(v, dict)} for uid, k in all_kept.items()}
    if not any(changes.values()):
        return
    read_lamps(o, changes, {}, lamps, False)
    for c in o.choices:
        if changes[c.uid]:
            kept = all_kept[c.uid]
            road.forget(kept, [ob for obs in lamps.values() for ob in obs])
            c.kept = json.dumps(kept) if kept else ""


def upgrade_choice(scene, p, c):
    """Before version 0.19.0, these values of a read manifest were in the kept keys, and no panel showed them."""
    kept, found = options.loads(c.kept), []
    for text, change in list((kept.get("sections") or {}).items()):
        ref = next((r for r in p.refs if r.text == text), None)
        if ref is None or not isinstance(change, dict) or "base" in change or not change.get("vectors"):
            continue
        objects = {x for r in ref.rows if r.object for x in (r.object, *r.object.children_recursive)}
        used = lambda ob: {s.material for s in ob.material_slots if s.material}
        mats = {ref.material} if ref.material else {m for ob in objects for m in used(ob) if parameter(m) == LIGHT}
        mat = next(iter(mats)) if len(mats) == 1 else None
        # The row changes the material on all its objects, thus they must all be in the list.
        if mat is None or any(mat in used(ob) and ob not in objects for ob in scene.objects):
            continue
        found += [(color, {"material": mat, "what": what}) for what, color in take_colors(change, mat)]
        if not change["vectors"]:
            del change["vectors"]
        if not change:
            del kept["sections"][text]
    if not found:
        return
    for color, fields in found:
        if not any(all(getattr(g, k) == v for k, v in fields.items()) for g in c.glows):
            new_row(c, color, **fields)
    kept = {k: v for k, v in kept.items() if v or k != "sections"}
    c.kept = json.dumps(kept) if kept else ""


@persistent
def upgrade(_=None):
    for scene in bpy.data.scenes:
        p = scene.nfsplus_options
        if scene == bpy.context.scene:
            upgrade_lights(bpy.context)
        lamps = {road.light_id(x).lower(): [x.main, *x.sides.values()] for x in road.lamps_of(scene.objects) if x.extra}
        for o in p.options:
            upgrade_lamps(o, lamps)
            for c in o.choices:
                if c.kept:
                    upgrade_choice(scene, p, c)


options.ACTIONS.update({
    "glow_add": (do_glow_add, "Add the materials of the selected objects that glow, or the selected extra lights of the panel Mounts"),
    "glow_empty": (do_glow_empty, "Add an empty row, to pick a material"),
    "glow_remove": (do_glow_remove, "Remove the row. The material then glows as usual in this choice"),
})


def register():
    bpy.app.handlers.load_post.append(upgrade)
    bpy.app.timers.register(upgrade, first_interval=0)  # for the open file


def unregister():
    if bpy.app.timers.is_registered(upgrade):
        bpy.app.timers.unregister(upgrade)
    bpy.app.handlers.load_post.remove(upgrade)
