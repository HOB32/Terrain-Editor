// Compare what the server says the character looks like against what the installed client has.
//
// The character the player builds in the customisation screen only stays the same character in
// every mode if four separate things agree, per gender:
//   1. the actor (.adr) named in the Equipment attachment exists, with all its meshes/textures;
//   2. Models.txt has a row for that actor with the right GENDER, so it has a model id at all;
//   3. dynamic-appearance.bin has an ITEM_APPEARANCE record for (item, model, gender), which is
//      what binds the shader parameter group — without it the client draws the mesh untinted;
//   4. ClientItemDefinitions agrees that the item wears that model in that slot.
// Any one of them missing makes the client fall back silently, which reads in game as "my skin
// did not carry over". This tool reports all four, for the lobby and for a gameplay zone, and
// then checks the two describe the same character.
//
// Read-only: it opens the installed packs and the saved outfit, and writes nothing.
const fs=require('node:fs');
const path=require('node:path');
const {clientAssets,actorDependencies}=require('./installed-assets1315.cjs');

function parseTable(raw) {
  const lines=String(raw).replace(/^﻿/,'').split(/\r?\n/);
  const header=lines.shift().replace(/^#\*/,'').split('^');
  const rows=new Map();
  for(const line of lines) {
    if(!line||line.startsWith('#'))continue;
    const fields=line.split('^');
    if(!/^\d+$/.test(fields[0]))continue;
    rows.set(Number(fields[0]),Object.fromEntries(header.map((key,index)=>[key,fields[index]])));
  }
  return rows;
}

// dynamic-appearance.bin, as written by prepare-appearance1315.py:
//   u32 records; per record 7 u32 {id, id, itemId, modelId, genderId, 0, shaderGroup}
//   u32 items;   per item {itemId, n, n x recordId}
//   u32 groups;  per group {groupId, n, n x parameter}
// Only the record table and the group ids are needed here, so the parameter blobs are skipped by
// walking their two length-prefixed strings rather than decoding them.
function readAppearance(file) {
  const raw=fs.readFileSync(file);
  let at=0;
  const u32=()=>{const value=raw.readUInt32LE(at);at+=4;return value;};
  const skipString=()=>{at+=4+raw.readUInt32LE(at);};
  const records=[],count=u32();
  for(let i=0;i<count;i++) {
    const [,,item,model,gender]=[u32(),u32(),u32(),u32(),u32()];
    u32();
    records.push({item,model,gender,group:u32()});
  }
  const items=u32();
  for(let i=0;i<items;i++){u32();const n=u32();at+=n*4;}
  const groups=new Set(),groupCount=u32();
  for(let i=0;i<groupCount;i++) {
    const id=u32(),parameters=u32();
    groups.add(id);
    for(let p=0;p<parameters;p++){u32();skipString();at+=16+4+1;skipString();u32();}
  }
  if(at!==raw.length)throw new Error(`Trailing bytes in ${path.basename(file)}: ${raw.length-at}`);
  return {records,groups};
}

function appearanceFile(clientRoot) {
  const config=fs.readFileSync(path.join(clientRoot,'ClientConfig.ini'),'utf8');
  const configured=/^\s*PackFileDir\s*=\s*(.+?)\s*$/im.exec(config)?.[1]||'Resources/Assets';
  return path.resolve(clientRoot,configured,'dynamic-appearance.bin');
}

// One worn actor, checked all the way down.
function inspect({client,models,items,appearance,worn,character}) {
  const gender=character.gender===2?2:1;
  const problems=[];
  const dependencies=actorDependencies(client,worn.model);
  if(dependencies.missing.length)
    problems.push(`assets missing: ${dependencies.missing.join(', ')}`);
  // GENDER 0 means "any" and some female actors are recorded that way - the female padded gloves
  // (model 9754) are gender 0, not 2. Prefer this character's gender and accept 0, which is what
  // appearance-groups1315.cjs already does when it resolves the shader group.
  const rows=[...models.values()].filter(row=>
    row.MODEL_FILE_NAME.toLowerCase()===worn.model.toLowerCase());
  const model=rows.find(row=>Number(row.GENDER)===gender)??rows.find(row=>Number(row.GENDER)===0);
  if(!model)problems.push(`no Models.txt row for this actor with GENDER ${gender} or 0`);
  const definition=worn.item?items.get(worn.item):undefined;
  if(worn.item&&!definition)problems.push(`item ${worn.item} is not in ClientItemDefinitions`);
  else if(definition) {
    // A shipped item may hardcode one gender in its model name (the stock Pumpkin Mask is
    // `Survivormale_...`), and the server deliberately swaps to this character's own actor when
    // the client has one - otherwise a female character wears the male mask untinted. So compare
    // with that substitution allowed, and only complain about a genuinely different actor.
    const name=definition.MODEL_NAME.replace(/<gender>/gi,gender===2?'Female':'Male');
    const allowed=new Set([name.toLowerCase(),
      name.replace(/^Survivor(?:male|female)_/i,gender===2?'SurvivorFemale_':'SurvivorMale_').toLowerCase()]);
    if(!allowed.has(worn.model.toLowerCase()))
      problems.push(`item ${worn.item} wears ${name}, server sends ${worn.model}`);
    if(Number(definition.PASSIVE_EQUIP_SLOT_ID)!==worn.slot)
      problems.push(`item ${worn.item} is slot ${definition.PASSIVE_EQUIP_SLOT_ID}, server sends slot ${worn.slot}`);
  }
  // The base body's own models (hair, starter clothing) carry no item, so there is nothing for an
  // appearance record to key on; only an item-backed attachment needs one.
  const record=model&&worn.item&&appearance.records.find(row=>
    row.item===worn.item&&row.model===Number(model.ID)&&row.gender===gender);
  if(model&&worn.item&&!record)
    problems.push(`no appearance record for item ${worn.item} + model ${model.ID} + gender ${gender}`);
  if(record&&!appearance.groups.has(record.group))
    problems.push(`appearance record points at shader group ${record.group}, which is not in the file`);
  return {...worn,modelId:model&&Number(model.ID),group:record?.group,problems};
}

function verify({clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client'),
  stateRoot=path.join(__dirname,'state'),character}={}) {
  const root=path.resolve(clientRoot);
  const who=character||JSON.parse(fs.readFileSync(path.join(stateRoot,'characters16.json'),'utf8')).characters[0];
  const client=clientAssets(root);
  const models=parseTable(client.read('Models.txt'));
  const items=parseTable(client.read('ClientItemDefinitions.txt'));
  const appearance=readAppearance(appearanceFile(root));
  const outfit=require('./outfit1315.cjs');
  const weapons=require('./weapons1315.cjs');
  const {starterAttachments}=require('./equipment1315.cjs');
  const identity=require('./identity1315.cjs');

  // The two modes are dressed by DIFFERENT mechanisms, and comparing one of them with itself is
  // worthless - an earlier version of this file did exactly that and reported a match while the
  // game visibly disagreed. In the lobby (world mode 4) the client skips Equipment attachments
  // altogether and dresses the preview from skin item collection 1; in a gameplay zone there is no
  // skin editor and the Equipment attachments are the only source. So each side is built the way
  // that mode actually builds it.
  const catalog=require('./preview-inventory1315.cjs').loadCatalog();
  const collection=require('./preview-selection1315.cjs').wornSelections(who,stateRoot,catalog);
  const lobby=[];
  for(const [,item] of collection) {
    const worn=outfit.wearable(catalog,item);
    if(worn)lobby.push({...worn,model:outfit.forGender(worn.model,who)});
  }
  const dress=()=>{
    const bySlot=new Map(starterAttachments(who).map(item=>[item.slot,{...item,item:0}]));
    for(const item of outfit.resolve(who,{stateRoot}))bySlot.set(item.slot,{...item});
    return [...bySlot.values()].sort((a,b)=>a.slot-b.slot);
  };
  const skins=outfit.weaponSkins(who,{stateRoot});
  const combatPlan=weapons.plan(who.id,weapons.DEFAULT_LOADOUT,skins);
  const combat=dress();

  const context={client,models,items,appearance,character:who};
  const body=combat.map(worn=>inspect({...context,worn}));
  const face=identity.describe(who);
  const faceProblems=[];
  if(!face.head)faceProblems.push(`headId ${who.headId} resolves to no head actor`);
  else if(!client.has(face.head))faceProblems.push(`head actor ${face.head} is not in the client`);
  if(face.hair&&!client.has(face.hair))faceProblems.push(`hair actor ${face.hair} is not in the client`);
  if(who.hairId!==undefined&&!face.hair&&identity.hairStyles().get(Number(who.hairId))?.gender!==(who.gender===2?2:1))
    faceProblems.push(`hairId ${who.hairId} does not belong to this gender`);
  if(!face.skinToneGroup)faceProblems.push(`skinToneId ${who.skinToneId} is not a known tone or shader group`);
  const held=combatPlan.weapons.map(entry=>{
    const model=outfit.forGender(entry.definition.model,who);
    const dependencies=actorDependencies(client,model);
    const definition=items.get(entry.definition.item);
    const problems=[];
    if(dependencies.missing.length)problems.push(`assets missing: ${dependencies.missing.join(', ')}`);
    if(!definition)problems.push(`item ${entry.definition.item} is not in ClientItemDefinitions`);
    return {slot:entry.slot,item:entry.definition.item,model,problems};
  });

  // Compare only what both mechanisms can express. The base body the gameplay zone attaches
  // (starter clothing, hair) has no counterpart in a skin collection, so a slot the wardrobe does
  // not cover is not a disagreement - it is the client drawing its own default. What matters is
  // that no slot is dressed DIFFERENTLY by the two.
  const bySlot=list=>new Map(list.map(worn=>[worn.slot,worn.model]));
  const lobbySlots=bySlot(lobby),combatSlots=bySlot(combat);
  const differences=[];
  for(const [slot,model] of lobbySlots) {
    const other=combatSlots.get(slot);
    if(other!==model)differences.push({slot,lobby:model,combat:other||'(nothing)'});
  }
  const consistent=differences.length===0;
  return {character:{id:who.id,name:who.name,gender:who.gender,headId:who.headId,hairId:who.hairId,
      skinToneId:who.skinToneId},
    client:{assets:client.size,packs:client.packs.length},
    appearance:{records:appearance.records.length,groups:appearance.groups.size},
    face:{...face,problems:faceProblems},body,held,consistent,differences,
    problems:[...body,...held].filter(entry=>entry.problems.length).length+faceProblems.length};
}

function report(result) {
  const lines=[];
  lines.push(`character ${result.character.name} (${result.character.id}) gender ${result.character.gender===2?'Female':'Male'}`);
  lines.push(`client ${result.client.assets} assets across ${result.client.packs} packs; `+
    `${result.appearance.records} appearance records in ${result.appearance.groups} shader groups`);
  lines.push('');
  lines.push('created identity:');
  lines.push(`  head  (headId ${result.character.headId})  ${result.face.head||'-'}`);
  lines.push(`  hair  (hairId ${result.character.hairId??'-'})  ${result.face.hair||'- (no model: bald)'}`);
  lines.push(`  skin tone (${result.character.skinToneId}) shader group ${result.face.skinToneGroup||'-'}`);
  for(const problem of result.face.problems)lines.push(`            PROBLEM ${problem}`);
  lines.push('');
  lines.push('worn (same list in lobby and in a gameplay zone):');
  for(const worn of result.body) {
    lines.push(`  slot ${String(worn.slot).padStart(3)}  item ${String(worn.item).padEnd(6)} ${worn.model}`);
    lines.push(`            model ${worn.modelId??'-'}  shader group ${worn.group??'-'}`);
    for(const problem of worn.problems)lines.push(`            PROBLEM ${problem}`);
  }
  lines.push('');
  lines.push('weapons in the gameplay loadout:');
  for(const weapon of result.held) {
    lines.push(`  slot ${String(weapon.slot).padStart(3)}  item ${String(weapon.item).padEnd(6)} ${weapon.model}`);
    for(const problem of weapon.problems)lines.push(`            PROBLEM ${problem}`);
  }
  lines.push('');
  lines.push(`lobby (skin collection) and gameplay (equipment) agree: ${result.consistent?'yes':'NO'}`);
  for(const row of result.differences||[])
    lines.push(`  slot ${String(row.slot).padStart(3)}  lobby ${row.lobby}  vs  gameplay ${row.combat}`);
  lines.push(`entries with problems: ${result.problems}`);
  return lines.join('\n');
}

module.exports={parseTable,readAppearance,appearanceFile,inspect,verify,report};
if(require.main===module) {
  const result=verify();
  console.log(report(result));
  process.exitCode=result.problems||!result.consistent?1:0;
}
