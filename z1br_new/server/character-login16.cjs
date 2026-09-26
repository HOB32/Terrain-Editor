const {randomBytes}=require('node:crypto');
const path=require('node:path');
const {Reader,Writer}=require('./login16.cjs');

function clientDiagnostic(payload) {
  if(payload[0]!==0x41||payload.length>16384) return;
  try {
    const r=new Reader(payload); r.byte();
    const file=r.string(),message=r.string();
    // BR diagnostics may append metadata after these two bounded strings.
    const clean=value=>value.replace(/\b(?:ticket|sessionid|password|authorization|token)\s*[:=]\s*[^,;\r\n]+/gi,'[redacted]')
      .replace(/[A-Za-z0-9_-]{43,}/g,'[redacted]').slice(0,2048);
    return {file:clean(file),message:clean(message)};
  } catch { return; }
}

function parseRequest(data) {
  if(!Buffer.isBuffer(data)||data.length>65536) throw new Error('Invalid character-login request');
  const r=new Reader(data);
  if(r.byte()!==7) throw new Error('Expected character-login request');
  const id=r.take(8).readBigUInt64LE().toString();
  const serverId=r.take(8).readBigUInt64LE().toString();
  r.take(r.uint32()); r.end(); // Client application data is not persisted.
  return {id,serverId};
}
function loginPayload(character,{ticket,key,port=1117}) {
  // BR1315 readers 0x1426f22a0 and 0x1418c8cc0; constructor 0x1418ca2d0.
  return new Writer(0x95).uint8(13).uint32(0)
    .string(`127.0.0.1:${port}`).string(ticket).blob(key).uint32(3)
    .uint64(character.id).uint64(1).string('local').string(character.name).string('').uint64(0).finish();
}
function reply(character,{ticket,key,port=1117}) {
  const payload=loginPayload(character,{ticket,key,port});
  return new Writer(8).uint64(character.id).uint64(character.serverId).uint32(1).blob(payload).finish();
}
function attachGateway(soe,protocol,log,{now=Date.now,settings,world={},key}={}) {
  const tickets=new Map(), authenticated=new WeakMap(), accounts=new WeakMap(), connections=new WeakMap(), movementSamples=new WeakMap();
  // Diagnostic captures are bounded per connection so input spam cannot flood the log.
  const captureBudget=require('./packet-gate1315.cjs').limiter({perSecond:20,burst:40});
  let connectionCount=0;
  const emit=(event,fields={})=>log(JSON.stringify({event,...fields}));
  // What the client asked for, named. An unanswered request is the usual reason a gameplay
  // feature does nothing, so this is the standing checklist of what is still not implemented.
  const census=new Map();
  const censusTimer=setInterval(()=>{
    if(!census.size)return;
    const names=require('./packet-names1315.cjs');
    const rows=[...census.entries()].sort((a,b)=>b[1]-a[1]).map(([key,count])=>({
      count,packet:names.describe(Buffer.from([key>>8,key&0xff]))?.label||`family ${names.hex(key>>8)}`}));
    census.clear();
    emit('client-request-census',{window:'15s',requests:rows});
  },15000);
  censusTimer.unref?.();
  soe.on('appdata',(client,data,isRaw)=>{
    try {
      if(isRaw) {
        if(authenticated.has(client)) emit('world-packet',{bytes:data.length,header:Buffer.from(data).subarray(0,4).toString('hex')});
        return;
      }
      const packet=require('./packet-gate1315.cjs').parse(protocol,data);
      if(!packet.name){emit('world-packet-invalid',{bytes:data.length});return;}
      if(packet.name==='LoginRequest') {
        const grant=tickets.get(packet.ticket);
        let id; try {id=BigInt(packet.character_id).toString();} catch {id='';}
        const valid=grant&&grant.expires>now()&&grant.id===id&&packet.client_protocol==='ClientProtocol_1315';
        if(!valid) {emit('world-login-rejected'); return;}
        tickets.delete(packet.ticket);
        authenticated.set(client,grant.character);accounts.set(client,grant.accountId);connections.set(client,++connectionCount);
        soe.setEncryption(client,true);
        soe.sendAppData(client,protocol.pack_login_reply_packet(true));
        emit('world-gateway-login',{connection:connectionCount,mode:grant.character?.worldMode||world.mode||'lobby',accountId:grant.accountId,characterId:id,protocol:packet.client_protocol,gameplayReady:false});
        require('./world1315.cjs').initialize(
          payload=>soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(payload,0)),log,grant.character,settings,
          grant.character?.worldMode?{mode:grant.character.worldMode}:world);
      } else if(packet.name==='TunnelPacket'&&authenticated.has(client)) {
        const payload=Buffer.from(packet.tunnel_data);
        emit('world-packet',{connection:connections.get(client),bytes:payload.length,channel:packet.channel,header:payload.subarray(0,4).toString('hex')});
        // Count every inbound packet by family+subtype for the census. Keyed by number, not by
        // name: resolving the name costs a string build per packet and this runs on the hot path.
        census.set(payload[0]*256+(payload[1]??0),(census.get(payload[0]*256+(payload[1]??0))||0)+1);
        // Movement diagnostics: the first position updates of each connection in full.
        // Requests the local server does not answer yet: item use (drag/drop, equip),
        // weapon fire/reload, stance. Captured in full so the layouts can be decoded.
        const capture=[0x9b,0x72,0x76,0xe4,0x0f,0x11].includes(payload[0])&&captureBudget(client);
        const named=()=>require('./packet-names1315.cjs').describe(payload)?.label;
        if(!capture);
        else if([0x9b,0x72,0x76,0xe4].includes(payload[0])&&payload.length<=256)
          emit('client-request',{family:payload[0],name:named(),channel:packet.channel,data:payload.toString('hex')});
        else if(payload[0]===0x0f&&payload.length<=64&&[0x20,0x64].includes(payload[1]))
          emit('client-request',{family:0x0f,name:named(),channel:packet.channel,data:payload.toString('hex')});
        else if(payload[0]===0x11&&payload[1]===0x44&&payload.length<=128)
          emit('client-request',{family:0x11,name:named(),channel:packet.channel,data:payload.toString('hex')});
        if(packet.channel===2&&payload.length<=64) {
          const seen=(movementSamples.get(client)||0)+1;movementSamples.set(client,seen);
          if(seen<=40) emit('world-position-sample',{connection:connections.get(client),data:payload.toString('hex')});
        }
        const diagnostic=clientDiagnostic(payload);
        if(diagnostic) emit('client-diagnostic',diagnostic);
      } else if(packet.name==='Logout') authenticated.delete(client);
    } catch {emit('world-packet-invalid',{bytes:data.length});}
  });
  // Lobby-to-world transfer: the lobby answers on the client's behalf with the
  // same LoginBase 95/0d handoff the login server would have produced.
  const transfer=(client,serverId)=>{
    const current=authenticated.get(client);
    if(!key||!current||serverId!==2)return;
    const character={...current,serverId:String(serverId),worldMode:'combat'};
    return loginPayload(character,{key,ticket:gateway.issue(character.id,character,accounts.get(client))});
  };
  require('./world-login1315.cjs').attach(soe,protocol,log,authenticated,{transfer});
  const stopCombat=require('./combat-runtime1315.cjs').attach(soe,protocol,log,authenticated,{defaultMode:world.mode});
  // Answering these two is what makes the Exit button and the HUD inventory respond at all: both
  // requests expire client-side when the server stays silent.
  const stopLogout=require('./logout1315.cjs').attach(soe,protocol,log,authenticated,{});
  const stopItemUse=require('./item-use1315.cjs').attach(soe,protocol,log,authenticated,{defaultMode:world.mode});
  // Unanswered, a reload leaves the weapon pending for good - it will not fire and will not
  // reload again, which is what "reload breaks the weapon" is.
  const stopWeapons=require('./weapon-runtime1315.cjs').attach(soe,protocol,log,authenticated,{defaultMode:world.mode});
  require('./menu-scene1315.cjs').attach(soe,protocol,log,authenticated,{defaultMode:world.mode});
  require('./admin1315.cjs').attach(soe,protocol,log,authenticated,{defaultMode:world.mode});
  // Moderator Menu: tracks who is online for the in-game menu (served by local-gateway /modmenu).
  require('./modmenu1315.cjs').attach(soe,protocol,log,authenticated,{defaultMode:world.mode});
  // After menu-scene/combat-runtime: their ClientIsReady payloads must precede ZoneDoneSendingInitialData.
  require('./world-runtime1315.cjs').attach(soe,protocol,log,authenticated);
  const gateway={close(){clearInterval(censusTimer);stopCombat();stopLogout();stopItemUse();stopWeapons();},issue(id,character,accountId) {
    if(character&&character.id!==id) throw new Error('World ticket character mismatch');
    for(const [ticket,grant] of tickets) if(grant.expires<=now()||grant.id===id) tickets.delete(ticket);
    const ticket=randomBytes(32).toString('base64url');
    tickets.set(ticket,{id,character:character&&Object.freeze({...character}),accountId,expires:now()+120000});
    return ticket;
  }};
  return gateway;
}
let service;
function getGateway(log) {
  if(service) return service;
  service=(async()=>{
    const paths=require('./local-paths.cjs'),root=paths.serverRoot();
    const {SOEServer}=paths.serverModule('out/servers/SoeServer/soeserver.js',root);
    const {GatewayProtocol}=paths.h1emuCore(root);
    const key=randomBytes(32),soe=new SOEServer(1117,key);
    soe._serverAddress='127.0.0.1'; soe._serverAddressV6='::1';
    soe._useEncryption=false;
    const gateway=attachGateway(soe,new GatewayProtocol(),log,{key,world:{mode:process.env.Z1BR_WORLD==='combat'?'combat':'lobby'}});
    await new Promise((resolve,reject)=>{
      soe._connection.once('listening',resolve);
      soe._connection.once('error',reject);
      soe.start(2,512);
    });
    log(JSON.stringify({event:'world-gateway-ready',address:'127.0.0.1:1117',gameplayReady:false}));
    return {...gateway,key};
  })();
  return service;
}
async function handle(data,storeFile,log,{gatewayFactory=getGateway,accountId}={}) {
  const request=parseRequest(data);
  const stored=require('./characters16.cjs').readCharacters(storeFile)
    .find(c=>c.id===request.id&&(c.serverId===request.serverId||request.serverId==='2'));
  if(!stored) throw new Error('Character does not belong to this local account');
  const character={...stored,serverId:request.serverId,...(request.serverId==='2'?{worldMode:'combat'}:{})};
  const gateway=await gatewayFactory(log);
  return reply(character,{key:gateway.key,ticket:gateway.issue(character.id,character,accountId)});
}
module.exports={parseRequest,reply,loginPayload,attachGateway,handle,clientDiagnostic};
