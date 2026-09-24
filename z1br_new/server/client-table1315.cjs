const fs=require('node:fs');
const path=require('node:path');
const {inflateSync}=require('node:zlib');
const HASHES=Object.freeze({ClientItemDefinitions:0xfcb3c6b6d791dd6an,AcctItemConversions:0x1dd7a21652d7ae0bn});
const LIMIT=16*1024*1024;
function readTable(name,clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client')) {
  if(!Object.hasOwn(HASHES,name))throw new Error('Unsupported client table');
  const root=path.resolve(clientRoot),config=fs.readFileSync(path.join(root,'ClientConfig.ini'),'utf8');
  const assets=/^\s*PackFileDir\s*=\s*(.+?)\s*$/im.exec(config)?.[1]||'Resources/Assets';
  const fd=fs.openSync(path.resolve(root,assets,'data_x64_0.pack2'),'r');
  try {
    const size=fs.fstatSync(fd).size;
    function read(offset,length){
      if(!Number.isSafeInteger(offset)||!Number.isSafeInteger(length)||offset<0||length<0||length>LIMIT||offset+length>size)
        throw new Error('Invalid client table bounds');
      const result=Buffer.alloc(length);
      if(fs.readSync(fd,result,0,length,offset)!==length)throw new Error('Truncated client table');
      return result;
    }
    const header=read(0,32);
    if(header.readUInt32LE(0)!==0x014b4150)throw new Error('Invalid pack header');
    const count=header.readUInt32LE(4),index=read(Number(header.readBigUInt64LE(16)),count*32);
    for(let offset=0;offset<index.length;offset+=32){
      if(index.readBigUInt64LE(offset)!==HASHES[name])continue;
      let raw=read(Number(index.readBigUInt64LE(offset+8)),Number(index.readBigUInt64LE(offset+16)));
      if(raw.subarray(0,4).equals(Buffer.from([0xa1,0xb2,0xc3,0xd4]))){
        const expected=raw.readUInt32BE(4);
        if(expected>LIMIT)throw new Error('Client table exceeds limit');
        raw=inflateSync(raw.subarray(8),{maxOutputLength:LIMIT});
        if(raw.length!==expected)throw new Error('Invalid client table compression');
      }
      return parseTable(raw.toString('utf8'));
    }
    throw new Error('Missing client table: '+name);
  }finally{fs.closeSync(fd);}
}
function parseTable(text){
  if(Buffer.byteLength(text)>LIMIT)throw new Error('Client table exceeds limit');
  const lines=text.replace(/^\uFEFF/,'').split(/\r?\n/),header=lines.shift().replace(/^#\*/, '').split('^');
  if(header[0]!=='ID')throw new Error('Invalid client table columns');
  const rows=new Map();
  for(const line of lines){
    if(!line||line.startsWith('#'))continue;
    const fields=line.split('^');
    if(fields.length!==header.length||!/^\d+$/.test(fields[0]))throw new Error('Invalid client table row');
    const id=Number(fields[0]);
    if(rows.has(id))throw new Error('Duplicate client item ID');
    rows.set(id,Object.freeze(Object.fromEntries(header.map((key,i)=>[key,fields[i]]))));
  }
  return rows;
}
module.exports={readTable,parseTable};
