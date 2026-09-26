const test=require('node:test');
const assert=require('node:assert');
const identity=require('./identity1315.cjs');
const {starterAttachments}=require('./equipment1315.cjs');
const {verify}=require('./verify-appearance1315.cjs');

test('locale key hash matches the reference implementation on tails of every length',()=>{
  // Values produced by z1br-tools/localization.py, which is what built the installed labels.
  const expected={'Global.Text.13126':2031300354,'Global.Text.1':1783432655,
    'Global.Text.999999999':2899236500,'':3175731469,'abc':622741395,'Global.Text.14435':1543896509};
  for(const [text,hash] of Object.entries(expected))assert.equal(identity.lookup2(text),hash,text);
});

test('hair label names the actor, and a style with no actor is bald rather than an error',()=>{
  assert.equal(identity.hairActor('Female Short Bun'),'SurvivorFemale_Hair_ShortBun.adr');
  assert.equal(identity.hairActor('Male Medium Messy'),'SurvivorMale_Hair_MediumMessy.adr');
  assert.equal(identity.hairActor('Male Bald'),'SurvivorMale_Hair_Bald.adr');
  for(const value of ['',undefined,'Bun','Female'])assert.equal(identity.hairActor(value),undefined);
});

test('every installed hair mapping resolves to a model this client has, except bald',()=>{
  const styles=identity.hairStyles();
  assert.equal(styles.size,8);
  for(const style of styles.values()) {
    assert.ok([1,2].includes(style.gender),`hair ${style.id} has no gender`);
    assert.ok(style.resolved,`hair ${style.id} (${style.label}) produced no actor name`);
    if(/bald/i.test(style.label))assert.equal(style.model,undefined);
    else assert.ok(style.model,`hair ${style.id} (${style.label}) has no model in this client`);
  }
});

test('head comes from the installed table for all eight faces and never resolves to nothing',()=>{
  for(let headId=1;headId<=8;headId++) {
    const gender=headId%2?1:2;
    const actor=identity.headActor({headId,gender});
    assert.match(actor,/^Survivor(Male|Female)_Head_0\d\.adr$/);
    assert.ok(actor.startsWith(gender===2?'SurvivorFemale':'SurvivorMale'),`head ${headId} is the wrong gender`);
  }
  // A head id that belongs to the other gender, or to nothing, still yields this gender's face.
  assert.ok(identity.headActor({headId:1,gender:2}).startsWith('SurvivorFemale'));
  assert.ok(identity.headActor({headId:9999,gender:1}).startsWith('SurvivorMale'));
});

test('the starter body wears the hair the player chose, for both genders',()=>{
  const hair=character=>starterAttachments(character).find(item=>item.slot===27)?.model;
  assert.equal(hair({gender:2,hairId:2}),'SurvivorFemale_Hair_ShortBun.adr');
  assert.equal(hair({gender:2,hairId:6}),'SurvivorFemale_Hair_Afro.adr');
  assert.equal(hair({gender:1,hairId:1}),'SurvivorMale_Hair_MediumMessy.adr');
  assert.equal(hair({gender:1,hairId:5}),undefined,'Male Bald must contribute no hair slot');
  // A character saved before hair was recorded still gets this gender's first style, so a male
  // character is not silently bald.
  assert.ok(hair({gender:1}).startsWith('SurvivorMale_Hair_'));
  assert.ok(hair({gender:2}).startsWith('SurvivorFemale_Hair_'));
});

test('the saved character resolves to assets this client has, identically in both modes',()=>{
  const result=verify();
  for(const entry of [...result.body,...result.held])
    assert.deepEqual(entry.problems,[],`${entry.slot}:${entry.model}`);
  assert.deepEqual(result.face.problems,[]);
  assert.equal(result.consistent,true);
  assert.equal(result.problems,0);
  // The wardrobe is worn over the base body, so the body's own slots survive underneath it.
  const slots=result.body.map(entry=>entry.slot);
  for(const required of [1,3,4,5,27])assert.ok(slots.includes(required),`missing slot ${required}`);
  assert.equal(new Set(slots).size,slots.length);
});

test('the lobby and gameplay Equipment packets dress the identical body',()=>{
  const character=JSON.parse(require('node:fs')
    .readFileSync(require('node:path').join(__dirname,'state','characters16.json'),'utf8')).characters[0];
  const outfit=require('./outfit1315.cjs');
  const {equipment}=require('./equipment1315.cjs');
  const weapons=require('./weapons1315.cjs');
  // Lobby: no weapon in hand. Gameplay: the spawn loadout's current weapon in slot 7.
  const lobby=equipment(character,undefined,outfit.resolve(character));
  const combat=weapons.packets(character).find(([name])=>name==='Equipment')[1];
  // Gameplay adds the held weapon and the holstered ones; the body underneath must be the same.
  // Re-dress gameplay with no weapons at all and it has to match the lobby byte for byte, so no
  // mode can quietly put a different body on screen.
  const skins=outfit.weaponSkins(character);
  const plan=weapons.plan(character.id,weapons.DEFAULT_LOADOUT,skins);
  const bare=weapons.handPackets(character,{id:plan.id,weapons:[],gear:plan.gear,
    containers:plan.containers,held:undefined,current:plan.current})
    .find(([name])=>name==='Equipment')[1];
  assert.deepEqual(bare,lobby);
  assert.ok(combat.length>lobby.length,'the gameplay packet should add the weapons, not replace the body');
});

