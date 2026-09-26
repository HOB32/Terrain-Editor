const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {weaponSkins}=require('./outfit1315.cjs');

// A catalogue shaped like the installed one: base AK 2229, a stock skin 4033 and a forked skin 20222.
const catalog={
  definitions:new Map([
    [2229,{CODE_FACTORY_NAME:'Weapon',PARAM1:'1405',ITEM_CLASS:'25036',MODEL_NAME:'Weapons_AK47Legacy_3P.adr'}],
    [4033,{CODE_FACTORY_NAME:'Weapon',PARAM1:'1405',ITEM_CLASS:'25036',MODEL_NAME:'Weapons_AK47Legacy_3P.adr'}],
    [20222,{CODE_FACTORY_NAME:'Weapon',PARAM1:'1405',ITEM_CLASS:'25036',MODEL_NAME:'Weapons_PatrioticAK47_3P.adr'}]]),
  skinItems:new Map([[4054,{output:4033}],[20223,{output:20222}]])
};

test('a weapon skin keeps the actor the menu shows, forked models included',()=>{
  const character={id:'1',gender:2};
  assert.deepEqual(weaponSkins(character,{catalog,selections:[[2229,20223]]}).get(2229),
    {item:20222,model:'Weapons_PatrioticAK47_3P.adr'});
  assert.deepEqual(weaponSkins(character,{catalog,selections:[[2229,4054]]}).get(2229),
    {item:4033,model:'Weapons_AK47Legacy_3P.adr'});
});

const client=process.env.Z1BR_CLIENT;
const built=client&&fs.existsSync(path.join(client,'PreviewAssets','preview-model-manifest.json'));
(built?test:test.skip)('the practice zone colours each skin with its own group on the old actors',()=>{
  const {groupFor}=require('./appearance-groups1315.cjs');
  // Every gun is on its 2016 actor. Rainbow Unicorn AR-15 (4886) was painted on the 2020 AR-15's
  // layout, so on the M16A4 it wears a variant of its group (80000 + 1735: its decal, and one solid
  // pattern region instead of the misplaced mask that showed black blobs). AK skin 4033 is on the old AK mesh, and a
  // Magnum skin no longer borrows the Lightning Magnum's group 40001 from the shared model.
  // ...unless a library skin now fixes it, in which case it wears that skin's own group.
  const registry=JSON.parse(fs.readFileSync(path.join(__dirname,'custom-skins','registry.json'),'utf8')).skins;
  const unicornFix=Object.values(registry).find(s=>Number(s.fixes)===4886);
  if(!unicornFix) assert.equal(groupFor({item:4886,model:'Weapons_M16A4_3P.adr',gender:2}),81735);
  assert.equal(groupFor({item:4033,model:'Weapons_AK47Legacy_3P.adr',gender:2}),1025);
  assert.equal(groupFor({item:7148,model:'Weapons_Pistol_44Magnum01_3P.adr',gender:2}),83246); // flat variant of 3246
  const assets=require('./installed-assets1315.cjs').clientAssets(client);
  const rows=assets.read('FirstPersonAttachments.txt').toString('utf8');
  assert.match(rows,/^Weapons_AK47Legacy_3P\.adr\^Weapons_AK47Legacy\.adr\^/m);
  // The old AK mesh, with the paint mask the skin shader samples bound.
  const actor=assets.read('Weapons_AK47Legacy_3P.adr').toString('utf8');
  assert.match(actor,/Weapons_AK47Classic_3P_LOD0\.dme/);
  assert.match(actor,/semanticHash="739857270"/);
});
