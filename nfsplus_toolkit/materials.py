# The material types of the toolkit, the names of the sections, the preview and the entries of the manifest.
import json
import re
import zlib

import bpy
from bpy.app.handlers import persistent

from . import proxies, swatches, textures
from .textures import slug

PAINT_BASE, CUSTOM_BASE, GLOW_BASE, PLATE_BASE = "M_CarPaint_Max", "M_Engine_Max", "M_Interior_Max", "M_LicensePlate_Max"
LIGHT_BASE = "M_LBucket_Max"  # the same rule: a car with the older light bucket gets that one
GLASS_BASE = "M_LGlass_OuterClear_Max"  # a car without it: the addon takes another light glass of the car
SIDES = {"FRONT": "Front", "REAR": "Rear", "LEFT": "Left", "RIGHT": "Right"}
BRIGHTNESS = 0.4  # the start value of a custom material
SWATCH_BRIGHTNESS = 0.65  # M_Engine_Max then looks nearly as the opaque shader (game test 2026-12-25, meshes.md 15.54). The start value before 0.19.0
MAX_NAME = 63  # the longest name of an object in Blender, thus of a section
# The livery of the game takes a section by a token anywhere in its name (car-mod-mesh.md "The section names").
TOKENS = ("m_carpaint_", "m_paint", "m_carbon", "m_glass_window", "m_glassopaque_window")
# The toolkit makes the entries of these bases from the materials of Blender.
MADE = re.compile(r"(?i)M_(Engine|Interior|CarPaint|LicensePlate|Glass_Window(Front|Rear|Left|Right)|Opaque_\w+)_Max")
GAME_NAME = re.compile(r"^(M_\w+_Max)(\.\d+)?$", re.I)

# The numbers are in the .blend files: do not change them.
TYPES = [
    ("AUTO", "Auto", "The toolkit finds the type from the name of the material and from its glow", 0),
    ("SWATCH", "Swatch", "A look of the shared palette of the game, from the panel Default materials", 5),
    ("CUSTOM", "Custom", "The colors and the textures of the Principled shader", 1),
    ("GLOW", "Custom with glow", "As Custom, and the emission of the Principled shader glows", 6),
    ("PAINT", "Car paint", "The paint and the wrap of the player", 2),
    ("TRIM", "Paint trim", "Carbon, chrome and the other fixed looks of the paint shader", 8),
    ("WINDOW", "Window", "The window glass, with the tint of the player", 3),
    ("GLASS", "Glass", "Clear or tinted glass with your own tint: lights, gauges, a sunroof, a wind deflector", 9),
    ("LIGHT", "Light", "The inside of a light: the reflector, the bulbs and the housing. The panel Lights gives it the functions", 10),
    ("PLATE", "License plate", "The plate of the player. Use Add license plate: the mesh needs its UV maps", 7),
    ("GAME", "Game material", "A material of the proxy car, by its name in the game", 4),
]
LABELS = {t[0]: t[1] for t in TYPES}

# The values of a Glass: (property, label, the parameters of the game, start value, highest value of the slider, text). The newer light glass
# (cs_lglass) and the older ones share most of the names. An unknown name has no effect in the game.
GLASS_VALUES = [
    ("glass_opacity", "Opacity", ("_OpacityIntensity",), 0.0, 3.0, "How strongly the glass covers the things behind it. With 0, the tint only colors the view through the glass. The stock lights have 1 to 2"),
    ("glass_thickness", "Thickness", ("_GlassThickness",), 0.2, 3.0, "The thickness of the glass for the refraction. The stock lights have 0.5 to 1"),
    ("glass_smoothness", "Smoothness", ("_Smoothness", "A_Smoothness"), 1.0, 1.0, "The sharpness of the reflections"),
    ("glass_metallic", "Metallic", ("A_Metalness",), 0.0, 1.0, "1 is clear glass with strong reflections, 0 is milky glass. The stock lights have 0 to 0.3"),
    ("glass_distortion", "Distortion", ("_Distortion_Amount_Near",), 0.0, 200.0, "How much the normal map bends the view through the glass. The stock lights have 10 to 60"),
    ("glass_blur_near", "Blur near", ("_Blur_Near",), 0.0, 1.0, "Frosted glass, for a camera near the glass. The stock lights have 0.1 to 0.2"),
    ("glass_blur_far", "Blur far", ("_Blur_Far",), 0.0, 1.0, "Frosted glass, for a camera far from the glass. The stock lights have 0.05 to 0.2"),
    ("glass_blur_fade", "Fade distance", ("__BlurFadeOutDistance",), 1.0, 100.0, "The distance between Blur near and Blur far"),
    ("glass_blur_contrast", "Contrast", ("_BlurContrast",), 1.0, 3.0, "The contrast of the blur"),
    ("glass_blur_invert", "Invert", ("_InvertBlur",), 0.0, 1.0, "Turns the mask of the blur around"),
]
GLASS_TINT = ("C_ClearGlass", "C_RedGlass", "C_OrangeGlass", "C_MiscGlass")  # one color for each tile of UV 0: with one tint, the UV map is free
PATTERN = 30.0  # the start value of Distortion for a glass with a normal map: the most common value of the stock lights
GLASS_COLORS = [("red", "glass_red"), ("orange", "glass_orange"), ("amber", "glass_orange"), ("yellow", "glass_yellow"), ("blue", "glass_blue"),
                ("purple", "glass_purple"), ("smoked", "glass_smoked"), ("smoke", "glass_smoked"), ("tinted", "glass_smoked"), ("dark", "glass_black"),
                ("black", "glass_black")]  # a word of the name -> the start values

