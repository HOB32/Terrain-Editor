const test=require('node:test'),assert=require('node:assert/strict');
const {Writer}=require('./login16.cjs');
const admin=require('./admin1315.cjs'),weapons=require('./weapons1315.cjs');

test('chat reply matches the layout accepted by native reader 0x1416fc9d0',()=>{
  assert.equal(admin.chatText('Hello admin',[255,255,255,255]).toString('hex'),
    '0605000b00000048656c6c6f2061646d696e00000000ffffffff000000000000');
});
test('commands parse from ExecuteCommand hashes and from slash chat text',()=>{
  const execute=new Writer(0x09);execute.parts.push(Buffer.from([0x40,0]));
  execute.uint32(admin.flhash('SPEED')).string('8');
  assert.deepEqual(admin.parseInput(execute.finish()),{name:'speed',hash:admin.flhash('SPEED'),args:['8']});
  const chat=new Writer(0x06);chat.parts.push(Buffer.from([1,0]));
  chat.uint32(0).uint64(1).string('/give ak47').uint32(0);
  assert.deepEqual(admin.parseInput(chat.finish()),{name:'give',args:['ak47']});
  assert.equal(admin.parseInput(Buffer.from([0x06,1,0,0,0,0,0])),undefined);
});
test('spawn loadout arms three slots, stores the Magnum and all four calibres',()=>{
  const packets=weapons.packets({id:'5507897539445753685',gender:2,profileId:270});
  assert.equal(packets[0][0],'WeaponDefinitions');
  const {weapons:carried,ammo,held}=weapons.plan('5507897539445753685');
  assert.deepEqual(carried.map(entry=>[entry.weapon,entry.slot]),[['ar15',1],['ak47',3],['shotgun',4],['magnum',0]]);
  assert.deepEqual(ammo.map(entry=>entry.item).sort((a,b)=>a-b),[1429,1511,1719,2325]);
  assert.equal(held.weapon,'ar15');
  // Byte-identical to the example consumed exactly (131/131) by reader 0x140e1b1c0.
  assert.equal(weapons.itemAdd(0x1122334455667788n,{item:10,guid:0x7200000000000001n,count:1,slot:1},weapons.WEAPONS.ar15).length,131);
  // Every loadout-slotted item is published, not just the guns: slots 40/41 are the HUD's
  // quick-use bar and 25/43 are the containers the bulk bar is measured against.
  const {gear,containers,used,capacity}=weapons.plan('5507897539445753685');
  assert.deepEqual(gear.map(entry=>entry.slot),[40,41]);
  assert.deepEqual(containers.map(entry=>entry.slot),[43,25]);
  const loadout=packets.at(-1)[1],records=3+gear.length+containers.length;
  assert.equal(loadout.length,2+8+4+4+records*28+4);
  assert.equal(loadout.readUInt32LE(loadout.length-4),1);
  assert.equal(loadout.readUInt32LE(14),records);
  // Capacity is the containers' MAX_BULK, and used is what is actually loose in the inventory.
  assert.equal(capacity,2900);assert.equal(used,1630);
  const bulk=packets.find(([name])=>name==='BulkUpdated')[1];
  assert.equal(bulk.readUInt32LE(11),1630);assert.equal(bulk.readUInt32LE(15),2900);
});

test('weapons not in hand hang on the body in the equipment slots their class allows',()=>{
  const {weapons:carried,held}=weapons.plan('5507897539445753685');
  const stowed=weapons.stowed(carried,held);
  // Long weapons take 76/77/80, short weapons 78/79/81 (EquipSlotItemClasses). The held weapon
  // is in slot 7 instead, and the Magnum is loose in the inventory so it hangs nowhere.
  assert.deepEqual(stowed.map(entry=>entry.slot),[76,77]);
  for(const entry of stowed)assert.match(entry.model,/^Weapons_.*\.adr$/);
  assert.equal(stowed.some(entry=>entry.guid===held.guid),false);
});

test('gameplay outfit dresses every slot once and always covers the head',()=>{
  const outfit=require('./outfit1315.cjs');
  const catalog={definitions:new Map([[500,{MODEL_NAME:'Survivor<gender>_Chest_Vest.adr',PASSIVE_EQUIP_SLOT_ID:'3',TEXTURE_ALIAS:''}],
      [501,{MODEL_NAME:'Survivor<gender>_Chest_Hoodie.adr',PASSIVE_EQUIP_SLOT_ID:'3',TEXTURE_ALIAS:'Camo'}],
      [502,{MODEL_NAME:'Weapons_AK47_3P.adr',PASSIVE_EQUIP_SLOT_ID:'76',TEXTURE_ALIAS:''}]]),
    skinItems:new Map([[10,{output:500}],[11,{output:501}],[12,{output:502}]])};
  const worn=outfit.resolve({id:'1',gender:2},{catalog,selections:[[1,10],[2,11],[3,12]],
    helmet:{slot:1,item:1679,model:'Survivor<gender>_Head_Helmet.adr',alias:'Default'}});
  // Later selections win a contested slot, stowed weapon slots stay with the loadout.
  assert.deepEqual(worn.map(item=>item.slot),[1,3]);
  assert.equal(worn[1].model,'SurvivorFemale_Chest_Hoodie.adr');
  assert.equal(worn[1].alias,'Camo');
  assert.equal(worn[0].model,'SurvivorFemale_Head_Helmet.adr');
  assert.equal(outfit.wearable(catalog,12),undefined);
});

test('weapon hotkey request switches the hand slot and the clock packet is 14 bytes',()=>{
  // Captured from the client: Loadout.SelectSlot for slot 3 (AK-47).
  assert.equal(weapons.parseSelectSlot(Buffer.from('7606000000000300000072b50000','hex')),3);
  assert.equal(weapons.parseSelectSlot(Buffer.from('760400','hex')),undefined);
  const character={id:'5507897539445753685',gender:2,profileId:270};
  const switched=weapons.selectSlot(character,3);
  assert.deepEqual(switched.map(([name])=>name),['Equipment','SetLoadoutSlots']);
  const loadout=switched[1][1];assert.equal(loadout.readUInt32LE(loadout.length-4),3);
  assert.equal(weapons.selectSlot(character,9),undefined);
  // Reader 0x141468a00 consumed exactly 14 bytes: 1b | u64 seconds | f32 | u8.
  const clock=require('./world1315.cjs').gameTimeSync;const noon=clock(1789660000000,1789660000000,46800,false);assert.equal(Number(noon.readBigUInt64LE(1))%86400,46800);assert.equal(require('./world1315.cjs').timeOfDaySeconds('09:30'),34200);
  // Static by default: the same 1 pm an hour later, cycle speed 0 (h1emu's frozen time).
  assert.equal(noon.readFloatLE(9),0);assert.deepEqual(clock(1789663600000,1789660000000,46800,false),noon);
  // Z1BR_TIME_FLOW=1: starts there and advances in real time at cycle speed 1.
  const flowing=clock(1789660000000,1789660000000,46800,true);assert.equal(flowing.readFloatLE(9),1);assert.equal(clock(1789660001000,1789660000000,46800,true).readBigUInt64LE(1)-flowing.readBigUInt64LE(1),1n);
});
