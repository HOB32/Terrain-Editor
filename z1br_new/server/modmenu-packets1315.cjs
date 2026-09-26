// Packet builders the Moderator Menu needs that no other module writes yet. Each exists only once
// its BR1315 reader is decoded; modmenu1315.cjs treats a missing builder as "not decoded yet" and
// the menu shows that action disabled - nothing is sent on a guess.
//
// Layouts recovered 2026-09-25 by running each reader in an emulator (unicorn) over the decrypted
// client (%LOCALAPPDATA%/z1br-new/unpacked/H1Z1.unpacked.exe), checked first against two readers
// already documented (GameTimeSync 0x141468a00, sky 0x140e2e910). Byte widths are proven; field
// meanings past what the consumer code shows are marked. PROTOCOL-NOTES "Moderator Menu" has the
// detail. Subtype width is per family: ClientUpdate (0x11) u16, Character (0x0f) / Mount (0x64) u8.
const {Writer}=require('./login16.cjs');

function floats(w,values){for(const v of values){const b=Buffer.alloc(4);b.writeFloatLE(Number(v)||0);w.parts.push(b);}return w;}
const yawQuaternion=yaw=>[0,Math.sin(yaw/2),0,Math.cos(yaw/2)];

// ClientUpdate.UpdateLocation 11 0a 00, 38 bytes. Reader 0x1400a0524 (body 0x140e1bca0), consumer
// 0x140ef8d24: vec4 position | vec4 rotation | u8 apply (non-zero moves the local player,
// 0x140ef8d95) | u8 moveState (player+0x5d0) | u8 triggerLoadingScreen (client+0x38991: waits for
// world-ready again). A teleport within the zone is 1,0,0.
function updateLocation(position,yaw=0) {
  const w=new Writer(0x11);w.parts.push(Buffer.from([0x0a,0]));
  floats(w,[...position.slice(0,3),1,...yawQuaternion(yaw)]);
  return w.byte(true).uint8(0).uint8(0).finish();
}
// UpdateWeatherData b7: reader 0x140e4aab0 reads the opcode and hands the rest to the sky reader
// 0x140e2e910 - the same block SendZoneDetails carries (world1315 skyTemplate) - into the live
// weather at client+0x37670, applied by 0x1400fad8a.
function updateWeather(sky) {
  const w=new Writer(0xb7);floats(w,sky.floats);w.string(sky.cloudFile||'');floats(w,sky.clouds);
  return w.finish();
}
// ShowSystemMessage 3c, 14 bytes + text. Reader 0x1400f0ea7: u32 stringId (used only when the text is
// empty) | string | u32 | u8 colour (0x140ee4330: 0 red, 1 green, 2 blue, 3 yellow, 4 white). The
// display (0x140f7b930) drops an identical repeat within 5 s.
const MESSAGE_COLOURS={red:0,green:1,blue:2,yellow:3,white:4};
function systemMessage(text,colour='yellow') {
  return new Writer(0x3c).uint32(0).string(String(text).slice(0,240)).uint32(0).uint8(MESSAGE_COLOURS[colour]??3).finish();
}
// ClientUpdate.ItemDelete 11 04 00, 28 bytes. Reader 0x1400bb513: u64 characterId (the local player's
// -> HandleItemDelete 0x1411e6c00) | u64 itemGuid | u32, u32 (context/reason) | u8 (extra callback).
function itemDelete(characterId,itemGuid) {
  const w=new Writer(0x11);w.parts.push(Buffer.from([0x04,0]));
  return w.uint64(characterId).uint64(itemGuid).uint32(0).uint32(0).uint8(0).finish();
}
// AddSimpleNpc 81, 75 bytes. Reader 0x1400dc209, apply 0x141284800 / 0x14101cf90: u64 characterId |
// u8 | vec3 position | vec3 rotation | u32 | u64 (actor+0x3d8; 1080's terrainObjectId) | u32 modelId
// (Models.txt, only if > 0) | vec4 scale | u32 | u8 | f32 health. No transientId in 1315.
function addSimpleNpc({guid,modelId,position,yaw=0,scale=1}) {
  const w=new Writer(0x81).uint64(guid).uint8(0);
  floats(w,position.slice(0,3));floats(w,[yaw,0,0]);
  w.uint32(0).uint64(0).uint32(modelId);floats(w,[scale,scale,scale,1]);
  w.uint32(0).uint8(0);floats(w,[100]);
  return w.finish();
}
// The lightweight actor block shared by AddLightweightNpc c3 (215 bytes with empty strings; reader
// 0x1400720f7, constructor 0x1400faabf) and AddLightweightVehicle c4. Fields in 1080's names where
// the types line up. attachedObject must stay 0 (non-zero adds 43 bytes). The 1315 tail after
// useCollision (f32, u32, u32, u64, u32 x3) is sent as zeros.
function lightweight(w,{guid,name='',modelId,position,yaw=0,scale=1,vehicleId=0,profileId=0}) {
  w.uint64(guid).string(name).uint32(0).uint8(0).uint32(modelId);
  floats(w,[scale,scale,scale,1]);w.string('').string('').uint32(0);
  floats(w,position.slice(0,3));floats(w,yawQuaternion(yaw));floats(w,[0,0,0,0]);
  w.uint64(0);floats(w,[0]);w.string('').string('').string('');
  w.uint32(vehicleId).uint32(0).uint32(0).uint8(0).uint32(profileId);
  w.parts.push(Buffer.from([0x00,0x20,0x00]));             // flags, the constructor's default
  w.uint8(0).uint32(0).uint64(0).uint64(0)                  // movementVersion, u32, managerCharacterId, attachedObject
   .uint32(0).uint32(0).uint64(0).uint32(0).uint32(1);      // ..., useCollision
  floats(w,[0]);w.uint32(0).uint32(0).uint64(0).uint32(0).uint32(0).uint32(0);
  return w;
}
function addNpc(spec) {return lightweight(new Writer(0xc3),spec).finish();}
// AddLightweightVehicle c4, 242 bytes with empty strings (reader 0x14009bd03): the actor block, then
// u64 | u32 | u32 | positionUpdate (u16 flags 0 | u32 sequenceTime | u8 - 7 bytes when flags = 0) |
// string. vehicleId (Vehicles.txt) 1337 is the game's own Observer (flying spectator vehicle).
function addVehicle(spec) {
  const w=lightweight(new Writer(0xc4),spec);
  w.uint64(0).uint32(0).uint32(0);w.parts.push(Buffer.from([0,0]));w.uint32(0).uint8(0).string('');
  return w.finish();
}
// Mount.MountResponse 64 02, 74 bytes + strings (reader 0x1400aaa5b, handler 0x1410b3ce0): u64 character
// | u64 vehicle | u32 seat | u32 (1080 default 1) | u32 isDriver | u32 debug | u32 x3 | 4 identity
// strings | u64 | string tag. Same shape as the 1087 audit's 74 bytes.
function mount(characterId,vehicleGuid,name='') {
  const w=new Writer(0x64).uint8(0x02).uint64(characterId).uint64(vehicleGuid)
    .uint32(0).uint32(1).uint32(1).uint32(0).uint32(0).uint32(0).uint32(0)
    .string('').string('').string('').string(name).uint64(0).string('');
  return w.finish();
}
// Mount.DismountResponse 64 04, 26 bytes: u64 character | u64 vehicle | u32 debug | u8
// removePlayerControl | u8 | u8 | u8.
function dismount(characterId,vehicleGuid) {
  return new Writer(0x64).uint8(0x04).uint64(characterId).uint64(vehicleGuid).uint32(0).uint8(0).uint8(0).uint8(0).uint8(0).finish();
}
// Character.RemovePlayer 0f 01, 12 bytes: u64 characterId | u16 0 (any value but 1 removes the actor
// at once through actor vtable+0x1e0).
function removeObject(guid) {
  const w=new Writer(0x0f).uint8(0x01).uint64(guid);w.parts.push(Buffer.from([0,0]));return w.finish();
}
// Character.UpdateCharacterState 0f 0a, 22 bytes: u64 character | u64 state bits | u32 gameTime
// (reader 0x1400b3e71, apply 0x141093d80). The client SETS these bits and clears every other one,
// so bit 0 (visible - menu-scene1315 sends 1) must always be included. Bit names from the client's
// own table at 0x1427986e4.
const STATE_BITS={visible:0,invincibility:25,safeLanding:26,movementDisabled:28,flying:29,gmHidden:31,
  griefInvulnerability:32,devFlag:33,invulnerable:35};
