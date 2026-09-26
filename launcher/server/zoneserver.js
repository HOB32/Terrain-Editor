// Zone server, from h1emu-server-template/src/zoneserver.ts.
// The gateway key is h1z1-server's public default, shared with the login server.
const { ZoneServer2016 } = require("h1z1-server");
const { H1Z1Protocol } = require("h1z1-server/out/protocols/h1z1protocol");

// The Z1BR client announces ClientProtocol_1087; h1z1-server 0.49.1 only ships
// packet tables for 860 (2015) and 1080 (Just Survive Dec 2016) and answers
// anything else with LoginFailed. Accept 1087 and speak the 1080 tables, the
// closest build, until 1087 tables exist.
const CLIENT_PROTOCOL = process.env.CLIENT_PROTOCOL || "ClientProtocol_1087";
const PACKET_TABLES = process.env.PACKET_TABLES || "ClientProtocol_1080";
const TRACE = Number(process.env.PACKET_TRACE ?? 60); // packets logged each way per session
// Combat training world (launcher "training" server: Z1BR_TRAINING=1, Z1BR_ZONE=Z2, port 1118).
// Spawn: the Z2 farm by the barn, where a character was seen standing on the ground.
const TRAINING = process.env.Z1BR_TRAINING === "1";
const TRAINING_SPAWN = (process.env.Z1BR_TRAINING_SPAWN || "-518,240,-3698").split(",").map(Number);
const TRAINING_DROP_HEIGHT = Number(process.env.Z1BR_TRAINING_DROP_HEIGHT ?? 600); // metres above the spawn
const TRAINING_SPREAD = Number(process.env.Z1BR_TRAINING_SPREAD ?? 40); // random landing radius
// Vehicles parked at the drop zone (h1z1-server's own vehicle spawns use Just Survive map
// positions, which mean nothing on the KotK map). Models checked in the client's Models.txt:
// offroader 10060, pickup 9258, ATV 9588.
const TRAINING_VEHICLES = [["OFFROADER", 8, 0], ["PICKUP", -8, 4], ["ATV", 0, 10]];
// Z1BR_PACKET_CAPTURE=<file>: keep the first few real instances of every packet sent, for the
// offline decoder audit against the client (launcher sets it per server).
const CAPTURE = process.env.Z1BR_PACKET_CAPTURE || "";
// Known 1087 layout differences, patched into the 1080 tables.
const protocol1087 = CLIENT_PROTOCOL === "ClientProtocol_1087" ? require("./protocol1087") : null;
const season = require("./season");
protocol1087?.apply();

// Protocol reverse-engineering aid: byte offset of each top-level SendSelfToClient
// field in what we send, to line up against the client's reader.
function dumpFieldOffsets(data) {
  const DataSchema = require("h1z1-dataschema").default;
  const { basePackets } = require("h1z1-server/out/packets/ClientProtocol/ClientProtocol_1080/base");
  const fields = basePackets.find((p) => p[0] === "SendSelfToClient")[2].fields[0].fields;
  const offsets = [];
  for (let i = 0; i <= fields.length; i++) {
    offsets.push({ field: fields[i]?.name ?? "(end)", offset: DataSchema.pack(fields.slice(0, i), data).length });
  }
  require("node:fs").writeFileSync("self_offsets.json", JSON.stringify(offsets, null, 1));
  console.log(`   SendSelfToClient offsets written (${offsets.at(-1).offset} bytes of data)`);
}

// h1z1-server's solo saves can end up with trailing bytes when two writes overlap
// (seen after /addallitems): valid JSON followed by the tail of a longer old file.
// Every login then fails with LoginFailed. Trim such files back to their valid
// JSON at startup, keeping a .corrupt copy.
// The launcher's time of day (Z1BR_TIME_OF_DAY, "HH:MM", default 13:00) as seconds into the day,
// or null for "season" (the installed season sets the clock) / "off" (config.yaml's day cycle).
function launcherTimeOfDay(text = process.env.Z1BR_TIME_OF_DAY ?? "13:00") {
  if (/^\s*(season|off)\s*$/i.test(text)) return null;
  const match = /^\s*(\d{1,2})(?::(\d{2}))?\s*$/.exec(text);
  if (!match || Number(match[1]) > 23 || Number(match[2] || 0) > 59)
    throw new Error(`Z1BR_TIME_OF_DAY must be HH:MM, "season" or "off" (got ${text})`);
  return Number(match[1]) * 3600 + Number(match[2] || 0) * 60;
}

// Pending world transfers, shared with the login server: { characterId: { world, at } }.
function pendingWorldFile() {
  return `${require("h1z1-server/out/utils/utils").getAppDataFolderPath()}/z1br_world_transfers.json`;
}
function pendingWorldWrite(characterId, world) {
  const fs = require("node:fs");
  let all = {};
  try {
    all = JSON.parse(fs.readFileSync(pendingWorldFile(), "utf8"));
  } catch {}
  all[characterId] = { world, at: Date.now() };
  fs.writeFileSync(pendingWorldFile(), JSON.stringify(all, null, 1));
}

