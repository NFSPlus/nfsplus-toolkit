# The texture maker: the inputs of the Principled shader become the _D, _NO, _M and _E textures of the game.
#
#   _D   the color, sRGB. Its alpha is always 1: some shaders of the game take it as the opacity.
#   _M   R metal, G smoothness (1 - roughness), B a cutout (0 is a hole), A 1
#   _NO  R, G the normal (OpenGL, green up), B an occlusion, A 1. The toolkit writes B = 1, because the ambient occlusion of a
#        car is in its vertex colors. A normal map must never keep its own blue.
#   _E   the glow, sRGB
#   _EA  the glow of a light, one function in each channel. The textures from gray images are sRGB: a lamp is so bright in the game that
#        the dark levels of a linear texture are visible as steps.
#
# An input that is one image goes out as its pixels. Any other nodes (Mix, Mapping, Color Ramp ...) get a bake on a plane with
# Cycles. An image of one color counts as a value.
import hashlib
import os
import re

import bpy
import numpy as np

COLORS = {"D", "E"}  # the sRGB textures. The others have values
FLAT = 2.5 / 255  # an image with a smaller range is one color
FROM_NODES = "the export made textures from the nodes"
FLAT_NORMAL = 8 / 255  # DXT compression moves a flat normal map by 3 to 4 steps
BAKE_SIZE = 512  # nodes with no image
# Nodes that depend on the object. A plane cannot show them.
GEOMETRY_NODES = {"NEW_GEOMETRY", "OBJECT_INFO", "AMBIENT_OCCLUSION", "BEVEL", "HAIR_INFO", "PARTICLE_INFO", "WIREFRAME", "LAYER_WEIGHT", "FRESNEL"}


def slug(text):
    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_") or "x"


def to_srgb(x):
    x = np.clip(x, 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.maximum(x, 1e-9) ** (1 / 2.4) - 0.055)


def to_linear(x):
    return np.where(x <= 0.04045, x / 12.92, ((np.maximum(x, 0) + 0.055) / 1.055) ** 2.4)


# The game subtracts this from each channel of T_Emissive of a bucket, thus darker places do not glow. A glass has no limit.
LIMIT = 0.0103


def lifted(a, coded=True):
    """The channels h x w x 4 (sRGB curve) of a bucket, above the limit of the game. R, G and B keep the curve, and A is linear. Black is the
    lightest byte below the limit. coded: the file has the curve, thus its bytes are finer there."""
    a, dark = to_linear(np.clip(a, 0, 1)), np.array((25, 25, 25, 2) if coded else (2, 2, 2, 2)) / 255
    low, high = dark, dark + 1 / 255
    if coded:
        low, high = (np.append(to_linear(x[:3]), x[3]) for x in (low, high))
    # A value between the two bytes becomes a mix of them, and only the lighter byte glows.
    out = np.minimum(low + a * (high - low) / (high - LIMIT), LIMIT + a * (1 - LIMIT))
    out[..., :3] = to_srgb(out[..., :3])
    return out


def write_png(path, rgba):
    """A PNG file from an array h x w x 4 of bytes, the rows from the bottom."""
    h, w = rgba.shape[:2]
    out = bpy.data.images.new("nfsplus_texture", w, h, alpha=True)
    try:
        out.colorspace_settings.name = "Non-Color"
        out.alpha_mode = "CHANNEL_PACKED"
        out.pixels.foreach_set((rgba / np.float32(255)).ravel())
        out.filepath_raw, out.file_format = path, "PNG"
        out.save()
    finally:
        bpy.data.images.remove(out)


# ---- the nodes --------------------------------------------------------------------------------------------------------------

def source(socket):
    """The output that feeds an input, without the reroutes, or None."""
    while socket.is_linked:
        out = socket.links[0].from_socket
        if out.node.type != "REROUTE":
            return out
        socket = out.node.inputs[0]
    return None


