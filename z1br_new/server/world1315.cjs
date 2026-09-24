const {Writer}=require('./login16.cjs');
const {loadInstalledSettings,encodeSettings,literalLz4}=require('./settings1315.cjs');

function initializationParameters() {
  // BR1315 consumer 0x140efce20, reader 0x140e48d38,
  // ruleset collection reader 0x140e37220. Empty rulesets are valid framing.
  return new Writer(0x63).string('LIVE_KOTK').string('SKU_Is_KotK').uint32(0).finish();
}
const packedSettings=new WeakMap();
function zoneDetails(settings=loadInstalledSettings(),world={}) {
  // Reader 0x140e23d50; sky 0x140e2e910; compressed settings 0x140e2f8d0.
  // Scene metadata values are development defaults, pending live validation.
  const practice=world.mode==='combat';
  const w=new Writer(0x14).string(practice?'PracticeZone':'LoginZone').uint32(4).byte(false);
  const floats=[0,0,1,1,0,20,1,0,0,0,0,0,0,1,0,0,0,0,0,0,0];
  const writeFloat=value=>{const b=Buffer.alloc(4); b.writeFloatLE(value); w.parts.push(b);};
  floats.forEach(writeFloat); w.string('');
  Array(12).fill(0).forEach(writeFloat);
  // First u32 after the sky is the client's WORLD MODE (struct +0x2c -> setter 0x140f74010 ->
  // [game+0x389dc]). 4 = front-end lobby. Only in mode 4 does ClientSkinItemManager run
  // SelectEditorSkinItemCollectionId on ZoneDoneSendingInitialData (0x14114df33) and enable the
  // character / weapon / vehicle / skin previews. Mode 1 makes the client treat LoginZone as a
  // gameplay world, so the customisation screen stays empty ("AttachmentGroup has no entries").
  const WORLD_MODE=practice?1:4;
  w.uint32(WORLD_MODE).uint32(1).uint32(0).uint32(0).uint32(0).uint64(0)
    .byte(false).string('').string('').byte(true).byte(false).uint32(0);
  // This decoder REPLACES the client's defaults. An empty table crashes model
  // attachment initialization (null Model.DescriptorReplaceString lookup).
  // The settings table is the same for every login; encode and compress it once per table.
  let packed=packedSettings.get(settings);
  if(!packed){const encoded=encodeSettings(settings);packed={raw:encoded,compressed:literalLz4(encoded)};packedSettings.set(settings,packed);}
  const {raw,compressed}=packed;
  w.uint32(compressed.length).uint32(raw.length); w.parts.push(compressed);
  return w.finish();
}
const COMBAT_SPAWN=[-120,25.2,-450];
const SKY=[0,0,1,1,0,20,1,0,0,0,0,0,0,1,0,0,0,0,0,0,0];
function beginZoning(world={}) {
  // In-world zone switch. Reader 0x140e220f0, consumer 0x140ef7880 ("RECEIVED=Begin
  // Zoning"): string zone | u32 type | vec4 position | vec4 rotation | sky 0x140e2e910 |
  // u8 | u32 world mode (+0x84 -> setter 0x140f74010) | f32 | u32 x4 | u64 | u8 x3 |
  // string | string | u32. The consumer drives the run-state transition and the
  // zone load (0x140f87a80); a reconnect alone leaves the client Running in the lobby.
  const practice=world.mode==='combat';
  const w=new Writer(0x0b).string(practice?'PracticeZone':'LoginZone').uint32(4);
  const writeFloat=value=>{const b=Buffer.alloc(4); b.writeFloatLE(value); w.parts.push(b);};
  [...(practice?COMBAT_SPAWN:[0,0,0]),1,0,0,0,1].forEach(writeFloat);
  SKY.forEach(writeFloat); w.string(''); Array(12).fill(0).forEach(writeFloat);
  w.byte(false).uint32(practice?1:4); writeFloat(0);
  w.uint32(1).uint32(0).uint32(0).uint32(0).uint64(0).byte(false).byte(false).byte(false)
    .string('').string('').uint32(0);
  return w.finish();
}
// Resolved from the installed HeadTypes table; the fixed list is only for a run with no client
// present (unit tests, the load harness), where no head is drawn anyway.
const FALLBACK_HEADS={1:'SurvivorMale_Head_01.adr',2:'SurvivorMale_Head_02.adr',
  3:'SurvivorFemale_Head_01.adr',4:'SurvivorFemale_Head_02.adr'};
