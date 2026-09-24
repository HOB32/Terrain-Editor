"""abcdump.py <file.gfx|swf> <method-name-regex> - disassemble ActionScript 3 methods in a GFx/SWF.

Part of the offline reverse-engineering kit: the KotK menus (UIRoot.gfx etc.) are Flash, and
their logic (what a button does, what an event handler calls) lives in DoABC bytecode.
Prints each matching method's instructions with names/strings resolved from the constant pool.
"""
import re
import struct
import sys
import zlib


class R:
    def __init__(self, b, at=0):
        self.b, self.at = b, at

    def u8(self):
        v = self.b[self.at]; self.at += 1; return v

    def u16(self):
        v = struct.unpack_from('<H', self.b, self.at)[0]; self.at += 2; return v

    def u30(self):
        v, shift = 0, 0
        while True:
            byte = self.u8()
            v |= (byte & 0x7f) << shift
            if not byte & 0x80 or shift >= 28:
                return v
            shift += 7

    s32 = u30

    def s24(self):
        v = self.b[self.at] | self.b[self.at + 1] << 8 | self.b[self.at + 2] << 16
        self.at += 3
        return v - (1 << 24) if v & 0x800000 else v

    def d64(self):
        v = struct.unpack_from('<d', self.b, self.at)[0]; self.at += 8; return v

    def bytes(self, n):
        v = self.b[self.at:self.at + n]; self.at += n; return v


def swf_tags(data):
    sig = data[:3]
    body = data[8:]
    if sig in (b'CWS', b'CFX'):
        try:
            body = zlib.decompress(body)
        except zlib.error:
            pass  # gfx_unpacked: already inflated, signature left as-is
    r = R(body)
    nbits = r.b[0] >> 3
    r.at = (5 + 4 * nbits + 7) // 8 + 4
    while r.at < len(body):
        code_len = r.u16()
        code, length = code_len >> 6, code_len & 0x3f
        if length == 0x3f:
            length = struct.unpack_from('<I', body, r.at)[0]; r.at += 4
        yield code, body[r.at:r.at + length]
        r.at += length


class ABC:
    def __init__(self, b):
        r = R(b)
        r.u16(); r.u16()
        self.ints = [0] + [r.s32() for _ in range(max(r.u30() - 1, 0))]
        self.uints = [0] + [r.u30() for _ in range(max(r.u30() - 1, 0))]
        self.doubles = [0] + [r.d64() for _ in range(max(r.u30() - 1, 0))]
        n = r.u30()
        self.strings = [''] + [r.bytes(r.u30()).decode('utf-8', 'replace') for _ in range(max(n - 1, 0))]
        n = r.u30()
        self.ns = [''] + [(r.u8(), r.u30())[1] for _ in range(max(n - 1, 0))]
        n = r.u30()
        self.nss = [[]] + [[r.u30() for _ in range(r.u30())] for _ in range(max(n - 1, 0))]
        n = r.u30()
        self.mn = [None]
        for _ in range(max(n - 1, 0)):
            kind = r.u8()
            if kind in (0x07, 0x0D):
                ns, name = r.u30(), r.u30(); self.mn.append(self.strings[name])
            elif kind in (0x0F, 0x10):
                self.mn.append(self.strings[r.u30()])
            elif kind in (0x11, 0x12):
                self.mn.append('<rtqname-late>')
            elif kind in (0x09, 0x0E):
                name = r.u30(); r.u30(); self.mn.append(self.strings[name])
            elif kind in (0x1B, 0x1C):
                r.u30(); self.mn.append('<multiname-late>')
            elif kind == 0x1D:
                base = r.u30(); params = [r.u30() for _ in range(r.u30())]
                self.mn.append(f'{self.mn[base] if base < len(self.mn) else base}.<{params}>')
            else:
                raise ValueError(f'multiname kind {kind:#x}')
        self.methods = []
        for _ in range(r.u30()):
            pc = r.u30(); r.u30()
            for _ in range(pc): r.u30()
            name = r.u30(); flags = r.u8()
            if flags & 0x08:
                for _ in range(r.u30()): r.u30(); r.u8()
            if flags & 0x80:
                for _ in range(pc): r.u30()
            self.methods.append(self.strings[name])
        for _ in range(r.u30()):
            r.u30()
            for _ in range(r.u30()): r.u30(); r.u30()
        self.method_names = {}
        n_classes = r.u30()
        instances = []
        for _ in range(n_classes):
            name = r.u30(); r.u30(); flags = r.u8()
            if flags & 0x08: r.u30()
            for _ in range(r.u30()): r.u30()
            iinit = r.u30()
            self.method_names[iinit] = f'{self.mn[name]}.<init>'
            instances.append(self.mn[name])
            self._traits(r, self.mn[name])
        for i in range(n_classes):
            cinit = r.u30()
            self.method_names[cinit] = f'{instances[i]}.<cinit>'
            self._traits(r, instances[i])
        for _ in range(r.u30()):
            r.u30(); self._traits(r, 'script')
        self.bodies = {}
        for _ in range(r.u30()):
            m = r.u30(); r.u30(); r.u30(); r.u30(); r.u30()
            code = r.bytes(r.u30())
            for _ in range(r.u30()): r.u30(); r.u30(); r.u30(); r.u30(); r.u30()
            self._traits(r, None)
            self.bodies[m] = code

    def _traits(self, r, owner):
        for _ in range(r.u30()):
            name = r.u30(); kind = r.u8(); k = kind & 0x0f
            if k in (0, 6):
                r.u30(); r.u30()
                if r.u30(): r.u8()
            elif k in (1, 2, 3):
                r.u30(); m = r.u30()
                if owner:
                    self.method_names[m] = f'{owner}.{self.mn[name]}'
            elif k in (4, 5):
                r.u30(); r.u30()
            if kind & 0x40:
                for _ in range(r.u30()): r.u30()


