# NFS+ Toolkit

NFS+ Toolkit is a free Blender add-on that makes car mods and part mods for NFS+ Unbound, an addon for Need for Speed Unbound on PC. You assign materials, options, lights and mounts with buttons. It also bakes ambient occlusion and the glow of the lamps. One click then exports a zip with the FBX, the textures and the manifest.

## Install

Blender installs the toolkit from our address and then looks for new versions once a day.

1. If you installed the toolkit from a zip before, uninstall it first in Edit > Preferences > Add-ons.
2. In Blender, open Edit > Preferences > Get Extensions.
3. If Blender asks for online access, allow it.
4. Open Repositories in the top right corner, press + and select Add Remote Repository.
5. Paste this address as the URL:

   ```
   https://nfsplus.github.io/nfsplus-toolkit/index.json
   ```

6. Turn on Check for Updates on Startup and press Create.
7. Search for NFS+ Toolkit and press Install.
8. Open the tab NFS+ in the sidebar of the 3D view (key N).

When a new version is out, Blender shows it in the status bar at the bottom. Press it, then press Update next to NFS+ Toolkit. Your .blend files keep all settings.

### Without updates

You can also download the zip from [Releases](https://github.com/NFSPlus/nfsplus-toolkit/releases/latest) and use Install from Disk in the menu of Get Extensions. Do not extract the zip. Blender does not look for new versions of this copy.

The toolkit needs Blender 4.2 or later. The DDS textures and the livery check need Windows.

## Use

[How to make a car mod](docs/guide.md) shows all steps, from the model to the zip. It also has a part about body kits and single car parts.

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
