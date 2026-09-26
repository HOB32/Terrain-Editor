# Z1BR (new): the BR1315 build on the Steam H1Z1 client

This is the newer Z1BR workspace (originally `Downloads\z1br-local`, moved into the hub on 2026-09-24).
The older setup in `launcher/` runs the 2017 KotK depot client (ClientProtocol_1087). This one
runs the **Steam H1Z1 client**, build 1.0.326.439939 (ClientProtocol_1315). It's a local lobby with
the Gear/Customise screens, 1,400+ cosmetics and the custom skin library, plus a practice zone.

## Start

Double-click **`Start-Z1BR-New.bat`** in the hub root.

- On first run it prepares the client (see below). After that it starts the services and the game.
- Log in as the saved local `admin` account, then open **Gear / Customise** to see the skins.
- Time of day is a static **1 pm** in the menu (LoginZone) and the combat zone. To change it, set `Z1BR_TIME_OF_DAY=HH:MM` before running; `Z1BR_TIME_FLOW=1` lets the clock run from that time.
- Sky and weather follow the KotK (2016/17) look: the zone's sky is h1emu's `z1br` weather template (haze fog, light cloud layers from `sky_Z_clouds.dds`, 75 F, KotK sun angle) instead of the old flat placeholder. Set `Z1BR_WEATHER=<template>` for another 2016 template (`morning`, `sunset`, `foggyday`, `h1emubaseweather`, ...) or `Z1BR_WEATHER=off` for the old sky.
- Christmas season (installed with `server/season1315.py`): the combat zone gets snow weather - 27 F with precipitation on, which is what makes the client enable its own snow pass (full snow on ground, roofs, roads and cars; no rain below 30 F) - and a static **21:00** night so the lights show. The menu stays at 1 pm, dry. `Z1BR_SEASON_TIME=HH:MM` changes the night time, `Z1BR_SEASON=0` ignores the season.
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
- **Animations in the zone:** a skin's animated material effect (Rainbow Unicorn rainbow, Lightning Magnum sheen) comes from the conversion's `REWARD_ITEM_MATERIAL_EFFECT_ID` in the menu. In the zone the server sends it in the Equipment attachment's effectId field (the third u32, as in ClientProtocol_1080's attachmentSchema), looked up per item by `appearance-groups1315.effectFor`. `Z1BR_ZONE_SKIN_EFFECTS=0` turns it off.

## Differences from the original PC

- The emulator comes from the hub's `launcher/server` npm `h1z1-server` (0.49.1). Only its login and SOE transport plus `h1emu-core` are used. Set `Z1BR_SERVER` to a `local-test-h1z1` checkout to use that instead.
- The reference data is `Projects\h1z1-server\data\2016`, found by `asset_studio.catalog.find_server_data`.
- The locale hash uses `asset_studio/localization.py` (checked against the Steam locale).

## Moderator Menu (admins and moderators)

In the combat zone, press **O**: the game's own host panel (player list, summon, kick, hour, broadcast,
add/remove moderator, block, start/end match). The server marks admins and moderators as the match host
(role in SendSelf; `Z1BR_HOST_PANEL=0` turns it off). To put it on another key, in the client's
`InputProfile_User.xml` under `<ActionSet name="Generic">`: `<Action name="ToggleHostPanel" version="5"><Trigger>Home</Trigger></Action>`.

Everything else, in chat: type `/menu` (numbered: `/menu 2 3`), or a command directly:

| Command | Does |
|---|---|
| `/god`, `/fly`, `/invis` `[on\|off]` | god mode (health held full + Invincibility state), the Flying state, GmHidden |
| `/heal`, `/kit`, `/strip` `[player]` | heal, full loadout, no loadout |
| `/tp x y z`, `/tp <player>`, `/bring <player>`, `/freezep <player>` | teleport (no loading screen), freeze |
| `/time 21:30 [flow]`, `/weather <snow\|rain\|clear\|fog\|storm\|preset>` | time and weather for everyone, live |
| `/spawn <offroader\|pickup\|police\|sedan\|atv> [drive]`, `/npc <deer\|wolf\|bear\|rabbit\|zombie>`, `/prop <id\|name>`, `/cleanup` | spawn and remove |
| `/observe`, `/leave` | the game's own Observer vehicle (flying spectator) |
| `/sky <text>`, `/announce <text>`, `/players`, `/mod <player> add\|remove\|admin` | messages, who is online, roles |

`/menuurl` prints the full web menu (`http://127.0.0.1:8090/modmenu?t=...`) for a second screen on this PC:
tabs for players, self, time and weather (live slider), spawn (708 searchable models) and fun.

Roles: `server/state/moderators.json` `{"admins":[...],"moderators":[...]}` by character name; the local
account owner is always an admin. Code: `server/modmenu1315.cjs` (actions, roles, chat), `modmenu-packets1315.cjs`
(packet builders, readers documented), `modmenu1315.html` (web menu), catalogue `build-modmenu-catalog.py`.
Experimental (layouts proven, effect unseen in game): fly, Observer, driving spawned vehicles. NPCs stand still.
