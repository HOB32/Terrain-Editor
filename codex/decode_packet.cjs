// Decode zone/login packets with the same tables our servers speak.
//   node codex/decode_packet.cjs <client> <hex> [<hex> ...]
//   echo '{"client":"kotk1087","hex":"..."}' | node codex/decode_packet.cjs --stdin   (one JSON per line)
// clients: kotk1087 (h1emu ClientProtocol_1080 + protocol1087.js patches + the 1087 opcode remap,
//          exactly what launcher/server sends), js1080 (plain h1emu 1080), h1z1_860, login11, login9.
// Output per packet: {name, opcode, consumed, length, leftover, data} or {error, candidates}.
// "leftover" > 0 means the bytes run past the schema: the layout differs from the table.
const path = require("node:path");
const HUB = path.join(__dirname, "..");
const SERVER = path.join(HUB, "launcher", "server");
const DataSchema = require(path.join(SERVER, "node_modules", "h1z1-dataschema")).default;
const { H1Z1Protocol } = require(path.join(SERVER, "node_modules", "h1z1-server", "out", "protocols", "h1z1protocol"));

const cache = {};
function protocolFor(client) {
  if (cache[client]) return cache[client];
  let p;
  if (client === "kotk1087") {
    const p1087 = require(path.join(SERVER, "protocol1087"));
    p1087.apply();
    p = new H1Z1Protocol("ClientProtocol_1080");
    p1087.remapOpcodes(p.H1Z1Packets);
  } else if (client === "js1080") {
    p = new H1Z1Protocol("ClientProtocol_1080");
  } else if (client === "h1z1_860") {
    p = new H1Z1Protocol("ClientProtocol_860");
  } else if (client === "login11" || client === "login9") {
    const mod = require(path.join(SERVER, "node_modules", "h1z1-server", "out", "packets", "LoginUdp",
      client === "login11" ? "LoginUdp_11" : "LoginUdp_9", "loginpackets"));
    p = { login: true, Packets: mod.Packets || mod.packetDescriptors, Types: mod.PacketTypes || mod.packetTypes };
  } else {
    throw new Error(`unknown client ${client}`);
  }
  return (cache[client] = p);
}

function clean(v) {
  if (typeof v === "bigint") return v.toString();
  if (Buffer.isBuffer(v)) return { buffer: v.toString("hex").slice(0, 512), length: v.length };
  if (v instanceof Float32Array || v instanceof Uint8Array) return Array.from(v);
  if (Array.isArray(v)) return v.map(clean);
  if (v && typeof v === "object") return Object.fromEntries(Object.entries(v).map(([k, x]) => [k, clean(x)]));
  return v;
}

function decode(client, hex) {
  const data = Buffer.from(hex.replace(/[^0-9a-f]/gi, ""), "hex");
  if (!data.length) return { error: "no bytes" };
  const p = protocolFor(client);
  let packet, offset;
  if (p.login) {
    packet = p.Packets[data[0]];
    offset = 1;
  } else {
    try {
      [packet, offset] = p.resolveOpcode(data[0], data);
    } catch (e) {
      return { error: `opcode: ${e.message}`, length: data.length };
    }
  }
  if (!packet) return { error: `no packet for opcode 0x${data.subarray(0, 3).toString("hex")}`, length: data.length };
  const out = { name: packet.name, opcode: `0x${(packet.type ?? data[0]).toString(16)}`, length: data.length, offset };
  if (!packet.schema) return { ...out, note: "hand-written parser (no schema)" };
  try {
    const r = DataSchema.parse(packet.schema, data, offset);
    const consumed = offset + (r.length ?? 0);
    return { ...out, consumed, leftover: data.length - consumed, data: clean(r.result) };
  } catch (e) {
    return { ...out, error: `parse: ${e.message}` };
  }
}

module.exports = { decode };

if (require.main === module) {
  const args = process.argv.slice(2);
  if (args[0] === "--stdin") {
    const rl = require("node:readline").createInterface({ input: process.stdin });
    rl.on("line", (line) => {
      if (!line.trim()) return;
      let req;
      try { req = JSON.parse(line); } catch { req = {}; }
      let res;
      try { res = decode(req.client, req.hex || ""); } catch (e) { res = { error: e.message }; }
      process.stdout.write(JSON.stringify({ id: req.id, ...res }) + "\n");
    });
  } else {
    const [client, ...hexes] = args;
    for (const h of hexes) process.stdout.write(JSON.stringify(decode(client, h), null, 1) + "\n");
  }
}
