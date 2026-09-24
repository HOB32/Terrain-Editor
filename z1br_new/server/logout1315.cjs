// The Exit button.
//
// The client sends Command.StartLogoutRequest - `09 4c 00 | u8 | u8`, captured as `094c000000`.
// It was in the session logs from the start, but family 0x09 is routed to the admin console, which
// saw an unrecognised command hash and dropped it, so the button did nothing and the player had to
// close the window (`Regular Shutdown likely from the close button ... reason AltF4`).
//
// The writer is 0x140f325be inside 0x140f32510, reached from the UI bindings at 0x1416b3160 and
// 0x1416b3270, both of which fire EVENT_PLAYER_EXITED_MATCH first. Two replies end the session:
//
//   ClientUpdate.StartTimer  11 2c 00 | u32 stringId | u32 timeMs | u32 length + utf8
//     case 0x140efabf3, reader 0x140e4d010. Field offsets 0x140e4d0bb / 0x140e4d0d4 /
//     0x140e4d0f2. The case passes r9d = 0, so the length must be exact - no trailing bytes.
//     `stringId` goes to the string-hash manager and `timeMs` becomes the HUD countdown; zero
//     hides the timer. h1emu's 2016 server uses stringId 0 and 10000 ms, which is the game's own
//     leave-match countdown.
//
//   ClientUpdate.CompleteLogoutProcess  11 2d 00 | u8   (exactly 4 bytes)
//     case 0x140efacd9, reader 0x140e4c170, the bool read at 0x140e4c214. Trailing bytes and
//     truncation are both rejected.
//
// Two things worth knowing before trusting this end to end:
//
//   * The 2016 schema for CompleteLogoutProcess has NO fields; BR1315 added this bool and its
//     meaning is not recovered. It plausibly selects "back to character select" versus something
//     harsher, so the default here is 0 and it is configurable rather than guessed at in code -
//     flipping it costs a restart, not an edit.
//   * 0x140efad20 requires a live login-server object; without one the client logs "Could not
//     return to character select, not using login server" and takes run-state 0x23 instead of
//     0x1d. This client drops its LoginUdp connection once it reaches the lobby, so the exit may
//     still fail after being answered correctly. The handler logs what happens next so the next
//     run says which case this is.
const {Writer}=require('./login16.cjs');
const fs=require('node:fs');
const path=require('node:path');

const START_LOGOUT=Object.freeze({family:0x09,subtype:0x4c});
const DEFAULTS=Object.freeze({exitTimerMs:10000,exitMessage:'',exitStringId:0,completeFlag:0});

function settings(stateRoot=path.join(__dirname,'state')) {
  // Read per request so the timer and the unrecovered flag can be changed between attempts.
  try {
    const saved=JSON.parse(fs.readFileSync(path.join(stateRoot,'combat-strategy.json'),'utf8'));
    const clamp=(value,low,high,fallback)=>
      Number.isInteger(value)&&value>=low&&value<=high?value:fallback;
    return {exitTimerMs:clamp(saved.exitTimerMs,0,60000,DEFAULTS.exitTimerMs),
      exitStringId:clamp(saved.exitStringId,0,0xffffffff,DEFAULTS.exitStringId),
      completeFlag:clamp(saved.completeFlag,0,255,DEFAULTS.completeFlag),
      exitMessage:typeof saved.exitMessage==='string'&&saved.exitMessage.length<=200
        ?saved.exitMessage:DEFAULTS.exitMessage};
  } catch {return {...DEFAULTS};}
}

function isLogoutRequest(payload) {
  return payload?.length>=3&&payload[0]===START_LOGOUT.family&&
    payload[1]===START_LOGOUT.subtype&&payload[2]===0&&payload.length<=16;
}
function startTimer({stringId=0,timeMs=10000,message=''}={}) {
  const w=new Writer(0x11);w.parts.push(Buffer.from([0x2c,0]));
  return w.uint32(stringId).uint32(timeMs).string(message).finish();
}
function completeLogout(flag=0) {
  const w=new Writer(0x11);w.parts.push(Buffer.from([0x2d,0]));
  return w.byte(Boolean(flag)).finish();
}

const ATTACHED=Symbol.for('z1br.local.logout');
function attach(soe,protocol,log,authenticated,{stateRoot}={}) {
  if(soe[ATTACHED]){soe.removeListener('appdata',soe[ATTACHED].handler);
    for(const timer of soe[ATTACHED].timers)clearTimeout(timer);}
  const timers=new Set(),pending=new WeakSet();
  let closed=false;
  const handler=(client,data,isRaw)=>{
    if(isRaw||closed||!authenticated.has(client))return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket')return;
    const payload=Buffer.from(packet.tunnel_data);
    if(!isLogoutRequest(payload))return;
    // A second press while the countdown runs must not start a second countdown.
    if(pending.has(client)){log(JSON.stringify({event:'logout-already-pending'}));return;}
    pending.add(client);
    const {exitTimerMs,exitStringId,exitMessage,completeFlag}=settings(stateRoot);
    const send=value=>soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(value,0));
    send(startTimer({stringId:exitStringId,timeMs:exitTimerMs,message:exitMessage}));
    log(JSON.stringify({event:'logout-started',timerMs:exitTimerMs,request:payload.toString('hex')}));
    const finish=()=>{
      timers.delete(timer);
      if(closed||!authenticated.has(client))return;
      send(completeLogout(completeFlag));
      log(JSON.stringify({event:'logout-completed',flag:completeFlag,
        note:'if the client stays in the zone, 0x140efad20 rejected it for having no login server'}));
    };
    const timer=setTimeout(finish,exitTimerMs);
    timer.unref?.();timers.add(timer);
  };
  soe[ATTACHED]={handler,timers};soe.on('appdata',handler);
  return ()=>{closed=true;for(const timer of timers)clearTimeout(timer);timers.clear();
    soe.removeListener('appdata',handler);};
}
module.exports={START_LOGOUT,DEFAULTS,settings,isLogoutRequest,startTimer,completeLogout,attach};
