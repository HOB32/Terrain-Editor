# H1Z1 Dev Hub

Skin Studio update: per-material layers, blend modes, pen/brush masks, split 3D/UV editing, and experimental custom weapons on existing rigs. See [SKIN-STUDIO.md](SKIN-STUDIO.md) for the workflow and current limits.



Run **Start-DevHub.bat**, then open http://127.0.0.1:8765/.

One Python process serves Skin Maker, Skin Transfer, three Asset Studios (AS1 for the installed client,

AS2 for a console-era `.pack` depot, AS3 for Just Survive) and the Asset Workbench, which reads both

containers.

Python 3.10+ is required; the tools need no third-party Python packages.

### Setting up on another PC

1. Let OneDrive sync this folder, and install H1Z1 through Steam (any drive or library).
2. Double-click **Start-DevHub.bat**. If Python is missing it installs it with winget first.

That's all. H1Z1 (and Just Survive / the KotK depot, if installed) are found through Steam, so no paths need editing.
Projects, caches and builds go to `%USERPROFILE%\h1z1-devhub-data` on each PC, outside OneDrive. To keep them
somewhere else on that PC, run `Start-DevHub.bat --data-root D:\h1z1-devhub-data` once; the choice is saved
per PC in `%LOCALAPPDATA%\h1z1-devhub\data-root.txt`, so it never affects your other computers.
To check what was detected: `python steam_paths.py`.



## Native textures and animation export corrections (September 19)

In **Skin library**, select a named skin and use **Download editable PNG** for its
full-resolution assembled colour map, or **Extract textures + layers (ZIP)** for
that PNG, the original DDS mip chains, individual layers, UV guides and appearance
metadata. Skin Maker also has **Extract native textures** beside **Apply my texture**.
Edit the PNG on its original UV layout, then apply it to the same model.

Coloured decals retain their RGB channels. Secondary-UV decals use the authored
UV set. An exact-name DDS absent from the selected build may be supplemented from
the installed current client; the source archive and checksum are reported.
Original files present in the selected build always win. Preview compositing remains
an approximation of supported colour layers; lighting and shader effects are not
flattened losslessly. Multi-material exports contain a separate colour PNG per mesh.

The animation export now uses one texture mask for every selected part, including
parts beyond A/B/C. Solid part paint bakes into private colour textures, preserving
the original mesh and rig bytes. It does not create emissive region effects. The
exported manifest records all selected parts, output maps and coverage. Private actor
and model IDs must be used when importing the updated runtime bindings.

The preview uses the model UVs used by stock effects. The former object-space
flow toggle has been removed. Unsupported squash, opacity-axis and pulse controls
use their stock template values; the old editor exposed these without previewing
their changes. Explicit zero brightness stays zero when selecting parts. Opening a
skin preserves its full part list. Browser lighting/bloom is still approximate.

Existing packs must be **rebuilt and reimported** for these corrections to reach the
game. Save the edited skin before Build pack. Updating this tool does not modify or
install game archives. Retest the new pack in game; export validation is not a runtime
visual verification.

## Unified Asset Library and native imports (September 19)



The hub now opens **Asset Library**. Select **Just Survive**, **Current Z1BR**, or

**King of the Kill depot**, then search a model or choose **Named skin variants**.

Source folders can be changed in the page; validated paths persist in

`projects/asset-sources.json`. Existing Studio, Skin Transfer and Workbench tools

remain available from the navigation.



1. Select the original model or named skin and review its source preview.

2. The importer checks all available views/body fits, LODs, palettes and texture references.

   Missing rendering dependencies disable import and are named in the report.

3. **Open original in Skin Maker** starts a draft in **Keep original model + finish** mode.

   Choose a current-client item, or keep it as a model-only project. Switch Workflow

   to Custom finish when you want to paint it. The original mode does not generate

   an animated effect or paint mask.

4. **Build pack** saves pending edits, clones current-client item/icon rows when an item

   is selected, adds private actor entries to `Models.txt`, and emits stable model IDs

   and native appearance parameters in `server_items.json` / `build-manifest.json`.

5. **Export native .pack2 package** in the library produces an independent asset ZIP

   with `native-import.pack2`, the provenance report and `runtime-bindings.json`.

   This independent package contains assets and bindings, not merged client tables.



All imported asset filenames are namespaced. Same-name files in Z1BR never replace

Just Survive bytes. ADR references, DMAT string tables, embedded texture hashes and

DME material-block lengths are rewritten together. Geometry, skin weights, skeleton

buffers and DDS mip chains remain byte-identical to the source. Rebuilt DME files

are parsed using the target client's layouts and standalone pack2 exports are read

back and compared before the download is offered.



Named legacy skins are admitted from the local appearance dataset only when the

source item name ID, factory, class, weapon parameter and exact source model filename

agree. Their native shader parameters and referenced textures travel with the import;

source numeric IDs are provenance, not destination IDs. For example, Mercenary AR-15

can be restored onto the Just Survive M16 geometry. The Patriotic AR-15 mapping in

this JS installation lacks `Stripes_03_DT.dds`; the report blocks it instead of silently

substituting another texture. Icons alone do not supply missing appearance data.



**Runtime boundary:** asset and table builds do not grant or equip the new item.

The local server must use the generated model IDs, register the supplied appearance

groups and handle inventory/equip. External animation networks and physics references

are reported but not converted or proved compatible. No import is marked in-game

validated by these checks. Cosmetic preview shading is approximate.



Other fixes: legacy drafts load textures from the correct build; multi-material models

resolve textures by their actual material hashes; all 14 native weapon prototypes are

selectable; effect textures resolve against the current client; source extraction keeps

legacy table IDs separate from destination item IDs; builds preserve model bindings

across repeated saves; and replaced equal-size texture uploads no longer show a stale

cached image. Existing projects and original game archives are preserved.



## Working on a skin



1. Open **Asset Studio**. Search the full catalogue, Hidden gems or Cosmetic variants.

2. Select the exact item and body fit. **Extract skin source ZIP** produces an editing package.

3. **Use in Skin Maker** carries the verified actor/item association into a new unsaved draft.

   For recovered actors without a verified item association, extract the source and explicitly choose

   a compatible base item and actor in Skin Maker. The hub does not invent a registration.

4. Edit and save your skin. **Extract skin source** also works from the editor and includes the current

   unsaved material settings, uploaded texture pixels, region colours and icon settings.

5. **Build pack** validates and snapshots each skin's source before building. Read `build/skins/server_items.json`

   and `build/skins/build-manifest.json` for source package paths and the remaining runtime steps.



