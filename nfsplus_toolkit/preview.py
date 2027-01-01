# The preview in the game: the button writes the zip of the mod into the folder Documents\NFS+\Preview. NFS+ Unbound looks at
# this folder, loads a new zip, and writes the result into status.json there.
import ctypes
import json
import os
import sys
import uuid

import bpy

from . import reduction

GAME = "needforspeedunbound.exe"
BUSY = {"", "waiting", "loading"}  # the states before the result
SEEN = {}  # the last preview of this Blender: "zip" (the path), "lines" [(icon, text)], "scene" (its name) and "exported" (its mesh)


def folder():
    """Documents\\NFS+\\Preview. The addon makes the folder at the start of the game. Empty: this system has no known folders."""
    if sys.platform != "win32":
        return ""
    known, path = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("{FDD39AD0-238F-46AF-ADB4-6C85480369C7}").bytes_le), ctypes.c_wchar_p()
    failed = ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(known), 0, None, ctypes.byref(path))
    out = "" if failed or not path.value else os.path.join(path.value, "NFS+", "Preview")
    ctypes.windll.ole32.CoTaskMemFree(path)
    return out


def problem():
    """Why a preview is not possible, or an empty text."""
    place = folder()
    if not place:
        return "The preview needs Windows"
    if not os.path.isdir(place):
        return "The preview folder does not exist. Start the game with the newest NFS+ Unbound one time"
    return ""


def runs(process):
    """The game with this process id runs."""
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x1000, False, int(process)) if str(process).isdigit() else None  # only its name
    if not handle:
        return False
    name, size = ctypes.create_unicode_buffer(1024), ctypes.c_ulong(1024)
    ok = kernel.QueryFullProcessImageNameW(ctypes.c_void_p(handle), 0, name, ctypes.byref(size))
    kernel.CloseHandle(ctypes.c_void_p(handle))
    return bool(ok) and os.path.basename(name.value).lower() == GAME


def result(zip_path, running=runs):
    """(state, [(icon, text)], triangles) of a zip in the preview folder. The state is empty when the game did not see the file yet.
    triangles: (in the export, in the game after the mesh reduction) with the parts of all options, or None."""
    try:
        info = os.stat(zip_path)
    except OSError:
        return "gone", [("INFO", "The file is not in the preview folder now")], None
    try:
        with open(os.path.join(os.path.dirname(zip_path), "status.json"), encoding="utf-8") as f:
            status = json.load(f)
        entry = status["zips"].get(os.path.basename(zip_path), {})
        on = status["running"] and running(status["process"])
    except (OSError, ValueError, KeyError, AttributeError, TypeError):  # the addon writes the file now, or it is not there
        entry, on = {}, False
    if not on:
        return "", [("INFO", "The game does not run. The mod loads at its next start")], None
    written = str(info.st_mtime_ns // 100 + 116444736000000000)  # as Windows counts: 100 ns since 1601
    if entry.get("size") != str(info.st_size) or entry.get("time") != written:
        return "", [("SORTTIME", "The game looks for the file")], None
    state = str(entry.get("state", ""))
    icon = {"ready": "CHECKMARK", "error": "CANCEL", "off": "INFO"}.get(state, "SORTTIME")
    lines = [(icon, "In the game: " + str(entry.get("text", "")))]
    before, after = (int(x) if str(x).isdigit() else 0 for x in (entry.get("source"), entry.get("triangles")))
    return state, lines + [("ERROR", str(w)) for w in entry.get("warnings", [])], (before, after) if before and after else None


# ---- the triangles ---------------------------------------------------------------------------------------------------------
# The toolkit counts the triangles of each export. Only the addon makes the lighter mesh, thus only a preview tells its count. The file keeps
# the count of the last preview, for the next export with the same mesh and the same levels.

def exported(p, zip_name, triangles):
    """After each export: its mesh."""
    p.exported = json.dumps({"zip": zip_name, "triangles": triangles, "levels": reduction.report(p) if reduction.active(p) else ""})


def measured(scene_name, export, counts):
    """The counts of a preview go into the file, when the last export of the scene has this mesh."""
    scene = bpy.data.scenes.get(scene_name)
    text = json.dumps({"exported": export, "counts": counts})
    if scene and scene.nfsplus.exported == export and scene.nfsplus.measured != text:
        scene.nfsplus.measured = text


def mesh_line(p):
    """The triangles of the last export, for the panel (one or two lines)."""
    if not p.exported:
        return ""
    export, last = json.loads(p.exported), json.loads(p.measured or "{}")
    if not export["levels"]:
        return "{:,} triangles".format(export["triangles"])
    if last.get("exported") != p.exported:
        return "{:,} triangles\nPreview to see the mesh reduction".format(export["triangles"])
    before, after = last["counts"]
    return "{:,} → {:,} triangles (−{:.0f} %)".format(before, after, 100 - 100 * after / before)


def look():
    """The timer: reads the result again, and draws the panel after a change."""
    if not SEEN:
        return None
    state, lines, counts = result(SEEN["zip"])
    if counts:
        measured(SEEN["scene"], SEEN["exported"], counts)
    if lines != SEEN["lines"]:
        SEEN["lines"] = lines
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    return 0.5 if state in BUSY else 3.0  # the text also follows the car of the player


def watch(zip_path, scene):
    SEEN.update(zip=zip_path, scene=scene.name, exported=scene.nfsplus.exported, lines=[("SORTTIME", "The game looks for the file")])
    if not bpy.app.timers.is_registered(look):
        bpy.app.timers.register(look, first_interval=0.5)


def lines_of(zip_name):
    """The lines of the panel for the mod of this scene."""
    return SEEN["lines"] if SEEN and os.path.basename(SEEN["zip"]) == zip_name else []


def register():
    pass


def unregister():
    if bpy.app.timers.is_registered(look):
        bpy.app.timers.unregister(look)
    SEEN.clear()
