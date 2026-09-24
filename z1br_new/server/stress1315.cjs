// Gateway load check: N simulated players in the combat zone, each mashing the weapon keys and
// streaming position updates. Exercises the real attachGateway pipeline (parse, runtimes,
// logging) with an in-memory transport, and reports throughput and event-loop stall.
//   node stress1315.cjs [players=100] [seconds=5]
const path=require('node:path'),os=require('node:os'),fs=require('node:fs');
const {EventEmitter}=require('node:events');
const {monitorEventLoopDelay}=require('node:perf_hooks');
const {attachGateway}=require('./character-login16.cjs');
const {createLogger}=require('./server-log1315.cjs');
const {GatewayProtocol}=require('./local-paths.cjs').h1emuCore();

async function run({players=100,seconds=5,quiet=true}={}) {
  const protocol=new GatewayProtocol();
  const logFile=path.join(os.tmpdir(),`z1br-stress-${process.pid}.jsonl`);
  const log=createLogger(logFile,{quiet});
  const soe=new EventEmitter();soe.setMaxListeners(32);
  let sentPackets=0,sentBytes=0;
  soe.setEncryption=()=>{};
  soe.sendAppData=(_,data)=>{sentPackets++;sentBytes+=data.length;};
  const settings=require('./settings1315.cjs').parseSettings('#*STRING^VALUE^\nModel.DescriptorReplaceString^<faction>^\n');
  const gateway=attachGateway(soe,protocol,log,{settings,key:Buffer.alloc(32,7),world:{mode:'combat'}});
  const tunnel=payload=>protocol.pack_tunnel_data_packet_for_client(payload,0);
  const clients=[];
  for(let i=0;i<players;i++) {
    const id=String(5000000000000000000n+BigInt(i)),client={index:i};
    const character={id,name:`Player${i}`,gender:1+(i%2),headId:1,skinToneId:1,profileId:270,worldMode:'combat'};
    const ticket=gateway.issue(id,character,'stress');
    soe.emit('appdata',client,protocol.pack_login_request_packet(BigInt(id),ticket,'ClientProtocol_1315',''),false);
    soe.emit('appdata',client,tunnel(Buffer.from([4])),false); // ClientIsReady -> loadout, outfit, stats
    clients.push(client);
  }
  const spawnPackets=sentPackets,spawnBytes=sentBytes;
  const select=slot=>{const b=Buffer.alloc(14);b[0]=0x76;b[1]=6;b.writeUInt32LE(slot,6);return tunnel(b);};
  const switches=[select(1),select(3),select(4)];
  const position=tunnel(Buffer.from('020052780000001d7701c24d357e05','hex'));
  const keepAlive=tunnel(Buffer.from('3600000000','hex'));
  const delay=monitorEventLoopDelay({resolution:1});delay.enable();
  let received=0;const started=Date.now();
  // Each tick: every player sends one weapon switch, three position updates and a keep-alive.
  await new Promise(resolve=>{
    const tick=()=>{
      if(Date.now()-started>=seconds*1000)return resolve();
      for(const client of clients) {
        soe.emit('appdata',client,switches[received%3],false);
        for(let n=0;n<3;n++)soe.emit('appdata',client,position,false);
        soe.emit('appdata',client,keepAlive,false);received+=5;
      }
      setImmediate(tick);
    };
    tick();
  });
  delay.disable();
  const elapsed=(Date.now()-started)/1000;
  gateway.close();await log.close();protocol.free?.();
  const logBytes=fs.statSync(logFile).size;fs.unlinkSync(logFile);
  return {players,seconds:Number(elapsed.toFixed(2)),spawnPackets,spawnKB:Math.round(spawnBytes/1024),
    receivedPerSecond:Math.round(received/elapsed),repliesPerSecond:Math.round((sentPackets-spawnPackets)/elapsed),
    replyKBPerSecond:Math.round((sentBytes-spawnBytes)/1024/elapsed),
    eventLoopStallMs:{mean:Number((delay.mean/1e6).toFixed(2)),p99:Number((delay.percentile(99)/1e6).toFixed(2)),max:Number((delay.max/1e6).toFixed(2))},
    logKB:Math.round(logBytes/1024)};
}
module.exports={run};
if(require.main===module)
  run({players:Number(process.argv[2])||100,seconds:Number(process.argv[3])||5})
    .then(result=>{console.log(JSON.stringify(result,null,1));process.exit(0);})
    .catch(error=>{console.error(error);process.exit(1);});
