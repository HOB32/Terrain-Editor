#!/usr/bin/env python3
"""
pack2catalog.py - explains and categorises the game-data files found in Forgelight data packs
(H1Z1 data_x64_0.pack2 and friends), and parses the caret-delimited tables they contain.

Table format (".txt" definition tables):
  #COL1^*KEY_COL^COL3^        header: '#' prefix, '^' separated, '*' marks key columns
  1^2^value^                  rows, '^' separated, usually with a trailing '^'
  #free text                  extra '#' lines are comments
INI format (Lighting_*.txt): [Section] / key=value lines.

Descriptions are inferred from file names and column headers; they are labelled as such in the UI.
"""
import re

# ---------------------------------------------------------------- categories
# (regex on lower-cased file name, category, description).  First match wins.
RULES = [
    (r"^(ability|abilities|abilitysets|abilitystages|abilityline|abilityclass|abilityeffect|abilityex|profileability|facilityfactionability|factionability|zonefactionability|vehicleability|vehiclefactionability)", "Abilities & Skills",
     "Ability system definitions: what abilities exist, their stages, resource costs and which lines/sets they belong to."),
    (r"^(skill|skills|skillset|skillline|skillpoint|skillcategor|skillconst|profileskill|leadership|experience|factionskill|vehicleskill)", "Abilities & Skills",
     "Skill / progression tables (largely inherited from PlanetSide 2 and mostly unused in H1Z1)."),
    (r"^(clientitemdefinitions)", "Items & Inventory",
     "Master item list: every item the client knows (weapons, clothing, consumables, skins) with name/description string ids, icons, item class, rarity and model references. The single most important item table."),
    (r"^(item|items|equip|equipment|container|loadout|implant|skinitem|armorinfo|filtertoitemclass|grinders|currency|acctitem|datasheet|projectiledisplaystats|firemodedisplaystats|reticles|weaponmounts)", "Items & Inventory",
     "Item, equipment slot, loadout, container and datasheet tables that describe how items are classified, equipped, filtered and displayed."),
    (r"^(clientstore|clientsteamitems|membership|marketingdata|datasource|emailcollection|contentpacks|countrygroup|countrysetting|datacenter|suggestedserver)", "Store & Account",
     "Store front, Steam item, membership tier, region/data-centre and marketing configuration."),
    (r"^(vehicle|vehicles|engineinfo|tireinfo|wheelinfo|suspensioninfo|brakes_|seatinfo|dynamicsinfo|moveinfo|boostdefinition|runninglights|lightbar|engine_idle)", "Vehicles",
     "Vehicle definitions and physics: engine, wheels, suspension, seats, movement, boost and vehicle-specific effect packages."),
    (r"^(damage|resist|destroyed|deployinfo|impact_|fire_|bleeding_|firemodeeffect|materialtypes|materialtypetrigger)", "Weapons, Damage & Impacts",
     "Damage model tables: damage levels, resist types, material-type mappings (what surface was hit), destroyed states and impact/fire/bleed effect definitions."),
    (r"^(character|gender|headtypes|hairmappings|skintones|race|profession|profile|firstperson|emote|interactionanimations|playerstat|playerscore|playermilestone|stat|chronicle|tintdecal|tintgroup|tintmap|tintsemantic|tinttile)", "Player & Character",
     "Character creation and appearance (genders, heads, hair, skin tones, tints), profiles, first-person arms/attachments, emotes and player stat definitions."),
    (r"^(menuitem|hud|brwidget|consolewidget|windowframes|radialmenu|compassmarkers|cursors|font|uicolors|clientcolor|uimodelcameras|images|imageset|notificationimages|matchrank|matchtier|matchendwindow|loadingscreen|tips|welcometips|hint|gametutorial|firsttimeevent|optionelements|inputprofile|inputstrings|commandhotkeys|commandaliases|commands|staticviewlocations|contourcolors|groupmembercolor|groupteam|invitationalteam)", "UI & Menus",
     "User-interface definitions: menus, HUD widgets, image sets (icon lookups), fonts, colours, cursors, loading screens, tips, hotkeys and console commands."),
    (r"^(codestringmappings|languages|stringhashtovalue|platformstringmappings|targetedmessage|blacklistentries|errorcodemappings|containerprocessorerrors)", "Strings & Localization",
     "String-id mappings, language list, chat word filter and error-code lookups."),
    (r"^(mission|achievement|activity|quiz|collection)", "Missions & Achievements",
     "Missions, achievements/trophies, activities and collection categories."),
    (r"^(house|housing|deployable|deploy|locks|lockpermissions|doors)", "Housing & Deployables",
     "Base building and deployable objects: placement rules, costs, locks and doors."),
    (r"(areas\.xml$|^z1areas|^z2areas|^loginzoneareas|^practicezoneareas|^testareas|^nexus|^terrainobjectdpos|^terrainphase|^waypoints|^rail|^tree|^speedtreedata|^objectterraindata|^spawninfo|^gameobject|^startingzoneload|^compass)", "World, Zones & Terrain",
     "World definitions: named areas per zone, terrain phases, tree palettes/placements, spawn points, waypoints and camera rails."),
    (r"^(lighting|sky|sky_|generic|shadowsettings|bill_|ash_|dust_|snow_|blowing_|lights\.xml)", "Lighting, Sky & Weather",
     "Time-of-day lighting curves (INI sections such as [SunAngleTimes]), sky presets, clouds, fog and ambient weather particle definitions."),
    (r"^(actor|animation|animenums|animvalues|bonemasks|models|clienteffects|screeneffects|deepdefinitions|collision)", "Actors, Models & Animation",
     "Actor definitions (particle, light, sound, mesh emitters), animation groups/transition rules, bone masks and collision types."),
    (r"^(audio|speech|vehicleaudio)", "Audio",
     "Audio banks, speech packs and contexts."),
    (r"^(pipeline_|rendertargets_|materials_3)", "Rendering Pipeline",
     "Renderer configuration: render pipelines, render targets and the material/shader definition collection (materials_3.xml)."),
    (r"^(gamemode|cheatreport|bug|social|diplomacy|faction|factions|leadership|ping|networkquality|gpubound|devicedefaults|stickaccel|stickfilter|camerainfo|vehiclecameralimit)", "Game Modes, Social & System",
     "Game-mode property sets, social/reporting definitions, factions (PS2 legacy), network/ping tiers and input device defaults."),
    (r"^(scripts|adminscripts|readme|streamershirt|null\.xml|xyz_tester)", "Scripts & Dev Notes",
     "Lua script lists and developer notes left in the pack."),
]

