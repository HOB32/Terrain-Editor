const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const gate=require('./packet-gate1315.cjs');
const {createLogger}=require('./server-log1315.cjs');

const temporary=name=>path.join(os.tmpdir(),`z1br-${name}-${process.pid}-${Date.now()}`);

test('per-packet events are summarised instead of written one line each',async()=>{
  const file=temporary('log')+'.jsonl',log=createLogger(file,{quiet:true,verbose:false});
  for(let i=0;i<5000;i++)log(JSON.stringify({event:'world-packet',connection:1,bytes:10,channel:2,header:'02007c00'}));
  log(JSON.stringify({event:'combat-initialized',zone:'PracticeZone'}));
  await log.close();
  const lines=fs.readFileSync(file,'utf8').trim().split('\n').map(line=>JSON.parse(line));fs.unlinkSync(file);
  assert.equal(lines.length,2); // the real event plus one traffic summary, not 5001 lines
  assert.equal(lines[0].event,'combat-initialized');
  assert.deepEqual([lines[1].event,lines[1].packets,lines[1].bytes,lines[1].busiest[0]],['traffic',5000,50000,'02:5000']);
});

test('a token bucket bounds each client separately and reports what it refused',()=>{
  let clock=0;const take=gate.limiter({perSecond:4,burst:2,now:()=>clock});
  const noisy={},quiet={};
  assert.deepEqual([take(noisy),take(noisy),take(noisy),take(noisy)],[true,true,false,false]);
  assert.equal(take(quiet),true); // one client's spam never spends another client's budget
  assert.equal(take.dropped(noisy),2);assert.equal(take.dropped(noisy),0);
  clock=250;assert.equal(take(noisy),true);assert.equal(take(noisy),false);
  assert.throws(()=>gate.limiter({perSecond:0}));
});

test('one client packet is decoded once for every listener',()=>{
  let calls=0;const protocol={parse:()=>{calls++;return JSON.stringify({name:'TunnelPacket',channel:0,tunnel_data:[4]});}};
  const data=Buffer.from([1,2,3]);
  const first=gate.parse(protocol,data),second=gate.parse(protocol,data);
  assert.equal(calls,1);assert.equal(first,second);assert.ok(Buffer.isBuffer(first.tunnel_data));
  assert.equal(gate.parse({parse:()=>{throw new Error('bad');}},Buffer.from([9])).name,undefined);
});

test('mashing the weapon keys is coalesced and a hundred players stay responsive',async()=>{
  const result=await require('./stress1315.cjs').run({players:100,seconds:1});
  // Five inputs per player per tick arrive; replies are capped near four switches a second each.
  assert.ok(result.receivedPerSecond>20000,`throughput ${result.receivedPerSecond}/s`);
  assert.ok(result.repliesPerSecond<=100*4*2+200,`replies ${result.repliesPerSecond}/s`);
  assert.ok(result.eventLoopStallMs.p99<50,`event loop p99 ${result.eventLoopStallMs.p99} ms`);
});

test('the worn record, not file order, decides what the character wears',()=>{
  const selection=require('./preview-selection1315.cjs'),outfit=require('./outfit1315.cjs');
  const stateRoot=temporary('state');fs.mkdirSync(stateRoot,{recursive:true});
  const character={id:'42',gender:2};
  const definition=(model,slot)=>({MODEL_NAME:model,PASSIVE_EQUIP_SLOT_ID:String(slot),ITEM_CLASS:'1',CATEGORY_ID:'1',TEXTURE_ALIAS:''});
  const catalog={definitions:new Map([[1,definition('',0)],[2,definition('',0)],
      [101,definition('Survivor<gender>_Feet_Boots.adr',5)],[102,definition('Survivor<gender>_Feet_Trainers.adr',5)]]),
    skinItems:new Map([[11,{output:101}],[12,{output:102}]])};
  selection.saveSelection(character,{collection:1,prototype:1,item:11},{stateRoot,catalog});
  selection.saveSelection(character,{collection:1,prototype:2,item:12},{stateRoot,catalog});
  selection.saveSelection(character,{collection:1,prototype:1,item:11},{stateRoot,catalog}); // boots again
  const feet=outfit.resolve(character,{stateRoot,catalog,helmet:null});
  assert.deepEqual(feet.map(item=>item.model),['SurvivorFemale_Feet_Boots.adr']);
  assert.deepEqual([...selection.readWorn(character,stateRoot,catalog)],[[5,[1,11]]]);
  // The editor is only told about the worn prototype for that slot, so it cannot randomise.
  const told=selection.wornSelections(character,stateRoot,catalog).filter(([prototype])=>prototype===1||prototype===2);
  assert.deepEqual(told,[[1,11]]);
  fs.rmSync(stateRoot,{recursive:true,force:true});
});