function repairSoloSaves() {
  const fs = require("node:fs");
  const dir = require("h1z1-server/out/utils/utils").getAppDataFolderPath();
  const files = [];
  for (const folder of [dir, `${dir}/worlddata`]) {
    try {
      files.push(...fs.readdirSync(folder).filter((f) => f.endsWith(".json")).map((f) => `${folder}/${f}`));
    } catch {}
  }
  for (const file of files) {
    const text = fs.readFileSync(file, "utf8");
    try {
      JSON.parse(text);
      continue;
    } catch {}
    // A server stopped mid-save leaves an empty file; the world lists (vehicles, crops,
    // traps, constructions) start again empty and h1z1-server repopulates what it spawns.
    if (!text.trim() && file.includes("worlddata") && !file.endsWith("world.json")) {
      fs.writeFileSync(file, "[]");
      console.log(`reset empty save ${file}`);
      continue;
    }
    let depth = 0, inStr = false, esc = false, end = -1;
    for (let i = 0; i < text.length && end < 0; i++) {
      const c = text[i];
      if (inStr) {
        if (esc) esc = false;
        else if (c === "\\") esc = true;
        else if (c === '"') inStr = false;
      } else if (c === '"') inStr = true;
      else if (c === "[" || c === "{") depth++;
      else if ((c === "]" || c === "}") && --depth === 0) end = i;
    }
    try {
      const fixed = text.slice(0, end + 1);
      JSON.parse(fixed);
      fs.copyFileSync(file, `${file}.corrupt`);
      fs.writeFileSync(file, fixed);
      console.log(`repaired corrupt save ${file}`);
    } catch {
      console.log(`save ${file} is corrupt and could not be repaired`);
    }
  }
}
repairSoloSaves();

class Z1BRZoneServer extends ZoneServer2016 {
  constructor(...args) {
    super(...args);
    this._clientProtocol = CLIENT_PROTOCOL;
    this._protocol = new H1Z1Protocol(PACKET_TABLES);
    if (protocol1087) {
      const changed = protocol1087.remapOpcodes(this._protocol.H1Z1Packets);
      console.log(`1087 opcode remap: ${changed.length} packets`);
      if (process.env.SHOW_REMAP) console.log(changed.join("\n"));
    }
    const parse = this._protocol.parse.bind(this._protocol);
    let traced = 0;
    this._protocol.parse = (data, flags) => {
      const packet = parse(data, flags);
      // Skip GatewayChannels.UpdatePosition and routine chatter; log everything else.
      const quiet = flags === 2 || packet?.name === "GameTimeSync" || packet?.name === "ClientLog";
      if (!quiet || traced < 20) {
        traced++;
        let detail = packet?.name && process.env.PACKET_TRACE_BODY ? ` ${JSON.stringify(packet.data ?? packet.result ?? "").slice(0, 200)}` : "";
        if (packet?.name === "StaticViewBase" || packet?.name === "Items.SetSkinItemByItemId") detail += ` raw=${data.toString("hex").slice(0, 400)}`;
        console.log(packet?.name ? `<- ${packet.name}${detail}` : `<- unparsed 0x${data.subarray(0, 4).toString("hex")} (${data.length} bytes)`);
      }
      return packet;
    };
    this._sentTrace = 0;
  }

  sendData(client, packetName, obj, ...rest) {
    if (protocol1087?.ADAPT[packetName]) obj = protocol1087.ADAPT[packetName](obj);
    // h1z1-server's fall-through guard (zonepackethandlers KeepAlive) teleports a character
    // that ends up below its login position back to it. It fires after the first menu view
    // was built around where the character stood, carrying the character away from that
    // camera. Menus have no falling to guard against, so not in the menu zone.
    if (packetName === "ClientUpdate.UpdateLocation" && protocol1087?.ZONE === "LoginZone" &&
        client?.startingPos && obj?.position === client.startingPos) {
      console.log("   kept the menu character on the view spot (skipped fall-through teleport)");
      return;
    }
    // Keep the server's idea of where the menu character stands in step with what we told
    // the client, or later position updates drag it (and the streamed world) back.
    if (packetName === "SendSelfToClient" && protocol1087?.menuSpot() && client?.character?.state) {
      client.character.state.position = new Float32Array(obj.data.position);
    }
    if (process.env.SELF_OFFSETS && packetName === "SendSelfToClient") dumpFieldOffsets(obj.data);
    this._lastPacketName = packetName;
    try {
      return super.sendData(client, packetName, obj, ...rest);
    } finally {
      this._lastPacketName = undefined;
      if (protocol1087 && packetName === "ZoneDoneSendingInitialData") this.grantAccountItems(client);
    }
  }