# opcode -> (name, operand kinds): m multiname, s string, i int index, u u30, o s24 offset, b byte, a args
OPS = {0x02: ('nop', ''), 0x03: ('throw', ''), 0x09: ('label', ''), 0x10: ('jump', 'o'), 0x11: ('iftrue', 'o'),
       0x12: ('iffalse', 'o'), 0x13: ('ifeq', 'o'), 0x14: ('ifne', 'o'), 0x15: ('iflt', 'o'), 0x16: ('ifle', 'o'),
       0x17: ('ifgt', 'o'), 0x18: ('ifge', 'o'), 0x19: ('ifstricteq', 'o'), 0x1a: ('ifstrictne', 'o'),
       0x0c: ('ifnlt', 'o'), 0x0d: ('ifnle', 'o'), 0x0e: ('ifngt', 'o'), 0x0f: ('ifnge', 'o'),
       0x1b: ('lookupswitch', 'L'), 0x1c: ('pushwith', ''), 0x1d: ('popscope', ''), 0x1e: ('nextname', ''),
       0x20: ('pushnull', ''), 0x21: ('pushundefined', ''), 0x23: ('nextvalue', ''), 0x24: ('pushbyte', 'b'),
       0x25: ('pushshort', 'u'), 0x26: ('pushtrue', ''), 0x27: ('pushfalse', ''), 0x28: ('pushnan', ''),
       0x29: ('pop', ''), 0x2a: ('dup', ''), 0x2b: ('swap', ''), 0x2c: ('pushstring', 's'), 0x2d: ('pushint', 'i'),
       0x2e: ('pushuint', 'u'), 0x2f: ('pushdouble', 'd'), 0x30: ('pushscope', ''), 0x31: ('pushnamespace', 'u'),
       0x32: ('hasnext2', 'uu'), 0x40: ('newfunction', 'u'), 0x41: ('call', 'u'), 0x42: ('construct', 'u'),
       0x43: ('callmethod', 'uu'), 0x44: ('callstatic', 'uu'), 0x45: ('callsuper', 'mu'), 0x46: ('callproperty', 'mu'),
       0x47: ('returnvoid', ''), 0x48: ('returnvalue', ''), 0x49: ('constructsuper', 'u'), 0x4a: ('constructprop', 'mu'),
       0x4c: ('callproplex', 'mu'), 0x4e: ('callsupervoid', 'mu'), 0x4f: ('callpropvoid', 'mu'), 0x53: ('applytype', 'u'),
       0x55: ('newobject', 'u'), 0x56: ('newarray', 'u'), 0x57: ('newactivation', ''), 0x58: ('newclass', 'u'),
       0x59: ('getdescendants', 'm'), 0x5a: ('newcatch', 'u'), 0x5d: ('findpropstrict', 'm'), 0x5e: ('findproperty', 'm'),
       0x60: ('getlex', 'm'), 0x61: ('setproperty', 'm'), 0x62: ('getlocal', 'u'), 0x63: ('setlocal', 'u'),
       0x64: ('getglobalscope', ''), 0x65: ('getscopeobject', 'b'), 0x66: ('getproperty', 'm'), 0x68: ('initproperty', 'm'),
       0x6a: ('deleteproperty', 'm'), 0x6c: ('getslot', 'u'), 0x6d: ('setslot', 'u'), 0x70: ('convert_s', ''),
       0x73: ('convert_i', ''), 0x74: ('convert_u', ''), 0x75: ('convert_d', ''), 0x76: ('convert_b', ''),
       0x78: ('checkfilter', ''), 0x80: ('coerce', 'm'), 0x82: ('coerce_a', ''), 0x85: ('coerce_s', ''),
       0x86: ('astype', 'm'), 0x87: ('astypelate', ''), 0x90: ('negate', ''), 0x91: ('increment', ''),
       0x93: ('decrement', ''), 0x95: ('typeof', ''), 0x96: ('not', ''), 0xa0: ('add', ''), 0xa1: ('subtract', ''),
       0xa2: ('multiply', ''), 0xa3: ('divide', ''), 0xa4: ('modulo', ''), 0xab: ('equals', ''), 0xac: ('strictequals', ''),
       0xad: ('lessthan', ''), 0xae: ('lessequals', ''), 0xaf: ('greaterthan', ''), 0xb0: ('greaterequals', ''),
       0xb1: ('instanceof', ''), 0xb2: ('istype', 'm'), 0xb3: ('istypelate', ''), 0xb4: ('in', ''),
       0xc0: ('increment_i', ''), 0xc1: ('decrement_i', ''), 0xc2: ('inclocal_i', 'u'), 0xd0: ('getlocal0', ''),
       0xd1: ('getlocal1', ''), 0xd2: ('getlocal2', ''), 0xd3: ('getlocal3', ''), 0xd4: ('setlocal0', ''),
       0xd5: ('setlocal1', ''), 0xd6: ('setlocal2', ''), 0xd7: ('setlocal3', ''), 0xef: ('debug', 'bubu'),
       0xf0: ('debugline', 'u'), 0xf1: ('debugfile', 's'), 0x08: ('kill', 'u'), 0x92: ('inclocal', 'u'),
       0x94: ('declocal', 'u'), 0xa5: ('lshift', ''), 0xa6: ('rshift', ''), 0xa7: ('urshift', ''), 0xa8: ('bitand', ''),
       0xa9: ('bitor', ''), 0xaa: ('bitxor', ''), 0x97: ('bitnot', ''), 0x71: ('esc_xelem', ''), 0x72: ('esc_xattr', ''),
       0x5f: ('finddef', 'm'), 0xc5: ('add_i', ''), 0xc6: ('subtract_i', ''), 0xc7: ('multiply_i', ''),
       0x6e: ('getglobalslot', 'u'), 0x6f: ('setglobalslot', 'u'), 0x81: ('coerce_b', ''), 0x83: ('coerce_i', ''),
       0x84: ('coerce_d', ''), 0x88: ('coerce_u', ''), 0x89: ('coerce_o', '')}


