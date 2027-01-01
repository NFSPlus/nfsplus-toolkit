# Read manifest: a manifest.json comes back into the scene, with the changes of the mod editor. The toolkit keeps the keys that it has no fields for, and the export writes them again.
#
# A manifest of the toolkit names the sections as the export does. In an older manifest, a section has the name of its object, or of
# its material when the object has more than one.
import json
import os
import re
from contextlib import nullcontext

import bpy
from bpy_extras.io_utils import ImportHelper

from . import cardata, colors, exhaust, export, glow, interior, kits, looks, materials, needles, options, proxies, reduction, road
from .car import focus, is_backfire, is_collision, is_kit, is_light, is_mount, is_needle, root_of
from .options import loads

OWN = {"id", "name", "title", "author", "version", "category", "cars", "drive", "parts", "ui", "options", "toolkit",
       "supports", "proxy", "setup", "camera", "driver", "mesh_reduction", "collision"}  # Refresh of the mod editor writes the collision again from the FBX
OWN_OPTION = {"id", "name", "category", "slot", "when", "choices"}
OWN_CHOICE = {"id", "name", "when", "show", "hide", "move"}
WRITTEN = {"T_Diffuse", "T_NO", "T_Material", "T_Emissive", "EXT_EngineBrightness", "EmissiveStrenght", "EXT_GlobalLightIntensity"}
bare = lambda name: re.sub(r"\.\d{3,}$", "", name)


def type_of(name):
    """The type of a base or of a section name with a token, with the side of a window. "" is Auto."""
    found = re.search(r"(?i)m_(?:(carpaint)|(licenseplate)|glass_window_?(?:int_|out_)?(front|rear|left|right))", name)
    return "" if not found else "PAINT" if found[1] else "PLATE" if found[2] else "WINDOW " + found[3].upper()


