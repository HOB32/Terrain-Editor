const {Writer}=require('./login16.cjs');
const {readTable}=require('./client-table1315.cjs');
const ITEM_BASE=0x7100000000000000n;
let catalog;
function loadCatalog(){
  if(catalog)return catalog;
  const definitions=readTable('ClientItemDefinitions'),conversions=readTable('AcctItemConversions');
  const skinItems=new Map();
  for(const record of conversions.values()){
    const id=Number(record.ACCOUNT_ITEM_ID),output=Number(record.REWARD_ITEM_ID);
    const item=definitions.get(id),reward=definitions.get(output);
    // Local cosmetic recipes only; do not grant currency, crates, or paid services.
    if(item?.CODE_FACTORY_NAME==='AccountRecipe'&&reward&&
       (Number(reward.PASSIVE_EQUIP_SLOT_ID)>0||Number(reward.ACTIVE_EQUIP_SLOT_ID)>0))
      skinItems.set(id,Object.freeze({id,output,instance:ITEM_BASE+BigInt(id),model:reward.MODEL_NAME}));
  }
  if(!skinItems.size||skinItems.size>10000)throw new Error('Invalid installed skin catalog');
  catalog={definitions,skinItems};return catalog;
}
let builtManager;
function manager(items){
  if(items)return buildManager(items);
  return builtManager||(builtManager=buildManager(loadCatalog().skinItems.values()));
}
function buildManager(items){
  const records=[...items];
  if(!records.length||records.length>10000)throw new Error('Invalid local preview inventory');
  const ids=new Set(),w=new Writer(0x9b).uint8(0x11).uint32(records.length);
  for(const {id} of records){
    if(!Number.isSafeInteger(id)||id<=0||id>0xffffffff||ids.has(id))throw new Error('Invalid skin ID');
    ids.add(id);const instance=ITEM_BASE+BigInt(id);
    // Native 0x140e3e060 map key; 0x140e101c0 instance, definition, unknown, count.
    w.uint64(instance).uint64(instance).uint32(id).uint32(0).uint32(1);
  }
  // Native 0x140e102c0 also reads the new-item and auxiliary maps.
  return w.uint32(0).uint32(0).finish();
}
module.exports={ITEM_BASE,loadCatalog,manager};