  // Testing shortcut: Z1BR_SPAWN="x,y,z" (or "br" for h1z1-server's BR spawn point)
  // drops the character straight into the world once the client has finished
  // loading, through the same respawn path the death screen's Respawn button uses.
  instantSpawn(client) {
    const spec = process.env.Z1BR_SPAWN;
    if (!spec || client._z1brSpawned) return;
    const pos = spec.trim().toLowerCase() === "br" ? [3824.41, 148.55, -3999.0] : spec.split(",").map(Number);
    if (pos.length !== 3 || pos.some(Number.isNaN)) {
      console.log(`   Z1BR_SPAWN "${spec}" is not x,y,z or br`);
      return;
    }
    const started = Date.now();
    const timer = setInterval(() => {
      if (!this._clients[client.sessionId] || Date.now() - started > 60_000) return clearInterval(timer);
      if (!client.characterReleased) return;
      clearInterval(timer);
      client._z1brSpawned = true;
      client.character.isRespawning = true;
      this.respawnPlayer(client, new Float32Array([...pos, 1]), false);
      console.log(`   instant spawn at ${pos.join(", ")}`);
    }, 500);
  }

  // Local account owns every skin, emote and vehicle skin the client defines.
  grantAccountItems(client) {
    this.instantSpawn(client);
    if (client._z1brItemsGranted) return;
    client._z1brItemsGranted = true;
    this._ownedItems ??= protocol1087.ownedAccountItems();
    this._ownedItems.forEach((itemDefinitionId, i) => {
      this.sendData(client, "Items.AddAccountItem", {
        itemId: `0x${(0x7a000000 + i).toString(16).padStart(16, "0")}`,
        itemDefinitionId,
        unknownDword2: 0,
        itemCount: 1,
        unknownByte1: 0
      });
    });
    console.log(`   granted ${this._ownedItems.length} account items`);
    this._sendRawDataReliable(client, protocol1087.skinManagerPacket(this.equippedSkins(client)));
    console.log(`   skin collection sent (${this.equippedSkins(client).length} equipped)`);
  }

  // Account item instance (itemId from grantAccountItems) that holds a skin definition.
  // The client resolves collection entries through this instance (SkinItemInstanceId),
  // so a 0 guid points at no owned item.
  skinGuid(itemDefinitionId) {
    this._ownedItems ??= protocol1087.ownedAccountItems();
    const i = this._ownedItems.indexOf(Number(itemDefinitionId));
    return i < 0 ? 0 : 0x7a000000 + i;
  }

  equippedSkins(client) {
    return Object.entries(this.loadSkins()[client.character.characterId] ?? {})
      .map(([key, itemDefinitionId]) => ({ key: Number(key), itemDefinitionId, guid: this.skinGuid(itemDefinitionId) }));
  }

  // Equipped skins per character, kept next to h1z1-server's solo saves.
  skinsFile() {
    return `${require("h1z1-server/out/utils/utils").getAppDataFolderPath()}/z1br_skins.json`;
  }

  loadSkins() {
    try {
      return JSON.parse(require("node:fs").readFileSync(this.skinsFile(), "utf8"));
    } catch {
      return {};
    }
  }

  // Make sure h1z1-server can equip a KotK wearable: some have no MODEL_NAME (gloves 2668,
  // cap 2158, suit jacket 3728) and an equipment slot with an empty model crashes the client
  // (null read at H1Z1.exe+0x467ea4); some are missing entirely (tactical backpack 3962).
  // Models come from the client's own appearance data (dynamicappearance + Models.txt).
  ensureWearableDef(itemDefinitionId, prototypeId) {
    let def = this.getItemDefinition(itemDefinitionId);
    if (!def) {
      const proto = this.getItemDefinition(prototypeId);
      if (!proto) return null;
      def = this._itemDefinitions[itemDefinitionId] = { ...proto, ID: Number(itemDefinitionId), MODEL_NAME: "" };
    }
    if (!def.MODEL_NAME) {
      const look = protocol1087.skinAppearance(itemDefinitionId, 2, this.dynamicappearance);
      if (!look) return null;
      def.MODEL_NAME = look.modelName.replace("SurvivorFemale", "Survivor<gender>");
    }
    return def;
  }

  // What the character wears in the menu: for every clothing skin slot, the wearable of
  // the chosen skin (the client's own skin renderer does not work against this server:
  // SetSkinItem leaves the slot bare, so the server dresses the model itself), else the
  // plain KotK base item for chest/feet/legs. skin slot -> { item, proto }
  menuWardrobe(client) {
    const skins = Object.entries(this.loadSkins()[client.character.characterId] ?? {})
      .map(([key, skin]) => ({ key: Number(key), skin, slot: protocol1087.prototypeSlot(key) }))
      .filter((e) => e.slot)
      .sort((a, b) => a.slot.previewOnly - b.slot.previewOnly); // a slot's main prototype wins
    const outfit = {};
    for (const { key, skin, slot } of skins) {
      outfit[slot.slot] ??= { item: protocol1087.skinWearable(skin), proto: key };
    }
    for (const [slot, proto] of Object.entries(protocol1087.OUTFIT_DEFAULTS)) outfit[slot] ??= { item: proto, proto };
    return outfit;
  }

