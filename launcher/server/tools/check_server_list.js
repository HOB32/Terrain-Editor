// Offline check of the server list the login server sends (no game needed). Packs the menu
// world plus the combat training world (loginserver.js withTrainingWorld) with h1z1-server's
// LoginUdp_11 schema, then decodes the bytes the way the 1087 CLIENT does - array reader
// H1Z1.exe 0xae3400: u32 count, then per server the record (0xae3070)
//   u64 (id + state), u8 locked, string name, u32 nameId, string description,
//   u32 descriptionId, u32 reqFeatureId, string serverInfo, u32 populationLevel,
//   string populationData, string AccessExpression
// followed by u8 allowedAccess (0xae34ad). An element a byte long or short throws every later
// server off, so the check fails unless both servers decode cleanly and the bytes are used exactly.
//   node tools/check_server_list.js
const path = require("node:path");
process.chdir(path.join(__dirname, ".."));
const fs = require("node:fs");
const DataSchema = require("h1z1-dataschema").default;
const source = fs.readFileSync("loginserver.js", "utf8");
const { packetDescriptors } = require("h1z1-server/out/packets/LoginUdp/LoginUdp_11/loginpackets");
const schema = Object.values(packetDescriptors).find((d) => d.name === "ServerListReply").schema;

const menu = {
  serverId: 1, serverState: 2, locked: false, name: "", nameId: 193, description: "", descriptionId: 193,
  reqFeatureId: 0, serverInfo: '<ServerInfo Region="CharacterCreate.RegionEu" Subregion="UI.SubregionEu" IsRecommended="1" />',
  populationLevel: 0,
  populationData: '<Population PctCap="0" PingAdr="127.0.0.1:1117" Rulesets="" Mode="0" IsLogin="1" IsWL="0" IsEvt="0" PL="0" DC="LVS" PopLock="0" GP="100" BP="175" MaxPop="4000" Subregion="US"><Fac IsList="1"/></Population>',
  allowedAccess: true
};
const body = source.match(/withTrainingWorld\(servers\) \{[\s\S]*?\n  \}\n/)[0];
const withTrainingWorld = new Function("TRAINING_PORT", "TRAINING_SERVER_ID", "TRAINING_MODE", `return function ${body}`)(1118, 2, 15);
const bytes = DataSchema.pack(schema, { servers: withTrainingWorld([menu]) }).data;

// Client-side decode (0xae3400: u32 count, then 0xae3070 record + u8 allowedAccess each).
let at = 0;
const u8 = () => bytes.readUInt8(at++);
const u32 = () => { const v = bytes.readUInt32LE(at); at += 4; return v; };
const str = () => { const n = u32(); if (n > 100000 || at + n > bytes.length) throw new Error(`bad string length ${n} at ${at - 4}`); const s = bytes.toString("latin1", at, at + n); at += n; return s; };
let ok = true;
try {
  const count = u32();
  const servers = [];
  for (let i = 0; i < count; i++) {
    const id = u32(), state = u32(), locked = u8();
    const name = str(); u32(); str(); u32(); u32(); str(); u32();
    const population = str(); str();
    const allowed = u8();
    servers.push({ id, state, locked, name, population, allowed });
  }
  for (const s of servers) {
    const attrs = (s.population.match(/(PingAdr|Mode|IsLogin|Rulesets)="[^"]*"/g) || []).join(" ");
    console.log(`server ${s.id} ${JSON.stringify(s.name)} state=${s.state} locked=${s.locked} allowed=${s.allowed} ${attrs}`);
  }
  const training = servers.find((s) => /Mode="15"/.test(s.population));
  ok = at === bytes.length && servers.length === 2 && training?.id === 2 && training.locked === 0 && training.allowed === 1 &&
    /PingAdr="127\.0\.0\.1:1118"/.test(training.population) && /Rulesets="[^"]*Training/.test(training.population);
  console.log(`bytes ${bytes.length}, client read ${at}`);
} catch (e) {
  ok = false;
  console.log(`client-side decode failed: ${e.message}`);
}
console.log(ok ? "ok: the client reads both worlds cleanly, Training (game mode 15) on :1118" : "BAD: the client would misread the server list");
process.exit(ok ? 0 : 1);
