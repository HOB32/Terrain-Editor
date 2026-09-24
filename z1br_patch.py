"""Make a Z1BR skin overlay's custom models load like the stock ones they were made from.

Decoded from the KotK depot client (H1Z1.exe, statically - the game was not run):
  * A pack chunk's file list is read with one 0x2000-byte read (0x157db10 -> 0x157dc95);
    entries past it are never indexed. pack1tool.write_archive now splits chunks to fit.
  * Weapon models are looked up BY NAME in two more tables the skin build did not extend:
    ActorSockets.xml (<Model name="Weapon_AK47_3P">: muzzle, clip, left-hand IK sockets)
    and FirstPersonAttachments.txt (3P model -> first-person model, e.g.
    Weapon_AK47_3P.adr -> Weapon_AK47.adr).
  * The skin models carried a Steam-era "paintmask" texture alias (semanticHash 739857270):
    none of the depot's 3,153 ADRs uses that semantic and materials_3.xml has no PaintMask.
    They also began with an XML declaration and used LF; stock ADRs do neither.
  * The finishes (ActorModelMaterialDefinitions.xml) named Material_Gradient_01.dds, which no
    pack holds, and a loadType attribute the stock definitions never use.

patch(files, stock_read) edits the overlay's files in place and returns notes per skin.
    py -3 z1br_patch.py [Assets_261.pack]     # patch an installed overlay in place
"""
import re
import struct
import sys
from collections import defaultdict
from pathlib import Path

import pack1tool

SKIN_FILE = re.compile(r'^(Skin_[0-9a-f]{12}_Hub_[A-Za-z0-9]+_[0-9a-f]{8}_)(.+)$')
XML_DECL = re.compile(r'^\s*<\?xml[^>]*\?>\s*')
ALIAS = re.compile(r'[ \t]*<Alias [^>]*semanticHash="(-?\d+)"[^>]*/>[ \t]*\r?\n?')


def split(name):
    """('Skin_..._', 'Weapon_AK47_3P.adr') for a skin build file, else None."""
    m = SKIN_FILE.match(name)
    return (m.group(1), m.group(2)) if m else None


def crlf(text):
    return re.sub(r'\r?\n', '\r\n', text)


# Texture semantics of the Steam (Just Survive) build's ADRs that no depot ADR uses:
# 739857270 is "paintmask" (native_import ROLES); the others come with Steam-sourced models.
FOREIGN_SEMANTICS = {'739857270', '291459976', '-681926326', '-2038138773', '-1587343340', '1244756303'}
# Steam model names -> the depot's own model for the same gun (models the depot does not have by
# the Steam name borrow the depot gun's ADR structure, sockets and first-person mapping).
DEPOT_EQUIVALENT = [('weapons_m16a4', 'weapon_m16a4'), ('weapons_magnum', 'weapons_pistol_44magnum01')]


def depot_name(base):
    """The depot file name a skin file stands for (lower case)."""
    key = base.lower()
    for steam, depot in DEPOT_EQUIVALENT:
        if key.startswith(steam):
            return depot + key[len(steam):]
    return key


def aliases(text):
    return [(m.group(1), re.search(r'textureName="([^"]*)"', m.group(0)).group(1))
            for m in ALIAS.finditer(text)]


def rebuild_adr(custom_text, stock_text, prefix, files, stock_read):
    """The stock ADR (structure, LODs, animation network, alias semantics) wearing the skin:
    each alias takes the skin's texture for that semantic, each mesh/palette the skin's file
    for that name when the skin has one. Returns (text, [changes])."""
    skin_files = {depot_name(split(n)[1]): n for n in files if split(n) and split(n)[0] == prefix}
    textures = {}
    for semantic, texture in aliases(custom_text):
        if semantic not in FOREIGN_SEMANTICS and (texture in files or stock_read(texture)):
            textures.setdefault(semantic, texture)

    def alias(m):
        semantic = m.group(1)
        return re.sub(r'textureName="[^"]*"', lambda _: f'textureName="{textures[semantic]}"', m.group(0), count=1) \
            if semantic in textures else m.group(0)

    def mesh(m):
        value = m.group(2)
        return f'{m.group(1)}="{skin_files.get(value.lower(), value)}"'

    text = ALIAS.sub(alias, stock_text)
    text = re.sub(r'\b(fileName|paletteName)="([^"]+\.(?:dme|dma))"', mesh, text, flags=re.I)
    used_meshes = sum(1 for v in re.findall(r'(?:fileName|paletteName)="([^"]+)"', text) if v.startswith(prefix))
    dropped = [t for s, t in aliases(custom_text) if s in FOREIGN_SEMANTICS]
    return crlf(text), used_meshes, sorted(set(dropped))


