"""pack_relayout.py <pack> ... - rewrite overlay packs in the client-safe layout (same files, same
bytes): see pack1tool.write_archive and pack_startup_check.py. Every file is read back and
compared, and the start-up check must pass, before the original is replaced."""
import sys
from pathlib import Path

import pack1tool
import pack_startup_check


def relayout(path):
    path = Path(path)
    info = pack1tool.read_archive(str(path))
    with open(path, 'rb') as handle:
        files = [(e['name'], pack1tool.read_asset(handle, e)) for e in info['entries']]
    temp = path.with_suffix('.pack.tmp')
    pack1tool.write_archive(temp, files)
    check = pack1tool.read_archive(str(temp))
    original = dict(files)
    with open(temp, 'rb') as handle:
        for entry in check['entries']:
            if pack1tool.read_asset(handle, entry) != original[entry['name']]:
                temp.unlink()
                raise ValueError(f'{path.name}: {entry["name"]} did not read back intact')
    if len(check['entries']) != len(files):
        temp.unlink()
        raise ValueError(f'{path.name}: file count changed')
    problem = pack_startup_check.check(temp)
    if problem:
        temp.unlink()
        raise ValueError(f'{path.name}: still fails the start-up check: {problem}')
    temp.replace(path)
    print(f'{path.name}: {len(files)} files in {check["chunks"]} chunks, start-up check OK')


if __name__ == '__main__':
    for p in sys.argv[1:]:
        relayout(p)