  wearItem(client, itemDefinitionId, prototypeId, sendPacket) {
    const character = client.character;
    const def = this.ensureWearableDef(itemDefinitionId, prototypeId);
    if (!def) {
      console.log(`   cannot wear ${itemDefinitionId} (no model)`);
      return;
    }
    if (character._equipment[def.PASSIVE_EQUIP_SLOT_ID]?.guid &&
        Object.values(character._loadout).some((s) => s.itemDefinitionId === def.ID &&
          s.itemGuid === character._equipment[def.PASSIVE_EQUIP_SLOT_ID].guid)) return;
    // equipItem hands the item it replaces in a container slot (a backpack) back to the
    // character, and with nowhere to put it that item lands on the ground - a pile of old
    // backpacks at the menu character's feet. Skins swap looks, not items, so drop nothing.
    const loadoutSlotId = character.getAvailableLoadoutSlot(this, def.ID) || this.getLoadoutSlot(def.ID);
    if (character._containers[loadoutSlotId]) character._containers[loadoutSlotId].itemDefinitionId = 0;
    // Only the appearance changes on screen: equipItem's item/loadout packets make the gear
    // menu re-select and re-request the next skin (an endless equip loop), so they are not sent.
    character.equipItem(this, this.generateItem(def.ID, 1), false);
    if (sendPacket) {
      // The gear menu blanks the slot itself right after it sends the equip request (its own
      // skin renderer has no appearance data), so repeat the update once that has happened.
      // character.updateEquipmentSlot only reaches other players who have this character
      // spawned, never the owner, so send the slot to this client directly.
      const slotId = def.PASSIVE_EQUIP_SLOT_ID;
      const send = () => {
        const slot = character.pGetEquipmentSlotFull(slotId);
        if (slot && this._clients[client.sessionId]) this.sendData(client, "Equipment.SetCharacterEquipmentSlot", slot);
      };
      send();
      clearTimeout(client._z1brRedress?.[slotId]);
      (client._z1brRedress ??= {})[slotId] = setTimeout(send, 700);
    }
    console.log(`   wearing ${def.ID} ${def.MODEL_NAME}`);
  }

  dressForSkins(client, sendPacket) {
    const character = client.character;
    for (const { item, proto } of Object.values(this.menuWardrobe(client))) this.wearItem(client, item, proto, sendPacket);
    // Equipment built from a saved loadout whose item had no model yet.
    for (const slot of Object.values(character._loadout)) {
      const equipment = Object.values(character._equipment).find((e) => e.guid === slot.itemGuid);
      if (equipment && !equipment.modelName) {
        const def = this.ensureWearableDef(slot.itemDefinitionId, slot.itemDefinitionId);
        equipment.modelName = def?.MODEL_NAME.replace("<gender>", character.gender == 1 ? "Male" : "Female") ?? "";
      }
    }
    if (!sendPacket) this.tidyMenuCharacter(client);
    // Never send a slot without a model: the client dereferences null (H1Z1.exe+0x467ea4).
    for (const [slotId, equipment] of Object.entries(character._equipment)) {
      if (!equipment.modelName) {
        delete character._equipment[slotId];
        console.log(`   dropped equipment slot ${slotId} (no model)`);
      }
    }
  }

  // Menu stage only (LoginZone with the menu spot): the menu character plays an empty-handed
  // idle, so a weapon from the saved loadout (e.g. from kit commands) was drawn in her hands
  // and clipped through her body; show her unarmed (the loadout itself is kept). Also clear
  // items left lying on the stage by earlier backpack swaps.
  tidyMenuCharacter(client) {
    const spot = protocol1087.menuSpot();
    if (!spot) return;
    const { Items, LoadoutSlots } = require("h1z1-server/out/servers/ZoneServer2016/models/enums");
    const character = client.character;
    character.currentLoadoutSlot = LoadoutSlots.FISTS;
    for (const [slotId, equipment] of Object.entries(character._equipment)) {
      const item = Object.values(character._loadout).find((s) => s.itemGuid === equipment.guid);
      if (item && this.isWeapon(item.itemDefinitionId) && item.itemDefinitionId !== Items.WEAPON_FISTS) {
        delete character._equipment[slotId];
      }
    }
    for (const dictionary of [this._spawnedItems, this._lootbags]) {
      for (const [id, entity] of Object.entries(dictionary ?? {})) {
        const p = entity?.state?.position;
        if (p && Math.hypot(p[0] - spot[0], p[2] - spot[2]) < 8) this.deleteEntity(id, dictionary);
      }
    }
  }

  async loadCharacterData(client, savedCharacter) {
    await super.loadCharacterData(client, savedCharacter);
    // Combat training (the launcher's "training" zone, ENABLE_SAVES=false): h1z1-server has
    // just respawned the character with its default loadout on its Just Survive spawn grid;
    // put it on the KotK map (Z2) instead, then dress it and hand out the kit below.
    if (TRAINING) {
      client.character.state.position = new Float32Array([...TRAINING_SPAWN, 1]);
      client.startingPos = undefined;
    }
    if (protocol1087) this.dressForSkins(client, false);
    this.seasonSnow(client);
    if (TRAINING) {
      this.giveTrainingKit(client, false);
      this.trainingDrop(client);
    }
  }