The source ZIP includes byte-identical ADR, every referenced DME/DMA LOD, both verified weapon views,

linked appearance fits, original DDS maps with all mip levels, icons, material bindings, exact appearance

parameters, source effect XML, relevant client table/conversion/category rows, names and a SHA-256 manifest.

Dependency traversal follows embedded material references in every LOD. Missing references are explicit;

missing required mesh/texture files stop a skin build. Unresolved animation/collision references are retained

in the report for inspection.



`preview/model.glb` and `preview/model.obj` are convenience previews. Their textures may use smaller mips,

their normals are reconstructed, and their exported geometry has no skeleton/weights/animations. Use

`originals/` for authoritative textures and intact native rig data. Cosmetic preview shading is approximate.

Studio's **Export for Blender** and experimental static-prop builder remain available separately.



## Three Asset Studios: AS1, AS2 and AS3



One Asset Studio per game build, all running the same catalogue, 3D preview, texture decoding and source

export over a different container:



| | build | container | folder |

| --- | --- | --- | --- |

| **AS1** | installed client | `.pack2` | the Steam `H1Z1/Resources/Assets` the hub was started with |

| **AS2** | King of the Kill console depot | `.pack` | `--ps3-assets` |

| **AS3** | Just Survive | `.pack` + one `.pack2` | `--js-assets` |



```powershell

python pack2editor.py "E:\...\H1Z1\Resources\Assets" ^

  --ps3-assets "E:\...\content\app_433850\depot_433851\Resources\Assets" ^

  --js-assets  "E:\...\common\Just Survive\Resources\Assets"

```



Both defaults point at where Steam usually puts them; a studio whose folder is missing says so and leaves the

rest of the hub alone. Everything Asset Studio needs is present in both older builds - `materials_3.xml`,

`Models.txt` and DMOD version 4 meshes - so nothing is stubbed. AS2 opens 3,208 catalogue rows over 55,837

assets in 256 archives; AS3 opens 4,049 rows over 44,576 assets in 257. A folder can mix containers, and which

one a file is gets decided by its header rather than its extension.



Each studio shows the build it is reading in its header (`AS3 · Just Survive · .pack`) and names the archive

every file came from (`Weapon_AK47_LOD0.dme · Assets_172.pack`), because these builds share a lot of source art

and would otherwise look identical on screen.



**The builds reuse model ids for different actors.** `Models.txt` numbers restart per build, so id 23 is

`Weapon_M16A4_OnGround.adr` in the console depot and `Weapons_AR15_OnGround.adr` in the installed client. Every

studio talks only to its own endpoints, and the hub derives that endpoint from the frame the request came from

rather than branching on a studio name - each time that line was written as a branch, a newly added studio

quietly sent its ids to AS1, which answers `Choose a catalogue entry` because the id means nothing to it.



The older builds do not ship a complete appearance mapping in their archives. AS2 and AS3 use only local
appearance records that pass the source identity checks described above. Unsupported mappings and missing
skin textures are reported; current-client IDs are never assumed to identify the same older item.


### Finding a texture



Each studio's library has a **FIND A TEXTURE** box. Every one of these builds names its own entries, so a DDS

is found by name without opening an archive: matches list with a thumbnail, the archive they came from and

their size, and clicking one opens a full-size preview you can save as PNG. It searches that studio's build

only, which is the point - the same name can exist in all three with different contents.



## Using an older build's model in Skin Maker



Skin Maker patches the installed client, so the item row being skinned always comes from there. The **model**

can come from AS2 or AS3, and its own files travel with it: **Use in Skin Maker** starts a draft, and building

copies that actor's ADR, every LOD mesh, its palettes and its textures into `zz_custom_skins_x64_0.pack2`.



Every imported actor and dependency receives a private filename. The import report compares same-name client
files byte for byte, but even identical files remain attached to their own source model. The JS M16 import
includes 26 assets across first-person, third-person and ground views. Its two normal maps differ from the
current client's same-name files and are preserved. Each converted mesh is checked against the current
client's `materials_3.xml`; unsupported material layouts stop the import.


The library asks you to choose the current-client item, or leave the import as a model package. Weapon
prototypes come from `SkinItemSlotItem.txt` and verified item/appearance links, rather than guesses from icons.


Two things had to be fixed before any of this could actually be built:



- **A build can open a depot itself.** The studios are created on demand, and Skin Maker's list of them was

  filled only when somebody opened that tab in the browser. Building a depot-sourced draft in a fresh session

  failed with a message telling you to start the hub with `--ps3-assets` - which was already on the command

  line. The build now opens the build it needs.

- **The source snapshot follows the model.** Every skin was snapshotted out of the installed client, so a draft

  on an AS2 or AS3 model stopped at `Asset is absent: Weapon_M16A4_OnGround.adr` - an actor only the depot has.

  The snapshot now reads the model's own build, and falls back to the client for what that build has no reason

  to carry: the `Skin_*` effect names the client's own `No_Flow.dds`, `Material_Gradient_01.dds` and

  `white_mask.dds`, which are present at runtime. Those are listed as `borrowedFromClient` in the manifest -

  a different thing from missing, and reported as such.



### Parts on a model that has none



A skin paints three regions, and which pixel belongs to which region comes from a paint mask. Models arrive

without a usable one in two different ways, and the second is easy to miss:



- **The older builds have no masks to speak of.** The console depot has **no paint mask at all** across its

  55,837 assets, and Just Survive has one across 44,576.

- **The installed client mostly declares a blank one.** It ships 25 real `_PM.dds` files, but most weapons point

  the paint-mask alias at the flat `white.dds` instead. That is not a mask: every channel reads 1.0 everywhere,

  so all three regions cover the whole gun and there is nothing to paint separately. Measured on the installed

  build - `PumpShotgun01_3P` covers 1.0 / 1.0 / 1.0, against `AR15_3P` at 0.414 / 0.442 / 0.106 and

  `RiotShotgun_3P` at 0.236 / 0.492 / 0.254.



So a declared `white.dds`, `black.dds` or `grey.dds` counts as having no mask, wherever the model came from.

Two ways out, in order of preference:



- **Borrow an exact mask.** If an older mesh is byte-identical to an installed model that has a hand-authored

  mask, that mask lands on the right parts and nothing is inferred. A flat placeholder is never borrowed -

  borrowing it just reproduces the single-surface problem.

