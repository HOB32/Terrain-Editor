const test=require('node:test');
const assert=require('node:assert/strict');
const {Reader}=require('./login16.cjs');
const {zoneDetails}=require('./world1315.cjs');
test('player identity survives variable names and outer envelope stays exact',()=>{
  const {playerData,sendSelf}=require('./world1315.cjs');
  for(const name of ['admin','LongLocalCharacter']) {
    const c={id:'5507897539445753685',name,gender:2,headId:3,skinToneId:664};
    const data=playerData(c);
    const head='SurvivorFemale_Head_01.adr';
    assert.equal(data.length,841+88+2*name.length+head.length);
    assert.equal(data.readBigUInt64LE(8),BigInt(c.id));
    assert.equal(data.readUInt32LE(24),9474);
    assert.equal(new Reader(data.subarray(28)).string(),head);
    const identity=new Reader(data.subarray(120+head.length));
    assert.equal(identity.string(),name); assert.equal(identity.string(),'');
    assert.equal(identity.string(),''); assert.equal(identity.string(),name);
    const profileOffset=222+2*name.length+head.length;
    assert.equal(data.readUInt32LE(profileOffset),1);
    assert.equal(data.readUInt32LE(profileOffset+4),270);
    assert.equal(data.readUInt32LE(profileOffset+4+88),270);
    assert.equal(data.readUInt32LE(250+88+2*name.length+head.length),2);
    const outer=new Reader(sendSelf(c)); assert.equal(outer.byte(),3);
    assert.deepEqual(outer.take(outer.uint32()),data);
    assert.equal(outer.string(),''); assert.equal(outer.string(),''); outer.end();
  }
});
test('BR1315 zone payload follows recovered field widths including compressed settings',()=>{
  const settings=require('./settings1315.cjs').parseSettings('#*STRING^VALUE^\nModel.DescriptorReplaceString^<faction>^\n');
  const r=new Reader(zoneDetails(settings));
  assert.equal(r.byte(),0x14); assert.equal(r.string(),'LoginZone');
  assert.equal(r.uint32(),4); assert.equal(r.byte(),0);
  // The sky is the 2016 weather template (default z1br: KotK), in the reader's field order.
  const sky=require('./world1315.cjs').skyFor({mode:'lobby'});
  for(let i=0;i<21;i++) assert.equal(r.take(4).readFloatLE(),Math.fround(sky.floats[i]));
  assert.equal(r.string(),sky.cloudFile);
  for(let i=0;i<12;i++) assert.ok(Number.isFinite(r.take(4).readFloatLE()));
  // first value = world mode; 4 = front-end lobby (enables the customisation editor)
  assert.deepEqual(Array.from({length:5},()=>r.uint32()),[4,1,0,0,0]);
  assert.equal(r.take(8).readBigUInt64LE(),0n);
  assert.equal(r.byte(),0); assert.equal(r.string(),''); assert.equal(r.string(),'');
  assert.equal(r.byte(),1); assert.equal(r.byte(),0); assert.equal(r.uint32(),0);
  const compressed=r.uint32(),uncompressed=r.uint32(),block=r.take(compressed); r.end();
  let size=block[0]>>>4,offset=1;
  if(size===15) {let next;do{next=block[offset++];size+=next;}while(next===255);}
  assert.equal(size,uncompressed);assert.equal(offset+size,compressed);
  const defaults=new Reader(block.subarray(offset));
  assert.equal(defaults.uint32(),1);assert.equal(defaults.uint32(),0x8f15ddc2);
  assert.equal(defaults.string(),'<faction>');assert.equal(defaults.byte(),1);
  assert.equal(defaults.string(),'Model.DescriptorReplaceString');defaults.end();
});

test('the zone sky is a named 2016 weather template, field for field',()=>{
  const {skyTemplate}=require('./world1315.cjs');
  const templates={t:{overcast:1,fogDensity:0.5,temperature:75,sunAxisX:38,rainMinStrength:2,cloudFile:'sky_Z_clouds.dds',
    stratusCloudTiling:0.3,cloudShadows:0.5}};
  const sky=skyTemplate('t',templates);
  assert.equal(sky.floats.length,21);assert.equal(sky.clouds.length,12);
  assert.deepEqual([sky.floats[0],sky.floats[1],sky.floats[5],sky.floats[12],sky.floats[19]],[1,0.5,75,38,2]);
  assert.deepEqual([sky.clouds[0],sky.clouds[11]],[0.3,0.5]);assert.equal(sky.cloudFile,'sky_Z_clouds.dds');
  assert.equal(skyTemplate('off').cloudFile,'');
  assert.throws(()=>skyTemplate('missing',templates),/no weather template/);
});

test('the lobby sky is dry: precipitation above 0 switches on the rain pass (0x142a70862)',()=>{
  const {skyFor}=require('./world1315.cjs');
  const sky=skyFor({mode:'lobby'});
  if(!process.env.Z1BR_WEATHER)assert.equal(sky.floats[4],0);   // globalPrecipitation
});