  // Combat training arrival, KotK style: once the client is released into the world, lift
  // the character high over the drop zone and open a parachute, the same sequence as
  // h1z1-server's /parachute admin command (UpdateLocation + deployParachute). The parachute
  // packets were checked against the 1087 client's readers: AddLightweightVehicle 0x3688b0
  // (npc body, u64, u32, u32, position update, string), LightweightToFullVehicle 0x369980
  // (npc body, u8, u32, 2 arrays, 2 vec4, u8, 4 arrays) and Vehicle.AutoMount 89 19
  // (0x544440: u64, bool, u32) all match the 1080 layouts; model 9374 = Common_Parachute01.
  trainingDrop(client) {
    if (client._z1brDropTimer) clearInterval(client._z1brDropTimer);
    const started = Date.now();
    client._z1brDropTimer = setInterval(() => {
      if (!this._clients[client.sessionId] || Date.now() - started > 90_000) return clearInterval(client._z1brDropTimer);
      if (!client.characterReleased || !client.character.initialized || !client.character.isAlive) return;
      clearInterval(client._z1brDropTimer);
      const angle = Math.random() * 2 * Math.PI, reach = Math.random() * TRAINING_SPREAD;
      const pos = new Float32Array([
        TRAINING_SPAWN[0] + Math.cos(angle) * reach, TRAINING_SPAWN[1] + TRAINING_DROP_HEIGHT,
        TRAINING_SPAWN[2] + Math.sin(angle) * reach, 1
      ]);
      client.character.state.position = pos;
      this.sendData(client, "ClientUpdate.UpdateLocation", { position: pos, triggerLoadingScreen: true });
      this.deployParachute(client, 0);
      console.log(`   training drop: parachute at ${[...pos].slice(0, 3).map((v) => v.toFixed(0)).join(", ")}`);
    }, 500);
  }

  // Redeploy on the training death screen: respawn (h1z1-server's handler only kills, so a
  // dead player stayed on the death screen), re-dress, re-kit and drop in again.
  trainingRedeploy(client) {
    client.character.isRespawning = true;
    this.respawnPlayer(client, new Float32Array([...TRAINING_SPAWN, 1]), false);
    this.dressForSkins(client, true);
    this.giveTrainingKit(client, true);
    this.trainingDrop(client);
    console.log("   training redeploy");
  }

  // Weapons, ammo and meds for combat training; ids checked against the KotK client's
  // ClientItemDefinitions.txt (all Weapon/Generic there). The weapon ids are the prototypes
  // the weapon skins target (AK-47 2229, AR-15 10, pump shotgun 1374, M9 1997).
  giveTrainingKit(client, sendUpdate) {
    const { Items } = require("h1z1-server/out/servers/ZoneServer2016/models/enums");
    const kit = [
      [Items.WEAPON_AK47, 1], [Items.WEAPON_AR15, 1], [Items.WEAPON_SHOTGUN, 1], [Items.WEAPON_M9, 1],
      [Items.WEAPON_MAGNUM, 1],
      [Items.AMMO_762, 120], [Items.AMMO_223, 120], [Items.AMMO_12GA, 40], [Items.AMMO_9MM, 60],
      [Items.AMMO_44, 36], [Items.FIRST_AID, 5], [Items.BANDAGE_DRESSED, 10]
    ];
    for (const [baseId, count] of kit) {
      try {
        const itemDefinitionId = this.skinnedWeapon(client, baseId);
        const item = this.generateItem(itemDefinitionId, count);
        if (item) client.character.lootItem(this, item, count, sendUpdate);
      } catch (e) {
        console.log(`   training kit: could not give ${baseId}: ${e.message}`);
      }
    }
    console.log(`   combat training at ${TRAINING_SPAWN.join(", ")} with ${kit.length} kit items`);
  }

  // Send a player to another zone server (see the 0xed handler in start()): hand the client the
  // target zone's login data (same gateway key as every zone here). It reconnects with the same
  // ticket (its loginSessionId) and character id, as on its first login; this server saves the
  // character as usual when the client disconnects.
  worldTransfer(client, serverAddress) {
    const packet = protocol1087.worldTransferPacket({
      serverAddress,
      serverTicket: String(client.loginSessionId ?? ""),
      guid: client.character.characterId,
      sessionId: "0x0000000000000000",
      characterName: client.character.name ?? ""
    });
    this._lastPacketName = `WorldTransfer -> ${serverAddress}`;
    this._sendRawDataReliable(client, packet);
    this._lastPacketName = undefined;
    console.log(`   world transfer: ${client.character.name} -> ${serverAddress}`);
    // The client leaves this server within a frame or two; still here means it ignored it.
    setTimeout(() => {
      if (this._clients[client.sessionId] === client) {
        console.log(`   world transfer: ${client.character.name} is still connected here 10 s later (client did not transfer)`);
      }
    }, 10_000);
  }

