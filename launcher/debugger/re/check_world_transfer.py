"""check_world_transfer.py - run the client's zone 0xa7 handler (H1Z1.exe 0xae4050) on the world
transfer packet the zone server sends (protocol1087.worldTransferPacket) and report whether it
decodes the whole packet: execution reaching 0xae4551 means the applicationData parse succeeded
with nothing left over (the next steps store it and set the World Transfer flag).
    py -3 check_world_transfer.py
"""
import subprocess
import sys
from pathlib import Path

import h1emu
from unicorn import UC_HOOK_CODE

SERVER = Path(__file__).resolve().parents[2] / 'server'
node = next(p for p in (r'C:\Program Files\nodejs\node.exe', 'node') if Path(p).exists() or p == 'node')
hexdata = subprocess.run([node, 'tools/world_transfer_packet.js'], cwd=SERVER, capture_output=True, text=True,
                         check=True).stdout.strip()
data = bytes.fromhex(hexdata)
print(f'packet {len(data)} bytes: {hexdata[:64]}...')


def run(packet):
    emu = h1emu.Emu()
    seen = set()
    marks = {0xae4551: 'parsed whole packet (reaches the transfer step)', 0xae4588: 'rejected / left',
             0xae4500: 'sub-opcode 0x0d case'}

    def on_code(uc, address, size, _):
        rva = address - h1emu.BASE
        if rva in marks:
            seen.add(rva)
    emu.uc.hook_add(UC_HOOK_CODE, on_code, begin=h1emu.BASE + 0xae4500, end=h1emu.BASE + 0xae4590)
    ptr = h1emu.IO + 0x1000
    emu.uc.mem_write(ptr, packet)
    emu.call(0xae4050, rcx=ptr, rdx=len(packet))
    return [marks[r] for r in sorted(seen)], emu.fault


steps, fault = run(data)
print('real packet  :', steps, fault or '')
bad, _ = run(data + b'\0')
print('+1 junk byte :', bad)
ok = any('whole packet' in s for s in steps) and not any('whole packet' in s for s in bad)
print('OK: the client accepts the world transfer packet exactly' if ok else 'BAD')
sys.exit(0 if ok else 1)
