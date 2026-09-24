const fs=require('node:fs');
const path=require('node:path');
const {Reader,Writer}=require('./login16.cjs');
const {DEFAULT_SKINS}=require('./appearance1315.cjs');
const inventory=require('./preview-inventory1315.cjs');
function parseSelection(data){
  const r=new Reader(data);
  if(r.byte()!==0x9b||r.byte()!==0x32||r.uint32()!==1||r.uint32()!==0)
    throw new Error('Invalid local skin request header');
  const selection={collection:r.uint32(),prototype:r.uint32(),item:r.uint32()};r.end();
  if(selection.collection!==1||!selection.prototype||!selection.item)throw new Error('Invalid skin selection');
  return selection;
}
function acknowledge({collection,prototype,item}){
  // Native reader 0x1411464a0 -> 0x140e2c290.
  return new Writer(0x9b).uint8(0x24).uint32(collection).uint32(prototype)
    .uint64(inventory.ITEM_BASE+BigInt(item)).uint32(item).uint8(0).finish();
}
function filename(character,stateRoot){
  if(!/^\d{1,20}$/.test(String(character?.id)))throw new Error('Invalid preview character');
  return path.join(stateRoot,`preview-outfit-${character.id}.json`);
}
function validate(selection,catalog){
  const skin=catalog.skinItems.get(selection.item),prototype=catalog.definitions.get(selection.prototype);
  const reward=skin&&catalog.definitions.get(skin.output);
  if(!prototype||!reward||prototype.ITEM_CLASS!==reward.ITEM_CLASS||prototype.CATEGORY_ID!==reward.CATEGORY_ID)
    throw new Error('Skin does not belong to the requested preview category');
}
function readSelections(character,stateRoot=path.join(__dirname,'state')){
  const result=new Map(DEFAULT_SKINS),file=filename(character,stateRoot);
  if(!fs.existsSync(file))return [...result];
  if(fs.statSync(file).size>16384)throw new Error('Preview outfit exceeds limit');
  const saved=JSON.parse(fs.readFileSync(file,'utf8'));
  if(saved.version!==1||saved.characterId!==String(character.id)||!Array.isArray(saved.skins)||saved.skins.length>64)
    throw new Error('Invalid saved preview outfit');
  for(const pair of saved.skins){
    if(!Array.isArray(pair)||pair.length!==2||pair.some(n=>!Number.isInteger(n)||n<=0||n>0xffffffff))
      throw new Error('Invalid saved skin');
    result.set(pair[0],pair[1]);
  }
  return [...result];
}
// `skins` holds one chosen skin per PROTOTYPE, and several prototypes share a body slot (beanie
// and helmet are both Head; three kinds of shoe are all Feet). That alone cannot say what the
// character is wearing, so `worn` records it explicitly: equip slot -> [prototype, item], set by
// the most recent pick for that slot. Lobby and gameplay both dress from `worn`.
function readSaved(character,stateRoot) {
  const file=filename(character,stateRoot);
  if(!fs.existsSync(file)||fs.statSync(file).size>16384)return;
  try{const saved=JSON.parse(fs.readFileSync(file,'utf8'));
    return saved.version===1&&saved.characterId===String(character.id)?saved:undefined;}catch{return;}
}
function validPair(pair){return Array.isArray(pair)&&pair.length===2&&pair.every(n=>Number.isInteger(n)&&n>0&&n<=0xffffffff);}
function readWorn(character,stateRoot=path.join(__dirname,'state'),catalog=inventory.loadCatalog()) {
  const saved=readSaved(character,stateRoot),worn=new Map();
  if(saved&&saved.worn&&typeof saved.worn==='object') {
    for(const [slot,pair] of Object.entries(saved.worn))
      if(/^\d{1,3}$/.test(slot)&&validPair(pair))worn.set(Number(slot),pair);
    return worn;
  }
  // Older files have no `worn`. Seeded defaults say nothing about intent, so only explicit picks
  // count, and the latest pick for a slot wins. Re-picking in the menu makes it exact.
  const defaults=new Map(DEFAULT_SKINS),{wearable}=require('./outfit1315.cjs');
  for(const pair of saved?.skins||[]) {
    if(!validPair(pair)||defaults.get(pair[0])===pair[1])continue;
    const item=wearable(catalog,pair[1]);
    if(item)worn.set(item.slot,pair);
  }
  return worn;
}
// The editor previews a random prototype when several compete for a slot. Handing it only the
// worn prototype per slot (plus everything that is not clothing) leaves nothing to randomise, so
// the lobby shows exactly the character that spawns.
function wornSelections(character,stateRoot=path.join(__dirname,'state'),catalog=inventory.loadCatalog()) {
  const worn=readWorn(character,stateRoot,catalog),{wearable}=require('./outfit1315.cjs');
  return readSelections(character,stateRoot).filter(([prototype,item])=>{
    const clothing=wearable(catalog,item);
    return !clothing||worn.get(clothing.slot)?.[0]===prototype;
  });
}
function saveSelection(character,selection,{stateRoot=path.join(__dirname,'state'),catalog=inventory.loadCatalog()}={}){
  validate(selection,catalog);
  const skins=new Map(readSelections(character,stateRoot));
  skins.delete(selection.prototype);skins.set(selection.prototype,selection.item);
  const worn=readWorn(character,stateRoot,catalog);
  const clothing=require('./outfit1315.cjs').wearable(catalog,selection.item);
  if(clothing)worn.set(clothing.slot,[selection.prototype,selection.item]);
  const file=filename(character,stateRoot),temporary=file+'.tmp';
  fs.mkdirSync(stateRoot,{recursive:true});
  fs.writeFileSync(temporary,JSON.stringify({version:1,characterId:String(character.id),skins:[...skins],
    worn:Object.fromEntries(worn)},null,2)+'\n');
  fs.renameSync(temporary,file);
  return acknowledge(selection);
}
module.exports={parseSelection,acknowledge,readSelections,readWorn,wornSelections,saveSelection,validate};
