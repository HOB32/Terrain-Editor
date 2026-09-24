# Z1BR (new): the BR1315 build on the Steam H1Z1 client

This is the newer Z1BR workspace (originally `Downloads\z1br-local`, moved into the hub on 2026-09-24).
The older setup in `launcher/` runs the 2017 KotK depot client (ClientProtocol_1087). This one
runs the **Steam H1Z1 client**, build 1.0.326.439939 (ClientProtocol_1315). It's a local lobby with
the Gear/Customise screens, 1,400+ cosmetics and the custom skin library, plus a practice zone.

## Start

Double-click **`Start-Z1BR-New.bat`** in the hub root.

- On first run it prepares the client (see below). After that it starts the services and the game.
- Log in as the saved local `admin` account, then open **Gear / Customise** to see the skins.
- Time of day is **1 pm** by default. To change it, set `Z1BR_TIME_OF_DAY=HH:MM` before running.
- `Start-Z1BR-New.bat --combat` opens the practice zone. `--auto-login` skips the login click.
- Don't run it at the same time as `Start-Z1BR.bat`: both use login UDP 1115.

## Tree

```
Start-Z1BR-New.bat            hub root launcher
z1br_new/
  README.md                   this file
  setup_client.py             builds %LOCALAPPDATA%\z1br-new\client from Steam H1Z1 (--check, --skins-only)
  skin_catalog.py             writes skins/ below (runs after every skin build; Dev Hub "Z1BR skins" page)
  skins.html                  the Dev Hub "Z1BR skins" page (sidebar, under Create)
  skins/                      GENERATED - every custom skin by status and category, do not edit
    SKINS.md, catalog.json    the table / the data behind the hub page
    Created/<family - category>/<skin>/   our skins added as new items   (icon.png, info.json)
    Fixed/<family - category>/<skin>/     our skins repainting an existing skin (same item)
    Hub only/<family - category>/<skin>/  hub drafts not in game yet, with the reason
  server/                     the BR1315 server + tools (was Downloads\z1br-local)
    run-local.cjs             entry: HTTP gateway 8090, login 1115, world 1117, starts H1Z1.exe
    local-paths.cjs           per-PC paths: client dir, h1z1-server install (launcher/server)
    login16.cjs, character-login16.cjs, world-login1315.cjs      login -> character -> world handoff
    world1315.cjs             zone bootstrap + GameTimeSync (time of day)
    menu-scene1315.cjs, preview-*.cjs, outfit1315.cjs, appearance*.cjs, equipment1315.cjs   lobby + skins
    combat-runtime1315.cjs, weapon*.cjs, resources1315.cjs, stats1315.*, item-use1315.cjs  practice zone
    admin1315.cjs             in-game /commands
    patch-preview-assets.py   rebuilds PreviewAssets/data_x64_0.pack2 (wardrobe + custom skins)
    custom-wardrobe1315.py, custom-skins1315.py, custom-skin-models1315.py, tune-skin1315.py
    custom-skins/             permanent custom skin library (registry.json + one folder per skin)
    state/                    local account, saved character, worn outfit; session-*.jsonl logs
    PROTOCOL-NOTES.md         reverse-engineering notes (every RVA is for build 1.0.326.439939)
    *.test.cjs, test_*.py     tests
```

## The client (never inside OneDrive)

`setup_client.py` makes `%LOCALAPPDATA%\z1br-new\client`:

