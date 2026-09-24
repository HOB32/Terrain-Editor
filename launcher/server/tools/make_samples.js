// Build realistic packet data with h1z1-server's own entity code (no ports, no game): a zone
// server object that is never started, a character with the training kit and a vehicle.
// Writes tools/packet_samples.json for pack_all.js / the decoder audit.
//   node tools/make_samples.js
const path = require("node:path");
const fs = require("node:fs");
process.chdir(path.join(__dirname, ".."));
process.env.MONGO_URL = "";
const { ZoneServer2016 } = require("h1z1-server");
const { Character2016 } = require("h1z1-server/out/servers/ZoneServer2016/entities/character");
const { Vehicle2016 } = require("h1z1-server/out/servers/ZoneServer2016/entities/vehicle");
const { Items, VehicleIds, LoadoutSlots } = require("h1z1-server/out/servers/ZoneServer2016/models/enums");
const { LOADOUT_CONTAINER_ID } = require("h1z1-server/out/utils/constants");

const server = new ZoneServer2016(0, Buffer.from("F70IaxuU8C/w7FPXY1ibXw==", "base64"), "", 1);
const samples = {};
const note = (name, fn) => {
  try {
    samples[name] = fn();
  } catch (e) {
    console.log(`${name}: ${String(e.message).split("\n")[0]}`);
  }
};

const characterId = "0x00000000000000c1";
const character = new Character2016(characterId, server.getTransientId(characterId), server);
character.name = "gei";
character.gender = 2;
character.state.position = new Float32Array([-518, 240, -3698, 1]);
const client = { character, sessionId: 1, spawnedEntities: new Set(), isAdmin: true };
try {
  character.equipLoadout(server);
} catch (e) {
  console.log(`equipLoadout: ${e.message}`);
}
for (const [id, count] of [[Items.WEAPON_AK47, 1], [Items.WEAPON_AR15, 1], [Items.AMMO_762, 60], [Items.FIRST_AID, 2]]) {
  try {
    character.lootItem(server, server.generateItem(id, count), count, false);
  } catch (e) {
    console.log(`lootItem ${id}: ${e.message}`);
  }
}
const loadoutItems = Object.values(character._loadout);
const weaponItem = loadoutItems.find((i) => server.isWeapon(i.itemDefinitionId) && i.itemDefinitionId !== Items.WEAPON_FISTS) ?? loadoutItems[0];

note("ClientUpdate.ItemAdd", () => ({ characterId, data: character.pGetItemData(server, weaponItem, LOADOUT_CONTAINER_ID) }));
note("ClientUpdate.ItemUpdate", () => ({ characterId, data: character.pGetItemData(server, weaponItem, LOADOUT_CONTAINER_ID) }));
note("Loadout.SetLoadoutSlots", () => character.pGetLoadoutSlots());
note("Loadout.SetLoadoutSlot", () => ({ characterId, equipmentSlotId: weaponItem.slotId,
  loadoutItemData: character.pGetLoadoutItem(server, weaponItem.slotId), unknownDword1: 0 }));
note("Equipment.SetCharacterEquipment", () => character.pGetEquipment());
note("Equipment.SetCharacterEquipmentSlot", () => character.pGetEquipmentSlotFull(Object.keys(character._equipment)[0]));
note("Equipment.UnsetCharacterEquipmentSlot", () => ({ characterData: { characterId }, slotId: 3 }));
note("ResourceEvent", () => ({ eventData: { type: 1, value: { characterId, characterResources: character.pGetResources() } } }));
note("Character.UpdateCharacterState", () => ({ characterId, states1: character.characterStates, states2: character.characterStates,
  states3: character.characterStates, states4: character.characterStates, states5: character.characterStates,
  states6: character.characterStates, states7: character.characterStates, placeholder: 0 }));
note("Character.WeaponStance", () => ({ characterId, stance: 1 }));
note("PlayerUpdatePosition", () => ({ transientId: character.transientId, positionUpdate: { sequenceTime: 1, unknown3_int8: 0,
  stance: 66565, position: [-518, 240, -3698], orientation: 0, frontTilt: 0, sideTilt: 0, angleChange: 0,
  verticalSpeed: 0, horizontalSpeed: 0 } }));
note("AddLightweightPc", () => ({ ...character.pGetLightweight(), mountGuid: "", mountSeatId: 0, mountRelatedDword1: 0,
  flags1: {} }));
note("Container.UpdateEquippedContainer", () => {
  const container = Object.values(character._containers)[0];
  return { ignore: characterId, characterId, containerData: character.pGetContainerData(server, container) };
});
note("Container.ListAll", () => ({ characterId, containers: character.pGetContainers(server) }));
note("Chat.ChatText", () => ({ message: "hello", unknownDword1: 0, color: [255, 255, 255, 0], unknownDword2: 13951728, unknownByte3: 0,
  unknownByte4: 1 }));

const vehicleId = "0x00000000000000c2";
const vehicle = new Vehicle2016(vehicleId, server.getTransientId(vehicleId), 7225, new Float32Array([-510, 240, -3698, 1]),
  new Float32Array([0, 0, 0, 1]), server, 0, VehicleIds.OFFROADER);
note("AddLightweightVehicle", () => ({ ...vehicle.pGetLightweightVehicle(), unknownGuid1: "0x0000000000000042" }));
note("LightweightToFullVehicle", () => vehicle.pGetFullVehicle(server));
note("Mount.MountResponse", () => ({ characterId, vehicleGuid: vehicleId, seatId: 0, isDriver: 1, identity: {} }));
note("Vehicle.Owner", () => ({ guid: vehicleId, characterId, unknownDword1: 0, vehicleId: vehicle.vehicleId, passengers: [
  { characterId, identity: { characterName: "gei" }, unknownString1: "gei", unknownByte1: 1 }] }));
note("Vehicle.Occupy", () => ({ guid: vehicleId, characterId, vehicleId: vehicle.vehicleId, clearLoadout: 0, unknownArray1: [],
  passengers: [], unknownArray2: [], stats: [], unknownArray4: [] }));

fs.writeFileSync("tools/packet_samples.json", JSON.stringify(samples, (k, v) =>
  typeof v === "bigint" ? v.toString() : ArrayBuffer.isView(v) ? Array.from(v) : v, 1));
console.log(`${Object.keys(samples).length} samples written`);
process.exit(0);
