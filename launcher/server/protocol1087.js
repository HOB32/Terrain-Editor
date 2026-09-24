// ClientProtocol_1087 (Z1BR / KotK client, H1Z1.exe built 2017-03-07) differences
// from h1z1-server's ClientProtocol_1080 tables, applied in place at startup.
//
// Each patch was found by attaching a debugger to the client, putting hardware
// breakpoints on its packet reader and comparing the read cursor with the byte
// offsets of the fields we send. RVAs are into the depot's H1Z1.exe.
const { basePackets } = require("h1z1-server/out/packets/ClientProtocol/ClientProtocol_1080/base");

function fieldsOf(packetName) {
  const packet = basePackets.find((p) => p[0] === packetName);
  if (!packet) throw new Error(`no packet ${packetName}`);
  return packet[2].fields;
}

function insertAfter(fields, afterName, field) {
  if (fields.some((f) => f.name === field.name)) return;
  const i = fields.findIndex((f) => f.name === afterName);
  if (i < 0) throw new Error(`no field ${afterName}`);
  fields.splice(i + 1, 0, field);
}

function remove(fields, name) {
  const i = fields.findIndex((f) => f.name === name);
  if (i >= 0) fields.splice(i, 1);
}

function apply() {
  // SendSelfToClient (reader 0x36b1b0). After the acquaintances loop the client
  // calls 0x382bc0: uint32 count + count * 0x278-byte entries (0x3779d0), then
  // reads recipes. Send it empty.
  const self = fieldsOf("SendSelfToClient")[0].fields;
  insertAfter(self, "acquaintances", {
    name: "kotkArray1",
    type: "array",
    defaultValue: [],
    fields: []
  });
  // No mounts list: after recipes the client (0x36bc35) only resets state and
  // reads the sendFirstTimeEvents byte.
  remove(self, "mounts");

  // SendZoneDetails (decoder 0x375350, handled in the dispatcher at 0x3feb74):
  // ends with two bools, IsInvitational and isDevServer. The client drops the
  // packet if any byte is left over or missing, so without isDevServer it never
  // sets the zone and crashes initialising an unnamed world (0x177cfec).
  insertAfter(fieldsOf("SendZoneDetails"), "isInvitational", {
    name: "isDevServer",
    type: "boolean",
    defaultValue: false
  });

  // ReferenceData.DynamicAppearance (0x1706; handler 0x40c160 case 6, decoder 0x389f10).
  // An item appearance body is six u32s (0x3701a0), in the client's column order
  // ID, ITEM_ID, MODEL_ID, GENDER_ID, CLIENT_REQUIREMENT_ID, SHADER_PARAMETER_GROUP_ID
  // (text loader 0x170b510). The 1080 table has no CLIENT_REQUIREMENT_ID, so every entry
  // was 4 bytes short: the item list parsed, but the shader groups and shader parameters
  // behind it came out as garbage and were dropped. Those hold every skin's colours and
  // print textures, and the client's own skin renderer needs them, which is why skins
  // showed uncoloured or blanked the slot. Shader groups (0x37d990) and parameters
  // (0x378dc0) already match the 1080 layout.
  const { referenceDataPackets } = require("h1z1-server/out/packets/ClientProtocol/ClientProtocol_1080/referenceData");
  const appearance = referenceDataPackets.find((p) => p[0] === "ReferenceData.DynamicAppearance")[2].fields
    .find((f) => f.name === "ITEM_APPEARANCE_DEFINITIONS").fields
    .find((f) => f.name === "ITEM_APPEARANCE_DATA").fields;
  insertAfter(appearance, "GENDER_ID", { name: "CLIENT_REQUIREMENT_ID", type: "uint32", defaultValue: 0 });
}

// Opcodes. data/client_packet_ids_1087.json is every packet registration in the
// client (registrar 0xadd2e0): [id, family name, sub-packet name]. A client id
// packs the bytes the server writes (big-endian, h1z1-server's getPacketTypeBytes)
// as b0<<8 | b2<<16 | b1<<24. Top-level opcodes match 1080, but sub-opcodes inside
// families shift (ClientUpdate lost an entry at 0x28, so NetworkProximityUpdatesComplete
// is 0x34 not 0x35 and the loading screen never drops). Every server packet whose
// name matches a client registration gets the client's bytes.
const norm = (s) => s.replace(/[^a-z0-9]/gi, "").toLowerCase();

