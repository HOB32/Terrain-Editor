"""Z1BR (new) skin catalogue: every custom skin sorted by status and category.

Writes z1br_new/skins/ (generated, rebuilt each time - edit the library, not this tree):

  skins/
    SKINS.md                     table of every skin, by status then category
    catalog.json                 the same data, read by the Dev Hub "Z1BR skins" page
    Created/<Category>/<Skin>/   our skins added to the game as NEW items
    Fixed/<Category>/<Skin>/     our skins that repaint an EXISTING in-game skin (same item)
    Hub only/<Category>/<Skin>/  drafts in the Dev Hub that are not in the game yet, and why
      icon.png                   the in-game icon (created skins; a fix keeps the original icon)
      info.json                  ids, model, colour group, effect, what it fixes, library key

Status and category come from the last client build (PreviewAssets/preview-model-manifest.json),
which knows each skin's real menu category (its prototype item), with the library's own record
as the fallback before the first build. Category = the customise-menu family: the gun for
weapons (AR-15, AK-47, Magnum...), the equipment slot for gear (Head, Chest, Back...).

  python z1br_new/skin_catalog.py            regenerate the tree
  python z1br_new/skin_catalog.py --json     print the catalogue instead
"""
import argparse
import json
import os
import re
import shutil
import time
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
HUB = HERE.parent
SERVER = HERE / 'server'
LIBRARY = SERVER / 'custom-skins'
OUT = HERE / 'skins'
STATUSES = ('Created', 'Fixed', 'Hub only')
MARKER = '.generated-by-skin_catalog'
sys.path.insert(0, str(HUB))

# EquipmentSlotDefinitions ids -> menu words, for gear prototypes.
GEAR_SLOTS = {1: 'Head', 2: 'Hands', 3: 'Chest', 4: 'Legs', 5: 'Feet', 10: 'Back', 27: 'Hair',
              28: 'Face', 29: 'Eyes', 95: 'Body Armor', 11: 'Belt'}
# Actor name -> category, used only when there is no build to ask (or for hub drafts).
ACTOR_CATEGORIES = [(r'ak47', 'AK-47'), (r'ar15|m16a4|usaar', 'AR-15'), (r'magnum', 'Magnum'),
                    (r'shotgun', 'Shotgun'), (r'm40|m24|sniper', 'Sniper Rifle'), (r'm9|1911|45auto|pistol', 'Pistol'),
                    (r'crossbow|bow', 'Bow'), (r'mp7|mk46|smg', 'Automatic'),
                    (r'head_(helmet|mask|hat)|helmet', 'Head'), (r'chest|shirt|hoodie|jacket|vest', 'Chest'),
                    (r'legs|pants|shorts', 'Legs'), (r'backpack|back_', 'Back'), (r'face|shemagh|glasses|goggle', 'Face'),
                    (r'hands|gloves', 'Hands'), (r'feet|boots|shoes', 'Feet')]
WEAPON_WORDS = {'AK-47', 'AR-15', 'Magnum', 'Shotgun', 'Sniper Rifle', 'Pistol', 'Bow', 'Automatic'}


def client_root():
    if os.environ.get('Z1BR_CLIENT'):
        return Path(os.environ['Z1BR_CLIENT'])
    return Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'), 'z1br-new', 'client')


def data_root():
    try:
        return Path((Path(os.environ['LOCALAPPDATA']) / 'h1z1-devhub' / 'data-root.txt').read_text().strip())
    except (OSError, KeyError):
        return Path.home() / 'h1z1-devhub-data'


class Client:
    """Item rows and English names of the built client, if there is one."""

    def __init__(self, root):
        self.items, self.names, self.manifest = {}, {}, {}
        overlay = root / 'PreviewAssets'
        try:
            self.manifest = json.loads((overlay / 'preview-model-manifest.json').read_text())
        except (OSError, ValueError):
            return
        import runpy
        pack = runpy.run_path(str(SERVER / 'patch-preview-assets.py'))
        data = overlay / 'data_x64_0.pack2'
        rows = {r[0]: r for r in pack['index'](data)[1]}
        raw = pack['decode'](pack['stored'](data, rows[pack['name_hash']('ClientItemDefinitions.txt')]))
        self.items = {int(r['ID']): r for r in pack['table'](raw)[2]}
        from asset_studio.localization import lookup2
        self._lookup2 = lookup2
        try:
            text = (root / 'Locale' / 'en_us_data.dat').read_bytes()[3:].decode('utf8', 'replace')
        except OSError:
            text = ''
        for line in text.split('\r\n'):
            parts = line.split('\t', 2)
            if len(parts) == 3 and parts[0].isdigit():
                self.names[int(parts[0])] = parts[2]

    def name(self, item):
        row = self.items.get(int(item or 0))
        if not row or not self.names:
            return None
        return self.names.get(self._lookup2('Global.Text.' + row['NAME_ID']))

    def category(self, prototype):
        """The customise-menu family of a prototype item: its gun, or its equipment slot."""
        row = self.items.get(int(prototype or 0))
        if not row:
            return None
        if row.get('CODE_FACTORY_NAME') == 'Weapon':
            return guess_category(row.get('MODEL_NAME', '')) or self.name(prototype)
        slot = int(row.get('PASSIVE_EQUIP_SLOT_ID') or 0)
        return GEAR_SLOTS.get(slot) or guess_category(row.get('MODEL_NAME', ''))