function characterState(characterId,flags) {
  let bits=1n;
  for(const [name,on] of Object.entries(flags))if(on&&STATE_BITS[name]!==undefined)bits|=1n<<BigInt(STATE_BITS[name]);
  return new Writer(0x0f).uint8(0x0a).uint64(characterId).uint64(bits).uint32(1).finish();
}

// The client's own position updates (inbound, reliable channel 2, no opcode): h1emu's packed
// positionUpdate, confirmed on 2026-09-25 captures - the combat spawn decodes to exactly
// (-120, 24.88, -450) and then follows the player. u16 flags | u32 sequenceTime | u8 | flags&1:
// stance (unsigned 2-bit-length int) | flags&2: x, y, z (signed 2-bit-length ints, centimetres).
// flags&0x20 is not a plain float heading in 1315, so the facing comes from movement instead.
function packedInt(data,at,signed) {
  let value=data[at];const n=signed?(value>>1)&3:value&3;
  for(let i=0;i<n;i++)value+=data[at+i+1]*2**((i+1)*8);
  value=signed?Math.floor(value/8):Math.floor(value/4);
  return {value:signed&&data[at]&1?-value:value,length:n+1};
}
function readPosition(payload) {
  if(payload.length<10||payload.length>64)return null;
  const flags=payload.readUInt16LE(0);if(!(flags&2))return null;
  let at=7;
  if(flags&1)at+=packedInt(payload,at,false).length;
  const position=[];
  for(let i=0;i<3;i++){if(at>=payload.length)return null;const v=packedInt(payload,at,true);position.push(v.value/100);at+=v.length;}
  if(position.some(v=>!Number.isFinite(v)||Math.abs(v)>9000))return null;
  return {position};
}
// ------------------------------------------------------------------ the game's own host panel (ADMIN_PANEL)
// The new UI's ADMIN_PANEL (BRWidgetDefinitions id 103, AdminPanel.gfx) is the organized-play host
// panel. It opens with the ToggleHostPanel action (O) when UIBindingOrganizedPlay.IsModerator() -
// role >= 3, the u32 the SendSelf player blob carries at len-16 (reader 0x140e16d80, write
// 0x140e18285; world1315.playerData writes it at 825 of the 841-byte template).
//
// Participants list - Spectator cf 02 00, accepted only when role >= 3 (0x140ef1a7b):
//   u32 listType (0 players) | u32 n | n x entry | u32 0
//   entry (84 bytes with empty strings): u64 guid | string name | string | u8 u8 u32 u16 u16 u8 u8
//   u16 u16 u16 u8 u8 | u32 0 | u8 x4 u16 u16 u32 | u32 0 | u32 f32 u64 u64 u32
function participants(players) {
  const w=new Writer(0xcf);w.parts.push(Buffer.from([0x02,0x00]));w.uint32(0).uint32(players.length);
  for(const p of players){
    w.uint64(p.guid).string(p.name).string('');
    w.parts.push(Buffer.alloc(20));      // u8 u8 u32 u16 u16 u8 u8 u16 u16 u16 u8 u8
    w.uint32(0);w.parts.push(Buffer.alloc(12));w.uint32(0);   // u8x4 u16 u16 u32 | u32
    w.uint32(0);floats(w,[0]);w.uint64(0).uint64(0).uint32(0);
  }
  return w.uint32(0).finish();
}
// Command.AddWorldCommand 09 3e 00 | string name: registers `name` in the client's command table under
// __sendworldcommand (0x14172c8b0), so a typed /name goes to the server as ExecuteCommand
// 09 40 00 | u32 flhash(UPPER(name)) | string args. Refused (AdminCommands.log) if a local command has it.
function registerCommand(name) {
  const w=new Writer(0x09);w.parts.push(Buffer.from([0x3e,0x00]));return w.string(name).finish();
}
// The panel's Paused toggle state: bb 1e 00 | u8 paused (fires the panel's re-read).
function hostPaused(paused) {return Buffer.from([0xbb,0x1e,0x00,paused?1:0]);}
// Command.OrganizedGameRequest 09 59 00, sent by the panel (serializer 0x14128f420):
//   u32 cmd | u64 guid | f32 x4 | string | u32 arg | u32 0
// cmd: 1 goto, 2 teleport, 3 message, 4 kick, 5 observer, 6 hour, 7 hourpause, 8 vehicle max,
//      9 summon, 10 gas centre (x = f32[0], z = f32[2]), 11 gas paused, 12 gas on, 13 end, 14 start, 15 spawn item
const ORGANIZED={1:'goto',2:'teleport',3:'message',4:'kick',5:'observer',6:'hour',7:'hourpause',8:'vehicleMax',
  9:'summon',10:'gasCenter',11:'gasPaused',12:'gasOn',13:'endMatch',14:'startMatch',15:'spawnItem'};