function clientOpcodes() {
  const map = {};
  for (const [id, family, sub] of require("./data/client_packet_ids_1087.json")) {
    if (!family) continue;
    const fam = family.replace(/^.*cPacketId/, "").replace(/Base$/, "");
    const key = sub ? `${fam}.${sub.replace(/^.*(PacketId|Packet)/, "")}` : fam;
    const bytes = [(id >>> 8) & 0xff, (id >>> 24) & 0xff, (id >>> 16) & 0xff];
    bytes.baseOnly = !sub; // a family base entry only stands for a 1-byte opcode
    map[norm(key)] ??= bytes;
  }
  return map;
}

function remapOpcodes(table) {
  const client = clientOpcodes();
  const { PacketTypes, Packets } = table;
  const types = {};
  const changed = [];
  const confirmed = new Set();
  for (const [name, type] of Object.entries(PacketTypes)) {
    const bytes = [];
    for (let t = type; ; t >>>= 8) {
      bytes.unshift(t & 0xff);
      if (t >>> 8 <= 0) break;
    }
    const want = client[norm(name)];
    let next = type;
    // 3-byte ids with a non-zero last byte are nested a level deeper than the
    // client table records; leave them.
    if (want && bytes.length <= 3 && !(bytes.length === 3 && bytes[2] !== 0) && !(want.baseOnly && bytes.length > 1)) {
      next = want.slice(0, bytes.length).reduce((acc, b) => (acc << 8) | b, 0) >>> 0;
    }
    types[name] = next;
    if (want) confirmed.add(name);
  }
  // Collisions: a packet the client registers wins over one it does not have
  // (that one does not exist in 1087 and is dropped). Otherwise undo the remap.
  const dropped = [];
  for (let again = true; again; ) {
    again = false;
    const owners = {};
    for (const [name, t] of Object.entries(types)) (owners[t] ??= []).push(name);
    for (const names of Object.values(owners)) {
      if (names.length < 2) continue;
      const known = names.filter((n) => confirmed.has(n));
      const unknown = names.filter((n) => !confirmed.has(n));
      if (known.length === 1 && unknown.length) {
        for (const n of unknown) {
          delete types[n];
          dropped.push(n);
        }
      } else {
        for (const n of names) {
          if (types[n] !== PacketTypes[n]) {
            types[n] = PacketTypes[n];
            again = true;
          }
        }
      }
    }
  }
  for (const [name, t] of Object.entries(types)) {
    if (t !== PacketTypes[name]) changed.push(`${name} 0x${PacketTypes[name].toString(16)}->0x${t.toString(16)}`);
  }
  for (const n of dropped) changed.push(`${n} 0x${PacketTypes[n].toString(16)} dropped (not in 1087)`);
  const descriptors = { ...Packets };
  const moved = Object.keys(types).filter((n) => types[n] !== PacketTypes[n]);
  for (const name of [...moved, ...dropped]) {
    if (descriptors[PacketTypes[name]]?.name === name) delete descriptors[PacketTypes[name]];
  }
  for (const name of moved) {
    descriptors[types[name]] = { ...Packets[PacketTypes[name]], type: types[name] };
  }
  for (const k of Object.keys(PacketTypes)) delete PacketTypes[k];
  for (const k of Object.keys(Packets)) delete Packets[k];
  Object.assign(PacketTypes, types);
  Object.assign(Packets, descriptors);
  return changed;
}

// Survival-only lists whose 1087 element layout differs and that KotK does not
// use: sent empty so their element layout does not matter.
// - recipes: element reader 0x417d50 differs from 1080 recipeData (crafting).
const EMPTY_SELF_LISTS = ["recipes"];

function adaptSendSelf(data) {
  for (const name of EMPTY_SELF_LISTS) data[name] = [];
  const spot = menuSpot();
  if (spot) data.position = [...spot, 1];
  return data;
}

// Where the menu character stands. The KotK menu is a stage built in LoginZone (2413
// objects, x -455..187, z -121..391, ground y 493..534). The character's saved position is
// a gameplay spot far outside it, which is why the menus showed an empty sky world. The
// client never moves the character for a menu view (it only turns it), so the server puts
// it on the stage: menu_views.json "spot", by the mechanic garage (ground y 505.0).
// On by default in LoginZone; Z1BR_MENU_SPOT=0 turns it off.
function menuSpot() {
  if (ZONE !== "LoginZone" || process.env.Z1BR_MENU_SPOT === "0") return null;
  const spot = menuViews().spot;
  return Array.isArray(spot) && spot.length >= 3 ? spot.slice(0, 3).map(Number) : null;
}

