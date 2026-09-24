// The safety net for porting onto h1emu.
//
// The plan is to run h1emu's ZoneServer2016 game logic (65k lines: loot, containers, damage, gas,
// vehicles, match flow) against this 2020 client by giving it a ClientProtocol_1315 packet table.
// The risk is obvious: h1emu's schemas describe the 2016 client, and where 1315 differs a wrong
// layout makes this client terminate on purpose.
//
// So every packet added to ClientProtocol_1315 has to serialise to exactly the bytes our own
// hand-built writer produces - and those writers are the ones this client has already accepted in
// a live session. That makes the port verifiable one packet at a time instead of a leap of faith.
//
// Requires the h1emu repo to be built (`npm run build` in local-test-h1z1).
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');

const H1EMU=process.env.Z1BR_SERVER||'C:\\Users\\Scott\\Projects\\local-test-h1z1';
const PROTOCOL=path.join(H1EMU,'out','protocols','h1z1protocol.js');

const built=fs.existsSync(PROTOCOL);
const describe=built?test:test.skip;
if(!built)console.warn(`ClientProtocol_1315 port tests skipped: build ${H1EMU} first`);

// h1emu's `uint64string` fields take a 0x-prefixed hex string, not a decimal one.
const guid=value=>'0x'+BigInt(value).toString(16).toUpperCase();
const protocol=()=>new (require(PROTOCOL).H1Z1Protocol)('ClientProtocol_1315');

describe('the 1315 protocol registers only packets that have been verified against the client',()=>{
  const {PacketTypes}=protocol().H1Z1Packets;
  // Deliberately small. A packet that is absent throws at send time, which is the signal to go and
  // recover it; padding this table out with 2016 shapes is how the client gets killed.
  assert.ok(Object.keys(PacketTypes).length>0);
  // Subtype width is per family: 0x11 uses a u16 subtype, so its opcodes are three bytes, while
  // 0x9b, 0x0f, 0x72 and 0xe4 use a u8 and theirs are two.
  assert.equal(PacketTypes['ClientUpdate.StartTimer'],0x112c00);
  assert.equal(PacketTypes['ClientUpdate.CompleteLogoutProcess'],0x112d00);
  assert.equal(PacketTypes['ClientUpdate.BulkUpdated'],0x115200);
  assert.equal(PacketTypes['Items.RequestUseItem'],0x9b2c);
  assert.equal(PacketTypes['ProximateItem.EnableUpdates'],0xe404);
});

describe('the weapon opcode is this client\'s, and unrecovered opcodes stay unset',()=>{
  const p=protocol();
  assert.equal(p.weaponOpcode,0x72,'family 0x72 is cPacketIdWeaponBase in this client');
  // Zero means "not recovered". Carrying the 2016 values across would send a 2016 opcode to a
  // 2020 client, which fails hard rather than softly.
  assert.equal(p.PlayerUpdateManagedPositionOpcode,0);
  assert.equal(p.VehicleCollisionOpcode,0);
  assert.equal(p.VehicleDimissOpcode,0);
});

describe('every ported packet serialises to the bytes this client has already accepted',()=>{
  const p=protocol();
  const logout=require('./logout1315.cjs');
  const items=require('./item-use1315.cjs');
  const weapons=require('./weapons1315.cjs');

  assert.deepEqual(p.pack('ClientUpdate.StartTimer',{stringId:0,time:10000,message:''}),
    logout.startTimer({stringId:0,timeMs:10000,message:''}));

  assert.deepEqual(p.pack('ClientUpdate.CompleteLogoutProcess',{unknownBoolean1:false}),
    logout.completeLogout(0));

  assert.deepEqual(p.pack('ClientUpdate.BulkUpdated',
      {characterId:guid('5507897539445753685'),used:1630,capacity:2900}),
    weapons.bulkUpdated(5507897539445753685n,1630,2900));

  // The captured drag, answered. This is the packet that makes the HUD inventory respond at all.
  const drag=items.parseUseItem(Buffer.from('9b2c01000000000000008e000000'+
    '5587e949a1fb6f4c5587e949a1fb6f4c5587e949a1fb6f4c04000000000000720005000000010000000100000000','hex'));
  assert.deepEqual(p.pack('Items.RequestUseItem',{phase:2,result:0,itemUseOption:drag.option,
      characterId:guid(drag.guids[0]),targetCharacterId:guid(drag.guids[1]),
      sourceCharacterId:guid(drag.guids[2]),itemGuid:guid(drag.item),skipSubData:true}),
    items.acknowledge(drag));
});

describe('the weapon family is modelled as an envelope, not a flat opcode',()=>{
  // Handler 0x140f019a0 reads `72 | u32 gameTime | u8 subtype | fields`, so a weapon packet is a
  // sub-packet. Registering one as a flat opcode would put the subtype in the wrong place.
  const {weaponSubPackets}=require(path.join(H1EMU,'out','packets','ClientProtocol','ClientProtocol_1315','verified.js'));
  const reload=weaponSubPackets.find(([name])=>name==='Weapon.Reload');
  assert.ok(reload,'Weapon.Reload belongs in the nested weapon table');
  assert.equal(reload[1],0x08);
  assert.deepEqual(reload[2].fields.map(field=>field.name),
    ['weaponGuid','weaponProjectileCount','ammoCount','inventoryAmmoCount','currentReloadCount']);
  // It must NOT also appear in the flat table.
  assert.equal(protocol().H1Z1Packets.PacketTypes['Weapon.Reload'],undefined);
});