# The colors of the light functions: (property, label, the parameter of the game, start value). The start values are from the lights of the
# JZX100, which the team tested in the game.
LIGHT_COLORS = [
    ("light_headlight", "Headlight", "LC_Headlight", (1, 1, 1)),
    ("light_running", "Running light", "LC_DTRL", (1, 1, 1)),
    ("light_blinker", "Blinker", "LC_Blinker", (1, 0.589, 0)),
    ("light_tail", "Taillight", "LC_Taillight", (0.485, 0.035, 0)),
    ("light_brake", "Brake light", "LC_Brake", (1, 0.02, 0)),
    ("light_reverse", "Reverse light", "LC_ReverseLight", (1, 1, 1)),
]
# The channels R, G, B, A of T_Emissive: (property, label, the word in the name of a section).
LIGHT_IMAGES = [("light_image_r", "Blinker", "blinker"), ("light_image_g", "Running and tail", "running"),
                ("light_image_b", "Headlight and reverse", "main"), ("light_image_a", "Brake light", "brake")]
LIT = {"LIGHT", "GLASS"}  # the types that can glow with a function


def light_images(mat):
    """(the image with all channels, [the image of each channel])."""
    p = mat.nfsplus
    return p.light_ea, [getattr(p, key) for key, *_ in LIGHT_IMAGES]


BAKED = "nfsplus_bake"  # the mark of an image of the bake: its exposure


def light_level(mat, k, image, a):
    """The values of a channel of T_Emissive from the gray pixels of its image. A baked image has the light itself, thus it gets the exposure
    and the curve of an sRGB image."""
    strength = getattr(mat.nfsplus, "light_strength_" + "rgba"[k])
    if BAKED in image and image.is_float:
        return textures.to_srgb(a * float(image[BAKED]) * strength)
    return textures.np.clip(a * strength, 0, 1)


def has_light_images(mat):
    whole, images = light_images(mat)
    return bool(whole or any(images))


def search_game(self, context, text):
    """The materials of the selected car, for the name of a Game material."""
    car = proxies.BY_ID.get(context.scene.nfsplus.proxy)
    return [n for n in proxies.materials_of(car) if text.lower() in n.lower()] if car else []


def auto_type(name):
    """(type, value) from the name of a material. value: the side of a window, or the game name."""
    game = GAME_NAME.match(name)
    if game:
        return "GAME", game.group(1)
    low = re.sub(r"[^a-z0-9]+", "_", name.lower())
    if "carpaint" in low or "car_paint" in low or "bodypaint" in low or "body_paint" in low:
        return "PAINT", ""
    if "window" in low or "windshield" in low or "windscreen" in low:
        for side in ("rear", "left", "right", "front"):
            if side in low:
                return "WINDOW", side.upper()
        if "windshield" in low or "windscreen" in low:
            return "WINDOW", "FRONT"
    if low.startswith("m_licenseplate"):
        return "PLATE", ""
    words = set(low.split("_"))
    if words & {"bucket", "lbucket", "lightbucket"}:
        return "LIGHT", ""
    if words & {"glass", "lens"} and not words & {"mirror", "opaque"}:
        return "GLASS", ""
    return "CUSTOM", ""


def resolve(mat):
    """(type, value) of a material: the choice of the modder, or the type of its name."""
    p = mat.nfsplus
    if p.type == "AUTO":
        kind, value = auto_type(mat.name)
        return ("GLOW" if kind == "CUSTOM" and glows(mat) else kind), value
    if p.type == "SWATCH":
        return "SWATCH", p.swatch
    if p.type == "TRIM":
        return "TRIM", p.trim
    if p.type == "WINDOW":
        return "WINDOW", p.side
    if p.type == "GAME":
        return "GAME", p.game_name.strip()
    return p.type, ""


def base_of(mat):
    """The base material in the game, or "" when the type has no name yet."""
    kind, value = resolve(mat)
    return {"PAINT": PAINT_BASE, "TRIM": PAINT_BASE, "CUSTOM": CUSTOM_BASE, "GLOW": GLOW_BASE, "PLATE": PLATE_BASE, "GLASS": GLASS_BASE, "LIGHT": LIGHT_BASE, "SWATCH": swatches.BASE,
            "WINDOW": "M_Glass_Window%s_Max" % SIDES.get(value, "Front"), "GAME": value}[kind]


def has_damage(mat):
    """True if the game puts scratches on the material: UVChannel3 is then the place in the damage mask."""
    return bool(re.match(r"(?i)M_(CarPaint_(Trim_\w+_)?Max|Glass_Window)", base_of(mat)))


def fit_name(name):
    """The name, or its start and a number when it is too long."""
    return name if len(name) <= MAX_NAME else name[:MAX_NAME - 9] + "_%08x" % zlib.crc32(name.encode())


