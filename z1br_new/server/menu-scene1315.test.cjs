const {test}=require('node:test');
const assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const {Writer}=require('./login16.cjs');
const menu=require('./menu-scene1315.cjs');
const request=name=>new Writer(0xd6).uint8(1).uint8(0).string(name).finish();
test('menu request rejects truncated, trailing and invalid names',()=>{
  assert.equal(menu.parseViewRequest(request('Player1')),'Player1');
  for(const packet of [request('Player1').subarray(0,8),Buffer.concat([request('Player1'),Buffer.from([0])]),request('../bad')])
    assert.throws(()=>menu.parseViewRequest(packet));
  assert.equal(menu.staticViewReply('Player1').length,88);
  assert.equal(menu.staticViewReply('kotkappearancegearhead').readUInt16LE(1),2);
});

test('camera offsets keep the character in view instead of adding a second half turn',()=>{
  for(const name of ['Player1','kotkappearancegearhead','kotkappearancegearfeet','kotkappearancegearlegs']) {
    const packet=menu.staticViewReply(name),camera=menu.cameraFor(name);
    // BR1315 computes look-at-feet, then adds the packet's yaw/pitch offsets.
    const yawOffset=packet.readFloatLE(76),pitchOffset=packet.readFloatLE(80);
    assert.ok(Math.abs(yawOffset)<0.5);
    const lookAtFeet=-Math.atan2(camera.rise,camera.distance);
    const height=camera.rise+camera.distance*Math.tan(lookAtFeet+pitchOffset);
    assert.ok(Math.abs(height-camera.targetHeight)<0.00001);
    assert.equal(packet.readFloatLE(84),55);
  }
});
test('menu dispatcher isolates authenticated sessions and responds to each requested view',()=>{
  const soe=new EventEmitter(),client={},other={},sent=[],auth=new WeakMap([[client,{}]]);
  soe.sendAppData=(client,data)=>sent.push({client,data});
  const protocol={parse:data=>JSON.stringify({name:'TunnelPacket',channel:0,tunnel_data:[...data]}),pack_tunnel_data_packet_for_client:data=>data};
  menu.attach(soe,protocol,()=>{},auth);
  soe.emit('appdata',other,request('Player1'),false);assert.equal(sent.length,0);
  soe.emit('appdata',client,request('Player1'),true);assert.equal(sent.length,0);
  soe.emit('appdata',client,request('Player1'),false);
  soe.emit('appdata',client,request('kotkappearancegearhead'),false);
  assert.equal(sent.length,2);assert.equal(sent[0].client,client);
  assert.notDeepEqual(sent[0].data,sent[1].data);
  menu.attach(soe,protocol,()=>{},auth);assert.equal(soe.listenerCount('appdata'),1);
});

test('authenticated preview carries the saved identity and nonempty unique equipment slots',()=>{
  const {Reader}=require('./login16.cjs');
  const soe=new EventEmitter(),client={},sent=[];
  const character={id:'5507897539445753685',gender:2,profileId:270};
  soe.sendAppData=(target,data)=>{assert.equal(target,client);sent.push(data);};
  const protocol={parse:data=>JSON.stringify({name:'TunnelPacket',channel:0,tunnel_data:[...data]}),pack_tunnel_data_packet_for_client:data=>data};
  menu.attach(soe,protocol,()=>{},new WeakMap([[client,character]]),{
    inventoryPacket:()=>require('./preview-inventory1315.cjs').manager([{id:3262}]),
    materialPacket:()=>require('./material-reference1315.cjs').envelope(Buffer.alloc(12)),
    stateRoot:require('node:path').join(require('node:os').tmpdir(),'z1br-test-'+require('node:crypto').randomUUID())
  });
  soe.emit('appdata',client,request('kotkappearancegearhead'),false);
  assert.equal(sent.length,6);
  assert.equal(sent[0][0],0x15);
  assert.equal(sent[1].subarray(0,2).toString('hex'),'9b11');
  assert.equal(sent[2].subarray(0,2).toString('hex'),'9b23');
  const equipment=new Reader(sent[4]);
  assert.equal(equipment.byte(),0x84);assert.equal(equipment.byte(),1);
  assert.equal(equipment.uint32(),270);assert.equal(equipment.take(8).readBigUInt64LE(),BigInt(character.id));
  equipment.uint32();equipment.string();equipment.string();
  const count=equipment.uint32(),slots=[],ids=[];
  assert.ok(count>=4); // A zero slot count keeps the client's loading hide reason set.
  for(let i=0;i<count;i++) {
    const slot=equipment.uint32();assert.equal(equipment.uint32(),slot);slots.push(slot);
    ids.push(equipment.take(8).readBigUInt64LE());equipment.string();equipment.string();
  }
  // Base body slots survive under the saved wardrobe, each slot exactly once, head covered.
  for(const required of [1,3,4,5,27])assert.ok(slots.includes(required));
  assert.equal(new Set(slots).size,count);assert.equal(new Set(ids).size,count);
  assert.equal(equipment.uint32(),count);
  for(const slot of slots) {
    assert.match(equipment.string(),/^SurvivorFemale_.*\.adr$/);
    equipment.string();equipment.string();equipment.string();
    const fields=Array.from({length:6},()=>equipment.uint32());assert.equal(fields[3],slot);
    assert.equal(equipment.uint32(),0);assert.equal(equipment.byte(),0);
  }
  assert.equal(equipment.byte(),1);equipment.end();
  const visible=new Reader(sent[5]);
  assert.equal(visible.byte(),0x0f);assert.equal(visible.byte(),0x0a);
  assert.equal(visible.take(8).readBigUInt64LE(),BigInt(character.id));
  assert.equal(visible.take(8).readBigUInt64LE(),1n);assert.equal(visible.uint32(),1);visible.end();
});

test('equipping a skin acknowledges it without resetting the cached outfit category',()=>{
  const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
  const stateRoot=fs.mkdtempSync(path.join(os.tmpdir(),'z1br-equip-'));
  const soe=new EventEmitter(),client={},sent=[],character={id:'12345'};
  soe.sendAppData=(_,data)=>sent.push(data);
  const protocol={parse:data=>JSON.stringify({name:'TunnelPacket',channel:0,tunnel_data:[...data]}),pack_tunnel_data_packet_for_client:data=>data};
  const selectionCatalog={skinItems:new Map([[20001,{output:20000}]]),definitions:new Map([
    [1718,{ITEM_CLASS:'4096',CATEGORY_ID:'136'}],[20000,{ITEM_CLASS:'4096',CATEGORY_ID:'136'}]])};
  try {
    menu.attach(soe,protocol,()=>{},new WeakMap([[client,character]]),{stateRoot,selectionCatalog});
    const equip=new Writer(0x9b).uint8(0x32).uint32(1).uint32(0).uint32(1).uint32(1718).uint32(20001).finish();
    soe.emit('appdata',client,equip,false);
    assert.equal(sent.length,1);assert.equal(sent[0].subarray(0,2).toString('hex'),'9b24');
    assert.ok(require('./preview-selection1315.cjs').readSelections(character,stateRoot).some(([p,s])=>p===1718&&s===20001));
  } finally {
    assert.equal(path.dirname(path.resolve(stateRoot)),path.resolve(os.tmpdir()));
    assert.ok(path.basename(stateRoot).startsWith('z1br-equip-'));
    fs.rmSync(stateRoot,{recursive:true,force:true});
  }
});
