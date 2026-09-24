// Pack every zone packet the server sends (tools/sent_packets.json, or names on the command
// line) with its schema defaults plus the sample data in tools/packet_samples.json, the same
// way the zone server packs (1080 tables + protocol1087 patches + 1087 opcodes). Writes
// tools/packed_packets.json: { name: hex | "ERROR: ..." } for the decoder audit.
//   node tools/pack_all.js [names...]
const path = require("node:path");
const fs = require("node:fs");
process.chdir(path.join(__dirname, ".."));
const { pack } = require("./pack_packet");
const names = process.argv.length > 2 ? process.argv.slice(2) : JSON.parse(fs.readFileSync("tools/sent_packets.json", "utf8"));
let samples = {};
try {
  samples = JSON.parse(fs.readFileSync("tools/packet_samples.json", "utf8"));
} catch {}
const out = {};
for (const name of names) {
  try {
    out[name] = pack(name, samples[name] ?? {}).toString("hex");
  } catch (e) {
    out[name] = `ERROR: ${String(e.message).split("\n")[0]}`;
  }
}
fs.writeFileSync("tools/packed_packets.json", JSON.stringify(out, null, 1));
const errors = Object.values(out).filter((v) => v.startsWith("ERROR")).length;
console.log(`${names.length} packets, ${errors} could not be packed with defaults`);
