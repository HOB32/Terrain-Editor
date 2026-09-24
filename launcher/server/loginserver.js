// Login server, from h1emu-server-template/src/loginserver.ts.
// An empty MONGO_URL puts h1z1-server in solo mode: accounts and characters are
// stored on disk, no MongoDB needed.
const fs = require("node:fs");
const { LoginServer } = require("h1z1-server");
const DataSchema = require("h1z1-dataschema").default;
const { applicationDataKOTK } = require("h1z1-server/out/packets/LoginUdp/LoginUdp_11/loginpackets");

const KOTK = 3; // GAME_VERSIONS.H1Z1_KOTK_PS3 - what the launcher's session id announces
const JS2016 = 2; // GAME_VERSIONS.H1Z1_6dec_2016
// Combat training world. The KotK play menu finds worlds by game mode: getTrainingWorldId ->
// GetServersByGameModeUiTag("Training") (H1Z1.exe 0x95c000 -> predicate 0xbf2630) matches a
// server whose game mode id (entry +0x90) maps to a GameModeDefinitions.txt row with that UI
// tag. The id is the Mode attribute of the server's populationData <Population> element
// (parser 0x735580, copied by 0x738130). Training = game mode 15. EnterGame (0x95b7b0 ->
// 0x731900) then sends a CharacterLoginRequest for that server. TRAINING_PORT=0 hides it.
// The server list layout h1z1-server sends is what the 1087 client reads (array reader
// H1Z1.exe 0xae3400): u32 count, then per server the record (0xae3070: u64 id + state, u8
// locked, name, u32 nameId, description, u32 descriptionId, u32 reqFeatureId, serverInfo,
// u32 populationLevel, populationData, AccessExpression) followed by a u8 allowedAccess
// (0xae34ad). Do not drop allowedAccess: without it the client rejects the list, asks again
// and never logs in (black screen). tools/check_server_list.js decodes it the client's way.
const TRAINING_SERVER_ID = 2;
const TRAINING_MODE = 15;
const TRAINING_PORT = Number(process.env.TRAINING_PORT ?? 1118);
// headActor -> head type (h1z1-server Characters enum)
const HEAD_TYPES = {
  "SurvivorMale_Head_01.adr": 1,
  "SurvivorMale_Head_02.adr": 2,
  "SurvivorFemale_Head_02.adr": 4,
  "SurvivorMale_Head_03.adr": 5,
  "SurvivorFemale_Head_03.adr": 6,
};

// h1z1-server 0.49.1's KotK path does not work end to end for the Z1BR client:
// - it answers LoginRequest with the 2015 (LoginUdp_9) reply, which cannot be
//   packed for a LoginUdp_11 client, so the client hears nothing;
// - solo characters go to single_player_charactersKOTK.json, but ZoneServer2016
//   only reads single_player_characters2016.json ("Single player character not found");
// - solo CharacterLoginReply skips the KotK applicationData layout (two leading
//   bytes), so the client cannot read the zone address.
// So a Z1BR client stays KotK (KotK server list etc.), gets the 2016 LoginUdp_11
// reply, and its character storage is pointed at the 2016 file the zone reads.
class Z1BRLoginServer extends LoginServer {
  constructor(...args) {
    super(...args);
    // Characters created before this fix live in the KotK file; carry them over once.
    const kotk = `${this._appDataFolder}/single_player_charactersKOTK.json`;
    const js2016 = `${this._appDataFolder}/single_player_characters2016.json`;
    try {
      const existing = fs.existsSync(js2016) ? JSON.parse(fs.readFileSync(js2016, "utf8")) : [];
      if (fs.existsSync(kotk) && existing.length === 0) {
        fs.writeFileSync(js2016, fs.readFileSync(kotk));
        console.log("Moved Z1BR characters to single_player_characters2016.json");
      }
    } catch (e) {
      console.error(e);
    }
  }

  async LoginRequest(client, request) {
    console.log(`<- LoginRequest from ${client.address}:${client.port} via ${client.protocolName}`);
    // A LoginUdp_11 client is always this KotK/Z1BR build. Launched with a bare session id
    // ("0", as older launch settings and other launchers pass), h1z1-server throws "Invalid
    // sessionId" and falls back to Just Survive 2016, and the login goes nowhere.
    if (client.protocolName === "LoginUdp_11") {
      let parsed;
      try {
        parsed = JSON.parse(String(request.sessionId).replaceAll("\\", ""));
      } catch {}
      if (!parsed?.sessionId || !parsed?.gameVersion) {
        const id = String(parsed?.sessionId ?? (typeof parsed === "object" ? "" : parsed ?? request.sessionId) ?? "") || "0";
        console.log(`   session id ${JSON.stringify(request.sessionId)} -> KotK session "${id}"`);
        request = { ...request, sessionId: JSON.stringify({ sessionId: id, gameVersion: KOTK }) };
      }
    }
    return super.LoginRequest(client, request);
  }

  // Character storage runs as 2016 so it shares single_player_characters2016.json
  // with the zone; the stored format is identical for both versions.
  async asStorage2016(client, run) {
    if (client.gameVersion !== KOTK) return run();
    client.gameVersion = JS2016;
    try {
      return await run();
    } finally {
      client.gameVersion = KOTK;
    }
  }