  // The weapon a player gets for a base gun: the skin chosen for it in the gear menu (saved per
  // prototype - AK-47 2229, AR-15 10, shotgun 1374, M9 1997, .44 1718) is an AccountRecipe whose
  // AcctItemConversions reward is the skinned Weapon item (e.g. 60016). That item fires as the base
  // gun (its definition is cloned from it, PARAM1 = the same weapon) and the client draws it with
  // the skin's model from ReferenceData.DynamicAppearance. No skin, or no look for it: the base gun.
  skinnedWeapon(client, baseId) {
    const skin = this.loadSkins()[client.character.characterId]?.[baseId];
    if (!protocol1087 || !skin) return baseId;
    const weapon = protocol1087.skinWearable(skin);
    if (!weapon || weapon === Number(skin) || weapon === baseId) return baseId;
    const def = this.ensureWearableDef(weapon, baseId);
    if (!def) return baseId;
    console.log(`   skinned ${baseId} -> ${weapon} (${def.MODEL_NAME})`);
    return weapon;
  }

  equipSkin(client, key, itemDefinitionId) {
    const all = this.loadSkins();
    const id = client.character.characterId;
    all[id] = { ...(all[id] ?? {}), [key]: itemDefinitionId };
    require("node:fs").writeFileSync(this.skinsFile(), JSON.stringify(all, null, 1));
    // SetSkinItem makes the client strip the slot (its own skin renderer fails here), so it
    // is only sent with Z1BR_SKIN_ACK; the server dresses the model with the skin's wearable.
    if (process.env.Z1BR_SKIN_ACK) {
      this._sendRawDataReliable(client, protocol1087.setSkinItemPacket(key, itemDefinitionId, this.skinGuid(itemDefinitionId)));
    }
    // Resending the whole collection (SetSkinItemManager) here makes the gear menu
    // re-request the highlighted skin, an endless request/reply loop that eats clicks.
    if (process.env.Z1BR_SKIN_RESEND) this._sendRawDataReliable(client, protocol1087.skinManagerPacket(this.equippedSkins(client)));
    const slot = protocol1087.prototypeSlot(key);
    if (slot) this.wearItem(client, protocol1087.skinWearable(itemDefinitionId), key, true);
    console.log(`   equipped skin ${itemDefinitionId} on ${key}`);
  }

  // Christmas season (season.js): falling snow follows the player, so it is attached again
  // whenever the character is (re)spawned on the client.
  seasonSnow(client) {
    if (!this._season?.snowfallEffect) return;
    clearInterval(client._z1brSnowTimer);
    const started = Date.now();
    client._z1brSnowTimer = setInterval(() => {
      if (!this._clients[client.sessionId] || Date.now() - started > 120_000) return clearInterval(client._z1brSnowTimer);
      if (!client.characterReleased || !client.character?.isAlive) return;
      clearInterval(client._z1brSnowTimer);
      season.snowOn(this, client, this._season);
    }, 1000);
  }

  respawnPlayer(client, ...rest) {
    const result = super.respawnPlayer(client, ...rest);
    this.seasonSnow(client);
    return result;
  }

  // h1z1-server's DtoObjectInitialData lists Just Survive map objects (cut trees, props and
  // doors it hides) by terrain object id. None of them exist on the KotK maps (LoginZone, Z2):
  // the client re-applies the list every frame and fails on every id (DTOProcessorErrors
  // "OverrideRuntimeModel - Could not find runtime object", ~3,000 per second, H1Z1.exe
  // 0xac44a0), which also floods a logging client until it hangs. Not sent there.
  customizeDTO(client) {
    if (protocol1087) return;
    return super.customizeDTO(client);
  }

