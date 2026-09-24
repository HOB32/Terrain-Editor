const fs=require('node:fs');
const path=require('node:path');
const {inflateRawSync}=require('node:zlib');
const ASSET_HASH=0xc01788b0d19876a7n; // StringHashToValue.txt in BR1315 packs.
const LIMIT=1024*1024;

function settingHash(name) {
  // BR1315 0x14279d2b4: Jenkins with SIGNED arithmetic shifts (sar).
  let hash=0;
  for(const byte of Buffer.from(name,'utf8')) {
    hash=Math.imul(hash+(byte<128?byte:byte-256),1025);
    hash^=hash>>6;
  }
  hash=Math.imul(hash,9); hash^=hash>>11;
  return Math.imul(hash,32769)>>>0;
}

function parseSettings(text) {
  if(Buffer.byteLength(text)>LIMIT) throw new Error('Settings asset exceeds limit');
  const lines=text.replace(/^\uFEFF/,'').split(/\r?\n/);
  const header=lines.shift().replace(/^#\*/, '').split('^');
  const keyIndex=header.indexOf('STRING'),valueIndex=header.indexOf('VALUE'),scopeIndex=header.indexOf('SCOPE');
  if(keyIndex<0||valueIndex<0) throw new Error('Invalid client settings header');
  const records=new Map();
  for(const line of lines) {
    if(!line.trim()||line.startsWith('#')) continue;
    const columns=line.split('^'),name=columns[keyIndex],value=columns[valueIndex];
    const scope=scopeIndex<0||columns[scopeIndex]===''?1:Number(columns[scopeIndex]);
    if(!name||name.length>256||value===undefined||Buffer.byteLength(value)>16384||
       !Number.isInteger(scope)||scope<0||scope>255) throw new Error('Invalid client settings row');
    const id=settingHash(name),previous=records.get(id);
    if(previous&&previous.name!==name) throw new Error('Client settings hash collision');
    records.set(id,Object.freeze({id,name,value,scope}));
  }
  const required=records.get(0x8f15ddc2);
  if(!required||required.name!=='Model.DescriptorReplaceString'||required.value!=='<faction>') {
    throw new Error('Missing BR1315 model substitution default; refusing an empty world settings table');
  }
  if(records.size>4096) throw new Error('Too many client settings');
  return Object.freeze([...records.values()]);
}

function readSettingsAsset(packFile) {
  const fd=fs.openSync(packFile,'r');
  try {
    const size=fs.fstatSync(fd).size;
    const read=(offset,length)=>{
      if(!Number.isSafeInteger(offset)||offset<0||length<0||offset+length>size) throw new Error('Invalid settings pack bounds');
      const data=Buffer.alloc(length);
      if(fs.readSync(fd,data,0,length,offset)!==length) throw new Error('Truncated settings pack');
      return data;
    };
    const header=read(0,32),count=header.readUInt32LE(4),index=Number(header.readBigUInt64LE(16));
    if(!header.subarray(0,4).equals(Buffer.from([0x50,0x41,0x4b,1]))||count>500000) throw new Error('Invalid settings pack header');
    const rows=read(index,count*32);
    for(let offset=0;offset<rows.length;offset+=32) {
      if(rows.readBigUInt64LE(offset)!==ASSET_HASH) continue;
      const position=Number(rows.readBigUInt64LE(offset+8)),length=Number(rows.readBigUInt64LE(offset+16));
      if(!Number.isSafeInteger(length)||length>LIMIT) throw new Error('Settings asset exceeds limit');
      const stored=read(position,length),flags=rows.readUInt32LE(offset+24);
      if(flags&1) {
        if(stored.length<10) throw new Error('Invalid compressed settings asset');
        return inflateRawSync(stored.subarray(10),{maxOutputLength:LIMIT}).toString('utf8');
      }
      return stored.toString('utf8');
    }
    throw new Error('StringHashToValue.txt is missing from the client data pack');
  } finally { fs.closeSync(fd); }
}

let cached;
function loadInstalledSettings(clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client')) {
  const root=path.resolve(clientRoot);
  if(cached?.root===root) return cached.records;
  const config=fs.readFileSync(path.join(root,'ClientConfig.ini'),'utf8');
  const configured=/^\s*PackFileDir\s*=\s*(.+?)\s*$/im.exec(config)?.[1];
  const assets=path.resolve(root,configured||'Resources/Assets');
  const records=parseSettings(readSettingsAsset(path.join(assets,'data_x64_0.pack2')));
  cached={root,records};
  return records;
}

function encodeSettings(records) {
  if(!Array.isArray(records)||!records.length||records.length>4096) throw new Error('World settings must not be empty');
  // Reader 0x140e345a0: count, then (hash, value string, scope u8, name string).
  const {Writer}=require('./login16.cjs');
  const writer=new Writer(0).uint32(records.length);
  for(const record of records) {
    if(record.id!==settingHash(record.name)) throw new Error('Settings key hash mismatch');
    writer.uint32(record.id).string(record.value).uint8(record.scope).string(record.name);
  }
  return writer.finish().subarray(1);
}

function literalLz4(data) {
  if(!Buffer.isBuffer(data)||data.length>LIMIT) throw new Error('Invalid settings block');
  const prefix=[Math.min(data.length,15)<<4];
  if(data.length>=15) {
    let remaining=data.length-15;
    while(remaining>=255) {prefix.push(255);remaining-=255;}
    prefix.push(remaining);
  }
  return Buffer.concat([Buffer.from(prefix),data]);
}
module.exports={settingHash,parseSettings,readSettingsAsset,loadInstalledSettings,encodeSettings,literalLz4};