def section_name(mat, prefix="", alone=False):
    """The name of the section of a material. It carries the token of the livery only for paint and windows. alone: a swatch or a trim that
    does not share its section."""
    kind, value = resolve(mat)
    name = slug(mat.name)
    if kind == "SWATCH" and not alone:  # all swatches of one place are one section: UVChannel1 selects the cell
        name = "opaque"
    elif kind == "TRIM":  # as the swatches: VColor1 selects the trim. The token gives it the wrap
        name = "m_carpaint_trim" + ("_" + re.sub(r"(?i)^trim_", "", name) if alone else "")
    elif kind == "PLATE":
        name = "m_licenseplate"
    elif kind == "GAME":
        name = slug(value)
    elif kind == "PAINT":
        name = "m_carpaint_" + re.sub(r"(?i)^(m_)?car_?paint_?", "", name).strip("_")
        name = name if len(name) > len("m_carpaint_") else "m_carpaint_body"
    else:
        for token in TOKENS:  # "rim_carbon" has the token m_carbon by accident
            plain = token.strip("_").replace("_", "")
            name = re.sub(re.escape(token.rstrip("_")), plain, name, flags=re.I)
        if kind == "WINDOW":
            rest = re.sub(r"(?i)^(m_?)?(glass_?)?(window_?|windshield_?|windscreen_?)?(%s_?)?" % value, "", name)
            name = "m_glass_window_%s" % value.lower() + ("_" + rest if rest else "")
    return fit_name(prefix + name)


def unique(name, used):
    """The name, or the name with a number when another section has it (the case does not count)."""
    out, n = name, 2
    while out.lower() in used:
        tail = "_%d" % n
        out, n = name[:MAX_NAME - len(tail)] + tail, n + 1
    used.add(out.lower())
    return out


# ---- the shader of a material ------------------------------------------------------------------------------------------------

PREVIEW = "NFS+ preview"  # the name of the node that the toolkit adds. The nodes of the modder stay next to it
RAMP_NODES = tuple(PREVIEW + x for x in (" ramp", " split", " UV"))  # the heat tint
PATTERN_NODES = tuple(PREVIEW + x for x in (" pattern", " place", " colors"))  # the carbon of a trim


def output_of(mat):
    return mat.node_tree.get_output_node("ALL") or mat.node_tree.get_output_node("EEVEE") or mat.node_tree.get_output_node("CYCLES")


def principled(mat):
    """The Principled shader of the modder, or None."""
    if not mat.use_nodes or not mat.node_tree:
        return None
    output = output_of(mat)
    link = output.inputs["Surface"].links if output else None
    node = link[0].from_node if link else None
    if node and node.type == "BSDF_PRINCIPLED" and node.name != PREVIEW:
        return node
    return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED" and n.name != PREVIEW), None)


def glows(mat):
    node = principled(mat)
    if not node or (node.inputs["Emission Strength"].default_value <= 0 and not node.inputs["Emission Strength"].is_linked):
        return False
    color = node.inputs["Emission Color"]
    return color.is_linked or max(tuple(color.default_value)[:3]) > 0


def images(mat):
    """The images behind the inputs that the export takes."""
    node, kind = principled(mat), resolve(mat)[0]
    whole, more = light_images(mat) if kind in LIT else (None, [])
    more = [i for i in [whole] + more if i]
    if kind == "GLASS" and mat.nfsplus.glass_normal:
        return [mat.nfsplus.glass_normal] + more
    if not node:
        return more
    names = ("Normal",) if kind == "GLASS" else ("Base Color", "Metallic", "Roughness", "Normal", "Alpha") + (("Emission Color",) if kind == "GLOW" else ())
    return list({n.image: None for name in names for n in textures.upstream(node.inputs[name]) if n.type == "TEX_IMAGE" and n.image} | dict.fromkeys(more))


def normal_image(mat):
    """The image of the normal map, or None."""
    if resolve(mat)[0] == "GLASS" and mat.nfsplus.glass_normal:
        return mat.nfsplus.glass_normal
    node = principled(mat)
    found = [n.image for n in textures.upstream(node.inputs["Normal"]) if n.type == "TEX_IMAGE" and n.image] if node else []
    return found[0] if found else None


def uv_name(mat):
    """The name of the UV map that the textures of a Custom material use, or None (the active one)."""
    kind = resolve(mat)[0]
    node = principled(mat) if kind in {"CUSTOM", "GLOW", "LIGHT"} or kind == "GLASS" and not mat.nfsplus.glass_normal else None
    for name in () if not node else ("Normal",) if kind == "GLASS" else ("Base Color", "Roughness", "Metallic", "Normal", "Alpha", "Emission Color"):
        for n in textures.upstream(node.inputs[name]):
            if n.type == "TEX_IMAGE":
                for m in textures.upstream(n.inputs["Vector"]):
                    if m.type == "UVMAP" and m.uv_map:
                        return m.uv_map
    return None


def swatch_entry(swatch, name, files):
    """A swatch as a custom material, for a section that has the UVs of another material."""
    return {"name": name, "base": CUSTOM_BASE, "textures": files.make(None, None, (swatch.linear, swatch.metal, 1 - swatch.smooth), [], True),
            "vectors": {"EXT_EngineBrightness": [SWATCH_BRIGHTNESS, 0, 0, 0]}}


# ---- the glass ----------------------------------------------------------------------------------------------------------------

