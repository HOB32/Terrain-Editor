"""Give a custom skin its own model instead of tinting a stock one.

The devhub paints a skin with three "regions" (native pattern tint) plus an animated effect. That
only works on actors that ship a paint mask (*_PM.dds). The pumpkin mask has none, and its colour
map is greyscale - the game tints it orange at runtime - so a golden pumpkin built that way shows
the effect over the stock look and nothing else.

`fork` makes a separate asset set for one skin: its own actors (male and female), its own copies of
the meshes and palettes, and its own textures with the colours baked in. Stock files are never
modified, and nothing here shares a texture name with them. Mesh and palette files embed their
texture names, so the new texture token must be exactly as long as the one it replaces; the rig,
weights and UVs are carried over byte for byte.

Output goes to custom-skins/_models/<key>/ (outside the skin folder, which an import rewrites) and
is recorded in the registry so every rebuild installs it.
"""
import json
import struct
from pathlib import Path
import re
import runpy
import shutil
import sys

HERE = Path(__file__).resolve().parent
RESEARCH = Path(r'C:\Users\Scott\Projects\h1z1_research')
MODELS = '_models'


def _hex(colour):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', colour or ''):
        raise ValueError('Invalid region colour: ' + repr(colour))
    return tuple(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))


def _mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


# A recolour has to keep the artwork's own shading, so each pixel is the chosen colour scaled by
# how bright that pixel is, normalised so the average tone lands exactly on the colour. Overflow at
# hot spots spills into the other channels, so highlights go pale the way real metal does instead of
# clipping flat. Judging brightness against a fixed threshold left the ape cream (most of its fur sat
# above it), and ranking pixels against each other flattened the fur into bands.
HIGHLIGHT_BLOOM = 0.6


# Normalising on the average tone put half the artwork above the colour and blew the ape's face
# out; anchoring near the top of the range keeps the body saturated and leaves the bloom to real
# highlights.
BRIGHT_PERCENTILE = 0.90


def average_tone(colour_rgba, width, height, percentile=BRIGHT_PERCENTILE):
    """The luminance `percentile` of the artwork, ignoring the space around the UV islands."""
    histogram = [0] * 256
    for at in range(0, width * height * 4, 4):
        level = int(0.299 * colour_rgba[at] + 0.587 * colour_rgba[at + 1] + 0.114 * colour_rgba[at + 2])
        if level > 8:
            histogram[level] += 1
    total = sum(histogram)
    if not total:
        return 0.5
    running = 0
    for level, count in enumerate(histogram):
        running += count
        if running >= total * percentile:
            return min(0.95, max(0.15, level / 255))
    return 0.9


def metal_ramp(colour, pivot=0.5):
    """Luminance -> metal: the chosen colour at the average tone, shading below, bloom above."""
    def ramp(level):
        scaled = [channel * level / pivot for channel in colour]
        excess = max(0.0, max(scaled) - 1.0)
        return tuple(min(1.0, channel + excess * HIGHLIGHT_BLOOM) for channel in scaled)
    return ramp


def gold_recolour(regions, pivot, keep_ivory=True):
    """One colour in, its recoloured counterpart out.

    Region A carries the body of the piece. Anything the artwork already picked out in strong colour
    (the pumpkin's gums and glowing eyes) keeps its read through region B, and bright neutral areas
    such as teeth stay ivory rather than turning into more metal.
    """
    body = metal_ramp(_hex(regions.get('A')), pivot)
    accent = _hex(regions.get('B'))

    def recolour(rgb):
        red, green, blue = (channel / 255 for channel in rgb)
        level = 0.299 * red + 0.587 * green + 0.114 * blue
        high, low = max(red, green, blue), min(red, green, blue)
        saturation = 0 if high == 0 else (high - low) / high
        if saturation > 0.35 and level > 0.12:
            tone = tuple(min(1.0, channel * (0.45 + level * 0.9)) for channel in accent)
        elif keep_ivory and saturation < 0.10 and level > 0.80:
            tone = _mix((0.30, 0.24, 0.16), (1.0, 0.97, 0.90), level)
        else:
            tone = body(level)
        return tuple(max(0, min(255, round(channel * 255))) for channel in tone)
    return recolour


