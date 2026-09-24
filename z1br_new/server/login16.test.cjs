const {test}=require('node:test');
const assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const {parseLoginRequest,buildLoginReply,buildEmptyCharacterList,installLogin16}=require('./login16.cjs');
// Independent fixture: six LE32-length-prefixed strings from the client writer.
const fixture=Buffer.from('010100000061010000006202000000656e010000006301000000640100000065','hex');
test('name-check tunnel preserves routing and rejects truncated name fields',()=>{
  const {replyToNameCheck}=require('./login16.cjs');
  const request=Buffer.from('1001000000000000000f00000095010500000061646d696e00000000','hex');
  const result=replyToNameCheck(request);
  assert.equal(result.valid,true);
  assert.equal(result.data.toString('hex'),'1101000000000000001300000095020500000061646d696e0000000001000000');
  const accountScoped=Buffer.from(request); accountScoped.writeBigUInt64LE(0n,1);
  assert.equal(replyToNameCheck(accountScoped).data.readBigUInt64LE(1),0n);
  const otherWorld=Buffer.from(request); otherWorld.writeBigUInt64LE(2n,1);
  assert.throws(()=>replyToNameCheck(otherWorld),/route=2/);
  for(let n=0;n<request.length;n++) assert.throws(()=>replyToNameCheck(request.subarray(0,n)));
  const invalid=Buffer.from(request); invalid[19]=33;
  assert.equal(replyToNameCheck(invalid).valid,false);
});
test('LoginUdp16 uses strings for all six request fields',()=>{
  assert.deepEqual(parseLoginRequest(fixture),{session:'a',fingerprint:'b',locale:'en',thirdPartyAuthTicket:'c',thirdPartyUserId:'d',thirdPartyId:'e'});
  for(let n=0;n<fixture.length;n++) assert.throws(()=>parseLoginRequest(fixture.subarray(0,n)));
  assert.throws(()=>parseLoginRequest(Buffer.concat([fixture,Buffer.from([0])])));
  assert.throws(()=>parseLoginRequest(Buffer.from('01ffffffff','hex')));
});
test('reply includes all three booleans before namespace and exact empty list layout',()=>{
  const reply=buildLoginReply();
  assert.equal(reply.subarray(0,24).toString('hex'),'020101000000000000000000000700000053544154494f4e');
  assert.deepEqual([...buildEmptyCharacterList()],[12,1,0,0,0,0,0,0,0,0]);
});
test('only this local session gets a login reply and character list',async()=>{
  const soe=new EventEmitter(); const sent=[]; const logs=[];
  soe.sendAppData=(client,data)=>sent.push(data);
  const storeFile=require('node:path').join(require('node:os').tmpdir(),'z1-login-'+require('node:crypto').randomUUID()+'.json');
  installLogin16({_soeServer:soe},{ticket:'a',log:line=>logs.push(line),storeFile});
  const client={protocolName:'LoginUdp_16'};
  const handle=soe.listeners('appdata')[0];
  await handle(client,Buffer.from([0x0b])); assert.equal(sent.length,0);
  await handle(client,Buffer.from([0x0d])); assert.equal(sent.length,0);
  await handle(client,fixture); assert.equal(sent[0][0],2); assert.equal(sent[0][1],1);
  await handle(client,Buffer.from([0x0b])); assert.deepEqual(sent[1],buildEmptyCharacterList());
  const wrong=Buffer.from(fixture); wrong[5]=122;
  await handle({protocolName:'LoginUdp_16'},wrong); assert.equal(sent[2][1],0);
  assert.ok(logs.some(line=>line.includes('login16-decoded')));
  await handle(client,Buffer.from([0x0d]));
  const server=sent.at(-1);
  assert.equal(server[0],14);
  assert.equal(server.readUInt32LE(1),2);
  assert.equal(server.readBigUInt64LE(5),1n);
  // Decode independently to catch field widths or ordering that shift XML.
  let offset=13;
  const string=()=>{const n=server.readUInt32LE(offset); offset+=4; const s=server.toString('utf8',offset,offset+n); offset+=n; return s;};
  assert.equal(string(),'Local Z1BR development'); offset+=4;
  assert.match(string(),/gameplay is not implemented/); offset+=4;
  assert.match(string(),/^<ServerInfo /); assert.equal(string(),'');
  assert.deepEqual([...server.subarray(offset,offset+3)],[0,0,0]); offset+=3;
  const population=string();
  assert.match(population,/IsLogin="1"/); assert.match(population,/DC="AMS"/);
  assert.equal(server[offset++],1);
  assert.equal(server.readBigUInt64LE(offset),2n);offset+=8;
  assert.equal(string(),'Local Combat Training');offset+=4;
  assert.match(string(),/PracticeZone/);offset+=4;
  assert.match(string(),/^<ServerInfo /);assert.equal(string(),'');
  assert.deepEqual([...server.subarray(offset,offset+3)],[0,0,0]);offset+=3;
  const training=string();
  assert.match(training,/Mode="31"/);assert.match(training,/IsLogin="0"/);
  assert.match(training,/Rulesets="CombatPractice"/);
  assert.equal(server[offset++],1);assert.equal(offset,server.length);
  const before=sent.length;
  await handle(client,Buffer.from([0x0d,0]));
  assert.equal(sent.length,before);
});