def glass_guess(mat):
    """(the start values, a tint or None) for a glass that has no values yet: from the words of its name, else from its color."""
    words = re.split(r"[^a-z]+", mat.name.lower())
    for word, key in GLASS_COLORS:
        if word in words:
            return swatches.GLASS_BY_ID[key], None
    node = principled(mat)
    socket = node.inputs["Base Color"] if node else None
    color = tuple(mat.diffuse_color)[:3] if socket is None else tuple(socket.default_value)[:3] if not socket.is_linked else (1.0, 1.0, 1.0)
    if max(color) - min(color) > 0.2:
        return swatches.GLASS_BY_ID["glass_red"], color
    return swatches.GLASS_BY_ID["glass_clear"], None


def set_glass(p, glass, tint=None):
    p.glass_tint, p.glass_opacity, p.glass_thickness, p.glass_metallic = tint or glass.linear, glass.opacity, glass.thickness, glass.metallic
    p.glass_distortion = PATTERN if normal_image(p.id_data) else 0


def glass_values(mat):
    """{property: value} of a Glass. A material with the type Auto has the start values."""
    p, out = mat.nfsplus, {}
    for key, *_ in GLASS_VALUES:
        out[key] = getattr(p, key)
    out["glass_tint"] = tuple(p.glass_tint)
    if p.type == "AUTO":
        glass, tint = glass_guess(mat)
        out.update(glass_tint=tint or glass.linear, glass_opacity=glass.opacity, glass_thickness=glass.thickness, glass_metallic=glass.metallic, glass_distortion=PATTERN if normal_image(mat) else 0)
    return out


def own_glass(mat):
    """A glass with the type Auto gets the type Glass with the same values, thus the 3D view shows them."""
    if mat.nfsplus.type == "AUTO" and resolve(mat)[0] == "GLASS" and not mat.library:
        for key, value in glass_values(mat).items():
            setattr(mat.nfsplus, key, value)
        mat.nfsplus.type = "GLASS"


def light_values(mat, files, lit):
    """(T_Emissive, the vectors) of a light. lit: the functions of the faces (lights.py), for a light with no image."""
    number, p = lambda v: round(float(v), 4), mat.nfsplus
    vectors = {name: [*(number(v) for v in getattr(p, key)), 1] for key, _, name, _ in LIGHT_COLORS}
    vectors["EXT_GlobalLightIntensity"] = [number(p.light_brightness), 0, 0, 0]
    return files.functions(mat, lit, *light_images(mat)), vectors


def light_snapshot(p):
    return {key: tuple(getattr(p, key)) for key, *_ in LIGHT_COLORS} | {"light_brightness": p.light_brightness}


def read_light(p, vectors, textures, before):
    """The colors and the brightness of a manifest into the fields. It removes the keys that the export writes again. before: the values of
    the material before the first of its sections. Only a changed value counts, because each section of a material has all values."""
    pairs = [(key, name, 3) for key, _, name, _ in LIGHT_COLORS] + [("light_brightness", "EXT_GlobalLightIntensity", 1)]
    for key, name, n in pairs:
        v, old = vectors.pop(name, None), before[key]
        if v and any(abs(a - b) > 1e-3 for a, b in zip(v[:n], old if n > 1 else (old,))):
            setattr(p, key, v[:3] if n > 1 else v[0])
    name = slug(p.id_data.name)
    if re.fullmatch(r"(light_\w+|%s(_\d+)?)_EA\.(dds|png)" % re.escape(name), textures.get("T_Emissive") or ""):
        textures.pop("T_Emissive")


def glass_entry(mat, files, notes, lit=0):
    """The textures and the vectors of a Glass. A glass with no light function does not glow: its emissive texture is black."""
    values, p = glass_values(mat), mat.nfsplus
    normal = files.normal_file(mat, principled(mat), notes, p.glass_normal)
    number = lambda v: round(float(v), 4)
    vectors = {name: [*(number(v) for v in values["glass_tint"]), 1] for name in GLASS_TINT}
    for key, _, names, *_ in GLASS_VALUES:
        for name in names:
            vectors[name] = [number(values[key])] * 4 if name == "_GlassThickness" else [number(values[key]), 0, 0, 0]
    # The oldest glass (cs_pbr_lightglass_max) has the opacity and the smoothness in one value.
    vectors["GlassOpacitySmooth"] = [number(min(values["glass_opacity"], 1)), number(values["glass_smoothness"]), 0, 0]
    if lit or has_light_images(mat):
        glow, more = light_values(mat, files, lit)
        vectors.update(more)
    else:
        glow = files.color(mat, (0, 0, 0), "E", "")
        vectors["EXT_GlobalLightIntensity"] = [0, 0, 0, 0]
    return {"T_NoMT": normal, "T_Normalmap": normal, "T_Emissive": glow}, vectors


def tile_colors(mat):
    """A mod with its own color for each tile of UV 0: the UV map selects the color, thus the export must not move it."""
    return any(k in GLASS_TINT for k in (json.loads(mat.nfsplus.kept) if mat.nfsplus.kept else {}).get("vectors", {}))


