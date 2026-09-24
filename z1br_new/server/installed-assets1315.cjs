// Read-only index of the assets the installed client actually has.
//
// Every appearance packet the server sends names client assets by string: an actor (.adr), the
// meshes and palettes that actor references, and the textures those palettes bind. If any one of
// them is absent the client silently falls back to a default body part, which is exactly how a
// character stops matching what the player chose. This module answers "does the client have it".
//
// Pack format (same reader as patch-preview-assets.py): 0x200 header, `PAK\x01`, asset count u32,
// map offset u64; 32-byte index rows {nameHash u64, offset u64, length u64, zipFlag u32, crc u32}
// sorted by hash. Names hash as CRC-64 (reversed Jones polynomial, init/xorout all ones) of the
// UPPERCASED name. Compression is detected by the payload magic, never by zipFlag.
const fs=require('node:fs');
const path=require('node:path');
const {inflateSync}=require('node:zlib');

const POLYNOMIAL=0x95ac9329ac4bc9b5n,MASK=(1n<<64n)-1n;
const TABLE=(()=>{const table=new BigUint64Array(256);
  for(let i=0;i<256;i++){let value=BigInt(i);
    for(let bit=0;bit<8;bit++)value=(value&1n)?(value>>1n)^POLYNOMIAL:value>>1n;
    table[i]=value;}
  return table;})();
function nameHash(name) {
  let value=MASK;
  for(const character of Buffer.from(String(name).toUpperCase(),'latin1'))
    value=TABLE[Number((value^BigInt(character))&255n)]^(value>>8n);
  return value^MASK;
}

const ASSET_LIMIT=64*1024*1024;
function readPack(file,entries) {
  const fd=fs.openSync(file,'r');
  try {
    const size=fs.fstatSync(fd).size,header=Buffer.alloc(32);
    if(fs.readSync(fd,header,0,32,0)!==32||header.readUInt32LE(0)!==0x014b4150)
      throw new Error(`Invalid pack header: ${file}`);
    const count=header.readUInt32LE(4),mapOffset=Number(header.readBigUInt64LE(16));
    if(count>500000||mapOffset+count*32>size)throw new Error(`Invalid pack index: ${file}`);
    const map=Buffer.alloc(count*32);
    if(fs.readSync(fd,map,0,map.length,mapOffset)!==map.length)throw new Error(`Truncated pack index: ${file}`);
    for(let at=0;at<map.length;at+=32) {
      const offset=Number(map.readBigUInt64LE(at+8)),length=Number(map.readBigUInt64LE(at+16));
      if(offset+length>size)throw new Error(`Invalid asset bounds: ${file}`);
      // Later packs win on a name collision, matching the engine's load order.
      entries.set(map.readBigUInt64LE(at),{file,offset,length});
    }
  } finally {fs.closeSync(fd);}
}

function clientAssets(clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client')) {
  const root=path.resolve(clientRoot);
  const config=fs.readFileSync(path.join(root,'ClientConfig.ini'),'utf8');
  const configured=/^\s*PackFileDir\s*=\s*(.+?)\s*$/im.exec(config)?.[1]||'Resources/Assets';
  const assets=path.resolve(root,configured);
  const packs=fs.readdirSync(assets).filter(name=>name.toLowerCase().endsWith('.pack2')).sort();
  if(!packs.length)throw new Error(`No pack2 archives in ${assets}`);
  const entries=new Map();
  for(const pack of packs)readPack(path.join(assets,pack),entries);
  const cache=new Map();
  function has(name){return entries.has(nameHash(name));}
  function read(name) {
    const key=nameHash(name),entry=entries.get(key);
    if(!entry)throw new Error(`Missing client asset: ${name}`);
    if(cache.has(key))return cache.get(key);
    if(entry.length>ASSET_LIMIT)throw new Error(`Client asset exceeds limit: ${name}`);
    const fd=fs.openSync(entry.file,'r');
    let raw=Buffer.alloc(entry.length);
    try{if(fs.readSync(fd,raw,0,entry.length,entry.offset)!==entry.length)throw new Error(`Truncated asset: ${name}`);}
    finally{fs.closeSync(fd);}
    if(raw.subarray(0,4).equals(Buffer.from([0xa1,0xb2,0xc3,0xd4]))) {
      const expected=raw.readUInt32BE(4);
      if(expected>ASSET_LIMIT)throw new Error(`Expanded asset exceeds limit: ${name}`);
      raw=inflateSync(raw.subarray(8),{maxOutputLength:ASSET_LIMIT});
      if(raw.length!==expected)throw new Error(`Invalid asset compression: ${name}`);
    }
    // Only tables and actor XML are re-read; meshes and textures are checked for presence alone.
    if(raw.length<=4*1024*1024)cache.set(key,raw);
    return raw;
  }
  return {assets,packs,size:entries.size,has,read,where:name=>entries.get(nameHash(name))?.file};
}

// An .adr is small XML. The names that must resolve are the mesh/palette file references and the
// textures a palette binds; anything else in the file is layout the engine handles itself.
const REFERENCE=/\b(fileName|paletteName|textureName|sharedTextureAliases)\s*=\s*"([^"]+)"/gi;
function actorReferences(xml) {
  const names=new Set();
  for(const [,,value] of String(xml).matchAll(REFERENCE))
    if(/\.(dme|dma|mrn|amr|dds)$/i.test(value))names.add(value);
  return [...names];
}
// This 64-bit client resolves an animation network to its x64 variant.
function alternatives(name) {
  return /\.mrn$/i.test(name)?[name,name.slice(0,-4)+'x64.mrn']:[name];
}

// Every name an actor needs, the actor included, for one concrete gender.
function actorDependencies(client,model) {
  const missing=[],seen=new Set();
  if(!client.has(model))return {model,missing:[model],checked:[model]};
  const xml=client.read(model).toString('utf8');
  for(const reference of actorReferences(xml)) {
    seen.add(reference);
    if(!alternatives(reference).some(name=>client.has(name)))missing.push(reference);
  }
  // A palette binds the textures; follow it so a missing .dds is reported against the actor.
  for(const palette of [...seen].filter(name=>/\.dma$/i.test(name)&&client.has(name))) {
    for(const texture of String(client.read(palette)).matchAll(/([A-Za-z0-9_\-]+\.dds)/g)) {
      const name=texture[1];
      if(seen.has(name))continue;
      seen.add(name);
      if(!client.has(name))missing.push(name);
    }
  }
  return {model,missing,checked:[model,...seen]};
}

module.exports={nameHash,clientAssets,actorReferences,actorDependencies,alternatives};