test('every attachment carries the shader group that colours it',()=>{
  // The sixth u32 of the attachment record (struct +0x194) is the SHADER_PARAMETER_GROUP_ID.
  // Sending 0 draws the mesh with no parameters - white clothing, black helmet - and the client
  // has no fallback lookup from the item id when the record-id list is empty, so this field is
  // the only source.
  const {Reader}=require('./login16.cjs');
  const character=JSON.parse(require('node:fs')
    .readFileSync(require('node:path').join(__dirname,'state','characters16.json'),'utf8')).characters[0];
  const packet=require('./weapons1315.cjs').packets(character).find(([name])=>name==='Equipment')[1];
  const reader=new Reader(packet);
  reader.byte();reader.byte();reader.uint32();reader.take(8);reader.uint32();reader.string();reader.string();
  const count=reader.uint32();
  for(let index=0;index<count;index++){reader.uint32();reader.uint32();reader.take(8);reader.string();reader.string();}
  assert.equal(reader.uint32(),count);
  const attachments=[];
  for(let index=0;index<count;index++) {
    const model=reader.string();reader.string();reader.string();reader.string();
    const fields=Array.from({length:6},()=>reader.uint32());
    assert.equal(reader.uint32(),0,'the appearance record-id list is deliberately empty');
    reader.byte();
    attachments.push({model,slot:fields[3],item:fields[4],group:fields[5]});
  }
  reader.byte();reader.end();
  for(const attachment of attachments)
    assert.notEqual(attachment.group,0,`${attachment.slot}:${attachment.model} has no shader group`);
  // The weapon in hand and the holstered ones are coloured too, or a skinned gun renders bare.
  const held=attachments.find(entry=>entry.slot===7);
  // A stock actor, or a skin's own model copy (Skin_<id>_Hub_...) when the equipped skin is a fix.
  assert.ok(held&&/^(Weapons?_|Skin_[0-9a-f]+_Hub_)/.test(held.model));
  assert.ok(attachments.some(entry=>[76,77,80].includes(entry.slot)));
});

test('a group lookup degrades to 0 rather than inventing one',()=>{
  const groups=require('./appearance-groups1315.cjs');
  assert.equal(groups.groupFor({model:'',gender:2}),0);
  assert.equal(groups.groupFor({model:'NoSuchActor_Nowhere.adr',gender:2}),0);
  // Weapons are GENDER 0 in Models.txt, so the lookup has to fall back past the character gender.
  assert.notEqual(groups.groupFor({item:4073,model:'Weapons_AR15_3P.adr',gender:2}),0);
});

test('a shipped item that hardcodes one gender still dresses this character',()=>{
  // The stock Pumpkin Mask (item 2748) ships as `Survivormale_Head_Mask_Pumpkin.adr` with no
  // <gender> placeholder, so a female character was handed the male mask - and because Models.txt
  // has no female row for that actor, the appearance lookup found nothing and it rendered
  // untinted. The counterpart actor exists, so it is used.
  const outfit=require('./outfit1315.cjs');
  const groups=require('./appearance-groups1315.cjs');
  const hardcoded='Survivormale_Head_Mask_Pumpkin.adr';
  assert.equal(outfit.forGender(hardcoded,{gender:2}),'SurvivorFemale_Head_Mask_Pumpkin.adr');
  assert.equal(outfit.forGender(hardcoded,{gender:1}),'SurvivorMale_Head_Mask_Pumpkin.adr');
  // The placeholder form is untouched, and an actor with no counterpart keeps its shipped name.
  assert.equal(outfit.forGender('Survivor<gender>_Chest_Hoodie_Up_Tintable.adr',{gender:2}),
    'SurvivorFemale_Chest_Hoodie_Up_Tintable.adr');
  assert.equal(outfit.forGender('Survivormale_Not_A_Real_Actor.adr',{gender:2}),
    'Survivormale_Not_A_Real_Actor.adr');
  // The whole point: the corrected actor has an appearance group, the hardcoded one does not.
  assert.notEqual(groups.groupFor({item:2748,model:'SurvivorFemale_Head_Mask_Pumpkin.adr',gender:2}),0);
  assert.equal(groups.groupFor({item:2748,model:'Survivormale_Head_Mask_Pumpkin.adr',gender:2}),0);
});
test('an attachment carries its skin animation in the 2016 effectId position (third u32)',()=>{
  // ClientProtocol_1080 attachmentSchema: tintId, compositeEffectId, effectId, then slot; 1315
  // appends item and group. The zone never reads the menu's conversion table, so this field is
  // the only way a skin's material effect (e.g. Rainbow Unicorn 1122) reaches the game world.
  const {equipment}=require('./equipment1315.cjs');
  const packet=equipment({id:'1',gender:1},undefined,[{slot:40,model:'Z_Test_Effect.adr',item:4886,group:7,effect:1122}]);
  const name=Buffer.from('Z_Test_Effect.adr');
  let at=packet.lastIndexOf(name)+name.length;
  for(let i=0;i<3;i++)at+=4+packet.readUInt32LE(at);          // textureAlias, tintAlias, decalAlias
  assert.deepStrictEqual([0,1,2,3,4,5].map(i=>packet.readUInt32LE(at+i*4)),[0,0,1122,40,4886,7]);
});