def read_glass(p, vectors, textures, toolkit=False):
    """The values of a manifest into the fields. It removes the keys that the export writes again. toolkit: the toolkit wrote the manifest.
    It writes one tint into the four colors, thus the one that is not the same is the new tint of the mod editor."""
    colors = [tuple(vectors.get(k, ())) for k in GLASS_TINT]
    new = [c for c in colors if colors.count(c) == 1]
    if toolkit and len(new) == 1 and new[0]:
        vectors.update({k: list(new[0]) for k in GLASS_TINT})
    tint = vectors.get("C_ClearGlass")
    if tint:
        p.glass_tint = tint[:3]
    for key, _, names, *_ in GLASS_VALUES:
        v = vectors.get(names[0])
        if v:
            setattr(p, key, v[0])
        for name in names:
            vectors.pop(name, None)
    for name in GLASS_TINT:
        if vectors.get(name) == tint:
            vectors.pop(name, None)
    vectors.pop("GlassOpacitySmooth", None)
    if not any((vectors.get("EXT_GlobalLightIntensity") or [0])[:1]):
        vectors.pop("EXT_GlobalLightIntensity", None)
    for name in ("T_NoMT", "T_Normalmap"):
        textures.pop(name, None)
    if (textures.get("T_Emissive") or "").startswith("color_000000"):
        textures.pop("T_Emissive")


def entry(mat, name, files, notes, lit=0):
    """The entry of a section in the manifest. files: textures.Textures. lit: the light functions of its faces."""
    out = entry_of(mat, name, files, notes, lit)
    for key, values in (json.loads(mat.nfsplus.kept) if mat.nfsplus.kept else {}).items():
        out[key] = {**out.get(key, {}), **values}
    return out


def entry_of(mat, name, files, notes, lit=0):
    kind, _ = resolve(mat)
    out = {"name": name, "base": base_of(mat), "textures": {}}
    if kind == "GLASS":
        out["textures"], out["vectors"] = glass_entry(mat, files, notes, lit)
        return out
    if kind not in {"CUSTOM", "GLOW", "LIGHT"}:
        return out
    node = principled(mat)
    out["textures"] = files.custom(mat, node, (tuple(mat.diffuse_color)[:3], mat.metallic, mat.roughness), notes, kind != "LIGHT")
    if kind == "LIGHT":
        out["textures"]["T_Normal"] = out["textures"].pop("T_NO")  # the bucket has another name for it
        out["textures"]["T_Emissive"], out["vectors"] = light_values(mat, files, lit)
    elif kind == "CUSTOM":
        out["vectors"] = {"EXT_EngineBrightness": [round(mat.nfsplus.brightness, 3), 0, 0, 0]}
    else:
        color, strength = (0.0, 0.0, 0.0), 0.0
        if node:
            color = files.read(mat, node, "Emission Color", True, notes)
            strength = node.inputs["Emission Strength"].default_value
        out["textures"]["T_Emissive"] = files.color(mat, color, "E", "Emission Color")
        out["vectors"] = {"EmissiveStrenght": [round(strength, 3), 0, 0, 0], "EXT_GlobalLightIntensity": [1, 0, 0, 0]}
    return out


# ---- the preview ------------------------------------------------------------------------------------------------------------
# A Swatch, a Car paint, a Window, a Glass and a License plate get their look from the game. The toolkit shows it with one more Principled
# shader, and the nodes of the modder stay in the material. The other types show the nodes of the modder.

def paint_color(context):
    scene = context.scene if context else None
    return tuple(scene.nfsplus.paint_color) if scene and hasattr(scene, "nfsplus") else (0.05, 0.12, 0.35)


def remove_nodes(tree, names):
    for name in names:
        if name in tree.nodes:
            tree.nodes.remove(tree.nodes[name])


def pattern_nodes(tree, node, trim, size):
    """The carbon of a trim in the preview. It is a 3D pattern, thus it needs no UV map."""
    texture = tree.nodes.new("ShaderNodeTexVoronoi" if trim.pattern == "forged" else "ShaderNodeTexChecker")
    place = tree.nodes.new("ShaderNodeTexCoord")
    dark, light = (tuple(c * f for c in trim.linear) + (1,) for f in (0.35, 3.0))
    texture.inputs["Scale"].default_value = {"weave": 250, "large": 90, "forged": 90}[trim.pattern] / size
    tree.links.new(place.outputs["Object"], texture.inputs["Vector"])
    made, out = [texture, place], texture.outputs["Color"]
    if trim.pattern == "forged":
        ramp = tree.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color, ramp.color_ramp.elements[1].color = dark, light
        tree.links.new(out, ramp.inputs[0])
        out = ramp.outputs[0]
        made.append(ramp)
    else:
        texture.inputs["Color1"].default_value, texture.inputs["Color2"].default_value = dark, light
    for k, n in enumerate(made):
        n.name, n.location = PATTERN_NODES[k], (node.location.x - 300 - 180 * k, node.location.y - 250)
    tree.links.new(out, node.inputs["Base Color"])


