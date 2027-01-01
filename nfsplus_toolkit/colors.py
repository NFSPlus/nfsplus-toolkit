# The color options: the player picks any color in the garage, and it goes into the tint of a
# glass, into the glow of a lamp and into the extra lights. The rules are those of the addon.
#
# The color of the option is its default color. The 3D view, the panel Lights and the panel Material show it in place of the color of the
# material, because the game does the same.
import json
import re

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import lights, materials, options, textures
from .car import adopt, below, is_kit, is_light, make_root, root_of

TINT = "glass_tint"
PARAMETERS = {TINT: materials.GLASS_TINT, **{key: (name,) for key, _, name, _ in materials.LIGHT_COLORS}}
CHANNELS = {color: channel for _, _, channel, color, _ in lights.KEYS.values()}
LABELS = {key: label for key, label, *_ in options.WHAT}


# ---- the colors ------------------------------------------------------------------------------------------------------------------

def to_hex(linear):
    return "".join("%02x" % int(round(float(v) * 255)) for v in textures.to_srgb(np.array(linear, float)))


def from_hex(text):
    """The linear color, or None."""
    found = re.fullmatch(r"#?([0-9a-fA-F]{6})", text) if isinstance(text, str) else None
    return tuple(float(textures.to_linear(np.float64(int(found[1][i:i + 2], 16) / 255))) for i in (0, 2, 4)) if found else None


def player_colors(p):
    """{(material, property): the color option, or the row of Glow} for the options that are on. The last one wins, as in the game."""
    out = {}
    if any(o.kind == "COLOR" or any(len(c.glows) for c in o.choices) for o in p.options):
        picks = {}
        for o, c in options.picked(p):
            if o.kind == "LIST":
                picks[o.uid] = c.uid if c else None
                if c and not p.show_all:
                    out.update({(g.material, g.what): g for g in c.glows if g.material and g.kind == "MATERIAL" and g.what != options.ALL})
            elif options.met(o.when, picks):
                out.update({(t.material, t.what): o for t in o.targets if t.material})
    return out


def value_of(x):
    """The color of a color option or of a row of Glow. A function that is off is black."""
    return x.color if getattr(x, "on", True) else (0, 0, 0)


def owner(context, mat, what):
    """The option that gives a value of a material its color, or None."""
    scene = context.scene if context else None
    return player_colors(scene.nfsplus_options).get((mat, what)) if scene and hasattr(scene, "nfsplus_options") else None


def refresh(context):
    """The 3D view after a change of a color or of a target."""
    now = {mat for mat, what in player_colors(context.scene.nfsplus_options) if what == TINT}
    for mat in bpy.data.materials:
        if mat in now or mat.nfsplus.player_tint:
            materials.preview(mat, context)
    lights.redraw_views()


def draw_owned(col, o, text):
    """The color of the option in the panel of the material."""
    row = next(((x.name, c.name) for x in o.id_data.nfsplus_options.options for c in x.choices for g in c.glows if g == o), None)
    if row:
        if o.on:
            col.prop(o, "color", text=text)
        col.label(text="%s > %s: %s" % (*row, "its color" if o.on else "off"), icon="LIGHT")
        return
    col.prop(o, "color", text=text)
    col.label(text="The player picks it: " + (o.name or "a color option"), icon="COLOR")


# ---- the functions that a lamp has ---------------------------------------------------------------------------------------------------

def glows_of(mat, objects):
    """The color properties of a light or a glass that its faces and its images use."""
    whole, images = materials.light_images(mat)
    ready = whole or "T_Emissive" in options.loads(mat.nfsplus.kept).get("textures", {})
    out = set()
    for ob in objects:
        slots = [k for k, s in enumerate(ob.material_slots) if s.material == mat]
        if ob.type != "MESH" or not slots or not len(ob.data.polygons) or ob.mode == "EDIT":
            continue
        mine, bits = np.isin(lights.slot_index(ob), slots), lights.bits_of(ob.data)
        bits = bits if bits is not None else np.zeros(len(mine), np.int32)
        group = lights.groups(bits, lights.face_centers(ob)[:, 1])
        for _, one, channel, color, _ in lights.KEYS.values():
            image = ready or images[[lights.RED, lights.GREEN, lights.BLUE, lights.ALPHA].index(channel)]
            lit = np.ones(len(mine), bool) if image else (bits & channel) != 0 if not any(images) else np.zeros(len(mine), bool)
            if (mine & lit & (group == one)).any():
                out.add(color)
    return out


