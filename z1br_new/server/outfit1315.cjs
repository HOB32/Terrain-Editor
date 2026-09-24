// Gameplay appearance. In the front-end lobby (world mode 4) ClientSkinItemManager applies
// skin collection 1 to the preview character itself, so Equipment only has to carry plain
// models. In a gameplay zone that editor never initialises, so the worn models must be named
// directly in the Equipment attachments or the player renders in default clothing.
//
// Slot ids are from the installed EquipmentSlotDefinitions.txt: 1 Head, 2 Hands, 3 Chest,
// 4 Legs, 5 Feet, 7 RHand, 10 Backpack, 27 Hair, 28 Face, 76/78 stowed weapon holsters.
const path=require('node:path');

// Held and stowed weapon slots are driven by the loadout, not by the wardrobe.
const WEAPON_SLOTS=new Set([7,76,77,78,79,80,81,82,106,107,108,109,110,136]);
const HEAD_SLOT=1;
// Survivor<gender>_Head_Helmet_Motorcycle_Tintable.adr, worn when no head skin is selected.
const DEFAULT_HELMET=Object.freeze({slot:HEAD_SLOT,item:1679,model:'Survivor<gender>_Head_Helmet_Motorcycle_Tintable.adr',alias:'Default'});
const MODEL_PATTERN=/^[A-Za-z0-9_<>]+\.adr$/;

// Most items name their model as `Survivor<gender>_...` and the placeholder is simply filled in.
// Some shipped ones hardcode a gender instead: the stock Pumpkin Mask (item 2748) is
// `Survivormale_Head_Mask_Pumpkin.adr`, so a female character was handed the male mask - and the
// appearance lookup then found nothing, because Models.txt has no female row for that actor, which
// left it untinted. The counterpart actor does exist, so swap to it when it does and keep the
// shipped name when it does not.
function forGender(model,character) {
  const gender=character?.gender===2?'Female':'Male';
  const filled=String(model).replace(/<gender>/gi,gender);
  const swapped=filled.replace(/^Survivor(?:male|female)_/i,`Survivor${gender}_`);
  if(swapped===filled)return filled;
  try{return require('./installed-assets1315.cjs').clientAssets().has(swapped)?swapped:filled;}
  catch{return filled;} // no installed client: unit tests and the load harness
}
// A selection maps a preview prototype to an account skin item; the skin item's output is the
// item definition that carries the model actually worn.
function wearable(catalog,item) {
  const skin=catalog.skinItems.get(item);
  const output=skin&&catalog.definitions.get(skin.output);
  if(!output||!MODEL_PATTERN.test(output.MODEL_NAME||''))return;
  const slot=Number(output.PASSIVE_EQUIP_SLOT_ID);
  if(!Number.isInteger(slot)||slot<=0||WEAPON_SLOTS.has(slot))return;
  return {slot,item:skin.output,model:output.MODEL_NAME,alias:output.TEXTURE_ALIAS||'Default'};
}
// What the character wears is the explicit `worn` record (equip slot -> chosen item), never a
// guess across every prototype that happens to have a saved skin. `selections` stays injectable
// for tests and treats each pair as worn, later pairs winning a shared slot.
function resolve(character,{stateRoot=path.join(__dirname,'state'),catalog,selections,helmet=DEFAULT_HELMET}={}) {
  const loaded=catalog||require('./preview-inventory1315.cjs').loadCatalog();
  const chosen=selections||[...require('./preview-selection1315.cjs').readWorn(character,stateRoot,loaded).values()];
  const bySlot=new Map();
  for(const [,item] of chosen) {
    const worn=wearable(loaded,item);
    if(worn)bySlot.set(worn.slot,worn);
  }
  if(helmet&&!bySlot.has(HEAD_SLOT))bySlot.set(HEAD_SLOT,{...helmet});
  return [...bySlot.values()].sort((a,b)=>a.slot-b.slot)
    .map(worn=>({...worn,model:forGender(worn.model,character)}));
}
// A skinned weapon is its own item definition (AR-15 base 10 -> skin output 4073: same weapon
// definition, class and usually model; the shotgun skin 6602 swaps to the Riot model). Issuing
// the output definition is what carries the skin into gameplay. Keyed by the base item id.
function weaponSkins(character,{stateRoot=path.join(__dirname,'state'),catalog,selections}={}) {
  const loaded=catalog||require('./preview-inventory1315.cjs').loadCatalog();
  const chosen=selections||require('./preview-selection1315.cjs').readSelections(character,stateRoot);
  const result=new Map();
  for(const [prototype,item] of chosen) {
    const skin=loaded.skinItems.get(item),base=loaded.definitions.get(prototype);
    const output=skin&&loaded.definitions.get(skin.output);
    if(!base||!output||base.CODE_FACTORY_NAME!=='Weapon'||output.CODE_FACTORY_NAME!=='Weapon')continue;
    // Only a like-for-like weapon may stand in: same weapon definition and item class.
    if(output.PARAM1!==base.PARAM1||output.ITEM_CLASS!==base.ITEM_CLASS)continue;
    if(!MODEL_PATTERN.test(output.MODEL_NAME||''))continue;
    // The installed item table is the one the customisation screen renders from, and
    // patch-preview-assets already set every weapon row to its old actor (or the skin's own
    // forked model), so it is used as it stands. Rebasing it again by weapon definition threw
    // away forked models (Patriotic AK/AR) and moved skins onto actors their colour records
    // are not keyed on - the gun in the zone then differed from the one chosen in the menu.
    result.set(Number(prototype),{item:Number(skin.output),model:output.MODEL_NAME});
  }
  return result;
}
module.exports={weaponSkins,WEAPON_SLOTS,HEAD_SLOT,DEFAULT_HELMET,forGender,wearable,resolve};
