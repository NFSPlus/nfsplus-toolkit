# How to make a car mod

This guide takes you from a finished model in Blender to a zip that you can upload. You need a model of the car, and you need to know Blender. You do not write any files by hand.

The buttons are in the tab **NFS+** in the sidebar of the 3D view (key N). Point at a button or a field to read what it does.

- [How to make a car mod](#how-to-make-a-car-mod)
  - [Before you start](#before-you-start)
  - [Set up the car](#set-up-the-car)
  - [Materials](#materials)
  - [Your first export](#your-first-export)
  - [Ambient occlusion](#ambient-occlusion)
  - [Lamps](#lamps)
  - [The livery](#the-livery)
  - [Mounts](#mounts)
    - [Lights on the road](#lights-on-the-road)
    - [Exhaust](#exhaust)
    - [Gauge needles](#gauge-needles)
    - [Clock hands](#clock-hands)
    - [Steering wheel](#steering-wheel)
    - [Interior mods](#interior-mods)
  - [Options](#options)
  - [Car data](#car-data)
  - [Part mods](#part-mods)
  - [Preview in the game](#preview-in-the-game)
  - [Export and upload](#export-and-upload)
  - [Problems](#problems)

For a first version, you only need the parts up to [Your first export](#your-first-export). You can do the other parts in any order.

To make a bumper, a spoiler or a full body kit for a car of the game, start with [Part mods](#part-mods).

## Before you start

**The proxy.** A car mod changes the look of a car that is already in the game. We call this car the proxy. Your mod can also change its size, weight, gears and engine. Select a proxy that has at least as many gears as your mod car.

**The place of the model.** Your model must have these properties:

- The size is the real size in meters.
- The front of the car looks to -Y, and up is +Z.
- The ground is at Z 0.
- The left and the right side are at the same distance from X 0.

**What to leave out.** The game adds the wheels, the tires and the driver. Keep the wheels of your model in the file, because the toolkit can measure them. Do not put them into the car.

**What you do not have to do:**

- You can give the objects any names.
- You can keep your modifiers. The export applies them to a copy.
- You do not have to join objects. The export does it.
- You do not have to make lower levels of detail.

## Set up the car

1. Open the panel **Mod**. Fill in the name, the author, the make and the model.
2. Select a picture of the car in **Thumbnail**. The export makes it 512 x 368 pixels.
3. Open the panel **Car**. Type the name of the proxy in **Proxy**.
4. Set **Driver side** to the side of the steering wheel of your car.
5. Select all objects of the car.
6. Press **Add selected to the car**.

The toolkit makes an empty and moves the objects into it. Everything under this empty goes into the mod. Everything else stays out, thus you can keep reference models and old versions in the same file.

The list of proxies first shows only the cars that have all materials for a car mod. **Show all cars** adds the others. The panel then tells you what the selected car does not have.

## Materials

![The panel Default materials](images/materials.png)

The panel **Default materials** has a button for each look. Select your objects and press a button. In Edit Mode, the button applies to the selected faces.

| Your part                                | Use                                                                                            |
| ---------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Painted body panels                      | **Car paint**. The player selects the color and the livery                                     |
| Car windows                              | **Window front**, **Window rear**, **Window left** and **Window right**                        |
| Plastic, rubber, chrome, metal           | A button of these groups. They need no textures                                                |
| Carbon                                   | A button of **Paint trims**                                                                    |
| The glass of a lamp, and all other glass | A button of **Glass**                                                                          |
| A part with your own color or textures   | **New custom**                                                                                 |
| An exhaust tip with heat colors          | One of the heat looks. **Turn the heat tint around** in the panel Material changes the hot end |
| License plate                            | **Add license plate**. It puts a plate at the 3D cursor. Do not change its UV maps             |

**Convert materials** does a first step for a full car. It looks at each material and selects the nearest type. Do this first, then correct single materials. A mesh with no material gets the game material of its name, for example `M_Opaque_PlasticRoughBlack_Max`.

The panel **Material** shows the values of the active material. A **Custom** material takes its values from the Principled BSDF node: color, metallic, roughness, normal map and emission. Each one can be a value, an image or other nodes. If the material glows, the type becomes **Custom with glow**.

- An image on **Alpha** cuts holes, for example for a grille. It cannot make a part half transparent. Use Glass for that.
- Normal maps can be OpenGL or DirectX. The toolkit finds out which one it is. If the bumps look wrong in the game, set **Direction** in the panel Material.
- The 3D view shows a material nearly as the game does, but not exactly.

## Your first export

Export early. A first version with paint, windows and some plastic is enough to find a wrong size or a wrong direction.

1. Save your .blend file.
2. Open the panel **Export** and select a folder.
3. Press **Check**.
4. Correct each line with a red icon. The arrow at the end of a line selects the object.
5. Read the lines with a warning icon. They do not stop the export.
6. Press **Export the mod**.

The zip has everything: the model, the textures, the manifest and a file `report.txt`. The export does not change your scene.

To look at the mod in the game, use [Preview in the game](#preview-in-the-game).

**Mesh reduction** in the panel Export makes the mesh lighter in the game. Click its name to open it, and set **Level**. Your model does not change. The start value 5 looked the same as the full model on the cars that we tested. Use a higher value for a very detailed model, and look at the result in the preview. With 0, the game gets each triangle.

After each export, the panel shows the triangles of the mod with all options. The game makes the lighter mesh, thus the count after the reduction comes from **Preview in the game**. The panel keeps it until you change the number of triangles or a level.

Glossy paint shows a lost detail first. With a high value, click **Add an exception** and select **Car paint**. The paint then keeps its own value, for example 5. **One material** does the same for one of your materials.

If you moved parts away from each other to work on them, turn on **Ignore locations**. The export then puts each object at location 0. The origin of each object must then be the origin of the car.

## Ambient occlusion

![The panel Vertex AO](images/vertex_ao.png)

Ambient occlusion (AO) is the soft shadow in corners, gaps and other places that get little light. Without it, interiors and engine bays look flat in the game. The panel **Vertex AO** bakes it into the vertex colors of your meshes. You need no UV map and no texture for it.

1. Give the parts their materials first.
2. Select the meshes, for example the full interior.
3. Press **Bake AO**.
4. To see the result, use the Solid view and set **Color** to **Attribute** in the menu of the viewport shading.
5. Change **White**, **Midtones**, **Black** and **Blur** until you like the result. The selected meshes change at once, with no new bake.

- If large flat areas are gray, lower **White**. They become white, and the shadows stay in the corners.
- If everything is too dark, use a smaller **Distance** and bake again. The default of 0.3 m is a good start for an interior.
- Only visible objects make shadows. Before the bake, hide the parts that must not make a shadow. Glass makes no shadow if the name of the object contains "glass". You can add other words in **Ignore**.
- The shadow is stored in the vertices. A large face with few vertices cannot show a small shadow.
- Keep the name `VColor1` in **Attribute**, because the export reads this name.
- Bake again after you move or change parts.

## Lamps

![The panel Lights](images/lights.png)

A lamp has two parts: the outer glass with a **Glass** material, and the inside. The panel **Lights** makes the inside glow. You bake the light, as for any other bake in Blender.

1. Select the function at the top, for example **Headlight**.
2. Select the inside of the left and the right lamp: the housings, the reflectors and the bulbs.
3. Press **Add light**. Move the light to its place in one of the lamps.
4. Press **Bake**.
5. Look at the glow in the 3D view. If it is too weak or too strong, move **Strength**.
6. Do the same steps for the other functions, for example the blinker.

The game turns each function on at the correct time. You place each light on one side only, because it also counts for the lamp on the other side. **Both sides** in **Settings** turns this off.

- **LED strips and bulbs** need no bake. Select their faces in Edit Mode and press **Glow evenly**.
- **Color** sets the color of the glow. If the glass in front has a color, use a color near white here.
- **Brightness** is the strength in the game. All functions of one lamp share it.
- **Your own bake** also works. Select your image in **Settings** > **Your image**. White is on, black is off.
- **Automatic UV and size** makes a new UV map when parts of the lamp are on top of each other in the old one.

This glow does not light the road. For that, see [Lights on the road](#lights-on-the-road).

## The livery

![The panel Livery](images/livery.png)

The decals of a player need a second UV map with fixed rules. The toolkit makes this map.

1. Give all painted parts and windows their materials first.
2. Open the panel **Livery** and press **Make UV 2**.
3. Look at the car in the 3D view. Each color is one view of the livery editor: top, side, front or rear.

The squares have a size of 10 cm. Where a square is long and thin, a decal stretches in the same way. Magenta shows two parts that share one place. A decal on one of them then also shows on the other.

If a face has the wrong view, select it in Edit Mode and press **Top**, **Side**, **Front** or **Rear**. **No decals** is for paint that you do not see, for example the inside of a door. Your views stay when you press Make UV 2 again. Press it again after each change of a painted mesh.

If you made this UV map by hand, give it the name `UVChannel2`. The toolkit keeps it, and Check looks for overlaps.

## Mounts

A mount is an empty that shows the game a place. All of them are in the panel **Mounts**. The toolkit puts the empty at the place that it finds. You move it if necessary.

### Lights on the road

1. Select the inside of a headlight and press **Headlights**.
2. Do the same for **Taillights**.
3. Select the license plate or its lamp and press **License plate**.

You only place the left light. The game adds the right one. The game also sets the power and the direction of these three lights.

**Extra light** adds a light that the proxy does not have, for example a fog light or a reverse light. The arrow of its empty shows the direction. Turn the empty to aim the light.

### Exhaust

Select the tailpipes and press **Add backfire points**. Each open end gets an empty, and its arrow is the direction of the flame. If the shape is unusual, select the edge of the opening in Edit Mode and press the button again. Without these points, the flames come out at the exhaust of the proxy.

### Gauge needles

1. Put each needle on its dial in its rest position.
2. Select the needle and press **Add needle**. The empty is the point about which the needle turns.
3. Select what the needle shows, for example the engine speed.
4. Set the values at the ends of the dial.
5. Press the round button next to the last value. Move the mouse until the needle points to this value on the dial, then click.
6. Move the slider **Preview** to see the needle turn.

If the empty is not in the center of the dial, select vertices around the center in Edit Mode and press **Add needle** again. If the scale of the dial is not even, add more values with **Add a mark**.

### Clock hands

The hands of a clock show the time of the PC. Each hand must be an object of its own.

1. Put the hands on the clock. They can show any time.
2. Select one hand and press **Add needle**.
3. Select the hand in the list: hour, minute or second.
4. Press the round button next to **12 o'clock**. Move the mouse until the hand points to 12, then click.
5. Do steps 2 to 4 again for each hand.

If a hand already points to 12, you can skip step 4. Clock hands need NFS+ Unbound from December 28, 2026 or later. An older version does not turn them.

### Steering wheel

The steering wheel of your car turns with the steering when it has a vertex group and a mount.

1. Make the steering wheel an object of its own.
2. Select it. In the panel **Moving parts (WIP)**, press **Steering wheel**. This makes the vertex group.
3. In the section **Steering wheel** of the panel Mounts, press **Fit the steering wheel mount**.

The button finds the correct part of your proxy. If you make the vertex group by hand, its name is `PART_4` on most proxies. Some proxies have another number.

### Interior mods

Players can put seats, head units, gauges and steering wheels from other NFS+ mods into your car. Each kind needs a place.

- **Add seat** and **Add head unit** take the selected stock part. The game hides this part when the player uses a mod there.
- **Gauges** and **Turbo gauge** use the 3D cursor.
- Steering wheels use the mount from [Steering wheel](#steering-wheel).

When you select the empty of a seat, you see an example seat. Move the empty until the example seat is on the floor of your interior. The driver of the game sits there too.

## Options

![The panel Options](images/options.png)

An option is something that the player changes in the garage, for example the front bumper. Each option has choices, for example Stock and Race.

1. Press **Add option** and give the option a name.
2. Select its place in **In the garage**.
3. Add the choices. The first one is the choice of a new car.
4. Select a choice. Then select its objects and press **Add selected** under **Show**.
5. Do step 4 for each other choice.

Click a choice to see it on the car.

An object in Show is hidden with all other choices of this option. You do not have to add it to **Hide**. An object that is in no Show list is always there. If two choices use the same object, open the second choice and click **Add from another choice**.

Each choice can do more:

| List          | Use                                                                                                                           |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| **Hide**      | Hides parts of other options, for example an intercooler pipe that does not fit behind this bumper                            |
| **Move**      | Moves parts, for example an exhaust that must be lower with this bumper. Press **Record**, move the parts, and press **Stop** |
| **Materials** | Gives the parts another material, for example another color of the interior                                                     |
| **Glow**      | Makes a lamp weaker, turns it off, or changes the color of one of its lights                                                  |
| **More**      | Shows a choice only together with choices of the options above                                                                |

The empties of the mounts work in these lists too. A bumper with its own fog light has the empty of the light in its Show list.

### Another interior: colors and textures

The list **Materials** changes how parts look, for example cloth and carbon in one choice, leather and wood in the other.

1. Select the choice.
2. Select an object with the material. Then press **Change a material** under **Materials**.
3. Press the copy button next to the second material. The toolkit makes a copy for this choice.
4. Click the object again, and change the new material in the panel **Material**: its colors, its images and its **Brightness**.

You see the new material in the 3D view while the choice is selected. The other choices do not change.

A row changes all objects with the first material. To change only some of them, select these objects and press **Only on the selected objects**. **Check** then lists the objects that have the same material and do not change.

### Fog lights: off, amber or white

A fog light has two parts: the lamp that glows, and the light on the road. The list **Glow** changes both.

1. Make an option with the choices Off, Amber and White.
2. Select the choice **Off**.
3. Select the lamp and the empty of its extra light, and press **Add selected** under **Glow**.
4. In the row of the lamp, select its function in place of **All functions**. For most fog lights, this is **Running light**.
5. Click **On** in both rows. They now show **Off**.
6. Do steps 3 and 4 for Amber and White, and select the color in both rows.

The other lights of the same lamp do not change. A choice with no row has the color of the panel Lights.

**Color of the player** in the + menu makes a color option. The player then selects the color of a lamp, of a glass or of an extra light.

**Setups** saves all selected choices under a name. A setup is only for you, to look at a combination again. It does not go into the mod.

## Car data

These values start with the values of the proxy. Only the values that you change go into the mod. The arrow next to a value goes back to the proxy.

1. Select the four wheels of your model. In **Chassis**, press **Fit to the selected wheels**. This sets the wheelbase and the track.
2. Press **Center the car**, then **Size from the car**.
3. Fill in the mass and the weight on the front axle.
4. In **Gearbox**, set the drive and the gears.
5. In **Collision**, hide a high wing if the car has one. Then press **Collision of the car**.
6. In **Camera and driver**, press **Fit the camera to the size**.

**New car** has the engine, the paint and the window tint of a car that the player just bought. **Stock setup** has the size of the stock wheels and other start values, for example the ride height.

For a wing or wide fenders of an option, select the parts and press **Piece from the selected**. This part of the collision is then only there with its choice.

## Part mods

![The panel Car parts](images/parts.png)

A part mod replaces parts of a car that is already in the game, for example the front bumper. One file can have a full body kit. The player installs each part alone, thus the export makes one mod for each part.

1. Open the panel **Mod** and select **Car parts** at the top. The panels that only a full car needs go away.
2. Fill in the name of the kit and the author.
3. In the panel **Car parts**, select the car in **Stock car**.
4. Put your parts at their place on the car. The center of the car is at X 0 and Y 0, its front looks to -Y, and the ground is at Z 0.
5. Select all objects of one part. Press **Add selected as** and select the part.
6. Do step 5 for each other part of the kit.
7. Give the parts their [materials](#materials).
8. Press **Check** and then **Export the parts** in the panel Export.

The zip has a folder for each part. Upload this one zip, as in [Export and upload](#export-and-upload). Before that, you can look at the parts on the car: [Preview in the game](#preview-in-the-game).

- **The fenders and the mirrors:** the left and the right side are one part.
- **Hide the stock bumper chassis** removes the mesh of the game behind the bumper. Use it if this mesh shows through your part, or if your part has its own. Some other parts have a similar switch.
- **The materials of the car:** select the type **Game material** in the panel Material. **Name** has a list of all materials of the stock car.
- **The wrap of the player:** if you made your part from a stock part, keep its UV maps `UVChannel2` and `MaskUv`. The wrap needs both.
- **Options** work as for a car, but they have no place in the garage. The player finds them at the part that they change. One option can change more than one part, for example carbon for the full kit.
- **Lamps** work too. Add them as **Headlights** or **Taillights**, then see [Lamps](#lamps).

### Open a finished part mod

You can open an exported part mod in a new file, for example to check the mod of another person.

1. Unzip the mod.
2. Press **Open part mods** in the panel Export.
3. Select the folder of one part, or the folder with all parts of the kit. Then press **Open this folder**.

The parts come with their materials, options and data. The panel Export lists what is wrong, for example a texture that is not in the folder. All mods in the folder must be for the same car.

This does not replace your own `.blend` file. The export joins objects with the same material, and they stay joined.

## Preview in the game

You can see your mod in the game before you upload it. You need Windows and NFS+ Unbound 0.5.1 or newer on the same PC.

1. Start the game with NFS+ Unbound one time. This makes the preview folder.
2. Press **Preview in the game** in the panel **Export**.
3. Get into the car. A part mod needs its stock car. A car mod needs the stock car that you selected as the proxy.

The panel shows what the game does with your mod. A kit takes about a second, and a full car can take 20 seconds. The game can run all the time: press the button again after each change.

- **Part mods** go on your car. You also find them in **Ride > Body parts** and **Ride > Interior** of the NFS+ menu, with their options.
- **Car mods** go on the stock car until you close the game. To see the engine, the paint and the plate of **New car**, buy the mod in **Ride > Vehicle > Shop**. This uses the money of your save.
- **Ride > Mod preview** has a list of your previews. There you can take a mod off your car or load it again. **Remove** also deletes its zip from the preview folder.
- After a restart of the game, press **Load** in this list, or press the button in Blender again.

Only you see the mod. Other players see your car without it.

## Export and upload

1. Press **Check** and correct the errors.
2. Press **Export the mod**.
3. Open your post in #work-in-progress on the [NFS+ Discord server](https://discord.gg/MckWRWc4PD).
4. Type `/upload`. The bot gives you a private link.
5. Open the link and select the zip.
6. Press **Submit version**.

We test the mod in the game. If something must change, the bot writes it in your post. Raise **Version** in the panel Mod before each new upload. Do not change **Id** after the first upload.

Sometimes we change values in the game and send you the new `manifest.json`. Press **Read manifest** in the panel Export and select this file. Your next export then has these changes.

Only upload models that you made or that you have permission to use.

## Problems

| Problem                                   | Solution                                                                                                |
| ----------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| "The part is not at its place on the car" | The part is too far from the center of the scene. Move it to its place, or turn on **Ignore locations** |
| "The car lies along X"                    | Turn the model until its front looks to -Y                                                              |
| "Check the scale"                         | The model is much longer or shorter than the proxy. Scale it to its real size in meters                 |
| A part is not in the mod                  | It is not under the empty of the car. Select it and press **Add selected to the car**                   |
| Blender cannot select a part              | Another choice hides it. Press **Show all** or **Add from another choice** in the panel Options         |
| A decal shows on two parts                | Two parts share a place. Press **Make UV 2** again                                                      |
| A lamp has dark triangles after the bake  | Faces are on top of each other in the UV map. Press **New UV map** in the settings of the panel Lights  |
| "The preview folder does not exist"       | Start the game with NFS+ Unbound 0.5.1 one time                                                         |
| The zip has PNG files                     | The DDS files need Windows. We can also use the PNG files                                               |

The panel **Moving parts (WIP)** is not finished. Use only its button **Steering wheel**. The doors, the windows and the hood of your car stay closed.

If you do not find an answer here, ask in #modding-chat on the Discord server.
