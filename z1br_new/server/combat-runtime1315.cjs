// Local PracticeZone runtime. Native packet layouts are documented in PROTOCOL-NOTES.
const ATTACHED=Symbol.for('z1br.local.combatRuntime');
function attach(soe,protocol,log,authenticated,{defaultMode}={}) {
  if(soe[ATTACHED])soe.removeListener('appdata',soe[ATTACHED]);
  const initialized=new WeakSet(),hands=new WeakMap();
  // Four switches a second is faster than the equip animation; anything beyond that settles.
  const switchBudget=require('./packet-gate1315.cjs').limiter({perSecond:4,burst:2});
  const SWITCH_SETTLE_MS=250;
  // Deferred switches are owned here so a logout or shutdown can never leave one to fire at a
  // connection that no longer exists.
  const timers=new Set();let closed=false;
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client))return;
    if((authenticated.get(client)?.worldMode||defaultMode)!=='combat')return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket')return;
    const payload=Buffer.from(packet.tunnel_data),character=authenticated.get(client);
    const send=value=>soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(value,0));
    // Weapon hotkeys / mouse wheel. Unanswered, the client keeps the old weapon and the pending
    // switch leaves it reporting the weapon as busy. Mashing the keys must not queue a reply per
    // press: a repeat of the current slot is ignored, bursts collapse to the newest request, and
    // the packets for a slot are built once per connection.
    const wanted=require('./weapons1315.cjs').parseSelectSlot(payload);
    if(wanted!==undefined&&initialized.has(client)){
      const hand=hands.get(client);
      const apply=()=>{
        const slot=hand.pending;hand.pending=undefined;
        if(slot===undefined||slot===hand.current)return;
        if(!hand.built.has(slot))hand.built.set(slot,require('./weapons1315.cjs').selectSlot(character,slot,undefined,log)||null);
        const switched=hand.built.get(slot);
        if(switched){for(const [,value] of switched)send(value);hand.current=slot;}
        const refused=switchBudget.dropped(client);
        log(JSON.stringify({event:'combat-select-slot',slot,switched:Boolean(switched),...(refused?{coalesced:refused}:{})}));
      };
      // The deferred reply spends a token too, so the ceiling is the bucket's, not double it.
      const settle=()=>{
        timers.delete(hand.timer);hand.timer=undefined;
        if(closed||!authenticated.has(client)||hand.pending===undefined)return;
        if(switchBudget(client))apply();else defer();
      };
      const defer=()=>{if(!hand.timer){hand.timer=setTimeout(settle,SWITCH_SETTLE_MS);hand.timer.unref?.();timers.add(hand.timer);}};
      hand.pending=wanted;
      if(wanted===hand.current){hand.pending=undefined;return;}
      if(!hand.timer&&switchBudget(client))apply();else defer();
      return;
    }
    if(packet.channel===0&&payload.length===1&&payload[0]===4&&!initialized.has(client)){
      // Every world connection needs its own material catalogue; it is not
      // retained reliably across the frontend-to-gameplay handoff.
      send(require('./material-reference1315.cjs').materialPacket());
      send(require('./preview-inventory1315.cjs').manager());
      const skins=require('./preview-selection1315.cjs').wornSelections(character);
      send(require('./appearance1315.cjs').manager(skins));
      // state/combat-strategy.json {"weapons":false} falls back to the unarmed spawn without a restart.
      let armed=true;
      try{armed=JSON.parse(require('node:fs').readFileSync(require('node:path').join(__dirname,'state','combat-strategy.json'),'utf8')).weapons!==false;}catch{}
      if(armed){
        // WeaponDefinitions first: weapon items capture their definition pointer when created.
        for(const [name,packet] of require('./weapons1315.cjs').packets(character,undefined,log)){
          send(packet);log(JSON.stringify({event:'combat-loadout',name,bytes:packet.length}));
        }
      } else {
        // Unarmed spawn still has to be the same character: the wardrobe is dressed here too,
        // because without it this branch sent the player in starter clothing.
        let worn;
        try{worn=require('./outfit1315.cjs').resolve(character);}
        catch(error){log(JSON.stringify({event:'combat-outfit-failed',message:error.message}));}
        send(require('./equipment1315.cjs').equipment(character,undefined,worn));
      }
      send(require('./menu-scene1315.cjs').visibleCharacter(character));
      const stats=require('./stats1315.cjs').updateStat();
      send(stats);log(JSON.stringify({event:'combat-stats',count:require('./stats1315.cjs').STATS.length,bytes:stats.length}));
      // Health and stamina. Without a stamina resource the stamina speed modifiers stay at 1.0 and
      // the player cannot sprint, and the HUD bars have nothing behind them.
      for(const [name,packet] of require('./resources1315.cjs').spawn(character)) {
        send(packet);log(JSON.stringify({event:'combat-resources',name,bytes:packet.length}));
      }
      send(require('./admin1315.cjs').chatText('Local ADMIN online. Type /help for commands.'));
      hands.set(client,{current:require('./weapons1315.cjs').DEFAULT_LOADOUT.current,pending:undefined,timer:undefined,built:new Map()});
      initialized.add(client);
      log(JSON.stringify({event:'combat-initialized',zone:'PracticeZone',characterId:character.id}));
    }
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
  return ()=>{closed=true;for(const timer of timers)clearTimeout(timer);timers.clear();soe.removeListener('appdata',handler);};
}
module.exports={attach};
