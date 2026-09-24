"""h1decoders.py - map the zone dispatcher's top-level opcodes to (ctor, decoder) or to a family handler.

Dispatcher 0x3fe560: idx = packet id - 3; case = byte table 0x4027ac[idx]; target = jump table 0x402514[case].
A plain case reads   lea rcx,[rbp+X]; call CTOR; ...; lea rdx,[rbp+S]; lea rcx,[rbp+X]; call DECODER
A family case calls a handler with (rcx=client, rdx=data, r8=length), directly or via a vtable.
    py h1decoders.py            -> prints json {opcode: {...}}
"""
import json
import re
import struct
import h1dis
import h1func

BYTE_TABLE, JUMP_TABLE = 0x4027ac, 0x402514


def case_target(op):
    b = h1dis.read(BYTE_TABLE, 0xf7)
    if not 3 <= op < 3 + 0xf7:
        return None
    c = b[op - 3]
    return struct.unpack_from("<I", h1dis.read(JUMP_TABLE + c * 4, 4), 0)[0]


def analyse(op):
    tgt = case_target(op)
    if tgt is None:
        return None
    ins = list(h1func.insns(tgt, tgt + 0x100))
    calls, leas = [], {}
    out = {"case": hex(tgt)}
    for i, x in enumerate(ins):
        s = x.op_str
        m = re.match(r"(rcx|rdx), \[(rbp|rsp) ([+-]) (0x[0-9a-f]+)\]", s) if x.mnemonic == "lea" else None
        if m:
            leas[m.group(1)] = f"{m.group(2)}{m.group(3)}{m.group(4)}"
        if x.mnemonic == "call":
            calls.append((x.op_str, dict(leas)))
            leas = {}
        if x.mnemonic == "jmp" and i > 2 and ("0x1404024d3" in s or "0x14040" in s):
            break
    direct = [(c, l) for c, l in calls if c.startswith("0x")]
    for i, (c, l) in enumerate(direct):
        if "rdx" in l and "rcx" in l:
            ctor = next((cc for cc, ll in direct[:i] if ll.get("rcx") == l["rcx"]), None)
            out.update(kind="plain", decoder=hex(int(c, 16) - h1func.BASE),
                       ctor=hex(int(ctor, 16) - h1func.BASE) if ctor else None)
            return out
    out.update(kind="family", calls=[c for c, _ in calls][:4])
    return out


if __name__ == "__main__":
    table = {}
    for op in range(3, 0xfa):
        r = analyse(op)
        if r:
            table[hex(op)] = r
    with open(__file__.replace("h1decoders.py", "decoders_top.json"), "w") as f:
        json.dump(table, f, indent=1)
    print(len(table), "opcodes")