- **Derive one from the model's own pieces.** Triangles welded by 3D *position* recover the parts the weapon is

  actually built from, and a piece is never split across regions. Those pieces are then grouped around the

  largest ones - on the M16A4 the receiver at 19%, the handguard-and-barrel at 18%, the stock at 10% - with

  every smaller piece joining whichever it sits nearest, so the magazine and carry handle go with the receiver

  they are bolted to.



  UV charts were tried first and are not good enough alone. An artist cuts seams where the unwrap needs them,

  not where the parts divide, so banding charts along the gun runs a **flat plane through the components**: half

  a magazine in one region, half a receiver in another. That is exactly what it looked like in the viewer.

  Charts remain the fallback for a model that welds into a single closed shell, which has no pieces to group;

  there they are welded by UV position, because these meshes reuse each vertex index about 1.46 times against a

  welded mesh's ~6 and index connectivity shatters one chart into thousands of fragments.



Where the band closes matters as much as the order. Cutting each time the running area crosses a third looks

right until one chart is most of the model: the machete is three charts with the first holding 76% of the UV

area, and that rule jumps straight from part A to part C, leaving **part B empty** - selectable, paintable,

and invisible. Each band now closes at whichever chart leaves it nearest its fair share of what is left, and

never closes empty. On the arsenal that changes nothing where there are hundreds of charts (the AK-47 splits

0.32 / 0.34 / 0.34 either way) and everything where there are few: the bow went from 0.60 / 0.26 / 0.14 to

0.22 / 0.39 / 0.39, and the machete from an empty part to 0.76 / 0.01 / 0.23 - lopsided, because three charts

is all it has, but every part is real.



The mask is generated for the live preview, so the parts are paintable in Skin Maker straight away, and on build

it is written into the overlay with the actor pointed at it through the paint-mask texture alias. The pump

shotgun goes from three regions at 100% to 27% / 23% / 26%; a model with a real mask is left exactly as it is.



Overriding an installed actor is a heavier change than copying a texture, so it is worth saying why it is safe.

A paint mask alters nothing on its own - nothing samples it unless a material effect does - and every point of

the model lands inside some UV chart, so an effect that selects all three channels still covers the whole model

exactly as before. A derived mask is recorded as derived in `build/skins/server_items.json`, along with the

actor it overrode, its island count and the share of UV area each region holds. Repaint any region in Skin Maker

if the split is not where you want it.



## Aiming the pattern



An animated finish is a pattern scrolling across the model, and until now the only way to aim it was to type

four numbers into `uvScroll` under Advanced. That never worked reliably, and the reason is worth stating

because it is not a bug in any one skin:



- **They are not an xyz direction.** `uvScroll` is *two* 2D vectors, one per pattern layer, in the model's own

  UV space - so `0.1 0 0 0` runs muzzle-ward on one gun and stock-ward on another. Measured on the installed

  build, +U runs along the barrel at +0.27 m per UV unit on the AR-15 and **-0.14 on the Magnum flintlock**:

  same numbers, opposite directions.

- **Scroll is in tile units.** The shader samples `pattern(R*(uv*tiling) + scroll*t + offset)`, adding the

  scroll *after* the tiling divide. Resize the pattern and the speed changes with it; make the tiling

  non-square and the direction skews too.

- **Rotation does not carry.** `textureRoll` turns the layout but not the scroll, so a rotated pattern crawls

  across its own stripes - 33 degrees out on the AR-15 at a 45-degree roll.



**Pattern motion** in Skin Maker replaces those four boxes with a direction on the model. The UV frame is

measured off the mesh - the area-weighted matrix taking a UV rate to metres along the model's two longest

axes - and the dial is solved through it, with the tiling and roll folded in. The frame sets the *direction

only*; the magnitude stays in the units the game's own effects use. That split is deliberate: solving for a

speed in centimetres per second means dividing by the measured metres-per-UV, and on a model whose charts

disagree that average collapses toward zero and the answer explodes - the AK-47 asks for a `uvScroll` of

**-16.3** to travel 15 cm/s, where no effect the game ships exceeds 1.0. Aiming a unit vector and keeping the

length cannot blow up, and every value the tool writes stays inside the range the shipped effects occupy

(all 100 of them fall between 0.03 and 1.0).



### What the measurement cannot fix



The panel also reports how much the charts **agree**, and the number is humbling: 0.54 on the AR-15, 0.28 on

the Magnum, 0.21 on the pump shotgun, **0.11 on the AK-47**. A low score means the charts are rotated against

each other, so no single `uvScroll` can flow evenly over the whole model - the finish will crawl one way on

some parts and another way elsewhere, and the best any tool can do is aim the average and say so. Every skin

the game ships has the same limit, because all 100 of them scroll in UV space.



Below 0.35 the panel offers **flow as one**, which sets `meshSize` and projects the pattern in object space

instead. The direction is then exact by construction. It is offered with a caveat rather than as the default,

because **no shipped effect sets `meshSize`** - all 100 leave it at zero - so while the preview models it, it

has not been confirmed against the running client.



### Parts: one per part of the model



Three was never a property of the models, only of how many colour channels one mask has. A part here is a

piece of the model the painter would name, and finding those took three passes, each because the previous one

demonstrably failed on a real gun:



- **Welded by 3D position.** Recovers pieces that are physically separate - the magazine, the barrel, the

  screws. The AK-47 Classic gives 61, the M16A4 206. But UV charts alone had banded a flat plane straight

  through the receiver, so this is what replaced that.

- **And contiguous in UV.** A solid piece often holds several charts, cut where the artist unwrapped

  separately. Requiring both takes the AK-47 Classic from 61 to 214.

- **And cut where the model fuses two things anyway.** Neither of the above separates the AK's **stock**: it

  is welded to the receiver *and* inside the same chart, 49 cm of an 87 cm gun, and the cross-section just

  tapers from 10 cm to 4 cm with no neck to find. A part longer than a fifth of the model is therefore cut

  across its longest axis, at the plane with least material crossing it, repeatedly. The stock comes out as

  its own part spanning -0.268 to -0.087 - exactly where it meets the receiver.



Final counts: AK-47 Classic **226**, AK-47 574, M16A4 553, pump shotgun 43. **Parts** in Skin Maker runs from

3 to *every part*, and a model is never cut into more than it has.



Three things had to change to carry that many:



- **The part number is stored, not a level**, in two channels of an **uncompressed** index map with no mip

  chain. DXT5 keeps colour as 5-bit red endpoints interpolated across a 4x4 block - 32 values for what may be

  500 parts, inventing a different part at every boundary. Two channels also lift the ceiling off 255.

- **The colour comes from a 256x256 palette texture**, not a uniform array. 500 parts would be 500 `vec4`s of

  fragment uniform storage and 500 loop iterations per pixel; the palette is one fetch however many there are.

