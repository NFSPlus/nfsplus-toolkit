# The options of a car mod: the lists Show, Hide, Move, Materials and Glow of each choice, the preview in the scene, and the names of the
# sections for the export. The rules are those of the addon.
#
# The preview uses the delta transforms, the eye icon and the object links of the material slots. The location, the mesh and the
# materials of an object do not change, and the export turns the preview off.
import json
from contextlib import contextmanager

import bpy
from mathutils import Euler, Matrix, Quaternion, Vector

from . import materials
from .car import GEOMETRY, Panel, adopt, below, hint, is_backfire, is_collision, is_kit, is_light, is_mount, is_needle, make_root, root_of
from .textures import slug

# The body slots of the garage.
SLOTS = [("bumper_front", "Front bumper"), ("grille", "Grille"), ("bumper_rear", "Rear bumper"), ("fender_front", "Front fenders"),
         ("fender_rear", "Rear fenders"), ("skirts", "Side skirts"), ("hood", "Hood"), ("boot", "Boot"), ("roof", "Roof"), ("mirrors", "Mirrors"),
         ("canard_front", "Front canards"), ("canard_rear", "Rear canards"), ("splitter", "Splitter"), ("diffuser", "Diffuser"),
         ("exhaust_tips", "Exhaust"), ("headlights", "Headlights"), ("taillights", "Taillights"), ("spoiler", "Spoiler")]  # a new slot: at the end
# The numbers are in the .blend files: do not change them.
PLACES = [("body", "Body parts, own row", "A row at the end of Ride > Body parts", 0), ("vanity", "Vanity items", "A row in Ride > Vanity items", 1),
          ("interior", "Interior", "A row in Ride > Interior", 2)]
# The choices of these options are the stock parts in the select of a mount.
PLACES += [(k, "Interior: " + n, "The choices are the stock parts in the select %s of Ride > Interior. They need the empty MOUNT_%s" % (n, k.upper()), 3 + i)
           for i, (k, n) in enumerate((("steering_wheel", "Steering wheel"), ("seat_fl", "Front left seat"), ("seat_fr", "Front right seat")))]
MOUNTED = {"steering_wheel", "seat_fl", "seat_fr"}
PLACES += [(k, "Slot: " + n, "The choices fill the select %s of Ride > Body parts" % n, 10 + i) for i, (k, n) in enumerate(SLOTS)]
PLACES.insert(next(i for i, x in enumerate(PLACES) if x[0] == "roof"), PLACES.pop())  # Spoiler shows after Boot
SLOT_IDS = {k for k, _ in SLOTS}
NONE = -1
# What a color option can change in a material: the names of the properties in materials.py. The numbers are in the .blend files: do not change them.
WHAT = [("glass_tint", "Tint", "The color of the glass", 0)] + [(key, label, "The color of this glow", i + 1) for i, (key, label, *_) in enumerate(materials.LIGHT_COLORS)]
ALL = "ALL"
GLOWS = [(ALL, "All functions", "The brightness of the lamp. All its functions change together", 0)] + [
    (key, label, "Only this function: turn it off, or give it another color", i + 1) for i, (key, label, *_) in enumerate(materials.LIGHT_COLORS)]


# ---- the data -------------------------------------------------------------------------------------------------------------

_quiet = 0  # more than 0: a change of a property does not start the preview


@contextmanager
def quiet():
    global _quiet
    _quiet += 1
    try:
        yield
    finally:
        _quiet -= 1


def changed(self, context):
    if context and not _quiet and self.id_data is context.scene:
        preview(context)


def recolored(self, context):
    from . import colors
    if context and not _quiet and self.id_data is context.scene:
        colors.refresh(context)


def dimmed(self, context):
    from . import lights
    lights.redraw_views()


def refunctioned(self, context):
    """A row of Glow with a new function starts with the color of the material."""
    if self.material and self.what != ALL and not _quiet:
        with quiet():
            self.on, self.color = True, [min(v, 1) for v in getattr(self.material.nfsplus, self.what)]
    dimmed(self, context)


def retarget(self, context):
    """A row with a new material: a function that the material can have."""
    if self.material and not _quiet:
        kind = materials.resolve(self.material)[0]
        materials.own_glass(self.material)
        if (kind == "LIGHT") == (self.what == "glass_tint"):
            self.what = "light_headlight" if kind == "LIGHT" else "glass_tint"
    recolored(self, context)


class NFSPLUS_PG_row(bpy.types.PropertyGroup):
    object: bpy.props.PointerProperty(name="Object", type=bpy.types.Object, update=changed, poll=lambda self, ob: not is_mount(ob))


class NFSPLUS_PG_move(bpy.types.PropertyGroup):
    rows: bpy.props.CollectionProperty(type=NFSPLUS_PG_row)
    offset: bpy.props.FloatVectorProperty(name="Offset", subtype="TRANSLATION", unit="LENGTH", size=3, precision=4, update=changed)
    rotation: bpy.props.FloatVectorProperty(name="Rotation", subtype="EULER", unit="ROTATION", size=3, precision=3, update=changed,
                                            description="Around the center of the objects")
    pivot: bpy.props.FloatVectorProperty(size=3, subtype="XYZ")


class NFSPLUS_PG_swap(bpy.types.PropertyGroup):
    source: bpy.props.PointerProperty(name="Material", type=bpy.types.Material, update=changed, description="A material of the car")
    target: bpy.props.PointerProperty(name="Becomes", type=bpy.types.Material, update=changed, description="The material while this choice is selected")
    rows: bpy.props.CollectionProperty(type=NFSPLUS_PG_row)  # only these objects. Empty: all objects with the material


class NFSPLUS_PG_glow(bpy.types.PropertyGroup):
    """The glow of a material, or an extra light, in a choice (glow.py)."""
    kind: bpy.props.EnumProperty(items=[("MATERIAL", "Material", "", 0), ("LAMP", "Extra light", "", 1)])
    lamp: bpy.props.PointerProperty(name="Extra light", type=bpy.types.Object, update=dimmed, description="An extra light of the panel Mounts",
                                    poll=lambda self, ob: is_light(ob) and ob.nfsplus_light.extra)
    what: bpy.props.EnumProperty(name="Function", items=GLOWS, update=refunctioned)
    on: bpy.props.BoolProperty(name="On", default=True, update=changed, description="The light works with this choice")
    color: bpy.props.FloatVectorProperty(name="Color", subtype="COLOR", size=3, default=(1, 1, 1), min=0, max=1, update=dimmed, description="The color with this choice")
    material: bpy.props.PointerProperty(name="Material", type=bpy.types.Material, update=dimmed, description="A material that glows",
                                        poll=lambda self, mat: materials.resolve(mat)[0] in materials.LIT | {"GLOW"})
    level: bpy.props.FloatProperty(name="Glow", default=0, min=0, soft_max=1, max=100, precision=2, update=dimmed,
                                   description="0 is off, and 1 is the Brightness of the material. All functions of the material change")


class NFSPLUS_PG_when(bpy.types.PropertyGroup):
    option: bpy.props.IntProperty()
    choice: bpy.props.IntProperty()


class NFSPLUS_PG_target(bpy.types.PropertyGroup):
    """A color of a material that a color option changes."""
    material: bpy.props.PointerProperty(name="Material", type=bpy.types.Material, update=retarget, description="A material with the type Light or Glass",
                                        poll=lambda self, mat: materials.resolve(mat)[0] in materials.LIT)
    what: bpy.props.EnumProperty(name="Color of", items=WHAT, update=recolored)


class NFSPLUS_PG_lamp(bpy.types.PropertyGroup):
    object: bpy.props.PointerProperty(name="Extra light", type=bpy.types.Object, update=changed, poll=lambda self, ob: is_light(ob) and ob.nfsplus_light.extra)


