// Health and stamina. Family 0x7d, cPacketIdResourceEventBase.
//
// The server had never sent this family at all, which is why there was no sprint: stats1315.cjs
// already recorded that the stamina speed modifiers stay at 1.0 until a stamina resource arrives,
// and the HUD bars come from the same place.
//
// Family handler 0x1410f9550 (world dispatcher case 0x140ef0d1d). All four subtypes are accepted
// inbound; anything else returns 0 (the sub ecx,1 / je chain at 0x1410f95ff..0x1410f9611):
//
//     0x01 SetCharacterResources      0x1410f9a70
//     0x02 SetCharacterResource       0x1410f9810
//     0x03 UpdateCharacterResource    0x1410f9de0
//     0x04 RemoveCharacterResource    0x1410f96b0
//
// Common header, 18 bytes, parsed at 0x1410f9574..0x1410f95f9 and again in each sub-handler:
//
//     u8  0x7d
//     u32 gameTime
//     u8  subtype                 (a byte for this family, not a u16)
//     u64 characterId             compared against the local player at [0x14476df38 + 0xd8]
//     u32 unknown                 clamped to 0..300 into resourceManager+0x50; consumer not
//                                 identified, and it does not exist in the 2016 schema. Zero.
//
// The 1080 `variabletype8` sub-event has become the subtype byte, and 1315 added that extra u32.
//
// characterResourceData, reader 0x140e159f0 - a 0x100-byte object, 91 bytes on the wire with an
// empty modifier map:
//
//     u32 resourceId       key for FindClientResourceDefinition 0x1410f87e0 - the *ID column of
//                          Resources.txt, so this is what selects max value, regen and markers
//     u32 resourceType     key of the character's per-resource map - the RESOURCE_TYPE column
//     u32 count + count x {u32 key, f32, f32, u32}   modifier map, bucketed by key & 0xf
//     u32 value            current
//     u32 previousValue    the client writes old -> here itself on every change
//     f32, u32, f32, u32, u32 x3                     six of these are validated >= 0
//     u64 x5
//     u8 x3                                          1315 has three; the 2016 schema guesses two
//
// MAX VALUE IS NOT ON THE WIRE. GetMax (0x1410235b0) looks for modifier key 0x2c7cd6e6 and, when
// it is absent, takes MAX_VALUE straight from the client's own Resources.txt row. So stamina only
// needs its value; the client already knows the maximum is 600. Putting a maximum in one of the
// spare dwords does nothing.
//
// Everything past `previousValue` is left zero: the widths are verified but the meanings are not,
// and h1emu's 2016 server leaves the equivalents zero with health and stamina working.
const HEADER=18;
const RESOURCE_DATA=91;

// From the installed Resources.txt. ResourceTypeHealth is type 1 (id 1, max 10000);
// ResourceTypeStamina is type 6 (id 6, max 600).
const HEALTH=Object.freeze({id:1,type:1,value:10000});
const STAMINA=Object.freeze({id:6,type:6,value:600});
const SPAWN=Object.freeze([HEALTH,STAMINA]);

function writeResourceData(out,at,{id,type,value,previous=value}) {
  out.writeUInt32LE(id,at);
  out.writeUInt32LE(type,at+4);
  out.writeUInt32LE(0,at+8); // empty modifier map
  out.writeUInt32LE(value,at+12);
  out.writeUInt32LE(previous,at+16);
  // The remaining 36 + 40 + 3 bytes stay zero; Buffer.alloc already did that.
  return at+RESOURCE_DATA;
}
function header(out,subtype,characterId,gameTime) {
  out[0]=0x7d;
  out.writeUInt32LE(gameTime>>>0,1);
  out[5]=subtype;
  out.writeBigUInt64LE(BigInt(characterId),6);
  out.writeUInt32LE(0,14);
  return HEADER;
}

// 0x02 SetCharacterResource - one resource.
function setResource(characterId,resource,gameTime=0) {
  const out=Buffer.alloc(HEADER+RESOURCE_DATA);
  writeResourceData(out,header(out,0x02,characterId,gameTime),resource);
  return out;
}
// 0x01 SetCharacterResources - the whole set, for spawn. The array element is a u32 resourceType
// followed by the nested data (0x140e3d110 / 0x140e3d1c0), and a trailing u32 is read at
// 0x1410f9b9d and then immediately overwritten, so its value is dead but its four bytes are not.
function setResources(characterId,resources=SPAWN,gameTime=0) {
  const out=Buffer.alloc(HEADER+4+resources.length*(4+RESOURCE_DATA)+4);
  let at=header(out,0x01,characterId,gameTime);
  out.writeUInt32LE(resources.length,at);at+=4;
  for(const resource of resources) {
    out.writeUInt32LE(resource.type,at);at+=4;
    at=writeResourceData(out,at,resource);
  }
  out.writeUInt32LE(0,at);
  return out;
}
// 0x04 RemoveCharacterResource. 1315 takes both ids where 2016 took only the first.
function removeResource(characterId,{id,type},gameTime=0) {
  const out=Buffer.alloc(HEADER+8);
  const at=header(out,0x04,characterId,gameTime);
  out.writeUInt32LE(id,at);out.writeUInt32LE(type,at+4);
  return out;
}

// The packets a character needs on spawning into a gameplay zone.
function spawn(character,gameTime=0) {
  return [['SetCharacterResources',setResources(character.id,SPAWN,gameTime)]];
}

module.exports={HEADER,RESOURCE_DATA,HEALTH,STAMINA,SPAWN,
  setResource,setResources,removeResource,spawn};