- **Which parts the finish plays on comes from that palette too.** `maskSelector` can only name the three

  channels of a paint mask, so past three parts it could not say "this one" - which is why ticking **anim** on

  the stock did nothing at all. The palette's alpha carries both flags, so a part can be painted, animated,

  both or neither.



Practical note: most parts are small. The part list shows each one's coverage, and clicking the model is the

quicker way to reach a specific one.



**The pack cannot carry that many.** Each part past the third needs a mask image and a material effect of its

own, and the client has never been asked to stack more than three. The build ships up to eight and says, once,

how many painted parts it left out - bake the colour map to ship more than that.



### Restarting the hub actually restarts it



The page is read from disk on every request. **The Python is not** - it is whatever the process imported when

it started. Edit the tool, reload the browser, and you get a new page talking to an old server, which fails in

ways that look like the feature is broken rather than like the hub needs restarting. It was worse than that:

the launcher checked whether a hub was already listening and, if so, just opened the browser at it, so running

`Start-DevHub.bat` again *kept* the old server. "Restart it" did nothing.



Four things close that off. `/api/health` reports the hash of the Python sources the process loaded against

the hash of what is on disk, and a `stale` flag. `Start-DevHub.bat` passes `--restart`, which stops a hub

already on that port first - falling back to asking the OS who holds the port when that hub predates the pid

file, since otherwise the very upgrade that introduces the file is the one restart cannot perform. Without

`--restart` the launcher refuses to attach to a mismatched instance and prints how to stop it. And the page

shows a red banner when it is talking to one.



The client no longer depends on the server being current, either: the part-index texture it reads is something

an older server does not send, and treating its absence as "no parts" silently removed **all** paint from the

model - including every weapon with a hand-authored mask, on any server. Where there is no index map the

shader falls back to the three channels of the paint mask, which is exactly what a `_PM.dds` encodes.



### The project file keeps its last few copies



`projects/skins_project.json` is the only record of every skin - parameters, part colours, uploaded texture

pixels and baked colour maps, none of which exist anywhere else - and it used to be replaced in place with

nothing kept. Anything that wrote a short list back as the whole project took the missing skins with it and

left nothing to go back to. Each save now copies the previous file to `projects/project-history/` first.

A backup that cannot be written is skipped rather than failing the save.

Retention is a budget, not a count. Twelve copies of a project that embedded its texture pixels was not a

fixed cost: at 650 MB a copy it reached 6.3 GB and left the drive too full to write the next save - the one

thing the history exists to protect. Copies are kept until they reach 3 GB in total, and never fewer than

three, so the number falls as the project grows. Twelve remains a ceiling.



### Where the hub keeps what it makes



The code folder and the data folder used to be the same place, so extraction snapshots, builds and the

project file all landed on the system drive beside the source - 14 GB of it. `data-root.txt` beside the code,

or `H1Z1_DEVHUB_DATA`, names somewhere else; `--data-root PATH` writes that file and is remembered. Pages are

still read from the code folder, so editing the tool takes effect without moving anything. A data folder that

cannot be reached does not take the hub down: it says so and falls back to the code folder, where the missing

data is at least visible.



### Texture pixels live beside the project, not inside it



An uploaded texture is pixels, and pixels do not belong in a document that is read, rewritten and copied

whole on every save. Embedded as base64 they made `skins_project.json` 1.2 GB, of which 97% was pixels: half

a minute to open a skin, a reply too large for a browser to hold in one string, and another 650 MB copy into

the history every time anything was saved.

Each payload is now a file of its own in `projects/textures/`, named by the SHA-256 of its own bytes, and the

project keeps the name, the size and that hash. It covers more than uploads: a painted skin carries a layer

document per material - a base image and every layer, mask and source, each a data URL - and an imported

model carries its OBJ text. Those were 158 MB of the project on their own.

Identical bytes are one file however many skins use them, which matters here because skins get copied and

edited: of 157 payloads, 51 were already in the store. The result on this installation was **1,137.8 MB to

1.8 MB**, a 0.49 GB store beside it, and a skin list that arrives in 3.2 MB instead of 160. Every skin was

checked back against the original file field by field before the original was moved aside.

Pixels are never deleted, even when no skin refers to them any more: a history copy is only worth keeping if

the pixels it names are still there.

Two ways of reading follow from this. `load_project()` gives the project as stored, which is what a list, a

rename or a delete needs; `load_project(pixels=True)` puts the artwork back, which is what a build or an

export needs. The list a browser gets carries references and a thumbnail, and the editor fetches one skin

whole when it opens it. Saving a skin back in the form it was listed would have wiped the artwork it stands

for, so a reference that names nothing on disk is refused outright rather than written.



## The terrain opens: an LZHAM decoder

The world's terrain was unreadable, and not for want of finding it. H1Z1 keeps Z1, Z2, LoginZone and

PracticeZone in 46 archives the hub had never indexed, holding 21,756 `.cnk` and `.ctg_pc` chunks - heights,

texture layers, the shape of the ground - and every one of them is an LZHAM stream. LZHAM is not in the

standard library, there is no binding for it on this machine, and there is no C compiler here to build one.

`lzham/` is a pure-Python port of the decompressor: symbol codec, prefix coding, the adaptive models and the

LZ state machine, about 2,400 lines from lzham_alpha's 3,400 lines of C++.

Two things had to be right before a line of it was worth writing, and both were read off source rather than

guessed. **It is the alpha bitstream, not 1.x**: cnkdec, the tool that already decodes these exact files,

bundles `lzham.h` with `LZHAM_DLL_VERSION 0x1008` and the five-field alpha `lzham_decompress_params` with no

`m_table_update_rate`. And **the window is 1 MiB**: cnkdec calls `inflateInit2(&stream, 20)`, which lzham maps

straight to `m_dict_size_log2 = 20`. That last value is the one thing the file does not carry - though it

turns out the stream agrees anyway, since the alpha compressor writes `dict_size_log2 - 15` into the CMF

byte's CINFO nibble, and every H1Z1 chunk starts `0x5E 0xD1` - CINFO 5, so 20.

**A decode proves itself.** A zlib-style LZHAM stream ends with an adler32 of its own contents, so a returned

payload has already agreed with two numbers the game wrote and nothing here computed: that checksum, and the

uncompressed size in the chunk header. 150 chunks sampled across Z1, Z2, LoginZone and PracticeZone decode

clean - every magic from CNK0 to CNK5 and CTG0 to CTG3, 186 MB of output, zero failures - and flipping a

