const test=require('node:test'),assert=require('node:assert/strict');
const {profilePacket,profileDefinitions}=require('./profile-reference1315.cjs');
test('reference envelope retains the selected profile and installed survivor models',()=>{
  const packet=profilePacket(271);assert.equal(packet[0],0x15);
  const flags=packet.readUInt16LE(1);assert.equal(flags&0xe000,0x2000);
  const n=flags&0x1fff;assert.equal(packet.subarray(3,3+n).toString(),'ProfileDefinitions');
  assert.equal(packet[3+n],0);
  const offset=4+n,decoded=packet.readUInt32LE(offset),stored=packet.readUInt32LE(offset+4);
  assert.equal(decoded,stored);assert.equal(packet.length-offset-8,stored);
  const data=packet.subarray(offset+8);assert.equal(data.readUInt32LE(),1);
  assert.equal(data.readUInt32LE(4),271);assert.equal(data.readUInt32LE(8),271);
  assert.equal(data.readUInt32LE(8+47),9469);assert.equal(data.readUInt32LE(8+51),9474);
  assert.throws(()=>profileDefinitions(0));
});