function parseOrganizedRequest(p) {
  if(p.length<39||p[0]!==0x09||p[1]!==0x59||p[2]!==0)return null;
  const cmd=p.readUInt32LE(3),guid=p.readBigUInt64LE(7),vec=[0,1,2,3].map(i=>p.readFloatLE(15+i*4));
  const len=p.readUInt32LE(31);if(35+len+8>p.length)return null;
  const text=p.subarray(35,35+len).toString('utf8'),arg=p.readUInt32LE(35+len);
  return {cmd,name:ORGANIZED[cmd]||`cmd${cmd}`,guid,vec,text,arg};
}
// Whitelist d0 (client command /whitelist, 0x141741920): d0 | u8 sub | u32 worldId | string name | u32 perm | tail
// sub 1 add / 2 remove (perm 1 owner, 2 moderator, 3 block), 4 start match, 5 end, 6 kick, 7 broadcast
// (tail string), 8 hour (tail u32), 12 auto start (tail u8), 13 vehicle max (tail two strings).
function parseWhitelist(p) {
  if(p.length<14||p[0]!==0xd0)return null;
  const sub=p[1],worldId=p.readUInt32LE(2),len=p.readUInt32LE(6);if(10+len+4>p.length)return null;
  const name=p.subarray(10,10+len).toString('utf8'),perm=p.readUInt32LE(10+len),tail=p.subarray(14+len);
  let text,value;
  if(sub===7&&tail.length>=4){const n=tail.readUInt32LE(0);text=tail.subarray(4,4+n).toString('utf8');}
  if(sub===8&&tail.length>=4)value=tail.readUInt32LE(0);
  if(sub===12&&tail.length>=1)value=tail[0];
  return {sub,worldId,name,perm,text,value};
}

module.exports={participants,registerCommand,hostPaused,parseOrganizedRequest,parseWhitelist,ORGANIZED,readPosition,updateLocation,updateWeather,systemMessage,itemDelete,addSimpleNpc,addNpc,addVehicle,mount,dismount,
  removeObject,characterState,STATE_BITS};