single bit of a payload is rejected, which is what makes the agreement worth anything. That control is a test,

not an anecdote.

Throughput is about 0.6 MB/s, which is what pure Python costs. Z1's terrain expands to roughly 5.9 GiB, so a

full extraction is a couple of hours as a one-time cached job rather than something to do per request. The

layout *inside* a chunk is not parsed yet; `decode_chunk` hands back verified bytes and says so. A first look

says CTG payloads open with `DDS `, so the terrain's textures are sitting in there.

What this does not give: **writing** terrain back needs a compressor, which is a different and harder job than

a decoder. Editing the ground the game ships is still closed.

### Reading the ground itself

`terrain.py` parses a decompressed CNK0 into its tiles, height samples, mesh, batches and per-tile eco layers.

The walk must land exactly on the end of the buffer, the way the zone parser does; 44 of 44 chunks sampled

across Z1, Z2, LoginZone and PracticeZone do. CNK1-CNK5 are the levels of detail the game draws in the

distance, they do not share this layout, and they are refused rather than mis-read.

Two corrections came out of following H1emu's schema. A tile record ends after its image data - the

`layer_textures` array in that schema is not present here, and reading one swallows the next tile's x - and a

single float closes the chunk, 1.0 in every chunk seen. The field that schema calls `unknown_int1` is the

zone's `verts_per_tile`, 65.

**Nothing in a chunk says which way round its axes go**, and every plausible reading produces a surface that

looks like terrain, so this needed an outside witness. Z1 places 6,973 boulders, and a boulder sits on the

ground - a measurement made by the level designers and stored in a different file in a different format. The

obvious reading of the tile coordinates correlates with them at **+0.35**; taking `tile.y` as the world X axis

and `tile.x` as Z correlates at **+0.99** across 831 boulders, with every boulder landing inside the chunk that

should hold it instead of a third of them. Within a tile the samples run column-major, `local_x*65 + local_z`,

which is both what the chunk's own mesh vertices say and the reading that makes the surface smoothest. Heights

are `int16 / 32`, from the zone's `tile_height` of 0.03125. All of that is a test, including the control that

the wrong axis order scores worse.

A chunk is 16 tiles of 65x65 samples - 260 a side, but NOT one continuous image: each tile is its own block,

so tile boundaries appear twice and reading the samples as a picture interleaves ground hundreds of metres

apart. `height_at(chunk, x, z)` and `surface_mesh(chunk, step)` handle it; `height_grid` is for inspection only

and says so.

## Ripping assets out of the packs



**Rip folder…** in the Asset Workbench is the bulk half of the toolbar: instead of unpacking one open archive,

it sweeps every pack in a folder for everything matching a filter and writes it out with a manifest.



It reads both container generations, and which one a file is gets decided by parsing it, not by its name:



- **`.pack2`** — the current client. Little-endian, 64-bit name hashes, names recovered from each pack's own

  `{NAMELIST}`. All 78,406 entries of the installed build are named that way and reading all 68 indexes takes

  under two seconds, so the pack list, the type breakdown and the match count are live.

- **`.pack`, `.pack0`, `.pack1`…** — the older PS3-era container, read through `pack1tool.py`. A big-endian

  chunk chain, names stored as literal text, payloads uncompressed. These open in the workbench list beside a

  `.pack2` and rip the same way; names carrying folders keep their structure on disk.



Filter by name, by regular expression, by kind, by extension and by pack; **Count matches** shows what a rip

would take and what it weighs before anything is written. Arrange the output by source pack, by file type, or

all in one folder. Alongside the original bytes it can write **DDS as PNG**, **DME as OBJ and GLB** and **GFX

as SWF** — derived previews, not originals: a PNG uses an installed mip, and OBJ/GLB carry geometry and UVs

with no skeleton, weights or animation.



`rip-manifest.json` lands beside the output with every asset's source pack, container generation, size,

SHA-256 and the files it produced, plus anything that could not be read. A second rip into the same folder

leaves existing files alone unless you tick overwrite.



The packs are only ever read. The output folder is refused if it is, contains, or sits inside the folder being

ripped, if it already holds pack archives of either generation, or if it is inside the Dev Hub itself. Asset

names keep any folders they carry, but `..`, characters Windows refuses and reserved device names are cleaned

per path component, so nothing can be written outside the folder you chose. One unreadable archive is reported

and skipped rather than costing you the rest of the folder.



### The first-generation reader, and what is still unverified



`pack1tool.py` implements the `.pack` layout from its published description, and that description is now

confirmed against real archives: 256 King of the Kill depot archives and 256 more from Just Survive parse with

nothing unreadable, 55,837 and 44,576 entries respectively, indexed in about five seconds each. Every stored

CRC-32 matched its payload across the entries checked byte for byte, which also confirms what that last record

field is. Names are plain text and unique across a depot.



Reading is therefore trusted. **Writing is not**, so a `.pack` opens read-only in the workbench: `add`,

`replace`, `delete`, `rename`, `revert`, recompress and `Save` each refuse with a reason. `write_archive`

exists for the tests, but nothing this tool repacks has ever been handed back to the game to load, and the

reader still validates every offset, length and name length rather than trusting them - a file that does not

parse is refused rather than read as something else.



Two other things are honest to flag. Assets copied out of an older build into the overlay have not been loaded

by the running client here; the compatibility argument is that depot meshes parse against the current client's

`materials_3.xml` using only material definitions it already knows, which is evidence, not a play test. And a

derived paint mask is derived - it puts region boundaries where the model's UV charts fall, not where the

original artist would have.



## A gun has two animations, not one

A weapon carries exactly one material effect - the protocol has a single `uint32 effectId` per item, and

`AcctItemConversions.txt` in the packs binds 56 skins to effects with not one carrying two. But that single

effect is a **Multiscroll**, and the name is literal: it draws two independent animated layers.

| | Animation 1 | Animation 2 |
|---|---|---|
| pattern | `patternTexture` | `patternTexture2` |
| motion | `uvScroll` .xy | `uvScroll` **.zw** |
| tiling | `uvTiling` .xy | `uvTiling` **.zw** |
| colour | `tint1` | `tint2` |
| brightness | `brightness1` | `brightness2` |

The editor listed those as one flat column of parameters, so the second animation was invisible - its motion

hiding in the last two numbers of a vector nobody would think to split. The finish panel now groups them as

**Animation 1**, **Animation 2** and **Shared**, each headed with whether it is moving or still, and the

shared row says which half of `uvScroll` and `uvTiling` belongs to which.