CATEGORY_ORDER = ["Items & Inventory", "Weapons, Damage & Impacts", "Vehicles", "Player & Character", "UI & Menus",
                  "World, Zones & Terrain", "Lighting, Sky & Weather", "Actors, Models & Animation", "Abilities & Skills",
                  "Housing & Deployables", "Missions & Achievements", "Store & Account", "Strings & Localization",
                  "Audio", "Rendering Pipeline", "Game Modes, Social & System", "Scripts & Dev Notes", "Other"]

# Specific, hand-written notes for the files people most often want to change.
SPECIFIC = {
    "clientitemdefinitions.txt": "Master item table. Change names/descriptions via the STRING ids, icons via IMAGE_SET_ID, and model/appearance via the MODEL/ADR columns. Rows are keyed by ITEM_ID.",
    "itemclasses.txt": "Item class ids (weapon, apparel, consumable...) referenced by ClientItemDefinitions and equipment slot rules.",
    "imagesets.txt": "Image set ids referenced by items, HUD and menus; ImageSetMappings.txt maps each set to actual image ids per size/type.",
    "imagesetmappings.txt": "Maps IMAGE_SET_ID + IMAGE_TYPE (size variant) to IMAGE_ID. Icons in the UI resolve through this table.",
    "images.txt": "Image id -> texture file name lookup used by image sets.",
    "menuitem.txt": "Main-menu tree: parent/child ids, label string ids, MENU_ACTION handlers and sort order.",
    "hudindicators.txt": "HUD indicator (marker) definitions.",
    "vehicles.txt": "Vehicle table: model, seats, engine/wheel/suspension info ids, camera and audio settings.",
    "lighting.txt": "Default time-of-day lighting curves. Per-zone variants (Lighting_Z1R_*.txt, Lighting_Z2.txt) override this.",
    "gamemodedefinitions.txt": "Game modes (solo/duo/fives, arcade modes) with their property set ids.",
    "gamemodepropertyset.txt": "Tunable properties per game mode (timers, gas, loot, player counts) keyed by property name.",
    "spawninfo.txt": "Spawn point definitions per zone.",
    "materials_3.xml": "Material definitions, draw styles and vertex input layouts for every shader; needed to interpret model vertex streams.",
    "commands.xml": "Chat/console command names and aliases.",
    "blacklistentries.txt": "Chat profanity filter (words stored hex-encoded).",
    "codestringmappings.txt": "Maps internal message names to localized string ids.",
    "compassmarkers.txt": "Map/compass markers with world X/Z positions per zone geometry id.",
    "treeplacements.txt": "SpeedTree placement lists per zone.",
    "actorsockets.xml": "Attachment socket names on character/vehicle skeletons.",
    "audiobanks.xml": "Wwise sound bank list.",
    "scripts.txt": "Ordered list of Lua scripts the client loads.",
}