// The Z1BR client ships Z2.zone (the KotK map), LoginZone.zone and Lighting_Z2.txt,
// but no Z1.zone. With "Z1" its ZoneType lookup (0x46e010) fails, the zone state
// stays 0x7fffffff and the client crashes indexing its zone-type table (0x177cfec).
// In KotK the main menu is itself a zone (LoginZone.zone); matches load Z2.
// Z1BR_ZONE picks which one the zone server hands out.
const ZONE = process.env.Z1BR_ZONE || "LoginZone";
function adaptZoneDetails(details) {
  // The client ships Lighting.txt and Lighting_Z2.txt, not Lighting_JustSurvive.txt.
  const ids = {};
  if (process.env.Z1BR_GEOMETRY) ids.geometryId = Number(process.env.Z1BR_GEOMETRY);
  if (process.env.Z1BR_ZONEID) ids.zoneId1 = Number(process.env.Z1BR_ZONEID);
  // An installed Christmas season (season.js / data/season.json) brings its own Z2 lighting
  // file, shipped in its overlay pack.
  const season = ZONE === "Z2" ? require("./season").load() : null;
  const lighting = process.env.Z1BR_LIGHTING || season?.lighting || (ZONE === "Z2" ? "Lighting_Z2.txt" : "Lighting.txt");
  return { ...details, ...ids, zoneName: ZONE, lighting };
}

// Local "owned everything" account: every cosmetic account item the client defines
// (data/client/ClientItemDefinitions.txt from the client's own packs). In KotK a skin
// is owned as an AccountRecipe item; emotes and vehicle skins are their own types.
const OWNED_FACTORIES = new Set(["AccountRecipe", "EmoteAnimation", "VehicleSkinShaderParameterGroupId"]);
function ownedAccountItems() {
  return readTable("ClientItemDefinitions.txt")
    .filter((r) => r.FLAG_ACCOUNT_SCOPE === "1" && OWNED_FACTORIES.has(r.CODE_FACTORY_NAME))
    .map((r) => Number(r.ID));
}

// StaticView (0xEA). Every menu screen asks for a named view (UIRoot.gfx / SkinItemSlot.txt
// names, e.g. kotkappearancegearchest): request ea | int16 1 | uint32 len | name.
// Reply (decoder 0xaa3a70, handler 0xaa4020): ea | int16 2 | uint32 error | 10 floats F0..F9 |
// int32 time | u8 flag. What the client does with it (decoded from the code, not guessed):
// - handler 0xaa4271..: camera position = (F0,F1,F2) + F6 * dir(F3 + F4, F5), with
//   dir(a, p) = (cos p * sin a, sin p, cos p * cos a) (0xd61f10 = sinf, 0xd60b40 = cosf);
//   camera 0x26 gets position, heading F3, [F7, F8] and FOV F9 (setter 0xaa45f0).
// - every frame (0x6e60a1) the static camera AIMS AT THE CHARACTER ACTOR: yaw = atan2(dx, dz)
//   + F7, pitch = atan2(dy, horizontal) + F8 toward the actor's position. F7/F8 are offsets
//   from looking at the character, not absolute angles (sending absolute angles, as before,
//   pointed the camera at the sky / upside down and the character never showed).
// - the character actor is turned to F3 every frame (0x534270) and never moved, so the
//   view has to be built around where the character actually stands.
// Headings use the client's convention atan2(x, z): StaticViewLocations.txt "mesa" stands
// the player at heading 1.029 = atan2 toward its camera, i.e. facing the camera.
function menuViews() {
  try {
    const file = process.env.Z1BR_MENU_VIEWS_FILE || `${__dirname}/data/menu_views.json`;
    return JSON.parse(require("node:fs").readFileSync(file, "utf8"));
  } catch {
    return {};
  }
}
// View parameters (menu_views.json), all relative to the character:
//   distance  camera distance (m)          aim     height above the feet to centre on (m)
//   camera    camera height above feet (m, default = aim, a level shot)
//   side      screen framing (rad): + puts the character left of centre, - right (mesa: -0.34)
//   around    camera angle around the character (rad): 0 in front, pi behind (backpack)
//   fov       vertical field of view in degrees (0 renders black)
function menuView(name) {
  const views = menuViews();
  const base = { distance: 3, aim: 1, side: 0, around: 0, fov: 55, ...(views.default ?? {}) };
  const own = views[name] ?? Object.entries(views)
    .filter(([k]) => k.endsWith("*") && name.startsWith(k.slice(0, -1)))
    .sort(([a], [b]) => b.length - a.length)[0]?.[1];
  return { ...base, ...(own ?? {}) };
}
// feet = the character's position, heading = the way the character should face.
function staticViewReply(name, feet, heading) {
  const v = menuView(name);
  const camHeight = v.camera ?? v.aim;
  const rise = Math.max(-0.95, Math.min(0.95, (camHeight - v.aim) / v.distance));
  const pitch = Math.asin(rise); // F5: camera elevation seen from the pivot
  const flat = v.distance * Math.cos(pitch);
  // The camera aims at the actor's position (its feet); lift the aim to v.aim.
  const lookPitch = Math.atan2(v.aim - camHeight, flat) + Math.atan2(camHeight, flat);
  const floats = [
    feet[0], feet[1] + v.aim, feet[2], // F0..F2 pivot
    heading,                           // F3 character heading
    v.around,                          // F4 camera placed at heading + around
    pitch,                             // F5
    v.distance,                        // F6
    // F7 yaw offset from aiming at the character. Seen in game (2026-09-23 screenshot): a
    // +0.40 offset put the character at 72% of the screen width, the mirror of the
    // prediction, so the yaw offset turns the view the other way; "side" keeps meaning
    // "+ = character left of centre".
    -v.side,
    lookPitch,                         // F8 pitch offset
    v.fov                              // F9
  ];
  const b = Buffer.alloc(1 + 2 + 4 + 10 * 4 + 4 + 1);
  let o = b.writeUInt8(0xea, 0);
  o = b.writeInt16LE(2, o);
  o = b.writeUInt32LE(0, o);
  for (const f of floats) o = b.writeFloatLE(f, o);
  o = b.writeInt32LE(v.time ?? 0, o);
  b.writeUInt8(v.flag ?? 0, o);
  return b;
}
function parseStaticViewRequest(data) {
  if (data[0] !== 0xea || data.length < 7 || data.readInt16LE(1) !== 1) return null;
  const len = data.readUInt32LE(3);
  return data.subarray(7, 7 + len).toString("latin1");
}

