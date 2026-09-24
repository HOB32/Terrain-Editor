const test=require('node:test');
const assert=require('node:assert/strict');
const {EventEmitter}=require('node:events');
const {attach}=require('./world-runtime1315.cjs');
test('ready confirmation waits for authenticated exact request and finishes once',()=>{
  const soe=new EventEmitter(),client={},allowed=new WeakMap(),sent=[],logs=[];
  const codec={parse:data=>JSON.stringify({name:'TunnelPacket',tunnel_data:[...data]}),pack_tunnel_data_packet_for_client:p=>p};
  soe.sendAppData=(_,p)=>sent.push(p.toString('hex'));
  const detach=attach(soe,codec,line=>logs.push(JSON.parse(line)),allowed);
  const request=bytes=>soe.emit('appdata',client,Buffer.from(bytes),false);
  request([4]);assert.equal(sent.length,0);allowed.set(client,{profileId:271});
  request([4,1]);request([2]);assert.equal(sent.length,0);
  request([4]);request([4]);assert.equal(Buffer.from(sent[0],'hex')[0],0x15);
  assert.equal(logs.find(x=>x.name==='ProfileDefinitions').profileId,271);
  assert.deepEqual(sent.slice(1),['11180001','113100','05']);
  request([2]);request([2,2]);assert.equal(logs.filter(x=>x.event==='world-client-finished-loading').length,0);
  request([2,0]);request([2,0]);assert.equal(logs.filter(x=>x.event==='world-client-finished-loading').length,1);
  detach();assert.equal(soe.listenerCount('appdata'),0);
});
