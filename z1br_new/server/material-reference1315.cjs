const fs=require('node:fs'),path=require('node:path');
const {Writer}=require('./login16.cjs');
const LIMIT=16*1024*1024;
// Raw LZ4 block, with the final five bytes left literal for the native decoder.
function compressBlock(input){
  if(!Buffer.isBuffer(input)||input.length>LIMIT)throw new Error('Invalid appearance block');
  const output=Buffer.alloc(input.length+Math.ceil(input.length/255)+32),table=new Int32Array(65536).fill(-1);
  let cursor=0,anchor=0,out=0;
  function extra(value){while(value>=255){output[out++]=255;value-=255;}output[out++]=value;}
  while(cursor<=input.length-12){
    const value=input.readUInt32LE(cursor),hash=(Math.imul(value,0x9e3779b1)>>>16)&65535;
    const prior=table[hash];table[hash]=cursor;
    if(prior<0||cursor-prior>65535||input.readUInt32LE(prior)!==value){cursor++;continue;}
    let length=4;
    while(cursor+length<input.length-5&&input[prior+length]===input[cursor+length])length++;
    const literals=cursor-anchor;
    output[out++]=(Math.min(literals,15)<<4)|Math.min(length-4,15);
    if(literals>=15)extra(literals-15);
    input.copy(output,out,anchor,cursor);out+=literals;
    output.writeUInt16LE(cursor-prior,out);out+=2;
    if(length>=19)extra(length-19);
    cursor+=length;anchor=cursor;
  }
  const literals=input.length-anchor;
  output[out++]=Math.min(literals,15)<<4;
  if(literals>=15)extra(literals-15);
  input.copy(output,out,anchor);out+=literals;
  return output.subarray(0,out);
}
function envelope(data){
  if(!Buffer.isBuffer(data)||data.length<12||data.length>LIMIT)throw new Error('Invalid appearance data');
  const name='DynamicAppearanceDefinitions',header=Buffer.alloc(2);
  header.writeUInt16LE(0x2000|name.length);
  const compressed=compressBlock(data),stored=compressed.length<data.length?compressed:data;
  const w=new Writer(0x15);w.parts.push(header,Buffer.from(name+'\0'));
  return w.uint32(data.length).blob(stored).finish();
}
let cached;
const builtMaterials=new Map();
function materialPacket(clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client')){
  // 547 KB and ~40 ms to assemble; identical for every connection, so build it once.
  if(!builtMaterials.has(clientRoot))builtMaterials.set(clientRoot,buildMaterialPacket(clientRoot));
  return builtMaterials.get(clientRoot);
}
function buildMaterialPacket(clientRoot=process.env.Z1BR_CLIENT||path.resolve(__dirname,'../../work/z1br-client')){
  const file=path.join(clientRoot,'PreviewAssets','dynamic-appearance.bin'),stat=fs.statSync(file);
  if(stat.size>LIMIT||stat.size<12)throw new Error('Invalid prepared appearance catalogue');
  const key=file+':'+stat.mtimeMs+':'+stat.size;
  if(cached?.key!==key)cached={key,packet:envelope(fs.readFileSync(file))};
  return cached.packet;
}
module.exports={compressBlock,envelope,materialPacket};