def upstream(socket, seen=None):
    """All nodes behind an input, also the nodes in the groups."""
    seen = {} if seen is None else seen
    for link in socket.links:
        node = link.from_node
        if node.as_pointer() in seen:
            continue
        seen[node.as_pointer()] = node
        if node.type == "GROUP" and node.node_tree:
            for n in node.node_tree.nodes:
                seen.setdefault(n.as_pointer(), n)
        for s in node.inputs:
            upstream(s, seen)
    return list(seen.values())


def is_broken(image):
    """The file of the image does not exist."""
    return (image is None or image.source in {"FILE", "TILED"} and not image.packed_file and not image.has_data
            and not os.path.isfile(bpy.path.abspath(image.filepath, library=image.library).replace("<UDIM>", "1001")))


def plain_image(node):
    """An image node that shows its image one time on the UV map."""
    if node.type != "TEX_IMAGE" or node.projection != "FLAT" or node.image is None or node.image.source not in {"FILE", "GENERATED"}:
        return False
    vector = source(node.inputs["Vector"])
    return vector is None or vector.node.type == "UVMAP" or (vector.node.type == "TEX_COORD" and vector.name == "UV")


def find(socket):
    """What feeds an input: ("value", x), ("image", image, channel, invert) or ("nodes",). channel: None is all colors, "gray",
    or 0 to 3."""
    default = socket.default_value
    default = tuple(default)[:3] if hasattr(default, "__len__") else float(default)
    out, invert = source(socket), False
    if out is None:
        return "value", default
    wants_color = socket.type == "RGBA"
    channel = None if wants_color else "gray"
    if not wants_color and out.node.type == "INVERT" and not out.node.inputs["Fac"].is_linked and out.node.inputs["Fac"].default_value == 1:
        behind = source(out.node.inputs["Color"])
        if behind:
            out, invert = behind, True
    node = out.node
    if node.type in {"RGB", "VALUE"} and not invert:
        value = out.default_value
        if wants_color:
            return "value", tuple(value)[:3] if hasattr(value, "__len__") else (value,) * 3
        return "value", float(np.dot(tuple(value)[:3], (0.2126, 0.7152, 0.0722)) if hasattr(value, "__len__") else value)
    if not wants_color and node.type in {"SEPARATE_COLOR", "SEPRGB"} and getattr(node, "mode", "RGB") == "RGB":
        channel = list(node.outputs).index(out)
        behind = source(node.inputs[0])
        if behind is None or behind.name != "Color":
            return ("nodes",)
        out, node = behind, behind.node
    if plain_image(node):
        if is_broken(node.image):
            return "value", default
        if out.name == "Alpha":
            return ("nodes",) if wants_color else ("image", node.image, 3, invert)
        return "image", node.image, channel, invert
    return ("nodes",)


# ---- the arrays: rows from the bottom, as in Blender -------------------------------------------------------------------------

def side(n, limit):
    """The size of a side: the nearest power of two, 4 to the limit."""
    return int(min(max(2 ** round(np.log2(max(n, 1))), 4), limit))


def fit(a, w, h):
    """The array in another size: the mean of the pixels for a whole factor, else linear."""
    while a.shape[0] >= 2 * h and a.shape[0] % 2 == 0:
        a = (a[0::2] + a[1::2]) / 2
    while a.shape[1] >= 2 * w and a.shape[1] % 2 == 0:
        a = (a[:, 0::2] + a[:, 1::2]) / 2
    for axis, n in ((0, h), (1, w)):
        old = a.shape[axis]
        if old != n:
            x = np.clip((np.arange(n) + 0.5) * old / n - 0.5, 0, old - 1)
            i = np.minimum(x.astype(int), max(old - 2, 0))
            f = (x - i).astype(np.float32).reshape([-1 if k == axis else 1 for k in range(a.ndim)])
            a = np.take(a, i, axis) * (1 - f) + np.take(a, np.minimum(i + 1, old - 1), axis) * f
    return a


