const {Writer}=require('./login16.cjs');

function profileDefinitions(profileId=270) {
  if(!Number.isInteger(profileId)||profileId<=0||profileId>0xffffffff) throw new Error('Invalid profile ID');
  // BR1315 reader 0x140e19340: 103 bytes when both collections are empty.
  // Local survivor preview uses the installed male/female model IDs; this is
  // a development profile, not the retail BR profile/ability catalogue.
  const record=Buffer.alloc(103);
  record.writeUInt32LE(profileId,0);
  record.writeUInt32LE(66,4);record.writeUInt32LE(66,8);
  record[12]=3;record.writeUInt32LE(199,13);
  record.writeUInt32LE(9469,47);record.writeUInt32LE(9474,51);
  record.writeUInt32LE(1,55);
  record.writeFloatLE(1.7,63);record.writeFloatLE(0.95,67);
  record.writeUInt32LE(17,95);
  const data=Buffer.alloc(8+record.length);
  data.writeUInt32LE(1,0);data.writeUInt32LE(profileId,4);record.copy(data,8);
  return data;
}
function referencePacket(name,data) {
  if(!/^[A-Za-z]{1,100}$/.test(name)||!Buffer.isBuffer(data)||data.length>1048576) throw new Error('Invalid local reference data');
  // 0x140e2ad40/0x140deed10: interned literal name (case-insensitive flag),
  // NUL terminator, decoded byte count, and length-prefixed payload. Matching
  // decoded/stored sizes select the native uncompressed path (0x1427e7b50).
  const header=Buffer.alloc(2);header.writeUInt16LE(0x2000|Buffer.byteLength(name));
  const w=new Writer(0x15);w.parts.push(header,Buffer.from(name+'\0'));
  return w.uint32(data.length).blob(data).finish();
}
function profilePacket(profileId=270) {return referencePacket('ProfileDefinitions',profileDefinitions(profileId));}
module.exports={profileDefinitions,referencePacket,profilePacket};