def _to565(colour):
    return ((colour[0] >> 3) << 11) | ((colour[1] >> 2) << 5) | (colour[2] >> 3)


def _from565(value):
    red, green, blue = (value >> 11) & 31, (value >> 5) & 63, value & 31
    return (red * 255 // 31, green * 255 // 63, blue * 255 // 31)


def recolour_dxt1(original, recolour):
    """Recolour a DXT1 file by transforming only its block endpoint colours.

    A DXT1 block stores two endpoint colours and a 2-bit index per pixel. Rewriting just the two
    endpoints and leaving every index untouched keeps the artwork's shape, detail and mip chain
    exactly as shipped, and the file stays a file the engine already accepts - no re-encoding, so
    nothing depends on this project getting compression right. Blocks are 8 bytes from the header
    to the end of the file, mips included.
    """
    out = bytearray(original)
    for at in range(128, len(out) - 7, 8):
        first, second = struct.unpack_from('<HH', out, at)
        four_colour = first > second
        low, high = _from565(second), _from565(first)
        new_first, new_second = _to565(recolour(high)), _to565(recolour(low))
        if new_first == new_second:
            # A flat block: keep the original mode so index 3 never flips to transparent.
            if four_colour and new_first:
                new_second = new_first - 1
        elif (new_first > new_second) != four_colour:
            new_first, new_second = new_second, new_first
            # Swapping the endpoints swaps each index within its pair, in both modes.
            indices = struct.unpack_from('<I', out, at + 4)[0]
            struct.pack_into('<I', out, at + 4, indices ^ 0x55555555)
        struct.pack_into('<HH', out, at, new_first, new_second)
    return bytes(out)


def _retoken(data, old, new):
    if len(old) != len(new):
        raise ValueError('Embedded texture tokens must keep their length')
    old_b, new_b = old.encode(), new.encode()
    if old_b not in data:
        raise ValueError('Texture token not found in asset: ' + old)
    return data.replace(old_b, new_b)


def _png_rgba(data):
    """Decode an 8-bit PNG colour map without adding an image dependency."""
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('Expected a PNG texture')
    at, width, height, depth, colour, palette, transparency, idat = 8, None, None, None, None, None, b'', []
    while at < len(data):
        length = int.from_bytes(data[at:at + 4], 'big'); kind = data[at + 4:at + 8]
        chunk = data[at + 8:at + 8 + length]; at += 12 + length
        if kind == b'IHDR':
            width = int.from_bytes(chunk[0:4], 'big'); height = int.from_bytes(chunk[4:8], 'big')
            depth, colour = chunk[8], chunk[9]
            if depth != 8 or colour not in (0, 2, 3, 4, 6):
                raise ValueError('Unsupported PNG colour format')
        elif kind == b'PLTE':
            palette = [tuple(chunk[i:i + 3]) for i in range(0, len(chunk), 3)]
        elif kind == b'tRNS':
            transparency = chunk
        elif kind == b'IDAT':
            idat.append(chunk)
        elif kind == b'IEND':
            break
    if not width or not height or not idat:
        raise ValueError('Incomplete PNG texture')
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour]
    stride = width * channels
    raw = __import__('zlib').decompress(b''.join(idat))
    if len(raw) != height * (stride + 1):
        raise ValueError('PNG scanline length does not match its dimensions')
    rows, previous, offset = [], bytearray(stride), 0
    for _ in range(height):
        filter_type = raw[offset]; source = raw[offset + 1:offset + 1 + stride]; offset += stride + 1
        row = bytearray(stride)
        for x, value in enumerate(source):
            left = row[x - channels] if x >= channels else 0
            up = previous[x]
            diagonal = previous[x - channels] if x >= channels else 0
            if filter_type == 0: prediction = 0
            elif filter_type == 1: prediction = left
            elif filter_type == 2: prediction = up
            elif filter_type == 3: prediction = (left + up) // 2
            elif filter_type == 4:
                estimate = left + up - diagonal
                distances = (abs(estimate - left), abs(estimate - up), abs(estimate - diagonal))
                prediction = (left, up, diagonal)[distances.index(min(distances))]
            else:
                raise ValueError('Unsupported PNG filter')
            row[x] = (value + prediction) & 255
        rows.append(bytes(row)); previous = row
    rgba = bytearray(width * height * 4)
    for y, row in enumerate(rows):
        for x in range(width):
            source = x * channels; target = (y * width + x) * 4
            if colour == 6: rgba[target:target + 4] = row[source:source + 4]
            elif colour == 2: rgba[target:target + 4] = row[source:source + 3] + b'\xff'
            elif colour == 4: rgba[target:target + 4] = bytes((row[source], row[source], row[source], row[source + 1]))
            elif colour == 0:
                alpha = transparency[1] if transparency and len(transparency) >= 2 and int.from_bytes(transparency[:2], 'big') == row[source] else 255
                rgba[target:target + 4] = bytes((row[source],) * 3 + (alpha,))
            else:
                index = row[source]
                if not palette or index >= len(palette):
                    raise ValueError('PNG palette index is out of range')
                alpha = transparency[index] if index < len(transparency) else 255
                rgba[target:target + 4] = bytes((*palette[index], alpha))
    return width, height, bytes(rgba)