The shipped skins are the best documentation. The **Nautilus Riot Shotgun** (effect 1102,

`Skin_Nemesis_RiotShotgun_Caustics`) draws `Material_Caustics_01.dds` **twice** - tiled 2x2 and 3x3, scrolling

`-0.28, 0.16` against `0.00, -0.18`, tinted blue and teal - which is what makes it look like moving water. The

**Unicorn AR-15**'s purple sparkles are its Animation 2 (`Material_Sparkles_01.dds`, the only effect in the

game that uses that texture). *Borrow from...* beside Animation 2 copies that layer from any shipped finish,

labelled with the texture it brings, moving ones first, leaving Animation 1 alone.

### Why a second animation looked impossible

Two separate faults, neither of them the obvious one. `maskSelector` was a red herring: the Imperial claims

all three channels, but its own mask covers 6.8% of the gun and its pump-shotgun twin ships the same design on

one channel.

**A finish brings its own mask, and that mask was multiplied into whatever parts you picked.** On the Imperial

Riot Shotgun, animating part A gave 0.0255 coverage instead of 0.2310 - a ninth of the part, a fortieth of the

gun - which reads as nothing happening. *Ignore the mask this finish brings* turns the multiply off, and the

build says so when it costs more than half of the selection.

**A part the weapon's mask does not have was a silent no-op.** `Weapons_RiotShotgun_3P.adr` ships a paint mask

with three regions, so ticking a fourth part produced `animationCoverage 0.0` and still shipped a lit effect

over no texels at all. It now names the part and the real region count instead.

`white_square.dds` joins `white.dds` and `White_Mask.dds` as a mask recognised as blank - all three are 255

everywhere, and the Nautilus's finish uses the third spelling.

## Moving a skin onto another model



### Starting a skin from one the game already ships



Skin Maker's **Look** section opens with a **Start from** row:



- **Use an in-game skin...** lists all 3,149 shipped cosmetics with their own inventory icons and a

  search box. Pick one, press **Preview on this model** to see the colour map it would give the model you

  are editing, and **Use it** to take it. Nothing is created until you press that.

- **Import a texture (.dds or .png)...** opens the file picker. A `.dds` is what every texture in this game

  actually is, so a file you already have is usually one; the browser cannot decode DDS through an `<img>`,

  which is why the picker used to accept only `image/*` and would have failed on one anyway. It now uses the

  same decoder the packs go through. Anything over 1024 is reduced to it, and a 1024 map costs about six

  seconds to encode at build.



Both of these existed before and neither could be found: the upload was inside a collapsed "Advanced"

section, and the shipped cosmetics were only reachable from the Skin Transfer screen, which is a different

tab. **Move this onto another model...** in the Skin Maker bar goes the other way, opening Skin Transfer with

the draft you are editing already chosen as the source.



Two faults turned up while wiring that:



- **A transferred skin was never visible on the model.** The viewer looked its textures up by comparing the

  texture's name against the *cache* key, which carries a `client:` source prefix, so it never matched; the

  server has no route for those generated names either, so it fell through to the model's shipped colour map

  without saying anything. An M16A4 wearing a transferred skin rendered its own green camo. After the fix,

  green goes from the whole model to 0% and red to 23%.

- **Creating the draft needed the studio token.** `/api/transfer/draft` is a mutation; the convenience POST

  helper does not send one, so the button would have failed with "Open Asset Studio before creating its

  projects".



### Finding the shipped skins



Every cosmetic the game ships is already in the catalogue - **3,149** of them - and Skin Transfer lists them

under **Cosmetic variant (native shader)** with a search box, against every installed actor as a target. So

"Patriotic AR-15" onto `Weapons_M16A4_3P.adr` is two searches and a button. They are only there when the hub

can read the appearance dataset; without it the catalogue has base and recovered actors but no cosmetics.



### What that transfer got wrong, and why



It ran, and produced noise. Three separate faults, each found by reading the shader group the skin actually

uses rather than by guessing:



- **The decal was drawn in the wrong UV layout.** `DecalMainUV` false means the decal is laid out in the

  model's **second texcoord set** - a separate unwrap the artist made for exactly this - and the mesh reader

  matched `texcoord` usage index 0 only, silently discarding it. Every weapon checked carries one: the

  AR-15's spans u -11.2 to +2.6, a long wrapping strip. The pump shotgun's is identical to its texture UVs, so

  it has none. A decal that asks for that set is now drawn through the **target's own** decal unwrap, which

  needs no surface match at all - the target is unwrapped for decals itself. The previous route pushed it

  through a correspondence reporting 38,086 seam fallbacks for 13,145 vertices.

- **The decal's own pixels were stamped as colour.** `Stripes_03_DT.dds` is a greyscale mask - eight bands of

  grey - and its colour comes from its own three-stop ramp, where `DecalTintHighlight` is (0.276, 0, 0): the

  red of the flag. Stamping the mask turned the whole model grey and lost every colour the skin had. The ramp

  is now read at the mask's brightness, like the base tints. Measured on the baked map: red went from **0% to

  33%** of the model.

- **Only one of the two base tint ramps was ever used.** Which ramp a part takes comes from the paint mask,

  and the code keyed on a detail-select channel that never drops below 97 on any installed weapon, so it always

  chose A. The Patriotic AR-15's navy is ramp A and its red is ramp B, so the whole skin came out navy. The

  region now picks the ramp - and because a model with no shipped mask gets a derived one, that works on models

  the game never gave a mask to.



### Where a skin's layers really come from

A shipped cosmetic is a shader group of overrides on a material with **89 inputs**, and three things about
it are not visible from the group alone:

- **The star field is the tiling layer, not the decal.** The Patriotic AR-15's stripes are its decal
  (`Stripes_03_DT.dds`) and its stars are its tiling tint (`DiagonalStars_01_TT.dds`). The game lays the tiling
  layer over the model through the second UVs or tri-planar in model space. The transfer used to hand the
  compositor the raw tile, which repeated it in plain texture-UV space, so a transferred skin kept its stripes
  and lost its stars. It is now placed on the **target** mesh with the same projection the native path uses -
  no surface match needed, because it is what the game itself would do with that group on that model.
- **Which tint ramp owns a texel is in the normal map.** Red says ramp A or B, blue masks the tiling layer;
  the normal itself lives in green and alpha. These are authored per weapon - the AR-15 is 49% A / 44% B, the
  Magnum 83% A - and the M16A4, pump shotgun and AK-47 Classic all have them.