1. It copies Steam `H1Z1` without `Resources\Assets` (0.7 GB).
2. It swaps in ROTK Launcher's `steam_api64.dll` Steam shim. The original is kept as `steam_api64.original.dll`.
3. It points `ClientConfig.ini` at the loopback services.
4. It builds `PreviewAssets\`, which holds one rebuilt `data_x64_0.pack2` plus hard links to the 65 unchanged Steam packs. The links use no extra disk space. This PC can't create symlinks, so the builder falls back to hard links.

The Steam install itself is never written to. Because the linked packs are hard links, never edit
a pack inside `PreviewAssets` in place.

**After adding or changing skins** in `server/custom-skins`, close the game and run
`python z1br_new/setup_client.py --skins-only`.

## Tests

```
cd z1br_new/server
set Z1BR_CLIENT=%LOCALAPPDATA%\z1br-new\client
node --test *.test.cjs
python test_appearance1315.py
```

Status on the Respr PC (2026-09-24):

- **Node:** 85 pass, 4 skipped. The skipped ones are the ClientProtocol_1315 port tests, which need the `local-test-h1z1` fork.
- **Python, 2 failures:** the library tests predate the Patriotic skins, which have no material effect (id 0) and unsorted file lists.

## Managing skins: the Z1BR skins page (no typing needed)

Open the Dev Hub (`Start-DevHub.bat`) and choose **Z1BR skins** in the sidebar. There is one version: everything here is for Z1BR (new), the Steam H1Z1 client with our server.

- **Skin Maker toolbar:** just **Save**, **Export** and **⋯**.
  - **Export** saves, builds and downloads `<skin name>.zip`. The zip holds the draft, its build entry, its icon/texture/model files and its effect.
  - When the skin is game-ready, the zip also carries `manifest.json` + `library/`, so the same file imports on this page.
  - The zip's README says whether the skin is game-ready, or what it still needs.
- **⋯ menu:** **Add to Z1BR game** (build + add to this list) and **Open Z1BR skins**. The older clients' builds (2017 KotK, plain Steam H1Z1 overlay) are at the bottom, labelled by client.
- **Page buttons:**
  - **Apply to game** rebuilds the game's skin files (game closed), with a live log.
  - **Play** starts the game.
  - **Update from Skin Maker** rebuilds every draft.
  - **Export all (.zip)** / **Import .zip** move skins between installs. The zip holds each skin's model, textures, icon and settings, plus a readable folder view and a README.
- **Created** tab, per skin: rename, description and rarity; **Fix an existing skin instead** (pick from that gun's skins); **Export .zip**; **Remove from game** (files kept in `custom-skins/_retired`, ids never reused).
- **Fixed** tab: **Stop fixing** turns it back into a new skin.
- **Not in game yet** tab:
  - Ready drafts have **Add as a new skin** and **Or repaint an existing skin**.
  - The rest say what they still need.
  - Transfer tests are hidden by default.

**From a terminal**, the same operations exist:
- **Skin library:** `server/custom-skins1315.py --import-build <dir> --only "<exact draft name>"`, plus `--fix` / `--unfix` / `--set-display` / `--list`.
- **Rebuild the game's skin files:** `setup_client.py --skins-only`.
- **Refresh the category tree:** `skin_catalog.py`.

**Categories:** each skin is filed by status, then category.
- **Status:** Created (a new item), Fixed (repaints an existing skin) or Hub only (not in game, with the reason).
- **Category:** the customise-menu family, meaning the gun for weapons and the slot for gear.
- **Where to look:** in the hub, open **Z1BR skins** in the sidebar, or browse `z1br_new/skins/` / `SKINS.md`. Opening the page or running `python z1br_new/skin_catalog.py` refreshes the tree.

## Fixing an existing skin (instead of adding a new one)

A library skin can **repaint an existing in-game skin** rather than becoming a new item:

- **What changes:** the model/texture fork, the colour group and the material effect become the library skin's.
- **What's kept:** the existing skin's item id, name, icon, rarity, weapon values, recipe and customise-menu slot. A saved outfit that picked it still shows it, now with the updated texture.

How to mark a skin as a fix:

- **In the hub:** in Skin Maker, set **Equip as** to the skin you are fixing (entries marked "(skin)"). Tick **Fix skin**, then build. The export carries `fixes_item_id`, and the import records it.
- **For an already imported skin:** run `python server/custom-skins1315.py --fix GIRLAR [ITEM]`. ITEM defaults to the skin it was built on. `--unfix GIRLAR` turns it back into a new item.

Then rebuild with `python z1br_new/setup_client.py --skins-only`. The manifest lists fixes under `wardrobe.fixes`. One library skin can fix a given item, and the fixed item has to be a skin of the same gun (same customise category).

## Weapons: old models, same skin in the menu and the zone

- **Old AK:** the old AK is `Weapons_AK47Legacy_3P` / `Weapons_AK47Legacy`, built by `server/legacy-actors1315.py`. It's the Classic mesh (= the 2017 depot's `Weapon_AK47_3P`) plus the paint-mask and tint-mask bindings the skin shader needs. `Weapons_AK47_3P` is the 2018 AK in this build.
- **Records follow the actor:** the build moves each weapon item's appearance records onto the actor the item wears (AR skins → M16A4, AK skins → old AK). The menu and the zone therefore resolve the same model and colour group.
- **First-person rows:** `FirstPersonAttachments.txt` gets rows for the old and forked weapon actors, which had none.
- **Zone loadout:** `weapons1315.cjs` issues the skinned item chosen in the menu, on the model from the installed item table. Check with `node --test weapon-skins1315.test.cjs`.
- **Not carried into the zone yet:** animated material effects such as the Lightning Magnum sheen. They come from the conversion's `REWARD_ITEM_MATERIAL_EFFECT_ID` in the menu's skin manager, and no Equipment field for them has been found.

## Differences from the original PC

- The emulator comes from the hub's `launcher/server` npm `h1z1-server` (0.49.1). Only its login and SOE transport plus `h1emu-core` are used. Set `Z1BR_SERVER` to a `local-test-h1z1` checkout to use that instead.
- The reference data is `Projects\h1z1-server\data\2016`, found by `asset_studio.catalog.find_server_data`.
- The locale hash uses `asset_studio/localization.py` (checked against the Steam locale).
