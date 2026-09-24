"""z1br_restore_textures.py [Assets_261.pack] - put back textures the skin meshes reference but the
overlay lacks (an earlier z1br_patch deleted alias-only textures the .dme/.dma still named).
Each missing Skin_<id>_<name>.dds becomes a copy of the depot's own <name>.dds (the skin build
made them as private copies of stock textures). Rewritten in the client-safe layout and checked."""
import re
import sys
from pathlib import Path

import pack1tool
import pack_startup_check
import z1br_patch


def restore(pack_path):
    pack_path = Path(pack_path)
    info = pack1tool.read_archive(str(pack_path))
    with open(pack_path, 'rb') as handle:
        files = {e['name']: pack1tool.read_asset(handle, e) for e in info['entries']}
    stock = z1br_patch.DepotReader(pack_path.parent)
    wanted = set()
    for name, data in files.items():
        if name.lower().endswith(('.dme', '.dma', '.adr')):
            wanted |= {m.decode('latin-1') for m in re.findall(rb'[\w\-]+\.dds', data)}
    added, unresolved = [], []
    for texture in sorted(wanted):
        if texture in files or stock.index.get(texture.lower()):
            continue
        base = z1br_patch.split(texture)
        data = stock(base[1]) if base else None
        if data is None and base and base[1].lower().endswith('_pm.dds'):
            data = stock('white.dds')  # a pattern mask the depot lacks: white = no pattern
        if data is None:
            unresolved.append(texture)
            continue
        files[texture] = data
        added.append(texture)
    print(f'{pack_path.name}: restoring {len(added)} textures; unresolved {unresolved[:5]}')
    if not added:
        return
    temp = pack_path.with_suffix('.pack.tmp')
    pack1tool.write_archive(temp, sorted(files.items()))
    check = pack1tool.read_archive(str(temp))
    with open(temp, 'rb') as handle:
        bad = [e['name'] for e in check['entries'] if pack1tool.read_asset(handle, e) != files[e['name']]]
    problem = pack_startup_check.check(temp)
    if bad or problem or len(check['entries']) != len(files):
        temp.unlink()
        raise ValueError(f'rewrite failed: {bad[:3]} {problem}')
    temp.replace(pack_path)
    print(f'{pack_path.name}: {len(files)} files in {check["chunks"]} chunks, start-up check OK')


if __name__ == '__main__':
    restore(sys.argv[1] if len(sys.argv) > 1 else
            r'C:\Program Files (x86)\Steam\steamapps\content\app_433850\depot_433851\Resources\Assets\Assets_261.pack')
