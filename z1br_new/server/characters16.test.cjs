const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {parseCreate,createCharacter,readCharacters,createReply,characterList}=require('./characters16.cjs');
// Independent fixture from the recovered field widths. Platform strings empty.
const body=Buffer.from('00'+'01000000'+'02000000'+'01000000'+'0500000061646d696e'+'03000000'+'04000000'+'00000000'+'00000000'.repeat(4),'hex');
const request=Buffer.concat([Buffer.from('05010000000000000032000000','hex'),body]);
test('create parser checks complete framing, including platform extension',()=>{
  assert.equal(body.length,50);
  assert.deepEqual(parseCreate(request),{serverId:'1',empireId:0,headId:1,profileId:2,gender:1,name:'admin',skinToneId:3,hairId:4});
  for(let n=0;n<request.length;n++) assert.throws(()=>parseCreate(request.subarray(0,n)));
  assert.throws(()=>parseCreate(Buffer.concat([request,Buffer.from([0])])));
});
test('creation persists, retry keeps ID, and character list has a bounded payload',()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'z1-character-test-'));
  const store=path.join(dir,'characters.json');
  try {
    const c=createCharacter(request,store);
    assert.equal(createCharacter(request,store).id,c.id);
    assert.equal(readCharacters(store).length,1);
    assert.equal(readCharacters(store)[0].name,'admin');
    const reply=createReply(c.id); assert.equal(reply.length,13);
    assert.equal(reply[0],6); assert.equal(reply.readUInt32LE(1),1);
    assert.equal(reply.readBigUInt64LE(5).toString(),c.id);
    const list=characterList(readCharacters(store));
    assert.equal(list.readUInt32LE(6),1);
    assert.equal(list.readBigUInt64LE(10).toString(),c.id);
    assert.equal(list.readBigUInt64LE(18),1n);
    assert.equal(list.readUInt32LE(34),1);
    const size=list.readUInt32LE(38),payload=list.subarray(42);
    assert.equal(size,payload.length); assert.equal(size,58);
    assert.equal(payload.readUInt32LE(0),5); assert.equal(payload.toString('utf8',4,9),'admin');
    assert.equal(payload.readBigUInt64LE(50),0n);
    const invalid=Buffer.from(request); invalid[0]=7;
    assert.throws(()=>createCharacter(invalid,store)); assert.equal(readCharacters(store).length,1);
  } finally {
    for(const file of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir,file));
    fs.rmdirSync(dir);
  }
});
test('unauthenticated creation cannot write; authenticated creation and listing share storage',async()=>{
  const {EventEmitter}=require('node:events');
  const {installLogin16}=require('./login16.cjs');
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'z1-character-session-'));
  const storeFile=path.join(dir,'characters.json'),sent=[],soe=new EventEmitter();
  soe.sendAppData=(_,data)=>sent.push(data);
  installLogin16({_soeServer:soe},{ticket:'a',log:()=>{},storeFile});
  const handle=soe.listeners('appdata')[0],client={protocolName:'LoginUdp_16'};
  try {
    await handle(client,request); assert.equal(fs.existsSync(storeFile),false); assert.equal(sent.length,0);
    await handle(client,Buffer.from('010100000061010000006202000000656e010000006301000000640100000065','hex'));
    await handle(client,request); assert.equal(sent.at(-1)[0],6); assert.equal(sent.at(-1).readUInt32LE(1),1);
    await handle(client,Buffer.from([11])); assert.equal(sent.at(-1).readUInt32LE(6),1);
    await handle(client,request.subarray(0,20)); assert.equal(sent.at(-1).readUInt32LE(1),0);
    assert.equal(readCharacters(storeFile).length,1);
  } finally {
    for(const file of fs.readdirSync(dir)) fs.unlinkSync(path.join(dir,file));
    fs.rmdirSync(dir);
  }
});