def _resize_rgba(width, height, rgba, size=512):
    """Box-resample a colour map to the game's conventional 512px base mip."""
    if width == height == size:
        return rgba
    output = bytearray(size * size * 4)
    for y in range(size):
        y0, y1 = y * height // size, max(y * height // size + 1, (y + 1) * height // size)
        for x in range(size):
            x0, x1 = x * width // size, max(x * width // size + 1, (x + 1) * width // size)
            total = [0, 0, 0, 0]; count = 0
            for sy in range(y0, min(height, y1)):
                for sx in range(x0, min(width, x1)):
                    source = (sy * width + sx) * 4
                    for channel in range(4): total[channel] += rgba[source + channel]
                    count += 1
            target = (y * size + x) * 4
            output[target:target + 4] = bytes(value // max(1, count) for value in total)
    return bytes(output)


def fork_weapon_texture(key, model_token, texture_token, *, stock_actor, stock_texture_token,
                        texture_file, library=None, size=512):
    """Fork a legacy weapon actor and install a supplied colour map on its C texture."""
    skins = runpy.run_path(str(HERE / 'custom-skins1315.py'))
    library = Path(library) if library else skins['LIBRARY']
    skins['load_registry'].__globals__['LIBRARY'] = library
    registry = skins['load_registry']()
    if key not in registry['skins']:
        raise ValueError('Unknown custom skin: ' + key)
    if not re.fullmatch(r'[A-Za-z0-9]{3,24}', model_token) or not re.fullmatch(r'[A-Za-z0-9]{3,24}', texture_token):
        raise ValueError('Invalid token')
    if len(stock_texture_token) != len(texture_token):
        raise ValueError('Embedded texture tokens must keep their length')
    width, height, rgba = _png_rgba(Path(texture_file).read_bytes())
    if width != height:
        raise ValueError('Weapon colour map must be square')
    rgba = _resize_rgba(width, height, rgba, size)
    sys.path.insert(0, str(RESEARCH))
    import ddsutil
    pack = runpy.run_path(str(HERE / 'patch-preview-assets.py'))
    assets = Path(registry.get('assets') or r'E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets')
    entries = {}
    for archive in sorted(assets.glob('*.pack2')):
        for row in pack['index'](archive)[1]:
            entries[row[0]] = (archive, row)

    def stock(name):
        return pack['decode'](pack['stored'](*entries[pack['name_hash'](name)]))

    def absent(name):
        if pack['name_hash'](name) in entries:
            raise ValueError('Forked asset would shadow a stock file: ' + name)
        return name

    actor_xml = stock(stock_actor).decode('utf8')
    model_source = re.sub(r'\.adr$', '', stock_actor, flags=re.I)
    model_match = re.search(r'^[^_]+_(.+?)_3P$', model_source, flags=re.I)
    if not model_match:
        raise ValueError('Could not determine weapon model token from ' + stock_actor)
    stock_model_token = model_match.group(1)
    files, textures = {}, []
    for mesh in set(re.findall(r'fileName="([^"]+\.dme)"', actor_xml)):
        forked = absent(re.sub(re.escape(stock_model_token), model_token, mesh, flags=re.I))
        files[forked] = _retoken(stock(mesh), stock_texture_token, texture_token)
        actor_xml = actor_xml.replace(f'fileName="{mesh}"', f'fileName="{forked}"')
    for palette in set(re.findall(r'paletteName="([^"]+\.dma)"', actor_xml)):
        forked = absent(re.sub(re.escape(stock_model_token), model_token, palette, flags=re.I))
        files[forked] = _retoken(stock(palette), stock_texture_token, texture_token)
        actor_xml = actor_xml.replace(f'paletteName="{palette}"', f'paletteName="{forked}"')
    for texture in sorted(set(re.findall(r'textureName="([^"]*' + re.escape(stock_texture_token) + r'[^\"]*\.dds)"', actor_xml))):
        target = absent(texture.replace(stock_texture_token, texture_token))
        textures.append(target)
        actor_xml = actor_xml.replace(f'textureName="{texture}"', f'textureName="{target}"')
        if target in files:
            continue
        if re.search(r'_C(?:_3P)?\.dds$', texture, flags=re.I):
            files[target] = ddsutil.write_dds_bgra(None, size, size, rgba, mipmaps=True)
        else:
            files[target] = stock(texture)
    actor = absent(re.sub(re.escape(stock_model_token) + r'(?=_3P\.adr$)', model_token, stock_actor, flags=re.I))
    files[actor] = actor_xml.encode('utf8')
    folder = library / MODELS / key
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for name, content in files.items():
        (folder / name).write_bytes(content)
    registry['skins'][key]['model'] = {'actor': actor, 'files': sorted(files), 'regions': {},
                                       'forkedFrom': stock_actor, 'bakedTexture': Path(texture_file).name,
                                       'texture': textures}
    skins['save_registry'](registry)
    return registry['skins'][key]['model']


def fork(key, model_token, texture_token, *, stock_actor, stock_texture_token, library=None,
         keep_ivory=True, tint_only=False):
    """Build the separate asset set for library skin `key` and record it in the registry."""
    skins = runpy.run_path(str(HERE / 'custom-skins1315.py'))
    library = Path(library) if library else skins['LIBRARY']
    skins['load_registry'].__globals__['LIBRARY'] = library
    registry = skins['load_registry']()
    if key not in registry['skins']:
        raise ValueError('Unknown custom skin: ' + key)
    if not re.fullmatch(r'[A-Za-z0-9]{3,24}', model_token) or not re.fullmatch(r'[A-Za-z0-9]{3,24}', texture_token):
        raise ValueError('Invalid token')
    record = json.loads((library / key / 'skin.json').read_text())
    regions = {r['region']: r['color'] for r in record['entry'].get('region_effects', [])}
    if set(regions) != set('ABC'):
        raise ValueError('Skin needs three region colours')

    pack = runpy.run_path(str(HERE / 'patch-preview-assets.py'))
    assets = Path(registry.get('assets') or r'E:\Program Files (x86)\Steam\steamapps\common\H1Z1\Resources\Assets')
    entries = {}
    for archive in sorted(assets.glob('*.pack2')):
        for row in pack['index'](archive)[1]:
            entries[row[0]] = (archive, row)

    def stock(name):
        return pack['decode'](pack['stored'](*entries[pack['name_hash'](name)]))

    def absent(name):
        if pack['name_hash'](name) in entries:
            raise ValueError('Forked asset would shadow a stock file: ' + name)
        return name

    sys.path.insert(0, str(RESEARCH))
    import ddsutil
    stock_stem = re.sub(r'\.adr$', '', stock_actor.replace('<gender>', ''), flags=re.I)  # e.g. Survivor_Head_Mask_Pumpkin
    old_name = stock_stem.split('_')[-1]                                                     # Pumpkin
    files, actors = {}, {}
    for gender in ('Male', 'Female'):
        actor_name = stock_actor.replace('<gender>', gender)
        xml = stock(actor_name).decode('utf8')
        for mesh in set(re.findall(r'fileName="([^"]+\.dme)"', xml)):
            forked = absent(re.sub(re.escape(old_name), model_token, mesh, flags=re.I))
            files[forked] = _retoken(stock(mesh), stock_texture_token, texture_token)
            xml = xml.replace(f'fileName="{mesh}"', f'fileName="{forked}"')
        for palette in set(re.findall(r'paletteName="([^"]+\.dma)"', xml)):
            forked = absent(re.sub(re.escape(old_name), model_token, palette, flags=re.I))
            files[forked] = _retoken(stock(palette), stock_texture_token, texture_token)
            xml = xml.replace(f'paletteName="{palette}"', f'paletteName="{forked}"')
        textures = set(re.findall(r'textureName="([^"]*' + re.escape(stock_texture_token) + r'[^"]*\.dds)"', xml))
        for texture in textures:
            xml = xml.replace(f'textureName="{texture}"', f'textureName="{texture.replace(stock_texture_token, texture_token)}"')
        forked_actor = absent(re.sub(re.escape(old_name) + r'(?=\.adr$)', model_token, actor_name, flags=re.I))
        files[forked_actor] = xml.encode('utf8')
        actors[gender] = forked_actor
        for texture in textures:
            target = absent(texture.replace(stock_texture_token, texture_token))
            if target in files:
                continue
            if texture.endswith('_C.dds') and not tint_only:
                original = stock(texture)
                width, height, decoded = ddsutil.decode_dds(original)[:3]
                files[target] = recolour_dxt1(original, gold_recolour(
                    regions, average_tone(decoded, width, height), keep_ivory=keep_ivory))
            else:
                files[target] = stock(texture)  # own copy: later tuning never touches the stock map

    generic = re.sub(r'^Survivor(Male|Female)_', 'Survivor<gender>_', actors['Male'])
    if generic.replace('<gender>', 'Female').lower() != actors['Female'].lower():
        raise ValueError('Male and female actors do not share a name')
    folder = library / MODELS / key
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    for name, data in files.items():
        (folder / name).write_bytes(data)
    registry['skins'][key]['model'] = {'actor': generic, 'files': sorted(files), 'regions': regions,
                                        'forkedFrom': stock_actor, 'bakedTint': True}
    skins['save_registry'](registry)
    return registry['skins'][key]['model']


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('key')
    parser.add_argument('--model-token', required=True, help='replaces the stock model name, e.g. PumpkinGold')
    parser.add_argument('--texture-token', required=True, help='same length as --stock-texture-token')
    parser.add_argument('--stock-actor', default='Survivor<gender>_Head_Mask_Pumpkin.adr')
    parser.add_argument('--stock-texture-token', default='PumpkinMask')
    parser.add_argument('--weapon-texture-file', type=Path, help='fork a weapon and replace its colour map with this PNG')
    parser.add_argument('--size', type=int, default=512, help='base colour-map size for --weapon-texture-file')
    parser.add_argument('--no-ivory', action='store_true', help='recolour bright neutral areas too')
    parser.add_argument('--tint-only', action='store_true',
                        help='keep the stock diffuse and let the shader tint supply the colour')
    arguments = parser.parse_args()
    function = fork_weapon_texture if arguments.weapon_texture_file else fork
    options = {'stock_actor': arguments.stock_actor, 'stock_texture_token': arguments.stock_texture_token}
    if arguments.weapon_texture_file:
        options.update(texture_file=arguments.weapon_texture_file, size=arguments.size)
    else:
        options.update(tint_only=arguments.tint_only, keep_ivory=not arguments.no_ivory)
    print(json.dumps(function(arguments.key, arguments.model_token, arguments.texture_token, **options), indent=1))
