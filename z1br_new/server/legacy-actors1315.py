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
import struct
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


# Views of an old actor a skin can carry: (mesh name stem suffix, actor suffix).
OLD_VIEWS = (('_3p', '_3P.adr'), ('', '.adr'), ('_onground', '_OnGround.adr'))
TEXTURE_TYPES = range(5, 10)  # D3DXPT_TEXTURE .. D3DXPT_TEXTURECUBE


def unbound_textures(mesh):
    """Texture slots a DME's materials bind to hash 0, as signed semantic hashes (ADR spelling)."""
    if mesh[:4] != b'DMOD':
        return set()
    size = struct.unpack_from('<I', mesh, 8)[0]
    dmat = mesh[12:12 + size]
    if dmat[:4] != b'DMAT':
        return set()
    at = 12 + struct.unpack_from('<I', dmat, 8)[0]
    count, at = struct.unpack_from('<I', dmat, at)[0], at + 4
    unbound = set()
    for _ in range(count):
        _, length, _, params = struct.unpack_from('<IIII', dmat, at)
        cursor = at + 16
        for _ in range(params):
            semantic, _, kind, data = struct.unpack_from('<iIII', dmat, cursor)
            if kind in TEXTURE_TYPES and data == 4 and struct.unpack_from('<I', dmat, cursor + 16)[0] == 0:
                unbound.add(semantic)
            cursor += 16 + data
        at += 8 + length
    return unbound


def old_mesh_view(mesh_name):
    """(installed old-mesh stem, current stem, actor suffix) when `mesh_name` is a legacy mesh, else None.

    Skin Maker copies keep the source mesh's name after their own prefix, so a copy of the 2016 AK
    ends in `Weapon_AK47_3P_LOD0.dme` (depot spelling) or `Weapons_AK47Classic_3P_LOD0.dme`."""
    lower = mesh_name.lower()
    for sheet, (_, source, donor) in LEGACY_ACTORS.items():
        for stem in (sheet[:-len('_3p.adr')], source.lower()):
            for mesh_suffix, view in OLD_VIEWS:
                if re.search(r'(^|_)' + re.escape(stem + mesh_suffix) + r'_lod0\.dme$', lower):
                    return source, donor, view
    return None


def fit_old_mesh(actor_xml, mesh, asset, exists):
    """Make a skin's own actor behave like the installed old actor whose mesh it carries.

    A Skin Maker copy of the 2016 AK is the depot actor: its mesh, textures and animation set name.
    Two things break on it in BR1315, both fixed here the way the stock old AK (Weapons_AK47Legacy)
    already is:

    * `animSetName="AK47_3P"` is the 2018 AK's set in this build (Weapons_AK47_3P). Its bones do not
      match the old mesh, so the gun is posed on the wrong skeleton wherever it is seen in third
      person - the customise screen included - and the skin is smeared over the warped mesh. The old
      mesh's own set is `AK47Classic_3P`; the animation network and enumerations are taken from
      the Classic actor of the same view.
    * The depot mesh binds hash 0 for the tint masks, the detail cube and the black maps the BR1315
      weapon shader samples (the Classic mesh does the same). Aliases for exactly those unbound
      slots are added from the current actor - the generic white/black/detail maps every weapon
      uses - so the skin's own diffuse, normal and specular are never overridden.

    `mesh(name)` returns the skin's own file bytes, or None. Returns (xml bytes, notes or None)."""
    text = actor_xml.decode('utf8')
    base = re.search(r'<Base fileName="([^"]+)"', text)
    found = base and old_mesh_view(base.group(1))
    own = found and mesh(base.group(1))
    if not own:
        return actor_xml, None
    source, donor, view = found
    notes = {'oldActor': source + view}
    if exists(source + view):
        classic = asset(source + view).decode('utf8')
        for pattern in (r'<AnimationNetwork\b[^>]*/>',
                        r'<AnimationEnumerations\s*/>|<AnimationEnumerations>.*?</AnimationEnumerations>'):
            theirs, ours = re.search(pattern, classic, re.S), re.search(pattern, text, re.S)
            if theirs and ours and theirs.group(0) != ours.group(0):
                text = text[:ours.start()] + theirs.group(0) + text[ours.end():]
        animation = re.search(r'animSetName="([^"]*)"', classic)
        if animation and animation.group(1):
            notes['animation'] = animation.group(1)
    unbound = unbound_textures(own)
    if unbound and exists(donor + view):
        semantic = lambda alias: int(re.search(r'semanticHash="(-?\d+)"', alias).group(1))
        lod = lambda alias: re.search(r'modelType="(\d+)"', alias).group(1)
        generic = {}
        for alias in re.findall(r'<Alias\b[^>]*/>', asset(donor + view).decode('utf8')):
            if semantic(alias) in unbound and lod(alias) == '0':
                generic.setdefault(semantic(alias), alias)
        have = {(lod(a), semantic(a)) for a in re.findall(r'<Alias\b[^>]*/>', text)}
        added = [re.sub(r'modelType="\d+"', f'modelType="{t}"', alias)
                 for t in sorted({t for t, _ in have} or {'0'}, key=int)
                 for key, alias in sorted(generic.items()) if (t, key) not in have]
        if added:
            block = ''.join('\n        ' + alias for alias in added)
            if '</TextureAliases>' in text:
                end = text.rfind('\n', 0, text.index('</TextureAliases>'))
                text = text[:end] + block + text[end:]
            else:
                text = text.replace('<TextureAliases />', '<TextureAliases>' + block + '\n    </TextureAliases>', 1)
            notes['textureSlots'] = sorted(generic)
    out = text.encode('utf8')
    return (out, notes) if out != actor_xml else (actor_xml, None)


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
