"""Read installed English labels; no network or third-party packages required.

Lookup convention: Jenkins lookup2('Global.Text.' + numeric ID), as documented
by https://github.com/QuentinGruber/h1z1-string-finder .
"""
from pathlib import Path
from html import unescape
import re


def plain_label(text):
    """Game locale markup is presentation, not part of an item's searchable name."""
    return re.sub(r'<[^>]*>', '', unescape(str(text or ''))).strip()

MASK = 0xffffffff


def lookup2(text):
    data = text.encode('utf-8')
    a = b = 0x9e3779b9
    c = 0

    def mix(a, b, c):
        a = ((a-b-c) & MASK) ^ (c >> 13)
        b = ((b-c-a) & MASK) ^ ((a << 8) & MASK)
        c = ((c-a-b) & MASK) ^ (b >> 13)
        a = ((a-b-c) & MASK) ^ (c >> 12)
        b = ((b-c-a) & MASK) ^ ((a << 16) & MASK)
        c = ((c-a-b) & MASK) ^ (b >> 5)
        a = ((a-b-c) & MASK) ^ (c >> 3)
        b = ((b-c-a) & MASK) ^ ((a << 10) & MASK)
        c = ((c-a-b) & MASK) ^ (b >> 15)
        return a, b, c

    at = 0
    while len(data)-at >= 12:
        a = (a+int.from_bytes(data[at:at+4], 'little')) & MASK
        b = (b+int.from_bytes(data[at+4:at+8], 'little')) & MASK
        c = (c+int.from_bytes(data[at+8:at+12], 'little')) & MASK
        a, b, c = mix(a, b, c)
        at += 12
    tail = data[at:]
    a = (a+int.from_bytes(tail[:4], 'little')) & MASK
    b = (b+int.from_bytes(tail[4:8], 'little')) & MASK
    c = (c+len(data)+(int.from_bytes(tail[8:], 'little') << 8)) & MASK
    return mix(a, b, c)[2]


class Labels:
    def __init__(self, assets):
        self.path = Path(assets).parent.parent / 'Locale' / 'en_us_data.dat'
        self.strings = {}
        if self.path.is_file():
            if self.path.stat().st_size > 32*1024*1024:
                raise ValueError('Locale file exceeds supported size')
            for line in self.path.read_text(encoding='utf-8-sig').splitlines():
                fields = line.split('\t', 2)
                if len(fields) == 3 and fields[0].isdigit():
                    self.strings[int(fields[0])] = fields[2]

    def get(self, identifier):
        value = self.strings.get(lookup2('Global.Text.'+str(identifier))) if identifier else None
        return plain_label(value) if value is not None else None