def guess_category(actor):
    text = (actor or '').lower()
    return next((word for pattern, word in ACTOR_CATEGORIES if re.search(pattern, text)), None)


def family(category):
    return 'Weapons' if category in WEAPON_WORDS else 'Gear' if category else 'Other'


def safe(name):
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', name).strip(' .') or 'Unnamed'
    return cleaned[:80]


def library_skins(client):
    registry = json.loads((LIBRARY / 'registry.json').read_text())['skins']
    built = {row['key']: row for row in (client.manifest.get('wardrobe') or {}).get('customSource', [])}
    out = []
    for key, ids in sorted(registry.items(), key=lambda kv: kv[1]['index']):
        try:
            record = json.loads((LIBRARY / key / 'skin.json').read_text())
        except (OSError, ValueError):
            record = {'entry': {}}
        entry, row = record.get('entry', {}), built.get(key, {})
        fixes = ids.get('fixes')
        display = ids.get('display') or {}
        name = row.get('name') or display.get('name') or re.sub(r'\s*-\s*(Ultra Rare|Rare)$', '', entry.get('name') or key)
        prototype = row.get('prototype') or entry.get('base_item_id')
        category = client.category(prototype) or guess_category((ids.get('model') or {}).get('actor') or entry.get('actor'))
        icons = [LIBRARY / key / 'files' / f for f in entry.get('icon_files') or []]
        out.append({
            'status': 'Fixed' if fixes else 'Created', 'name': name, 'category': category or 'Other',
            'family': family(category), 'key': key,
            'item': row.get('item') or (int(fixes) if fixes else ids.get('reward')),
            'recipe': None if fixes else ids.get('recipe'),
            'fixes': int(fixes) if fixes else None, 'fixesName': client.name(fixes) if fixes else None,
            'prototype': prototype, 'prototypeName': client.name(prototype),
            'model': row.get('model') or (ids.get('model') or {}).get('actor') or entry.get('actor'),
            'ownModel': bool(ids.get('model')), 'shaderGroup': row.get('shaderGroup'),
            'materialEffect': row.get('materialEffect'), 'rarity': row.get('rarity', display.get('rarity')),
            'description': display.get('description'), 'inBuild': bool(row),
            'icon': next((str(p) for p in icons if p.is_file()), None)})
    return out


