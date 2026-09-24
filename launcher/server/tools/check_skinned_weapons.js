// Offline check: every custom weapon skin the gear menu offers resolves, the way the zone server
// resolves it for the combat training kit (zoneserver.js skinnedWeapon -> ensureWearableDef),
// to a Weapon item with a model the client has.
//   node tools/check_skinned_weapons.js
const path = require("node:path");
process.chdir(path.join(__dirname, ".."));
const fs = require("node:fs");
const protocol1087 = require("../protocol1087");
const dynamic = JSON.parse(JSON.stringify(require("h1z1-server/data/2016/sampleData/dynamicappearance.json")));
protocol1087.mergeCustomAppearance(dynamic);
const rows = (file) => {
  const lines = fs.readFileSync(file, "latin1").split(/\r?\n/).filter(Boolean);
  const head = lines[0].replace(/^#\*/, "").split("^");
  return lines.slice(1).map((l) => Object.fromEntries(l.split("^").map((v, i) => [head[i], v])));
};
const conversions = rows("data/custom/AcctItemConversions.txt");
const items = Object.fromEntries(rows("data/custom/ClientItemDefinitions.txt").map((r) => [r.ID, r]));
const base = { 1405: 2229, 6: 10, 1374: 1374, 1718: 1718 }; // weapon PARAM1 -> kit gun (as in the menu grid)
let ok = 0, bad = 0;
for (const c of conversions) {
  const weapon = protocol1087.skinWearable(c.ACCOUNT_ITEM_ID);
  const def = items[weapon];
  const look = protocol1087.skinAppearance(weapon, 2, dynamic);
  const good = def?.CODE_FACTORY_NAME === "Weapon" && look?.modelName?.startsWith("Skin_");
  good ? ok++ : bad++;
  if (!good || ok <= 4) {
    console.log(`${good ? "ok " : "BAD"} skin ${c.ACCOUNT_ITEM_ID} -> weapon ${weapon} (${def?.CODE_FACTORY_NAME}, PARAM1 ${def?.PARAM1} = kit gun ${base[def?.PARAM1] ?? "?"}) model ${look?.modelName}`);
  }
}
console.log(`${ok} skins resolve to a skinned weapon with a skin model, ${bad} do not`);
process.exit(bad ? 1 : 0);
