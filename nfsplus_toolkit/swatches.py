# The swatches of the opaque shader of the game. UVChannel1 of a face selects the cell of
# a 16 x 16 palette that all cars share. This table is the only place with the names, the groups and the values: the buttons,
# the preview, the export and the board in the game use it. Do not change an id: the .blend files of the modders have it.

BASE = "M_Opaque_PlasticRoughBlack_Max"  # each proxy has it, and the name of the base does not change the look

# id, name, row, column, color (sRGB), metal, smoothness
_GROUPS = [
    ("plastic", "Plastic and rubber", [
        ("plastic_smooth_black", "Plastic smooth black", 0, 0, "1e1e1e", 0, 0.85),
        ("plastic_rough_black", "Plastic rough black", 0, 1, "1e1e1e", 0, 0.60),
        ("plastic_smooth_silver", "Plastic smooth silver", 0, 2, "c5c5c5", 0.25, 0.85),
        ("plastic_rough_silver", "Plastic rough silver", 0, 3, "c5c5c5", 0.25, 0.60),
        ("rubber_smooth", "Rubber smooth", 0, 4, "1e1e1e", 0, 0.70),
        ("rubber_rough", "Rubber rough", 0, 5, "1e1e1e", 0, 0.40),
        ("matte_black", "Matte black", 0, 6, "232323", 0, 0.14),
        ("matte_gray", "Matte dark gray", 7, 0, "292929", 0, 0.39)]),
    ("metal", "Chrome and metal", [
        ("chrome_smooth", "Chrome smooth", 1, 0, "c5c5c6", 1, 0.98),
        ("chrome_rough", "Chrome rough", 1, 1, "c5c5c6", 1, 0.67),
        ("chrome_black", "Chrome black", 2, 2, "393939", 1, 0.98),
        ("mirror", "Mirror", 6, 2, "ffffff", 0.89, 0.97),
        ("aluminum_smooth", "Aluminum smooth", 1, 2, "f7f7f7", 1, 0.80),
        ("aluminum_rough", "Aluminum rough", 1, 3, "f7f7f7", 1, 0.50),
        ("aluminum_gray", "Aluminum gray rough", 2, 0, "7e8281", 1, 0.35),
        ("aluminum_dark", "Aluminum dark rough", 2, 1, "232423", 1, 0.35),
        ("nickel_smooth", "Nickel smooth", 1, 4, "d3cbbd", 1, 0.85),
        ("nickel_rough", "Nickel rough", 1, 5, "d3cbbd", 1, 0.60),
        ("gold_chrome", "Gold chrome", 1, 8, "fce297", 1, 0.98),
        ("gold_smooth", "Gold smooth", 1, 6, "fce297", 1, 0.85),
        ("gold_rough", "Gold rough", 1, 7, "fce297", 1, 0.60),
        ("metal_old_black", "Old black metal", 9, 1, "000000", 0.44, 0.44),
        ("metal_satin_black", "Satin black metal", 7, 1, "232323", 0.44, 0.44),
        ("heat_matte", "Heat tint matte", 12, 13, "a39ca7", 1, 0.77),
        ("heat_gloss", "Heat tint gloss", 14, 13, "a39ca7", 1, 0.93)]),
    ("paint", "Paint, one color", [
        ("paint_black", "Paint black", 3, 0, "1e1e1e", 0, 0.94),
        ("paint_satin_black", "Paint satin black", 3, 1, "1e1e1e", 0, 0.81),
        ("paint_gray", "Paint metallic gray", 3, 2, "393839", 0.22, 0.94),
        ("paint_satin_gray", "Paint satin gray", 3, 3, "393839", 0.22, 0.81),
        ("paint_satin_silver", "Satin silver", 7, 2, "c0c0c0", 0, 0.70),
        ("metallic_red", "Metallic red", 5, 0, "a53939", 0.52, 0.97),
        ("metallic_orange", "Metallic orange", 5, 1, "c57633", 0.52, 0.97),
        ("metallic_yellow", "Metallic yellow", 5, 2, "cbbd57", 0.52, 0.97),
        ("metallic_blue", "Metallic blue", 5, 3, "4251a1", 0.52, 0.97),
        ("metallic_black", "Metallic black", 5, 4, "202020", 0.52, 0.97),
        ("metallic_gray", "Metallic gray", 6, 0, "525554", 0.52, 0.97),
        ("metallic_green_gray", "Metallic green gray", 6, 5, "4f5552", 0.52, 0.97),
        ("satin_green_gray", "Satin green gray", 6, 4, "4f5552", 0.52, 0.44)]),
    ("anodized", "Anodized", [
        ("anodized_red", "Anodized red", 2, 3, "a53939", 1, 0.80),
        ("anodized_orange", "Anodized orange", 2, 4, "c57633", 1, 0.80),
        ("anodized_yellow", "Anodized yellow", 2, 5, "cbbd57", 1, 0.80),
        ("anodized_blue", "Anodized blue", 2, 6, "4251a1", 1, 0.80),
        ("anodized_purple", "Anodized purple", 2, 7, "73539c", 1, 0.80),
        ("anodized_green", "Anodized green", 2, 8, "70b14d", 1, 0.80)]),
]