function headActor(character) {
  try{return require('./identity1315.cjs').headActor(character);}
  catch{return FALLBACK_HEADS[character.headId]||'';}
}
function playerData(character,world={}) {
  if(!character || !/^[A-Za-z0-9]{3,20}$/.test(character.name)) throw new Error('Invalid local player');
  // Minimal empty-collection path through BR1315 reader 0x140e16d80.
  // Isolated native-decoder trace consumes exactly 841 bytes before names.
  const data=Buffer.alloc(841);
  data.writeBigUInt64LE(BigInt(character.id),0);
  data.writeBigUInt64LE(BigInt(character.id),8);
  // Installed Skin_01 survivor models. FullBody 9441 references a missing LOD material.
  data.writeUInt32LE(character.gender===2?9474:9469,24);
  data.writeUInt32LE(character.headId,56);
  data.writeUInt32LE(character.skinToneId,64);
  const position=world.mode==='combat'?COMBAT_SPAWN:require('./menu-scene1315.cjs').PREVIEW_POSITION;
  position.forEach((value,index)=>data.writeFloatLE(value,76+index*4));
  data.writeFloatLE(1,88); // position W
  data.writeFloatLE(1,104); // rotation W
  data.writeUInt32LE(character.gender,250);
  const profileId=character.profileId??270;
  if(!Number.isInteger(profileId)||profileId<=0||profileId>0xffffffff) throw new Error('Invalid local profile');
  data.writeUInt32LE(1,222); // profile count
  data.writeUInt32LE(profileId,226); // selected profile, after profile collection
  // BR1315 profile reader 0x140e18980 consumes 88 bytes with no abilities.
  const profile=Buffer.alloc(88); profile.writeUInt32LE(profileId,0);
  // HeadTypes.txt carries eight faces, not the four an earlier fixed map assumed; ids 5-8 were
  // being sent as an empty head, which is a different character from the one that was created.
  const replacements=[[28,headActor(character)],[120,character.name],[132,character.name]];
  const parts=[]; let previous=0;
  for(const [offset,text] of replacements) {
    parts.push(data.subarray(previous,offset));
    const value=Buffer.from(text),field=Buffer.alloc(4+value.length);
    field.writeUInt32LE(value.length); value.copy(field,4); parts.push(field);
    previous=offset+4;
  }
  parts.push(data.subarray(previous,226),profile,data.subarray(226));
  return Buffer.concat(parts);
}
function sendSelf(character,world={}) {
  return new Writer(3).blob(playerData(character,world)).string('').string('').finish();
}
// Re-read per connection so the order can be changed between queue attempts
// without restarting the server: state/combat-strategy.json {"beginZoning":
// "before" | "after" | "only" | "none"}.
function combatStrategy() {
  try {
    const file=require('node:path').join(__dirname,'state','combat-strategy.json');
    const value=JSON.parse(require('node:fs').readFileSync(file,'utf8')).beginZoning;
    if(['before','after','only','none'].includes(value)) return {beginZoning:value};
  } catch {}
  return {beginZoning:'before'};
}
// GameTimeSync `1b | u64 unix seconds | f32 cycle speed | u8` (reader 0x141468a00, 14 bytes,
// handler 0x141469180 -> EVENT_GAME_TIME_UPDATED). The client asks for it with the same packet
// every ~11 s until it is answered. Weapon timers run on this clock: without it the client
// reports `ReloadWeapon / weapon is busy` forever and input locks as if the link were dead.
// The client reads the value modulo 86400 as the time of day (h1emu's IngameTimeManager keeps the
// same seconds-into-the-day clock). Each local session starts at Z1BR_TIME_OF_DAY ("HH:MM",
// default 13:00 = 1 pm) and advances in real time so weapon timers keep working.
function timeOfDaySeconds(text=process.env.Z1BR_TIME_OF_DAY||'13:00') {
  const match=/^\s*(\d{1,2})(?::(\d{2}))?\s*$/.exec(text);
  if(!match||Number(match[1])>23||Number(match[2]||0)>59) throw new Error('Z1BR_TIME_OF_DAY must be HH:MM (00:00-23:59)');
  return Number(match[1])*3600+Number(match[2]||0)*60;
}
const GAME_CLOCK_ORIGIN=Date.now(),GAME_CLOCK_START=timeOfDaySeconds();
function gameTimeSync(now=Date.now(), origin=GAME_CLOCK_ORIGIN, start=GAME_CLOCK_START) {
  const seconds=Math.floor(origin/86400000)*86400+start+Math.floor((now-origin)/1000);
  const out=Buffer.alloc(14);out[0]=0x1b;
  out.writeBigUInt64LE(BigInt(seconds),1);out.writeFloatLE(1,9);out[13]=0;
  return out;
}
function initialize(send,log,character,settings=loadInstalledSettings(),world={}) {
  const zoning=world.mode==='combat'?combatStrategy().beginZoning:'none';
  const packets=[['InitializationParameters',initializationParameters()]];
  if(zoning==='before'||zoning==='only') packets.push(['ClientBeginZoning',beginZoning(world)]);
  if(zoning!=='only') {
    packets.push(['SendZoneDetails',zoneDetails(settings,world)]);
    if(character) packets.push(['SendSelfToClient',sendSelf(character,world)]);
  }
  if(zoning==='after') packets.push(['ClientBeginZoning',beginZoning(world)]);
  packets.push(['GameTimeSync',gameTimeSync()]);
  if(zoning!=='none') log(JSON.stringify({event:'combat-strategy',beginZoning:zoning}));
  for(const [name,packet] of packets) {
    send(packet);
    log(JSON.stringify({event:'world-reply',name,bytes:packet.length}));
  }
  log(JSON.stringify({event:'world-settings-sent',count:settings.length}));
}
module.exports={initializationParameters,zoneDetails,beginZoning,gameTimeSync,timeOfDaySeconds,playerData,sendSelf,initialize};