class NFSPLUS_PG_choice(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", description="The name in the garage")
    id: bpy.props.StringProperty(name="Id", description="The garage saves this id. The first export writes it. Do not change it after the first upload")
    uid: bpy.props.IntProperty()
    show: bpy.props.CollectionProperty(type=NFSPLUS_PG_row)
    hide: bpy.props.CollectionProperty(type=NFSPLUS_PG_row)
    moves: bpy.props.CollectionProperty(type=NFSPLUS_PG_move)
    swaps: bpy.props.CollectionProperty(type=NFSPLUS_PG_swap)
    glows: bpy.props.CollectionProperty(type=NFSPLUS_PG_glow)
    when: bpy.props.CollectionProperty(type=NFSPLUS_PG_when)
    kept: bpy.props.StringProperty()  # JSON: the keys of a manifest that the toolkit has no fields for


_items = {}  # Blender does not keep the text of dynamic items


def choice_items(self, context):
    items = [(str(c.uid), c.name or "?", "", c.uid) for c in self.choices] or [("0", "No choice", "", 0)]
    key = self.id_data.name, self.uid
    if _items.get(key) != items:
        _items[key] = items
    return _items[key]


def picked_get(self):
    return self.choices[self.active].uid if 0 <= self.active < len(self.choices) else 0


def picked_set(self, value):
    self.active = next((i for i, c in enumerate(self.choices) if c.uid == value), 0)


class NFSPLUS_PG_option(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty(name="Name", description="The name in the garage")
    id: bpy.props.StringProperty(name="Id", description="The garage saves this id. The first export writes it. Do not change it after the first upload")
    uid: bpy.props.IntProperty()
    kind: bpy.props.EnumProperty(items=[("LIST", "List", "", 0), ("COLOR", "Color", "", 1)])
    place: bpy.props.EnumProperty(name="In the garage", items=PLACES, default="body", description="The place of the option in the garage of NFS+")
    choices: bpy.props.CollectionProperty(type=NFSPLUS_PG_choice)
    active: bpy.props.IntProperty(update=changed)
    picked: bpy.props.EnumProperty(name="Choice", items=choice_items, get=picked_get, set=picked_set, description="Show this choice in the scene")
    when: bpy.props.CollectionProperty(type=NFSPLUS_PG_when)
    # The fields of a color option (colors.py).
    color: bpy.props.FloatVectorProperty(name="Default color", subtype="COLOR", size=3, default=(1, 1, 1), min=0, max=1, update=recolored,
                                         description="The color before the player picks one. The view shows it in place of the color of the material")
    targets: bpy.props.CollectionProperty(type=NFSPLUS_PG_target)
    lamps: bpy.props.CollectionProperty(type=NFSPLUS_PG_lamp)
    beam: bpy.props.BoolProperty(name="Also the headlights on the road", description="The light on the road and the flares of the headlights get the same color")
    kept: bpy.props.StringProperty()


class NFSPLUS_PG_setup(bpy.types.PropertyGroup):
    name: bpy.props.StringProperty()
    choices: bpy.props.StringProperty()  # JSON: {the uid of an option: the uid of a choice}


class NFSPLUS_PG_ref(bpy.types.PropertyGroup):
    """A section name of a manifest in the kept keys. The export writes the new names of the sections of its objects."""
    text: bpy.props.StringProperty()
    rows: bpy.props.CollectionProperty(type=NFSPLUS_PG_row)
    material: bpy.props.PointerProperty(type=bpy.types.Material)


class NFSPLUS_PG_options(bpy.types.PropertyGroup):
    options: bpy.props.CollectionProperty(type=NFSPLUS_PG_option)
    active: bpy.props.IntProperty()
    show_all: bpy.props.BoolProperty(name="Show all", update=changed, description="Show each choice at the same time, with no moves")
    setups: bpy.props.CollectionProperty(type=NFSPLUS_PG_setup)
    refs: bpy.props.CollectionProperty(type=NFSPLUS_PG_ref)
    kept: bpy.props.StringProperty()  # the root of the manifest
    kept_part: bpy.props.StringProperty()  # its part
    source: bpy.props.StringProperty()  # the folder of the manifest, for its files
    record: bpy.props.IntVectorProperty(size=3, default=(NONE, NONE, NONE))  # the uid of the option and of the choice, the entry


class NFSPLUS_PG_swapped(bpy.types.PropertyGroup):
    slot: bpy.props.IntProperty()
    link: bpy.props.StringProperty()
    before: bpy.props.PointerProperty(type=bpy.types.Material)
    now: bpy.props.PointerProperty(type=bpy.types.Material)


class NFSPLUS_PG_state(bpy.types.PropertyGroup):
    """What the preview changed on an object."""
    hidden: bpy.props.BoolProperty()
    render: bpy.props.BoolProperty()  # hide_render of the modder
    placed: bpy.props.BoolProperty()
    location: bpy.props.FloatVectorProperty(size=3)  # the delta transforms of the modder
    euler: bpy.props.FloatVectorProperty(size=3)
    quaternion: bpy.props.FloatVectorProperty(size=4)
    swapped: bpy.props.CollectionProperty(type=NFSPLUS_PG_swapped)
    # Record: the transforms and the place of the object at the start, and the moves of the options below.
    rec_location: bpy.props.FloatVectorProperty(size=3)
    rec_euler: bpy.props.FloatVectorProperty(size=3)
    rec_quaternion: bpy.props.FloatVectorProperty(size=4)
    rec_axis: bpy.props.FloatVectorProperty(size=4)
    rec_scale: bpy.props.FloatVectorProperty(size=3)
    rec_world: bpy.props.FloatVectorProperty(size=16)
    rec_later: bpy.props.FloatVectorProperty(size=16)


def loads(text):
    try:
        return json.loads(text) if text else {}
    except ValueError:
        return {}


def new_uid(p):
    return 1 + max([0] + [x.uid for o in p.options for x in (o, *o.choices)])


def active_option(p):
    return p.options[p.active] if 0 <= p.active < len(p.options) else None


def active_choice(o):
    return o.choices[o.active] if o and 0 <= o.active < len(o.choices) else None


# ---- the rules of the addon ----------------------------------------------------------------------------------------------------

def met(when, picks):
    """picks: the uid of the choice of each option above, None for an option that is off. A condition on another option does not count."""
    names = {}
    for w in when:
        names.setdefault(w.option, set()).add(w.choice)
    return all(picks[o] in choices for o, choices in names.items() if o in picks)


def picked(p):
    """[(option, choice)] of the scene. choice is None when the option is off."""
    out, picks = [], {}
    for o in p.options:
        choice = None
        if o.kind == "LIST":
            able = [c for c in o.choices if met(c.when, picks)] if met(o.when, picks) else []
            now = active_choice(o)
            choice = next((c for c in able if now and c.uid == now.uid), able[0] if able else None)
            picks[o.uid] = choice.uid if choice else None
        out.append((o, choice))
    return out


class Members:
    """The objects of the car. An object in a list brings the objects under it."""

    def __init__(self, root):
        self.inside, self.kids = set(below(root)) if root else set(), {}
        for ob in self.inside:
            self.kids.setdefault(ob.parent, []).append(ob)

    def of(self, rows):
        return self.under(r.object for r in rows)

    def under(self, objects):
        out, open_ = {}, [ob for ob in objects if ob in self.inside]
        while open_:
            ob = open_.pop()
            if ob not in out:
                out[ob] = None
                open_ += self.kids.get(ob, [])
        return list(out)


def is_part(ob):
    return ob.type in GEOMETRY and not is_collision(ob)


def matrix_of(m):
    """The change of the place by a Move entry: a rotation about the pivot, then the offset."""
    pivot = Vector(m.pivot)
    return Matrix.Translation(pivot + Vector(m.offset)) @ Euler(m.rotation).to_matrix().to_4x4() @ Matrix.Translation(-pivot)


def resolve(p, members):
    """What the selected choices do: (hidden objects, {object: its change of place}, [(material, its new material, its objects or None for all)])."""
    hide, out, keep, places, swaps = set(), set(), set(), {}, []
    for o, c in picked(p):
        if c is None:  # an option that is off changes nothing, but its extra lights, its backfire points and its needles stay off
            hide.update(ob for x in o.choices for ob in members.of(x.show) if ob.type == "EMPTY" and (ob.nfsplus_light.extra or is_backfire(ob) or is_needle(ob)))
            continue
        shows = {x.uid: members.of(x.show) for x in o.choices}
        lit = {g.lamp for g in c.glows if g.kind == "LAMP" and g.on}  # the list Glow turns these extra lights on
        others = {ob for uid, obs in shows.items() if uid != c.uid for ob in obs} - lit
        hide.update(set(members.of(c.hide)) - lit)
        if any(map(is_part, shows[c.uid])):
            keep.update(shows[c.uid])
            out |= others
        else:  # an object that is in the Show lists of more than one choice stays
            hide |= others - set(shows[c.uid])
        for ob, m in {ob: m for m in c.moves for ob in members.of(m.rows)}.items():  # the last entry of an object counts
            places[ob] = matrix_of(m) @ places.get(ob, Matrix())
        swaps += [(s.source, s.target, set(members.of(s.rows)) if len(s.rows) else None) for s in c.swaps if s.source and s.target]
    return hide | (out - keep), places, swaps


# ---- the preview --------------------------------------------------------------------------------------------------------------------

def flat(m):
    return [x for row in m for x in row]


def square(values):
    return Matrix([values[i:i + 4] for i in range(0, 16, 4)])


def world_of(ob, cache):
    """The world matrix from the transforms. Blender does not update matrix_world of a hidden object."""
    if ob not in cache:
        if ob.parent is None and not ob.constraints:
            cache[ob] = ob.matrix_basis.copy()
        elif ob.parent and ob.parent_type == "OBJECT" and not ob.constraints:
            cache[ob] = world_of(ob.parent, cache) @ ob.matrix_parent_inverse @ ob.matrix_basis
        else:
            cache[ob] = ob.matrix_world.copy()
    return cache[ob]


def undo_places(objects):
    for ob in objects:
        s = ob.nfsplus_state
        if s.placed:
            ob.delta_location, ob.delta_rotation_euler, ob.delta_rotation_quaternion = s.location, s.euler, s.quaternion
            s.placed = False


def undo_swaps(objects):
    for ob in objects:
        s = ob.nfsplus_state
        if not s.swapped:
            continue
        for x in s.swapped:
            if x.slot < len(ob.material_slots):
                slot = ob.material_slots[x.slot]
                new = slot.material if slot.material is not x.now else None  # the modder gave another material
                if x.link == "DATA":
                    slot.material = None
                    slot.link = "DATA"
                else:
                    slot.material = x.before
                if new:
                    slot.material = new
        s.swapped.clear()


def place_objects(context, members, places):
    """Show the changes of place with the delta transforms. With Ignore locations, the parts also go to their place in the car."""
    ignore = context.scene.nfsplus.ignore_location
    before, now = {}, {}
    for ob in members.inside:  # before the first change
        world_of(ob, before)

    def target(ob):
        if ob in now:
            return now[ob]
        if ob not in members.inside or not ob.parent or ob.parent_type != "OBJECT" or ob.constraints:
            now[ob] = world_of(ob, before)
            return now[ob]
        old = world_of(ob.parent, before) @ ob.matrix_parent_inverse
        frame = target(ob.parent) @ ob.matrix_parent_inverse
        basis = ob.matrix_basis.copy()
        home = Vector() if ignore and is_part(ob) else basis.translation.copy()
        change = frame.inverted_safe() @ places.get(ob, Matrix()) @ old
        place, turn = change @ home, change.to_quaternion()
        shift, turned = place - basis.translation, Vector(turn[1:]).length > 1e-5
        if shift.length > 1e-6 or turned:
            s = ob.nfsplus_state
            s.location, s.euler, s.quaternion, s.placed = ob.delta_location, ob.delta_rotation_euler, ob.delta_rotation_quaternion, True
            ob.delta_location = Vector(s.location) + shift
            ob.delta_rotation_quaternion = turn @ Quaternion(s.quaternion)
            order = ob.rotation_mode if len(ob.rotation_mode) == 3 else "XYZ"
            if turned:
                ob.delta_rotation_euler = (turn.to_matrix() @ Euler(s.euler, order).to_matrix()).to_euler(order)
            basis = Matrix.Translation(place) @ (turn.to_matrix() @ basis.to_3x3()).to_4x4()
        now[ob] = frame @ basis
        return now[ob]

    for ob in members.inside:
        target(ob)


def swapped(c):
    """The materials that a choice changes on all their objects."""
    return {s.source for s in c.swaps if s.source and s.target and not len(s.rows)}


def swap_materials(members, swaps):
    """swaps: as resolve gives them. The last one counts."""
    for ob in members.inside:
        for i, slot in enumerate(ob.material_slots):
            new = next((b for a, b, objects in reversed(swaps) if a == slot.material and (objects is None or ob in objects)), None)
            if new and new != slot.material:
                x = ob.nfsplus_state.swapped.add()
                x.slot, x.link, x.before, x.now = i, slot.link, slot.material, new
                slot.link = "OBJECT"
                slot.material = new


def set_hidden(context, ob, hidden):
    s = ob.nfsplus_state
    if hidden == s.hidden and not hidden:
        return
    if hidden and not s.hidden:
        s.render = ob.hide_render
    ob.hide_render = hidden or s.render
    s.hidden = hidden
    if context.view_layer.objects.get(ob.name) is ob:
        ob.hide_set(hidden)


_off = 0  # more than 0: the preview is off (suspended)


def preview(context):
    """Show the selected choices in the scene."""
    p, root = context.scene.nfsplus_options, root_of(context)
    if p.record[0] != NONE:
        stop_record(context)
    objects = list(context.scene.objects)
    undo_places(objects)
    undo_swaps(objects)
    members, hidden, places, turned = Members(root), set(), {}, {}
    chosen = p.options and not p.show_all and not _off
    if chosen:
        hidden, places, swaps = resolve(p, members)
    if not _off:
        from . import needles
        turned = needles.turns(members, hidden)
        hidden |= needles.unused(members, hidden)
    if chosen or turned:
        place_objects(context, members, {**places, **{ob: places.get(ob, Matrix()) @ m for ob, m in turned.items()}})
    if chosen:
        swap_materials(members, swaps)
        for i, (o, c) in enumerate(picked(p)):  # a click shows the objects of the choice, also when their eye icon is off
            for ob in members.of(c.show) if c and i == p.active else ():
                if ob not in hidden and context.view_layer.objects.get(ob.name) is ob and ob.hide_get():
                    ob.hide_set(False)
    for ob in objects:
        set_hidden(context, ob, ob in hidden)
    if any(o.kind == "COLOR" for o in p.options):  # a choice can turn a color option on or off
        from . import colors
        colors.refresh(context)
    elif any(len(c.glows) for o in p.options for c in o.choices):
        dimmed(p, context)


@contextmanager
def suspended(context):
    """The scene with no preview: all choices, no moves, the materials of the modder."""
    global _off
    p = context.scene.nfsplus_options
    if p.record[0] != NONE:
        stop_record(context)
    busy = _off == 0 and any(s.hidden or s.placed or s.swapped for s in (ob.nfsplus_state for ob in context.scene.objects))
    _off += 1
    try:
        if busy:
            preview(context)
            context.view_layer.update()
        yield
    finally:
        _off -= 1
        if busy:
            preview(context)


# ---- Record ----------------------------------------------------------------------------------------------------------------------------

def center_of(objects, cache=None):
    """The center of the box around the objects at their place in the car."""
    cache, points = {} if cache is None else cache, []
    for ob in objects:
        if is_part(ob):
            m = world_of(ob, cache)
            points += [m @ Vector(v) for v in ob.bound_box]
    if not points:
        return Vector()
    return Vector((min(v[k] for v in points) + max(v[k] for v in points)) / 2 for k in range(3))


def home_center(context, objects):
    """center_of with no preview, and with the locations as in the export."""
    with suspended(context):
        if not context.scene.nfsplus.ignore_location:
            return center_of(objects)
        cache = {}
        for ob in objects:
            basis = ob.matrix_basis.copy()
            basis.translation = 0, 0, 0
            parent = world_of(ob.parent, {}) @ ob.matrix_parent_inverse if ob.parent else Matrix()
            cache[ob] = parent @ basis
        return center_of(objects, cache)


def start_record(context, index):
    p = context.scene.nfsplus_options
    o = active_option(p)
    c = active_choice(o)
    p.show_all = False
    preview(context)
    now, cache = picked(p), {}
    if not any(x and x.uid == c.uid for _, x in now):
        return "The conditions of this choice are not met"
    members = Members(root_of(context))
    later = [x for i, (_, x) in enumerate(now) if x and i > p.active]
    objects = [r.object for r in c.moves[index].rows if r.object in members.inside]
    for ob in objects:
        s, after = ob.nfsplus_state, Matrix()
        for x in later:
            for m in reversed(x.moves):
                if ob in members.of(m.rows):
                    after = matrix_of(m) @ after
                    break
        s.rec_location, s.rec_euler, s.rec_quaternion = ob.location, ob.rotation_euler, ob.rotation_quaternion
        s.rec_axis, s.rec_scale = ob.rotation_axis_angle, ob.scale
        s.rec_world, s.rec_later = flat(world_of(ob, cache)), flat(after)
        ob.hide_set(False)
    p.record = o.uid, c.uid, index
    return None if objects else "The entry has no object"


def stop_record(context):
    """Take the change of the objects since start_record into the Move entry. Objects that moved in different ways get their own entries."""
    p = context.scene.nfsplus_options
    o = next((o for o in p.options if o.uid == p.record[0]), None)
    c = next((c for c in o.choices if c.uid == p.record[1]), None) if o else None
    index = p.record[2]
    p.record = (NONE, NONE, NONE)
    if c is None or index >= len(c.moves):
        return
    entry, cache, groups = c.moves[index], {}, []
    objects = [r.object for r in entry.rows if r.object and r.object.name in context.scene.objects]
    old = matrix_of(entry)
    for ob in objects:
        s = ob.nfsplus_state
        then, now = square(s.rec_world), world_of(ob, cache).copy()
        turn = (now.to_quaternion() @ then.to_quaternion().inverted()).to_matrix().to_4x4()
        change = Matrix.Translation(now.translation - turn @ then.translation) @ turn
        later = square(s.rec_later)
        new = later.inverted_safe() @ change @ later @ old
        group = next((g for g in groups if max(abs(a - b) for a, b in zip(flat(g[0]), flat(new))) < 1e-4), None)
        if group:
            group[1].append(ob)
        else:
            groups.append((new, [ob]))
    for ob in objects:  # the place of the modder comes back
        s = ob.nfsplus_state
        ob.location, ob.rotation_euler, ob.rotation_quaternion = s.rec_location, s.rec_euler, s.rec_quaternion
        ob.rotation_axis_angle, ob.scale = s.rec_axis, s.rec_scale
    pivot = Vector(entry.pivot)
    with quiet():
        for k, (m, obs) in enumerate(groups):
            if k:
                entry = c.moves.add()
                entry.pivot = pivot
            entry.rows.clear()
            for ob in obs:
                entry.rows.add().object = ob
            entry.offset, entry.rotation = m @ pivot - pivot, m.to_euler("XYZ")


# ---- the names of the sections --------------------------------------------------------------------------------------------------------------

def camel(text, size):
    """A part of a section name: no _, and no m at its end, because m_carbon and m_paint are tokens of the livery."""
    out = "".join(w[:1].upper() + w[1:] for w in slug(text).split("_"))[:size] or "X"
    return out + "0" if out[-1] in "mM" else out


class Plan:
    """The groups of the objects. The objects in the same lists make one group, and a group has one start for its section names."""

    def __init__(self, context, prefix_of):
        self.p, self.members = context.scene.nfsplus_options, Members(root_of(context))
        self.keys, self.names = {}, {}
        from . import interior, needles
        still = needles.objects_in(context)  # the game cannot move a needle with a choice
        # The export gives other names to objects for a short time, thus these names come from the start.
        mounted = interior.prefixes(self.p, self.members)  # the stock parts at the mounts of the interior mods
        self.prefix = {ob: mounted.get(ob) or prefix_of(ob) for ob in self.members.inside}
        self.pieces = {ob: ob.name.split(".")[0].upper() for ob in self.members.inside if is_collision(ob)}
        inside = {}
        for o in self.p.options:
            for c in o.choices:
                lists = [(("show", o.uid, c.uid), c.show), (("hide", o.uid, c.uid), c.hide)]
                lists += [(("move", o.uid, c.uid, i), m.rows) for i, m in enumerate(c.moves)]
                lists += [(("swap", o.uid, c.uid, i), s.rows) for i, s in enumerate(c.swaps)]
                for element, rows in lists:
                    for ob in filter(is_part, self.members.of(rows)):
                        if element[0] != "move" or ob not in still:
                            inside.setdefault(ob, []).append(element)
        for i, r in enumerate(self.p.refs):
            for ob in filter(is_part, self.members.of(r.rows)):
                inside.setdefault(ob, []).append(("ref", i))
        for ob, elements in inside.items():
            self.keys[ob] = tuple(sorted(set(elements), key=str))

    def name_groups(self, plain):
        """plain: the names of the sections with no group. A pattern must not match another section by accident."""
        options = {o.uid: (i, o) for i, o in enumerate(self.p.options)}
        choices = {c.uid: (i, c) for o in self.p.options for i, c in enumerate(o.choices)}
        first, used, plain = {}, set(), [n.lower() for n in plain]
        for ob in sorted(self.keys, key=lambda ob: ob.name.lower()):
            first.setdefault(self.keys[ob], ob)
        for key, ob in sorted(first.items(), key=lambda x: (len(x[0]), x[1].name.lower())):
            shows = sorted((e for e in key if e[0] == "show"), key=lambda e: (options[e[1]][0], choices[e[2]][0]))
            shows = [e for e in shows if e[1] == shows[0][1]]
            name = ob.name.split(".")[0]
            if shows:
                left, right = camel(options[shows[0][1]][1].name, 14), camel("_".join(choices[e[2]][1].name for e in shows), 16)
                others = [camel(name, 16)]
            else:
                left, right, others = "Body", camel(name, 16), []
            tries = [right] + others + ["%s%d" % (right[:14], n) for n in range(2, 1000)]
            self.names[key] = next(n for n in (left + "_" + t for t in tries)
                                   if n.lower() not in used and not any(x.startswith(n.lower() + "_") for x in plain))
            used.add(self.names[key].lower())

    def start(self, ob):
        """The start of the section names of an object: its mount and its group, with their _."""
        return self.prefix.get(ob, "") + (self.names[self.keys[ob]] + "_" if ob in self.keys else "")

    def patterns(self, *elements):
        """The starts of the names of all sections in one of the lists."""
        wanted = set(elements)
        return sorted({self.start(ob) for ob, key in self.keys.items() if wanted & set(key)})


def fix_ids(p):
    """Write the empty ids from the names, each one time. A new name then does not change the saved choices of the players."""
    for items in [p.options] + [o.choices for o in p.options]:
        used = {x.id.lower() for x in items if x.id}
        for x in items:
            if not x.id:
                x.id = materials.unique(slug(x.name).lower() or "option", used)


def numbers(values, digits=4):
    return [round(v, digits) + 0.0 for v in values]


def to_car(v):
    """A point or an offset in the frame of the car: x left, y up, z forward."""
    return v[0], v[2], -v[1]


AXES = Matrix(((1, 0, 0), (0, 0, 1), (0, -1, 0)))


def angles_of(rotation):
    """yaw, pitch, roll of the car from a rotation of Blender."""
    e = (AXES @ rotation.to_matrix() @ AXES.transposed()).to_euler("ZXY")
    return [180 / 3.141592653589793 * x for x in (e.y, e.x, e.z)]


def rotation_of(angles):
    y, x, z = (3.141592653589793 / 180 * a for a in angles)
    return (AXES.transposed() @ Euler((x, y, z), "ZXY").to_matrix() @ AXES).to_euler("XYZ")


def refs_of(p, plan, sections_of):
    """{a section name of the read manifest: the new names}. None: its objects are in another part of the kit."""
    out = {}
    for r in p.refs:
        objects = plan.members.of(r.rows)
        elsewhere = not objects and any(x.object and x.object.name in bpy.context.scene.objects for x in r.rows)
        out[r.text] = None if elsewhere and is_kit(bpy.context) else [n for ob in objects for n in sections_of(ob, r.material)]
    return out


def of_part(entries):
    """The options that a part of a kit needs: the ones that change it, and the ones that their conditions name."""
    def works(x):
        if x.get("kind") == "color":
            return "sections" in x
        return bool(set(x) - {"id", "name", "when", "choices"}) or any(set(c) - {"id", "name", "when"} for c in x["choices"])

    wanted, before = {x["id"] for x in entries if works(x)}, None
    while wanted != before:
        before = set(wanted)
        for x in entries:
            if x["id"] in wanted:
                wanted.update(*(y.get("when") or () for y in [x, *x.get("choices", ())]))
    return [x for x in entries if x["id"] in wanted]


def option_entries(p, plan, sections_of, change_of, notes, more_of=lambda uid: {}, color_of=None):
    """The "options" of the manifest. sections_of(object, material or None): the names of its sections. change_of(choice, its kept
    "sections"): the "sections" with the lists Materials and Glow. more_of(the uid of a choice): its "lights" and "mounts" (road.py) and its "backfire" (exhaust.py).
    color_of(option, its kept keys): the fields of a color option (colors.py)."""
    ids = {x.uid: x.id for o in p.options for x in (o, *o.choices)}
    refs = refs_of(p, plan, sections_of)
    out, above, kit = [], set(), is_kit(bpy.context)  # the options of a part mod have no place: they are in the select of its slot

    def conditions(when):
        names = {}
        for w in when:
            if w.option in above and w.choice in ids:
                names.setdefault(ids[w.option], []).append(ids[w.choice])
        return {o: c[0] if len(c) == 1 else c for o, c in names.items()}

    for o in p.options:
        entry = {"id": o.id, "name": o.name.strip() or o.id}
        if not kit:
            entry["slot" if o.place in SLOT_IDS else "category"] = "interior" if o.place in MOUNTED else o.place
        if o.place in MOUNTED and o.kind == "LIST" and not kit:
            entry["mount"] = o.place.upper()
        kept = translate(loads(o.kept), refs, notes)
        if conditions(o.when):
            entry["when"] = conditions(o.when)
        if o.kind == "COLOR":
            out.append({**entry, **color_of(o, kept)})
            continue
        entry["choices"] = []
        with_parts = {c.uid for c in o.choices if any(map(is_part, plan.members.of(c.show)))}
        for c in o.choices:
            x = {"id": c.id, "name": c.name.strip() or c.id}
            if conditions(c.when):
                x["when"] = conditions(c.when)
            show, hide = plan.patterns(("show", o.uid, c.uid)), [("hide", o.uid, c.uid)]
            if show:
                x["show"] = show
            elif with_parts:  # no objects: the objects of the other choices go out
                hide += [("show", o.uid, uid) for uid in with_parts]
            if plan.patterns(*hide):
                x["hide"] = plan.patterns(*hide)
            moves = []
            for i, m in enumerate(c.moves):
                turn = Euler(m.rotation)
                offset, angles = numbers(to_car(m.offset)), numbers(angles_of(turn))
                sections = plan.patterns(("move", o.uid, c.uid, i))
                if sections and (any(offset) or any(angles)):
                    y = {"sections": sections, "offset": offset}
                    if any(angles):
                        y.update(rotation=angles, pivot=numbers(to_car(m.pivot)))
                    moves.append(y)
            if moves:
                x["move"] = moves
            pieces = sorted({plan.pieces[ob] for ob in plan.members.of(c.show) if ob in plan.pieces} - {"COLLISION"})
            if pieces:
                x["collision"] = pieces
            old = translate(loads(c.kept), refs, notes)
            changes = change_of(c, old.pop("sections", {}))
            if changes:
                x["sections"] = changes
            if "collision" in old:
                x["collision"] = sorted(set(old.pop("collision")) | set(pieces))
            for k, mine in more_of(c.uid).items():
                kept_ones = old.pop(k, {})
                if isinstance(mine, list):
                    x[k] = mine
                    continue
                x[k] = {**kept_ones, **{n: {**kept_ones.get(n, {}), **v} if isinstance(v, dict) else v for n, v in mine.items()}}
            entry["choices"].append({**x, **old})
        entry.update({k: v for k, v in kept.items() if k not in entry})
        if entry["choices"]:
            out.append(entry)
        above.add(o.uid)
    return of_part(out) if kit else out


def translate(kept, refs, notes):
    """The kept keys with the new section names."""
    def names(text):
        found = refs.get(text)
        if text in refs and found is None:
            return []
        if not found:
            notes.append("no object for the section %s of the manifest" % text)
        return found or [text]

    if isinstance(kept.get("sections"), dict):
        before, kept["sections"] = kept["sections"], {n: v for text, v in kept["sections"].items() for n in names(text)}
        if before and not kept["sections"]:
            del kept["sections"]
    for x in kept.get("backfire") or []:
        if x.get("section"):
            x["section"] = (names(x["section"]) or [x["section"]])[0]
    return kept


# ---- the checks ----------------------------------------------------------------------------------------------------------------------------

def check(context, add):
    p, root = context.scene.nfsplus_options, root_of(context)
    members, above, ids = Members(root), set(), set()
    for o in p.options:
        name = o.name.strip() or "An option"
        if not o.name.strip():
            add("ERROR", "An option has no name")
        if o.id and o.id.lower() in ids:
            add("ERROR", "Two options have the id %s" % o.id)
        ids.add(o.id.lower())
        if o.kind == "LIST" and not o.choices:
            add("WARNING", "The option %s has no choices" % name)
        own = [c.id.lower() for c in o.choices if c.id]
        if len(own) != len(set(own)):
            add("ERROR", "Two choices of %s have the same id" % name)
        for c in o.choices:
            label = "%s > %s" % (name, c.name.strip() or "?")
            if not c.name.strip():
                add("ERROR", "A choice of %s has no name" % name)
            for rows in [c.show, c.hide] + [m.rows for m in c.moves] + [s.rows for s in c.swaps]:
                for r in rows:
                    if r.object is None or context.scene.objects.get(r.object.name) is not r.object:
                        add("WARNING", "%s: an object of a list does not exist" % label)
                    elif r.object not in members.inside:
                        add("WARNING", "%s: %s is not under the car" % (label, r.object.name), r.object)
            both = set(members.of(c.show)) & set(members.of(c.hide))
            for ob in list(both)[:1]:
                add("ERROR", "%s: %s is in Show and in Hide" % (label, ob.name), ob)
            for ob in members.of(c.hide):
                if is_collision(ob):
                    add("WARNING", "%s: a choice cannot hide the collision %s. Put it into Show of the other choices" % (label, ob.name), ob)
            for ob in members.of(c.show):
                if is_collision(ob) and ob.name.split(".")[0].upper() == "COLLISION":
                    add("WARNING", "%s: COLLISION is always on. Give a piece a name, for example COLLISION_WIDE" % label, ob)
            moved = [ob for m in c.moves for ob in members.of(m.rows)]
            for ob in {ob for ob in moved if moved.count(ob) > 1}:
                add("WARNING", "%s: %s is in two Move entries. The last one counts" % (label, ob.name), ob)
            for s in c.swaps:
                if not s.source or not s.target:
                    add("WARNING", "%s: a row of Materials is not complete" % label)
                    continue
                if len(s.rows):
                    listed, using = set(members.of(s.rows)), [ob for ob in members.inside if is_part(ob) and any(x.material == s.source for x in ob.material_slots)]
                    rest = sorted((ob for ob in using if ob not in listed), key=lambda ob: ob.name.lower())
                    if not listed.intersection(using):
                        add("WARNING", "%s: no object of the row %s in Materials has this material" % (label, s.source.name))
                    elif rest:
                        add("INFO", "%s changes %s only on some objects. These have it too and do not change: %s" % (label, s.source.name, ", ".join(ob.name for ob in rest[:5])), rest[0])
                kind, value = materials.resolve(s.target)
                if kind in {"TRIM", "PLATE"} or kind == "SWATCH" and value.startswith("heat_"):
                    add("ERROR", "%s: a choice cannot change a material to %s. Use a copy of the object in Show" % (label, s.target.name))
        for when in [o.when] + [c.when for c in o.choices]:
            if any(w.option not in above for w in when):
                add("WARNING", "%s: a condition names an option that is not above it. The game does not use it" % name)
                break
        above.add(o.uid)
    for r in p.refs:
        if any(x.object is None or context.scene.objects.get(x.object.name) is not x.object for x in r.rows):
            add("WARNING", "The manifest changes the section %s, but one of its objects is gone. A new object does not get the change" % r.text.split("#")[0])


# ---- the operator --------------------------------------------------------------------------------------------------------------------------------

def rows_of(p, where, index):
    c = active_choice(active_option(p))
    if c is None:
        return None
    if where == "move":
        return c.moves[index].rows if index < len(c.moves) else None
    if where == "swap":
        return c.swaps[index].rows if index < len(c.swaps) else None
    return getattr(c, where)


def do_option_add(context, p, op):
    o = p.options.add()
    o.uid, o.name = new_uid(p), "Option %d" % len(p.options)
    p.active = len(p.options) - 1
    do_choice_add(context, p, op)


def do_choice_add(context, p, op):
    o = active_option(p)
    c = o.choices.add()
    c.uid, c.name = new_uid(p), "Stock" if len(o.choices) == 1 else "Choice %d" % len(o.choices)
    o.active = len(o.choices) - 1


def forget(p, uids):
    """Remove the conditions on a removed option or choice."""
    for when in [x.when for o in p.options for x in (o, *o.choices)]:
        for i in reversed(range(len(when))):
            if when[i].option in uids or when[i].choice in uids:
                when.remove(i)


def do_option_remove(context, p, op):
    o = active_option(p)
    uids = {o.uid, *(c.uid for c in o.choices)}
    p.options.remove(p.active)
    p.active = max(0, min(p.active, len(p.options) - 1))
    forget(p, uids)
    from . import colors
    colors.refresh(context)


def do_choice_remove(context, p, op):
    o = active_option(p)
    uid = o.choices[o.active].uid
    o.choices.remove(o.active)
    o.active = max(0, min(o.active, len(o.choices) - 1))
    forget(p, {uid})


def shift(items, index, by):
    to = index + by
    if 0 <= to < len(items):
        items.move(index, to)
        return to
    return index


def do_option_move(context, p, op):
    p.active = shift(p.options, p.active, op.index)


def do_choice_move(context, p, op):
    o = active_option(p)
    o.active = shift(o.choices, o.active, op.index)


def do_rows_add(context, p, op):
    c = active_choice(active_option(p))
    root = root_of(context) or make_root(context)
    objects = [ob for ob in context.selected_objects if ob is not root and (not is_mount(ob) or is_light(ob) or is_backfire(ob) or is_needle(ob))]
    if not objects:
        return "Select objects"
    chosen = set(objects)
    objects = [ob for ob in objects if not any(q in chosen for q in parents(ob))]  # an object comes with its parent
    for ob in objects:
        adopt(context, ob)
    if op.where == "move" and op.index >= len(c.moves):
        m = c.moves.add()
        m.pivot = home_center(context, Members(root).under(objects))
    rows = rows_of(p, op.where, op.index)
    have = {r.object for r in rows}
    for ob in sorted(objects, key=lambda ob: ob.name.lower()):
        if ob not in have:
            rows.add().object = ob
    inside = Members(root).inside
    outside = [ob.name for ob in objects if ob not in inside]
    if outside:
        op.report({"WARNING"}, "Not under the car: " + ", ".join(outside[:5]))


def parents(ob):
    while ob.parent:
        ob = ob.parent
        yield ob


def missing(o, c):
    """[(another choice of the option, the objects of its Show list that the choice does not have)]."""
    have = {r.object for r in c.show}
    found = [(x, [r.object for r in x.show if r.object and r.object not in have]) for x in o.choices if x.uid != c.uid]
    return [(x, objects) for x, objects in found if objects]


def do_rows_copy(context, p, op):
    o = active_option(p)
    c = active_choice(o)
    for objects in [objects for x, objects in missing(o, c) if x.uid == op.index]:
        for ob in objects:
            c.show.add().object = ob


def do_row_empty(context, p, op):
    rows_of(p, op.where, op.index).add()


def do_row_remove(context, p, op):
    rows = rows_of(p, op.where, op.index)
    rows.remove(op.row)
    if op.where == "move" and not len(rows):
        active_choice(active_option(p)).moves.remove(op.index)


def do_move_reset(context, p, op):
    m = active_choice(active_option(p)).moves[op.index]
    m.offset, m.rotation = (0, 0, 0), (0, 0, 0)


def do_record(context, p, op):
    if p.record[0] == NONE:
        return start_record(context, op.index)
    stop_record(context)


def do_swap_add(context, p, op):
    s = active_choice(active_option(p)).swaps.add()
    ob = context.object
    if ob and ob.active_material:
        s.source = next((x.before for x in ob.nfsplus_state.swapped if x.slot == ob.active_material_index), ob.active_material)


def do_swap_new(context, p, op):
    from . import looks
    c = active_choice(active_option(p))
    s = c.swaps[op.index]
    if not s.source:
        return "Select the material before first"
    s.target = looks.copy_of(s.target or s.source, c)


def do_swap_remove(context, p, op):
    active_choice(active_option(p)).swaps.remove(op.index)


def owner_of(p, op):
    o = active_option(p)
    return o if op.where == "option" else active_choice(o)


def do_when(context, p, op):
    """index: the uid of an option above, row: the uid of its choice. A second click removes the pair."""
    when = owner_of(p, op).when
    for i, w in enumerate(when):
        if (w.option, w.choice) == (op.index, op.row):
            when.remove(i)
            return
    w = when.add()
    w.option, w.choice = op.index, op.row


def do_open(context, p, op):
    for i, o in enumerate(p.options):
        if o.uid == op.index:
            p.active = i
        for k, c in enumerate(o.choices):
            if c.uid == op.index:
                p.active, o.active = i, k


def do_default(context, p, op):
    for o in p.options:
        o.active = 0


def do_setup(context, p, op):
    choices = {int(a): b for a, b in loads(p.setups[op.index].choices).items()}
    for o in p.options:
        o.active = next((i for i, c in enumerate(o.choices) if c.uid == choices.get(o.uid)), o.active)


def do_setup_remove(context, p, op):
    p.setups.remove(op.index)


def do_kept_clear(context, p, op):
    owner = owner_of(p, op) if op.where else None
    if owner:
        owner.kept = ""
    else:
        p.kept = p.kept_part = p.source = ""


ACTIONS = {
    "option_add": (do_option_add, "Add an option, for example Front bumper"),
    "option_remove": (do_option_remove, "Remove the option. Its objects stay in the car"),
    "option_move": (do_option_move, "Move the option in the list. The garage has the same order. A condition can only name an option above"),
    "choice_add": (do_choice_add, "Add a choice"),
    "choice_remove": (do_choice_remove, "Remove the choice. Its objects stay in the car"),
    "choice_move": (do_choice_move, "Move the choice in the list. The first choice is the default"),
    "rows_add": (do_rows_add, "Add the selected objects to the list"),
    "rows_copy": (do_rows_copy, "Show the objects of this choice here too"),
    "row_empty": (do_row_empty, "Add an empty row, to pick an object"),
    "row_remove": (do_row_remove, "Remove the object from the list. It stays in the car"),
    "move_reset": (do_move_reset, "Put the objects back to their place"),
    "record": (do_record, "Move and turn the objects in the 3D view between Record and Stop. Only this choice moves them. Their place in the other choices stays"),
    "swap_add": (do_swap_add, "Add a material that this choice changes. It starts with the material of the active object"),
    "swap_new": (do_swap_new, "Make a new material for this choice. It starts as a copy. Select an object to change it in the panel Material"),
    "swap_remove": (do_swap_remove, "Remove the row"),
    "when": (do_when, "Available with this choice. No choice of an option selected: the option does not count"),
    "open": (do_open, "Open this choice"),
    "default": (do_default, "Select the first choice of each option, as a new car in the game"),
    "setup": (do_setup, "Select the choices of this setup"),
    "setup_remove": (do_setup_remove, "Remove the setup"),
    "kept_clear": (do_kept_clear, "Remove the values that came from the manifest"),
}


class NFSPLUS_OT_options(bpy.types.Operator):
    """Change the options"""

    bl_idname = "nfsplus.options"
    bl_label = "Options"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    action: bpy.props.StringProperty(options={"HIDDEN"})
    where: bpy.props.StringProperty(options={"HIDDEN"})
    index: bpy.props.IntProperty(options={"HIDDEN"})
    row: bpy.props.IntProperty(options={"HIDDEN"})

    @classmethod
    def description(cls, context, properties):
        return ACTIONS[properties.action][1]

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        p = context.scene.nfsplus_options
        if p.record[0] != NONE and self.action != "record":
            stop_record(context)
        with quiet():
            problem = ACTIONS[self.action][0](context, p, self)
        if problem:
            self.report({"WARNING"}, problem)
        if p.record[0] == NONE:
            preview(context)
        return {"CANCELLED"} if problem else {"FINISHED"}


class NFSPLUS_OT_setup_save(bpy.types.Operator):
    """Save the choices of the preview as a setup. A setup is only for the preview"""

    bl_idname = "nfsplus.setup_save"
    bl_label = "Save setup"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(name="Name", default="Setup")

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=260)

    def execute(self, context):
        p = context.scene.nfsplus_options
        s = next((s for s in p.setups if s.name == self.name), None) or p.setups.add()
        s.name = self.name
        s.choices = json.dumps({o.uid: o.choices[o.active].uid for o in p.options if active_choice(o)})
        return {"FINISHED"}


# ---- the panel ---------------------------------------------------------------------------------------------------------------------------------------

def button(layout, action, text="", icon="NONE", where="", index=0, row=0, **k):
    b = layout.operator(NFSPLUS_OT_options.bl_idname, text=text, icon=icon, **k)
    b.action, b.where, b.index, b.row = action, where, index, row
    return b


class NFSPLUS_UL_options(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_property, index):
        split = layout.split(factor=0.5)
        split.prop(item, "name", text="", emboss=False)
        if item.kind == "COLOR":
            split.prop(item, "color", text="")
        else:
            on = dict((o.uid, c) for o, c in picked(data)).get(item.uid)
            row = split.row()
            row.active = on is not None
            row.prop(item, "picked", text="")


class NFSPLUS_UL_choices(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_property, index):
        row = layout.row()
        row.prop(item, "name", text="", emboss=False)
        if index == 0:
            sub = row.row()
            sub.alignment = "RIGHT"
            sub.label(text="default")


class NFSPLUS_MT_rows_copy(bpy.types.Menu):
    bl_idname = "NFSPLUS_MT_rows_copy"
    bl_label = "Add from another choice"

    def draw(self, context):
        o = active_option(context.scene.nfsplus_options)
        for x, objects in missing(o, active_choice(o)) if active_choice(o) else ():
            button(self.layout, "rows_copy", "%s: %s" % (x.name, objects[0].name if len(objects) == 1 else "%d objects" % len(objects)), index=x.uid)


class NFSPLUS_MT_option_add(bpy.types.Menu):
    bl_idname = "NFSPLUS_MT_option_add"
    bl_label = "Add an option"

    def draw(self, context):
        button(self.layout, "option_add", "Option with choices", "PRESET")
        button(self.layout, "color_add", "Color of the player", "COLOR")


class NFSPLUS_MT_setups(bpy.types.Menu):
    bl_idname = "NFSPLUS_MT_setups"
    bl_label = "Setups"

    def draw(self, context):
        layout, p = self.layout, context.scene.nfsplus_options
        layout.operator_context = "INVOKE_DEFAULT"
        button(layout, "default", "The default choices", "LOOP_BACK")
        for i, s in enumerate(p.setups):
            button(layout, "setup", s.name, "PRESET", index=i)
        layout.separator()
        layout.operator(NFSPLUS_OT_setup_save.bl_idname, text="Save setup...", icon="ADD")
        for i, s in enumerate(p.setups):
            button(layout, "setup_remove", "Remove " + s.name, "TRASH", index=i)


class NFSPLUS_PT_options(Panel, bpy.types.Panel):
    bl_label = "Options"
    bl_idname = "NFSPLUS_PT_options"
    bl_order = 6

    def draw(self, context):
        p, layout = context.scene.nfsplus_options, self.layout
        layout.enabled = context.mode == "OBJECT"
        if not p.options:
            button(layout, "option_add", "Add option", "ADD")
            button(layout, "color_add", "Add color option", "COLOR")
            return
        row = layout.row(align=True)
        row.prop(p, "show_all", toggle=True, icon="HIDE_OFF")
        row.menu(NFSPLUS_MT_setups.bl_idname, icon="PRESET")
        self.list(layout, "NFSPLUS_UL_options", p, "options", "option", 4)
        o = active_option(p)
        if o is None:
            return
        if o.kind == "COLOR":
            from . import colors
            colors.draw_option(layout, context, p, o)
        else:
            if not is_kit(context):
                self.column().prop(o, "place")
            layout.label(text="Choices of " + (o.name or "the option"))
            self.list(layout, "NFSPLUS_UL_choices", o, "choices", "choice", 3)
            c = active_choice(o)
            if c:
                self.draw_choice(layout, context, p, c)
        self.draw_more(layout, p, o, active_choice(o))
        self.draw_object(layout, context, p)

    def list(self, layout, kind, data, items, name, rows):
        row = layout.row()
        row.template_list(kind, "", data, items, data, "active", rows=rows)
        col = row.column(align=True)
        if name == "option":
            col.menu(NFSPLUS_MT_option_add.bl_idname, text="", icon="ADD")
        else:
            button(col, name + "_add", icon="ADD")
        button(col, name + "_remove", icon="REMOVE")
        col.separator()
        button(col, name + "_move", icon="TRIA_UP", index=-1)
        button(col, name + "_move", icon="TRIA_DOWN", index=1)

    def rows(self, layout, context, rows, where, index=0):
        col = layout.column(align=True)
        for i, r in enumerate(rows):
            row = col.row(align=True)
            row.alert = r.object is None or context.scene.objects.get(r.object.name) is not r.object
            row.prop(r, "object", text="")
            button(row, "row_remove", icon="X", where=where, index=index, row=i)
        row = col.row(align=True)
        button(row, "rows_add", "Add selected", "RESTRICT_SELECT_OFF", where, index)
        button(row, "row_empty", icon="ADD", where=where, index=index)

    def section(self, layout, name, count, default_closed=True):
        header, body = layout.panel("NFSPLUS_options_" + name, default_closed=default_closed)
        header.label(text=name)
        sub = header.row()
        sub.alignment = "RIGHT"
        sub.label(text=str(count) if count else "")
        return body

    def draw_choice(self, layout, context, p, c):
        body = self.section(layout, "Show", len(c.show), False)
        if body:
            self.rows(body, context, c.show, "show")
            if missing(active_option(p), c):  # the choice hides them, thus the modder cannot select them
                body.menu(NFSPLUS_MT_rows_copy.bl_idname, icon="DUPLICATE")
        body = self.section(layout, "Hide", len(c.hide))
        if body:
            self.rows(body, context, c.hide, "hide")
        body = self.section(layout, "Move", sum(len(m.rows) for m in c.moves))
        if body:
            for i, m in enumerate(c.moves):
                box = body.box()
                self.rows(box, context, m.rows, "move", i)
                on = tuple(p.record) == (active_option(p).uid, c.uid, i)
                row = box.row(align=True)
                button(row, "record", "Stop" if on else "Record", "SNAP_FACE" if on else "REC", index=i, depress=on)
                button(row, "move_reset", "Reset", "LOOP_BACK", index=i)
                col = box.column()
                col.use_property_split, col.use_property_decorate, col.enabled = True, False, not on
                col.prop(m, "offset")
                col.prop(m, "rotation")
            button(body, "rows_add", "Move the selected objects", "ADD", "move", len(c.moves))
        body = self.section(layout, "Materials", len(c.swaps))
        if body:
            for i, s in enumerate(c.swaps):
                box = body.box().column(align=True)
                row = box.row(align=True)
                row.prop(s, "source", text="")
                button(row, "swap_remove", icon="X", index=i)
                row = box.row(align=True)
                row.label(text="", icon="FORWARD")
                row.prop(s, "target", text="")
                button(row, "swap_new", icon="DUPLICATE", index=i)
                if len(s.rows):
                    box.label(text="Only on")
                    self.rows(box, context, s.rows, "swap", i)
                else:
                    button(box, "rows_add", "Only on the selected objects", "RESTRICT_SELECT_OFF", "swap", i)
            button(body, "swap_add", "Change a material", "ADD")
        body = self.section(layout, "Glow", len(c.glows))
        if body:
            from . import glow
            glow.draw_list(body, context, c)

    def draw_more(self, layout, p, o, c):
        body = self.section(layout, "More: only with, ids", len({(k, w.option) for k, x in enumerate((o, c)) if x for w in x.when}))
        if not body:
            return
        above = [x for x in p.options[:p.active] if x.kind == "LIST" and x.choices]
        for where, x, title in (("choice", c, "The choice only with"), ("option", o, "The full option only with")):
            if not x:
                continue
            have = {(w.option, w.choice) for w in x.when}
            sub = self.sub(body, title, where, bool(have))
            if sub:
                if not above:
                    sub.label(text="No option above this one", icon="INFO")
                for other in above:
                    sub.label(text=other.name)
                    grid = sub.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
                    for y in other.choices:
                        button(grid, "when", y.name, where=where, index=other.uid, row=y.uid, depress=(other.uid, y.uid) in have)
            kept = loads(x.kept)
            if kept:
                row = body.row()
                row.label(text="From the manifest: " + ", ".join(kept), icon="FILE_TEXT")
                button(row, "kept_clear", icon="X", where=where)
        col = body.column()
        col.use_property_split, col.use_property_decorate = True, False
        for x in filter(None, (o, c)):
            hint(col, x, "id", slug(x.name).lower())

    def sub(self, layout, title, key, used):
        header, body = layout.panel("NFSPLUS_when_" + key, default_closed=True)
        header.label(text=title, icon="LINKED" if used else "UNLINKED")
        return body

    def draw_object(self, layout, context, p):
        ob = context.object
        if not ob or is_mount(ob) or ob is root_of(context):
            return
        family, found = {ob, *parents(ob)}, []
        for o in p.options:
            for c in o.choices:
                for kind, rows in [("Show", c.show), ("Hide", c.hide)] + [("Move", m.rows) for m in c.moves]:
                    if any(r.object in family for r in rows):
                        found.append((c.uid, "%s > %s: %s" % (o.name, c.name, kind)))
                if any(g.material and g.material in {s.material for s in ob.material_slots} for g in c.glows):
                    found.append((c.uid, "%s > %s: Glow" % (o.name, c.name)))
            if any(t.material and t.material in {s.material for s in ob.material_slots} for t in o.targets):
                found.append((o.uid, o.name + ": color"))
        body = self.section(layout, "Used in", len(found))
        if body:
            col = body.column(align=True)
            col.label(text=ob.name + ("" if found else ": in no option, always visible"), icon="OBJECT_DATA")
            for uid, text in found:
                button(col, "open", text, index=uid)


CLASSES = (NFSPLUS_PG_row, NFSPLUS_PG_move, NFSPLUS_PG_swap, NFSPLUS_PG_glow, NFSPLUS_PG_when, NFSPLUS_PG_target, NFSPLUS_PG_lamp, NFSPLUS_PG_choice, NFSPLUS_PG_option, NFSPLUS_PG_setup, NFSPLUS_PG_ref,
           NFSPLUS_PG_options, NFSPLUS_PG_swapped, NFSPLUS_PG_state, NFSPLUS_OT_options, NFSPLUS_OT_setup_save, NFSPLUS_UL_options, NFSPLUS_UL_choices,
           NFSPLUS_MT_rows_copy, NFSPLUS_MT_option_add, NFSPLUS_MT_setups, NFSPLUS_PT_options)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Scene.nfsplus_options = bpy.props.PointerProperty(type=NFSPLUS_PG_options)
    bpy.types.Object.nfsplus_state = bpy.props.PointerProperty(type=NFSPLUS_PG_state)


def unregister():
    del bpy.types.Object.nfsplus_state
    del bpy.types.Scene.nfsplus_options
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
