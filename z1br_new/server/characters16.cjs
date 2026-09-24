const fs=require('node:fs');
const path=require('node:path');
const {randomBytes}=require('node:crypto');
const defaultStore=path.join(__dirname,'state','characters16.json');

function parseCreate(data) {
  const {Reader}=require('./login16.cjs');
  if (!Buffer.isBuffer(data) || data.length>65536) throw new Error('Invalid character-create size');
  const outer=new Reader(data);
  if (outer.byte()!==5) throw new Error('Expected CharacterCreateRequest');
  const route=outer.take(8).readBigUInt64LE();
  if (route!==0n && route!==1n) throw new Error('Unknown local character server');
  const inner=new Reader(outer.take(outer.uint32())); outer.end();
  const character={serverId:'1',empireId:inner.byte(),headId:inner.uint32(),
    profileId:inner.uint32(),gender:inner.uint32(),name:inner.string(),
    skinToneId:inner.uint32(),hairId:inner.uint32()};
  // Platform payload: type plus four strings. Validate its framing without
  // persisting platform identifiers or using them as remote credentials.
  inner.uint32(); for(let n=0;n<4;n++) inner.string(); inner.end();
  if (!/^[A-Za-z0-9]{3,20}$/.test(character.name)) throw new Error('Invalid local character name');
  return character;
}
function readCharacters(store=defaultStore) {
  let text;
  try {text=fs.readFileSync(store,'utf8');} catch(error) {if(error.code==='ENOENT') return []; throw error;}
  const db=JSON.parse(text);
  if(db.version!==1 || !Array.isArray(db.characters) || db.characters.length>16) throw new Error('Invalid local character database');
  for(const c of db.characters) {
    if(!/^[1-9][0-9]{0,19}$/.test(c.id) || BigInt(c.id)>0xffffffffffffffffn || c.serverId!=='1' ||
       !/^[A-Za-z0-9]{3,20}$/.test(c.name)) throw new Error('Invalid saved character');
    for(const field of ['empireId','headId','profileId','gender','skinToneId','hairId']) {
      if(!Number.isInteger(c[field]) || c[field]<0 || c[field]>(field==='empireId'?255:0xffffffff)) throw new Error('Invalid saved appearance');
    }
  }
  return db.characters;
}
function createCharacter(data,store=defaultStore) {
  const parsed=parseCreate(data), characters=readCharacters(store);
  const existing=characters.find(c=>c.name.toLowerCase()===parsed.name.toLowerCase());
  if(existing) return existing; // Retransmitted creation keeps the same ID.
  if(characters.length>=16) throw new Error('Local character limit reached');
  let id; do {id=(randomBytes(8).readBigUInt64LE()|1n).toString();} while(characters.some(c=>c.id===id));
  const character={...parsed,id,createdAt:new Date().toISOString()};
  fs.mkdirSync(path.dirname(store),{recursive:true});
  const temp=store+'.'+process.pid+'.tmp';
  try {
    fs.writeFileSync(temp,JSON.stringify({version:1,characters:[...characters,character]},null,2)+'\n',{flag:'wx'});
    fs.renameSync(temp,store);
  } finally {if(fs.existsSync(temp)) fs.unlinkSync(temp);}
  return character;
}
function createReply(id,status=1) {
  const {Writer}=require('./login16.cjs');
  return new Writer(6).uint32(status).uint64(id).finish();
}
function characterPayload(c) {
  const {Writer}=require('./login16.cjs');
  // RVA 0x1379720: string, byte, eight u32s, two arrays, trailing u64.
  return new Writer(0).string(c.name).uint8(c.empireId)
    .uint32(0).uint32(0).uint32(c.headId).uint32(0)
    .uint32(c.gender).uint32(c.profileId).uint32(c.skinToneId).uint32(c.hairId)
    .uint32(0).uint32(0).uint64(0).finish().subarray(1);
}
function characterList(characters) {
  const {Writer}=require('./login16.cjs');
  const writer=new Writer(12).uint32(1).byte(false).uint32(characters.length);
  for(const c of characters) writer.uint64(c.id).uint64(c.serverId).uint64(0)
    .uint32(1).blob(characterPayload(c));
  return writer.finish();
}
module.exports={parseCreate,readCharacters,createCharacter,createReply,characterList,characterPayload};
