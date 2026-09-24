const test=require('node:test');
const assert=require('node:assert/strict');
const {legacyModel,legacyCore}=require('./legacy-weapons1315.cjs');
const {WEAPONS}=require('./weapons1315.cjs');

test('legacy actors are shared by loadout and customization families',()=>{
  assert.equal(legacyModel('Weapons_AR15_3P.adr',6),'Weapons_M16A4_3P.adr');
  assert.equal(legacyModel('Weapons_RiotShotgun_3P.adr',1374),'Weapons_PumpShotgun01_3P.adr');
  assert.equal(legacyModel('Weapons_Magnum_3P.adr',1388),'Weapons_Pistol_44Magnum01_3P.adr');
  assert.equal(WEAPONS.ar15.model,'Weapons_M16A4_3P.adr');
  assert.equal(WEAPONS.shotgun.model,'Weapons_PumpShotgun01_3P.adr');
});

test('2016 item-sheet core values stay aligned with the practice loadout',()=>{
  assert.deepEqual(legacyCore(1388),{power:356,bulk:250,active:7,passive:78,interaction:17});
  assert.deepEqual(legacyCore(1374),{power:357,bulk:1500,active:7,passive:76,interaction:17});
});