def fix_adr(text):
    """A skin ADR with no depot counterpart: drop the foreign aliases and the declaration, CRLF."""
    dropped = []

    def alias(m):
        if m.group(1) in FOREIGN_SEMANTICS:
            dropped.append(re.search(r'textureName="([^"]*)"', m.group(0)).group(1))
            return ''
        return m.group(0)

    return crlf(ALIAS.sub(alias, XML_DECL.sub('', text, count=1)).rstrip()) + '\r\n', sorted(set(dropped))


def model_blocks(sockets_text):
    """{model name: its <Model>...</Model> element text} from ActorSockets.xml."""
    return {m.group(1): m.group(0) for m in
            re.finditer(r'[ \t]*<Model name="([^"]+)">.*?</Model>[ \t]*\r?\n', sockets_text, re.S)}


def gradient_dds(width=256, height=64):
    """A plain black->white horizontal gradient (uncompressed A8R8G8B8, one mip), for a finish
    texture no pack holds - the stock Multiscroll finishes scroll a greyscale pattern."""
    header = bytearray(128)
    header[0:4] = b'DDS '
    struct.pack_into('<7I', header, 4, 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x8, height, width, width * 4, 0, 1)
    struct.pack_into('<8I', header, 76, 32, 0x41, 0, 32, 0x00ff0000, 0x0000ff00, 0x000000ff, 0xff000000)
    struct.pack_into('<I', header, 108, 0x1000)
    row = b''.join(bytes((v, v, v, 255)) for v in (round(x * 255 / (width - 1)) for x in range(width)))
    return bytes(header) + row * height


def patch(files, stock_read, log=print):
    """Edit an overlay's {name: bytes} in place. stock_read(name) -> bytes or None (depot only).
    Returns {skin prefix: [notes]}."""
    notes = defaultdict(list)
    skins = {name: split(name) for name in files if split(name)}
    known = {}
    read = stock_read
    stock_read = lambda n: known[n] if n in known else known.setdefault(n, read(n))

    # 1. skin ADRs rebuilt on the depot's own ADR for the same model
    unaliased = set()
    stock_model = {}  # skin model name (no .adr) -> the depot model it stands for
    for name, (prefix, base) in skins.items():
        if not name.lower().endswith('.adr'):
            continue
        custom = files[name].decode('utf-8', 'replace')
        depot = depot_name(base)
        stock = stock_read(depot)
        stock_model[name[:-4]] = depot[:-4]
        if stock:
            text, meshes, dropped = rebuild_adr(custom, stock.decode('utf-8', 'replace'), prefix, files, stock_read)
            notes[prefix].append(f'{base}: rebuilt on the depot\'s {depot} ({meshes} mesh/palette files are the skin\'s)')
        else:
            text, dropped = fix_adr(custom)
            notes[prefix].append(f'{base}: no depot model to rebuild on; foreign aliases removed')
        files[name] = text.encode('utf-8')
        if dropped:
            unaliased.update(dropped)
    # Textures those aliases named are kept: the skin's meshes (.dme/.dma material blocks)
    # still name them, and deleting them made the client fail to load the model (AssetFailure
    # "Skin_..._white.dds" / "_black.dds", 2026-09-24).

    # 2. sockets by model name: each skin model gets its depot model's sockets
    sockets = (files.get('ActorSockets.xml') or stock_read('ActorSockets.xml') or b'').decode('utf-8', 'replace')
    if sockets:
        blocks = model_blocks(sockets)
        by_lower = {k.lower(): k for k in blocks}
        clones = defaultdict(list)
        for model, depot in sorted(stock_model.items()):
            source = by_lower.get(depot)
            if model in blocks or not source:
                continue
            clones[source].append(blocks[source].replace(f'<Model name="{source}">', f'<Model name="{model}">', 1))
            notes[split(model + '.adr')[0]].append(f'sockets of {source} copied to {model}')
        for source, extra in clones.items():  # each right after its depot model, same section
            sockets = sockets.replace(blocks[source], blocks[source] + ''.join(extra), 1)
        if clones:
            files['ActorSockets.xml'] = sockets.encode('utf-8')

    # 3. first-person model for each third-person skin model
    fpa = (files.get('FirstPersonAttachments.txt') or stock_read('FirstPersonAttachments.txt') or b'').decode('latin-1')
    if fpa:
        nl = '\r\n' if '\r\n' in fpa else '\n'
        rows = {l.split('^')[0].lower(): l.split('^')[1] for l in fpa.split(nl) if l.count('^') >= 2 and not l.startswith('#')}
        new = []
        for model, depot in sorted(stock_model.items()):
            name, prefix = model + '.adr', split(model + '.adr')[0]
            first = rows.get(depot + '.adr')
            if name.lower() in rows or not first:
                continue
            skin_first = next((n for n in files if split(n) and split(n)[0] == prefix
                               and depot_name(split(n)[1]) == first.lower()), None)
            target = skin_first or first
            new.append(f'{name}^{target}^')
            notes[prefix].append(f'first-person model of {name}: {target}')
        if new:
            fpa = fpa.rstrip('\r\n') + nl + nl.join(new) + nl
            files['FirstPersonAttachments.txt'] = fpa.encode('latin-1')

    # 4. finishes: only textures the client can load, only attributes it knows
    amd = files.get('ActorModelMaterialDefinitions.xml')
    if amd:
        text = amd.decode('utf-8', 'replace')
        fixed = re.sub(r' loadType="\d+"', '', text)
        for texture in sorted(set(re.findall(r'type="texture" value="([^"]+)"', fixed))):
            if texture not in files and not stock_read(texture):
                files[texture] = gradient_dds()
                log(f'finish texture {texture} is in no pack: added a generated gradient')
        if fixed != text:
            files['ActorModelMaterialDefinitions.xml'] = fixed.encode('utf-8')

    # 4b. every texture a skin mesh/model names must exist: a missing one fails the whole model
    # (AssetFailure). Private copies of stock textures come from the depot; a Steam-only pattern
    # mask the depot lacks (e.g. Weapons_Magnum_PM.dds) becomes white.dds (no pattern).
    for name in [n for n in files if split(n) and n.lower().endswith(('.dme', '.dma', '.adr'))]:
        for texture in {m.decode('latin-1') for m in re.findall(rb'[\w\-]+\.dds', files[name])}:
            if texture in files or stock_read(texture):
                continue
            base = split(texture)
            data = stock_read(base[1]) if base else None
            if data is None and base and base[1].lower().endswith('_pm.dds'):
                data = stock_read('white.dds')
            if data is not None:
                files[texture] = data
                notes[split(name)[0]].append(f'{texture}: missing, filled from the depot')
            else:
                log(f'WARNING {name} names {texture}, which no pack has')

    # 5. safety net: duplicate ids in the item/conversion tables (fixed at the source in z1br_build)
    for table in ('ClientItemDefinitions.txt', 'AcctItemConversions.txt', 'AcctItemConversionGroupMappings.txt', 'Models.txt'):
        if table in files:
            ids = [l.split(b'^', 1)[0] for l in files[table].split(b'\n') if l[:1].isdigit()]
            dupes = sorted({i for i in ids if ids.count(i) > 1})
            if dupes:
                log(f'WARNING {table}: duplicate ids {[d.decode() for d in dupes[:10]]}')
    return dict(notes)


