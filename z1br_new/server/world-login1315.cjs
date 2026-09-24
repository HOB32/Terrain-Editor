const {buildServerList}=require('./login16.cjs');
// Native BR1315 0x1418c9c60 reads the same server array as LoginUdp_16,
// under world LoginBase subtype 12. LoginUDP is gone after entering the lobby.
function serverList(){
  return Buffer.concat([Buffer.from([0x95,12]),buildServerList({training:true}).subarray(1)]);
}
// PlayerWorldTransferRequest (d9: u32 server, u32, u64 character, u8, u32) only
// queues the client. Native reader 0x140e23880 takes the reply as
// da | u8 result | u32 server; consumer 0x1413831b0 treats result 1 as "queued"
// (queue state 9) while result 0 drops the queue without logging in. The queue
// is left by LoginBase subtype 4 PostQueueNotify (reader 0x1418c9fb0:
// 95 04 | u32 | u64 server | u8), whose handler 0x141380030 then issues the
// normal opcode-7 character login for that server.
function queueExit(serverId){
  const transfer=Buffer.alloc(6);transfer[0]=0xda;transfer[1]=1;transfer.writeUInt32LE(serverId,2);
  const notify=Buffer.alloc(15);notify[0]=0x95;notify[1]=4;
  notify.writeBigUInt64LE(BigInt(serverId),6);notify[14]=1;
  return [transfer,notify];
}
const ATTACHED=Symbol.for('z1br.local.worldLogin');
function attach(soe,protocol,log,authenticated,{applyCurrent=false,transfer}={}){
  if(soe[ATTACHED])soe.removeListener('appdata',soe[ATTACHED]);
  const advertised=new WeakSet();
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client))return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket')return;
    const payload=Buffer.from(packet.tunnel_data);
    if(!advertised.has(client)&&(applyCurrent||payload.length===1&&payload[0]===4)){
      soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(serverList(),0));
      advertised.add(client);log(JSON.stringify({event:'world-server-list',hosts:2,trainingMode:31}));
    }
    if([0x95,0xd9,0xdb,0xdc].includes(payload[0])&&payload.length<=256)
      log(JSON.stringify({event:'world-login-request',data:payload.toString('hex')}));
    if(payload[0]===0xd9&&payload.length>=5){
      const serverId=payload.readUInt32LE(1);
      // The client only re-logs in by itself when it still has a login-server
      // session (it logs out after reaching the lobby). Hand the 95/0d world
      // handoff over directly; native 0x1418caac0 stores it in the login API
      // exactly as it does for the LoginUdp reply.
      const handoff=transfer?.(client,serverId);
      const replies=handoff?[queueExit(serverId)[0],handoff]:queueExit(serverId);
      for(const reply of replies)
        soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(reply,0));
      log(JSON.stringify({event:'world-queue-exit',serverId,handoff:Boolean(handoff)}));
    }
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
}
module.exports={serverList,queueExit,attach};