def users_of(meshes):
    """{a material: its objects}."""
    out = {}
    for ob in meshes:
        for s in ob.material_slots:
            if s.material:
                out.setdefault(s.material, []).append(ob)
    return out


def glows_in(users):
    """[(material, color property)] of all lamps."""
    return [(mat, what) for mat, obs in users.items() if materials.resolve(mat)[0] in materials.LIT for what in sorted(glows_of(mat, obs))]


def meshes_of(context):
    root = root_of(context)
    return [ob for ob in below(root) if options.is_part(ob)] if root else []


# ---- the actions of the panel Options --------------------------------------------------------------------------------------------------

def start_value(mat, what):
    return materials.glass_values(mat)[TINT] if what == TINT else getattr(mat.nfsplus, what)


def do_color_add(context, p, op):
    o = p.options.add()
    o.uid, o.kind, o.name = options.new_uid(p), "COLOR", "Color %d" % len(p.options)
    p.active = len(p.options) - 1


def selected_materials(context):
    """The lights and the glasses of the selected meshes. With one object: only its active material, when it is one of them."""
    objects = [ob for ob in context.selected_objects if ob.type == "MESH"]
    lit = lambda m: m and materials.resolve(m)[0] in materials.LIT
    if len(objects) == 1 and lit(objects[0].active_material):
        return objects, [objects[0].active_material]
    return objects, list(dict.fromkeys(s.material for ob in objects for s in ob.material_slots if lit(s.material)))


def do_target_add(context, p, op):
    o, empties = options.active_option(p), [ob for ob in context.selected_objects if is_light(ob) and ob.nfsplus_light.extra]
    objects, mats = selected_materials(context)
    if not mats and not empties:
        return "Select an object with a Light or a Glass material, or an extra light of the panel Mounts"
    root = root_of(context) or make_root(context)
    for ob in objects + empties:
        if ob is not root:
            adopt(context, ob)
    users = users_of(meshes_of(context))
    first, have = not len(o.targets) and not len(o.lamps), {(t.material, t.what) for t in o.targets}
    for mat in mats:
        on, wanted = glows_of(mat, users.get(mat, ())), lights.KEYS[context.scene.nfsplus_lights.function][3]
        what = wanted if wanted in on else next((key for key, *_ in materials.LIGHT_COLORS if key in on), None)
        what = what or (wanted if materials.resolve(mat)[0] == "LIGHT" else TINT)
        if first:
            o.color, first = [min(v, 1) for v in start_value(mat, what)], False
        materials.own_glass(mat)
        if (mat, what) not in have:
            t = o.targets.add()
            t.material, t.what = mat, what
    lamps = {r.object for r in o.lamps}
    for ob in empties:
        if first:
            o.color, first = textures.to_linear(np.array(ob.nfsplus_light.color[:], float)).tolist(), False
        if ob not in lamps:
            o.lamps.add().object = ob


def do_target_all(context, p, op):
    o = options.active_option(p)
    wanted, have = {t.what for t in o.targets} - {TINT}, {(t.material, t.what) for t in o.targets}
    found = [x for x in glows_in(users_of(meshes_of(context))) if x[1] in wanted and x not in have]
    if not found:
        return "No other lamp has this glow"
    for mat, what in found:
        t = o.targets.add()
        t.material, t.what = mat, what


def do_target_empty(context, p, op):
    options.active_option(p).targets.add()


def do_target_remove(context, p, op):
    options.active_option(p).targets.remove(op.index)


def do_lamp_remove(context, p, op):
    options.active_option(p).lamps.remove(op.index)


# ---- the panel ------------------------------------------------------------------------------------------------------------------------

