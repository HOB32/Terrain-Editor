// Everything here is checked against packets captured from real sessions, not invented shapes.
const test=require('node:test');
const assert=require('node:assert/strict');
const weapons=require('./weapon-runtime1315.cjs');

// Captured from state/session-2026-09-18T18-10-07-350Z.jsonl. The guid 0x7200000000000001 is the
// one this server issues for the first loadout weapon, which is what anchors the field position.
const RELOAD_REQUEST='72366d0000070100000000000072';
const MULTI_WEAPON='72000000001f01000000170000007257240000010100000000000072110000000000000000';
const SWITCH_FIRE='720f6900000c010000000000007200010000';
const AIM_BLOCKED='72a86f000027010000000000007201';
const AR15=0x7200000000000001n;

test('the reload request is found inside the envelope the client actually sends',()=>{
  const [request]=weapons.unwrap(Buffer.from(RELOAD_REQUEST,'hex'));
  assert.equal(request.subtype,weapons.RELOAD_REQUEST);
  assert.equal(weapons.weaponGuid(request),AR15);
  assert.equal(request.gameTime,0x6d36);
});

test('MultiWeapon is unwrapped, because the real subtype is a packet deeper',()=>{
  const inner=weapons.unwrap(Buffer.from(MULTI_WEAPON,'hex'));
  assert.equal(inner.length,1);
  assert.equal(inner[0].subtype,weapons.FIRE_STATE,'the outer subtype 0x1f hid this');
  assert.equal(weapons.weaponGuid(inner[0]),AR15);
  // Every other captured request decodes too.
  for(const [hex,subtype] of [[SWITCH_FIRE,weapons.SWITCH_FIRE_MODE],[AIM_BLOCKED,weapons.AIM_BLOCKED]]) {
    const [packet]=weapons.unwrap(Buffer.from(hex,'hex'));
    assert.equal(packet.subtype,subtype);
    assert.equal(weapons.weaponGuid(packet),AR15);
  }
});

test('a malformed or oversized envelope yields nothing rather than throwing',()=>{
  assert.deepEqual(weapons.unwrap(Buffer.from('72','hex')),[]);
  assert.deepEqual(weapons.unwrap(Buffer.from('84010000000000','hex')),[],'a different family');
  // A MultiWeapon claiming more packets than could fit must not be trusted.
  const lying=Buffer.concat([Buffer.from('72000000001f','hex'),Buffer.alloc(4,0xff)]);
  assert.deepEqual(weapons.unwrap(lying),[]);
});

test('the reply matches the verified 34-byte layout of reader 0x140e2e290',()=>{
  const reply=weapons.reload(0x6d36,AR15,{projectiles:0,magazine:30,reserve:228,reloadCount:0});
  assert.equal(reply.length,34);
  assert.equal(reply[0],0x72);
  assert.equal(reply.readUInt32LE(1),0x6d36,'the game time is echoed from the request');
  assert.equal(reply[5],weapons.RELOAD);
  assert.equal(reply.readBigUInt64LE(6),AR15);
  assert.equal(reply.readUInt32LE(18),30);
  assert.equal(reply.readUInt32LE(22),228);
});

test('a reload moves real rounds from the reserve and stops at the clip size',()=>{
  const state=weapons.ammoState();
  assert.equal(state.magazines.get(AR15),30,'the AR-15 starts with a full 30-round clip');
  assert.equal(state.reserves.get(1429),240,'.223 reserve');
  // A full magazine takes nothing from the reserve.
  assert.equal(state.perform(AR15).moved,0);
  assert.equal(state.reserves.get(1429),240);
  state.spend(AR15,12);
  const topped=state.perform(AR15);
  assert.equal(topped.moved,12);
  assert.equal(topped.magazine,30);
  assert.equal(topped.reserve,228);
  // Draining the reserve leaves a partial magazine rather than inventing rounds.
  state.reserves.set(1429,5);
  state.spend(AR15,30);
  const last=state.perform(AR15);
  assert.equal(last.moved,5);
  assert.equal(last.magazine,5);
  assert.equal(last.reserve,0);
  assert.equal(state.perform(AR15).moved,0,'an empty reserve adds nothing');
});

test('an unknown weapon guid is reported rather than answered with invented ammo',()=>{
  const state=weapons.ammoState();
  assert.equal(state.perform(0xdeadbeefn),undefined);
});

test('the reload sequence strictly increases, or the client never applies the ammo',()=>{
  // 0x1419847e0 only takes the apply path - SetAmmoCount with the magazine field - when the
  // counter is strictly greater than the weapon's own at +0x1a0. A constant counter clears the
  // busy flag (that store is unconditional) without ever writing the rounds, which is the
  // reload-forever loop with an empty magazine.
  const state=weapons.ammoState();
  const seen=[];
  for(let shot=0;shot<4;shot++){state.spend(AR15,7);seen.push(state.perform(AR15).sequence);}
  assert.deepEqual(seen,[1,2,3,4]);
  for(let index=1;index<seen.length;index++)assert.ok(seen[index]>seen[index-1]);
  // Separate weapons keep separate counters, since the client compares per weapon.
  const magnum=[...state.ofWeapon.keys()].at(-1);
  assert.notEqual(magnum,AR15);
  assert.equal(state.perform(magnum).sequence,1);
  assert.equal(state.perform(AR15).sequence,5);
});

test('the reply puts the magazine and reserve in the fields the client reads',()=>{
  const reply=weapons.reload(1,AR15,{projectiles:0,magazine:30,reserve:228,reloadCount:7});
  // Verified at 0x1419848e8 (SetAmmoCount from wire 18) and the store to weapon+0x2e0 from 22.
  assert.equal(reply.readUInt32LE(18),30,'magazine');
  assert.equal(reply.readUInt32LE(22),228,'reserve');
  assert.equal(reply.readBigUInt64LE(26),7n,'reload sequence');
});