// Skins. The client applies skins through a skin collection (loadout) and logs
// "SkinItemManager::ApplyCurrentSkinItemCollection, missing all SkinItemCollections"
// without one. Layouts from the Items sub-dispatcher 0x5c2cc0:
//  SetSkinItemManager (ad 22, decoder 0x5bfeb0): u32, u32, string, items, emotes, collections
//    items   (0x37fe90): u32 count, { u32 key, record }
//    record  (0x3790f0): u32 itemDefinitionId, u64 itemGuid, u32, u8
//    collections (0x3847e0): u32 count, { u32 key, u32, string, items, emotes }
//  SetSkinItem (ad 23, 0x5c3d70): u32 key, record
// Equip requests arrive as ad 31 (RequestSetSkinItemByItemId) ending in
// u32 slot prototype item (e.g. 3250, the chest EquippableContainer) and u32 skin item.
class Out {
  constructor() { this.parts = []; }
  u8(v) { const b = Buffer.alloc(1); b.writeUInt8(v); this.parts.push(b); return this; }
  u32(v) { const b = Buffer.alloc(4); b.writeUInt32LE(v >>> 0); this.parts.push(b); return this; }
  u64(v) { const b = Buffer.alloc(8); b.writeBigUInt64LE(BigInt(v)); this.parts.push(b); return this; }
  str(s) { const b = Buffer.from(s, "latin1"); this.u32(b.length); this.parts.push(b); return this; }
  done() { return Buffer.concat(this.parts); }
}
function skinItems(out, items) {
  out.u32(items.length);
  for (const { key, itemDefinitionId, guid = 0 } of items) out.u32(key).u32(itemDefinitionId).u64(guid).u32(0).u8(0);
}
function skinManagerPacket(equipped) {
  const out = new Out().u8(0xad).u8(0x22).u32(1).u32(1).str("");
  skinItems(out, equipped);
  out.u32(0); // emotes
  out.u32(1).u32(1).u32(1).str("Loadout 1");
  skinItems(out, equipped);
  out.u32(0);
  return out.done();
}
function setSkinItemPacket(key, itemDefinitionId, guid = 0) {
  return new Out().u8(0xad).u8(0x23).u32(key).u32(itemDefinitionId).u64(guid).u32(0).u8(0).done();
}
function parseEquipRequest(data) {
  if (data[0] !== 0xad || data[1] !== 0x31 || data.length < 10) return null;
  return { key: data.readUInt32LE(data.length - 8), itemDefinitionId: data.readUInt32LE(data.length - 4) };
}

