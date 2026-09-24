// Offline check of the Dev Hub's custom Z1BR skins (data/custom), no game needed:
// the rows the server grants, and ReferenceData.DynamicAppearance packed and walked
// with the client's layout (see check_dynamic_appearance.js).  node tools/check_custom_skins.js
const path = require("node:path");
process.chdir(path.join(__dirname, ".."));
const p = require("../protocol1087"); p.apply();
const owned = p.ownedAccountItems();
console.log("owned account items:", owned.length, "custom:", owned.filter((id) => id >= 60000).length);
const conv = p.readTable("AcctItemConversions.txt").filter((r) => Number(r.ACCOUNT_ITEM_ID) >= 60000);
console.log("custom conversions:", conv.length, "with finish:", conv.filter((r) => r.REWARD_ITEM_MATERIAL_EFFECT_ID !== "0").length);
console.log("skinWearable(first custom recipe) ->", p.skinWearable(conv[0].ACCOUNT_ITEM_ID), "expected", conv[0].REWARD_ITEM_ID);
const data = JSON.parse(JSON.stringify(require("h1z1-server/data/2016/sampleData/dynamicappearance.json")));
const before = data.ITEM_APPEARANCE_DEFINITIONS.length;
const added = p.mergeCustomAppearance(data);
const DataSchema = require("h1z1-dataschema").default;
const { referenceDataPackets } = require("h1z1-server/out/packets/ClientProtocol/ClientProtocol_1080/referenceData");
const schema = referenceDataPackets.find((x) => x[0] === "ReferenceData.DynamicAppearance")[2].fields;
const body = DataSchema.pack(schema, data).data;
let at = 0; const u32 = () => { const v = body.readUInt32LE(at); at += 4; return v; };
const str = () => { const n = u32(); at += n; };
const items = u32(); let custom = [];
for (let i = 0; i < items; i++) { const r = [u32(), u32(), u32(), u32(), u32(), u32(), u32()]; if (r[2] >= 60000) custom.push(r); }
const groups = u32(); for (let i = 0; i < groups; i++) { u32(); const m = u32(); at += 4 * m; }
const params = u32(); let neutral = 0;
for (let i = 0; i < params; i++) { const key = u32(); str(); at += 21; str(); u32(); }
console.log(`appearance items ${before} + ${added} = ${items}; custom rows parsed ${custom.length}; example [key,ID,ITEM,MODEL,GENDER,REQ,GROUP]:`, JSON.stringify(custom[0]));
console.log(`shader parameters ${params}; bytes ${body.length}, parsed ${at}, left over ${body.length - at}`);
process.exit(body.length === at ? 0 : 1);
