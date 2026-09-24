// Pack a zone packet exactly as the zone server would (1080 tables + protocol1087 patches +
// 1087 opcode remap) and print it as hex. Used by the offline decoder checks.
//   node tools/pack_packet.js <packet name> [json data]
const path = require("node:path");
process.chdir(path.join(__dirname, ".."));
const { H1Z1Protocol } = require("h1z1-server/out/protocols/h1z1protocol");
const p1087 = require("../protocol1087");
p1087.apply();
const protocol = new H1Z1Protocol("ClientProtocol_1080");
p1087.remapOpcodes(protocol.H1Z1Packets);

function pack(name, data) {
  const bytes = protocol.pack(name, data);
  if (!bytes) throw new Error(`could not pack ${name}`);
  return Buffer.from(bytes);
}
module.exports = { pack, protocol };

if (require.main === module) {
  const [name, json] = process.argv.slice(2);
  process.stdout.write(pack(name, json ? JSON.parse(json) : {}).toString("hex") + "\n");
}
