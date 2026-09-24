// ClientUpdate.UpdateStat (11 0500). Native case 0x140ef8b00, list reader
// 0x140e3fd60 (u32 count), element reader 0x140e15e40:
//   u32 statId | u8 type | type 0: u32 base, u32 modifier | type 1: f32 base, f32 modifier
// MaxMovementSpeed is an absolute cap in m/s: the UpdateStat case stores base+modifier at
// [character+0xcc0] and 0x14108c8b5 clamps velocity with it, so the 2016 reference value 1
// is a crawl. The stamina speed modifiers stay 1.0 until a stamina resource is sent.
// The empty SendSelf collections leave every stat at zero, including
// StatId.MaxMovementSpeed (2), so the local player cannot move until these arrive.
const STATS=require('./stats1315.json');
// Read per call so speeds can be tuned between queue attempts without a restart.
const current=()=>JSON.parse(require('node:fs').readFileSync(require('node:path').join(__dirname,'stats1315.json'),'utf8'));
function updateStat(stats=current()) {
  const out=Buffer.alloc(7+stats.length*13);
  out[0]=0x11;out.writeUInt16LE(5,1);out.writeUInt32LE(stats.length,3);
  stats.forEach((stat,index)=>{
    const at=7+index*13;
    if(!Number.isInteger(stat.id)||stat.id<0||![0,1].includes(stat.type)) throw new Error('Invalid stat');
    out.writeUInt32LE(stat.id,at);out[at+4]=stat.type;
    if(stat.type===1){out.writeFloatLE(stat.base,at+5);out.writeFloatLE(stat.modifier,at+9);}
    else{out.writeUInt32LE(stat.base,at+5);out.writeUInt32LE(stat.modifier,at+9);}
  });
  return out;
}
module.exports={STATS,updateStat};
