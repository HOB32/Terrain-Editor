// The spawn loadout carries numbers copied out of the client's own tables so the server still
// works with no client present. These tests read the installed tables and check every copied
// number, so a table change shows up here instead of as a wrong HUD in game.
const test=require('node:test');
const assert=require('node:assert/strict');
const weapons=require('./weapons1315.cjs');
const {clientAssets}=require('./installed-assets1315.cjs');
const {parseTable}=require('./verify-appearance1315.cjs');

const client=clientAssets();
const items=parseTable(client.read('ClientItemDefinitions.txt'));
const containers=parseTable(client.read('ContainerDefinitions.txt'));
const slotClasses=client.read('LoadoutSlotItemClasses.txt').toString('utf8')
  .split(/\r?\n/).filter(line=>/^\d+\^/.test(line)).map(line=>line.split('^'))
  .filter(fields=>Number(fields[0])===weapons.LOADOUT_ID)
  .reduce((map,fields)=>map.set(Number(fields[1]),(map.get(Number(fields[1]))||new Set()).add(Number(fields[2]))),new Map());

test('every ammunition bulk value matches the installed item definition',()=>{
  for(const [item,bulk] of Object.entries(weapons.AMMO_BULK))
    assert.equal(Number(items.get(Number(item)).BULK),bulk,`ammo ${item}`);
});

test('each container item really grants the capacity the loadout claims',()=>{
  for(const container of weapons.CONTAINERS) {
    const definition=items.get(container.item);
    assert.equal(definition.CODE_FACTORY_NAME,'EquippableContainer',container.name);
    assert.equal(Number(containers.get(Number(definition.PARAM1)).MAX_BULK),container.capacity,container.name);
  }
});

test('every loadout-slotted item belongs to a class its slot accepts',()=>{
  const accepted=(slot,item)=>{
    const classes=slotClasses.get(slot);
    assert.ok(classes,`loadout ${weapons.LOADOUT_ID} has no slot ${slot}`);
    assert.ok(classes.has(Number(items.get(item).ITEM_CLASS)),
      `item ${item} (class ${items.get(item).ITEM_CLASS}) is not allowed in slot ${slot}`);
  };
  for(const {slot,weapon} of weapons.DEFAULT_LOADOUT.slots)accepted(slot,weapons.WEAPONS[weapon].item);
  for(const entry of weapons.GEAR)accepted(entry.slot,entry.item);
  for(const entry of weapons.CONTAINERS)accepted(entry.slot,entry.item);
});

test('a weapon only hangs on an equipment slot its item class is allowed to use',()=>{
  const allowed=new Map();
  for(const line of client.read('EquipSlotItemClasses.txt').toString('utf8').split(/\r?\n/)) {
    if(!/^\d+\^/.test(line))continue;
    const [slot,itemClass]=line.split('^').map(Number);
    allowed.set(slot,(allowed.get(slot)||new Set()).add(itemClass));
  }
  for(const [kind,slots] of Object.entries(weapons.STOW_SLOTS))
    for(const slot of slots) {
      assert.ok(allowed.has(slot),`equipment slot ${slot} accepts nothing`);
      for(const key of Object.keys(weapons.WEAPONS)) {
        const definition=weapons.WEAPONS[key];
        if(definition.stow!==kind)continue;
        assert.ok(allowed.get(slot).has(Number(items.get(definition.item).ITEM_CLASS)),
          `${definition.name} cannot stow in slot ${slot}`);
      }
    }
});

test('the bulk the HUD is told matches the items actually left loose in the inventory',()=>{
  const plan=weapons.plan('5507897539445753685');
  const loose=[...plan.weapons.filter(entry=>!entry.slot),...plan.ammo];
  const expected=loose.reduce((total,entry)=>
    total+Number(items.get(entry.item??entry.definition.item).BULK)*(entry.count??1),0);
  assert.equal(plan.used,expected);
  assert.ok(plan.used<=plan.capacity,'the spawn must fit in the containers it is given');
  // Loadout-slotted weapons are excluded because all four have CONSUMES_BULK_IN_LOADOUT=0.
  for(const key of Object.keys(weapons.WEAPONS))
    assert.equal(items.get(weapons.WEAPONS[key].item).CONSUMES_BULK_IN_LOADOUT,'0',key);
});

test('a loadout that cannot fit its own items is rejected rather than shipped',()=>{
  assert.throws(()=>weapons.plan('1',{...weapons.DEFAULT_LOADOUT,
    containers:[{name:'Tiny',item:1529,slot:25,capacity:10}]}),/bulk/);
});
