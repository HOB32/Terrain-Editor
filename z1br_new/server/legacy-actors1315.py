"""Old (2016/17) weapon actors that BR1315 still ships, made usable by skins and first person.

The 2016 item sheet names the AK-47 `Weapon_AK47_3P.adr`. The prefix alias in
patch-preview-assets resolved that to `Weapons_AK47_3P.adr`, but in this Steam build that name
is the NEW (2018) AK. The old mesh was renamed `Weapons_AK47Classic_3P.adr`: its LOD0-3 are the
KotK depot's `Weapon_AK47_3P_LOD*.dme` to within a few hundred bytes (renamed material strings),
and it uses the same weapon material (definition 0x833509aa, 89 parameters) as the new AK.

What it lacks is six texture bindings the skin shader reads - paint mask (739857270), two white
tint masks, the detail cube and two black maps. The Classic DMEs bind texture hash 0 there, so a
skin group drawn on it samples nothing. The local copy keeps the Classic mesh, animation set and
textures and adds only the aliases the new AK's actor supplies for semantics Classic leaves
unbound - the same generic white/black/detail maps every current weapon uses.

No item uses the Classic actor, and FirstPersonAttachments has no row for it (nor for the other
legacy actors), so the table gets 3P -> 1P rows for every weapon model that has a 1P actor.
"""
import re
import xml.etree.ElementTree as ET

# 2016 sheet actor (lowercase) -> (local stem, installed old-mesh stem, current stem donating aliases)
LEGACY_ACTORS = {
    'weapon_ak47_3p.adr': ('Weapons_AK47Legacy', 'Weapons_AK47Classic', 'Weapons_AK47'),
}
# Views of each actor: third person (the item's MODEL_NAME) and first person.
VIEWS = ('_3P.adr', '.adr')
MODEL_ID_BASE = 31000


def overrides():
    """2016 sheet actor -> local third-person actor, for the legacy weapon pass."""
    return {old: local + '_3P.adr' for old, (local, _, _) in LEGACY_ACTORS.items()}


def actors(asset, exists):
    """Build the local actor ADRs. Returns {name: xml bytes}."""
    out = {}
    for local, source, donor in LEGACY_ACTORS.values():
        for view in VIEWS:
            if not exists(source + view):
                raise ValueError('Old actor missing from the installed packs: ' + source + view)
            root = ET.fromstring(asset(source + view))
            aliases = root.find('TextureAliases')
            have = {a.get('semanticHash') for a in aliases}
            for alias in ET.fromstring(asset(donor + view)).find('TextureAliases'):
                if alias.get('semanticHash') not in have:
                    aliases.append(alias)
                    have.add(alias.get('semanticHash'))
            out[local + view] = ET.tostring(root, encoding='utf8')
    return out


def add_models(raw, table, encode):
    """Models.txt with a row per local actor, cloned from the old mesh's own row."""
    header, _, rows = table(raw)
    by_name = {r['MODEL_FILE_NAME'].lower(): r for r in rows}
    used = {int(r['ID']) for r in rows}
    next_id = MODEL_ID_BASE
    for local, source, _ in LEGACY_ACTORS.values():
        for view in VIEWS:
            if (local + view).lower() in by_name:
                continue
            template = by_name.get((source + view).lower())
            if template is None:
                raise ValueError('No Models.txt row to clone for ' + source + view)
            while next_id in used:
                next_id += 1
            used.add(next_id)
            row = dict(template, ID=str(next_id), MODEL_FILE_NAME=local + view)
            rows.append(row)
            by_name[(local + view).lower()] = row
    return encode(header, rows)


def first_person(raw, weapon_models, exists):
    """FirstPersonAttachments.txt plus 3P -> 1P rows for weapon actors that have none."""
    text = raw.decode('utf8')
    lines = text.splitlines()
    mapped = {line.split('^', 1)[0].lower() for line in lines[1:] if line and not line.startswith('#')}
    added = []
    for model in sorted(set(weapon_models)):
        lower = model.lower()
        # A Skin Maker private copy (Skin_<id>_Hub_<source>_<hash>_Weapons_...) is a gun too.
        stem = re.sub(r'^skin_[0-9a-f]+_hub_[a-z0-9]+_[0-9a-f]+_', '', lower)
        # Guns only (props such as the MRE keep their own 3P-in-hand rows), and never a pair the
        # stock table already maps the other way round (Weapons_Snowball.adr -> _3P).
        if not stem.startswith(('weapon_', 'weapons_')) or not lower.endswith('_3p.adr') or lower in mapped:
            continue
        first = model[:-len('_3P.adr')] + '.adr'
        if first.lower() not in mapped and exists(first):
            lines.append(f'{model}^{first}^')
            mapped.add(model.lower())
            added.append(model)
    return ('\r\n'.join(lines) + '\r\n').encode('utf8'), added