  async start() {
    await super.start();
    // h1z1-server's out-of-bounds "radiation" (checkInMapBounds: 1000 damage per tick, "The
    // radiation here seems to be dangerously high") uses bounds taken from its Just Survive spawn
    // grid. On the KotK map (Z2, the training world) that grid means nothing and the drop zone
    // is outside it, so a player died on arrival. Z2 spans +-4096 m.
    if (protocol1087?.ZONE === "Z2") {
      const half = Number(process.env.Z1BR_MAP_HALF_SIZE || 4096);
      this._mapBoundsMinX = this._mapBoundsMinZ = -half;
      this._mapBoundsMaxX = this._mapBoundsMaxZ = half;
      console.log(`map bounds: Z2 +-${half} m`);
    }
    this._season = season.attach(this);
    // A static clock in every zone (menu and training alike), applied after the season so the
    // launcher's setting wins. GameTimeSync then sends this time with cycle speed 0, and the
    // client holds it (h1emu's frozen-time mode, the same as config.yaml gametime.timeFrozen).
    const timeOfDay = launcherTimeOfDay();
    if (timeOfDay !== null) {
      const tm = this.inGameTimeManager;
      tm.stop();
      tm.timeFrozenByConfig = true;
      tm.time = timeOfDay;
      console.log(`time of day: ${process.env.Z1BR_TIME_OF_DAY ?? "13:00"} (static)`);
    }
    const customLooks = protocol1087?.mergeCustomAppearance(this.dynamicappearance);
    if (customLooks) {
      // super.start() already packed ReferenceData.DynamicAppearance (the model + colours of
      // every item, sent whole to each client) without these rows, so the client had no look
      // for custom skin weapons and drew the stock gun. Pack it again with them.
      await this.packDynamicAppearance();
      console.log(`custom skins: ${customLooks} item appearances from data/custom`);
    }
    if (TRAINING) {
      const { VehicleIds } = require("h1z1-server/out/servers/ZoneServer2016/models/enums");
      for (const [type, dx, dz] of TRAINING_VEHICLES) {
        this.worldObjectManager.createVehicle(this, {
          position: [TRAINING_SPAWN[0] + dx, TRAINING_SPAWN[1] + 1, TRAINING_SPAWN[2] + dz, 1],
          rotation: [0, 0, 0, 1],
          vehicleId: VehicleIds[type]
        }, true);
      }
      console.log(`   training: ${TRAINING_VEHICLES.length} vehicles parked at the drop zone`);
      const handlers = this._packetHandlers;
      const redeploy = handlers.CommandRedeploy.bind(handlers);
      handlers.CommandRedeploy = (server, client, packet) =>
        client.character.isAlive ? redeploy(server, client, packet) : this.trainingRedeploy(client);
    }
    // Every outgoing packet ends in sendTunnelData: number it, and with
    // ZONE_SEND_LIMIT=N drop everything after the Nth (to find a packet that
    // crashes the client).
    const gateway = this._gatewayServer;
    const send = gateway.sendTunnelData.bind(gateway);
    const limit = Number(process.env.ZONE_SEND_LIMIT || 0);
    const captured = {};
    let captureTimer;
    gateway.sendTunnelData = (soeClientId, data, channel) => {
      if (CAPTURE && data?.length) {
        const key = this._lastPacketName ?? `raw 0x${data.subarray(0, 2).toString("hex")}`;
        const list = (captured[key] ??= []);
        if (list.length < 3 && data.length < 200000) {
          list.push(Buffer.from(data).toString("hex"));
          clearTimeout(captureTimer);
          captureTimer = setTimeout(() => require("node:fs").writeFile(CAPTURE, JSON.stringify(captured), () => {}), 2000);
        }
      }
      if (this._lastPacketName === "Items.AddAccountItem") return send(soeClientId, data, channel);
      this._sentTrace++;
      const name = this._lastPacketName ?? `raw 0x${data.subarray(0, 2).toString("hex")}`;
      if (limit && this._sentTrace > limit) {
        if (this._sentTrace <= limit + 5) console.log(`xx #${this._sentTrace} ${name} (dropped)`);
        return;
      }
      if (this._sentTrace <= TRACE || limit) console.log(`-> #${this._sentTrace} ${name} (${data.length} bytes)`);
      return send(soeClientId, data, channel);
    };
    // Log arrivals so the launcher log shows whether the client reached the zone.
    this._gatewayServer.on("login", (soeClientId, characterId, guid, protocol) =>
      console.log(`<- zone login ${soeClientId} character ${characterId} via ${protocol}`));
    this._gatewayServer.on("disconnect", (sessionId) => console.log(`<- zone disconnect ${sessionId}`));
    // Menu camera views (StaticView 0xEA) - h1z1-server has no handler for these.
    // Skin equips from the gear menu (h1z1-server has no handler for these).
    if (protocol1087) {
      this._gatewayServer.on("tunneldata", (sessionId, data) => {
        const req = protocol1087.parseEquipRequest(data);
        const client = this._clients[sessionId];
        if (!req || !client) return;
        // The gear menu sends each click twice (and repeats while an item stays selected).
        const sig = `${req.key}:${req.itemDefinitionId}`;
        if (client._z1brLastEquip === sig && Date.now() - client._z1brLastEquipAt < 1500) return;
        client._z1brLastEquip = sig;
        client._z1brLastEquipAt = Date.now();
        this.equipSkin(client, req.key, req.itemDefinitionId);
      });
    }
    // PLAY -> TRAINING (and other world joins): the menu's Lua TransferCharacter (H1Z1.exe
    // 0x95c840 -> 0x7389d0) sends PlayerWorldTransferRequest (0xed: u32 target world, u64 +
    // u32 group data, u8, u32) to this zone server and waits for PlayerWorldTransferReply
    // (0xee + u32 status; decoder 0x38dd30, no bytes may be left over). Status 1 only raises the
    // menu's EVENT_CHARACTER_TRANSFER (0x7377e0); the UI stores the world and waits. What moves
    // the player is the world transfer packet (protocol1087.worldTransferPacket: zone 0xa7/0x0d
    // with the target zone's login data), which makes the client disconnect and connect to the
    // target zone server on its next frame. World ids are the login server's list: 1 = this menu
    // world, 2 = combat training (Z2).
    if (protocol1087) {
      const worlds = {
        1: process.env.Z1BR_MENU_ADDRESS || "127.0.0.1:1117",
        2: process.env.Z1BR_TRAINING_ADDRESS || `127.0.0.1:${process.env.TRAINING_PORT || 1118}`
      };
      const here = `127.0.0.1:${process.env.ZONE_PORT || 1117}`;
      this._gatewayServer.on("tunneldata", (sessionId, data) => {
        if (data?.[0] !== 0xed) return;
        const client = this._clients[sessionId];
        const world = data.length >= 5 ? data.readUInt32LE(1) : 0;
        console.log(`<- world transfer request: world ${world} (${data.toString("hex")})`);
        if (!client) return;
        const target = worlds[world];
        const status = Buffer.alloc(5);
        status[0] = 0xee;
        status.writeUInt32LE(target ? 1 : 0, 1);
        this._lastPacketName = `PlayerWorldTransferReply (world ${world})`;
        this._sendRawDataReliable(client, status);
        this._lastPacketName = undefined;
        if (!target || target === here) return;
        // Enter the target world through a fresh login. The in-session world transfer (a7/0d,
        // worldTransfer below) reconnects but the client never reloads the zone - it stays in
        // WaitForTeleport/Running with the menu's LoginZone loaded, an empty grey world over
        // Z2 coordinates (client log 2026-09-24). A relogin runs WaitForFirstZone, a full zone
        // load: CompleteLogoutProcess (ClientUpdate 0x30; H1Z1.exe 0x407ea7 -> relogin, the
        // same path as h1z1-server's logout) and the login server sends the character to the
        // world recorded here (loginserver.js pendingWorld).
        pendingWorldWrite(client.character.characterId, world);
        client.properlyLogout = true;
        this.sendData(client, "ClientUpdate.CompleteLogoutProcess", {});
        console.log(`   world transfer: ${client.character.name} -> world ${world} (${target}) via relogin`);
      });
    }
    // Menu cameras: every KotK menu screen asks for a StaticView; without a reply the client
    // keeps the third-person camera behind the character (back to the camera, centred under
    // the skin grid). On by default in the menu zone; Z1BR_MENU_VIEWS=0 turns it off.
    const menuViews = process.env.Z1BR_MENU_VIEWS ? process.env.Z1BR_MENU_VIEWS !== "0" : protocol1087?.ZONE === "LoginZone";
    if (protocol1087 && menuViews) {
      this._gatewayServer.on("tunneldata", (sessionId, data) => {
        const view = protocol1087.parseStaticViewRequest(data);
        const client = this._clients[sessionId];
        if (view === null || !client) return;
        this.sendMenuView(client, view);
      });
      // The view is built around where the character stands; if the client moves it
      // (it settles onto the ground after loading), rebuild the current view there.
      setInterval(() => {
        for (const client of Object.values(this._clients)) {
          const at = client._z1brView?.feet, now = client.character?.state?.position;
          if (at && now && Math.hypot(now[0] - at[0], now[1] - at[1], now[2] - at[2]) > 0.5) {
            this.sendMenuView(client, client._z1brView.name);
          }
        }
      }, 1000);
    }
  }

