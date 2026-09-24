# Local Z1BR development

Open **Start-Local-Admin.cmd** from File Explorer. Both existing CMD launchers
use the same persistent local `admin` account. Keep the launcher open while
testing; closing the game stops its services.

## Local account and session flow

`state/local-account.json` stores this PC's local account ID and username.
The account owns `state/characters16.json`, including the existing saved admin
character. Creating the account preserves that file and its character IDs.
This is a single-account local setup; there is no remote account registration.

Each launch creates a fresh random session ticket, valid for eight hours and
held in memory. The HTTP session endpoint and LoginUdp_16 handler use the same
ticket. After login, character selection reads the account's character store.
The selected character receives a separate, two-minute, one-use world ticket
bound to its ID and the local account. The world service initializes that same
saved character. Session tickets are excluded from service logs.

The client's Steam API compatibility shim remains necessary to satisfy its
Steam function calls. Its development platform ID is separate from the local
account UUID; Steam or ROTK credentials are not used by these local services.

## Verified and unfinished

- Real-client login, name checks, character creation, saved character listing
  and the local world-gateway handoff have succeeded.
- Thirty-three Node tests and seven Python tests pass, including a complete local account/session/character/world
  handoff using the real packet handlers and codecs with simulated SOE transport.
- The existing character file was verified unchanged when the account was created.
- The repeated `PostInitialize` crash was traced in two real crash dumps to a
  null model-substitution setting. The zone reply used to erase all client
  defaults by sending an empty settings table. It now reads the installed
  StringHashToValue.txt asset and sends all 642 defaults. The client's native
  hash, LZ4 decoder and settings reader accept the complete replacement payload.
  The real client now passes PostInitialize and stays open.
- On 17 September at 10:38 local time, the real client accepted the missing
  profile definitions and preload confirmations, logged `World Ready`, entered
  `cClientRunStateRunning`, and logged that its loading screen was hidden.
  A fresh launch at 11:56 also reached Running with the installed handlers.
- The Gear screen now visibly renders the saved female character and LoginZone
  background. Static-view camera angles are offsets from the client's existing
  look-at direction; the previous extra half turn aimed away from the character.
  Equipment slot data also clears the local player's loading visibility gate.
  Camera/equipment packets pass isolated native reader checks.
- The suggested CaucasianBase_FullBody model (9441) was tested but references a
  missing LOD material and causes G18. The launcher retains the working Skin_01
  models (9474 female / 9469 male). Original game assets are unchanged.
- The local account receives 1,426 cosmetic recipes for preview, including the
  18 local additions below. Gear icons show
  ownership, and equip requests persist in `state/preview-outfit-<character-id>.json`.
  The native single-skin acknowledgement updates the current and saved collection.
  Resending the full manager after every selection reset the client's cached
  hat/helmet choice; that redundant reset has been removed.
- The isolated client restores 2,851 missing item model links, covering 1,400 of
  the 1,408 preview recipes. Model/mesh/material/animation dependencies are checked
  against the installed packs, including both genders for shared clothing links.
- The prepared appearance catalogue supplies 3,478 model/gender records and
  80,357 material parameters. BR1315 adds a requirement field BEFORE the shader
  group ID; the older reference schema omitted it. Native isolated readers accept
  the complete catalogue and its raw LZ4 compression. Original skin textures are
  used; no recoloured replacement artwork is generated.
- Full gameplay, marketplace and crate services remain incomplete. Eight recipe
  entries lack a verified model link; records referencing unavailable textures
  are excluded from the colour catalogue and listed in the preparation manifest.

The client logs missing LoginZone.map/.odd/.cob assets. The crash dumps show
execution continued past the scene loader into player attachment initialization;
those warnings were not the cause of the recorded null-string crash.
See PROTOCOL-NOTES.md for the native reader evidence and outstanding work.

## Runtime and diagnostics

The prepared runtime lives at `../../work/z1br-client`. Keep this workspace and
its work folder together. `PackFileDir` points to its `PreviewAssets` directory:
one independently rebuilt data pack and 67 links to unchanged original packs.
All 448 unrelated assets in the rebuilt pack are verified byte-identical.
The Steam installation has not been edited by these launchers.

To rebuild the prepared preview metadata with the game closed, run from this folder:

```powershell
python patch-preview-assets.py --client ../../work/z1br-client --assets 'E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets' --reference C:\Users\Scott\Projects\local-test-h1z1\data\2016\dataSources\ServerItemDefinitions.json --wardrobe --custom-skins C:\Users\Scott\Projects\h1z1_devhub\build\skins --stage
```

The sibling `sampleData/dynamicappearance.json` supplies the appearance source.
`--stage` verifies temporary output without replacing the running client's files.
The next launcher run checks that the old client is closed, validates staged
checksums, and installs the pack, appearance data and English locale together.
First-install backups use the `.before-local-wardrobe` suffix.
`PreviewAssets/preview-model-manifest.json` records source checksum, changed
fields and unavailable dependencies. The original client configuration is backed
up as `ClientConfig.before-preview-models.ini`.

## Recovered wardrobe and custom Magnum

Recovered wearables have a **[Local]** suffix. Lightning Magnum uses the game's
yellow **Ultra Rare** tier (rarity 8). Look under these Customize categories:

| Category | Added entries |
| --- | --- |
| Weapons / Magnum | Lightning Magnum |
| Head / Helmet | Watermelon Helmet, Hardline V2 Helmet, Round-eye Futuristic Helmet |
| Head / Hat | GQ Flat Cap |
| Eyes | 3D Glasses, Night Vision Goggles, Tactical Goggles |
| Face | Neck Warmer |
| Body Armor / Makeshift | Craftable Armour |
| Back / Military Backpack | Dinosaur Backpack, Hardline V2 Backpack |
| Chest / T-shirts | Reaver Shirt, Hardline V2 Jacket, GQ Waistcoat |
| Hands | Hardline V2 Gloves |
| Legs | GQ Trousers |
| Feet / Boots | GQ Leather Shoes |

GQ Gloves are pending at the user's request; no substitute was added. The
female Reaver mesh has 130 bones and skin weights, but its source actor disabled
skeleton borrowing. Local actor copies correct that flag. Tactical Goggles use
the complete `Eyes_Glasses_Goggles` model because the older `Face_Goggles_Tactical`
model references three missing Ivan textures. Recovered entries without dedicated
icons use their category's existing icon.

The supplied Magnum package contains a skin/icon/effects, not new mesh geometry.
Reward 20000 uses the installed Magnum model; recipe 20001 makes it selectable
and owned in this local account. Its item class is normalized to this client's
Magnum class 4096. Only new image/effect records are merged from the supplied
files, preserving the repaired item catalogue. Conversion material effect 9001
activates the primary lightning effect. Its supplied 0.327-metre shell expansion
made it appear as a huge glowing mass; the local import uses a 1.5 mm surface offset,
lower brightness and the supplied scrolling motion. Multiscroll already applies
the weapon paint mask through maskSelector; its auxiliary mask stays white.
Using the paint mask again there suppressed almost the entire effect. The zero-offset
experiment was still invisible in the live preview; the small offset avoids
overlap with the opaque base mesh. Stock Magnum
weapon class, equip slots and animation set are retained. Scott confirmed that
the lightning moves along the gun. Its formerly white base now has a dedicated
native pattern-tint group (40001), populated from the supplied region colours:
`#121212`, `#1f55c8`, and `#4870c7`. The group uses the shipped Magnum paint mask
and removes the donor material's Showdown decal. The restarted client visibly
renders the blue finish, and Scott confirmed black and blue with moving lightning.

Validation includes all 18 recipe/reward/category links, 35 model fits, skin
weights, dependencies, locale hashes/offsets and the complete native appearance
decoder (4,516,473 bytes). This does not substitute for visual verification of
every skin in the real client.

Customize builds its category list from `AcctItemConversionGroupMappings` and
`AcctItemConversionInputItems`. Merely granting recipes and adding conversion
definitions left the new items invisible. The builder now merges those mappings
too. Read-only inspection of the running client confirms recipe 20001 in the
Magnum category and the new wearable recipes in their corresponding categories.
The real Weapons screen has shown Lightning Magnum as owned and selectable.
The recovered Watermelon and Round-eye Futuristic helmets have also been
visually verified equipped on the saved female character.
All 18 entries also have local ItemSourceLookup descriptions, replacing the
client's "Item not found in Item Source Lookup" error.

The model repair also preserves verified authored variants when there is no
dynamic appearance record. The All American gloves were incorrectly assigned
the generic grey glove model from their icon filename. Their existing US-flag
actor, Flower Print Pants, and the blue/pink bunny actors are now preferred over
those generic fallbacks; each variant's model and texture dependencies is checked.

The first wardrobe update caused G33 because its sorted locale index pointed
to appended records with non-monotonic data offsets. The original files were
restored and the client returned to Running. The writer now rebuilds data and
index in identical order, preserving every existing record, including multiline
text. The native reader reproduced error 0x3404 on the rejected index and accepted
all 13,904 records of the corrected index. Fresh launches with the corrected
names and custom pack have reached the menu without G33.

Services bind to loopback: HTTP 8090, login UDP 1115 and world UDP 1117.
Known configured endpoints point to loopback; total outbound isolation has not
been established. Do not run multiple launchers on the same ports.

- `state/session-*.jsonl`: account stages, HTTP requests, protocol observations
  and redacted client diagnostics.
- `../../work/z1br-client/Logs/local-test`: game logs.
- `../../work/z1br-client/steam_api64.log`: Steam compatibility log.

The launcher disables QuickEdit for its own console so selecting text does not
pause server output. It does not attach a debugger or patch process memory.
The earlier one-time read-only code snapshot completed during a title-screen
run; its marker has been consumed. Further captures are not automatically armed.

Run `node --test *.test.cjs` from this folder.
Run `python test_appearance1315.py` for the version-specific appearance regression tests.
Run `python test_custom_wardrobe1315.py` for locale ordering and requested-item constraints.
Use `node run-local.cjs --services-only` to start services without the client.

## Provenance

Session XML format: https://github.com/MzKaxD/rotk-launcher/blob/main/electron/services/session-gateway.ts

Existing emulator checkout: https://github.com/FlightProject2/local-test-h1z1

These scripts were AI-assisted. No commit or pull request has been created.
Proprietary client assets and native code captures remain in work, outside this
deliverable folder. Raw game logs can contain local session tickets.