- **A decal placement belongs to the model it was authored on.** The Patriotic's decal sits at u 1.08-1.53 of
  the AR-15's decal unwrap. The M16A4 unwraps its handguard at 0.27 UV per metre where the AR-15 uses 1.41 -
  five times smaller, and somewhere else - so the same placement lands on nothing, and the game itself would
  show no decal there. Matching the two surfaces point by point does not rescue it: a railed handguard and a
  round ribbed one do not correspond, and the skin reached the M16 with **no stripes at all**. What carries is
  where the decal lies *on the gun*. On the source the decal coordinate is fitted as a plane over position along
  the gun and up it, as a fraction of the model, from the faces the decal actually covers; the target is
  painted by evaluating that plane at its own positions. A rifle is a side-on object, so a handguard-sized
  decal lands on the handguard, continuous and at the skin's own size and angle. When the target's unwrap
  *does* pass under the placement - the skin's own model, or a sibling - it is still placed natively.

Measured on the baked map, Patriotic AR-15 onto the M16A4: red 49% / blue 7% / no stars before, red 38% /
blue 36% with the star field after - against 46% / 42% on the AR-15 itself, which the transfer now reproduces
exactly when the target is the skin's own model.

Across the 1,467 shader groups shipped skins use: base tints 100%, a real decal 54%, a real tiling layer 45% -
all reproduced. **Not reproduced: pattern tint, which 164 groups (11%) switch on**, 110 of them with a real
pattern map; the compositor says so rather than guessing the blend. Wear and grunge are effectively unused.

**Not yet right:** the decal's placement convention. `DecalTintScale`, `DecalTintRotation` and

`DecalTintTranslation` are applied as scale-rotate-translate about the decal UVs, and six candidate readings

were tested against the M16A4's decal UVs - the best covers 59% of its vertices, so the stripes land in

coherent bands but not provably where the game puts them. A decal that covers almost nothing falls back to the

older projection rather than shipping an empty layer.







**Skin Transfer** takes a finish that was authored for one model and puts it on another: an in-game

animated finish, a native cosmetic variant, or one of your own drafts, onto a weapon, a wearable, a

vehicle or any other installed actor.



Two things change when a skin crosses models, and the tool measures both from the meshes rather than

guessing:



- **Texel density.** `uvPerMetre` is the number of UV units one metre of surface spans, taken from the

  summed world and UV triangle areas. The riot shotgun packs 1.55, the ATV 0.29. Every tiling term for a

  *repeating* texture is multiplied by that ratio, so a pattern keeps its size in metres instead of

  arriving 5.3x too large.

- **UV layout.** A layer painted for one model - `Material_Mask_RiotShotgun_Imperial.dds` - means nothing

  in another model's charts. Those layers are re-projected: the target's surface is matched to the

  source's proportionally, each target vertex gets the source UV of the nearest source surface point, and

  the layer is resampled into the target's own UV layout at the size the target's own textures use.



A skin is two records, not one. The **animated finish** is a `Skin_*` material effect; the **part colours**

are a native shader group bound to the cosmetic item. Moving only the finish is what makes a transferred gun

arrive one flat colour, so the finish is matched back to its own cosmetic - same actor, plus a word of the

finish name that is not just the model's name - and its two tint ramps are read at each paint region's own

measured brightness to give the target its part colours. Which ramp drives which region is not recorded in

anything the hub can read, so that pairing is a stated default, changed with one click in Skin Maker's paint

row. **Bake colour map** instead composes every layer - tints, tiling, decal - into one target-space texture;

it is slower, approximate, and replaces the flat part colours rather than adding to them.



The animation's **direction** is retargeted too, and this is not cosmetic: on the riot shotgun +V runs down

the barrel, on the pump shotgun +U does. Copying `uvScroll` by its two numbers therefore runs the animation

along one gun and across the next. The UV axes are measured against each model's own longest axes, the source

scroll is converted into a movement along the model, and the target scroll is solved to reproduce it; only

the heading changes, the speed is left alone. **Flow direction** overrides it by hand when the measurement and

the eye disagree. **Shape axes** is a different control - it lines the two shapes up for the artwork

projection and has no effect on the animation.



Which layers move is decided by evidence, not a switch: a layer whose filename carries an identifying word

from the actor it was authored on is re-projected; a shared texture like `Material_Alien_01` or

`FlowMap_02` is kept and only rescaled. Flow maps are never re-projected - they store a direction per

texel, and resampling would move the vectors without rotating them. **Layers** in the options panel forces

either behaviour.



A re-projected layer has its own placement (`uvTiling`, `uvOffset`, `textureRoll`, `maskScaleOffset`)

baked into the generated texture and the parameter set to neutral. Applying it again would transform

artwork that is already in place. `uvScroll` is carried unchanged: the material adds it after tiling, so

it is already in pattern periods per second and model independent. Switch **Scroll reading** to raw UV if

you want the flow speed held in metres per second instead.



Every analysis prints what it measured, what it changed and why, and what it could not carry, before

anything is written. **Open in Skin Maker** turns the result into an ordinary draft - same preview, same

paint regions, same Build - with the generated maps as its custom textures. **Download transfer package**

writes the maps as PNG plus `transfer.json` with both models' measurements and every rescaled parameter.



A target that owns no client item - most vehicles, recovered wearables - produces an **asset-only** draft.

It builds its textures and its material effect definition and invents no item row, image set or icon;

binding that effect to the actor remains a server step, recorded in `build/skins/server_items.json`.



For a native cosmetic variant the output is a re-projected pattern mask and decal plus a **baked colour

map** in the target's UV space: the target keeps its own wear, panel lines and ambient shading and takes

the skin's colour treatment. Native appearances are server-side shader parameter groups rather than pack

rows, so they come out as a package to apply to the appearance dataset, not a Skin Maker draft.



Limits worth knowing: the surface match uses stored bind poses, which is exact for props and vehicles and

approximate for posed characters; a target with fewer texels per metre than the source will show fine

pattern work more softly, and the report says by how much; a cosmetic's second tint ramp is applied where the

tool says it is, not where the game does, because no readable table records that; and a transfer is never

validated in game by the tool.



## Vehicle skins in the Skin library

Cars, the ATV and the parachute have skins too, and the library showed none of them. They are not missing
from the game files - they are a different kind of record. A weapon or clothing skin has a row in
`ITEM_APPEARANCE_DEFINITIONS` tying an item to a model and a shader group, and that table is all the
catalogue read. A vehicle skin is a client item whose `CODE_FACTORY_NAME` is
`VehicleSkinShaderParameterGroupId`, with the shader group in `PARAM1` and **nothing else**: no model name, no
item class, no appearance row. The current client has 109 of them; the older builds have seven or eight.

