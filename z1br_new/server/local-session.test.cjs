const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const {EventEmitter}=require('node:events');
const {ensureLocalAccount,createLaunchSession}=require('./local-account.cjs');
const {startGateway}=require('./local-gateway.cjs');
const {Reader,Writer,installLogin16}=require('./login16.cjs');
const {readCharacters}=require('./characters16.cjs');
const {attachGateway}=require('./character-login16.cjs');
const {GatewayProtocol}=require('./local-paths.cjs').h1emuCore();

function temporaryState(t){
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'z1-local-account-'));
  t.after(()=>{for(const name of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir,name)); fs.rmdirSync(dir);});
  return dir;
}
test('local account persists, adopts character storage unchanged, and sessions expire or revoke',t=>{
  const dir=temporaryState(t),saved='{"version":1,"characters":[]}\n';
  fs.writeFileSync(path.join(dir,'characters16.json'),saved);
  const account=ensureLocalAccount(dir);
  assert.equal(ensureLocalAccount(dir).id,account.id);
  assert.equal(fs.readFileSync(account.storeFile,'utf8'),saved);
  let clock=1000;
  const first=createLaunchSession(account,{now:()=>clock,ttlMs:100}),second=createLaunchSession(account);
  assert.equal(first.verify(second.ticket),false);assert.equal(first.verify(first.ticket),true);
  clock=1100;assert.equal(first.verify(first.ticket),false);
  second.revoke();assert.equal(second.active,false);
  assert.ok(!fs.readFileSync(path.join(dir,'local-account.json'),'utf8').includes(first.ticket));
  fs.writeFileSync(path.join(dir,'local-account.json'),'{broken');
  assert.throws(()=>ensureLocalAccount(dir));
  assert.equal(fs.readFileSync(account.storeFile,'utf8'),saved);
});