  loadCharacterData(client) {
    return this.asStorage2016(client, () => super.loadCharacterData(client));
  }

  CharacterCreateRequest(client, packet) {
    return this.asStorage2016(client, () => super.CharacterCreateRequest(client, packet));
  }

  CharacterDeleteRequest(client, packet) {
    return this.asStorage2016(client, () => super.CharacterDeleteRequest(client, packet));
  }

  // Solo mode always answers with the menu zone (:1117, server 1); the training world is
  // its own zone server.
  // A world the zone server sent this character to (zoneserver.js: PLAY -> TRAINING logs the
  // client out and back in, and the relogin lands here). One use, valid for five minutes.
  pendingWorld(characterId) {
    const file = `${this._appDataFolder}/z1br_world_transfers.json`;
    try {
      const all = JSON.parse(fs.readFileSync(file, "utf8"));
      const entry = all[characterId];
      if (!entry) return null;
      delete all[characterId];
      fs.writeFileSync(file, JSON.stringify(all, null, 1));
      return Date.now() - entry.at < 300_000 ? entry.world : null;
    } catch {
      return null;
    }
  }

  async CharacterLoginRequest(client, packet) {
    console.log(`<- CharacterLoginRequest server ${packet.serverId}`);
    const pending = this.pendingWorld(packet.characterId);
    if (pending) {
      console.log(`   pending world transfer: character ${packet.characterId} -> world ${pending}`);
      packet = { ...packet, serverId: pending };
    }
    if (!this._soloMode || !TRAINING_PORT || packet.serverId !== TRAINING_SERVER_ID) {
      return super.CharacterLoginRequest(client, packet);
    }
    const reply = await this.getCharactersLoginInfoSolo(client, packet.characterId);
    reply.serverId = TRAINING_SERVER_ID;
    reply.applicationData.serverAddress = `${this._soloPlayIp}:${TRAINING_PORT}`;
    this.sendData(client, "CharacterLoginReply", reply);
    return true;
  }

  // The menu world (server 1) plus the combat training world, told apart by game mode.
  withTrainingWorld(servers) {
    if (!TRAINING_PORT || !servers.length || servers.some((s) => s.serverId === TRAINING_SERVER_ID)) return servers;
    const menu = servers[0];
    const training = {
      ...menu,
      serverId: TRAINING_SERVER_ID,
      name: "Combat Training",
      description: "Local combat training",
      populationData: menu.populationData
        .replace(/PingAdr="[^"]*"/, `PingAdr="127.0.0.1:${TRAINING_PORT}"`)
        .replace(/Mode="[^"]*"/, `Mode="${TRAINING_MODE}"`)
        // The play menu's hasRulesetWorld -> GetServersByRulesetDesignName (predicate
        // H1Z1.exe 0xbf9400) is a substring search of the ruleset name in this attribute;
        // empty, the Training entry found a game-mode world but stayed inactive.
        .replace(/Rulesets="[^"]*"/, 'Rulesets="Training"')
        .replace(/IsLogin="[^"]*"/, 'IsLogin="0"')
    };
    return [menu, training, ...servers.slice(1)];
  }

  // The solo character list leaves payload.headId at 0, which the KotK client reads as
  // "no portrait picked" and sends the player to the Select Portrait screen
  // (client log: WaitForCharacterSelectLoad -> CharacterCreateOrDelete). Derive the
  // head type (Characters enum 1-6, shared/functions getCharacterModelData) from the save.
  withHead(entry) {
    if (entry.payload?.headId) return entry;
    let saved;
    try {
      saved = JSON.parse(fs.readFileSync(`${this._appDataFolder}/single_player_characters2016.json`, "utf8"))
        .find((c) => c.characterId === entry.characterId);
    } catch (e) {
      console.error(e);
    }
    const head = saved?.headType || HEAD_TYPES[saved?.headActor] || (entry.payload?.gender === 2 ? 4 : 1);
    return { ...entry, payload: { ...entry.payload, headId: head } };
  }

  sendData(client, packetName, obj) {
    if (client.protocolName === "LoginUdp_11" && client.gameVersion === KOTK) {
      if (packetName === "LoginReply") {
        obj = { ...require("h1z1-server/data/2016/dataSources/LoginData.json"), isMember: true };
      } else if (packetName === "CharacterLoginReply" && !Buffer.isBuffer(obj.applicationData)) {
        console.log(`   zone ${obj.applicationData.serverAddress}, character ${obj.characterId}`);
        obj = { ...obj, applicationData: DataSchema.pack(applicationDataKOTK, obj.applicationData).data };
      }
      if (packetName === "CharacterSelectInfoReply") obj = { ...obj, characters: obj.characters.map((c) => this.withHead(c)) };
      if (packetName === "ServerListReply") obj = { ...obj, servers: this.withTrainingWorld(obj.servers) };
      console.log(`-> ${packetName} (${client.address}:${client.port})`);
      if (packetName === "CharacterSelectInfoReply") console.log(`   characters: ${JSON.stringify(obj.characters)}`);
      if (packetName === "ServerListReply") console.log(`   servers: ${JSON.stringify(obj.servers)}`);
    }
    return super.sendData(client, packetName, obj);
  }
}

const server = new Z1BRLoginServer(Number(process.env.LOGIN_PORT || 1115), process.env.MONGO_URL || "");
server.start();