**Which vehicle a skin is for is written nowhere.** The game never needs to know: the server spawns a vehicle
and sends a group id with it (`shaderGroupId` in `AddLightweightVehicle`). So the library reads the vehicle
from what a player sees, in order of trust: the item's name ("Patriotic *Offroader*"), then its icon file,
then the pattern mask its group names. The name outranks the icon because two ATV skins ship with icons
*filed* as `Icon_OffRoader_*` that nevertheless picture a quad bike. Two items (3524, 3525) are vehicle paint
filed under the name of a T-shirt and a backpack; they name no vehicle, their groups ship again as properly
named ATV skins, so they are left out and listed in `catalog-audit.json` rather than shown under a wrong name.

**Which model it is shown on** is the one the game spawns and the skins were authored for - found from
`Models.txt`, the server's own model ids, the client's vehicle audio table and the game's `_Static` preview
actors, then checked by placing every decal:

| Skins | Shown on | Model id |
|---|---|---|
| Offroader (22) | `Common_OffRoader_Tintable.adr` | 10060 |
| Pickup Truck (12) | `Vehicle_Common_PickupTruck_Tintable.adr` | 10084 |
| ATV (13) | `Vehicle_Common_ATV01.adr` | 9588 |
| Police Car (1) | `Common_Vehicle_PoliceCar_Tintable_01.adr` | 10119 |
| Sedan (4) | `Vehicle_Sedan01.adr` | 10764 |
| ARV (6) | `Vehicle_ARV01.adr` | 10927 |
| Racer (12) | `Vehicle_Devil01.adr` | 11063 |
| Parachute (37) | `Common_Parachute01.adr` | 9374 |

The older `Common_OffRoader` and `Common_PickupTruck` bodies will not do: they declare no tint parameters and
are unwrapped differently, so a skin's decal lands on nothing. Note that the local server still spawns the
pickup as 9258 and the police car as 9301 - on 9258 these skins cannot display.

**Which parts of a car wear the skin.** A weapon is one mesh with one material, so "apply the skin to every
mesh" had never been tested. A car is a body, glass and an interior in no fixed order (the Offroader's first
mesh is its windscreen). The game applies the group to the whole actor; what keeps the seats their own colour
is the materials. Three facts read from the model decide it: a material that declares no tint parameters
cannot take a skin; the glass materials are glass; and an interior built on the body's own `Vehicle` material
(pickup, police car) has a normal map whose control channels - red 0.51, blue 0 on every texel - switch the
tint ramps and the tiling layer off. If nothing tells the parts apart, every part is skinned, as before.

**Two things a baked colour map cannot carry on a car**, and how the preview handles them:

- *A decal on texels two parts share.* Both doors of the police car use the same texels, so "POLICE" and its
  mirror image were baked on top of each other. A decal placed through the second UVs (or on faces outside the
  unit tile) is now sent to the viewer as its own tinted texture with a decal-space coordinate per vertex, and
  drawn over the colour map where the game draws it. The placement is affine, so this is exact.
- *Faces unwrapped outside the unit UV tile.* Three quarters of the ATV lies in further tiles, reading the
  same texels through the repeat. The tiling layer is now laid through those faces as well. A decal is *not*
  repeated that way - the game samples it with a border - which is also how a car keeps decals off its
  interior: every tintable interior is unwrapped wholly outside the tile.

Sixteen of these skins (Classic Red Offroader among them) showed no skin at all for a smaller reason: their
groups name the engine's default texture by source path, `…/DefaultTextures/white.tga`. That file is in the
packs, as a TGA, and reading it as DDS stopped the bake. Such names now resolve to the DDS the client ships.

Vehicle skins are **view and extract only**. They have no item to equip and no model of their own, so a Skin
Maker draft made from one was a weapon finish on a car. Edit, Keep original and Export are disabled for
them, the server refuses the same requests, and they are kept out of Skin Transfer's source list (which
reads one material of the source, the first - on a car, the glass). The **Vehicles** quick filter switches
the library to *Current Z1BR*, where they live.

Not reproduced: the pattern layer, which four vehicle skins use (Pink Poodle Sedan, Nemesis ARV, H1PL and
Itsy Bitsy Offroader) - they preview with tint and decal only. The colour arithmetic was recovered from the
character shader; vehicles use their own, with the same parameter names, and that the two agree pixel for
pixel is not verified. Nothing here has been checked in game.



## Lessons from the local BR1315 skin test



- Preserve the installed prototype's item class, slots and animations; the old hardcoded class 25036 is removed.

- Multiscroll `meshSize` is a surface offset in metres, not model length. Out-of-range legacy values are corrected

  to the tested 0.0015 m offset. The Lightning Magnum template also receives its measured brightness/mask fixes.

- Base region colours and the animated material are separate. Region colours must be registered as native

  appearance parameters; stacking emissive effects does not reproduce the base colour.

- Asset generation does not register an item in the game. Recipe/reward/prototype links, conversion category

  mappings, appearance packets, effect binding, localized names, item-source descriptions and account/equip

  handling are still required. The existing local Magnum runtime importer remains a separate step.



Build + install remains the existing explicit operation that copies the custom overlay into the selected

Assets directory. It does not perform those server registrations. No game packs are changed by browsing,

extracting or Build pack. Source resolution excludes `zz_custom_skins_x64_0.pack2` so generated tables cannot

feed back into another build. The workbench can still open that pack for deliberate inspection/editing.



## Integration details



Projects, source ZIPs and transfer packages: `projects/asset-studio/`. Skin drafts, including transferred

ones: `projects/skins_project.json`.

The existing `cache/`, `build/`, project, journal and notes are preserved on upgrade.

Studio uses installed filenames verified against the archive hashes and material-definition layouts.

**Inspect in Asset Workbench** opens the exact source archive and asset hash.

Unsaved workbench edits are not applied to the source catalogue; save deliberate edits and restart the hub to reindex.



The launcher defaults to the existing Steam Assets folder. For another installation:



```powershell

python pack2editor.py "D:\H1Z1\Resources\Assets" --port 8765 --server-data "D:\server\data\2016"

```



The appearance dataset is optional: without it, base and recovered models remain available with an audit warning.



Verification:



```powershell

python -m unittest asset_studio.test_tools asset_studio.test_catalog asset_studio.test_localization asset_studio.test_transfer test_pack1 test_ripper test_integration

```



Integration tests read the installed game and write only temporary test projects. They never install a pack.

The ripper and .pack tests build their own archives of both generations in a temporary folder and read

them back out.