def preview(mat, context=None):
    from . import colors
    kind = mat.nfsplus.type
    player = colors.owner(context or bpy.context, mat, "glass_tint") if kind == "GLASS" else None
    mat.nfsplus.player_tint = player is not None
    swatch = swatches.BY_ID.get(mat.nfsplus.swatch) if kind == "SWATCH" else swatches.TRIM_BY_ID.get(mat.nfsplus.trim) if kind == "TRIM" else None
    if not mat.use_nodes:
        if kind not in {"PAINT", "WINDOW", "GLASS", "PLATE"} and not swatch:
            return
        old = tuple(mat.diffuse_color)[:3], mat.metallic, mat.roughness
        mat.use_nodes = True
        node = principled(mat)
        if node:  # the look before, for a return to Custom
            node.inputs["Base Color"].default_value = (*old[0], 1)
            node.inputs["Metallic"].default_value, node.inputs["Roughness"].default_value = old[1:]
    tree, output = mat.node_tree, output_of(mat)
    if output is None:
        output = tree.nodes.new("ShaderNodeOutputMaterial")
    node, surface = tree.nodes.get(PREVIEW), output.inputs["Surface"]
    if kind not in {"PAINT", "WINDOW", "GLASS", "PLATE"} and not swatch:
        if node:
            before = tree.nodes.get(mat.nfsplus.shader)
            tree.nodes.remove(node)
            remove_nodes(tree, RAMP_NODES + PATTERN_NODES)
            before = before or principled(mat)
            shader = next((o for o in before.outputs if o.type == "SHADER"), None) if before else None
            if shader:
                tree.links.new(shader, surface)
            mat.surface_render_method = "BLENDED" if mat.nfsplus.blended else "DITHERED"
        return
    if node is None:
        mat.nfsplus.shader = surface.links[0].from_node.name if surface.is_linked else ""
        mat.nfsplus.blended = mat.surface_render_method == "BLENDED"
        node = tree.nodes.new("ShaderNodeBsdfPrincipled")
        node.name = node.label = PREVIEW
        node.location = output.location.x - 320, output.location.y - 340
        tree.links.new(node.outputs[0], surface)
    color, metal, rough, coat, alpha = (0.8, 0.8, 0.8), 0.0, 0.5, 0.0, 1.0
    if swatch:
        color, metal, rough = swatch.linear, swatch.metal, 1 - swatch.smooth
        coat = 1.0 if swatch.pattern and swatch.smooth > 0.9 else 0.0
    elif kind == "PAINT":
        color, metal, rough, coat = paint_color(context or bpy.context), 0.4, 0.35, 1.0
    elif kind == "WINDOW":
        color, rough, alpha = (0.01, 0.01, 0.01), 0.0, 0.35
    elif kind == "GLASS":
        p = mat.nfsplus
        color, rough = tuple(min(c, 1) for c in (player.color if player else p.glass_tint)), min(1 - p.glass_smoothness + p.glass_blur_near, 1)
        # With Opacity 0, a dark tint still makes the view through the glass darker.
        alpha = max(0.12 + 0.68 * (1 - 0.3 ** p.glass_opacity), 1 - 0.88 * max(color))
    mat.surface_render_method = "BLENDED" if kind in {"WINDOW", "GLASS"} else "DITHERED"
    for name, x in (("Base Color", (*color, 1)), ("Metallic", metal), ("Roughness", rough), ("Coat Weight", coat), ("Alpha", alpha)):
        node.inputs[name].default_value = x
    mat.diffuse_color, mat.metallic, mat.roughness = (*color, alpha), metal, rough  # the Solid view
    remove_nodes(tree, PATTERN_NODES)
    if swatch and swatch.pattern:
        pattern_nodes(tree, node, swatch, mat.nfsplus.pattern_size)
    ramp = tree.nodes.get(RAMP_NODES[0])
    if swatch and swatch.heat:
        if ramp is None:
            ramp, split, uv = (tree.nodes.new("ShaderNode" + n) for n in ("ValToRGB", "SeparateXYZ", "UVMap"))
            uv.uv_map = HEAT_UV
            for k, n in enumerate((ramp, split, uv)):
                n.name, n.location = RAMP_NODES[k], (node.location.x - 300 - 180 * k, node.location.y)
            elements, stops = ramp.color_ramp.elements, list(enumerate(swatches.HEAT))[4:]
            place = lambda k: k / (len(swatches.HEAT) - 1)
            elements[0].position = place(stops[0][0])
            for k, _ in stops[1:-1]:
                elements.new(place(k))
            for e, (_, c) in zip(elements, stops):
                e.color = (*(float(textures.to_linear(textures.np.float64(int(c[i:i + 2], 16) / 255))) for i in (0, 2, 4)), 1)
            # The ramp needs u only: Blender makes a number from a vector as the mean of its parts.
            tree.links.new(uv.outputs[0], split.inputs[0])
            tree.links.new(split.outputs[0], ramp.inputs[0])
        tree.links.new(ramp.outputs[0], node.inputs["Base Color"])
    elif ramp:
        remove_nodes(tree, RAMP_NODES)


# ---- the UVs of the heat tint -------------------------------------------------------------------------------------------------
HEAT_UV = "HeatTint"  # u: 0 is the cold end, 1 the hot end


