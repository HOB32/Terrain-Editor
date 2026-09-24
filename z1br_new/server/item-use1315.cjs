// Items.RequestUseItem - why the HUD inventory does nothing.
//
// Every drag, equip, unload or drop in the inventory sends `9b 2c`, and
// ClientItemUseManager::TryExpirePendingClientItemUseData (0x1411425da) throws the interaction
// away 1000 ms later if the server has not answered (`cmp ecx,0x3e8` at 0x14114261b). The client's
// own log recorded exactly that, eight times:
//
//   ClientItemUseManager::TryExpirePendingClientItemUseData, expired, itemId=7148,
//   itemUseOption=142 / 7 / 113
//
// ItemUseOptions.txt names them: 142 DragAndDropItem, 7 UnloadWeapon, 113 DropItem.
//
// Layout, from reader 0x141134f60 (base 0x141122410 -> 0x141122350), matching the 60-byte capture:
//
//   +0   u8    family 0x9b
//   +1   u8    subtype 0x2c
//   +2   u32   direction: 1 = request, 2 = response       (+0x18)
//   +6   u32   result code, must be <= 0x3a; 0 = success  (+0x20)
//   +10  u32   item use option                            (+0x28)
//   +14  u64   guid                                       (+0x30)
//   +22  u64   guid                                       (+0x38)
//   +30  u64   guid                                       (+0x40)
//   +38  u64   item GUID                                  (+0x48)
//   +46  u8    property-collection flag; NON-ZERO skips the three collections
//
// The reply the client accepts, checked at 0x14113cadf..0x14113cb5e: direction must be 2, result
// <= 0x3a, the option and all four guids must be above their sentinel globals, and truncation is
// rejected (trailing bytes are tolerated). It then clears the pending use through 0x14113f780,
// keyed on the item GUID at +0x48. So the answer is the request echoed back with direction 2 and
// the collection flag set, which is 47 bytes.
//
// Honest limit: acknowledging is only half of a move. The 14 trailing bytes of the request - which
// must carry the destination slot for a drag - are not decoded, so the server cannot yet move the
// item, only tell the client the interaction was accepted. That stops the expiry and the dead
// inventory, but an item dragged to a new slot has nothing authoritative behind it until the
// destination is recovered. Every request is logged in full so that decode can be done from
// captures rather than guesswork.
const REQUEST=1,RESPONSE=2,MAX_RESULT=0x3a;
const REQUEST_LENGTH=47; // the shortest well-formed request: through the flag byte
// ItemUseOptions.txt, for logs that read like the client's own error lines.
const OPTIONS=Object.freeze({7:'UnloadWeapon',60:'EquipItem',113:'DropItem',133:'EquipItem',
  134:'DragAndDropItem',135:'EquipItem',136:'DragAndDropItem',137:'EquipItem',138:'DragAndDropItem',
  139:'EquipItem',140:'DragAndDropItem',141:'EquipItem',142:'DragAndDropItem',143:'EquipItem',
  144:'DragAndDropItem',145:'EquipItem',146:'DragAndDropItem',147:'EquipItem',148:'DragAndDropItem',
  149:'EquipItem',150:'DragAndDropItem',151:'DragAndDropItem',152:'EquipItem',154:'DragAndDropItem',
  155:'EquipItem',161:'DragAndDropItem',162:'DragAndDropItem',167:'EquipItem',168:'DragAndDropItem'});

function parseUseItem(payload) {
  if(!Buffer.isBuffer(payload)||payload.length<REQUEST_LENGTH||payload.length>1024)return;
  if(payload[0]!==0x9b||payload[1]!==0x2c)return;
  const direction=payload.readUInt32LE(2);
  if(direction!==REQUEST)return;
  const result=payload.readUInt32LE(6);
  if(result>MAX_RESULT)return;
  return {direction,result,option:payload.readUInt32LE(10),
    guids:[payload.readBigUInt64LE(14),payload.readBigUInt64LE(22),payload.readBigUInt64LE(30)],
    item:payload.readBigUInt64LE(38),flag:payload[46],
    trailing:payload.subarray(REQUEST_LENGTH).toString('hex')};
}
// `result` 0 is the success path; a non-zero code makes the client run its error path
// (0x14287c990 -> 0x14113ced0) before clearing the pending use, which is how a refusal is
// expressed rather than by staying silent.
function acknowledge(request,result=0) {
  if(!request||result>MAX_RESULT||result<0)throw new Error('Invalid item-use acknowledgement');
  const out=Buffer.alloc(REQUEST_LENGTH);
  out[0]=0x9b;out[1]=0x2c;
  out.writeUInt32LE(RESPONSE,2);out.writeUInt32LE(result,6);out.writeUInt32LE(request.option,10);
  request.guids.forEach((guid,index)=>out.writeBigUInt64LE(guid,14+index*8));
  out.writeBigUInt64LE(request.item,38);
  out[46]=1; // skip the property collections; the client reads none of them on this path
  return out;
}

const ATTACHED=Symbol.for('z1br.local.itemUse');
function attach(soe,protocol,log,authenticated,{defaultMode}={}) {
  if(soe[ATTACHED])soe.removeListener('appdata',soe[ATTACHED]);
  // A held mouse button can fire these faster than the 1s expiry; the ceiling is well above any
  // real interaction rate but stops a stuck input becoming a reply storm.
  const budget=require('./packet-gate1315.cjs').limiter({perSecond:20,burst:20});
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client))return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket')return;
    const payload=Buffer.from(packet.tunnel_data);
    if(payload[0]!==0x9b||payload[1]!==0x2c)return;
    const request=parseUseItem(payload);
    if(!request){log(JSON.stringify({event:'item-use-malformed',data:payload.subarray(0,64).toString('hex')}));return;}
    if(!budget(client)){log(JSON.stringify({event:'item-use-throttled',option:request.option}));return;}
    soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(acknowledge(request),0));
    // The full request is kept so the undecoded tail - which carries the drag destination - can be
    // worked out from real captures.
    log(JSON.stringify({event:'item-use',option:request.option,
      name:OPTIONS[request.option]||'unknown',item:request.item.toString(16),
      trailing:request.trailing}));
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
  return ()=>soe.removeListener('appdata',handler);
}
module.exports={REQUEST,RESPONSE,MAX_RESULT,REQUEST_LENGTH,OPTIONS,parseUseItem,acknowledge,attach};
