"""Weapon selection from this client's prototype and appearance records."""
from collections import Counter
from functools import lru_cache
import re

from asset_studio.catalog import table
from asset_studio.localization import Labels


class WeaponCatalog:
    def __init__(self, studio):
        self.studio = studio
        self.items = {r['ID']: r for r in table(studio.packs, 'ClientItemDefinitions.txt')}
        self.labels = Labels(studio.packs.root)
        # Vehicle skins carry an item id too, but their vehicle is read from the
        # item name: not a "verified item appearance mapping", and not a weapon.
        self.appearances = [r for r in studio.catalog if r.get('itemId') and not r.get('legacyNotes') and not r.get('vehicle')]
        self.names = {n.lower(): n for n in studio.asset_catalog.known_names.values() if n.lower().endswith('.adr')}
        self.families = []
        for slot in table(studio.packs, 'SkinItemSlotItem.txt'):
            item = self.items.get(slot['PROTOTYPE_ITEM_ID'], {})
            if item.get('CODE_FACTORY_NAME') != 'Weapon':
                continue
            ids = [r['ID'] for r in self.items.values() if r.get('CODE_FACTORY_NAME') == 'Weapon' and
                   r.get('PARAM1') == item['PARAM1'] and r.get('ITEM_CLASS') == item['ITEM_CLASS']]
            actor, reason = self.resolve_item(item['ID'])
            views = self.views(actor) if actor else {}
            stem = re.sub(r'(?i)^weapons?_|_3p\.adr$|\.adr$', '', actor or '')
            templates = studio.skin_effects if hasattr(studio, 'skin_effects') else []
            effect = next((e['name'] for e in templates if stem.lower() in e['name'].lower() and
                           e.get('effect_name', '').lower() == 'multiscroll'), None)
            label = (self.labels.get(slot['PROTOTYPE_NAME_ID']) or self.labels.get(item['NAME_ID']) or stem).strip()
            self.families.append({'id': item['ID'], 'label': label, 'itemIds': ids,
                                  'itemClass': item['ITEM_CLASS'], 'weaponDefinitionId': item['PARAM1'],
                                  'slotId': slot['SKIN_ITEM_SLOT_ID'], 'slotRecord': slot,
                                  'actor': actor, 'views': views, 'resolution': reason,
                                  'defaultEffect': effect, 'available': bool(actor)})
        self.families.sort(key=lambda r: r['label'].casefold())

    def views(self, actor):
        if not actor:
            return {}
        name = actor.lower()
        stem = re.sub(r'(?i)_3p\.adr$|\.adr$', '', name)
        result = {}
        for kind, candidate in [('3p', stem+'_3p.adr'), ('1p', stem+'.adr')]:
            if candidate in self.names and self.studio.packs.find(self.names[candidate]):
                result[kind] = self.names[candidate]
        if not result:
            result['3p' if '_3p.' in name else '1p'] = actor
        return result

    @lru_cache(maxsize=2048)
    def resolve_item(self, identifier):
        item = self.items.get(str(identifier), {})
        if not item:
            return None, 'Item absent from installed client'
        direct = item.get('MODEL_NAME', '')
        if direct.lower() in self.names:
            views = self.views(self.names[direct.lower()])
            return views.get('3p') or views.get('1p'), 'Installed item MODEL_NAME'
        matches = {r['name'] for r in self.appearances if r['itemId'] == str(identifier) and
                   self.studio.packs.find(r['name'])}
        if len(matches) == 1:
            return next(iter(matches)), 'Verified item appearance mapping'
        # Worn items map to a male and a female fit of the same thing; either is
        # the right model, so take the male one rather than none.
        if len(matches) > 1 and all(re.match(r'(?i)su[r]?vivor', n) for n in matches):
            males = sorted(n for n in matches if 'female' not in n.lower())
            return (males or sorted(matches))[0], 'Verified appearance mapping (male fit)'
        if item.get('CODE_FACTORY_NAME') == 'Weapon':
            ids = {r['ID'] for r in self.items.values() if r.get('CODE_FACTORY_NAME') == 'Weapon' and
                   r.get('PARAM1') == item['PARAM1'] and r.get('ITEM_CLASS') == item['ITEM_CLASS']}
            models = {r['name'] for r in self.appearances if r['itemId'] in ids and self.studio.packs.find(r['name'])}
            if len(models) == 1:
                return next(iter(models)), 'Matching installed weapon definition and class; verified appearance records'
            if len(models) > 1:
                return None, 'Multiple authored variants; select an exact model in Asset Studio'
            named = self.name_match(item)
            if named:
                return named, 'Matched by icon name; no verified appearance record'
        return None, 'No verified model link; select an exact model in Asset Studio'

    # Icon stems whose weapon mesh is spelled differently.
    ALIASES = {'m16a4': 'ar15', '44magnum': 'magnum', 'pistol_44magnum01': 'magnum'}

    def name_match(self, item):
        """Actor named after the item's icon, for weapons without a MODEL_NAME.

        Many prototypes (the Magnum, 1718, among them) leave MODEL_NAME empty;
        their model is only linked through the emulator's appearance records.
        Without that dataset - any PC it was not copied to - every such weapon
        resolved to nothing and Skin Maker opened on "no 3D model found".
        """
        if not hasattr(self, '_icons'):
            images = {r['ID']: r.get('FILE_NAME', '') for r in table(self.studio.packs, 'Images.txt')}
            self._icons = {}
            for r in table(self.studio.packs, 'ImageSetMappings.txt'):
                self._icons.setdefault(r.get('IMAGE_SET_ID'), []).append(images.get(r.get('IMAGE_ID'), ''))
        for icon in self._icons.get(item.get('IMAGE_SET_ID'), []):
            stem = re.sub(r'(?i)^icon_(weapons?_)?|_\d+\.dds$|\.dds$', '', icon).lower()
            if not stem:
                continue
            # icons may add a finish to the mesh name (CombatKnife01_SilverBlack):
            # try the whole stem, then drop trailing parts one at a time
            parts = stem.split('_')
            for stem in ('_'.join(parts[:n]) for n in range(len(parts), 0, -1)):
                stem = self.ALIASES.get(stem, stem)
                for pattern in (rf'^weapons?_{re.escape(stem)}_3p\.adr$', rf'^weapons?_{re.escape(stem)}\.adr$',
                                rf'^weapons?_.*{re.escape(stem)}.*_3p\.adr$'):
                    hits = sorted(n for n in self.names if re.match(pattern, n) and self.studio.packs.find(self.names[n]))
                    if hits:
                        views = self.views(self.names[hits[0]])
                        return views.get('3p') or views.get('1p')
        return None

    def family_for_item(self, identifier):
        return next((r for r in self.families if str(identifier) in r['itemIds']), None)

    def profile(self, identifier, actor=None):
        family = self.family_for_item(identifier)
        if not family:
            return None
        chosen = actor or self.resolve_item(str(identifier))[0] or family['actor']
        compatible = {r['name'].lower() for r in self.appearances if r['itemId'] in family['itemIds']}
        compatible.update(n.lower() for n in family['views'].values())
        for row in self.items.values():
            if row['ID'] in family['itemIds'] and row.get('MODEL_NAME'):
                compatible.add(row['MODEL_NAME'].lower())
        views = self.views(chosen)
        if not any(n.lower() in compatible for n in views.values()):
            raise ValueError(f"{chosen} does not match {family['label']}. Choose the matching weapon family or base item.")
        groups = sorted({r['shaderGroup'] for r in self.appearances if r['itemId'] in family['itemIds']})
        return {'prototypeItemId': family['id'], 'family': family['label'], 'itemClass': family['itemClass'],
                'weaponDefinitionId': family['weaponDefinitionId'], 'slotRecord': family['slotRecord'],
                'actor': chosen, 'views': views, 'availableAppearanceGroups': groups,
                'source': family['resolution'], 'runtimeRegistered': False}
