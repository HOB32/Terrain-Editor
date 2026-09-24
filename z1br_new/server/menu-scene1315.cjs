const {Reader,Writer}=require('./login16.cjs');
// Open LoginZone courtyard, clear of the crates around (-26,506,284).
const PREVIEW_POSITION=Object.freeze([-10,506.5,271]);
function floats(w,values) {for(const value of values){const b=Buffer.alloc(4);b.writeFloatLE(value);w.parts.push(b);}return w;}
function parseViewRequest(data) {
  if(!Buffer.isBuffer(data)||data.length>160)throw new Error('Invalid static-view request');
  const r=new Reader(data);
  if(r.take(3).toString('hex')!=='d60100')throw new Error('Unexpected static-view opcode');
  const name=r.string();r.end();
  if(!/^[A-Za-z][A-Za-z0-9_]{0,99}$/.test(name))throw new Error('Invalid static-view name');
  return name;
}
function cameraFor(name) {
  const lower=name.toLowerCase();
  if(lower==='player1')return {distance:4.2,rise:1.6,targetHeight:1,yawOffset:0.18};
  // Camera controls are relative to the player anchor. More specific views
  // retain the same scene while focusing on the requested customization slot.
  if(/head|face|eyes/.test(lower))return {distance:1.5,rise:1.65,targetHeight:1.5};
  if(/chest|torso/.test(lower))return {distance:2.1,rise:1.4,targetHeight:1.25};
  if(/feet/.test(lower))return {distance:2.5,rise:0.45,targetHeight:0.25};
  if(/legs/.test(lower))return {distance:3,rise:1,targetHeight:0.7};
  return {distance:3.1,rise:1.45,targetHeight:1};
}
function staticViewReply(name) {
  const camera=cameraFor(name),w=new Writer(0xd6).uint8(2).uint8(0).uint32(0).uint32(1);
  // Location reader 0x141843400: ID, XYZ/heading, camera ID, animation ID,
  // hide player, squad index, terrain object tag/socket and group.
  w.uint32(1);floats(w,[...PREVIEW_POSITION,0]);
  w.uint32(1).uint32(0).byte(false).uint32(0).uint64(0).string('').uint32(0);
  // Camera reader 0x1418431a0: ID + six floats. The last two angles are
  // OFFSETS from look-at-player, not absolute angles (0x1412b1b78/0x1412b1b95).
  // Adding PI here turns the camera away from an otherwise visible actor.
  const pitchOffset=Math.atan2(camera.targetHeight-camera.rise,camera.distance)+Math.atan2(camera.rise,camera.distance);
  w.uint32(1);floats(w,[0,Math.atan2(camera.rise,camera.distance),Math.hypot(camera.rise,camera.distance),camera.yawOffset??-0.35,pitchOffset,55]);
  return w.finish();
}
function visibleCharacter(character) {
  // BR1315 reader 0x141030e40: byte subtype, ID, 64-bit state, game time.
  // State bit zero enables visibility; SendSelf's zero-filled state hides it.
  return new Writer(0x0f).uint8(0x0a).uint64(character.id).uint64(1).uint32(1).finish();
}
const ATTACHED=Symbol.for('z1br.local.menuRuntime');
function attach(soe,protocol,log,authenticated,{applyCurrent=false,
  inventoryPacket=()=>require('./preview-inventory1315.cjs').manager(),
  materialPacket=()=>require('./material-reference1315.cjs').materialPacket(),stateRoot,selectionCatalog,defaultMode}={}) {
  if(soe[ATTACHED])soe.removeListener('appdata',soe[ATTACHED]);
  const applied=new WeakSet(),preloaded=new WeakSet();
  // The editor selects skin collection 1 when ZoneDoneSendingInitialData arrives
  // (ClientSkinItemManager::PreviewSkinItemCollectionWithRandomizedSkinItems). The
  // catalogue, inventory and SetSkinItemManager therefore have to be queued on
  // ClientIsReady, ahead of world-runtime's ready packets; sending them on the first
  // static-view request logs "missing skin item collection, skinItemCollectionId=1".
  const preload=(client,character)=>{
    if(!character?.id||preloaded.has(client))return;
    const materials=materialPacket();
    soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(materials,0));
    log(JSON.stringify({event:'menu-material-reference',bytes:materials.length}));
    const owned=inventoryPacket();
    soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(owned,0));
    log(JSON.stringify({event:'menu-preview-inventory',count:owned.readUInt32LE(2),bytes:owned.length}));
    const skins=require('./preview-selection1315.cjs').wornSelections(character,stateRoot);
    const appearance=require('./appearance1315.cjs').manager(skins);
    soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(appearance,0));
    log(JSON.stringify({event:'menu-appearance-reply',bytes:appearance.length}));
    preloaded.add(client);
  };
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client))return;
    if((authenticated.get?.(client)?.worldMode||defaultMode)==='combat')return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket'||packet.channel!==0)return;
    const payload=Buffer.from(packet.tunnel_data);
    const character=authenticated.get?.(client);
    if(payload.length===1&&payload[0]===4){preload(client,character);return;}
    if([9,10,0x9b].includes(payload[0])&&payload.length<=64)
      log(JSON.stringify({event:'menu-item-request',data:payload.toString('hex')}));
    if(payload[0]===0x9b&&payload[1]===0x32&&character?.id){
      try{
        const selections=require('./preview-selection1315.cjs'),selection=selections.parseSelection(payload);
        const reply=selections.saveSelection(character,selection,{stateRoot,catalog:selectionCatalog});
        soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(reply,0));
        // Native SetSkinItem updates both the stored/current collection in lobby
        // mode (0x14289e200), then updates the selected slot's cached prototype
        // (0x1411498e0). Sending SetSkinItemManager here clears that cache and
        // randomizes competing hat/helmet or shirt/hoodie prototypes again.
        log(JSON.stringify({event:'menu-skin-equipped',prototype:selection.prototype,item:selection.item}));
      }catch(error){log(JSON.stringify({event:'menu-skin-rejected',reason:error.message}));}
      return;
    }
    let name;
    if(payload.subarray(0,3).toString('hex')==='d60100') {
      try{name=parseViewRequest(payload);}catch{log(JSON.stringify({event:'menu-view-invalid',bytes:payload.length}));return;}
    } else if(applyCurrent&&!applied.has(client))name='Player1';
    if(!name)return;
    preload(client,character);
    const reply=staticViewReply(name);
    soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(reply,0));
    if(character?.id&&!applied.has(client)) {
      // One wardrobe for the whole game: the lobby dresses the character from the same saved
      // outfit the gameplay zone uses, so the two never disagree.
      let worn;
      try{worn=require('./outfit1315.cjs').resolve(character,{stateRoot});}
      catch(error){log(JSON.stringify({event:'menu-outfit-failed',message:error.message}));}
      const equipment=require('./equipment1315.cjs').equipment(character,undefined,worn);
      soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(equipment,0));
      soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(visibleCharacter(character),0));
      log(JSON.stringify({event:'menu-equipment-reply',bytes:equipment.length}));
    }
    applied.add(client);log(JSON.stringify({event:'menu-view-reply',name,bytes:reply.length}));
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
}
module.exports={PREVIEW_POSITION,parseViewRequest,cameraFor,staticViewReply,visibleCharacter,attach};
