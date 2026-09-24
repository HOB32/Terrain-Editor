// Offline check of ReferenceData.DynamicAppearance for the 1087 client, no game needed.
// Packs the packet the way the zone server does, then walks it with the client's decoder
// layout (H1Z1.exe 0x389f10 -> 0x387510/0x3701a0, 0x37eb20/0x37d990, 0x37fdb0/0x378dc0):
//   u8 0x17, u8 0x06,
//   items:      u32 n, n x { u32 key, 6 x u32 }
//   groups:     u32 n, n x { u32 key, u32 m, m x u32 }
//   parameters: u32 n, n x { u32 key, string, 5 x u32, u8, string, u32 }
// and reports the counts and any bytes left over (the client drops a misaligned tail).
//   node tools/check_dynamic_appearance.js
const path = require("node:path");
process.chdir(path.join(__dirname, ".."));
const protocol1087 = require("../protocol1087");
protocol1087.apply();
const DataSchema = require("h1z1-dataschema").default;
const { referenceDataPackets } = require("h1z1-server/out/packets/ClientProtocol/ClientProtocol_1080/referenceData");
// What the zone server sends: h1z1-server's data plus the custom skins (zoneserver.js start()).
const data = JSON.parse(JSON.stringify(require("h1z1-server/data/2016/sampleData/dynamicappearance.json")));
const customLooks = protocol1087.mergeCustomAppearance(data);

const schema = referenceDataPackets.find((p) => p[0] === "ReferenceData.DynamicAppearance")[2].fields;
const body = DataSchema.pack(schema, {
  ITEM_APPEARANCE_DEFINITIONS: data.ITEM_APPEARANCE_DEFINITIONS,
  SHADER_SEMANTIC_DEFINITIONS: data.SHADER_SEMANTIC_DEFINITIONS,
  SHADER_PARAMETER_DEFINITIONS: data.SHADER_PARAMETER_DEFINITIONS
}).data;

let at = 0;
const u32 = () => { const v = body.readUInt32LE(at); at += 4; return v; };
const str = () => { const n = u32(); const s = body.toString("latin1", at, at + n); at += n; return s; };
const items = u32();
const sample = {};
const custom = [];
for (let i = 0; i < items; i++) {
  const row = [u32(), u32(), u32(), u32(), u32(), u32(), u32()];
  if (row[2] === 3728) sample[row[4]] = row;
  if (row[2] >= 60000) custom.push(row);
}
const groups = u32();
for (let i = 0; i < groups; i++) { u32(); const m = u32(); at += 4 * m; }
const params = u32();
for (let i = 0; i < params; i++) { u32(); str(); at += 20; at += 1; str(); u32(); }
console.log(`items ${items} (json ${data.ITEM_APPEARANCE_DEFINITIONS.length})`);
console.log(`shader groups ${groups} (json ${data.SHADER_SEMANTIC_DEFINITIONS.length})`);
console.log(`shader parameters ${params} (json ${data.SHADER_PARAMETER_DEFINITIONS.length})`);
console.log(`bytes ${body.length}, parsed ${at}, left over ${body.length - at}`);
console.log("suit jacket 3728 rows [key, ID, ITEM_ID, MODEL_ID, GENDER_ID, CLIENT_REQUIREMENT_ID, SHADER_GROUP]:", JSON.stringify(sample));
console.log(`custom skin rows ${custom.length} (data/custom ${customLooks}), first:`, JSON.stringify(custom[0] ?? null));
process.exit(body.length === at && custom.length === customLooks && groups === data.SHADER_SEMANTIC_DEFINITIONS.length ? 0 : 1);
