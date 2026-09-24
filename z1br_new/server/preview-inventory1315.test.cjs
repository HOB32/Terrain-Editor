const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const os=require('node:os');
const {Reader,Writer}=require('./login16.cjs');
const inventory=require('./preview-inventory1315.cjs');
const selection=require('./preview-selection1315.cjs');
const {parseTable}=require('./client-table1315.cjs');
test('local cosmetic inventory preserves unique instance IDs and quantities in native map layout',()=>{
  const r=new Reader(inventory.manager([{id:1821},{id:3262}]));
  assert.equal(r.byte(),0x9b);assert.equal(r.byte(),0x11);assert.equal(r.uint32(),2);
  for(const id of [1821,3262]){
    const key=r.take(8).readBigUInt64LE(),instance=r.take(8).readBigUInt64LE();
    assert.equal(key,instance);assert.equal(key,inventory.ITEM_BASE+BigInt(id));
    assert.equal(r.uint32(),id);assert.equal(r.uint32(),0);assert.equal(r.uint32(),1);
  }
  assert.equal(r.uint32(),0);assert.equal(r.uint32(),0);r.end();
  for(const ids of [[{id:1},{id:1}],[{id:-1}],[{id:NaN}],[]])assert.throws(()=>inventory.manager(ids));
});
test('skin equip validates category, saves the same character and returns the native acknowledgement',()=>{
  const stateRoot=fs.mkdtempSync(path.join(os.tmpdir(),'z1br-outfit-'));
  try{
    const catalog={definitions:new Map([[2109,{ITEM_CLASS:'legs',CATEGORY_ID:'3'}],[2064,{ITEM_CLASS:'legs',CATEGORY_ID:'3'}],
      [3250,{ITEM_CLASS:'chest',CATEGORY_ID:'1'}]]),skinItems:new Map([[1821,{id:1821,output:2064}]])};
    const packet=new Writer(0x9b).uint8(0x32).uint32(1).uint32(0).uint32(1).uint32(2109).uint32(1821).finish();
    const character={id:'123456789'},s=selection.parseSelection(packet);
    for(const data of [packet.subarray(0,20),Buffer.concat([packet,Buffer.from([1])])])assert.throws(()=>selection.parseSelection(data));
    assert.throws(()=>selection.saveSelection(character,{...s,prototype:3250},{catalog,stateRoot}));
    assert.equal(fs.readdirSync(stateRoot).length,0);
    const r=new Reader(selection.saveSelection(character,s,{catalog,stateRoot}));
    assert.equal(r.byte(),0x9b);assert.equal(r.byte(),0x24);assert.equal(r.uint32(),1);assert.equal(r.uint32(),2109);
    assert.equal(r.take(8).readBigUInt64LE(),inventory.ITEM_BASE+1821n);assert.equal(r.uint32(),1821);assert.equal(r.byte(),0);r.end();
    assert.equal(new Map(selection.readSelections(character,stateRoot)).get(2109),1821);
    assert.equal(JSON.parse(fs.readFileSync(path.join(stateRoot,'preview-outfit-123456789.json'))).characterId,character.id);
    assert.throws(()=>selection.readSelections({id:'../bad'},stateRoot));
  }finally{fs.rmSync(stateRoot,{recursive:true,force:true});}
});
test('installed table parsing rejects malformed rows and duplicate definitions',()=>{
  assert.equal(parseTable('#*ID^MODEL_NAME^\n1^Model.adr^\n').get(1).MODEL_NAME,'Model.adr');
  for(const text of ['#*WRONG^\n1^\n','#*ID^NAME^\n1^\n','#*ID^NAME^\n1^a^\n1^b^\n'])
    assert.throws(()=>parseTable(text));
});
