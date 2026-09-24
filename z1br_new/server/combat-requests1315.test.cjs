// The two requests the client gives up on when the server stays silent.
const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const os=require('node:os');
const path=require('node:path');
const items=require('./item-use1315.cjs');
const logout=require('./logout1315.cjs');

// Captured in the 2026-09-18 18:28 session: the Magnum dragged in the inventory.
const DRAG='9b2c01000000000000008e0000005587e949a1fb6f4c5587e949a1fb6f4c5587e949a1fb6f4c'+
  '04000000000000720005000000010000000100000000';

test('the captured drag request decodes to the option the client logged as expired',()=>{
  const request=items.parseUseItem(Buffer.from(DRAG,'hex'));
  assert.equal(request.option,142);
  assert.equal(items.OPTIONS[142],'DragAndDropItem');
  // 0x7200000000000004 is the fourth weapon the spawn issues - the Magnum, which is the item
  // ClientItemUseOptionError.log named.
  assert.equal(request.item,0x7200000000000004n);
  assert.equal(request.direction,items.REQUEST);
  assert.equal(request.result,0);
  // The tail that would carry a drag destination is kept, not silently dropped.
  assert.equal(request.trailing,'05000000010000000100000000');
});

test('the acknowledgement is the request turned around, and nothing else',()=>{
  const request=items.parseUseItem(Buffer.from(DRAG,'hex'));
  const reply=items.acknowledge(request);
  assert.equal(reply.length,items.REQUEST_LENGTH);
  assert.equal(reply.readUInt32LE(2),items.RESPONSE,'direction must be 2 or 0x14113cb3d rejects it');
  assert.equal(reply.readUInt32LE(6),0);
  assert.equal(reply.readUInt32LE(10),request.option);
  for(let index=0;index<3;index++)assert.equal(reply.readBigUInt64LE(14+index*8),request.guids[index]);
  // 0x14113f780 clears the pending use keyed on this guid, so it has to survive exactly.
  assert.equal(reply.readBigUInt64LE(38),request.item);
  assert.notEqual(reply[46],0,'a zero flag makes the client read three property collections');
  assert.equal(reply.subarray(0,2).toString('hex'),'9b2c');
});

test('a refusal is a result code, not silence',()=>{
  const request=items.parseUseItem(Buffer.from(DRAG,'hex'));
  assert.equal(items.acknowledge(request,0x3a).readUInt32LE(6),0x3a);
  assert.throws(()=>items.acknowledge(request,0x3b),/Invalid/);
  assert.throws(()=>items.acknowledge(undefined),/Invalid/);
});

test('malformed or foreign item-use packets are rejected rather than answered',()=>{
  const capture=Buffer.from(DRAG,'hex');
  assert.equal(items.parseUseItem(capture.subarray(0,40)),undefined,'truncated');
  const response=Buffer.from(capture);response.writeUInt32LE(items.RESPONSE,2);
  assert.equal(items.parseUseItem(response),undefined,'the server must not answer its own reply');
  const badResult=Buffer.from(capture);badResult.writeUInt32LE(0x3b,6);
  assert.equal(items.parseUseItem(badResult),undefined,'result above 0x3a');
  assert.equal(items.parseUseItem(Buffer.from('9b3201','hex')),undefined,'a different Items subtype');
});

test('the exit request is recognised and answered with a timer then a completion',()=>{
  // Captured as `094c000000` - it was being dropped by the admin console as an unknown command.
  assert.equal(logout.isLogoutRequest(Buffer.from('094c000000','hex')),true);
  assert.equal(logout.isLogoutRequest(Buffer.from('094000000000','hex')),false,'an admin command');
  assert.equal(logout.isLogoutRequest(Buffer.from('094c','hex')),false,'truncated');
  const timer=logout.startTimer({stringId:0,timeMs:10000,message:''});
  // 11 2c 00 | u32 stringId | u32 time | u32 length. Reader 0x140e4d010 allows no trailing bytes.
  assert.equal(timer.toString('hex'),'112c00000000001027000000000000');
  assert.equal(timer.length,15);
  assert.equal(timer.readUInt32LE(7),10000);
  // 11 2d 00 | u8, exactly four bytes: reader 0x140e4c170 rejects both trailing and truncation.
  assert.equal(logout.completeLogout(0).length,4);
  assert.equal(logout.completeLogout(0).toString('hex'),'112d0000');
  assert.equal(logout.completeLogout(1).toString('hex'),'112d0001');
});

test('the exit timer and the unrecovered completion flag are configurable without an edit',()=>{
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'z1br-exit-'));
  assert.deepEqual(logout.settings(root),logout.DEFAULTS,'no file means the game default');
  fs.writeFileSync(path.join(root,'combat-strategy.json'),
    JSON.stringify({exitTimerMs:3000,completeFlag:1,exitMessage:'Leaving'}));
  const tuned=logout.settings(root);
  assert.equal(tuned.exitTimerMs,3000);
  assert.equal(tuned.completeFlag,1);
  assert.equal(tuned.exitMessage,'Leaving');
  // Out-of-range values fall back rather than reaching the client.
  fs.writeFileSync(path.join(root,'combat-strategy.json'),
    JSON.stringify({exitTimerMs:-5,completeFlag:9999,exitMessage:'x'.repeat(500)}));
  assert.deepEqual(logout.settings(root),logout.DEFAULTS);
  fs.rmSync(root,{recursive:true,force:true});
});