class DepotReader:
    """stock_read for a standalone run: the numbered packs 000-255 next to the overlay."""
    def __init__(self, assets_dir):
        self.index = {}
        for path in sorted(Path(assets_dir).glob('Assets_*.pack')):
            if path.stem[7:].isdigit() and int(path.stem[7:]) < 256:
                for entry in pack1tool.read_archive(str(path))['entries']:
                    self.index.setdefault(entry['name'].lower(), (path, entry))

    def __call__(self, name):
        hit = self.index.get(name.lower())
        if not hit:
            return None
        with open(hit[0], 'rb') as handle:
            return pack1tool.read_asset(handle, hit[1])


def patch_pack(pack_path, log=print):
    """Patch an installed overlay pack in place (rewritten with fitting chunks)."""
    pack_path = Path(pack_path)
    info = pack1tool.read_archive(str(pack_path))
    with open(pack_path, 'rb') as handle:
        files = {e['name']: pack1tool.read_asset(handle, e) for e in info['entries']}
    notes = patch(files, DepotReader(pack_path.parent), log)
    temp = pack_path.with_suffix('.pack.tmp')
    pack1tool.write_archive(temp, sorted(files.items()), dedupe=True)
    check = pack1tool.read_archive(str(temp))
    with open(temp, 'rb') as handle:
        for entry in check['entries']:
            if pack1tool.read_asset(handle, entry) != files[entry['name']]:
                raise ValueError(f'{entry["name"]} did not read back intact')
    temp.replace(pack_path)
    log(f'{pack_path.name}: {len(files)} files in {check["chunks"]} chunk(s), '
        f'{sum(len(v) for v in notes.values())} model fixes')
    return notes


if __name__ == '__main__':
    target = sys.argv[1] if len(sys.argv) > 1 else None
    if not target:
        sys.path.insert(0, str(Path(__file__).parent / 'launcher'))
        import z1br_launcher
        settings = z1br_launcher.load_settings()
        target = Path(z1br_launcher.find_client(settings), 'Resources', 'Assets', 'Assets_261.pack')
    for prefix, lines in patch_pack(target).items():
        print(prefix)
        for line in lines:
            print('   ', line)
