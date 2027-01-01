# The list Materials of a choice from a read manifest. A choice of a manifest gives a
# section other textures and values. The toolkit makes a material of Blender from them, thus the modder can see it and change it.
import json
import os

import bpy
import numpy as np
from bpy.app.handlers import persistent

from . import kits, materials, options, textures
from .car import root_of

FILES = ("T_Diffuse", "T_NO", "T_Material")  # the textures that a Custom material makes
BRIGHT = "EXT_EngineBrightness"


def lists_of(p, parts):
    """The kept keys that can name an object list of the manifest."""
    return [p.kept] + [x.kept for o in p.options for x in (o, *o.choices)] + [x.nfsplus_part.kept for x in parts]


def forget_refs(context):
    """Remove the object lists of the manifest that no option uses now."""
    p, used = context.scene.nfsplus_options, set()
    for text in lists_of(p, kits.parts_of(context)):
        kept = options.loads(text)
        used |= set(kept.get("sections") or {}) | {x["section"] for x in kept.get("backfire") or [] if x.get("section")}
    for i in reversed(range(len(p.refs))):
        if p.refs[i].text not in used:
            p.refs.remove(i)


# ---- a material from the values of a manifest --------------------------------------------------------------------------------

def load(path, data):
    """The image of a file. data: its numbers are not colors."""
    space = "Non-Color" if data else "sRGB"
    for image in bpy.data.images:
        if image.source == "FILE" and image.colorspace_settings.name == space and os.path.normcase(os.path.abspath(bpy.path.abspath(image.filepath, library=image.library))) == os.path.normcase(os.path.abspath(path)):
            return image
    try:
        image = bpy.data.images.load(path)
        if not image.has_data and not len(image.pixels):
            raise RuntimeError
    except RuntimeError:
        return None
    image.colorspace_settings.name = space
    image.pack()  # the folder of the mod can go away
    return image


def pixels(image):
    a = np.empty(len(image.pixels), np.float32)
    image.pixels.foreach_get(a)
    return a.reshape(-1, 4)


def shader_of(mat):
    mat.use_nodes = True
    node = materials.principled(mat)
    if node is None:
        tree = mat.node_tree
        node, output = tree.nodes.new("ShaderNodeBsdfPrincipled"), materials.output_of(mat) or tree.nodes.new("ShaderNodeOutputMaterial")
        tree.links.new(node.outputs[0], output.inputs["Surface"])
    return node


def place_of(node):
    """The output that places the textures of the shader (a UV map), or None."""
    for name in ("Base Color", "Normal", "Roughness"):
        for n in textures.upstream(node.inputs[name]):
            if n.type == "TEX_IMAGE":
                return textures.source(n.inputs["Vector"])
    return None


def give(mat, images):
    """The textures of the game go into the inputs of the Principled shader. images: {the parameter: the image}."""
    node = shader_of(mat)
    tree, place = mat.node_tree, place_of(node)

    def cut(*names):
        for name in names:
            for link in list(node.inputs[name].links):
                tree.links.remove(link)

    def show(image, y):
        n = tree.nodes.new("ShaderNodeTexImage")
        n.image, n.location = image, (node.location.x - 700, node.location.y - y)
        if place:
            tree.links.new(place, n.inputs["Vector"])
        return n

    if "T_Diffuse" in images:
        cut("Base Color")
        tree.links.new(show(images["T_Diffuse"], 0).outputs["Color"], node.inputs["Base Color"])
    if "T_NO" in images:
        cut("Normal")
        if np.abs(pixels(images["T_NO"])[:, :2] - 0.5).max() > 0.02:
            bump = tree.nodes.new("ShaderNodeNormalMap")
            bump.location = node.location.x - 300, node.location.y - 600
            tree.links.new(show(images["T_NO"], 600).outputs["Color"], bump.inputs["Color"])
            tree.links.new(bump.outputs[0], node.inputs["Normal"])
    if "T_Material" in images:  # R: metallic, G: smoothness, B: the holes
        a = pixels(images["T_Material"])[:, :3]
        low, high = a.min(0), a.max(0)
        cut("Metallic", "Roughness", "Alpha")
        node.inputs["Alpha"].default_value = 1
        if (high - low).max() < 0.02:
            node.inputs["Metallic"].default_value, node.inputs["Roughness"].default_value = float(a[:, 0].mean()), 1 - float(a[:, 1].mean())
        else:
            split, turn = tree.nodes.new("ShaderNodeSeparateColor"), tree.nodes.new("ShaderNodeInvert")
            split.location, turn.location = (node.location.x - 420, node.location.y - 300), (node.location.x - 220, node.location.y - 300)
            tree.links.new(show(images["T_Material"], 300).outputs["Color"], split.inputs[0])
            tree.links.new(split.outputs[0], node.inputs["Metallic"])
            tree.links.new(split.outputs[1], turn.inputs["Color"])
            tree.links.new(turn.outputs[0], node.inputs["Roughness"])
            if low[2] < 0.9:
                tree.links.new(split.outputs[2], node.inputs["Alpha"])


def copy_of(mat, choice):
    """A copy for a choice. A choice cannot change a material to a paint trim or a plate, thus such a copy is a Custom material."""
    kind = materials.resolve(mat)[0]
    out = mat.copy()
    out.name = "%s %s" % (mat.name, choice.name.strip() or "choice")
    if kind in {"TRIM", "PLATE"}:
        out.nfsplus.type = "CUSTOM"
    elif materials.resolve(out) != materials.resolve(mat):  # the name gave the type
        out.nfsplus.type = kind
    return out