def categorize(name):
    low = (name or "").lower()
    if low in SPECIFIC:
        for pat, cat, desc in RULES:
            if re.search(pat, low):
                return cat, SPECIFIC[low]
        return "Other", SPECIFIC[low]
    for pat, cat, desc in RULES:
        if re.search(pat, low):
            return cat, desc
    return "Other", "No specific rule matched; see the column summary."


# ---------------------------------------------------------------- table parsing
def detect_text_kind(text):
    head = text[:4000].lstrip("﻿")
    if head.lstrip().startswith("<"):
        return "xml"
    lines = [l for l in head.split("\n")[:12] if l.strip()]
    if lines and lines[0].startswith("#") and "^" in lines[0]:
        return "table"
    if lines and re.match(r"^\s*\[[^\]]+\]\s*$", lines[0]):
        return "ini"
    if any("^" in l for l in lines[:5]) and sum("^" in l for l in lines) >= max(1, len(lines) // 2):
        return "table"
    return "text"


def parse_table(text):
    """Parse a caret-delimited table. Returns dict with header, keys, rows, preamble/comment lines and a
    reconstruction recipe so edits can be written back losslessly."""
    text = text.lstrip("﻿")
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.split("\n")
    header = None
    columns, keys = [], []
    rows = []
    layout = []  # ("comment", text) | ("header",) | ("row", index) | ("blank",)
    trailing_caret = None
    header_caret = True
    for raw in lines:
        line = raw.rstrip("\r")
        if header is None and line.startswith("#") and "^" in line:
            header = line
            header_caret = line.endswith("^")
            cols = line[1:].split("^")
            if cols and cols[-1] == "":
                cols = cols[:-1]
            for c in cols:
                keys.append(c.startswith("*"))
                columns.append(c.lstrip("*"))
            layout.append(("header",))
        elif line.startswith("#") or line.startswith("//"):
            layout.append(("comment", line))
        elif line.strip() == "":
            layout.append(("blank",))
        else:
            cells = line.split("^")
            if trailing_caret is None:
                trailing_caret = line.endswith("^")
            if line.endswith("^"):
                cells = cells[:-1]
            rows.append(cells)
            layout.append(("row", len(rows) - 1))
    ncol = max([len(columns)] + [len(r) for r in rows]) if (columns or rows) else 0
    if not columns:
        columns = [f"col{i + 1}" for i in range(ncol)]
        keys = [False] * ncol
    if trailing_caret is None:
        trailing_caret = header_caret
    return {"columns": columns, "keys": keys, "rows": rows, "row_count": len(rows), "layout": layout,
            "newline": nl, "trailing_caret": bool(trailing_caret), "header_caret": header_caret, "has_header": header is not None,
            "comments": [l for k, l in ((x[0], x[1] if len(x) > 1 else "") for x in layout) if k == "comment"]}


def build_table(doc):
    """Rebuild the text from a (possibly edited) parse_table() document. Rows may be added/removed:
    the layout is replayed for existing row indexes and new rows are appended."""
    nl = doc.get("newline", "\r\n")
    tc = "^" if doc.get("trailing_caret", True) else ""
    out = []
    emitted = set()
    header_line = "#" + "^".join(("*" if k else "") + c for c, k in zip(doc["columns"], doc["keys"])) + ("^" if doc.get("header_caret", True) else "")
    for item in doc.get("layout", []):
        kind = item[0]
        if kind == "header":
            out.append(header_line)
        elif kind == "comment":
            out.append(item[1])
        elif kind == "blank":
            out.append("")
        elif kind == "row":
            i = item[1]
            if i < len(doc["rows"]) and doc["rows"][i] is not None:
                out.append("^".join(str(c) for c in doc["rows"][i]) + tc)
                emitted.add(i)
    if not doc.get("has_header") and doc.get("columns") and not any(it[0] == "header" for it in doc.get("layout", [])):
        pass
    for i, r in enumerate(doc["rows"]):
        if i not in emitted and r is not None:
            # append new rows before the final blank line if there is one
            out.append("^".join(str(c) for c in r) + tc)
    text = nl.join(out)
    if doc.get("layout") and doc["layout"][-1][0] == "blank" and not text.endswith(nl):
        pass
    return text


def parse_ini(text):
    sections = []
    cur = None
    for raw in text.lstrip("﻿").split("\n"):
        line = raw.rstrip("\r")
        m = re.match(r"^\s*\[([^\]]+)\]\s*$", line)
        if m:
            cur = {"section": m.group(1), "entries": []}
            sections.append(cur)
        elif "=" in line and not line.lstrip().startswith((";", "#", "//")):
            k, v = line.split("=", 1)
            (cur or sections.append({"section": "", "entries": []}) or sections[-1])["entries"].append({"key": k.strip(), "value": v.strip()})
    return sections


def summarize(name, text):
    """One-line factual summary derived from the content, appended to the rule description."""
    kind = detect_text_kind(text)
    if kind == "table":
        t = parse_table(text)
        keycols = [c for c, k in zip(t["columns"], t["keys"]) if k]
        cols = ", ".join(t["columns"][:14]) + (" …" if len(t["columns"]) > 14 else "")
        s = f"Table: {t['row_count']} rows × {len(t['columns'])} columns"
        if keycols:
            s += f"; key: {', '.join(keycols)}"
        s += f". Columns: {cols}"
        return kind, s, {"rows": t["row_count"], "cols": len(t["columns"]), "empty": t["row_count"] == 0}
    if kind == "ini":
        secs = parse_ini(text)
        return kind, f"INI settings: {len(secs)} sections ({', '.join(s['section'] for s in secs[:8])}{' …' if len(secs) > 8 else ''})", {"sections": len(secs)}
    if kind == "xml":
        m = re.search(r"<([A-Za-z_][\w:.-]*)", text.lstrip("﻿")[:2000].split("?>")[-1])
        root = m.group(1) if m else "?"
        tags = re.findall(r"<([A-Za-z_][\w:.-]*)[\s/>]", text)
        top = {}
        for tg in tags:
            top[tg] = top.get(tg, 0) + 1
        common = sorted(top.items(), key=lambda kv: -kv[1])[:6]
        return kind, f"XML, root <{root}>, {len(tags)} elements ({', '.join(f'{k}×{v}' for k, v in common)})", {"elements": len(tags)}
    lines = text.count("\n") + 1
    return kind, f"Plain text, {lines} lines", {"lines": lines}


def describe(name, text):
    ext = name.rsplit(".", 1)[-1].lower() if name and "." in name else ""
    kind, summary, stats = summarize(name, text)
    if ext in ASSET_TYPES:  # text-based asset types such as .adr actor definitions
        a = categorize_asset(name)
        a.update({"summary": (a["summary"] + " · " if a["summary"] else "") + summary, "text_kind": kind, "stats": stats})
        return a
    cat, desc = categorize(name)
    return {"category": cat, "description": desc, "summary": summary, "text_kind": kind, "stats": stats, "family": ""}


# ---------------------------------------------------------------- binary / image assets (asset packs)
ASSET_TYPES = {
    "dme": ("Models", "3D model (DMOD): meshes, embedded materials, bones. Export OBJ from the actions bar."),
    "dmv": ("Models", "Model variant / vertex-only DMOD (usually a low-detail or collision proxy)."),
    "dma": ("Materials", "Material (DMAT): texture list and shader parameters for a model."),
    "dds": ("Textures", "DDS texture. Suffixes: _C colour, _N normal, _S specular, _DS/_DT detail, _OC/_TC overlays, _cnx/_sbny terrain."),
    "png": ("Textures", "PNG image (UI, icons, loading screens)."),
    "tga": ("Textures", "TGA image (sky domes, colour keys)."),
    "jpg": ("Textures", "JPEG image."),
    "cdt": ("Collision", "Collision mesh (CDTA) matching a model."),
    "adr": ("Actors", "Actor definition (XML): binds model, materials, collision, effects, sockets and LODs into a placeable object."),
    "fxd": ("Effects", "Particle / light / audio effect definition (compressed object graph)."),
    "gfx": ("UI movies", "Scaleform Flash movie for a UI window or HUD element."),
    "mrn": ("Animation", "NaturalMotion morpheme animation network / rig."),
    "apx": ("Physics", "NVIDIA APEX asset (destruction / clothing / dynamic objects)."),
    "srt": ("Trees", "SpeedTree model."),
    "cnk": ("Terrain", "Terrain chunk (LZHAM-compressed heightmap / texture data)."),
    "ctg_pc": ("Terrain", "Terrain tile graph (LZHAM-compressed)."),
    "lzham": ("Terrain", "LZHAM-compressed zone data (irradiance volumes etc.)."),
    "cel": ("Terrain", "Zone cell data."),
    "tome": ("Terrain", "Umbra occlusion tome."),
    "zone": ("Terrain", "Zone definition: ecos, floras, and every placed object with position/rotation/scale."),
    "vnfo": ("Terrain", "Zone version info."),
    "dx11efb": ("Shaders", "Compiled DirectX 11 effect blob."),
    "dx11ssb": ("Shaders", "Compiled DirectX 11 shader blob."),
    "fx11obj": ("Shaders", "Compiled effect object."),
    "x1obj": ("Shaders", "Compiled shader object."),
    "lua": ("Scripts & Dev Notes", "Lua client script (UI handlers, game logic hooks). Loaded in the order listed in scripts.txt."),
    "wav": ("Audio", "Wave audio."),
    "bnk": ("Audio", "Wwise sound bank."),
}
FAMILIES = [
    (r"^img\d+\.dds$", "UI icon (hashed name; see 'used by' alias)"),
    (r"^(Survivor|FP)(Male|Female)", "Player character body / wearables"),
    (r"^Zombie", "Zombie characters"),
    (r"^Weapons?_|^Weapon", "Weapons"),
    (r"^Vehicles?_|^Vehicle", "Vehicles"),
    (r"^(VFX|FX)_", "Visual effects assets"),
    (r"^Common_Props", "Props shared across zones"),
    (r"^Common_Structures", "Buildings shared across zones"),
    (r"^Common_", "Shared assets"),
    (r"^City_", "City zone assets"),
    (r"^Industrial_", "Industrial zone assets"),
    (r"^Residential_|^Res_", "Residential zone assets"),
    (r"^Farm_|^Rural_", "Farm / rural zone assets"),
    (r"^Cabins_", "Cabins / wilderness assets"),
    (r"^BoD_", "Arena (Battle of the Dead) assets"),
    (r"^(Nature|Foliage|Tree|Bush|Grass|Rock)", "Nature / foliage"),
    (r"^(DynamicObjects|Animals?)_", "Dynamic objects / animals"),
    (r"^(Tileable|Atlas|Overlay|Detail|Material_|Tilable)", "Shared tiling / overlay textures"),
    (r"^(Z1|Z2|LoginZone|PracticeZone|TreePlayground)", "Zone / terrain data"),
    (r"^(Sky|Cloud|sky_)", "Sky"),
    (r"^(Hud|Menu|UI|Window|Console|Character|Match|Store|Loading)", "UI"),
]


def categorize_asset(name):
    """Category + description for a non-text asset, from extension and name family."""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    cat, desc = ASSET_TYPES.get(ext, ("Other", f".{ext} asset"))
    family = next((label for pat, label in FAMILIES if re.search(pat, name, re.I)), None)
    lod = re.search(r"_LOD(\d)", name, re.I)
    bits = []
    if family:
        bits.append(family)
    if lod:
        bits.append(f"LOD{lod.group(1)} ({'highest detail' if lod.group(1) == '0' else 'lower detail'})")
    return {"category": cat, "description": desc, "summary": " · ".join(bits), "text_kind": "", "stats": {}, "family": family or ""}