def hub_drafts(imported):
    """Hub drafts with no library entry, and what stops each one being imported."""
    try:
        project = json.loads((data_root() / 'projects' / 'skins_project.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    known = {s['name'].lower() for s in imported} | {re.sub(r'_[0-9a-f]{12}$', '', s['key']).lower() for s in imported}
    out = []
    for draft in project.get('skins', []):
        name = (draft.get('name') or '').strip() or 'Untitled'
        slug = 'skin_custom_' + re.sub(r'[^A-Za-z0-9]', '', name).lower()
        if name.lower() in known or slug in known:
            continue
        actor = draft.get('actor') or ''
        if ' on Weapons_' in name or ' on Weapon_' in name:
            reason = 'Transfer test: another item\'s finish on this model.'
        elif draft.get('asset_only') or not draft.get('base_item'):
            reason = 'Asset-only transfer with no in-game item to attach it to.'
        elif re.search(r'(^|_)weapons?_[a-z0-9]+\.adr$', actor.lower()) and '_3p' not in actor.lower():
            reason = 'Built on the first-person model; needs the third-person gun.'
        else:
            reason = 'Not imported yet: build it in the hub with an animated effect, then import it.'
        category = guess_category(actor) or guess_category(name)
        if reason.startswith('Transfer test'):
            category = 'Transfer tests'
        out.append({'status': 'Hub only', 'name': name, 'category': category or 'Other',
                    'family': 'Other' if category == 'Transfer tests' else family(category),
                    'key': None, 'hubDraft': draft.get('id'), 'baseItem': draft.get('base_item'), 'model': actor,
                    'reason': reason, 'updated': (draft.get('updated') or '')[:10], 'icon': None})
    return out


def catalogue():
    client = Client(client_root())
    skins = library_skins(client)
    skins += hub_drafts(skins)
    order = {s: n for n, s in enumerate(STATUSES)}
    skins.sort(key=lambda s: (order[s['status']], s['family'], s['category'], s['name'].lower()))
    counts = {s: sum(1 for x in skins if x['status'] == s) for s in STATUSES}
    return {'version': 1, 'counts': counts, 'clientBuilt': bool(client.manifest), 'skins': skins}


def _remove(path):
    """rmtree that also clears read-only flags (OneDrive sets them on synced files)."""
    def force(function, target, _error):
        try:
            os.chmod(target, 0o700)
            function(target)
        except OSError:
            pass
    shutil.rmtree(path, onexc=force)


def write(cat):
    from asset_studio.textures import dds_png
    OUT.mkdir(exist_ok=True)
    # Only folders this script made are ever removed. OneDrive (this tree syncs) briefly locks files
    # it is uploading, so the old tree is renamed aside first - with retries - and deleted after;
    # anything still locked is left in a hidden .old-* folder and cleared on the next run.
    for leftover in OUT.glob('.old-*'):
        _remove(leftover)
    for status in STATUSES:
        folder = OUT / status
        if folder.exists():
            if not (folder / MARKER).exists():
                raise SystemExit(f'{folder} was not made by skin_catalog.py; move it before regenerating.')
            aside = OUT / f'.old-{status}-{os.getpid()}-{int(time.time() * 1000)}'
            for attempt in range(20):
                try:
                    folder.rename(aside)
                    break
                except PermissionError:
                    time.sleep(0.25)
            else:
                raise SystemExit(f'{folder} is locked (OneDrive syncing or open in Explorer); try again in a moment.')
            _remove(aside)
    for status in STATUSES:
        (OUT / status).mkdir()
        (OUT / status / MARKER).write_text('Generated by z1br_new/skin_catalog.py; rebuilt on every run.\n')
    for skin in cat['skins']:
        folder = OUT / skin['status'] / safe(f"{skin['family']} - {skin['category']}") / safe(skin['name'])
        suffix = 2
        while folder.exists():
            folder = folder.with_name(safe(skin['name']) + f' ({suffix})')
            suffix += 1
        folder.mkdir(parents=True)
        skin['folder'] = str(folder.relative_to(HERE)).replace('\\', '/')
        if skin.get('icon'):
            try:
                (folder / 'icon.png').write_bytes(dds_png(Path(skin['icon']).read_bytes()))
                skin['iconPng'] = skin['folder'] + '/icon.png'
            except Exception:   # an icon that will not decode must not stop the catalogue
                skin['iconPng'] = None
        (folder / 'info.json').write_text(json.dumps({k: v for k, v in skin.items() if k != 'icon'}, indent=1))
    (OUT / 'catalog.json').write_text(json.dumps(cat, indent=1))
    (OUT / 'SKINS.md').write_text(markdown(cat), encoding='utf-8')
    return cat


def markdown(cat):
    lines = ['# Z1BR (new) skins', '',
             'Generated by `z1br_new/skin_catalog.py`; do not edit. Change skins in `server/custom-skins`',
             '(see ../README.md) and rebuild with `python z1br_new/setup_client.py --skins-only`.', '',
             f"**{cat['counts']['Created']} created** (new items) · **{cat['counts']['Fixed']} fixed** "
             f"(existing skins repainted) · **{cat['counts']['Hub only']} hub only** (not in game yet)", '']
    if not cat['clientBuilt']:
        lines += ['> The client has not been built yet, so categories are guessed from model names.', '']
    for status, blurb in (('Created', 'Added to the game as their own item.'),
                          ('Fixed', 'Repaint an existing in-game skin: same item, name, icon and menu slot.'),
                          ('Hub only', 'Drafts in the Dev Hub Skin Maker that are not in the game.')):
        rows = [s for s in cat['skins'] if s['status'] == status]
        lines += [f'## {status}', '', blurb, '']
        if not rows:
            lines += ['_None._', '']
            continue
        if status == 'Hub only':
            lines += ['| Category | Draft | Why it is not in game |', '|---|---|---|']
            lines += [f"| {s['family']} · {s['category']} | {s['name']} | {s['reason']} |" for s in rows]
        else:
            lines += ['| Category | Skin | Item | Fixes | Model | Colour group | Effect |', '|---|---|---|---|---|---|---|']
            for s in rows:
                fixes = f"{s['fixesName'] or ''} ({s['fixes']})" if s['fixes'] else ''
                lines.append(f"| {s['family']} · {s['category']} | {s['name']} | {s['item']} | {fixes} | "
                             f"{s['model'] or ''}{' (own)' if s['ownModel'] else ''} | {s['shaderGroup'] or ''} | "
                             f"{s['materialEffect'] or ''} |")
        lines.append('')
    return '\n'.join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--json', action='store_true', help='print the catalogue instead of writing the tree')
    args = ap.parse_args()
    cat = catalogue()
    if args.json:
        print(json.dumps(cat, indent=1))
        return
    write(cat)
    print(json.dumps({'written': str(OUT), **cat['counts']}))


if __name__ == '__main__':
    main()
