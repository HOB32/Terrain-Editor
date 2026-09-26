// Which shader parameter group dresses a worn model.
//
// The Equipment attachment record ends with six u32s, and the last one (struct +0x194) is the
// SHADER_PARAMETER_GROUP_ID. The server was sending 0, which is a real group id meaning "no
// parameters" - so in a gameplay zone the mesh is drawn untinted. That is the white clothing and
// the black helmet: correct geometry, correct normals, no colour.
//
// Why the lobby looked right: in world mode 4 the client skips attachments entirely and dresses
// the preview from skin item collection 1, which carries appearance separately.
//
// Verified in the client (see PROTOCOL-NOTES): at 0x141082b06 the resolved path loads the group
// from the appearance record's +0x14; the empty-list path at 0x141082b64 loads attachment +0x194
// into the same argument slot of the same call. There is no fallback lookup from the item id - if
// the attachment's record-id list is empty, +0x194 is used verbatim.
//
// The group for a worn thing is the one dynamic-appearance.bin already records for
// (itemId, modelId, gender), which is exactly what verify-appearance1315.cjs reports per slot.
const path=require('node:path');

let cache;
function load(clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client')) {
  const root=path.resolve(clientRoot);
  if(cache&&cache.root===root)return cache;
  const {parseTable,readAppearance,appearanceFile}=require('./verify-appearance1315.cjs');
  const client=require('./installed-assets1315.cjs').clientAssets(root);
  const models=parseTable(client.read('Models.txt'));
  // Model actor name (lowercased) + gender -> model id.
  const byActor=new Map();
  for(const [id,row] of models)
    byActor.set(`${row.MODEL_FILE_NAME.toLowerCase()}|${Number(row.GENDER)}`,id);
  const {records}=readAppearance(appearanceFile(root));
  // Exact (item, model, gender), and a model-only index for the base body, whose attachments
  // carry no item of their own.
  const exact=new Map(),byItem=new Map(),byModel=new Map();
  for(const record of records) {
    exact.set(`${record.item}|${record.model}|${record.gender}`,record.group);
    const itemKey=`${record.item}|${record.gender}`;
    if(!byItem.has(itemKey))byItem.set(itemKey,record.group);
    const key=`${record.model}|${record.gender}`;
    if(!byModel.has(key))byModel.set(key,record.group);
  }
  // A skin's animation: the menu reads it from the conversion that grants the item
  // (AcctItemConversions.REWARD_ITEM_MATERIAL_EFFECT_ID). The zone never sees that table, so the
  // server sends it with the attachment instead (see effectFor).
  const effects=new Map();
  for(const [,row] of parseTable(client.read('AcctItemConversions.txt'))) {
    const item=Number(row.REWARD_ITEM_ID),effect=Number(row.REWARD_ITEM_MATERIAL_EFFECT_ID);
    if(item&&effect&&!effects.has(item))effects.set(item,effect);
  }
  cache={root,byActor,exact,byItem,byModel,effects};
  return cache;
}

// The material effect (ActorModelMaterialDefinitions id) an item plays - the Rainbow Unicorn's
// rainbow, the Lightning Magnum's sheen - or 0. Z1BR_ZONE_SKIN_EFFECTS=0 turns zone animations off.
function effectFor(item,clientRoot) {
  if(!item||process.env.Z1BR_ZONE_SKIN_EFFECTS==='0')return 0;
  try {return load(clientRoot).effects.get(Number(item))||0;}
  catch {return 0;} // no installed client: unit tests and the load harness
}

// 0 means "no group", which is also what the client understands, so an unknown lookup degrades to
// exactly the behaviour we had before rather than to something invented.
// Weapons, props and anything else that is not a body part are GENDER 0 in Models.txt, and an
// appearance record may likewise be recorded against gender 0 meaning "any". So each lookup tries
// the character's gender first and then 0, for the actor and for the record independently.
function groupFor({item=0,model,gender=1},clientRoot) {
  if(!model)return 0;
  try {
    const {byActor,exact,byItem,byModel}=load(clientRoot);
    const wanted=gender===2?2:1;
    const name=String(model).toLowerCase();
    const modelId=byActor.get(`${name}|${wanted}`)??byActor.get(`${name}|0`);
    if(modelId===undefined)return 0;
    // The item's own record first, then any record of that item (its colours on another actor),
    // and only then whatever item happens to be first on the model. That last guess used to come
    // first for a skin with no record on the actor sent, so a Magnum skin wore the Lightning
    // Magnum's group.
    const tiers=[key=>exact.get(`${item}|${modelId}|${key}`),key=>item?byItem.get(`${item}|${key}`):undefined,
      key=>byModel.get(`${modelId}|${key}`)];
    for(const tier of tiers)
      for(const key of [wanted,0]) {
        const group=tier(key);
        if(group)return group;
      }
    return 0;
  } catch {return 0;} // no installed client: unit tests and the load harness
}

// Fill in the group (and the item's animation) for a list of attachments that already name a model.
function dress(attachments,character,clientRoot) {
  const gender=character?.gender===2?2:1;
  return attachments.map(attachment=>({...attachment,
    group:attachment.group!==undefined?attachment.group:groupFor({item:attachment.item,model:attachment.model,gender},clientRoot),
    effect:attachment.effect!==undefined?attachment.effect:effectFor(attachment.item,clientRoot)}));
}

module.exports={load,groupFor,effectFor,dress,reset:()=>{cache=undefined;}};