// What a skin looks like on the character. Chain, all from the client's own tables
// plus h1z1-server's dynamicappearance.json:
//   skin (AccountRecipe) -> AcctItemConversions.REWARD_ITEM_ID (the wearable)
//   wearable -> ClientItemDefinitions.PASSIVE_EQUIP_SLOT_ID (equipment slot)
//   wearable -> ITEM_APPEARANCE_DEFINITIONS (MODEL_ID per gender, SHADER_PARAMETER_GROUP_ID)
//   MODEL_ID -> Models.txt MODEL_FILE_NAME
function readTableFile(file) {
  const lines = require("node:fs").readFileSync(file, "latin1").split(/\r?\n/).filter(Boolean);
  const head = lines[0].replace(/^#\*/, "").split("^").map((h) => h.replace(/^\*/, ""));
  return lines.slice(1).filter((l) => !l.startsWith("#")).map((l) => Object.fromEntries(l.split("^").map((v, i) => [head[i], v])));
}
// The client's table, plus rows the H1Z1 Dev Hub built for custom skins (data/custom,
// written by its Z1BR build; the same rows are in the client's overlay pack).
function readTable(name) {
  const rows = readTableFile(`${__dirname}/data/client/${name}`);
  const custom = `${__dirname}/data/custom/${name}`;
  return require("node:fs").existsSync(custom) ? rows.concat(readTableFile(custom)) : rows;
}
// Item appearances for those skins (model + shader group per item), merged into
// h1z1-server's dynamic appearance data at start-up.
function mergeCustomAppearance(dynamic) {
  const file = `${__dirname}/data/custom/dynamicappearance.json`;
  if (!dynamic || !require("node:fs").existsSync(file)) return 0;
  const extra = JSON.parse(require("node:fs").readFileSync(file, "utf8"));
  for (const key of ["ITEM_APPEARANCE_DEFINITIONS", "SHADER_SEMANTIC_DEFINITIONS", "SHADER_PARAMETER_DEFINITIONS"]) {
    dynamic[key] = (dynamic[key] ?? []).concat(extra[key] ?? []);
  }
  return (extra.ITEM_APPEARANCE_DEFINITIONS ?? []).length;
}
let skinTables;
function skinAppearance(recipeId, gender, dynamic) {
  if (!skinTables) {
    const byItem = {};
    for (const { ITEM_APPEARANCE_DATA: a } of dynamic.ITEM_APPEARANCE_DEFINITIONS) (byItem[a.ITEM_ID] ??= []).push(a);
    skinTables = {
      conversion: Object.fromEntries(readTable("AcctItemConversions.txt").map((r) => [r.ACCOUNT_ITEM_ID, Number(r.REWARD_ITEM_ID)])),
      items: Object.fromEntries(readTable("ClientItemDefinitions.txt").map((r) => [r.ID, r])),
      models: Object.fromEntries(readTable("Models.txt").map((r) => [r.ID, r.MODEL_FILE_NAME])),
      shaders: Object.fromEntries(dynamic.SHADER_SEMANTIC_DEFINITIONS.map((d) => [d.SHADER_PARAMETER_GROUP_ID, d.SHADER_PARAMETER_GROUP])),
      byItem
    };
  }
  const t = skinTables;
  const wearable = t.conversion[recipeId] ?? recipeId;
  const slotId = Number(t.items[wearable]?.PASSIVE_EQUIP_SLOT_ID || 0);
  const looks = (t.byItem[wearable] ?? []).filter((a) => a.GENDER_ID === gender || a.GENDER_ID === 0);
  const look = looks.find((a) => a.GENDER_ID === gender && !/_Up_/.test(t.models[a.MODEL_ID] ?? "")) ??
    looks.find((a) => a.GENDER_ID === gender) ?? looks[0];
  if (!slotId || !look || !t.models[look.MODEL_ID]) return null;
  return {
    wearable,
    slotId,
    modelName: t.models[look.MODEL_ID],
    shaderGroupId: look.SHADER_PARAMETER_GROUP_ID,
    SHADER_PARAMETER_GROUP: t.shaders[look.SHADER_PARAMETER_GROUP_ID] ?? []
  };
}

// Skin slots. Every skin targets a "prototype" item (SkinItemSlotItem.txt: chest 3250,
// legs 2109, head 2827, ...); the gear menu's equip request is keyed by that prototype.
// Clothing slots are SkinItemSlot type 1. Without a chosen skin the menu character wears
// the plain KotK base item for chest, feet and legs (h1z1-server's defaults are Just
// Survive items that no skin targets).
const OUTFIT_DEFAULTS = { 2: 3250, 4: 2209, 5: 2109 }; // skin slot -> base item
let prototypeRows;
function skinPrototypes() {
  if (!prototypeRows) {
    const clothing = new Set(readTable("SkinItemSlot.txt").filter((r) => r.SLOT_TYPE_ID === "1").map((r) => r.SLOT_ID));
    prototypeRows = readTable("SkinItemSlotItem.txt")
      .filter((r) => clothing.has(r.SKIN_ITEM_SLOT_ID))
      .map((r) => ({ slot: Number(r.SKIN_ITEM_SLOT_ID), proto: Number(r.PROTOTYPE_ITEM_ID), previewOnly: r.SELECT_PREVIEW_ONLY === "1" }));
  }
  return prototypeRows;
}
// Skin slot of a clothing prototype (any, including preview-only ones such as the
// motorcycle helmet 2827 every head skin targets), or null for weapons.
function prototypeSlot(itemDefinitionId) {
  return skinPrototypes().find((r) => r.proto === Number(itemDefinitionId)) ?? null;
}
// The wearable item a skin (AccountRecipe) turns into (AcctItemConversions.REWARD_ITEM_ID).
let conversions;
function skinWearable(skinId) {
  conversions ??= Object.fromEntries(readTable("AcctItemConversions.txt").map((r) => [r.ACCOUNT_ITEM_ID, Number(r.REWARD_ITEM_ID)]));
  return conversions[skinId] ?? Number(skinId);
}

// Outgoing packet adapters by name.
const ADAPT = {
  SendSelfToClient: (obj) => ({ ...obj, data: adaptSendSelf({ ...obj.data }) }),
  SendZoneDetails: adaptZoneDetails,
  // Logout -> relogin (H1Z1.exe case 0xc5 at 0x3fff0f, decoder 0x390130): the first byte is a
  // success flag. Non-zero stores the session and enters StartingRelogin (0x1e); zero sets exit
  // code 7 and ShuttingDown - h1z1-server's status 0 closed the game on every logout.
  CharacterSelectSessionResponse: (obj) => ({ ...obj, status: 1 })
};

// World transfer (how PLAY -> TRAINING moves a player to another zone server). Decoded from
// H1Z1.exe, statically:
//   * the menu's TransferCharacter (0x95c840 -> 0x7389d0) only sends PlayerWorldTransferRequest
//     (0xed); PlayerWorldTransferReply (0xee, u32 status 1) just tells the menu UI;
//   * the zone "login" family 0xa7 (handler 0xae4050), sub-opcode 0x0d, carries a character
//     login reply: the parser 0x72b440 reads it from the packet's first byte with the KotK
//     applicationData layout (its two leading bytes ARE a7 0d), must consume it exactly, stores
//     it (0x733a00) and sets client+0x38def;
//   * the next frame (0x3fbda0) sees the flag and runs 0x409390 "World Transfer": disconnect and
//     connect to that serverAddress with the ticket/guid - the same connect as the first login.
function worldTransferPacket(applicationData) {
  const DataSchema = require("h1z1-dataschema").default;
  const { applicationDataKOTK } = require("h1z1-server/out/packets/LoginUdp/LoginUdp_11/loginpackets");
  const { DEFAULT_CRYPTO_KEY } = require("h1z1-server/out/utils/constants");
  return DataSchema.pack(applicationDataKOTK, {
    encryptionKey: Buffer.from(DEFAULT_CRYPTO_KEY, "base64"),
    ...applicationData,
    unknownByte1: 0xa7,
    unknownByte2: 0x0d
  }).data;
}

module.exports = {
  apply, fieldsOf, adaptSendSelf, ADAPT, remapOpcodes, ownedAccountItems, staticViewReply, parseStaticViewRequest, menuViews, menuSpot,
  skinManagerPacket, setSkinItemPacket, parseEquipRequest, skinAppearance, mergeCustomAppearance, readTable,
  prototypeSlot, skinWearable, OUTFIT_DEFAULTS, ZONE, worldTransferPacket
};