def heat_uvs(points):
    """u of each point along the longest axis of the points. The hot end is the rear end (+Y), or the larger X, or the top."""
    np = textures.np
    points = np.asarray(points, float)
    if len(points) < 2:
        return np.zeros(len(points))
    centered = points - points.mean(0)
    axis = np.linalg.svd(centered[::max(1, len(points) // 20000)], full_matrices=False)[2][0]
    lead = axis[1] if abs(axis[1]) > 0.3 else axis[np.abs(axis).argmax()]
    t = centered @ (axis if lead > 0 else -axis)
    return (t - t.min()) / max(np.ptp(t), 1e-9)


# ---- the data of a material and its panel ----------------------------------------------------------------------------

def changed(self, context):
    preview(self.id_data, context)


def relit(self, context):
    from . import lights
    lights.touch()


class NFSPLUS_PG_material(bpy.types.PropertyGroup):
    type: bpy.props.EnumProperty(name="Type", items=TYPES, default="AUTO", update=changed)
    swatch: bpy.props.EnumProperty(name="Swatch", items=[(s.id, s.name, "", s.row * 16 + s.column) for s in swatches.ALL], default="plastic_rough_black", update=changed)
    trim: bpy.props.EnumProperty(name="Trim", items=[(t.id, t.name, "", t.index) for t in swatches.TRIMS], default="trim_carbon_a", update=changed)
    pattern_size: bpy.props.FloatProperty(
        name="Pattern size", default=1.0, min=0.1, soft_max=5.0, max=20.0, update=changed,
        description="1 is the size on the cars of the game. The export makes the UV map of the pattern. To make your own, name it UVChannel1")
    side: bpy.props.EnumProperty(
        name="Side", items=[(k, v, "The game changes the tint and breaks the glass of each side alone") for k, v in SIDES.items()],
        description="The window of the car")
    game_name: bpy.props.StringProperty(name="Name", search=search_game, search_options={"SORT", "SUGGESTION"},
                                        description="The name in the game, for example M_Interior_Max. The list has the materials of the car that you selected")
    brightness: bpy.props.FloatProperty(
        name="Brightness", default=BRIGHTNESS, min=0.0, max=1.0, subtype="FACTOR",
        description="The brightness of the color and of the reflections in the game. The preview does not show it")
    glass_tint: bpy.props.FloatVectorProperty(name="Tint", subtype="COLOR", size=3, default=(1, 1, 1), min=0, soft_max=1, max=8, update=changed,
                                              description="The color of the glass")
    glass_reflections: bpy.props.BoolProperty(
        name="Reflections", default=True, description="The glass reflects the sky and the road, as the outer glass of most stock lights")
    glass_normal: bpy.props.PointerProperty(name="Normal map", type=bpy.types.Image,
                                            description="The pattern of the glass, for example the lines of a headlight. Empty: the normal map of the shader")
    for _key, _label, _, _value, _most, _text in GLASS_VALUES:
        __annotations__[_key] = bpy.props.FloatProperty(name=_label, default=_value, min=0, soft_max=_most, max=max(_most, 1) * (1 if _most == 1 else 10),
                                                        step=5 if _most <= 3 else 100, precision=2, description=_text, update=changed)
    del _key, _label, _value, _most, _text
    for _key, _label, _, _value in LIGHT_COLORS:
        __annotations__[_key] = bpy.props.FloatVectorProperty(name=_label, subtype="COLOR", size=3, default=_value, min=0, soft_max=1, max=100, update=relit,
                                                              description="The color of the glow. With a colored glass in front, a color near white is best")
    for _key, _label, _ in LIGHT_IMAGES:
        __annotations__[_key] = bpy.props.PointerProperty(name=_label, type=bpy.types.Image, update=relit,
                                                          description="A grayscale image on UV 0: white is on. Bake makes it, or select your own image")
    for _key, _label, _ in LIGHT_IMAGES:
        __annotations__["light_strength_" + _key[-1]] = bpy.props.FloatProperty(
            name="Strength", default=1.0, min=0, soft_max=4, max=1000, step=5, precision=2, update=relit, description="Makes the baked glow stronger or weaker, with no new bake")
    del _key, _label, _value
    light_ea: bpy.props.PointerProperty(name="All in one", type=bpy.types.Image, update=relit,
                                        description="A ready _EA texture: R blinker, G running light or taillight, B headlight or reverse light, A brake light. It goes before the other images")
    light_source: bpy.props.StringProperty(options={"HIDDEN"})  # the material that the light material was made from
    light_brightness: bpy.props.FloatProperty(name="Brightness", default=1.0, min=0, soft_max=10, max=100, step=10, precision=2,
                                              description="The strength of the glow in the game. All functions of the lamp share it. The view shows it as the game does by day. At night it looks brighter. The first bake sets a start value: 0.1 for a headlight, 0.5 for a rear light")
    kept: bpy.props.StringProperty(options={"HIDDEN"})  # JSON: textures and vectors of a manifest that go over the entry
    player_tint: bpy.props.BoolProperty(options={"HIDDEN"})  # the preview shows the color of an option (colors.py)
    shader: bpy.props.StringProperty(options={"HIDDEN"})  # the shader node and the method before the preview
    blended: bpy.props.BoolProperty(options={"HIDDEN"})


def draw_values(col, mat, kind):
    """The fields of a Custom material: the inputs of its Principled shader."""
    node = principled(mat)
    if not node:
        for name in ("diffuse_color", "metallic", "roughness"):
            col.prop(mat, name, text="Color" if name == "diffuse_color" else None)
        return
    fields = [("Base Color", "Color"), ("Metallic", "Metallic"), ("Roughness", "Roughness")]
    if kind == "GLOW":
        fields += [("Emission Color", "Glow"), ("Emission Strength", "Glow strength")]
    for name, label in fields:
        socket = node.inputs[name]
        if socket.is_linked:
            found = textures.find(socket)
            split = col.split(factor=0.4)
            split.alignment = "RIGHT"
            split.label(text=label)
            split.label(text=found[1].name if found[0] == "image" else "Nodes" if found[0] == "nodes" else "Value", icon="IMAGE_DATA")
        else:
            col.prop(socket, "default_value", text=label)
    image = normal_image(mat)
    if image:
        split = col.split(factor=0.4)
        split.alignment = "RIGHT"
        split.label(text="Normal")
        split.label(text=image.name, icon="IMAGE_DATA")
        col.prop(image.nfsplus, "normal", text="Direction")


def draw_glass(layout, col, context, p):
    """The fields of a Glass. The blur has a closed part: most glass has none."""
    from . import colors
    player = colors.owner(context, p.id_data, "glass_tint")
    if player:
        colors.draw_owned(col, player, "Tint")
    else:
        col.prop(p, "glass_tint")
    for key in ("glass_opacity", "glass_thickness", "glass_smoothness", "glass_metallic"):
        col.prop(p, key)
    col.prop(p, "glass_reflections")
    col.prop(p, "glass_normal")
    if p.glass_normal:
        col.prop(p.glass_normal.nfsplus, "normal", text="Direction")
    col.prop(p, "glass_distortion")
    header, body = layout.panel("NFSPLUS_glass_blur", default_closed=True)
    header.label(text="Blur")
    if body:
        body.use_property_split, body.use_property_decorate = True, False
        body = body.column()
        for key, *_ in GLASS_VALUES:
            if key.startswith("glass_blur"):
                body.prop(p, key)
    car = proxies.BY_ID.get(context.scene.nfsplus.proxy)
    if car and proxies.missing(car, [GLASS_BASE]):
        layout.label(text="The proxy has an older glass. Not all values work", icon="INFO")


class NFSPLUS_PT_material(bpy.types.Panel):
    bl_label = "Material"
    bl_idname = "NFSPLUS_PT_material"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "NFS+"
    bl_order = 3

    def draw(self, context):
        layout = self.layout
        ob = context.object
        mat = ob.active_material if ob else None
        if not ob or ob.type not in {"MESH", "CURVE", "SURFACE", "FONT"}:
            layout.label(text="Select an object", icon="INFO")
            return
        if len(ob.material_slots) > 1:
            layout.template_list("MATERIAL_UL_matslots", "nfsplus", ob, "material_slots", ob, "active_material_index", rows=2)
        if not mat:
            layout.template_ID(ob, "active_material", new="material.new")
            return
        p = mat.nfsplus
        col = layout.column()
        col.use_property_split = True
        col.use_property_decorate = False
        col.prop(mat, "name", text="Material")
        col.prop(p, "type")
        kind, value = resolve(mat)
        if p.type == "AUTO":
            text = LABELS[kind] + (", " + SIDES[value].lower() if kind == "WINDOW" else ", " + value if value else "")
            col.label(text="The type is " + text, icon="INFO")
        if p.type == "WINDOW":
            col.prop(p, "side")
        elif p.type == "GAME":
            col.prop(p, "game_name")
        elif kind == "SWATCH":
            col.prop(p, "swatch")
            if swatches.BY_ID[p.swatch].heat:
                layout.operator("nfsplus.heat_flip", icon="ARROW_LEFTRIGHT")
        elif p.type == "PAINT":
            col.prop(context.scene.nfsplus, "paint_color")
        elif p.type == "TRIM":
            col.prop(p, "trim")
            col.prop(p, "pattern_size")
        elif p.type == "GLASS":
            draw_glass(layout, col, context, p)
        if kind in {"CUSTOM", "GLOW", "LIGHT"}:
            draw_values(col, mat, kind)
            if kind == "CUSTOM":
                col.prop(p, "brightness")
        if kind == "LIGHT":
            col.label(text="The glow is in the panel Lights", icon="INFO")
        if p.kept:
            row = layout.row()
            row.label(text="From the manifest: " + ", ".join("%d %s" % (len(v), k) for k, v in json.loads(p.kept).items() if v), icon="FILE_TEXT")
            row.operator(NFSPLUS_OT_forget_kept.bl_idname, text="", icon="X")


class NFSPLUS_OT_forget_kept(bpy.types.Operator):
    """Remove the textures and the values that came from the manifest"""

    bl_idname = "nfsplus.forget_kept"
    bl_label = "Remove the values of the manifest"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        context.object.active_material.nfsplus.kept = ""
        return {"FINISHED"}


def keep_brightness():
    """A car from a toolkit before 0.19.0 keeps its look: its materials with no value of their own get the start value of that time."""
    if any(s.nfsplus.new_brightness for s in bpy.data.scenes):
        return
    if any(s.nfsplus.root for s in bpy.data.scenes):
        for mat in bpy.data.materials:
            if not mat.library and not mat.nfsplus.is_property_set("brightness"):
                mat.nfsplus.brightness = SWATCH_BRIGHTNESS
    for s in bpy.data.scenes:
        if not s.library:
            s.nfsplus.new_brightness = True


@persistent
def upgrade(_=None):
    keep_brightness()


CLASSES = (NFSPLUS_PG_material, NFSPLUS_OT_forget_kept, NFSPLUS_PT_material)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.Material.nfsplus = bpy.props.PointerProperty(type=NFSPLUS_PG_material)
    bpy.app.handlers.load_post.append(upgrade)
    bpy.app.timers.register(upgrade, first_interval=0)  # for the open file


def unregister():
    if bpy.app.timers.is_registered(upgrade):
        bpy.app.timers.unregister(upgrade)
    bpy.app.handlers.load_post.remove(upgrade)
    del bpy.types.Material.nfsplus
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
