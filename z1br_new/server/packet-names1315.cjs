// Names for every packet this client knows about, from packet-registry1315.json.
//
// The registry was extracted from the client's own packet registration table but its ids were
// opaque until now. Each entry carries a `registryId` such as 0x0f009b00, and that dword packs the
// two bytes that appear on the wire:
//
//     bits 24-31  subtype byte
//     bits  8-15  family byte
//
// so 0x0f009b00 is family 0x9b subtype 0x0f - Items::cItemPacketIdExpireItemRentalTimer. Checked
// against the families already recovered by hand: 0x9b is cPacketIdItemsBase, 0x84
// cPacketIdEquipmentBase, 0x76 cPacketIdLoadoutsBase, 0x11 cPacketIdClientUpdateBase, 0x06
// cPacketIdChatBase, 0x0f cPacketIdCharacterBase - all of which match what PROTOCOL-NOTES already
// documented from disassembly, which is what makes the layout trustworthy.
//
// Names are not layouts. Knowing a packet is WeaponPacket::cIdFire says nothing about its field
// widths; it only says what to go and look for. Everything here is for logging and diagnosis.
const fs=require('node:fs');
const path=require('node:path');

let table;
function load(file=path.join(__dirname,'packet-registry1315.json')) {
  if(table)return table;
  const raw=JSON.parse(fs.readFileSync(file,'utf8'));
  if(!Array.isArray(raw.packets))throw new Error('Invalid packet registry');
  const families=new Map(),entries=new Map();
  for(const packet of raw.packets) {
    const id=Number.parseInt(packet.registryId,16);
    if(!Number.isInteger(id))continue;
    const family=(id>>>8)&0xff,subtype=(id>>>24)&0xff;
    // The base name is a property of the family; every entry in a family repeats it.
    if(packet.name&&!families.has(family))families.set(family,packet.name);
    const key=family*256+subtype;
    if(packet.subtype&&!entries.has(key))
      entries.set(key,{family,subtype,name:packet.subtype,address:packet.registrationAddress});
  }
  table={clientVersion:raw.clientVersion,families,entries,count:raw.packets.length};
  return table;
}

function familyName(family){return load().families.get(family);}

// Subtype width is not uniform: most families use one byte, a few (ClientUpdate 0x11, the
// static-view family 0xd6) use a u16 little-endian. The registry only records the low byte, and a
// u16 subtype's high byte is zero for every subtype seen so far, so reading the byte after the
// family is correct either way for naming purposes.
function describe(payload) {
  if(!payload||!payload.length)return;
  const family=payload[0],subtype=payload.length>1?payload[1]:0;
  const entry=load().entries.get(family*256+subtype);
  return {family,subtype,base:familyName(family),name:entry?.name,address:entry?.address,
    label:`${familyName(family)||`family ${hex(family)}`}/${entry?.name||`subtype ${hex(subtype)}`}`};
}
function hex(value){return `0x${value.toString(16).padStart(2,'0')}`;}

// Every subtype a family registers, for working out what a family is for.
function subtypes(family) {
  return [...load().entries.values()].filter(entry=>entry.family===family)
    .sort((a,b)=>a.subtype-b.subtype);
}

module.exports={load,familyName,describe,subtypes,hex,reset:()=>{table=undefined;}};
if(require.main===module) {
  const argument=process.argv[2];
  if(!argument) {
    const {families,count,clientVersion}=load();
    console.log(`client ${clientVersion}: ${count} registered packets in ${families.size} families`);
    for(const family of [...families.keys()].sort((a,b)=>a-b))
      console.log(`  ${hex(family)}  ${families.get(family)}  (${subtypes(family).length} subtypes)`);
  } else if(/^[0-9a-f]+$/i.test(argument)&&argument.length>2) {
    console.log(JSON.stringify(describe(Buffer.from(argument,'hex')),null,2));
  } else {
    const family=Number.parseInt(argument,16);
    console.log(`${hex(family)} ${familyName(family)||'(unregistered)'}`);
    for(const entry of subtypes(family))
      console.log(`  ${hex(entry.subtype)} (${String(entry.subtype).padStart(3)})  ${entry.name}`);
  }
}