test('own account session reaches saved character and one-use world handoff with the same identity',async t=>{
  const dir=temporaryState(t),account=ensureLocalAccount(dir),session=createLaunchSession(account);
  const logs=[],log=line=>logs.push(JSON.parse(line));
  const http=await startGateway({port:0,session,log});
  t.after(()=>new Promise(resolve=>http.server.close(resolve)));
  const created=await fetch(http.url,{method:'POST'});
  assert.equal(created.status,200);
  const ticket=/<sessionid>([^<]+)<\/sessionid>/.exec(await created.text())[1];
  assert.equal(ticket,session.ticket);

  const protocol=new GatewayProtocol();t.after(()=>protocol.free());
  const worldTransport=new EventEmitter(),worldPackets=[];
  worldTransport.setEncryption=()=>{};
  worldTransport.sendAppData=(_,data)=>worldPackets.push(data);
  const settings=require('./settings1315.cjs').parseSettings('#*STRING^VALUE^\nModel.DescriptorReplaceString^<faction>^\n');
  const world={...attachGateway(worldTransport,protocol,log,{settings,key:Buffer.alloc(32,7)}),key:Buffer.alloc(32,7)};
  const loginTransport=new EventEmitter(),replies=[];
  loginTransport.sendAppData=(_,data)=>replies.push(data);
  installLogin16({_soeServer:loginTransport},{ticket,session,storeFile:account.storeFile,log,worldGatewayFactory:async()=>world});
  const receive=loginTransport.listeners('appdata')[0],client={protocolName:'LoginUdp_16'};
  const login=token=>new Writer(1).string(token).string('local-test').string('en_US')
    .string('no-platform-ticket').string('untrusted-platform-user').string('test').finish();
  await receive(client,login('wrong-local-session'));
  assert.equal(replies.at(-1)[1],0);
  await receive(client,login(ticket));assert.equal(replies.at(-1)[1],1);
  const payload=new Writer(2).uint32(3).uint32(270).uint32(2).string('admin')
    .uint32(664).uint32(2).uint32(0).string('').string('').string('').string('').finish();
  const create=new Writer(5).uint64(1).blob(payload).finish();
  await receive(client,create);await receive(client,create);
  const [character]=readCharacters(account.storeFile);
  assert.equal(readCharacters(account.storeFile).length,1);
  await receive(client,Buffer.from([11]));
  assert.equal(replies.at(-1).readBigUInt64LE(10).toString(),character.id);
  await receive(client,new Writer(7).uint64(character.id).uint64(1).blob(Buffer.from([0x95,12])).finish());
  const outer=new Reader(replies.at(-1));assert.equal(outer.byte(),8);
  assert.equal(outer.take(8).readBigUInt64LE().toString(),character.id);
  outer.take(8);assert.equal(outer.uint32(),1);
  const handoff=new Reader(outer.take(outer.uint32()));outer.end();
  assert.equal(handoff.take(2).toString('hex'),'950d');handoff.uint32();
  assert.equal(handoff.string(),'127.0.0.1:1117');
  const worldTicket=handoff.string();assert.notEqual(worldTicket,ticket);
  const worldClient={};
  const worldLogin=()=>worldTransport.emit('appdata',worldClient,
    protocol.pack_login_request_packet(BigInt(character.id),worldTicket,'ClientProtocol_1315',''),false);
  worldLogin();assert.equal(worldPackets.length,5);
  // The game clock follows SendSelf; weapon timers stall without it.
  assert.equal(Buffer.from(JSON.parse(protocol.parse(worldPackets[4])).tunnel_data).length,14);
  const sendSelf=Buffer.from(JSON.parse(protocol.parse(worldPackets[3])).tunnel_data);
  const player=new Reader(sendSelf);assert.equal(player.byte(),3);
  const playerData=player.take(player.uint32());
  assert.equal(playerData.readBigUInt64LE(8).toString(),character.id);
  assert.equal(new Reader(playerData.subarray(120+'SurvivorFemale_Head_01.adr'.length)).string(),'admin');
  assert.equal(logs.find(row=>row.event==='world-gateway-login').accountId,account.id);
  worldLogin();assert.equal(worldPackets.length,5);
  worldTransport.emit('appdata',worldClient,protocol.pack_tunnel_data_packet_for_client(Buffer.from([4]),0),false);
  assert.equal(worldPackets.length,13);
  // Skin catalogue, inventory and SetSkinItemManager precede the ready packets.
  assert.deepEqual(worldPackets.slice(5,9).map(p=>Buffer.from(JSON.parse(protocol.parse(p)).tunnel_data).subarray(0,2).toString('hex')),['950c','151c','9b11','9b23']);
  assert.equal(Buffer.from(JSON.parse(protocol.parse(worldPackets[9])).tunnel_data)[0],0x15);
  assert.deepEqual(worldPackets.slice(10,13).map(p=>Buffer.from(JSON.parse(protocol.parse(p)).tunnel_data).toString('hex')),['11180001','113100','05']);
  worldTransport.emit('appdata',worldClient,protocol.pack_tunnel_data_packet_for_client(
    Buffer.from('d902000000010000005587e949a1fb6f4c0101000000','hex'),0),false);
  assert.deepEqual(worldPackets.slice(13,15).map(p=>Buffer.from(JSON.parse(protocol.parse(p)).tunnel_data).toString('hex').slice(0,p===worldPackets[14]?4:99)),
    ['da0102000000','950d']);
  const transfer=new Reader(Buffer.from(JSON.parse(protocol.parse(worldPackets[14])).tunnel_data));
  transfer.take(2);transfer.uint32();assert.equal(transfer.string(),'127.0.0.1:1117');
  const combatTicket=transfer.string(),combatClient={};
  worldTransport.emit('appdata',combatClient,
    protocol.pack_login_request_packet(BigInt(character.id),combatTicket,'ClientProtocol_1315',''),false);
  worldTransport.emit('appdata',combatClient,protocol.pack_tunnel_data_packet_for_client(Buffer.from([4]),0),false);
  assert.equal(logs.filter(row=>row.event==='combat-initialized').length,1);
  worldTransport.emit('appdata',worldClient,protocol.pack_tunnel_data_packet_for_client(Buffer.from([2,0]),0),false);
  assert.equal(logs.filter(row=>row.event==='world-client-finished-loading').length,1);
  assert.throws(()=>world.issue('1',character,account.id),/mismatch/);
  const before=fs.readFileSync(account.storeFile,'utf8');
  session.revoke();await receive(client,create);
  assert.equal(fs.readFileSync(account.storeFile,'utf8'),before);
  assert.equal((await fetch(http.url,{method:'POST'})).status,401);
  assert.ok(!JSON.stringify(logs).includes(ticket)&&!JSON.stringify(logs).includes(worldTicket));
});
