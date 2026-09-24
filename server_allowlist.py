"""Let the local server accept a pack the hub built.

The client sends the server a name and CRC32 for every pack file it has, and
ZoneServer2016's handleAssetCheck kicks it for anything the server does not
recognise - "Failed asset integrity check - Unauthorized file". An overlay pack
is by definition a file the stock list has never heard of, so every overlay the
hub installs, skins included, is a kick waiting to happen the moment asset
validation is on. The server has the answer built in: config.yaml's fairplay
allowedPacks, a list of {file_name, crc32_hash} that are permitted but not
required. This writes the entry for a pack the hub just built.

The hashes are matched as plain strings (fairplaymanager.ts validateFile), and
the shipped AllowedFileHashes.json spells them as 8 lowercase hex digits, so
that is the form used here.
"""
import re
import zlib
from pathlib import Path

DEFAULT_CONFIG = Path(r'C:\Users\Scott\Projects\local-test-h1z1\config.yaml')
SECTION = re.compile(r'^(?P<indent>\s*)allowedPacks:\s*$', re.M)


def crc32_hash(path):
    """The CRC32 of a whole file, spelled the way the server's own list spells it."""
    digest = 0
    with open(path, 'rb') as source:
        while block := source.read(1024*1024):
            digest = zlib.crc32(block, digest)
    return f'{digest & 0xffffffff:08x}'


def entry_for(path):
    path = Path(path)
    return {'file_name': path.name, 'crc32_hash': crc32_hash(path)}


def _lines_of(text, start, indent):
    """The existing entries under a list key, as (name, hash, line range)."""
    out = []
    lines = text[start:].split('\n')
    for offset, line in enumerate(lines):
        if line.strip() and not line.startswith(indent + ' ') and not line.startswith(indent + '-'):
            break
        found = re.match(r'\s*-\s*file_name:\s*"?([^"\s]+)"?', line)
        if found:
            name = found.group(1)
            following = lines[offset+1] if offset+1 < len(lines) else ''
            digest = re.match(r'\s*crc32_hash:\s*"?([0-9a-fA-F]*)"?', following)
            out.append((name, digest.group(1) if digest else '', offset))
    return out


def register(pack, config=DEFAULT_CONFIG, remove=False):
    """Add (or remove) a pack in the server's allowedPacks. Returns what changed.

    Rewrites only the allowedPacks block and leaves the rest of the file, its
    comments included, exactly as it was.
    """
    config = Path(config)
    if not config.is_file():
        raise ValueError(f'No server config at {config}. Point --server-config at one, or add the '
                         'entry by hand under fairplay.allowedPacks.')
    wanted = entry_for(pack)
    text = config.read_text(encoding='utf-8')
    found = SECTION.search(text)
    if not found:
        raise ValueError(f'{config} has no fairplay allowedPacks list to add to.')
    indent = found.group('indent')
    start = found.end() + 1
    existing = _lines_of(text, start, indent)
    same = [e for e in existing if e[0].lower() == wanted['file_name'].lower()]
    if remove:
        if not same:
            return {'changed': False, 'reason': 'that pack was not in allowedPacks', **wanted}
    elif same and same[0][1].lower() == wanted['crc32_hash']:
        return {'changed': False, 'reason': 'already allowed with this exact checksum', **wanted}

    keep = [(name, digest) for name, digest, _ in existing if name.lower() != wanted['file_name'].lower()]
    if not remove:
        keep.append((wanted['file_name'], wanted['crc32_hash']))
    # Sorted because the config says these must be in numerical order.
    block = ''.join(f'{indent}- file_name: "{name}"\n{indent}  crc32_hash: "{digest}"\n'
                    for name, digest in sorted(keep))
    ending = start
    for line in text[start:].split('\n'):
        if line.strip() and not line.startswith(indent + ' ') and not line.startswith(indent + '-'):
            break
        ending += len(line) + 1
    updated = text[:start] + block + text[ending:]
    backup = config.with_suffix(config.suffix + '.before-allowlist')
    if not backup.exists():
        backup.write_text(text, encoding='utf-8')
    config.write_text(updated, encoding='utf-8')
    return {'changed': True, 'config': str(config), 'backup': str(backup),
            'action': 'removed' if remove else 'allowed', 'allowed_now': len(keep), **wanted}
