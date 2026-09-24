"""Build Skin Maker drafts into the local Z1BR game: the KotK depot client and the
launcher's server - plus a zip of everything needed to install them elsewhere.

How a KotK weapon skin is put together (decoded from the depot's own tables):

    AccountRecipe item (owned; FLAG_ACCOUNT_SCOPE=1)
      -> AcctItemConversions row: REWARD_ITEM_ID = the skin's Weapon item,
                                  REWARD_ITEM_MATERIAL_EFFECT_ID = its animated finish
      -> Weapon item: PARAM1 names the gun (AK-47 1405, AR-15 6, Riot Shotgun 1374, ...)
      -> its look: ReferenceData.DynamicAppearance, sent by the SERVER:
         ITEM_ID -> MODEL_ID (Models.txt) + SHADER_PARAMETER_GROUP_ID

So a custom skin needs, in the client, new item/conversion/image rows, its finish
definition, textures and its private model; and in the server, the same item and
conversion rows (it grants every AccountRecipe it reads) and an appearance entry.

Where the client finds a file (H1Z1.exe, decoded statically - no game launched):
  * 0x141372710 builds the pack path as "%s/%s" of PackFileDir (ClientConfig.ini:
    ".\\Resources\\Assets") and the group name, then "%s_%03d.pack" (0x1415796a0).
  * The first 256 packs are a numbered group: a name is looked up only in pack
    |hash(name)| % 256 - which is why the depot never stores a name twice.
  * Packs 256 and up join with index -1: searched for every name.
  * 0x141579e70 walks the packs in ascending order of a hash of their PATH
    (0x1415792e0, tree insert 0x14157d380, signed compare) and the first pack that
    holds the name wins.
  So an overlay replaces a table only if its path sorts before the table's own pack.
  Under the client's exact path, Assets_261.pack sorts before all six packs that
  hold the tables written here (015, 042, 055, 078, 138, 174); 256 does too but is taken
  by a terrain test pack. The loader stops at the third missing number, so 257-260
  are filled with tiny placeholder packs.

Nothing the game ships is changed: the overlay and placeholders are new files,
recorded in <data>/projects/z1br-skins-install.json so Uninstall removes exactly them.
"""
import datetime
import json
import os
import re
import shutil
import struct
import zipfile
from pathlib import Path

import pack1tool
import pack_slots
import z1br_patch
from skinmaker import RARITIES

OVERLAY_NUMBER = 261
PLACEHOLDER_NUMBERS = (257, 258, 259, 260)
PACK_DIR_PREFIX = '.\\Resources\\Assets/Assets_'     # exactly what the client hashes
# New ids start well above everything the depot ships (items reach ~4,000, models ~20,000)
# but stay modest: an engine may size a lookup array by the highest id it meets.
ID_BASE = {'item': 60000, 'image_set': 60000, 'image': 60000, 'conversion': 60000, 'model': 60000,
           'appearance': 60000, 'shader_group': 60000, 'group_mapping': 60000, 'string': 600000}
# Item names and descriptions live in the client's locale files (Global.Text.<id>), which no pack can
# carry. The launcher (launcher/locale_overlay.py) runs the client from a folder whose Locale has the
# stock strings plus data/custom/locale_strings.json; this range was checked free in every language.
STRING_LAST = 601999
# AcctItemConversionGroupMappings.txt is what puts a skin in the gear menu: the grid for a
# prototype (the AK's 2229, ...) lists the conversions whose input group holds that prototype
# (H1Z1.exe 0x141666790 reads the three AcctItemConversion* tables, 0x141666d50 keys each
# conversion by its input items, the grid asks 0x141665fa0 by prototype). Without a mapping
# row a custom skin is owned but never shown.
TABLES = ('ClientItemDefinitions.txt', 'AcctItemConversions.txt', 'AcctItemConversionGroupMappings.txt',
          'Images.txt', 'ImageSets.txt', 'ImageSetMappings.txt', 'Models.txt', 'ActorModelMaterialDefinitions.xml')
# Parameters the depot's Multiscroll takes (its three shipped definitions all list exactly these).
DEPOT_MULTISCROLL = ('patternTexture', 'maskSelector', 'brightness1', 'brightness2', 'tint1', 'tint2',
                     'textureRoll', 'meshSize', 'uvTiling', 'uvScroll', 'bloomReduction')
BLANK = {'', 'white.dds', 'white_square.dds', 'black.dds', 'grey.dds'}

# The gun a draft is for, from its model name or base item label -> KotK skin prototype item.
GUNS = [
    ('AK-47', r'ak-?47', '2229'), ('AR-15', r'm16|ar-?15', '10'),
    ('Riot Shotgun', r'pumpshotgun|riotshotgun|shotgun', '1374'), ('Sniper Rifle', r'm24|m40|sniper', '1373'),
    ('M1911A1', r'45auto|1911', '2'), ('Magnum', r'magnum|44magnum', '1718'), ('M9', r'(^|[^a-z0-9])m9',
    '1997'), ('R380', r'380', '1991'), ('Recurve Bow', r'bow', '1986'), ('Machete', r'machete', '83'),
    ('Combat Knife', r'combatknife|knife', '84'),
]


def path_key(path):
    """The client's pack-order key for a pack path (H1Z1.exe 0x1415792e0)."""
    def s32(v):
        v &= 0xFFFFFFFF
        return v - (1 << 32) if v & 0x80000000 else v
    r = 0
    for ch in path.encode('latin-1'):
        r = s32((r + (ch - 256 if ch > 127 else ch)) * 0x401)
        r = s32(r ^ (r >> 6))
    c = s32(r * 9)
    c = s32(c ^ (c >> 11))
    return s32(c * 0x8001)