# The text of a button, where the full name is too long. The tooltip has the full name.
SHORT = {"plastic_smooth_black": "Smooth black", "plastic_rough_black": "Rough black", "plastic_smooth_silver": "Smooth silver",
         "plastic_rough_silver": "Rough silver", "aluminum_smooth": "Alum. smooth", "aluminum_rough": "Alum. rough",
         "aluminum_gray": "Alum. gray", "aluminum_dark": "Alum. dark", "metal_old_black": "Old black", "metal_satin_black": "Satin black",
         "paint_satin_black": "Satin black", "paint_gray": "Paint gray", "paint_satin_gray": "Satin gray", "metallic_orange": "Metal. orange",
         "metallic_red": "Metal. red", "metallic_yellow": "Metal. yellow", "metallic_blue": "Metal. blue", "metallic_black": "Metal. black",
         "metallic_gray": "Metal. gray", "metallic_green_gray": "Green gray", "satin_green_gray": "Satin green", "anodized_red": "Red",
         "anodized_orange": "Orange", "trim_plastic_smooth": "Smooth black", "trim_plastic_rough": "Rough black", "trim_brushed_aluminum": "Brushed alum.",
         "trim_satin_aluminum": "Satin alum.", "trim_powder_coat": "Powder coat", "anodized_yellow": "Yellow", "anodized_blue": "Blue", "anodized_purple": "Purple", "anodized_green": "Green"}


class Swatch:
    def __init__(self, id, name, row, column, color, metal, smooth):
        self.id, self.name, self.row, self.column, self.metal, self.smooth = id, name, row, column, float(metal), float(smooth)
        self.srgb = tuple(int(color[i:i + 2], 16) / 255 for i in (0, 2, 4))
        self.short = SHORT.get(id, name)
        self.heat, self.pattern = id.startswith("heat_"), ""
        self.uv = ((column + 0.5) / 16, 1 - (row + 0.5) / 16)  # the center of the cell

    @property
    def linear(self):
        return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in self.srgb)

    def heat_uv(self, t):
        """(u, v) in the gradient of a heat tint. t: 0 is the cold end (nickel), 1 the hot end (blue)."""
        edge = 0.004
        return 13 / 16 + edge + t * (3 / 16 - 2 * edge), 1 - (self.row + 1) / 16


GROUPS = [(key, name, [Swatch(*s) for s in rows]) for key, name, rows in _GROUPS]
ALL = [s for _, _, rows in GROUPS for s in rows]
BY_ID = {s.id: s for s in ALL}


# ---- the trims ----------------------------------------------------------------------------------------------------------------
# The paint shader has a second palette: red of VColor1 x 255 selects the
# trim. These are the 14 trims that the stock cars use. The other places of the palette are empty in the game.
TRIM_SCALE = 14.2  # UVChannel1 of paint and trims: units for each meter, the median of the stock cars