class Reader:
    def __init__(self, context, data, folder, opened=False):
        """opened: the objects come from the FBX of the mod (opener.py). Each object is a section."""
        self.context, self.data, self.folder, self.notes, self.opened = context, data, folder, [], opened
        self.p = context.scene.nfsplus_options
        self.members = options.Members(root_of(context))
        parts = [ob for ob in self.members.inside if options.is_part(ob)]
        self.kit = is_kit(context)  # the other parts of the kit also have options and values
        self.merge = self.kit or "toolkit" in data and len(self.p.options) > 0
        self.toolkit = "toolkit" in data
        self.names = {}  # the material of each entry name of the toolkit
        self.fires = []  # (the uid of a choice, its name, its "backfire" list)
        if "toolkit" in data:
            mounts = sorted({o.name.split(".")[0][6:].lower() for o in self.members.inside if is_mount(o) and not is_backfire(o) and not is_needle(o)}, key=len, reverse=True)
            made = export.Sections(context, parts, mounts)
            self.sections = [(made.name(made.plan.start(ob), key), ob, mat) for ob in parts for key, mat in made.keys(ob)]
            for key, name in made.entries():
                self.names[name.lower()] = made.owners[key], key[0], key[2]
        else:
            self.sections = self.old_sections(parts)
        self.objects_by_name = [(bare(ob.name), ob, None) for ob in parts]
        part = kits.slot_in(data)[1] if self.kit else (data.get("parts") or [{}])[0]
        self.part = part
        self.entries = {(e.get("name") or e.get("section") or "").lower(): e for e in part.get("materials", [])}

    # -- names --

    @staticmethod
    def old_sections(parts):
        """The names in a file with no toolkit: the object, or its materials when it has more than one."""
        out = []
        for ob in parts:
            mats = {s.material for s in ob.material_slots if s.material}
            out += [(bare(m.name), ob, m) for m in mats] if len(mats) > 1 else [(bare(ob.name), ob, None)]
        return out

    def match(self, pattern):
        """[(object, material)] of a pattern: the start of a section name, with * for any text."""
        test = re.compile(".*".join(map(re.escape, pattern.split("*"))), re.I)
        for names in (self.sections, self.objects_by_name):
            found = [(ob, mat) for name, ob, mat in names if test.match(name)]
            if found:
                return found
        return []

    def objects(self, patterns, owner):
        out = {}
        for x in patterns or []:
            found = self.match(x)
            if not found:
                self.notes.append("%s: no object for %s" % (owner, x))
            out.update({ob: None for ob, _ in found})
        return set(out)

    def entry_name(self, section, more=""):
        """The name of the entry that a section uses, as the addon finds it. more: a name with no entry that also counts."""
        low = section.lower()
        return next((end for end in [low] + [low[i + 1:] for i, c in enumerate(low) if c == "_"] if end in self.entries or end == more), None)

    def chain(self, name):
        """The entry and its presets, from the last preset to the entry. A preset with another base than the entry does not count."""
        out = []
        while name and name in self.entries and self.entries[name] not in out:
            out.append(self.entries[name])
            name = (out[-1].get("preset") or "").lower()
        out.reverse()
        start, base = 0, ""
        for i, e in enumerate(out):
            own = (e.get("base") or "").lower()
            if own == (e.get("name") or "").lower() and i:
                continue
            if i and own and own != base:
                start = i
            base = own or base
        return out[start:]

    def users(self, text):
        """[(object, material, the names of the values that a change cannot reach)] for a name in "sections": the sections with its entry. An
        entry between the change and the section can have its own value, and then the section keeps it."""
        low, out = text.lower(), []
        for name, ob, mat in self.sections:
            found = self.entry_name(name, low)
            if found is None:
                continue
            chain = self.chain(found)
            if low in self.entries:
                at = next((i for i, e in enumerate(chain) if e is self.entries[low]), None)
                if at is None:
                    continue
                chain = chain[at + 1:]
            elif found != low:
                continue
            else:
                chain = []
            out.append((ob, mat, frozenset(k for e in chain for part in ("textures", "vectors") for k in e.get(part) or {})))
        return out

    def ref(self, text, objects, mat, owner):
        """The name of the list with these objects. The same list has one name in all options."""
        free = {r.text for r in self.p.refs}
        for r in self.p.refs:
            if r.text.split("#")[0] == text and r.material == mat and {q.object for q in r.rows} == self.tops(objects):
                return r.text
        name = next(n for n in [text] + ["%s#%d" % (text, i) for i in range(2, 1000)] if n not in free)
        r = self.p.refs.add()
        r.text = name
        self.fill(r.rows, objects, owner)
        r.material = mat
        return name

    def refer(self, kept, owner):
        """Remember the objects of the section names in the kept keys."""
        if isinstance(kept.get("sections"), dict):
            out = {}
            for text, change in kept["sections"].items():
                found, groups = self.users(text), {}
                if not found:
                    self.notes.append("%s: no object for %s" % (owner, text))
                    out[text] = change
                for ob, mat, closed in found:
                    x = change
                    if isinstance(change, dict):
                        x = {k: {n: q for n, q in v.items() if n not in closed} if k in {"textures", "vectors"} else v for k, v in change.items()}
                        x = {k: v for k, v in x.items() if v}
                    elif change in closed:
                        x = None
                    if x:
                        groups.setdefault((json.dumps(x, sort_keys=True), mat), (x, set()))[1].add(ob)
                for (_, mat), (x, objects) in groups.items():
                    out[self.ref(text, objects, mat, owner)] = x
            kept["sections"] = out
        for x in kept.get("backfire") or []:
            if x.get("section"):
                found = self.match(x["section"])
                if not found:
                    self.notes.append("%s: no object for %s" % (owner, x["section"]))
                    continue
                mats = {mat for _, mat in found}
                x["section"] = self.ref(x["section"], {ob for ob, _ in found}, mats.pop() if len(mats) == 1 else None, owner)

    @staticmethod
    def tops(objects):
        """The objects with no parent in the set: an object comes with its parent."""
        return {ob for ob in objects if not any(q in objects for q in options.parents(ob))}

    def fill(self, rows, objects, owner, add=False):
        if not add:
            rows.clear()
        more = [ob.name for ob in self.members.under(objects) if ob not in objects and options.is_part(ob)]
        if more:
            self.notes.append("%s: the list also has the objects under its objects: %s" % (owner, ", ".join(more[:5])))
        for ob in sorted(self.tops(objects), key=lambda ob: ob.name.lower()):
            rows.add().object = ob

    # -- the options --

    def read_options(self):
        p, listed = self.p, self.data.get("options") or []
        if not self.merge:
            p.options.clear()
            p.refs.clear()
            p.setups.clear()
        # Blender moves the items of a collection when it gets a new item, thus all options are there before the first read.
        ids, places, fresh = {}, [], set()  # {the id of an option: its uid}, [the place of each entry in the list], the new options
        for x in listed:
            i = next((i for i, o in enumerate(p.options) if (o.id or materials.slug(o.name).lower()) == x.get("id")), None)
            if i is None:
                i = len(p.options)
                o = p.options.add()
                o.uid, o.id = options.new_uid(p), x.get("id", "")
                fresh.add(i)
            places.append(i)
        pairs = [(x, p.options[i], i in fresh) for x, i in zip(listed, places)]
        if self.kit:  # an option can change more than one part, and this manifest knows only its own part
            here = [o.name for _, o, new in pairs if not new]
            if self.opened:
                self.read_more([(x, o) for x, o, new in pairs if not new])
            elif here:
                self.notes.append("these options are in the file already, they stay: " + ", ".join(here))
            for x, o, new in pairs:
                if not new:
                    ids[o.id] = o.uid
                    ids.update({(o.id, c.id): c.uid for c in o.choices})
            pairs = [x for x in pairs if x[2]]
        for x, o, new in pairs:
            o.name, o.kind = x.get("name") or o.id, "COLOR" if x.get("kind") == "color" else "LIST"
            place = (x.get("slot") or x.get("category") or "body").lower()
            o.place = place if place in {q[0] for q in options.PLACES} else "body"
            kept = {k: v for k, v in x.items() if k not in OWN_OPTION and not (k == "grid" and v == [1, 1])}
            if o.kind == "LIST" and str(x.get("mount")).lower() in options.MOUNTED:
                o.place = kept.pop("mount").lower()
            if o.kind == "COLOR":
                rest, sources = colors.read(self.context, o, x, lambda name: self.names.get(name.lower(), (None,))[0], self.source_of)
                kept = {k: v for k, v in kept.items() if k not in {"kind", "default", "sections", "lights"}}
                kept.update({k: v for k, v in (("sections", rest), ("lights", sources)) if v})
            self.refer(kept, o.name)
            o.kept = json.dumps(kept) if kept else ""
            ids[o.id] = o.uid
            self.read_choices(o, x.get("choices") or [], new)
            ids.update({(o.id, c.id): c.uid for c in o.choices})
        for x, o, _ in pairs:
            for y, owner in [(x, o)] + [(y, c) for y in x.get("choices") or [] for c in o.choices if c.id == y.get("id")]:
                owner.when.clear()
                for other, names in (y.get("when") or {}).items():
                    for name in [names] if isinstance(names, str) else names:
                        if other in ids and (other, name) in ids:
                            w = owner.when.add()
                            w.option, w.choice = ids[other], ids[other, name]
        if self.merge and not self.kit:
            gone = [o.name for o in p.options if o.id not in ids]
            if gone:
                self.notes.append("the manifest does not have these options, they stay: " + ", ".join(gone))
        p.active = min(p.active, max(0, len(p.options) - 1))

    def read_more(self, pairs):
        """The objects of this part go into the options that another part of the kit brought."""
        for x, o in pairs:
            sets, more = [], x.get("kind") == "color"
            for y in x.get("choices") or []:
                c = next((c for c in o.choices if (c.id or materials.slug(c.name).lower()) == y.get("id")), None)
                if c is None:
                    more = True
                    continue
                more = more or any(y.get(k) for k in ("move", "sections"))
                sets.append((c, {**{k: self.objects(y.get(k), "%s > %s" % (o.name, c.name)) for k in ("show", "hide")}, "pieces": set()}))
            self.simplify(o, sets, True)
            if more:
                self.notes.append("the option %s also has other changes for this part. The toolkit does not read them: set them again" % o.name)

    def source_of(self, name):
        """The empty of a light with this id, True for the beam of the headlights, or None."""
        low = str(name).lower()
        if low == road.beam_id(self.context.scene.nfsplus_beam).lower() and any(x.get("game") == "head" for x in self.data.get("lights") or []):
            return True
        ids = {road.light_id(x).lower(): x.main for x in road.lamps_of(self.members.inside) if x.extra}
        return ids.get(low) or ids.get(low.removesuffix(road.RIGHT))

    def read_choices(self, o, listed, new):
        places = []
        for y in listed:
            i = next((i for i, c in enumerate(o.choices) if (c.id or materials.slug(c.name).lower()) == y.get("id")), None)
            made = i is None
            if made:
                i = len(o.choices)
                c = o.choices.add()
                c.uid, c.id = options.new_uid(self.p), y.get("id", "")
            places.append((y, i, new or made))
        done = [(o.choices[i], self.read_choice(o, o.choices[i], y, fresh), fresh) for y, i, fresh in places]
        self.simplify(o, [(c, sets) for c, sets, fresh in done if fresh])
        if self.toolkit and not self.kit:
            lower = lambda d: {str(k).lower(): v for k, v in (d or {}).items() if isinstance(v, dict)}
            glow.read_lamps(o, {o.choices[i].uid: lower(y.get("lights")) for y, i, _ in places},
                            {str(x.get("id", "")).lower(): x.get("on", True) for x in self.data.get("lights") or []},
                            {road.light_id(x).lower(): [x.main, *x.sides.values()] for x in road.lamps_of(self.members.inside) if x.extra})

    def read_choice(self, o, c, y, fresh):
        """Fills a choice. Returns its sets of objects when its lists come from the manifest."""
        label = "%s > %s" % (o.name, y.get("name") or y.get("id"))
        c.name = y.get("name") or c.id
        kept = {k: v for k, v in y.items() if k not in OWN_CHOICE and v not in ({}, [])}
        sets = {}
        if self.toolkit:
            kept["sections"] = dict(kept.get("sections") or {})
            glow.read(c, kept["sections"], lambda name: self.names.get(name.lower(), (None,))[0], lambda name: self.entries.get(name.lower()))
            if not kept["sections"]:
                del kept["sections"]
        kept.pop("backfire", None)
        if isinstance(y.get("backfire"), list):
            self.fires.append((c.uid, label, y["backfire"]))
        if fresh:
            sets = {k: self.objects(y.get(k), label) for k in ("show", "hide")}
            pieces = {bare(ob.name).upper().removeprefix("COLLISION_"): ob for ob in self.members.inside if is_collision(ob)}
            wanted = {q.upper().removeprefix("COLLISION_") for q in kept.pop("collision", [])}
            sets["pieces"] = {pieces[q] for q in wanted if q in pieces}
            if wanted - set(pieces):
                kept["collision"] = sorted("COLLISION_" + q for q in wanted - set(pieces))
        elif len(c.swaps):  # the list Materials makes them
            kept.pop("sections", None)
        if self.toolkit:
            kept.update({k: dict(kept[k]) for k in ("lights", "mounts") if isinstance(kept.get(k), dict)})  # read_choices needs the lights of the manifest
            road.forget(kept, self.members.inside)
        self.refer(kept, label)
        c.kept = json.dumps(kept) if kept else ""
        # The manifest has the lights of a Move entry as places ("mounts"), and no backfire points, thus they come from the old list.
        lamps = [[r.object for r in m.rows if r.object and (is_light(r.object) or is_backfire(r.object))] for m in c.moves]
        c.moves.clear()
        for i, e in enumerate(y.get("move") or []):
            objects = self.objects(e.get("sections"), label)
            if not objects:
                continue
            m = c.moves.add()
            self.fill(m.rows, objects, label)
            for ob in lamps[i] if i < len(lamps) else ():
                m.rows.add().object = ob
            offset, pivot = e.get("offset") or (0, 0, 0), e.get("pivot")
            m.offset, m.rotation = (offset[0], -offset[2], offset[1]), options.rotation_of(e.get("rotation") or (0, 0, 0))
            m.pivot = (pivot[0], -pivot[2], pivot[1]) if pivot else options.home_center(self.context, objects)
        return sets

    def simplify(self, o, choices, add=False):
        """The lists of the toolkit: Show hides the objects of the other choices, thus the Hide lists need only the other objects."""
        every = set().union(*(s["show"] for _, s in choices)) if choices else set()
        for c, s in choices:
            if not s["show"]:  # the addon hides nothing then, but an empty Show list hides the objects of the other choices
                s["show"] = every - s["hide"]
        for c, s in choices:
            others = set().union(*(q["show"] for d, q in choices if d.uid != c.uid), set()) - s["show"]
            label = "%s > %s" % (o.name, c.name)
            self.fill(c.show, s["show"] | s["pieces"], label, add)
            self.fill(c.hide, s["hide"] - others, label, add)

    # -- the materials --

    def read_values(self):
        """The changes of the mod editor in the entries of the toolkit."""
        before, seen = {}, {}
        for name, e in self.entries.items():
            mat, shared, lit = self.names.get(name, (None, None, 0))
            if mat is None or shared:
                if mat is None:
                    self.notes.append("no material for the entry %s" % e.get("name"))
                continue
            kind, vectors, textures = materials.resolve(mat)[0], dict(e.get("vectors") or {}), dict(e.get("textures") or {})
            if (e.get("base") or "").lower() != materials.base_of(mat).lower():
                self.notes.append("%s has another base in the manifest: %s. It stays %s" % (mat.name, e.get("base"), materials.base_of(mat)))
                continue
            if kind == "CUSTOM":
                mat.nfsplus.brightness = vectors["EXT_EngineBrightness"][0] if "EXT_EngineBrightness" in vectors else materials.SWATCH_BRIGHTNESS
            node = materials.principled(mat)
            if kind == "GLOW" and node and "EmissiveStrenght" in vectors and not node.inputs["Emission Strength"].is_linked:
                node.inputs["Emission Strength"].default_value = vectors["EmissiveStrenght"][0]
            if kind in materials.LIT and (kind == "LIGHT" or lit or materials.has_light_images(mat)):
                materials.read_light(mat.nfsplus, vectors, textures, before.setdefault(mat, materials.light_snapshot(mat.nfsplus)))
            if kind == "GLASS":
                if mat.nfsplus.type == "AUTO":  # its own values from now on
                    mat.nfsplus.type = "GLASS"
                materials.read_glass(mat.nfsplus, vectors, textures, self.toolkit)
            elif kind == "LIGHT":
                textures = {k: v for k, v in textures.items() if k not in WRITTEN - {"T_Emissive"} | {"T_Normal"}}
            elif kind != "GAME":
                vectors, textures = ({k: v for k, v in x.items() if k not in WRITTEN} for x in (vectors, textures))
            old = seen.setdefault(mat, ({}, {}))  # a light with more than one section
            old[0].update(textures)
            old[1].update(vectors)
            self.keep(mat, *old)

    @staticmethod
    def keep(mat, textures, vectors):
        kept = {k: v for k, v in (("textures", textures), ("vectors", vectors)) if v}
        mat.nfsplus.kept = json.dumps(kept) if kept else ""

    def read_types(self):
        """The types of the materials in an old file. An entry with a base that the toolkit cannot make, for example a light bucket, gives a
        Game material. The base or the tokens of the section name give the paint, the windows and the plate."""
        uses = {}  # material -> [(the entry, slot)]
        for name, ob, mat in self.sections:
            for s in ob.material_slots:
                if s.material and (mat is None or s.material == mat):
                    uses.setdefault(s.material, []).append((name, s))
        n = 0
        for mat, places in uses.items():
            if mat.library or mat.nfsplus.type not in {"AUTO", "GAME"}:
                continue
            kinds = {}
            for name, slot in places:
                e = {"base": "", "textures": {}, "vectors": {}}
                for x in self.chain(self.entry_name(name)):
                    if (x.get("base") or "").lower() != (x.get("name") or "").lower():
                        e["base"] = x["base"]
                    for k in ("textures", "vectors"):
                        e[k] = {**e[k], **(x.get(k) or {})}
                # The materials of a part come from the stock car, thus a part keeps their names in the game.
                if not e["base"] or materials.MADE.fullmatch(e["base"]) and (not self.kit or type_of(e["base"])):
                    e = {"type": type_of(e["base"] or name)}
                kinds.setdefault(json.dumps(e, sort_keys=True) if e.get("type") != "" else "", []).append(slot)
            for text, slots in kinds.items():
                if not text:
                    continue
                e, one = json.loads(text), mat
                if len(kinds) > 1:  # the same material in Blender, other values in the game
                    one = mat.copy()
                    for s in slots:
                        s.material = one
                if "type" in e:
                    kind, _, side = e["type"].partition(" ")
                    if side:
                        one.nfsplus.side = side
                    one.nfsplus.type = kind
                else:
                    one.nfsplus.game_name, one.nfsplus.type = e["base"], "GAME"
                    self.keep(one, e["textures"], e["vectors"])
                n += 1
        return n

    # -- all --

    def read_reduction(self):
        reduction.read(self.context.scene.nfsplus, self.data.get("mesh_reduction"), {name: x[0] for name, x in self.names.items()}, self.notes)

    def run_part(self, part):
        """The manifest of one part of a kit."""
        d, q, types = self.data, part.nfsplus_part, 0
        self.read_reduction()
        self.notes += kits.take_manifest(self.context, part, d)
        if not self.toolkit:
            types = self.read_types()
            if not self.opened:
                self.sections = self.old_sections(list(dict.fromkeys(ob for _, ob, _ in self.sections)))
        self.read_options()
        q.source, q.kept = self.folder, ""
        kept = {k: v for k, v in d.items() if k not in OWN}
        self.refer(kept, "The manifest")
        q.kept = json.dumps(kept) if kept else ""
        looks.forget_refs(self.context)
        rest = {k: v for k, v in self.part.items() if k not in {"replace", "slot", "mesh", "materials"}}
        q.kept_part = json.dumps(rest) if rest else ""
        if self.toolkit:
            self.read_values()
            return "%s, %d options" % (kits.slot_of(part).label, len(d.get("options") or []))
        return "%s, %d options, the types of %d materials" % (kits.slot_of(part).label, len(d.get("options") or []), types)

    def run(self):
        d, scene = self.data, self.context.scene
        p, ui = scene.nfsplus, d.get("ui") or {}
        self.read_reduction()
        car = proxies.BY_ID.get((d.get("cars") or [""])[0])
        if car:
            if car["missing"]:
                p.all_proxies = True
            p.proxy_name = car["name"]
        for name, value in (("mod_name", d.get("name")), ("title", d.get("title") if d.get("title") != d.get("name") else ""), ("author", d.get("author")),
                            ("version", d.get("version")), ("mod_id", d.get("id")), ("make", ui.get("make")), ("model", ui.get("model")), ("drive", d.get("drive"))):
            if value is not None:
                setattr(p, name, value)
        picture = os.path.join(self.folder, ui.get("thumbnail") or "")
        if not p.thumbnail and os.path.isfile(picture):
            p.thumbnail = picture
        types = 0
        if "toolkit" not in d:  # first: a copy of a material must be in the lists of the options
            types = self.read_types()
            self.sections = self.old_sections(list(dict.fromkeys(ob for _, ob, _ in self.sections)))
        rest = road.read(self.context, d)  # first: the choices then know the lights
        self.read_options()
        self.p.source = self.folder
        cardata.read(self.context, d)
        interior.read(self.members.inside, d.get("supports"))
        kept = {k: v for k, v in d.items() if k not in OWN and k != "lights"}
        if rest:
            kept["lights"] = rest
        self.p.kept = ""  # the lists of the scene must not use the old one
        fires = exhaust.read(self.context, kept.pop("backfire", None), self.fires, self.match, self.notes)
        if fires is not None:
            kept["backfire"] = fires
        self.refer(kept, "The manifest")
        self.p.kept = json.dumps(kept) if kept else ""
        for uid, _, points in self.fires:  # a choice with no flames that the lists of the scene do not give
            if not points and not exhaust.is_silent(self.context, uid):
                c = next(c for o in self.p.options for c in o.choices if c.uid == uid)
                c.kept = json.dumps({**options.loads(c.kept), "backfire": []})
        looks.forget_refs(self.context)
        part = {k: v for k, v in self.part.items() if k not in {"replace", "mesh", "materials", "gauges"}}
        gauges = needles.read(self.context, self.part.get("gauges"), self.notes)
        if gauges:
            part["gauges"] = gauges
        self.p.kept_part = json.dumps(part) if part else ""
        if "toolkit" in d:
            self.read_values()
            return "%d options" % len(self.p.options)
        return "%d options, the types of %d materials" % (len(self.p.options), types)


