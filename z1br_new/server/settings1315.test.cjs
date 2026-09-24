const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const {deflateRawSync}=require('node:zlib');
const {settingHash,parseSettings,readSettingsAsset,encodeSettings,literalLz4}=require('./settings1315.cjs');
const {Reader}=require('./login16.cjs');
const fixture='#*STRING^VALUE^\nModel.DescriptorReplaceString^<faction>^\nTest.Number^12.5^\n';

test('crash-derived settings key uses signed hash and survives the replacement table',()=>{
  assert.equal(settingHash('Model.DescriptorReplaceString'),0x8f15ddc2);
  const rows=parseSettings(fixture),r=new Reader(encodeSettings(rows));
  assert.equal(r.uint32(),2);
  assert.equal(r.uint32(),0x8f15ddc2);assert.equal(r.string(),'<faction>');
  assert.equal(r.byte(),1);assert.equal(r.string(),'Model.DescriptorReplaceString');
  r.uint32();assert.equal(r.string(),'12.5');assert.equal(r.byte(),1);assert.equal(r.string(),'Test.Number');r.end();
  assert.throws(()=>parseSettings('#*STRING^VALUE^\nTest^1^'),/model substitution/);
  assert.throws(()=>encodeSettings([]),/must not be empty/);
  assert.throws(()=>encodeSettings([{...rows[0],id:0}]),/hash mismatch/);
  assert.throws(()=>parseSettings('#*STRING^VALUE^SCOPE^\nModel.DescriptorReplaceString^<faction>^256^'),/Invalid/);
});

test('installed pack reader decompresses only the requested bounded settings asset',t=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'z1br-settings-'));t.after(()=>fs.rmSync(dir,{recursive:true,force:true}));
  const file=path.join(dir,'data_x64_0.pack2');
  const stored=Buffer.concat([Buffer.alloc(10),deflateRawSync(Buffer.from(fixture))]);
  const pack=Buffer.alloc(64+stored.length);
  Buffer.from([0x50,0x41,0x4b,1]).copy(pack);pack.writeUInt32LE(1,4);pack.writeBigUInt64LE(32n,16);
  pack.writeBigUInt64LE(0xc01788b0d19876a7n,32);pack.writeBigUInt64LE(64n,40);
  pack.writeBigUInt64LE(BigInt(stored.length),48);pack.writeUInt32LE(1,56);stored.copy(pack,64);
  fs.writeFileSync(file,pack);assert.equal(readSettingsAsset(file),fixture);
  pack.writeBigUInt64LE(BigInt(pack.length+1),40);fs.writeFileSync(file,pack);
  assert.throws(()=>readSettingsAsset(file),/bounds/);
  pack[0]=0;fs.writeFileSync(file,pack);assert.throws(()=>readSettingsAsset(file),/header/);
});

test('LZ4 literal blocks preserve data across extended-length boundaries',()=>{
  for(const size of [4,14,15,16,269,270,271,28990]) {
    const original=Buffer.alloc(size,0x35),compressed=literalLz4(original);
    let length=compressed[0]>>>4,offset=1;
    if(length===15) {let next;do{next=compressed[offset++];length+=next;}while(next===255);}
    assert.equal(length,size);assert.equal(offset+length,compressed.length);
    assert.deepEqual(compressed.subarray(offset),original);
  }
});