def draw_option(layout, context, p, o):
    """The fields of the active color option."""
    if not is_kit(context):
        row = layout.row(align=True)
        for place, text in (("body", "Body parts"), ("vanity", "Vanity"), ("interior", "Interior")):
            row.prop_enum(o, "place", place, text=text)
    col = layout.column()
    col.use_property_split, col.use_property_decorate = True, False
    col.prop(o, "color", text="Default color")
    col = layout.column(align=True)
    for i, t in enumerate(o.targets):
        row = col.row(align=True)
        row.alert = t.material is None or problem_of(t) is not None
        row.prop(t, "material", text="")
        row.prop(t, "what", text="")
        options.button(row, "target_remove", icon="X", index=i)
    for i, r in enumerate(o.lamps):
        row = col.row(align=True)
        row.alert = r.object is None or context.scene.objects.get(r.object.name) is not r.object
        row.prop(r, "object", text="")
        options.button(row, "lamp_remove", icon="X", index=i)
    row = col.row(align=True)
    options.button(row, "target_add", "Add selected", "RESTRICT_SELECT_OFF")
    options.button(row, "target_empty", icon="ADD")
    if any(t.what != TINT for t in o.targets):
        options.button(col, "target_all", "Add all lamps with this glow", "LIGHT")
    if (o.beam or any(t.what == "light_headlight" for t in o.targets)) and not is_kit(context):
        layout.prop(o, "beam")


# ---- the export ----------------------------------------------------------------------------------------------------------------------------

def sections_of(o, listed, owners):
    """{the name of an entry: the parameters that get the color}. listed: [(key, name)] of export.Sections, owners: the material of each key."""
    out = {}
    for t in o.targets:
        if t.material is None or problem_of(t):
            continue
        for key, name in listed:
            if owners[key] == t.material and (t.what == TINT or not key[2] or key[2] & CHANNELS[t.what]):
                names = out.setdefault(name, [])
                names += [x for x in PARAMETERS[t.what] if x not in names]
    return out


def fields_of(o, sections, sources, kept):
    """The fields of a color option in the manifest. sources: the ids of its lights. kept: the keys of a read manifest. Its sections stay
    when the toolkit has no target for them."""
    kept.pop("kind", None)
    old = kept.pop("default", None)
    out = {"kind": "color", "default": to_hex(o.color) if o.is_property_set("color") or not from_hex(old) else old}
    merged = {}
    for one in (kept.pop("sections", None) or {}, sections):
        for name, names in one.items():
            have = merged.setdefault(name, [])
            have += [x for x in ([names] if isinstance(names, str) else names) if x not in have]
    if merged:
        out["sections"] = {name: names[0] if len(names) == 1 else names for name, names in merged.items()}
    sources = list(dict.fromkeys([*(kept.pop("lights", None) or []), *sources]))
    if sources:
        out["lights"] = sources
    return {**out, **kept}


# ---- Read manifest ---------------------------------------------------------------------------------------------------------------------------

def read(context, o, entry, owner_of, source_of):
    """The fields of a color option of a manifest. owner_of(name): the material of an entry of the toolkit, or None. source_of(id): the empty
    of a light, True for the beam, or None. Returns the "sections" and the "lights" that the toolkit has no field for."""
    o.color = from_hex(entry.get("default")) or (1, 1, 1)
    rest, wanted = {}, {}
    for name, names in (entry.get("sections") or {}).items():
        names, mat = [names] if isinstance(names, str) else list(names), owner_of(name)
        for what, needs in PARAMETERS.items():
            if mat and set(needs) <= set(names) and not problem(mat, what):
                wanted[mat, what] = None
                names = [x for x in names if x not in needs]
        if names:
            rest[name] = names[0] if len(names) == 1 else names
    for i in reversed(range(len(o.targets))):
        t = o.targets[i]
        if wanted.pop((t.material, t.what), 0) == 0:
            o.targets.remove(i)
    for mat, what in wanted:
        t = o.targets.add()
        t.material, t.what = mat, what
    found = {x: source_of(x) for x in entry.get("lights") or []}
    o.beam = any(x is True for x in found.values())
    o.lamps.clear()
    for ob in dict.fromkeys(x for x in found.values() if x not in (None, True)):
        o.lamps.add().object = ob
    return rest, [x for x, ob in found.items() if ob is None]


# ---- the check ------------------------------------------------------------------------------------------------------------------------------------

