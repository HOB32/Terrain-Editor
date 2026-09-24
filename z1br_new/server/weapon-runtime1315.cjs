// Reloading, and why it left the weapon unusable.
//
// The client asks to reload and waits. With no answer the weapon stays in a pending reload for
// good - it will not fire and will not reload again. The request was invisible in the logs for a
// long time because the client nests it inside a MultiWeapon envelope, so the outer subtype reads
// as 0x1f and the real one is a packet deeper.
//
// The envelope (handler 0x140f019a0, family byte re-read at 0x140f01a26):
//
//     72 | u32 gameTime | u8 subtype | fields
//
// and 0x1f MultiWeapon is `u32 count`, then per packet `u32 size` + a complete inner envelope.
// Captured from real sessions:
//
//     ReloadRequest         72 366d0000 07 0100000000000072              13 bytes, weapon guid only
//     SwitchFireModeRequest 72 0f690000 0c 0100000000000072 00010000     18 bytes
//     AimBlockedNotify      72 a86f0000 27 0100000000000072 01           15 bytes
//     FireStateUpdate       72 4d580000 01 0100000000000072 110000000000000000
//
// 0x7200000000000001 is the guid this server issues for the first loadout weapon, which is what
// confirms the guid field and its position.
//
// The reply is Weapon.Reload, subtype 0x08, reader 0x140e2e290, 34 bytes including the envelope:
//
//     72 | u32 gameTime | 08 | u64 weaponGuid | u32 | u32 | u32 | u64
//
// The consumer is 0x1419847e0, and the four numeric fields are now identified there:
//
//     wire 14  u32  projectile count      stored to weapon+0x18c, only on the equal-counter path
//     wire 18  u32  MAGAZINE after reload compared with GetAmmoCount 0x142862aa0 and written by
//                                         SetAmmoCount 0x14286a990 at 0x1419848e8
//     wire 22  u32  reserve               stored to weapon+0x2e0
//     wire 26  u64  reload sequence       compared with weapon+0x1a0 at 0x14198482b
//
// If the client disagrees with the magazine it answers with subtype 0x28 AmmoCountAcknowledge
// {u64 guid, u32 clientCount, u32 serverCount}, which is logged below - a free correctness check.
//
// IMPORTANT: 0x1f MultiWeapon is NOT accepted inbound by this client (index table 0xf026a8), so
// replies go out one at a time and are never batched the way the client batches its own.
const RELOAD_REQUEST=0x07,RELOAD=0x08,MULTI_WEAPON=0x1f;
const SWITCH_FIRE_MODE=0x0c,AIM_BLOCKED=0x27,FIRE_STATE=0x01;
const RELOAD_INTERRUPT=0x09,AMMO_ACKNOWLEDGE=0x28;
const ENVELOPE=6; // family byte + u32 game time + subtype byte

// Walk an envelope, unwrapping MultiWeapon, and return the leaf sub-packets.
function unwrap(payload,depth=0) {
  if(!Buffer.isBuffer(payload)||payload.length<ENVELOPE||payload[0]!==0x72||depth>4)return [];
  const gameTime=payload.readUInt32LE(1),subtype=payload[5];
  if(subtype!==MULTI_WEAPON)return [{gameTime,subtype,body:payload.subarray(ENVELOPE)}];
  let at=ENVELOPE;
  if(payload.length<at+4)return [];
  const count=payload.readUInt32LE(at);at+=4;
  if(count>32)return [];
  const out=[];
  for(let index=0;index<count;index++) {
    if(payload.length<at+4)break;
    const size=payload.readUInt32LE(at);at+=4;
    if(size>1024||payload.length<at+size)break;
    out.push(...unwrap(payload.subarray(at,at+size),depth+1));
    at+=size;
  }
  return out;
}
function weaponGuid(packet) {
  return packet.body.length>=8?packet.body.readBigUInt64LE(0):undefined;
}
function reload(gameTime,guid,{projectiles=0,magazine=0,reserve=0,reloadCount=0}={}) {
  const out=Buffer.alloc(34);
  out[0]=0x72;out.writeUInt32LE(gameTime>>>0,1);out[5]=RELOAD;
  out.writeBigUInt64LE(guid,6);
  out.writeUInt32LE(projectiles>>>0,14);
  out.writeUInt32LE(magazine>>>0,18);
  out.writeUInt32LE(reserve>>>0,22);
  out.writeBigUInt64LE(BigInt(reloadCount),26);
  return out;
}

