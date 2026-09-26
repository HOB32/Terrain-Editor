const {Writer}=require('./login16.cjs');
// The body the wardrobe is worn over. Clothing here is a floor the saved outfit overwrites; hair
// is not, because hair is part of who the character is. It comes from the hairId chosen at
// creation, resolved through the installed HairMappings, so the same head of hair appears in the
// lobby and in a gameplay zone. A style with no model (Male Bald) contributes no slot 27, and a
// character created before hair was recorded falls back to that gender's first mapping rather
// than to a fixed style - which is also why a male character is no longer bald by accident.
function hairAttachment(character) {
  try {
    const identity=require('./identity1315.cjs');
    const chosen=identity.hairModel(character);
    if(chosen)return chosen;
    if(character.hairId!==undefined)return undefined; // an explicit choice that has no model
    const gender=character.gender===2?2:1;
    for(const style of identity.hairStyles().values())
      if(style.gender===gender&&style.model)return style.model;
  } catch {/* no installed client (unit tests, load harness): fall through to the default */}
  return character.gender===2?'SurvivorFemale_Hair_ShortBun.adr':'SurvivorMale_Hair_ShortMessy.adr';
}
// Starter models from this client's Models.txt. These are local preview assets.
function starterAttachments(character) {
  const gender=character.gender===2?'Female':'Male';
  const models=[[3,'Chest_Shirt_TintTshirt'],[4,'Legs_Pants_Slacks'],[5,'Feet_CombatBoots']]
    .map(([slot,model])=>({slot,model:`Survivor${gender}_${model}.adr`}));
  const hair=hairAttachment(character);
  return hair?[...models,{slot:27,model:hair}]:models;
}
function writeAttachment(w,{slot,model,item=0,group=0,effect=0}) {
  // BR1315 0x140e140a0: four strings, SIX uint32s, a list of appearance record ids, flag.
  //
  // The sixth u32 (struct +0x194) is the SHADER_PARAMETER_GROUP_ID, and it is what colours the
  // model. Sending 0 draws the mesh with no parameters at all - that was the white clothing and
  // the black helmet. Verified: 0x141082b06 takes the group from a resolved appearance record,
  // and the empty-list path at 0x141082b64 loads +0x194 into the same argument of the same call.
  // There is no fallback lookup from the item id, so this field is the only source when the list
  // is empty.
  //
  // The trailing list is a std::set<uint32> of dynamic-appearance record ids (reader 0x140e33170:
  // u32 count then bare u32s, no per-element struct). Left empty on purpose: with it empty the
  // client uses the model name and group we send, which keeps the server in control of which
  // actor is worn - a forked custom skin depends on that.
  //
  // The first three u32s follow ClientProtocol_1080's attachmentSchema - tintId, compositeEffectId,
  // effectId - which 1315 keeps in front of slot/item and extends with the group. effectId is the
  // model's material effect: h1emu sends the item's EFFECT_ID there, and the 2016 data uses it for
  // the animated weapon skins (Infernal shotgun 16, Golden sniper 21, Bliss 1362, Blizzard 1364).
  // It carries a skin's animation into the zone, where the menu's conversion table is not read.
  w.string(model).string('Default').string('Default').string('#');
  for(const value of [0,0,effect,slot,item,group])w.uint32(value);
  w.uint32(0).byte(false);
}
function equipment(character,held,worn) {
  if(!character||!/^\d+$/.test(String(character.id)))throw new Error('Missing local character');
  // `worn` names the models directly, which is how a gameplay zone dresses the player; the
  // lobby leaves it out because the skin editor applies the collection to the preview itself.
  // The wardrobe overlays the base body rather than replacing it, so slots it does not cover
  // (hair above all) keep their starter model instead of vanishing.
  const bySlot=new Map(starterAttachments(character).map(item=>[item.slot,item]));
  for(const item of worn||[])bySlot.set(item.slot,{...item});
  const body=[...bySlot.values()].sort((a,b)=>a.slot-b.slot);
  // A held weapon is equipment slot 7 (RHand) bound to the inventory item's GUID; native
  // GetEquippedItem 0x1411e3840 resolves profile -> slot 7 -> GUID -> inventory item.
  if(held)body.push({slot:held.slot,model:held.model,item:held.item,guid:held.guid});
  // Every attachment then gets the shader parameter group the client's own appearance data
  // records for it; without one the model is drawn untinted.
  const attachments=require('./appearance-groups1315.cjs').dress(body,character);
  // Equipment family uses a byte subtype (unlike the static-view family).
  const w=new Writer(0x84).uint8(1).uint32(character.profileId??270).uint64(character.id)
    .uint32(0).string('Default').string('#').uint32(attachments.length);
  // Native readiness 0x1410ee310 requires a nonempty slot map. Attachments
  // alone load models but leave the local player's loading hide flag set.
  // Stable preview item IDs keep the derived GUID map one-to-one with slots.
  for(const {slot,guid} of attachments)
    w.uint32(slot).uint32(slot).uint64(guid??0x7000000000000000n+BigInt(slot)).string('Default').string('#');
  w.uint32(attachments.length);
  for(const attachment of attachments)writeAttachment(w,attachment);
  return w.byte(true).finish();
}
module.exports={starterAttachments,hairAttachment,writeAttachment,equipment};