# id, name, index, color (sRGB), metal, smoothness, pattern of the preview
_TRIMS = [
    ("trim_chrome", "Chrome", 16, "c5c6c7", 1, 0.98, ""),
    ("trim_satin_aluminum", "Satin aluminum", 33, "f6f7f8", 1, 0.62, ""),
    ("trim_brushed_aluminum", "Brushed aluminum", 64, "f6f7f8", 1, 0.55, ""),
    ("trim_metallic_silver", "Metallic silver", 49, "454545", 0.8, 0.85, ""),
    ("trim_metallic_black", "Metallic black", 48, "1e1e1e", 0.6, 0.90, ""),
    ("trim_powder_coat", "Black powder coat", 34, "1e1e1e", 0.3, 0.45, ""),
    ("trim_piano_black", "Piano black", 0, "1e1e1e", 0, 0.98, ""),
    ("trim_red", "Red", 50, "7d0000", 0.5, 0.95, ""),
    ("trim_plastic_smooth", "Plastic smooth black", 1, "1e1e1e", 0, 0.75, ""),
    ("trim_plastic_rough", "Plastic rough black", 192, "1e1e1e", 0, 0.45, ""),
    ("trim_carbon_a", "Carbon A", 80, "1e1e1e", 0, 0.98, "weave"),
    ("trim_carbon_a_satin", "Carbon A satin", 81, "1e1e1e", 0, 0.65, "weave"),
    ("trim_carbon_b", "Carbon B", 112, "1e1e1e", 0, 0.98, "large"),
    ("trim_carbon_forged", "Carbon forged", 144, "1e1e1e", 0, 0.98, "forged"),
]


class Trim(Swatch):
    def __init__(self, id, name, index, color, metal, smooth, pattern):
        super().__init__(id, name, index // 16, index % 16, color, metal, smooth)
        self.index, self.pattern = index, pattern


TRIMS = [Trim(*t) for t in _TRIMS]
TRIM_BY_ID = {t.id: t for t in TRIMS}


# ---- the glass ----------------------------------------------------------------------------------------------------------------
# The start values of the light glass. Clear comes from the JZX100. Smoked and
# Black are team values (2026-12-26). Blue, Yellow and Purple are the tints of the light sets of the game, Red and Orange the most common colors of the stock taillights.

class Glass:
    heat, pattern, metal, smooth = False, "", 0.0, 1.0  # for the ball of the button

    def __init__(self, id, name, tint, opacity=1.0, thickness=0.6, metallic=0.0):
        self.id, self.name, self.short, self.linear, self.opacity, self.thickness = id, "Glass " + name.lower(), name, tint, opacity, thickness
        self.metallic = metallic


GLASS = [
    Glass("glass_clear", "Clear", (1.0, 1.0, 1.0), 0.0, 0.2, 1.0),
    Glass("glass_smoked", "Smoked", (0.25, 0.30, 0.33), 0.0),
    Glass("glass_black", "Black", (0.10, 0.10, 0.10), 0.0),
    Glass("glass_red", "Red", (0.730, 0.016, 0.004)),
    Glass("glass_orange", "Orange", (0.922, 0.217, 0.001)),
    Glass("glass_yellow", "Yellow", (1.0, 0.918, 0.0)),
    Glass("glass_blue", "Blue", (0.274, 0.674, 1.0)),
    Glass("glass_purple", "Purple", (0.300, 0.288, 0.507)),
]
GLASS_BY_ID = {g.id: g for g in GLASS}

# The heat tint for the preview: 12 colors from the cold end to the hot end.
HEAT = ["c0bab2", "c0bab2", "c0bab2", "c0bab2", "c0bab2", "b6b7b2", "b7b3a3", "b09d67", "a46886", "855db0", "6170b1", "4a80b3"]


def nearest(srgb, metal, smooth):
    """(swatch, distance) of the flat swatch that looks most like the values. Below about 0.1 the two look the same."""
    def distance(s):
        color = sum(w * (a - b) ** 2 for w, a, b in zip((0.9, 1.4, 0.7), s.srgb, srgb))
        # The smoothness is easier to see on a smooth surface.
        return (color * 4 + (s.metal - metal) ** 2 * 0.5 + (s.smooth ** 2 - smooth ** 2) ** 2) ** 0.5
    return min(((s, distance(s)) for s in ALL if not s.heat), key=lambda x: x[1])
