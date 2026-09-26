// BR1315 0x140f862a0 waits for initial data, preload completion and proximity
// completion. Handlers 0x140efa49c/0x140efa509 consume the two ClientUpdate packets.
const ATTACHED=Symbol.for('z1br.local.worldRuntime');
// These ClientUpdate packets use u8 family, u16 LE subtype, then fields. Other
// families differ: Equipment and Character use byte subtypes. The 2016 protocol writes
// ClientUpdate.DoneSendingPreloadCharacters as 11 19 00 <bool> (opcode literal 0x111900) and the BR1315
// registry keeps the same spare byte (0x18001100 / 0x31001100). Sending a one-byte subtype ("111801")
// makes the client read subtype 0x0118, drop the packet, and wait forever with
// ReceivedPreloadDonePacket=0 NetworkProximityUpdateComplete=0 (see WaitForWorldReady in the client log).
function confirmReady(send,log,profileId=270) {
  const profile=require('./profile-reference1315.cjs').profilePacket(profileId);
  send(profile);log(JSON.stringify({event:'world-reply',name:'ProfileDefinitions',bytes:profile.length,profileId}));
  for(const [name,hex] of [
    ['DoneSendingPreloadCharacters','11180001'],
    ['NetworkProximityUpdatesComplete','113100'],
    ['ZoneDoneSendingInitialData','05']
  ]) {
    const packet=Buffer.from(hex,'hex');send(packet);
    log(JSON.stringify({event:'world-reply',name,bytes:packet.length}));
  }
}
function attach(soe,protocol,log,authenticated,{resumeReady=false}={}) {
  if(soe[ATTACHED]) soe.removeListener('appdata',soe[ATTACHED]);
  const state=new WeakMap();
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client)) return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket'||packet.channel!==undefined&&packet.channel!==0) return;
    const payload=Buffer.from(packet.tunnel_data);
    let session=state.get(client);
    if(!session) {session={ready:false,finished:false};state.set(client,session);}
    const send=value=>soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(value,0));
    if(resumeReady&&!session.ready || payload.length===1&&payload[0]===4&&!session.ready) {
      confirmReady(send,log,authenticated.get?.(client)?.profileId??270);session.ready=true;
      log(JSON.stringify({event:'world-ready-confirmed'}));
    }
    // The client re-requests the game clock until it is answered (14-byte 1b packet).
    if(payload.length===14&&payload[0]===0x1b) {
      // The same zone clock as at login (the season's night in its zone, else the time of day).
      const mode=authenticated.get?.(client)?.worldMode||(process.env.Z1BR_WORLD==='combat'?'combat':'lobby');
      // a moderator's time (Moderator Menu dragger) holds until they change it again
      send(require('./modmenu1315.cjs').clockOverride(client)||require('./world1315.cjs').clockFor({mode}));
      if(!session.synced){session.synced=true;log(JSON.stringify({event:'world-time-synced'}));}
    }
    // Observed BR1315 completion is 02 <bool> on reliable channel 0.
    if(payload.length===2&&payload[0]===2&&payload[1]<=1&&session.ready&&!session.finished) {
      session.finished=true;
      log(JSON.stringify({event:'world-client-finished-loading'}));
    }
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
  return ()=>{soe.removeListener('appdata',handler);if(soe[ATTACHED]===handler) delete soe[ATTACHED];};
}
module.exports={confirmReady,attach};