// What is actually in each gun and each ammo pool. The clip sizes come from the weapon
// definitions this server already issues, so a reload moves real rounds rather than refilling
// from nowhere.
function ammoState(loadout=require('./weapons1315.cjs').DEFAULT_LOADOUT) {
  const weapons=require('./weapons1315.cjs');
  const magazines=new Map(),reserves=new Map(),ofWeapon=new Map(),sequences=new Map();
  let serial=0n;
  for(const entry of [...loadout.slots,...loadout.inventory.map(weapon=>({slot:0,weapon}))]) {
    const definition=weapons.WEAPONS[entry.weapon];
    if(!definition)continue;
    const guid=0x7200000000000000n+(++serial);
    magazines.set(guid,definition.clip);
    ofWeapon.set(guid,definition);
  }
  for(const [item,count] of Object.entries(loadout.ammo))reserves.set(Number(item),count);
  return {magazines,reserves,ofWeapon,sequences,
    // A reload tops the magazine up from the matching reserve pool, and no further.
    //
    // `sequence` is not decoration. 0x1419847e0 compares it against the weapon's own counter at
    // weapon+0x1a0 and only takes the apply path - SetAmmoCount with the magazine field - when it
    // is STRICTLY GREATER. An equal counter applies the counts only when the weapon is already in
    // a reload state with a non-zero projectile field, and a lower one is discarded as stale. So a
    // constant counter clears the busy flag (that store is unconditional) while never writing the
    // ammo: the weapon looks free but holds nothing, dry-fires, and asks to reload again forever.
    // That is precisely the "reload breaks the weapon" loop, and why the HUD sat at 0 rounds.
    perform(guid) {
      const definition=ofWeapon.get(guid);
      if(!definition)return;
      const magazine=magazines.get(guid)??0;
      const reserve=reserves.get(definition.ammo)??0;
      const moved=Math.max(0,Math.min(definition.clip-magazine,reserve));
      magazines.set(guid,magazine+moved);
      reserves.set(definition.ammo,reserve-moved);
      const sequence=(sequences.get(guid)??0)+1;
      sequences.set(guid,sequence);
      return {magazine:magazine+moved,reserve:reserve-moved,moved,definition,sequence};
    },
    spend(guid,rounds=1) {
      const magazine=magazines.get(guid);
      if(magazine===undefined)return;
      magazines.set(guid,Math.max(0,magazine-rounds));
    }};
}

const ATTACHED=Symbol.for('z1br.local.weaponRuntime');
function attach(soe,protocol,log,authenticated,{defaultMode}={}) {
  if(soe[ATTACHED])soe.removeListener('appdata',soe[ATTACHED]);
  const states=new WeakMap();
  // A held reload key repeats; the ceiling is far above any real reload rate.
  const budget=require('./packet-gate1315.cjs').limiter({perSecond:10,burst:10});
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client))return;
    if((authenticated.get(client)?.worldMode||defaultMode)!=='combat')return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket')return;
    const payload=Buffer.from(packet.tunnel_data);
    if(payload[0]!==0x72||payload.length>2048)return;
    let state=states.get(client);
    if(!state){state=ammoState();states.set(client,state);}
    const send=value=>soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(value,0));
    for(const inner of unwrap(payload)) {
      const guid=weaponGuid(inner);
      if(inner.subtype===RELOAD_REQUEST) {
        if(guid===undefined){log(JSON.stringify({event:'weapon-reload-malformed'}));continue;}
        if(!budget(client))continue;
        const result=state.perform(guid);
        if(!result) {
          log(JSON.stringify({event:'weapon-reload-unknown',guid:guid.toString(16)}));
          continue;
        }
        send(reload(inner.gameTime,guid,{projectiles:0,magazine:result.magazine,
          reserve:result.reserve,reloadCount:result.sequence}));
        log(JSON.stringify({event:'weapon-reload',weapon:result.definition.name,
          moved:result.moved,magazine:result.magazine,reserve:result.reserve,
          sequence:result.sequence}));
      } else if(inner.subtype===FIRE_STATE) {
        // The client is authoritative about its own trigger; this only keeps the magazine honest
        // so the next reload moves the right number of rounds.
        if(guid!==undefined)state.spend(guid,0);
      } else if(inner.subtype===AMMO_ACKNOWLEDGE&&inner.body.length>=16) {
        // The client only sends this when its own magazine disagrees with ours, so it is the
        // cheapest possible check that the reload numbers are landing.
        log(JSON.stringify({event:'weapon-ammo-mismatch',guid:inner.body.readBigUInt64LE(0).toString(16),
          client:inner.body.readUInt32LE(8),server:inner.body.readUInt32LE(12)}));
      } else if(inner.subtype===SWITCH_FIRE_MODE||inner.subtype===AIM_BLOCKED||inner.subtype===RELOAD_INTERRUPT) {
        // Recorded, not answered: no reply layout for these is recovered yet, and this client
        // does not accept a guessed one twice.
        log(JSON.stringify({event:'weapon-unanswered',subtype:inner.subtype,
          bytes:inner.body.length}));
      }
    }
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
  return ()=>soe.removeListener('appdata',handler);
}
module.exports={RELOAD_REQUEST,RELOAD,MULTI_WEAPON,SWITCH_FIRE_MODE,AIM_BLOCKED,FIRE_STATE,
  RELOAD_INTERRUPT,AMMO_ACKNOWLEDGE,
  ENVELOPE,unwrap,weaponGuid,reload,ammoState,attach};
