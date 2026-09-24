// The body underneath the clothes: head, hair and skin tone, resolved from the installed client
// tables rather than hardcoded here.
//
// Character creation sends headId, hairId, skinToneId and gender, and those four numbers are the
// only record of what the player built. Every mode has to turn them into the same actor names, so
// the resolution lives in one place:
//   HeadTypes.txt      ID -> FILENAME, GENDER          (8 heads, not the 4 an earlier map assumed)
//   HairMappings.txt   ID -> NAME_ID, GENDER, ITEM_ID
//   SkinTones.txt      ID -> SHADER_PARAMETER_GROUP_ID
//
// Hair is the awkward one: the hair items (3512-3520) carry no MODEL_NAME and have no dynamic
// appearance record, so the actor cannot be read off the item. What the tables do carry is the
// localised label, and the labels name the actor exactly — "Female Short Bun" is
// SurvivorFemale_Hair_ShortBun.adr. That rule resolves all eight mappings against Models.txt, and
// "Male Bald" correctly resolves to nothing, which is what bald means. `hairStyles()` returns the
// resolution so it can be asserted rather than trusted.
const fs=require('node:fs');
const path=require('node:path');

// Jenkins lookup2 over 'Global.Text.<id>', the client's locale key (matches z1br-tools/localization.py).
const MASK=0xffffffff;
function mix(a,b,c) {
  a=((a-b-c)&MASK)^(c>>>13); b=((b-c-a)&MASK)^((a<<8)&MASK); c=((c-a-b)&MASK)^(b>>>13);
  a=((a-b-c)&MASK)^(c>>>12); b=((b-c-a)&MASK)^((a<<16)&MASK); c=((c-a-b)&MASK)^(b>>>5);
  a=((a-b-c)&MASK)^(c>>>3);  b=((b-c-a)&MASK)^((a<<10)&MASK); c=((c-a-b)&MASK)^(b>>>15);
  return [a>>>0,b>>>0,c>>>0];
}
function lookup2(text) {
  const data=Buffer.from(String(text),'utf8');
  let a=0x9e3779b9,b=0x9e3779b9,c=0,at=0;
  const word=(from,length)=>{let value=0;for(let i=length-1;i>=0;i--)value=value*256+(data[from+i]??0);return value>>>0;};
  for(;data.length-at>=12;at+=12) {
    a=(a+word(at,4))>>>0; b=(b+word(at+4,4))>>>0; c=(c+word(at+8,4))>>>0;
    [a,b,c]=mix(a,b,c);
  }
  const rest=data.length-at;
  a=(a+word(at,Math.min(4,rest)))>>>0;
  b=(b+(rest>4?word(at+4,Math.min(4,rest-4)):0))>>>0;
  // The tail's last chunk is shifted up one byte to leave room for the length.
  const tail=rest>8?word(at+8,rest-8):0;
  c=(c+data.length+tail*256)>>>0;
  return mix(a,b,c)[2];
}

const LOCALE_LIMIT=32*1024*1024;
function labels(clientRoot) {
  const file=path.join(clientRoot,'Locale','en_us_data.dat');
  const strings=new Map();
  if(!fs.existsSync(file))return strings;
  if(fs.statSync(file).size>LOCALE_LIMIT)throw new Error('Locale file exceeds supported size');
  for(const line of fs.readFileSync(file,'utf8').replace(/^﻿/,'').split(/\r?\n/)) {
    const fields=line.split('\t');
    if(fields.length>=3&&/^\d+$/.test(fields[0]))strings.set(Number(fields[0]),fields.slice(2).join('\t'));
  }
  return strings;
}

// "Female Short Bun" -> SurvivorFemale_Hair_ShortBun.adr; a label with no matching actor (Bald)
// resolves to no hair at all.
function hairActor(label) {
  const match=/^(Male|Female)\s+(.+?)\s*$/i.exec(String(label||''));
  if(!match)return;
  const style=match[2].replace(/[^A-Za-z0-9]/g,'');
  if(!style)return;
  const gender=match[1][0].toUpperCase()+match[1].slice(1).toLowerCase();
  return `Survivor${gender}_Hair_${style}.adr`;
}

function tables(client,clientRoot) {
  const {parseTable}=require('./verify-appearance1315.cjs');
  return {heads:parseTable(client.read('HeadTypes.txt')),
    hair:parseTable(client.read('HairMappings.txt')),
    tones:parseTable(client.read('SkinTones.txt')),
    models:parseTable(client.read('Models.txt')),
    labels:labels(clientRoot)};
}

let cached;
function load(clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client')) {
  const root=path.resolve(clientRoot);
  if(cached&&cached.root===root)return cached;
  const client=require('./installed-assets1315.cjs').clientAssets(root);
  const loaded=tables(client,root);
  const actors=new Set([...loaded.models.values()].map(row=>row.MODEL_FILE_NAME.toLowerCase()));
  cached={root,client,...loaded,actors};
  return cached;
}

// Every hair mapping, with the actor it resolves to and whether the client has it. `missing`
// separates "this style has no model" (bald) from "resolution is broken".
function hairStyles(clientRoot) {
  const {hair,labels:strings,actors}=load(clientRoot);
  const result=new Map();
  for(const [id,row] of hair) {
    const label=strings.get(lookup2('Global.Text.'+row.NAME_ID));
    const actor=hairActor(label);
    result.set(id,{id,gender:Number(row.GENDER),item:Number(row.ITEM_ID),label,
      model:actor&&actors.has(actor.toLowerCase())?actor:undefined,resolved:actor});
  }
  return result;
}

// The head actor for this character, from HeadTypes rather than a fixed four-entry list.
function headActor(character,clientRoot) {
  const {heads}=load(clientRoot);
  const gender=character?.gender===2?2:1;
  const row=heads.get(Number(character?.headId));
  if(row&&Number(row.GENDER)===gender&&row.FILENAME)return row.FILENAME;
  // An unknown or mismatched id must still produce this gender's face, never an empty string.
  const fallback=[...heads.values()].find(head=>Number(head.GENDER)===gender&&head.FILENAME);
  return fallback?.FILENAME||'';
}

// The hair actor for this character, or undefined when the chosen style has no model (bald).
function hairModel(character,clientRoot) {
  const gender=character?.gender===2?2:1;
  const styles=hairStyles(clientRoot);
  const style=styles.get(Number(character?.hairId));
  if(style&&style.gender===gender)return style.model;
  return undefined;
}

// SkinTones maps the creation id to a shader parameter group. This client's create packet already
// sends a group id, so accept either and return the group.
function skinToneGroup(character,clientRoot) {
  const {tones}=load(clientRoot);
  const value=Number(character?.skinToneId);
  if(!Number.isInteger(value)||value<=0)return 0;
  const row=tones.get(value);
  if(row)return Number(row.SHADER_PARAMETER_GROUP_ID);
  const groups=new Set([...tones.values()].map(tone=>Number(tone.SHADER_PARAMETER_GROUP_ID)));
  return groups.has(value)?value:0;
}

function describe(character,clientRoot) {
  return {gender:character?.gender===2?'Female':'Male',
    head:headActor(character,clientRoot),hair:hairModel(character,clientRoot),
    skinToneGroup:skinToneGroup(character,clientRoot)};
}

module.exports={lookup2,labels,hairActor,hairStyles,headActor,hairModel,skinToneGroup,describe,
  reset:()=>{cached=undefined;}};