class Maker:
    """The materials for the changes of a manifest. folders: where its textures are."""

    def __init__(self, folders):
        self.folders, self.made = [f for f in folders if f and os.path.isdir(f)], {}

    def path(self, name):
        return next((q for q in (os.path.join(f, name) for f in self.folders) if os.path.isfile(q)), None) if os.path.basename(name) == name else None

    def material(self, mat, change, choice):
        """The material with a change, the same material when nothing is new, or None when the toolkit cannot make it."""
        change = {"base": change} if isinstance(change, str) else change
        key = mat, json.dumps(change, sort_keys=True)
        if key not in self.made:
            self.made[key] = self.make(mat, change, choice)
        return self.made[key]

    def make(self, mat, change, choice):
        if not isinstance(change, dict) or set(change) - {"base", "textures", "vectors"}:
            return None
        kind, base = materials.resolve(mat)[0], change.get("base") or ""
        same = not base or base.lower() == materials.base_of(mat).lower()
        files, values = dict(change.get("textures") or {}), dict(change.get("vectors") or {})
        old = options.loads(mat.nfsplus.kept) if same else {}
        if same and kind == "GAME" or not same and base.lower().startswith("m_") and not materials.MADE.fullmatch(base):
            kept = {k: v for k, v in (("textures", {**old.get("textures", {}), **files}), ("vectors", {**old.get("vectors", {}), **values})) if v}
            if same and kept == {k: v for k, v in old.items() if v}:
                return mat
            out = copy_of(mat, choice)
            if not same:
                out.nfsplus.game_name, out.nfsplus.type = base, "GAME"
            out.nfsplus.kept = json.dumps(kept) if kept else ""
            return out
        if not (same and kind == "CUSTOM" or base.lower() == materials.CUSTOM_BASE.lower()):
            return None
        images = {k: self.path(files[k]) for k in FILES if k in files}
        if not all(images.values()):
            return None
        images = {k: load(path, k != "T_Diffuse") for k, path in images.items()}
        if not all(images.values()):
            return None
        out = copy_of(mat, choice) if same else bpy.data.materials.new("%s %s" % (mat.name, choice.name.strip() or "choice"))
        out.nfsplus.type = "CUSTOM"
        give(out, images)
        bright = values.get(BRIGHT)
        if isinstance(bright, list) and 0 <= bright[0] <= 1:
            out.nfsplus.brightness = bright[0]
            del values[BRIGHT]
        kept = {"textures": {**old.get("textures", {}), **{k: v for k, v in files.items() if k not in FILES}}, "vectors": {**old.get("vectors", {}), **values}}
        out.nfsplus.kept = json.dumps({k: v for k, v in kept.items() if v}) if any(kept.values()) else ""
        return out


# ---- the choices --------------------------------------------------------------------------------------------------------------

def users_of(objects, mat):
    return {ob for ob in objects if any(s.material == mat for s in ob.material_slots)}


def take_choice(p, members, maker, c):
    """The kept changes of a choice become rows of its list Materials. True: at least one."""
    kept, rows = options.loads(c.kept), {}
    parts = [ob for ob in members.inside if options.is_part(ob)]
    for text, change in list((kept.get("sections") or {}).items()):
        ref = next((r for r in p.refs if r.text == text), None)
        if ref is None:
            continue
        objects = set(filter(options.is_part, members.of(ref.rows)))
        if any(r.object not in members.inside for r in ref.rows):  # a new object with the name of a deleted one takes its place
            name = text.split("#")[0].lower()
            objects |= {ob for ob in parts if ob.name.split(".")[0].lower() == name}
        mats = {ref.material} if ref.material else {s.material for ob in objects for s in ob.material_slots if s.material}
        made = {mat: maker.material(mat, change, c) for mat in mats}
        if not made or None in made.values():
            continue
        for mat, new in made.items():
            if new != mat:
                rows.setdefault((mat, new), set()).update(users_of(objects, mat))
        del kept["sections"][text]
    if not rows and len(options.loads(c.kept).get("sections") or {}) == len(kept.get("sections") or {}):
        return False
    for (mat, new), objects in sorted(rows.items(), key=lambda x: (x[0][0].name.lower(), x[0][1].name.lower())):
        s = c.swaps.add()
        s.source, s.target = mat, new
        if users_of(parts, mat) - objects:  # other objects with the material do not change
            for ob in sorted(objects, key=lambda ob: ob.name.lower()):
                s.rows.add().object = ob
    if not kept.get("sections"):
        kept.pop("sections", None)
    c.kept = json.dumps(kept) if kept else ""
    return True


def take(context):
    """Before version 0.19.0, the materials of a choice of a read manifest were in the kept keys, and no panel showed them."""
    p, root = context.scene.nfsplus_options, root_of(context)
    if not root or not any('"sections"' in c.kept for o in p.options for c in o.choices):
        return
    maker = Maker([bpy.path.abspath(x) for x in (p.source, *(part.nfsplus_part.source for part in kits.parts_of(context)))])
    if not maker.folders:
        return
    with options.suspended(context), options.quiet():  # the materials of the modder, not those of the selected choices
        members = options.Members(root)
        done = [take_choice(p, members, maker, c) for o in p.options for c in o.choices if '"sections"' in c.kept]
        if any(done):
            forget_refs(context)


@persistent
def upgrade(_=None):
    take(bpy.context)


def register():
    bpy.app.handlers.load_post.append(upgrade)
    bpy.app.timers.register(upgrade, first_interval=0)  # for the open file


def unregister():
    if bpy.app.timers.is_registered(upgrade):
        bpy.app.timers.unregister(upgrade)
    bpy.app.handlers.load_post.remove(upgrade)
