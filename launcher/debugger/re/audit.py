"""audit.py [packed.json] [name-filter] - run every packed zone packet through the 1087 client's own
decoder (h1emu) and classify it:
  ok            decoder consumed every byte, no error
  overrun       decoder wanted more bytes than sent (error flag)   -> layout mismatch
  short         bytes left over, decoder finished                  -> layout mismatch
  inconclusive  emulator faulted before the end (needs game state)
  unrouted      no decoder found for the opcode
Input: {name: hex} (tools/packed_packets.json from pack_all.js, or a captured session dump)."""
import json
import re
import struct
import sys
import h1dis
import h1emu

TOP = json.load(open(__file__.replace("audit.py", "decoders_top.json")))
SERVER = str(__import__("pathlib").Path(__file__).resolve().parents[2] / "server")  # launcher/server


def handler_for(entry):
    call = entry["calls"][0] if entry.get("calls") else None
    if not call:
        return None
    if call.startswith("0x"):
        return int(call, 16) - h1emu.BASE
    m = re.match(r"qword ptr \[rax \+ (0x[0-9a-f]+)\]", call)
    if m:
        ptr = struct.unpack("<Q", h1dis.read(h1emu.CLIENT_VTABLE + int(m.group(1), 16), 8))[0]
        return ptr - h1emu.BASE
    return None


def audit_one(data, this=None):
    op = data[0]
    entry = TOP.get(hex(op))
    if not entry:
        return {"status": "unrouted", "why": f"opcode {op:#x} not in dispatcher"}
    if entry.get("kind") == "plain":
        r = h1emu.decode(int(entry["decoder"], 16), data, int(entry["ctor"], 16) if entry.get("ctor") else None)
        route = f"decoder {entry['decoder']}"
    else:
        h = handler_for(entry)
        if h is None or h == 0x4024a6 - 0:
            return {"status": "unrouted", "why": f"family case {entry['case']} {entry.get('calls')}"}
        # 0x71fd50 = entity lookup by characterId ([client+0x38860]); "not found" sends the
        # Character family (0x402e70) down its own decoding switch instead of an entity vtable.
        r = h1emu.decode_handler(h, data, this=this, skip={0x71fd50: 0})
        route = f"handler {h:#x}"
    if r.get("consumed") is None:
        status = "inconclusive"
    elif r["error"]:
        status = "overrun"
    elif r["consumed"] == r["length"]:
        status = "ok"
    elif r.get("fault"):
        status = "inconclusive"
    else:
        status = "short"
    return {"status": status, "consumed": r.get("consumed"), "length": r["length"], "route": route,
            "fault": r.get("fault")}


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else SERVER + r"\tools\packed_packets.json"
    flt = sys.argv[2] if len(sys.argv) > 2 else ""
    packets = json.load(open(src))
    results = {}
    for name, hexdata in packets.items():
        if flt and flt not in name:
            continue
        if isinstance(hexdata, str) and hexdata.startswith("ERROR"):
            continue
        samples = [hexdata] if isinstance(hexdata, str) else hexdata  # capture files hold lists
        for h in samples[:3]:
            res = audit_one(bytes.fromhex(h))
            results.setdefault(name, []).append(res)
    order = {"overrun": 0, "short": 1, "inconclusive": 2, "unrouted": 3, "ok": 4}
    rows = sorted(results.items(), key=lambda kv: min(order[r["status"]] for r in kv[1]))
    counts = {}
    for name, rs in rows:
        r = rs[0]
        counts[r["status"]] = counts.get(r["status"], 0) + 1
        extra = f" {r.get('consumed')}/{r['length']}" if r.get("length") else ""
        why = r.get("why") or (r.get("fault") or "")[:70]
        print(f"{r['status']:12} {name:45}{extra:>12}  {r.get('route', '')}  {why if r['status'] != 'ok' else ''}")
    print(counts)
    json.dump(results, open(__file__.replace("audit.py", "audit_results.json"), "w"), indent=1)