def table_rows(text):
    lines = text.replace('\r', '').split('\n')
    head = [h.lstrip('#*') for h in lines[0].split('^')]
    return head, [dict(zip(head, l.split('^'))) for l in lines[1:] if l and not l.startswith('#')]


def row_line(head, row):
    return '^'.join(str(row.get(h, '')) for h in head)


def append_rows(text, lines):
    if not lines:
        return text
    nl = '\r\n' if '\r\n' in text else '\n'
    return text.rstrip('\r\n') + nl + nl.join(lines) + nl


class Z1BRBuild:
    def __init__(self, skins, bridge, data_root, hub_dir):
        self.skins, self.bridge = skins, bridge
        self.data = Path(data_root)
        self.hub = Path(hub_dir)
        self.out = self.data / 'build' / 'z1br'
        self.record = self.data / 'projects' / 'z1br-skins-install.json'
        self.server_dir = self.hub / 'launcher' / 'server'

    # ------------------------------------------------------------ inputs
    def depot(self):
        return self.skins.depot_for('studio2')

    def assets_dir(self):
        return Path(self.depot().packs.root)

    def names_reach_client(self):
        """Whether the client will get the skins' own names (locale_strings.json) - either the
        launcher starts it from a folder with them merged in, or they were merged into the depot's
        own Locale. Neither -> keep the template's NAME_ID, since a string id the client lacks
        shows a blank name, which is worse than the stock skin's name."""
        try:
            settings = json.loads((Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'z1br-launcher' /
                                   'settings.json').read_text(encoding='utf-8'))
            if settings.get('locale_overlay'):
                return True
        except (OSError, ValueError):
            pass
        try:
            import sys
            sys.path.insert(0, str(self.hub / 'launcher'))
            import locale_overlay
            # the launcher's locale_patch merges the installed locale_strings.json into the depot's
            # Locale at every launch (new ids included); any installed id reading back means it is on
            locale = self.assets_dir().parent.parent / 'Locale'
            installed = json.loads((self.server_dir / 'data' / 'custom' / 'locale_strings.json').read_text(encoding='utf-8-sig'))
            dir_bytes, dat_bytes = (locale / 'en_us_data.dir').read_bytes(), (locale / 'en_us_data.dat').read_bytes()
            return any(locale_overlay.lookup(dir_bytes, dat_bytes, int(i)) is not None
                       for i in list(installed)[:8] if str(i).isdigit())
        except (OSError, ValueError, ImportError):
            return False

    def gun_of(self, skin, weapons):
        words = ' '.join(str(x) for x in (skin.get('actor'), skin.get('source_catalogue_id'),
                                           (weapons.get(str(skin.get('base_item'))) or {}).get('label'),
                                           (skin.get('native_binding') or {}).get('sourceActor'))).lower()
        for label, pattern, prototype in GUNS:
            if re.search(pattern, words):
                return label, prototype
        return None, None

    # ------------------------------------------------------------ build
    def build(self, install=True, progress=lambda stage, f: None):
        started = datetime.datetime.now()
        progress('Building the skins (textures, finishes, models)', 0.05)
        steam = self.skins.build(install=False, bind_colours=True)
        files_dir = Path(steam['build_dir']) / 'files'
        progress('Reading the Z1BR client tables', 0.6)
        packs = self.depot().packs
        text = {name: packs.read(name).decode('latin-1') for name in TABLES}
        ih, items = table_rows(text['ClientItemDefinitions.txt'])
        ch, conversions = table_rows(text['AcctItemConversions.txt'])
        gh, group_maps = table_rows(text['AcctItemConversionGroupMappings.txt'])
        mh, models = table_rows(text['Models.txt'])
        by_item = {r['ID']: r for r in items}
        model_by_name = {r['MODEL_FILE_NAME'].lower(): r for r in models}
        maps_head, image_maps = table_rows(text['ImageSetMappings.txt'])
        appearance = self.server_appearance()
        look = {}
        for entry in appearance['ITEM_APPEARANCE_DEFINITIONS']:
            a = entry['ITEM_APPEARANCE_DATA']
            look.setdefault(str(a['ITEM_ID']), a)
        weapons = {str(w['item_id']): w for w in self.skins.weapons()}
        effects_xml = (files_dir / 'ActorModelMaterialDefinitions.xml').read_text(encoding='utf-8') \
            if (files_dir / 'ActorModelMaterialDefinitions.xml').exists() else ''
        project = self.skins.load_project()
        saved_ids = {s['id']: s.get('z1br') or {} for s in project['skins']}

        taken = {k: set() for k in ID_BASE}
        taken['item'] = {int(r['ID']) for r in items if r['ID'].isdigit()}
        taken['conversion'] = {int(r['ID']) for r in conversions if r['ID'].isdigit()}
        taken['model'] = {int(r['ID']) for r in models if r['ID'].isdigit()}
        taken['group_mapping'] = {int(r['ID']) for r in group_maps if r['ID'].isdigit()}
        # saved key -> id kind (a skin's weapon and recipe are both items, its name and text both strings)
        saved_kind = {'weapon': 'item', 'recipe': 'item', 'images': 'image', 'name_id': 'string',
                      'description_id': 'string', 'hud_image_set': 'image_set', 'hud_image': 'image'}
        for ids in saved_ids.values():
            for key, value in ids.items():
                kind = saved_kind.get(key, key)
                if kind in taken and isinstance(value, int):
                    taken[kind].add(value)
                elif kind in taken and isinstance(value, list):
                    taken[kind].update(v for v in value if isinstance(v, int))
        # ids handed out in this build: a duplicated draft carries its original's saved ids, and
        # keeping both would give two skins one conversion/item id - the copy gets fresh ones
        issued = {k: set() for k in ID_BASE}

        def alloc(kind, keep=None):
            if isinstance(keep, int) and keep >= ID_BASE[kind] and keep not in issued[kind]:
                taken[kind].add(keep)
                issued[kind].add(keep)
                return keep
            n = max([ID_BASE[kind] - 1, *[x for x in taken[kind] if x >= ID_BASE[kind]]]) + 1
            if kind == 'string' and n > STRING_LAST:
                raise ValueError(f'Out of locale string ids ({ID_BASE["string"]}-{STRING_LAST})')
            taken[kind].add(n)
            issued[kind].add(n)
            return n

        rows = {name: [] for name in TABLES}
        effects, server_items, server_conv, server_models, looks, groups = [], [], [], [], [], []
        assets, report, ids_out = {}, [], {}
        neutral_group = self.neutral_group(appearance)
        taken['shader_group'].add(neutral_group['id'])
        decal_groups, decal_textures, strings, bakes = [], set(), {}, []
        custom_names = self.names_reach_client()
        for s in steam['skins']:
            skin = next((x for x in project['skins'] if x.get('name') == s['name'] and
                         (x.get('item_id') == s.get('item_id'))), None) or {}
            label, prototype = self.gun_of({**skin, **s, 'actor': s.get('actor') or skin.get('actor')}, weapons)
            entry = {'name': s['name'], 'gun': label, 'notes': []}
            report.append(entry)
            if not prototype:
                entry['skipped'] = 'not a gun the Z1BR gear menu skins (no KotK skin prototype matches its model)'
                continue
            param = by_item[prototype]['PARAM1']
            template = next((c for c in conversions if by_item.get(c['REWARD_ITEM_ID'], {}).get('PARAM1') == param and
                             by_item.get(c['REWARD_ITEM_ID'], {}).get('CODE_FACTORY_NAME') == 'Weapon' and
                             by_item.get(c['ACCOUNT_ITEM_ID'], {}).get('CODE_FACTORY_NAME') == 'AccountRecipe'), None)
            if not template:
                entry['skipped'] = f'the Z1BR client has no {label} skin to copy the item rows from'
                continue
            keep = saved_ids.get(skin.get('id'), {})
            weapon_id, recipe_id = alloc('item', keep.get('weapon')), alloc('item', keep.get('recipe'))
            conv_id = alloc('conversion', keep.get('conversion'))
            set_id = alloc('image_set', keep.get('image_set'))
            # the finish: the depot's Multiscroll parameter set
            effect_id, effect_note = self.depot_effect(effects_xml, s, effects)
            if effect_note:
                entry['notes'].append(effect_note)
            if s.get('region_effects'):
                entry['notes'].append('Part colours kept as separate colour effects are not carried: a KotK skin takes '
                                      'one finish. Bake the colours (texture layers) to ship them to Z1BR.')
            # model: the private model the build made, or the gun's own
            model_name = self.private_model(s, files_dir)
            stock = look.get(template['REWARD_ITEM_ID'])
            if model_name:
                model_id = alloc('model', keep.get('model'))
                base_row = model_by_name.get(str(stock and self.model_file(models, stock['MODEL_ID'])).lower()) \
                    or next(iter(model_by_name.values()))
                row = dict(base_row, ID=str(model_id), MODEL_FILE_NAME=model_name)
                if 'DESCRIPTION' in row:
                    row['DESCRIPTION'] = s['name']
                rows['Models.txt'].append(row_line(mh, row))
                server_models.append(row)
                entry['model'] = model_name
            else:
                model_id = stock['MODEL_ID'] if stock else None
                entry['notes'].append('No baked colours in this draft: it shows the gun\'s own colours with the finish.')
            if model_id is None:
                entry['skipped'] = f'no model to show it on: the server has no appearance for {label} skins'
                continue
            # its own name and description (the template's NAME_ID would show a stock skin's name)
            name_id, text_id = alloc('string', keep.get('name_id')), alloc('string', keep.get('description_id'))
            display = self.display_name(s['name'], label)
            strings[str(name_id)] = display
            # the item card: KotK ends a skin's description with where it came from, exactly so
            source = (s.get('source_text') or skin.get('source_text') or '').strip()
            strings[str(text_id)] = f'A custom {label} skin made with the H1Z1 Dev Hub.' + (
                f'<br><br>Obtained from: {source}' if source else '')
            if source and not custom_names:
                entry['notes'].append(f'"Obtained from: {source}" needs the Z1BR client\'s Locale too; not shown yet.')
            named = {'NAME_ID': str(name_id), 'DESCRIPTION_ID': str(text_id)} if custom_names else {}
            entry['display_name'] = display if custom_names else None
            if not custom_names:
                entry['notes'].append(f'Shows the name of the Z1BR skin it was copied from: its own name '
                                      f'("{display}") needs the Z1BR client\'s Locale to carry it.')
            # rows, cloned from the depot's own skin for this gun
            weapon = dict(by_item[template['REWARD_ITEM_ID']], ID=str(weapon_id), IMAGE_SET_ID=str(set_id),
                          **{k: v for k, v in named.items() if k in ih})
            recipe = dict(by_item[template['ACCOUNT_ITEM_ID']], ID=str(recipe_id), IMAGE_SET_ID=str(set_id),
                          **{k: v for k, v in named.items() if k in ih})
            # rarity lives on the recipe (itemrarity.txt: 5 green .. 8 gold); the gear menu colours by it
            rarity = s.get('rarity_id') or RARITIES.get(skin.get('rarity'))
            if rarity:
                recipe['RARITY'] = str(rarity)
                entry['rarity'] = rarity
            # kill-feed icon: the weapon's HUD image set (HUD_IMAGE_SET_ID)
            killfeed = s.get('killfeed_file')
            hud_set = hud_image = None
            if killfeed and (files_dir / killfeed).exists():
                hud_set, hud_image = alloc('image_set', keep.get('hud_image_set')), alloc('image', keep.get('hud_image'))
                rows['Images.txt'].append(f'{hud_image}^{killfeed}^0^')
                rows['ImageSetMappings.txt'] += [f'{hud_set}^{t}^{hud_image}^' for t in ('4', '5', '6', '7')]
                rows['ImageSets.txt'].append(f'{hud_set}^Custom.{re.sub(r"[^A-Za-z0-9]+", "", s["name"]) or weapon_id}.KillFeed^')
                weapon['HUD_IMAGE_SET_ID'] = str(hud_set)
                entry['notes'].append('Kill-feed icon set as the weapon\'s HUD image set; the local server does not '
                                      'send kill-feed messages yet, so it is not seen in game.')
            if s.get('source_file'):
                entry['notes'].append('Source picture packed as ' + s['source_file'] + '; the "Found in" panel\'s link '
                                      'to it is not decoded yet (it is not in the client tables).')
            conv = dict(template, ID=str(conv_id), ACCOUNT_ITEM_ID=str(recipe_id), REWARD_ITEM_ID=str(weapon_id),
                        REWARD_SET_ID='0', REWARD_ITEM_MATERIAL_EFFECT_ID=str(effect_id or 0))
            rows['ClientItemDefinitions.txt'] += [row_line(ih, weapon), row_line(ih, recipe)]
            rows['AcctItemConversions.txt'].append(row_line(ch, conv))
            # the gear-menu grid it shows in: the template's input groups (the gun's prototype)
            mapped = [dict(m, ID=str(alloc('group_mapping')), CONVERSION_ID=str(conv_id))
                      for m in group_maps if m['CONVERSION_ID'] == template['ID']]
            if not mapped:
                entry['notes'].append(f'{label} skin {template["ACCOUNT_ITEM_ID"]} has no input group: '
                                      'the gear menu will not list this skin')
            rows['AcctItemConversionGroupMappings.txt'] += [row_line(gh, m) for m in mapped]
            server_items += [weapon, recipe]
            server_conv.append(conv)
            # icon
            image_ids = []
            template_types = [m['IMAGE_TYPE'] for m in image_maps if m['IMAGE_SET_ID'] == by_item[template['REWARD_ITEM_ID']]['IMAGE_SET_ID']] or ['1']
            for n, icon in enumerate(((s.get('icon_files') or []) + [s.get('icon_file')] if s.get('icon_file') else
                                      (s.get('icon_files') or []))[:1]):
                if (files_dir / icon).exists():
                    kept = (keep.get('images') or [])
                    image_id = alloc('image', kept[n] if n < len(kept) else None)
                    image_ids.append(image_id)
                    rows['Images.txt'].append(f'{image_id}^{icon}^0^')
                    for image_type in template_types:
                        rows['ImageSetMappings.txt'].append(f'{set_id}^{image_type}^{image_id}^')
            if not image_ids:
                # A draft with no client item of its own (a console-depot or transferred model) gets no
                # icon from the Steam build, and an image set with no picture draws the client's default
                # (a syringe). Use the skin's source icon, else the icon of the depot skin it was copied from.
                icon = skin.get('source_icon')
                if icon and not packs.find(icon):
                    try:
                        assets[icon] = self.bridge.studio().packs.read(icon)
                    except ValueError:
                        icon = None
                if icon:
                    kept = keep.get('images') or []
                    image_id = alloc('image', kept[0] if kept else None)
                    image_ids.append(image_id)
                    rows['Images.txt'].append(f'{image_id}^{icon}^0^')
                    for image_type in template_types:
                        rows['ImageSetMappings.txt'].append(f'{set_id}^{image_type}^{image_id}^')
                else:
                    stock_set = by_item[template['REWARD_ITEM_ID']]['IMAGE_SET_ID']
                    rows['ImageSetMappings.txt'] += [f'{set_id}^{m["IMAGE_TYPE"]}^{m["IMAGE_ID"]}^'
                                                     for m in image_maps if m['IMAGE_SET_ID'] == stock_set]
                    entry['notes'].append('No icon of its own: it shows the icon of the Z1BR skin it was copied from.')
            rows['ImageSets.txt'].append(f'{set_id}^Custom.{re.sub(r"[^A-Za-z0-9]+", "", s["name"]) or weapon_id}^')
            # the server's look for it: the model, and a neutral shader group over it - or, for a
            # logo the game projects through the model (Unicorn, Ninja, Mr Grimmz), a group of its
            # own carrying the refitted decal, so the game draws it on both sides, mirrored
            # This client's Character.dx11efb has no planar decal (no DecalTintUsePlanar*/ModelSize):
            # its decals live in UV space only, so a projected logo is baked into the colour map
            # below instead of being sent as shader parameters it would ignore.
            group_id, overlay = neutral_group['id'], skin.get('decal_overlay') or s.get('decal_overlay')
            if overlay and overlay.get('texture') and overlay.get('parameters'):
                bakes.append((skin, entry))
            for gender in (1, 2):
                look_id = alloc('appearance', None)
                looks.append({'ID': look_id, 'ITEM_APPEARANCE_DATA': {
                    'ID': look_id, 'ITEM_ID': weapon_id, 'MODEL_ID': int(model_id), 'GENDER_ID': gender,
                    'SHADER_PARAMETER_GROUP_ID': group_id}})
            ids_out[skin.get('id') or s['name']] = {'weapon': weapon_id, 'recipe': recipe_id, 'conversion': conv_id,
                                                    'image_set': set_id, 'images': image_ids,
                                                    'model': model_id if model_name else None,
                                                    'shader_group': group_id if group_id != neutral_group['id'] else None,
                                                    'name_id': name_id, 'description_id': text_id,
                                                    'hud_image_set': hud_set, 'hud_image': hud_image}
            entry.update(recipe=recipe_id, weapon=weapon_id, effect=effect_id, model_id=model_id,
                         copied_from=f'{template["ACCOUNT_ITEM_ID"]} -> {template["REWARD_ITEM_ID"]}')
        built = [e for e in report if 'recipe' in e]
        if not built:
            raise ValueError('None of the drafts could be built for Z1BR: ' +
                             '; '.join(f'{e["name"]}: {e.get("skipped")}' for e in report[:6]))
        groups = ([neutral_group['definition']] if neutral_group['new'] else []) + decal_groups
        progress('Writing the Z1BR overlay pack', 0.72)
        # tables: the depot's own text with our rows appended
        tables = {}
        for name, new in rows.items():
            if name != 'ActorModelMaterialDefinitions.xml' and new:
                tables[name] = append_rows(text[name], new)
        if effects:
            tables['ActorModelMaterialDefinitions.xml'] = text['ActorModelMaterialDefinitions.xml'].replace(
                '</Definitions>', '\n'.join(effects) + '\n</Definitions>')
        # assets: every non-table file the Steam build made, plus finish textures the depot lacks
        for path in files_dir.iterdir():
            if path.is_file() and path.name not in TABLES and path.suffix.lower() in (
                    '.dds', '.adr', '.dme', '.dma', '.cdt', '.apx', '.mrn', '.xml'):
                assets[path.name] = path.read_bytes()
        client = self.bridge.studio().packs
        for texture in sorted(set(re.findall(r'value="([^"]+\.dds)"', '\n'.join(effects))) | decal_textures):
            if texture.lower() in BLANK or texture in assets or packs.find(texture):
                continue
            try:
                assets[texture] = client.read(texture)
            except ValueError:
                pass
        for skin, entry in bakes:
            progress(f'Baking the logo of {skin.get("name")} into its colour map', 0.74)
            try:
                baked = self.bake_planar_decal(skin, assets)
                entry['notes'].append(f'Logo baked into {baked}: this client has no planar decal, so the logo '
                                      'is part of the colour map (one clean logo; mirrored on the far side '
                                      'where both sides share texels, as in game).' if baked else
                                      'Logo not baked: the draft has no colour map of its own to carry it.')
            except (ValueError, KeyError, OSError) as error:
                entry['notes'].append(f'Logo not baked: {error}')
        files = {**{n: t.encode('latin-1', 'replace') for n, t in tables.items()}, **assets}
        # the skin models in the form the Z1BR client loads (see z1br_patch): rebuilt on the
        # depot's own ADRs, with its sockets and first-person mapping, finish textures present
        def stock_read(name):
            try:
                return packs.read(name) if packs.find(name) else None
            except ValueError:
                return None
        model_patch = z1br_patch.patch(files, stock_read, log=lambda line: progress(line, 0.7))
        for entry in report:
            prefix = z1br_patch.split(str(entry.get('model') or ''))
            if prefix and model_patch.get(prefix[0]):
                entry['notes'].extend(model_patch[prefix[0]])
        server = self.server_files(ih, ch, mh, server_items, server_conv, server_models, looks, groups, strings)
        self.out.mkdir(parents=True, exist_ok=True)
        pack_path = self.out / f'Assets_{OVERLAY_NUMBER:03d}.pack'
        # no shared bytes between entries: the client crashes at start-up on them (pack1tool.write_archive)
        size = pack1tool.write_archive(pack_path, sorted(files.items()))
        self.verify(pack_path, files)
        placeholders = {n: self.out / f'Assets_{n:03d}.pack' for n in PLACEHOLDER_NUMBERS}
        for n, path in placeholders.items():
            pack1tool.write_archive(path, [(f'z1br_pack_slot_{n}.txt',
                                            b'Placeholder so the client keeps loading packs up to Assets_261.\n')])
        for n, data in server.items():
            (self.out / 'server' / n).parent.mkdir(parents=True, exist_ok=True)
            (self.out / 'server' / n).write_bytes(data)
        # remember the ids so a rebuild keeps them - equipped skins are saved by id
        with self.skins.lock:
            project = self.skins.load_project(pixels=True)
            for skin in project['skins']:
                if skin['id'] in ids_out:
                    skin['z1br'] = ids_out[skin['id']]
            self.skins.save_project(project)
        result = {'pack': str(pack_path), 'bytes': size, 'files': len(files), 'skins': report,
                  'built': len(built), 'skipped': [e for e in report if 'skipped' in e],
                  'installed': None, 'seconds': None}
        if install:
            progress('Installing into the Z1BR client and server', 0.85)
            result['installed'] = self.install(pack_path, placeholders, server)
        progress('Packing the zip', 0.92)
        # loose copies in the kit: what the build made, not the stock files it copied under private names
        stock_copies = {f['output'] for s in steam['skins'] for f in ((s.get('native_import') or {}).get('files') or [])
                        if f.get('preservedBytes')}
        loose = {n: d for n, d in assets.items() if n not in stock_copies and n.lower().endswith('.dds')}
        result['zip'] = str(self.make_zip(pack_path, placeholders, tables, loose, server, result))
        result['seconds'] = round((datetime.datetime.now() - started).total_seconds(), 1)
        (self.out / 'build-report.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
        return result

    # ------------------------------------------------------------ pieces
    def server_appearance(self):
        path = Path(self.bridge.server_data) / 'sampleData' / 'dynamicappearance.json'
        return json.loads(path.read_text(encoding='utf-8-sig'))

    @staticmethod
    def model_file(models, model_id):
        return next((r['MODEL_FILE_NAME'] for r in models if r['ID'] == str(model_id)), '')

    # Base tint ramps that change nothing: a quadratic ramp through 0, 0.5, 1 is the identity.
    IDENTITY_RAMP = {'Shadow': (0.0, 0.0, 0.0, 0.5), 'Midtone': (0.5, 0.5, 0.5, 0.5), 'Highlight': (1.0, 1.0, 1.0, 0.5)}

    def neutral_group(self, appearance):
        """A shader parameter group that leaves a model's own colours alone.

        A custom skin's private model carries its colours in its own (baked) colour
        map; the shader group the game lays over it must not recolour that. The
        plain AK-47's group 71 has the full parameter set but tints metal near-black
        and wood tan, so its base tint ramps are replaced by the identity and every
        pattern, tiling and decal layer stays off."""
        from copy import deepcopy
        gid = ID_BASE['shader_group']
        params, dropped = [], []
        try:
            known = self.shader_semantics()
        except (ValueError, KeyError, OSError):
            known = None
        if not known:       # shader unreadable: send the full set rather than an empty group
            known = type('Every', (), {'__contains__': lambda self, item: True})()
        for r in appearance['SHADER_PARAMETER_DEFINITIONS']:
            if int(r['ID']) != 71:
                continue
            row = deepcopy(r)
            row['ID'] = gid
            data = row['SHADER_PARAMETER_DATA']
            semantic = data['SEMANTIC']
            for shade, value in self.IDENTITY_RAMP.items():
                if semantic in (f'BaseTint{shade}A', f'BaseTint{shade}B'):
                    data.update(FLOAT1_DEFAULT=value[0], FLOAT2_DEFAULT=value[1], FLOAT3_DEFAULT=value[2],
                                FLOAT4_DEFAULT=value[3])
            if semantic.startswith('Show') or semantic in ('UseSecondPattern', 'UsePaintLayerWear'):
                data['BOOLEAN_DEFAULT'] = False
            if semantic not in known:
                dropped.append(semantic)       # not in this client's Character.dx11efb
                continue
            params.append(row)
        if not params:
            raise ValueError('The server\'s appearance data has no plain AK-47 shader group (71) to build a neutral one from')
        return {'id': gid, 'new': True, 'dropped': dropped,
                'definition': {'group': gid, 'parameters': params, 'semantics': None}}

    def shader_semantics(self):
        """Every parameter name the depot's Character.dx11efb knows. A shader-group row for any
        other semantic (planar decals, pattern scale/rotation: newer builds only) renders as default."""
        if getattr(self, '_semantics', None) is None:
            blob = self.depot().packs.read('character.dx11efb')
            self._semantics = {m.group(0).decode('latin-1') for m in re.finditer(rb'[A-Za-z_][A-Za-z0-9_]{3,63}', blob)}
        return self._semantics

    def bake_planar_decal(self, skin, assets):
        """Bake a transferred planar logo into the Z1BR copy of the draft's colour map.

        The Steam pack2 keeps the logo live (that client projects it); only this build's
        copy of the texture changes. Faces on the logo's readable side own the texels the
        two sides share (tint_projection.project_layers prefer_readable)."""
        import base64
        from asset_studio.appearance import tinted_decal
        from asset_studio.textures import decode_dds
        from asset_studio.tint_projection import project_layers
        from skinmaker import encode_dxt5
        overlay, name = skin.get('decal_overlay') or {}, skin.get('base_color')
        texture = next((t for t in skin.get('custom_textures') or [] if t.get('name') == name), None)
        if not name or not texture or name not in assets:
            return None
        raw = base64.b64decode(texture['rgba']) if texture.get('rgba') else self.skins.read_pixels(texture['rgba_id'])
        width, height = int(texture['w']), int(texture['h'])
        if len(raw) != width*height*4:
            raise ValueError(f'{name}: stored pixels do not match its size')
        target = (skin.get('transfer') or {}).get('targetActor') or skin.get('actor')
        _, _, model, _ = self.skins.studio_for_source(skin.get('actor_source') or 'client').model(target)
        params = overlay['parameters']
        decal = tinted_decal(decode_dds(self.bridge.studio().packs.read(overlay['texture']), maximum=1024), params)
        out = bytearray(raw)
        for mesh in model.meshes:
            placed = project_layers(mesh, {'DecalTint': decal}, params, width, height, prefer_readable=True).get('DecalTint')
            if not placed:
                continue
            layer = placed[2]
            for at in range(0, width*height*4, 4):
                alpha = layer[at+3]
                if alpha:
                    f = alpha/255
                    for c in range(3):
                        out[at+c] = round(out[at+c]*(1-f) + layer[at+c]*f)
        assets[name] = encode_dxt5(width, height, out, mips=True)
        return name

    DECAL_FIELDS = ('FLOAT1_DEFAULT', 'FLOAT2_DEFAULT', 'FLOAT3_DEFAULT', 'FLOAT4_DEFAULT', 'BOOLEAN_DEFAULT')

    def decal_group(self, neutral, group_id, overlay):
        """The neutral group with the transfer's refitted planar decal switched on.

        The depot's group 71 carries every DecalTint semantic (texture, tint ramp,
        translation, scale, rotation, model size, planar axis), so the fitted values
        the transfer wrote (skin_transfer.fit_planar_decal) drop straight in."""
        from copy import deepcopy
        fitted = overlay['parameters']
        params = []
        for r in neutral['definition']['parameters']:
            row = deepcopy(r)
            row['ID'] = group_id
            data = row['SHADER_PARAMETER_DATA']
            semantic = data['SEMANTIC']
            source = fitted.get(semantic) or {}
            for field in self.DECAL_FIELDS:
                if field in source:
                    data[field] = source[field]
            if semantic == 'DecalTint':
                data['TEXTURE_DEFAULT'] = overlay['texture']
            if semantic == 'ShowDecalTint':
                data['BOOLEAN_DEFAULT'] = True
            params.append(row)
        return {'group': group_id, 'parameters': params, 'semantics': None}

    def depot_effect(self, xml, s, effects):
        """The draft's finish as a definition the depot's older Multiscroll reads."""
        name = s.get('material_effect_name')
        if not name:
            return None, None
        m = re.search(r'<EffectDefinition name="' + re.escape(name) + r'" id="(\d+)"([^>]*)>(.*?)</EffectDefinition>', xml, re.S)
        if not m:
            return None, 'Its finish definition was not in the build.'
        params = dict(re.findall(r'<Parameter name="([^"]+)" type="[^"]+" value="([^"]*)"', m.group(3)))
        types = dict(re.findall(r'<Parameter name="([^"]+)" type="([^"]+)"', m.group(3)))
        effect_type = re.search(r'EffectName="([^"]+)"', m.group(2))
        if not effect_type or effect_type.group(1) != 'Multiscroll':
            return None, f'Its finish type {effect_type and effect_type.group(1)} is not one the Z1BR client has.'
        dropped = [k for k in ('patternTexture2', 'maskTexture', 'flowTexture') if params.get(k, '').lower() not in BLANK]
        if params.get('patternTexture', '').lower() in BLANK and params.get('patternTexture2', '').lower() not in BLANK:
            params['patternTexture'] = params['patternTexture2']
            dropped = [d for d in dropped if d != 'patternTexture2']
        out = [f'\t\t<Parameter name="{k}" type="{types.get(k, "float")}" value="{params[k]}"/>'
               for k in DEPOT_MULTISCROLL if k in params]
        effects.append(f'\t<EffectDefinition name="{name}" id="{m.group(1)}" loadType="0" EffectName="Multiscroll" '
                       f'fadeInTime="0.000000" fadeOutTime="0.000000" hideBaseModel="0" reverseTransition="0" '
                       f'parityWithParent="0">\n' + '\n'.join(out) + '\n\t</EffectDefinition>')
        note = None
        if dropped:
            note = ('The Z1BR client\'s Multiscroll is an older version with one pattern and no mask or flow '
                    f'map: {", ".join(dropped)} could not be carried; the finish plays its first pattern '
                    'with both tints and its own motion.')
        return int(m.group(1)), note

    def private_model(self, s, files_dir):
        """The third-person model the build copied for this skin, if it made one."""
        actors = ((s.get('native_import') or {}).get('actors') or {})
        for source, private in actors.items():
            if re.search(r'_3p\.adr$', source, re.I) and (files_dir / private).exists():
                return private
        private = (s.get('native_import') or {}).get('actor') or ''
        return private if private and (files_dir / private).exists() and not re.search(r'onground', private, re.I) else None

    @staticmethod
    def display_name(name, gun):
        """The name the gear menu shows. A transfer names its draft '<source> · <variant> on <Model_3P>';
        the menu gets '<source> (<gun>)' instead of the model file name."""
        base, _, rest = name.partition(' · ')
        if rest and re.search(r'\bon \w+_\w+', rest):
            copy = re.search(r'\s(copy(?:\s*\d+)?)$', rest, re.I)
            name = (base if gun and gun.lower() in base.lower() else f'{base} ({gun})') + (f' {copy.group(1)}' if copy else '')
        return re.sub(r'\s+', ' ', name).strip()[:80] or 'Custom skin'

    def server_files(self, ih, ch, mh, items, conversions, models, looks, groups, strings=None):
        """What the launcher's server reads beside its own copies of the client tables."""
        def table(head, rows):
            return ('#*' + '^'.join(head) + '\r\n' + ''.join(row_line(head, r) + '\r\n' for r in rows)).encode('latin-1', 'replace')
        appearance = {'ITEM_APPEARANCE_DEFINITIONS': looks,
                      'SHADER_SEMANTIC_DEFINITIONS': [g['semantics'] for g in groups if g.get('semantics')],
                      'SHADER_PARAMETER_DEFINITIONS': [p for g in groups for p in g['parameters']]}
        return {'data/custom/ClientItemDefinitions.txt': table(ih, items),
                'data/custom/AcctItemConversions.txt': table(ch, conversions),
                'data/custom/Models.txt': table(mh, models),
                'data/custom/dynamicappearance.json': json.dumps(appearance, indent=1).encode('utf-8'),
                # the skins' names, for the launcher's locale folder (launcher/locale_overlay.py)
                'data/custom/locale_strings.json': json.dumps(strings or {}, indent=1, ensure_ascii=False).encode('utf-8'),
                'data/custom/README.txt': (
                    'Skins built by the H1Z1 Dev Hub for this server. protocol1087.js and zoneserver.js merge\r\n'
                    'these rows with data/client and h1z1-server\'s dynamic appearance at start-up.\r\n'
                    'Delete this folder to take them out again.\r\n').encode('utf-8')}

    @staticmethod
    def verify(pack_path, files):
        index = {e['name']: e for e in pack1tool.read_archive(str(pack_path))['entries']}
        with open(pack_path, 'rb') as handle:
            for name, data in files.items():
                if pack1tool.read_asset(handle, index[name]) != data:
                    raise ValueError(f'{name} did not read back from the pack intact')

    def load_record(self):
        try:
            return json.loads(self.record.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return {'client': [], 'server': []}

    def install(self, pack_path, placeholders, server):
        assets = self.assets_dir()
        record = self.load_record()
        ours = {str(Path(p)).lower() for p in record.get('client', [])}
        written_client, written_server = [], []
        pairs = [(pack_path, assets / pack_path.name)] + [(p, assets / p.name) for p in placeholders.values()]
        for _, dest in pairs:       # check them all before writing any
            # placeholders are shared with the other overlays (pack_slots.py): any tool may rewrite one
            if dest.exists() and str(dest).lower() not in ours and not pack_slots.is_placeholder(dest):
                raise ValueError(f'{dest} exists and was not written by the dev hub\'s Z1BR skin build; not overwriting it')
        for path, dest in pairs:
            shutil.copyfile(path, dest)
            written_client.append(str(dest))
        for rel, data in server.items():
            dest = self.server_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            written_server.append(str(dest))
        record = {'client': sorted(set(record.get('client', [])) | set(written_client)),
                  'server': sorted(set(record.get('server', [])) | set(written_server)),
                  'installed_at': datetime.datetime.now().isoformat(timespec='seconds'),
                  'overlay_order_check': self.order_check()}
        self.record.parent.mkdir(parents=True, exist_ok=True)
        self.record.write_text(json.dumps(record, indent=1), encoding='utf-8')
        return {'client': written_client, 'server': written_server,
                'restart': 'Restart the Z1BR launcher\'s servers so they read the new skins.'}

    def uninstall(self):
        record = self.load_record()
        removed = []
        for path in record.get('client', []) + record.get('server', []):
            p = Path(path)
            if p.is_file():
                p.unlink()
                removed.append(path)
        self.record.unlink(missing_ok=True)
        # another overlay above 261 (the Christmas pack, 287) still needs the numbers below it
        pack_slots.repair(self.assets_dir())
        return removed

    @staticmethod
    def order_check():
        own = {n: path_key(f'{PACK_DIR_PREFIX}{n:03d}.pack') for n in (15, 42, 55, 78, 138, 174)}
        overlay = path_key(f'{PACK_DIR_PREFIX}{OVERLAY_NUMBER:03d}.pack')
        return {'overlay_key': overlay, 'table_pack_keys': own, 'overlay_searched_first': all(overlay < k for k in own.values())}

    def make_zip(self, pack_path, placeholders, tables, assets, server, result):
        stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M')
        path = self.out / f'Z1BR-custom-skins-{stamp}.zip'
        for old in self.out.glob('Z1BR-custom-skins-*.zip'):
            old.unlink()
        readme = self.readme(result)
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            z.writestr('README.txt', readme)
            z.write(pack_path, f'client/Resources/Assets/{pack_path.name}')
            for p in placeholders.values():
                z.write(p, f'client/Resources/Assets/{p.name}')
            for rel, data in server.items():
                z.writestr(f'server/{rel}', data)
            for name, data in tables.items():
                z.writestr(f'loose/tables/{name}', data.encode('latin-1', 'replace'))
            for name, data in assets.items():
                z.writestr(f'loose/assets/{name}', data)
            z.writestr('build-report.json', json.dumps(result, indent=1))
        return path

    @staticmethod
    def readme(result):
        lines = [
            'H1Z1 Dev Hub - custom skins for Z1BR (KotK depot client + local server)',
            f'Built {datetime.datetime.now():%Y-%m-%d %H:%M}: {result["built"]} skin(s).', '',
            'INSTALL',
            '  1. Copy client/Resources/Assets/*.pack into the client\'s Resources\\Assets folder',
            '     (…\\steamapps\\content\\app_433850\\depot_433851\\Resources\\Assets).',
            '     Assets_261.pack holds the skins; Assets_257-260 are small placeholders the',
            '     client needs to keep loading up to 261. No game file is replaced.',
            '  2. Copy server/data/custom into the launcher server folder (launcher\\server\\data\\custom).',
            '  3. Restart the Z1BR launcher\'s servers. Your new skins are in the gear menu under their gun.', '',
            'REMOVE: delete Assets_257.pack .. Assets_261.pack and launcher\\server\\data\\custom.', '',
            'loose/ has the tables and every texture this build made (paint, layers, baked colours, finish',
            'masks, icons) as plain files. Unchanged game textures copied under private names are only in the pack.', '',
            'SKINS']
        for e in result['skins']:
            if 'recipe' in e:
                lines.append(f'  {e["name"]} ({e["gun"]}): skin item {e["recipe"]} -> weapon {e["weapon"]}'
                             + (f', finish {e["effect"]}' if e.get('effect') else ''))
                lines += [f'      note: {n}' for n in e['notes']]
            else:
                lines.append(f'  {e["name"]}: not built - {e.get("skipped")}')
        lines += ['', 'KNOWN LIMITS',
                  '  - Names: each skin\'s name is in server/data/custom/locale_strings.json. The Z1BR launcher',
                  '    adds them to a copy of the client\'s Locale folder at launch; a client started any other',
                  '    way shows blank names for these skins.',
                  '  - Not yet seen in game: built and checked offline (tables, pack read-back, load order',
                  '    decoded from H1Z1.exe), but not launched.']
        return '\r\n'.join(lines) + '\r\n'
