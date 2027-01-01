# NFS+ Toolkit: a Blender extension that makes car mods and part mods for NFS+ Unbound.
#
# The build: blender --command extension build --source-dir nfsplus_toolkit --output-dir build
from . import car, cardata, collision, colors, dds, exhaust, export, glow, guides, interior, kits, lights, livery, looks, manifest, materials, mounts, needles, opener, options, palette, parts, preview, reduction, road, textures, vertex_ao

MODULES = (textures, dds, materials, car, kits, palette, lights, livery, road, options, colors, glow, looks, exhaust, needles, interior, cardata, guides, collision, parts, preview, reduction, export, manifest, opener, mounts, vertex_ao)


def register():
    for m in MODULES:
        m.register()


def unregister():
    for m in reversed(MODULES):
        m.unregister()
