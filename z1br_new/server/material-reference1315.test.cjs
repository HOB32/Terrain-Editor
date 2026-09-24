const test=require('node:test'),assert=require('node:assert/strict'),crypto=require('node:crypto');
const {compressBlock,envelope}=require('./material-reference1315.cjs');
// Independent block decoder exercises overlapping matches and extended lengths.
function decode(block,size){
 const result=Buffer.alloc(size);let at=0,out=0;
 function length(n){if(n===15){let value;do{value=block[at++];n+=value;}while(value===255);}return n;}
 while(at<block.length){
  const token=block[at++],n=length(token>>>4);
  assert.ok(at+n<=block.length&&out+n<=size);block.copy(result,out,at,at+n);out+=n;at+=n;
  if(at===block.length)break;
  const back=block.readUInt16LE(at);at+=2;const match=length(token&15)+4;
  assert.ok(back>0&&back<=out&&out+match<=size);
  for(let k=0;k<match;k++){result[out]=result[out-back];out++;}
 }
 assert.equal(out,size);return result;
}
test('raw LZ4 preserves random, repetitive and window-boundary data',()=>{
 for(const data of [Buffer.alloc(0),Buffer.from('short'),crypto.randomBytes(131073),Buffer.alloc(300000,97),
   Buffer.from('materials: Red Blue White Black '.repeat(9000))])
  assert.deepEqual(decode(compressBlock(data),data.length),data);
 assert.throws(()=>compressBlock(Buffer.alloc(16*1024*1024+1)));
});
test('appearance envelope declares decoded length separately from compressed bytes',()=>{
 const data=Buffer.alloc(20000,23),packet=envelope(data),nameLength=packet.readUInt16LE(1)&8191;
 assert.equal(packet.subarray(3,3+nameLength).toString(),'DynamicAppearanceDefinitions');
 const offset=4+nameLength,decoded=packet.readUInt32LE(offset),stored=packet.readUInt32LE(offset+4);
 assert.equal(decoded,data.length);assert.equal(stored,packet.length-offset-8);assert.ok(stored<decoded);
 assert.deepEqual(decode(packet.subarray(offset+8),decoded),data);
 assert.throws(()=>envelope(Buffer.alloc(11)));
});