def levels(a):
    """The mips of an array h x w x 4 of 0 to 1 as bytes, down to 1 x 1. Each value goes up or down at random, thus its mean stays: with the
    nearest value, a dark gradient shows steps in the game, because a lamp is very bright there."""
    random, (h, w), out = np.random.default_rng(0), a.shape[:2], []
    while True:
        out.append(np.floor(np.clip(a, 0, 1) * 255 + random.random(a.shape, np.float32)).clip(0, 255).astype(np.uint8))
        if h == w == 1:
            return out
        h, w = max(h // 2, 1), max(w // 2, 1)
        a = fit(a, w, h)


def green_up(x, y):
    """-1 to 1: above 0, the normal map is OpenGL (green up). Below 0, it is DirectX. Near 0: the map does not tell it.
    The slopes of a real surface have no curl: d(slope u)/dv is equal to d(slope v)/du. A wrong green turns the sign around."""
    z = np.sqrt(np.clip(1 - x * x - y * y, 0.04, 1))
    a, b = np.gradient(x / z, axis=0), np.gradient(y / z, axis=1)
    size = float(np.sqrt((a * a).sum() * (b * b).sum()))
    return float((a * b).sum()) / size if size > 1e-9 else 0.0


class Textures:
    """The texture files of one export, and the bakes. scene: a temporary scene for the bakes. library: the DDS converter (dds.py),
    or None for PNG files."""

    def __init__(self, folder, scene, limit=2048, library=None):
        self.folder, self.scene, self.limit, self.library = folder, scene, limit, library
        self.names, self.contents, self.done = set(), {}, {}
        self.holes = set()  # the files T_Material with transparent pixels
        self.pixels_of, self.ranges = {}, {}

    # -- the files --

    def write(self, stem, suffix, rgb, coded=False):
        """The name of the DDS file of an array h x w x 3 or 4 of 0 to 1. A new file only for new content. coded: a data texture whose R, G
        and B have the sRGB curve. Its alpha is data and has no curve."""
        if coded and not self.library:  # the mod editor makes a linear texture from the PNG
            rgb = np.concatenate([to_linear(np.clip(rgb[..., :3], 0, 1)), rgb[..., 3:]], -1)
        rgba = np.full((*rgb.shape[:2], 4), 255, np.uint8)
        rgba[..., :rgb.shape[2]] = np.round(np.clip(rgb, 0, 1) * 255)
        key = suffix, coded, rgba.shape, hashlib.blake2b(rgba.tobytes(), digest_size=16).digest()
        if key not in self.contents:
            name, n = "%s_%s" % (stem, suffix), 2
            while name.lower() in self.names:
                name, n = "%s_%d_%s" % (stem, n, suffix), n + 1
            self.names.add(name.lower())
            path = os.path.join(self.folder, name)
            if self.library:
                if coded:
                    self.library.write_levels(path + ".dds", [a[::-1] for a in levels(rgb)])
                else:
                    self.library.write(path + ".dds", rgba[::-1], suffix in COLORS)
            else:  # the mod editor makes the DDS file from it (Convert)
                write_png(path + ".png", rgba)
            self.contents[key] = name
        return self.contents[key] + ".dds"

    def flat(self, stem, suffix, rgb):
        """A file of one color."""
        return self.write(stem, suffix, np.full((4, 4, len(rgb)), rgb, np.float64))

    def functions(self, mat, lit, whole, images):
        """T_Emissive of a light: one function in each channel. lit: the functions of the faces, for a light with no image. whole: an image
        with all channels. images: the image of each channel."""
        from . import materials
        stem = slug(mat.name)
        if whole and not is_broken(whole):
            return self.write(stem, "EA", self.pixels(whole))
        used = [None if i is None or is_broken(i) else materials.light_level(mat, k, i, self.pixels(i)[..., :3].mean(-1)) for k, i in enumerate(images)]
        if not any(a is not None for a in used):
            channels = [float(bool(lit & 1 << k)) for k in range(4)]
            return self.flat("light_" + ("".join(c for c, v in zip("RGBA", channels) if v) or "off"), "EA", channels)
        w, h = (max(a.shape[k] for a in used if a is not None) for k in (1, 0))
        rgba = np.stack([np.zeros((h, w)) if a is None else fit(a, w, h) for a in used], -1)
        if materials.resolve(mat)[0] == "LIGHT":
            rgba = np.where([a is not None for a in used], lifted(rgba, bool(self.library)), 0)
        else:
            rgba[..., 3] = to_linear(rgba[..., 3])  # the game takes the curve only from R, G and B
        return self.write(stem, "EA", rgba, coded=True)

    # -- the inputs --

    def pixels(self, image):
        """The pixels of an image as in its file (h x w x 4), not larger than the limit."""
        if image.name_full not in self.pixels_of:
            if len(self.pixels_of) > 12:  # the memory: 64 MB for an image of 2048 x 2048
                self.pixels_of.pop(next(iter(self.pixels_of)))
            w, h = image.size
            a = np.empty(w * h * 4, np.float32)
            image.pixels.foreach_get(a)
            self.pixels_of[image.name_full] = fit(a.reshape(h, w, 4), side(w, self.limit), side(h, self.limit))
        return self.pixels_of[image.name_full]

    def detailed(self, socket, limit=FLAT):
        """An image behind the input is not one color. This needs no bake."""
        for image in {n.image for n in upstream(socket) if n.type == "TEX_IMAGE" and not is_broken(n.image)}:
            if image.name_full not in self.ranges:
                w, h = image.size
                a = np.empty(w * h * 4, np.float32)
                image.pixels.foreach_get(a)
                a = a.reshape(h, w, 4)[::max(1, h // 1024), ::max(1, w // 1024), :3]
                self.ranges[image.name_full] = float((a.max((0, 1)) - a.min((0, 1))).max()) if a.size else 0.0
            if self.ranges[image.name_full] > limit:
                return True
        return False

    def read(self, mat, node, name, color, notes):
        """An input of the shader: a value, or an array (h x w x 3 in sRGB for a color, h x w for a number)."""
        found = find(node.inputs[name])
        if found[0] == "value":
            return found[1] if not color else tuple(float(c) for c in to_srgb(np.array(found[1])))
        if found[0] == "image":
            _, image, channel, invert = found
            a = self.pixels(image)
            coded = not image.is_float and image.colorspace_settings.name not in {"Non-Color", "Linear Rec.709", "Raw", "Linear"}
            if color:
                a = a[..., :3] if coded else to_srgb(a[..., :3])
            elif channel == 3:
                a = a[..., 3]
            else:
                a = a[..., :3] if channel == "gray" else a[..., channel]
                a = to_linear(a) if coded else a
                a = a @ np.array((0.2126, 0.7152, 0.0722), np.float32) if channel == "gray" else a
            a = 1 - a if invert else a
        else:
            a = self.bake(mat, node, name, notes)
            if a is None:
                value = node.inputs[name].default_value
                return tuple(float(c) for c in to_srgb(np.array(tuple(value)[:3]))) if color else float(value)
            a = to_srgb(a[..., :3]) if color else a[..., :3].mean(-1)
        low, high = a.min((0, 1)), a.max((0, 1))
        if (high - low).max() < FLAT:
            mean = a.mean((0, 1))
            return tuple(float(c) for c in mean) if color else float(mean)
        return a

    def normal(self, mat, node, notes):
        """The normal: None (flat), or an array h x w x 2 (x, y from -1 to 1, OpenGL)."""
        out = source(node.inputs["Normal"])
        if out is None:
            return None
        image, strength = None, 1.0
        if out.node.type == "NORMAL_MAP" and out.node.space == "TANGENT" and not out.node.inputs["Strength"].is_linked:
            behind = source(out.node.inputs["Color"])
            if behind is None:
                return None
            if behind.name == "Color" and plain_image(behind.node):
                image, strength = behind.node.image, out.node.inputs["Strength"].default_value
                if is_broken(image):
                    return None
        if image:
            return self.normal_of(image, strength)
        a = self.bake(mat, node, "Normal", notes)
        return None if a is None else self.unit(a[..., :2] * 2 - 1)

    def normal_of(self, image, strength=1.0):
        """As normal(), of the image of a normal map."""
        a = self.pixels(image)
        # Some games keep x in the alpha (DXT5nm).
        red = a[..., 3] if a[..., 0].min() > 0.98 and a[..., 3].std() > 0.004 else a[..., 0]
        xy = np.stack([red, a[..., 1]], -1) * 2 - 1
        if normal_format(image, xy) == "DIRECTX":
            xy[..., 1] *= -1
        return self.unit(xy * strength)

    @staticmethod
    def unit(xy):
        if np.abs(xy).max() < FLAT_NORMAL:
            return None
        return xy / np.maximum(np.linalg.norm(xy, axis=-1, keepdims=True), 1)

    def normal_file(self, mat, node, notes, image=None):
        """The _NO file of an image, or of the normal input of a shader."""
        normal = self.normal_of(image) if image and not is_broken(image) else self.normal(mat, node, notes) if node else None
        if normal is None:
            return self.flat("flat", "NO", (128 / 255, 128 / 255, 1))
        rgb = np.ones((*normal.shape[:2], 3), np.float32)
        rgb[..., :2] = normal * 0.5 + 0.5
        return self.write(self.stem_of(image) if image else self.stem(mat, node, "Normal"), "NO", rgb)

    def bake(self, mat, node, name, notes):
        """An input as an array h x w x 4 (linear), from the nodes. Cycles draws them on a plane with the UVs 0 to 1."""
        if "cycles" not in bpy.context.preferences.addons:
            notes.append("the nodes of %s need the add-on Cycles: the export takes the value of the input" % name)
            return None
        nodes = upstream(node.inputs[name])
        wrong = sorted({n.type for n in nodes if n.type in GEOMETRY_NODES or (n.type == "TEX_COORD" and any(o.is_linked and o.name != "UV" for o in n.outputs))})
        if wrong:
            notes.append("%s has nodes that depend on the object (%s): the texture is not exact" % (name, ", ".join(wrong)))
        images = [n.image for n in nodes if n.type in {"TEX_IMAGE", "TEX_ENVIRONMENT"} and n.image and not is_broken(n.image)]
        scale = max([1.0] + [abs(v) for n in nodes if n.type == "MAPPING" for v in n.inputs["Scale"].default_value[:2]])
        size = side(max([s for i in images for s in i.size] or [BAKE_SIZE]) * min(scale, 4), self.limit)
        layers = {n.uv_map for n in nodes if n.type in {"UVMAP", "NORMAL_MAP"} and n.uv_map} or {"UVMap"}
        attributes = {n.layer_name if n.type == "VERTEX_COLOR" else n.attribute_name for n in nodes if n.type in {"VERTEX_COLOR", "ATTRIBUTE"}} - {""}

        copy = mat.copy()
        target = bpy.data.images.new("nfsplus_bake", size, size, alpha=True, float_buffer=True)
        me = bpy.data.meshes.new("nfsplus_plane")
        me.from_pydata([(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)], [], [(0, 1, 2, 3)])
        for layer in sorted(layers)[:8]:
            me.uv_layers.new(name=layer, do_init=False).data.foreach_set("uv", (0, 0, 1, 0, 1, 1, 0, 1))
        for a in sorted(attributes):  # a color attribute counts as white: it goes out as VColor1, not in the texture
            if a not in layers:
                me.color_attributes.new(a, "FLOAT_COLOR", "CORNER").data.foreach_set("color", [1.0] * 16)
        me.materials.append(copy)
        plane = bpy.data.objects.new("nfsplus_plane", me)
        self.scene.collection.objects.link(plane)
        try:
            tree = copy.node_tree
            if name != "Normal":
                for n in tree.nodes:
                    if n.type == "OUTPUT_MATERIAL":
                        n.is_active_output = False
                emission, output = tree.nodes.new("ShaderNodeEmission"), tree.nodes.new("ShaderNodeOutputMaterial")
                tree.links.new(source(tree.nodes[node.name].inputs[name]), emission.inputs["Color"])
                tree.links.new(emission.outputs[0], output.inputs["Surface"])
                output.is_active_output = True
            for n in tree.nodes:
                n.select = False
            image_node = tree.nodes.new("ShaderNodeTexImage")
            target.colorspace_settings.name = "Non-Color"
            image_node.image, image_node.select, tree.nodes.active = target, True, image_node
            layer = self.scene.view_layers[0]
            self.scene.render.engine = "CYCLES"
            self.scene.cycles.samples, self.scene.cycles.device, self.scene.cycles.use_denoising = 1, "CPU", False
            layer.update()
            for ob in layer.objects:
                ob.select_set(ob is plane, view_layer=layer)
            layer.objects.active = plane
            with bpy.context.temp_override(scene=self.scene, view_layer=layer, object=plane, active_object=plane, selected_objects=[plane]):
                if name == "Normal":
                    bpy.ops.object.bake(type="NORMAL", normal_space="TANGENT", margin=0, use_clear=True)
                else:
                    bpy.ops.object.bake(type="EMIT", margin=0, use_clear=True)
            a = np.empty(size * size * 4, np.float32)
            target.pixels.foreach_get(a)
            notes.append(FROM_NODES)
            return a.reshape(size, size, 4)
        except RuntimeError as e:
            notes.append("the bake of %s failed (%s): the export takes the value of the input" % (name, str(e).strip()))
            return None
        finally:
            bpy.data.objects.remove(plane)
            bpy.data.meshes.remove(me)
            bpy.data.materials.remove(copy)
            bpy.data.images.remove(target)

    # -- the textures of the game --

    def custom(self, mat, node, values, notes, cutout=True):
        """{"T_Diffuse", "T_NO", "T_Material"} of a material. values: (color, metallic, roughness) for a material with no Principled
        shader."""
        same = (mat.name_full, cutout)  # a material on the body and on a door is in two sections
        if same not in self.done:
            self.done[same] = self.make(mat, node, values, notes, cutout)
        return dict(self.done[same])

    def make(self, mat, node, values, notes, cutout):
        if node:
            key = tuple(str(find(node.inputs[n])) for n in ("Base Color", "Metallic", "Roughness", "Alpha")) + (str(self.normal_key(node)),)
            if "nodes" not in str(key) and key in self.done:
                return dict(self.done[key])
            color = self.read(mat, node, "Base Color", True, notes)
            metal = self.read(mat, node, "Metallic", False, notes)
            rough = self.read(mat, node, "Roughness", False, notes)
            alpha = self.read(mat, node, "Alpha", False, notes) if cutout else 1.0
        else:
            key, alpha = None, 1.0
            color, metal, rough = tuple(float(c) for c in to_srgb(np.array(values[0]))), values[1], values[2]
        if not isinstance(alpha, np.ndarray):
            if alpha < 0.95:
                notes.append("it is transparent in Blender, but a Custom material in the game is not")
            alpha = 1.0
        out = {"T_Diffuse": self.color(mat, color, "D", node and "Base Color")}
        out["T_NO"] = self.normal_file(mat, node, notes)
        parts = [metal, 1 - rough, alpha]
        arrays = [p for p in parts if isinstance(p, np.ndarray)]
        if arrays:
            w, h = max(a.shape[1] for a in arrays), max(a.shape[0] for a in arrays)
            rgb = np.stack([fit(p, w, h) if isinstance(p, np.ndarray) else np.full((h, w), p, np.float32) for p in parts], -1)
            out["T_Material"] = self.write(self.stem(mat, node, "Roughness", "Metallic", "Alpha"), "M", rgb)
            if isinstance(alpha, np.ndarray) and alpha.min() < 0.9:
                self.holes.add(out["T_Material"])
        else:
            metal, smooth = step(metal), step(1 - rough)
            out["T_Material"] = self.flat("m%02d_s%02d" % (round(metal * 100), round(smooth * 100)), "M", (metal, smooth, 1))
        if key:
            self.done[key] = dict(out)
        return out

    def color(self, mat, color, suffix, name):
        if isinstance(color, np.ndarray):
            return self.write(self.stem(mat, principled_of(mat), name), suffix, color)
        rgb = [int(round(min(max(c, 0), 1) * 255)) for c in color]
        return self.flat("color_%02x%02x%02x" % tuple(rgb), suffix, [c / 255 for c in rgb])

    def normal_key(self, node):
        out = source(node.inputs["Normal"])
        behind = source(out.node.inputs["Color"]) if out and out.node.type == "NORMAL_MAP" else None
        if out is None or behind is None:
            return None if out is None else "nodes"
        if not plain_image(behind.node):
            return "nodes"
        image = behind.node.image
        return image.name_full, image.nfsplus.normal, out.node.inputs["Strength"].default_value, out.node.inputs["Strength"].is_linked

    def stem(self, mat, node, *names):
        """The name of a texture: from its image, else from the material."""
        for name in names if node else ():
            images = [n.image for n in upstream(node.inputs[name]) if n.type == "TEX_IMAGE" and n.image]
            if len(images) == 1 and (find(node.inputs[name])[0] == "image" or name == "Normal"):
                return self.stem_of(images[0])
        return slug(mat.name)

    @staticmethod
    def stem_of(image):
        text = re.sub(r"(\.\d{3})$", "", image.name)
        text = re.sub(r"(?i)\.(dds|png|jpe?g|tga|tiff?|bmp|webp|exr|psd)$", "", text)
        return slug(re.sub(r"(?i)_(d|m|n|no|nm|nrm|normal|diff|diffuse|albedo|basecolor)$", "", text))


def principled_of(mat):
    from .materials import principled
    return principled(mat)


def step(x):
    """A value of a _M texture, rounded to 0.05."""
    return round(round(min(max(float(x), 0.0), 1.0) * 20) / 20, 2)


def normal_format(image, xy=None):
    """"OPENGL" or "DIRECTX": the choice of the modder, or what the map shows."""
    choice = image.nfsplus.normal
    if choice != "AUTO":
        return choice
    if xy is None:
        return ""
    h, w = xy.shape[:2]
    return "DIRECTX" if green_up(*(fit(xy, min(w, 1024), min(h, 1024))[..., k] for k in (0, 1))) < -0.05 else "OPENGL"


class NFSPLUS_PG_image(bpy.types.PropertyGroup):
    normal: bpy.props.EnumProperty(
        name="Normal map", items=[
            ("AUTO", "Auto", "The export finds the direction of the green channel from the map"),
            ("OPENGL", "OpenGL", "Green points up, as in Blender"),
            ("DIRECTX", "DirectX", "Green points down. The export turns it around")])


def register():
    bpy.utils.register_class(NFSPLUS_PG_image)
    bpy.types.Image.nfsplus = bpy.props.PointerProperty(type=NFSPLUS_PG_image)


def unregister():
    del bpy.types.Image.nfsplus
    bpy.utils.unregister_class(NFSPLUS_PG_image)
