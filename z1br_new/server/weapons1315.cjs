// PracticeZone spawn loadout. Layouts recovered from BR1315 (see PROTOCOL-NOTES,
// "Weapons and loadout"):
//   ReferenceData WeaponDefinitions   reader 0x140e050c0 (server-only data; a truncated
//                                     body makes the client crash on purpose, 0x140f00664)
//   ClientUpdate.ItemAdd 11 0200      outer 0x140e1b1c0, header 0x140e1fa20, weapon 0x14197b420
//   ClientUpdate.BulkUpdated 11 5200  0x140e4c020
//   Loadout.SetLoadoutSlots 76 04     0x14115b010 / record 0x140e209a0
// BR1315 has no containers: an item is "in a loadout slot" when header field +0x1c holds the
// slot id, and a plain inventory item when it is 0.
const fs=require('node:fs'),path=require('node:path');
const {Writer}=require('./login16.cjs');
const {referencePacket}=require('./profile-reference1315.cjs');
const {legacyModel}=require('./legacy-weapons1315.cjs');

// Loadout 3 is the survivor loadout. Its slots, from the installed LoadoutSlots.txt and
// LoadoutSlotItemClasses.txt, are the ones this file uses:
//    1  Primary Weapon    classes 25036/25037/4096/4098/25047/25078/383
//    3  Secondary Weapon  same
//    4  Tertiary Weapon   same, EQUIP_SLOT_ID 7
//    7  fists/melee       classes 25006/25044, auto-equip, invisible
//   25  Belt              class 25013, EQUIP_SLOT_ID 11
//   40  Medical 1         class 25054 only
//   41  Medical 2         class 25054 only
//   43  base inventory    class 25068 only, auto-equip, invisible, not draggable
const LOADOUT_ID=3;
const WEAPONS=Object.freeze({
  // `name` is this file's label for logs and admin replies; the HUD takes the real name from the
  // client's own NAME_ID. Item 1374 is "Riot Shotgun" in ClientItemDefinitions - the pump-action
  // variant of the same weapon definition is item 1734 - so the label says so rather than
  // claiming a model the item does not carry.
  ar15:   {name:'AR-15',item:10,  clip:30,fireGroup:6, modes:2,ammo:1429,bulk:1500,stow:'long', model:legacyModel('Weapons_AR15_3P.adr',6)},
  ak47:   {name:'AK-47',item:2229,clip:30,fireGroup:51,modes:2,ammo:2325,bulk:1500,stow:'long', model:legacyModel('Weapons_AK47_3P.adr',1405)},
  shotgun:{name:'12GA Shotgun',item:1374,clip:6,fireGroup:16,modes:2,ammo:1511,bulk:1500,stow:'long', model:legacyModel('Weapons_RiotShotgun_3P.adr',1374)},
  magnum: {name:'.44 Magnum',item:1718,clip:6,fireGroup:27,modes:2,ammo:1719,bulk:250, stow:'short',model:legacyModel('Weapons_Magnum_3P.adr',1388)}
});
const AMMO_NAMES=Object.freeze({1429:'.223 Round',2325:'7.62x39 Round',1511:'12 Gauge Buckshot Shell',1719:'.44 Magnum Round'});
// BULK per unit, from ClientItemDefinitions. Hardcoded so this module still works with no client
// installed (unit tests, the load harness); weapons1315.test.cjs checks each value against the
// installed table so they cannot drift silently.
const AMMO_BULK=Object.freeze({1429:2,2325:2,1511:5,1719:2});
// Consumables share weapon definition 1403 (clip 1, fire group 55, two modes) - bandages, water
// and food all use it. Both go in the medical slots, which accept item class 25054 only.
const CONSUMABLE=Object.freeze({clip:1,fireGroup:55,modes:2});
const GEAR=Object.freeze([
  {name:'Bandage',item:2202,slot:40,bulk:5,...CONSUMABLE},
  {name:'Purified Water',item:2358,slot:41,bulk:25,...CONSUMABLE}
]);
// Capacity is not a number the server picks. It is the sum of ContainerDefinitions.MAX_BULK over
// the EquippableContainer items the player has equipped, so the containers have to be issued or
// the HUD's bulk bar is fiction. 3156 "Inventory" (container 117) is the auto-equipped base every
// character has; 5014 "Large Waist Pack" (container 142) goes in the Belt slot, which no wardrobe
// item uses, so it adds storage without disturbing the worn backpack model.
const CONTAINERS=Object.freeze([
  {name:'Inventory',item:3156,slot:43,capacity:100},
  {name:'Large Waist Pack',item:5014,slot:25,capacity:2800}
]);
// Spawn plan: rifles and shotgun in the three gun slots (AR-15 in hand), the Magnum and all
// reserve ammunition loose in the inventory, medical in the two quick-use slots.
const DEFAULT_LOADOUT=Object.freeze({
  slots:[{slot:1,weapon:'ar15'},{slot:3,weapon:'ak47'},{slot:4,weapon:'shotgun'}],
  inventory:['magnum'],
  ammo:{1429:240,2325:240,1511:60,1719:60},
  gear:GEAR,containers:CONTAINERS,current:1
});
// Long weapons stow to equipment slots 76/77/80 and short weapons to 78/79/81
// (EquipSlotItemClasses: 76/77/80 take 25036, 78/79/81 take 4096). The weapon in hand occupies
// slot 7 instead, so only the others are holstered.
const STOW_SLOTS=Object.freeze({long:[76,77,80],short:[78,79,81]});
const WEAPON_GUID=0x7200000000000000n,AMMO_GUID=0x7300000000000000n;
const GEAR_GUID=0x7600000000000000n,CONTAINER_GUID=0x7700000000000000n;
const body=w=>Buffer.concat(w.parts.slice(1));
function f32(w,value){const b=Buffer.alloc(4);b.writeFloatLE(value);w.parts.push(b);return w;}
function itemHeader(w,{item,guid,count,slot,owner}) {
  return w.uint32(item).uint32(0).uint64(guid).uint32(count).uint8(0)
    .uint32(slot).uint32(0).uint32(0).uint32(0).byte(true).uint64(owner).uint32(0);
}
function weaponData(w,{clip,fireGroup,modes}) {
  w.byte(false).uint32(1).uint32(clip).uint8(1).uint32(fireGroup).uint8(modes);
  for(let i=0;i<modes;i++)w.uint8(0).uint32(0);
  w.uint8(0).uint8(1).uint32(0).uint8(0).uint8(0xff).uint8(0xff);f32(w,0);
  return w.uint8(0).uint32(0).uint8(0).uint32(0xffffffff).uint32(0).uint32(0);
}
function itemAdd(characterId,item,weapon) {
  const inner=new Writer(0);itemHeader(inner,{...item,owner:characterId});
  if(weapon)weaponData(inner,weapon);else inner.byte(false);
  inner.uint32(0).uint32(0).byte(false);
  const w=new Writer(0x11);w.parts.push(Buffer.from([2,0]));
  return w.uint64(characterId).byte(true).blob(body(inner)).finish();
}
function bulkUpdated(characterId,used,capacity) {
  const w=new Writer(0x11);w.parts.push(Buffer.from([0x52,0]));
  return w.uint64(characterId).uint32(used).uint32(capacity).finish();
}
function loadoutSlots(characterId,records,current) {
  const w=new Writer(0x76).uint8(4).uint64(characterId).uint32(LOADOUT_ID).uint32(records.length);
  for(const {slot,item,guid} of records)
    w.uint32(slot).uint32(LOADOUT_ID).uint32(slot).uint32(item).uint64(guid).uint32(slot);
  return w.uint32(current).finish();
}
let builtDefinitions;
function weaponDefinitions() {
  if(builtDefinitions)return builtDefinitions;
  // Built by work/loadout-research/build_weapon_defs.py from the recovered BR1315 layouts
  // with h1emu 2016 balance values; every collection was checked against its native reader.
  return builtDefinitions=referencePacket('WeaponDefinitions',fs.readFileSync(path.join(__dirname,'weapon-definitions1315.bin')));
}
function installedModel(item) {
  try{
    const model=require('./preview-inventory1315.cjs').loadCatalog().definitions.get(item)?.MODEL_NAME;
    return /^[A-Za-z0-9_]+\.adr$/.test(model||'')?model:undefined;
  }catch{return undefined;} // no installed client: unit tests and the load harness
}
// `skins` maps a base weapon item id to the skinned item definition chosen in the menu, so
// the weapon looks the same in the customisation screen and in the zone.
function plan(characterId,loadout=DEFAULT_LOADOUT,skins=new Map()) {
  const id=BigInt(characterId);let serial=0n;
  const dressed=key=>{
    const definition=WEAPONS[key],skin=definition&&skins.get(definition.item);
    if(!definition)return;
    if(skin)return {...definition,item:skin.item,model:skin.model,base:definition.item};
    // Unskinned: the installed row's actor, which is what the customisation screen shows.
    return {...definition,model:installedModel(definition.item)??definition.model};
  };
  const carried=[...loadout.slots.map(entry=>({...entry,definition:dressed(entry.weapon)})),
    ...loadout.inventory.map(weapon=>({slot:0,weapon,definition:dressed(weapon)}))];
  if(carried.some(entry=>!entry.definition))throw new Error('Unknown loadout weapon');
  const weapons=carried.map(entry=>({...entry,guid:WEAPON_GUID+(++serial)}));
  const ammo=Object.entries(loadout.ammo).map(([item,count])=>({item:Number(item),count,
    bulk:AMMO_BULK[item]??0,guid:AMMO_GUID+BigInt(item)}));
  const gear=(loadout.gear||[]).map(entry=>({...entry,guid:GEAR_GUID+BigInt(entry.item)}));
  const containers=(loadout.containers||[]).map(entry=>({...entry,guid:CONTAINER_GUID+BigInt(entry.item)}));
  const held=weapons.find(entry=>entry.slot===loadout.current);
  // Only loose items consume bulk: every weapon here has CONSUMES_BULK_IN_LOADOUT=0, and an item
  // sitting in a loadout slot is not in the inventory.
  const used=[...weapons.filter(entry=>!entry.slot),...ammo]
    .reduce((total,entry)=>total+(entry.bulk??entry.definition?.bulk??0)*(entry.count??1),0);
  const capacity=containers.reduce((total,entry)=>total+entry.capacity,0)||loadout.bulkCapacity||0;
  // Storage that cannot hold the spawn is a bug in the plan, not something to paper over at runtime.
  if(used>capacity)throw new Error(`Spawn loadout needs ${used} bulk but the containers hold ${capacity}`);
  return {id,weapons,ammo,gear,containers,held,current:loadout.current,used,capacity};
}
// Which equipment slot each weapon that is not in hand hangs on.
function stowed(weapons,held) {
  const pools={long:[...STOW_SLOTS.long],short:[...STOW_SLOTS.short]};
  const out=[];
  for(const entry of weapons) {
    // Only a weapon in a gun slot hangs on the body; one sitting loose in the inventory does not.
    if(entry===held||!entry.slot)continue;
    const slot=pools[entry.definition.stow]?.shift();
    if(slot!==undefined)out.push({slot,model:entry.definition.model,item:entry.definition.item,guid:entry.guid});
  }
  return out;
}
function chosenSkins(character,log) {
  try{return require('./outfit1315.cjs').weaponSkins(character);}
  catch(error){log?.(JSON.stringify({event:'combat-weapon-skins-failed',message:error.message}));return new Map();}
}
function packets(character,loadout=DEFAULT_LOADOUT,log) {
  const {id,weapons,ammo,gear,containers,held,current,used,capacity}=plan(character.id,loadout,chosenSkins(character,log));
  const out=[['WeaponDefinitions',weaponDefinitions()]];
  // Containers first: they are what the bulk figures below refer to.
  for(const {name,item,guid,slot} of containers)
    out.push([`ItemAdd ${name}`,itemAdd(id,{item,guid,count:1,slot})]);
  for(const {definition,guid,slot} of weapons)
    out.push([`ItemAdd ${definition.name}`,itemAdd(id,{item:definition.item,guid,count:1,slot},definition)]);
  for(const entry of gear)
    out.push([`ItemAdd ${entry.name}`,itemAdd(id,{item:entry.item,guid:entry.guid,count:1,slot:entry.slot},entry)]);
  for(const {item,count,guid} of ammo)
    out.push([`ItemAdd ${AMMO_NAMES[item]||item} x${count}`,itemAdd(id,{item,guid,count,slot:0})]);
  out.push(['BulkUpdated',bulkUpdated(id,used,capacity)]);
  out.push(...handPackets(character,{id,weapons,gear,containers,held,current},log));
  return out;
}
// Equipment + loadout for one weapon in hand. Only that weapon occupies equipment slot 7
// (PrimaryWeaponSlotName = RHand). The rest of the body is dressed from the saved wardrobe; a
// gameplay zone has no skin editor to apply the collection, so worn models are named outright.
function handPackets(character,{id,weapons,gear=[],containers=[],held,current},log) {
  let worn;
  try{worn=require('./outfit1315.cjs').resolve(character);}
  catch(error){worn=undefined;log?.(JSON.stringify({event:'combat-outfit-failed',message:error.message}));}
  // The weapons not in hand hang on the body. Without this only the held weapon exists visually
  // and the other two are carried by an empty-handed character.
  const equipment=require('./equipment1315.cjs').equipment(character,held&&
    {slot:7,model:held.definition.model,item:held.definition.item,guid:held.guid},
    [...(worn||[]),...stowed(weapons,held)]);
  // Every loadout-slotted item is published, not just the guns: the medical and container slots
  // are what make the HUD's quick-use bar and bulk bar real.
  const records=[...weapons,...gear,...containers].filter(entry=>entry.slot)
    .map(entry=>({slot:entry.slot,item:entry.definition?.item??entry.item,guid:entry.guid}))
    .sort((a,b)=>a.slot-b.slot);
  return [['Equipment',equipment],['SetLoadoutSlots',loadoutSlots(id,records,current)]];
}
// Loadout.SelectSlot from the client: `76 06 | u32 | u32 slot | u32 game time` (weapon hotkeys
// and mouse wheel; same shape as the 2016 packet). The answer re-binds the hand slot and
// republishes the loadout with the new current slot. Returns undefined for an empty slot.
function parseSelectSlot(payload) {
  if(payload.length!==14||payload[0]!==0x76||payload[1]!==6)return;
  return payload.readUInt32LE(6);
}
function selectSlot(character,slot,loadout=DEFAULT_LOADOUT,log) {
  const {id,weapons,gear,containers}=plan(character.id,loadout,chosenSkins(character,log));
  const held=weapons.find(entry=>entry.slot===slot);
  if(!held)return;
  // Republish the whole loadout, not just the guns: dropping the medical and container slots on
  // a weapon switch would empty the quick-use bar every time the player scrolled.
  return handPackets(character,{id,weapons,gear,containers,held,current:slot},log);
}
module.exports={handPackets,parseSelectSlot,selectSlot,stowed,WEAPONS,AMMO_BULK,GEAR,CONTAINERS,STOW_SLOTS,DEFAULT_LOADOUT,LOADOUT_ID,itemAdd,bulkUpdated,loadoutSlots,weaponDefinitions,plan,packets};
