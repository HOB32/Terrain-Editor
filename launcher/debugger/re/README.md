# Offline client reverse-engineering kit

Checks the local server against the Z1BR client's own code without launching the game.
It needs `pip install --user capstone pefile unicorn`. The client exe is found the same
way the launcher finds it; set `H1Z1_EXE` to use another copy.

| Tool | What it does |
|---|---|
| `h1dis.py <rva>` | Disassemble H1Z1.exe at an RVA |
| `h1func.py <rva>` | Function bounds (.pdata) for an address |
| `h1reads.py <begin> <end>` | Stream reads, calls and stores of a decoder, in order |
| `h1calls.py <rva>` | Direct call/jmp sites to a function |
| `h1riprefs.py <rva>` | Code referencing a data address (strings, globals) |
| `h1strs.py <begin> <end>` | Strings a code range references |
| `h1findstr.py <text>` | RVA of a string in the exe |
| `h1fieldscan.py <disp>...` | Functions touching all the given `[reg+disp]` fields |
| `h1decoders.py` | Zone dispatcher (0x3fe560) opcode map, written to `decoders_top.json` |
| `h1emu.py` | Unicorn emulator for the client's packet decoders |
| `audit.py [packets.json] [filter]` | Run packets through the client's decoders (see below) |

## Packet audit

1. `node launcher/server/tools/make_samples.js`: realistic packet data from h1z1-server's own
   entity code (a character with a weapon kit, a vehicle).
2. `node launcher/server/tools/pack_all.js`: packs every packet the zone server sends, the
   way it sends them.
3. `py -3 launcher/debugger/re/audit.py`: runs each one through the client's decoder.

Real sessions work too. The launcher sets `Z1BR_PACKET_CAPTURE`, so every zone server
writes the first 3 instances of each packet it sent to
`%LOCALAPPDATA%\z1br-launcher\logs\<server>-packets.json`. Run
`audit.py %LOCALAPPDATA%\z1br-launcher\logs\training-packets.json`.

Results:
- **ok:** the decoder consumed every byte. Trustworthy, and calibrated: a packet one byte
  too long fails.
- **overrun / short:** a possible layout mismatch. Confirm by calling the decoder directly
  first. Decoders that walk the bytes themselves instead of through the stream struct can
  be misread in handler mode; ClientUpdate.ItemUpdate and Character.RespawnReply were
  false alarms.
- **inconclusive:** decoding needs live game objects (entity vtables, managers).