def disasm(abc, code):
    r = R(code)
    out = []
    while r.at < len(code):
        at = r.at
        op = r.u8()
        name, kinds = OPS.get(op, (f'op_{op:02x}', ''))
        args = []
        if kinds == 'L':
            args.append(f'default {r.s24()}')
            for _ in range(r.u30() + 1):
                r.s24()
        else:
            for k in kinds:
                if k == 'm':
                    v = r.u30(); args.append(str(abc.mn[v]) if v < len(abc.mn) else f'mn{v}')
                elif k == 's':
                    args.append(repr(abc.strings[r.u30()]))
                elif k == 'i':
                    args.append(str(abc.ints[r.u30()]))
                elif k == 'd':
                    args.append(str(abc.doubles[r.u30()]))
                elif k == 'o':
                    off = r.s24(); args.append(f'-> {r.at + off}')
                elif k == 'b':
                    args.append(str(r.u8()))
                else:
                    args.append(str(r.u30()))
        out.append(f'{at:5}: {name} {" ".join(args)}')
    return out


def main(path, pattern):
    data = open(path, 'rb').read()
    rx = re.compile(pattern)
    for code, body in swf_tags(data):
        if code not in (72, 82):
            continue
        if code == 82:
            body = body[4:]
            body = body[body.index(b'\0') + 1:]
        try:
            abc = ABC(body)
        except (IndexError, ValueError) as error:
            print(f'(skipped an ABC block: {error})', file=sys.stderr)
            continue
        for m, name in sorted(abc.method_names.items(), key=lambda t: t[1]):
            if rx.search(name) and m in abc.bodies:
                print(f'==== {name}')
                print('\n'.join(disasm(abc, abc.bodies[m])))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