class NFSPLUS_OT_read_manifest(bpy.types.Operator, ImportHelper):
    """Read the manifest.json of a mod folder: the data of the mod, the options and the changes of the mod editor. The next export keeps them.
    A car part that is not in the file comes with its FBX"""

    bl_idname = "nfsplus.read_manifest"
    bl_label = "Read manifest"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".json"
    filter_glob: bpy.props.StringProperty(default="*.json", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        path = bpy.path.abspath(self.filepath)
        try:
            with open(path, encoding="utf-8-sig") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as e:
            self.report({"ERROR"}, "Blender cannot read the manifest: %s" % e)
            return {"CANCELLED"}
        from . import opener
        folder, found = os.path.dirname(path), kits.slot_in(data) if isinstance(data, dict) and data.get("category") == "parts" else None
        # A part that is not in the file: its FBX is next to the manifest.
        there = kits.part_with(context, found[0].id) if found and is_kit(context) else None
        if found and opener.fbx_of(folder, data) and (is_kit(context) or not root_of(context)) and not (there and kits.meshes_of(there)):
            return opener.run(self, context, [(folder, data)])
        if not root_of(context):
            self.report({"ERROR"}, "Put the objects into the car first")
            return {"CANCELLED"}
        kit, part = is_kit(context), None
        if not isinstance(data, dict) or data.get("category") != ("parts" if kit else "cars"):
            other = isinstance(data, dict) and data.get("category") == ("cars" if kit else "parts")
            self.report({"ERROR"}, "This is the manifest of %s. Select %s in the panel Mod first" % (("a car mod", "Car") if kit else ("a part mod", "Car parts"))
                        if other else "This is not the manifest of a " + ("part mod" if kit else "car mod"))
            return {"CANCELLED"}
        if kit:
            part = kits.part_with(context, found[0].id) if found else None
            if part is None:
                self.report({"ERROR"}, "The part %s is not in this file, and there is no FBX for it next to the manifest" % found[0].label if found else "The manifest does not have exactly one part")
                return {"CANCELLED"}
        with options.suspended(context), options.quiet(), focus(part) if part else nullcontext():
            reader = Reader(context, data, os.path.dirname(path))
            text = reader.run_part(part) if part else reader.run()
        looks.take(context)
        options.preview(context)
        context.scene.nfsplus.result = "Read: " + text
        export.show(context, [("WARNING", n, None) for n in dict.fromkeys(reader.notes)])
        for n in reader.notes:
            print("NFS+: " + n)
        self.report({"INFO"}, text)
        return {"FINISHED"}


CLASSES = (NFSPLUS_OT_read_manifest,)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
