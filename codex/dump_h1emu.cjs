// Dump every packet table in the installed h1z1-server (h1emu) as JSON, for codex/build.py.
//   node codex/dump_h1emu.cjs > out.json
// Output: [{protocol, name, opcode, schema}], schema being the h1z1-dataschema field list with
// custom pack/parse functions replaced by "<function>".
const path = require("node:path");
const root = process.env.H1Z1_SERVER ||
  path.join(__dirname, "..", "launcher", "server", "node_modules", "h1z1-server");
const tables = {
  ClientProtocol_1080: "out/packets/ClientProtocol/ClientProtocol_1080/h1z1packets",
  ClientProtocol_860: "out/packets/ClientProtocol/ClientProtocol_860/h1z1packets",
  LoginUdp_11: "out/packets/LoginUdp/LoginUdp_11/loginpackets",
  LoginUdp_9: "out/packets/LoginUdp/LoginUdp_9/loginpackets",
  Gateway: "out/packets/gatewaypackets",
};

function clean(value, depth = 0) {
  if (depth > 40) return "<deep>";
  if (typeof value === "function") return "<function>";
  if (typeof value === "bigint") return value.toString();
  if (Buffer.isBuffer(value)) return `<buffer ${value.length}>`;
  if (Array.isArray(value)) return value.map((v) => clean(v, depth + 1));
  if (value && typeof value === "object") {
    const out = {};
    for (const [k, v] of Object.entries(value)) out[k] = clean(v, depth + 1);
    return out;
  }
  return value;
}

const out = [];
for (const [protocol, rel] of Object.entries(tables)) {
  let mod;
  try {
    mod = require(path.join(root, rel));
  } catch (e) {
    process.stderr.write(`skip ${protocol}: ${e.message}\n`);
    continue;
  }
  const types = mod.PacketTypes || mod.packetTypes || {};
  const descriptors = mod.Packets || mod.packetDescriptors || {};
  const seen = new Set();
  for (const [name, type] of Object.entries(types)) {
    const d = descriptors[type] || {};
    out.push({ protocol, name, opcode: Number(type), schema: clean(d.schema ?? null), hasFn: typeof d.fn === "function" });
    seen.add(name);
  }
  for (const d of Object.values(descriptors)) {
    if (d && d.name && !seen.has(d.name)) out.push({ protocol, name: d.name, opcode: Number(d.type), schema: clean(d.schema ?? null) });
  }
}
// The table the KotK depot client actually gets from launcher/server: h1emu 1080 with the
// protocol1087.js layout patches and the opcode remap from the client's own registrar.
try {
  const p1087 = require(path.join(__dirname, "..", "launcher", "server", "protocol1087"));
  p1087.apply();
  const { H1Z1Protocol } = require(path.join(root, "out", "protocols", "h1z1protocol"));
  const proto = new H1Z1Protocol("ClientProtocol_1080");
  const before = { ...proto.H1Z1Packets.PacketTypes };
  const changed = p1087.remapOpcodes(proto.H1Z1Packets);
  const types = proto.H1Z1Packets.PacketTypes, descriptors = proto.H1Z1Packets.Packets;
  for (const [name, type] of Object.entries(types)) {
    const d = descriptors[type] || {};
    out.push({ protocol: "ClientProtocol_1087", name, opcode: Number(type), schema: clean(d.schema ?? null),
               hasFn: typeof d.fn === "function", moved: before[name] !== type ? before[name] : undefined });
  }
  for (const line of changed) {
    const m = line.match(/^(\S+) 0x[0-9a-f]+ dropped/);
    if (m) out.push({ protocol: "ClientProtocol_1087", name: m[1], opcode: -1, schema: null, dropped: true });
  }
} catch (e) {
  process.stderr.write(`skip ClientProtocol_1087: ${e.message}\n`);
}
process.stdout.write(JSON.stringify(out));