def problem(mat, what):
    kind = materials.resolve(mat)[0]
    if kind not in materials.LIT:
        return "%s is not a Light or a Glass" % mat.name
    if what == TINT and kind != "GLASS":
        return "%s is a Light and has no tint" % mat.name


def problem_of(t):
    return problem(t.material, t.what)


def check(context, meshes, add):
    p = context.scene.nfsplus_options
    users, taken = users_of(meshes), {}
    every = glows_in(users) if any(o.kind == "COLOR" for o in p.options) else []
    for o in p.options:
        if o.kind != "COLOR":
            continue
        name = o.name.strip() or "A color option"
        kept = options.loads(o.kept)
        if not len(o.targets) and not len(o.lamps) and not o.beam and not kept.get("sections") and not kept.get("lights"):
            add("WARNING", "%s changes nothing. Select a lamp or a glass and press Add selected in the panel Options" % name)
        if o.place in options.SLOT_IDS:
            add("WARNING", "%s: a color cannot fill a slot. Select Body parts, Vanity or Interior" % name)
        for t in o.targets:
            mat = t.material
            if mat is None:
                add("WARNING", "%s: a row has no material" % name)
                continue
            if problem_of(t):
                add("WARNING", "%s: %s" % (name, problem_of(t)), users.get(mat, [None])[0])
                continue
            if mat not in users:
                add("WARNING", "%s: no object of the car has the material %s" % (name, mat.name))
                continue
            if t.what != TINT and (mat, t.what) not in every:
                add("WARNING", "%s: %s has no %s. Bake it in the panel Lights, or select another function" % (name, mat.name, LABELS[t.what].lower()), users[mat][0])
            other = taken.setdefault((mat, t.what), o)
            if other != o and not (len(o.when) or len(other.when)):
                add("WARNING", "%s and %s change the same color of %s. The last one counts" % (other.name, name, mat.name), users[mat][0])
        for r in o.lamps:
            if r.object is None or context.scene.objects.get(r.object.name) is not r.object:
                add("WARNING", "%s: a light of the list does not exist" % name)
            elif not is_light(r.object) or not r.object.nfsplus_light.extra:
                add("WARNING", "%s: %s is not an extra light" % (name, r.object.name), r.object)
    for what in dict.fromkeys(what for _, what in taken if what != TINT):
        other = next((mat for mat, x in every if x == what and (mat, x) not in taken), None)
        if other:
            add("INFO", "%s also has a %s, and it keeps its own color. If the player must change it too, press Add all lamps with this glow in the panel Options"
                % (other.name, LABELS[what].lower()), users[other][0])


# ---- the files of older versions ---------------------------------------------------------------------------------------------------------------------

@persistent
def upgrade(_=None):
    """Before version 0.10.0, the default color was in the kept keys of the option."""
    for scene in bpy.data.scenes:
        for o in scene.nfsplus_options.options:
            kept = options.loads(o.kept) if o.kind == "COLOR" else {}
            if "default" in kept or "kind" in kept:
                color = from_hex(kept.pop("default", None))
                kept.pop("kind", None)
                with options.quiet():
                    if color and not o.is_property_set("color"):
                        o.color = color
                    o.kept = json.dumps(kept) if kept else ""


options.ACTIONS.update({
    "color_add": (do_color_add, "Add a color that the player picks, for example the color of the daytime running lights"),
    "target_add": (do_target_add, "Add the lights and the glasses of the selected objects, or the selected extra lights. The first one gives the default color"),
    "target_all": (do_target_all, "Add the other materials of the car that glow with the same function. A lamp often has more than one"),
    "target_empty": (do_target_empty, "Add an empty row, to pick a material"),
    "target_remove": (do_target_remove, "Remove the row. The material then has its own color"),
    "lamp_remove": (do_lamp_remove, "Remove the light from the list. It stays in the car"),
})


def register():
    bpy.app.handlers.load_post.append(upgrade)
    bpy.app.timers.register(upgrade, first_interval=0)  # for the open file


def unregister():
    if bpy.app.timers.is_registered(upgrade):
        bpy.app.timers.unregister(upgrade)
    bpy.app.handlers.load_post.remove(upgrade)
