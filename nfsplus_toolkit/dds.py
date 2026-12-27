# The DDS files of the game: BC7 with all mips. nfsplus_dds.dll does the work. It is the
# converter of the mod editor (dll/dds_pack.cpp, dll/nfsplus_dds.cpp), so the files have the same bytes as the files
# of its Convert button. The DLL is for Windows (x64). On another system, the export writes PNG files.
import ctypes
import os

import bpy
import numpy as np
from bpy_extras.io_utils import ImportHelper

PATH = os.path.join(os.path.dirname(__file__), "nfsplus_dds.dll")
BC7_UNORM, BC7_SRGB = 98, 99  # DXGI_FORMAT
HEADER = 148  # bytes before the pixels
IMAGES = (".png", ".tga", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff")


class Library:
    """The converter. It is open only for one job: Windows cannot replace a DLL that is in use, for example when Blender updates
    the extension."""

    def __enter__(self):
        self.dll = ctypes.CDLL(PATH)
        self.dll.nfsplus_dds_write.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p, ctypes.c_char_p, ctypes.c_int]
        self.dll.nfsplus_dds_convert.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        return self

    def __exit__(self, *_):
        import _ctypes
        handle, self.dll = self.dll._handle, None
        _ctypes.FreeLibrary(handle)

    def write(self, path, rgba, srgb):
        """A DDS file from an array h x w x 4 of bytes, the rows from the top."""
        rgba, error = np.ascontiguousarray(rgba, np.uint8), ctypes.create_string_buffer(256)
        h, w = rgba.shape[:2]
        if not self.dll.nfsplus_dds_write(rgba.ctypes.data, w, h, int(srgb), path, error, len(error)):
            raise OSError("%s: %s" % (os.path.basename(path), error.value.decode("utf-8", "replace")))

    def write_levels(self, path, levels):
        """A BC7 file from its mips: arrays h x w x 4 of bytes, the rows from the top. R, G and B have the sRGB curve, and the alpha is data.
        The converter makes no mips here: its color mips remove the color where the alpha is 0, and a light has the brake light there."""
        out = b""
        for k, level in enumerate(levels):
            self.write(path, level, False)
            with open(path, "rb") as fh:
                data = fh.read()
            if int.from_bytes(data[128:132], "little") != BC7_UNORM:
                raise OSError("%s is not a BC7 data texture" % os.path.basename(path))
            if not k:
                out = data[:128] + BC7_SRGB.to_bytes(4, "little") + data[132:HEADER]
            h, w = level.shape[:2]
            out += data[HEADER:HEADER + 16 * ((w + 3) // 4) * ((h + 3) // 4)]
        with open(path, "wb") as fh:
            fh.write(out)

    def convert(self, image, path, color=-1):
        """A DDS file from an image file. color: 1, 0 (data) or -1 (the end of the name tells it). True: it is a color texture."""
        error = ctypes.create_string_buffer(256)
        kind = self.dll.nfsplus_dds_convert(image, path, color, error, len(error))
        if not kind:
            raise OSError(error.value.decode("utf-8", "replace"))
        return kind == 2


def available():
    """This system can write DDS files."""
    if not hasattr(ctypes, "WinDLL"):
        return False
    try:
        with Library():
            return True
    except OSError:
        return False


class NFSPLUS_OT_images_to_dds(ImportHelper, bpy.types.Operator):
    """Convert image files to DDS files (BC7 with all mips). Each new file goes next to its image and replaces an old DDS file with
    the same name"""

    bl_idname = "nfsplus.images_to_dds"
    bl_label = "Convert images to DDS"
    bl_options = {"REGISTER"}

    filter_glob: bpy.props.StringProperty(default=";".join("*" + e for e in IMAGES), options={"HIDDEN"})
    files: bpy.props.CollectionProperty(type=bpy.types.OperatorFileListElement, options={"HIDDEN", "SKIP_SAVE"})
    directory: bpy.props.StringProperty(subtype="DIR_PATH", options={"HIDDEN", "SKIP_SAVE"})
    kind: bpy.props.EnumProperty(
        name="Type", items=[
            ("AUTO", "From the name", "Data for the names that end with _M, _N, _NO, _NA, _ND, _EA, _AO, _R, mask, normal, rough or metal. Color for all others"),
            ("COLOR", "Color", "A color texture (sRGB), for example _D and _E"),
            ("DATA", "Data", "A texture with values (linear), for example _M, _NO and _EA")])

    def execute(self, context):
        names = [f.name for f in self.files if f.name] or [os.path.basename(self.filepath)]
        paths = [os.path.join(self.directory or os.path.dirname(self.filepath), n) for n in names]
        paths = [p for p in paths if p.lower().endswith(IMAGES) and os.path.isfile(p)]
        if not paths:
            self.report({"WARNING"}, "Select one or more images")
            return {"CANCELLED"}
        done, errors, window = [], [], context.window
        if window:
            window.cursor_set("WAIT")
        try:
            with Library() as library:
                for path in paths:
                    try:
                        color = library.convert(path, os.path.splitext(path)[0] + ".dds", {"AUTO": -1, "COLOR": 1, "DATA": 0}[self.kind])
                        done.append("%s (%s)" % (os.path.splitext(os.path.basename(path))[0] + ".dds", "color" if color else "data"))
                    except OSError as e:
                        errors.append(str(e))
        except OSError:
            self.report({"ERROR"}, "This system cannot write DDS files. The converter needs Windows (x64)")
            return {"CANCELLED"}
        finally:
            if window:
                window.cursor_set("DEFAULT")
        for line in done + errors:
            print("NFS+: " + line)
        if errors:
            self.report({"ERROR"}, "%d of %d images: %s" % (len(errors), len(paths), errors[0]))
        if done:
            self.report({"INFO"}, "Wrote %s%s" % (", ".join(done[:3]), " and %d more" % (len(done) - 3) if len(done) > 3 else ""))
        return {"FINISHED"} if done else {"CANCELLED"}


def register():
    bpy.utils.register_class(NFSPLUS_OT_images_to_dds)


def unregister():
    bpy.utils.unregister_class(NFSPLUS_OT_images_to_dds)