  sendMenuView(client, name) {
    this.showArmor(client, !/gearchest$/.test(name));
    const feet = [...client.character.state.position].slice(0, 3);
    const heading = Number(protocol1087.menuViews().heading ?? 0);
    client._z1brView = { name, feet };
    this._lastPacketName = `StaticView reply (${name})`;
    this._sendRawDataReliable(client, protocol1087.staticViewReply(name, feet, heading));
    this._lastPacketName = undefined;
  }

  // The chest (shirt) screen hides the body armour so the shirt being picked is visible; it
  // comes back on any other screen. Only the client's view changes (sent straight to it:
  // h1z1-server's equipment broadcasts skip the owner); the armour stays equipped.
  showArmor(client, visible) {
    const { LoadoutSlots } = require("h1z1-server/out/servers/ZoneServer2016/models/enums");
    const armor = client.character._loadout[LoadoutSlots.ARMOR];
    const slotId = armor?.itemDefinitionId ? this.getItemDefinition(armor.itemDefinitionId)?.PASSIVE_EQUIP_SLOT_ID : 0;
    if (!slotId || !client.character._equipment[slotId] || Boolean(client._z1brArmorHidden) === !visible) return;
    client._z1brArmorHidden = !visible;
    if (visible) {
      this.sendData(client, "Equipment.SetCharacterEquipmentSlot", client.character.pGetEquipmentSlotFull(slotId));
    } else {
      this.sendData(client, "Equipment.UnsetCharacterEquipmentSlot", {
        characterData: { characterId: client.character.characterId },
        slotId
      });
    }
  }

  async onZoneLoginEvent(client) {
    console.log(`   zone ready for ${client.character?.name ?? client.characterId}`);
    return super.onZoneLoginEvent(client);
  }
}

const server = new Z1BRZoneServer(
  Number(process.env.ZONE_PORT || 1117),
  Buffer.from("F70IaxuU8C/w7FPXY1ibXw==", "base64"),
  process.env.MONGO_URL || "",
  Number(process.env.WORLD_ID || 1)
);
server.start();
