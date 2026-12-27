# NFS+ Toolkit

NFS+ Toolkit is a free Blender add-on that makes car mods for NFS+ Unbound, an addon for Need for Speed Unbound on PC. You assign materials, options, lights and mounts with buttons. One click then exports a zip with the FBX, the textures and the manifest.

## Install

1. Download the zip of the latest version from [Releases](https://github.com/NFSPlus/nfsplus-toolkit/releases/latest). Do not extract it.
2. In Blender, open Edit > Preferences > Get Extensions.
3. Open the menu in the top right corner and select Install from Disk.
4. Select the zip.
5. Open the tab NFS+ in the sidebar of the 3D view (key N).

The toolkit needs Blender 4.2 or later. The DDS textures and the livery check need Windows.

## Use

[How to make a car mod](docs/guide.md) shows all steps, from the model to the zip.

## Build from source

The add-on is Python. Only the texture converter, the livery check and the unwrap are in a DLL. To build it, you need Visual Studio 2022 and CMake.

```
cmake -S dll -B build -A x64
cmake --build build --config Release
blender --command extension build --source-dir nfsplus_toolkit --output-dir build
```

## License

NFS+ Toolkit has the [GNU General Public License, version 3 or later](LICENSE). The licenses of the libraries in the DLL are in [THIRD_PARTY.md](THIRD_PARTY.md).

The mods that you make with the toolkit are yours. The license of the toolkit does not apply to them.

This is a fan project. It has no connection to Electronic Arts or Criterion.
