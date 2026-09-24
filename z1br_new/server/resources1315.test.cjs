// Family 0x7d. Layouts verified against the client's handlers - see resources1315.cjs.
const test=require('node:test');
const assert=require('node:assert/strict');
const resources=require('./resources1315.cjs');

const CHARACTER='5507897539445753685';

test('the common header is the 18 bytes every subtype starts with',()=>{
  const packet=resources.setResource(CHARACTER,resources.STAMINA,0x1234);
  assert.equal(packet[0],0x7d);
  assert.equal(packet.readUInt32LE(1),0x1234,'gameTime');
  assert.equal(packet[5],0x02,'subtype is a byte for this family');
  assert.equal(packet.readBigUInt64LE(6),BigInt(CHARACTER));
  // The extra u32 1315 added after characterId is clamped to 0..300 by the client; zero is safe.
  assert.equal(packet.readUInt32LE(14),0);
  assert.equal(packet.length,resources.HEADER+resources.RESOURCE_DATA);
});

test('a resource carries its definition id, its type and its value - but no maximum',()=>{
  const packet=resources.setResource(CHARACTER,resources.STAMINA);
  const at=resources.HEADER;
  assert.equal(packet.readUInt32LE(at),6,'resourceId selects the Resources.txt row');
  assert.equal(packet.readUInt32LE(at+4),6,'resourceType keys the character map');
  assert.equal(packet.readUInt32LE(at+8),0,'empty modifier map');
  assert.equal(packet.readUInt32LE(at+12),600);
  assert.equal(packet.readUInt32LE(at+16),600,'previousValue');
  // GetMax (0x1410235b0) reads MAX_VALUE from the client's own table when the modifier map has no
  // 0x2c7cd6e6 entry, so there is nowhere on the wire for a maximum and none is invented here.
  assert.equal(packet.subarray(at+20).length,resources.RESOURCE_DATA-20);
  assert.ok(packet.subarray(at+20).every(byte=>byte===0),'unrecovered fields stay zero');
});

test('the spawn set carries health and stamina in one packet',()=>{
  const packet=resources.setResources(CHARACTER);
  assert.equal(packet[5],0x01);
  assert.equal(packet.readUInt32LE(resources.HEADER),2,'count');
  const first=resources.HEADER+4;
  assert.equal(packet.readUInt32LE(first),1,'array element is keyed by resourceType');
  assert.equal(packet.readUInt32LE(first+4),resources.HEALTH.id);
  assert.equal(packet.readUInt32LE(first+16),10000);
  const second=first+4+resources.RESOURCE_DATA;
  assert.equal(packet.readUInt32LE(second),6);
  assert.equal(packet.readUInt32LE(second+16),600,'stamina, without which there is no sprint');
  // A trailing u32 is read and discarded by the client, but its four bytes are part of the frame.
  assert.equal(packet.length,resources.HEADER+4+2*(4+resources.RESOURCE_DATA)+4);
});

test('removal names both ids, unlike the 2016 packet',()=>{
  const packet=resources.removeResource(CHARACTER,resources.STAMINA);
  assert.equal(packet[5],0x04);
  assert.equal(packet.readUInt32LE(resources.HEADER),6);
  assert.equal(packet.readUInt32LE(resources.HEADER+4),6);
  assert.equal(packet.length,resources.HEADER+8);
});

test('spawn returns the packets a gameplay zone needs',()=>{
  const sent=resources.spawn({id:CHARACTER});
  assert.equal(sent.length,1);
  assert.equal(sent[0][0],'SetCharacterResources');
  assert.equal(sent[0][1][5],0x01);
});
