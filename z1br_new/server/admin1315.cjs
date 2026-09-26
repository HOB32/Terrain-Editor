// Local admin console. The loopback account is the only account, so it is always admin.
// Input: Command.ExecuteCommand / ZoneExecuteCommand (09 4000 / 09 4100: u32 name hash,
// string arguments) and chat text beginning with "/" or "!". Replies use Chat.ChatText
// (06 0500 | string | u32 | 4-byte colour | u32 | bool | bool), checked against native
// reader 0x1416fc9d0. Every command only emits packets whose layouts are recovered.
const {Writer}=require('./login16.cjs');
const weapons=require('./weapons1315.cjs');
const stats=require('./stats1315.cjs');

function flhash(text) { // Forgelight command-name hash (same routine h1emu uses)
  let a=0,b=0;
  for(let i=0;i<text.length;i++){a=b+text.charCodeAt(i);b=((1025*a)>>6)^(1025*a);}
  const hash=32769*(((9*b)>>11)^(9*b));
  return Number(`0x${hash.toString(16).slice(-8)}`)>>>0;
}
function chatText(message,colour=[255,210,80,255]) {
  const w=new Writer(0x06);w.parts.push(Buffer.from([5,0]));
  w.string(String(message).slice(0,900)).uint32(0);w.parts.push(Buffer.from(colour));
  return w.uint32(0).byte(false).byte(false).finish();
}
function freeze(on){return Buffer.from([0x11,0x29,0x00,on?1:0]);}
function statPacket(id,value){return stats.updateStat([{id,type:1,base:value,modifier:0}]);}

const WEAPON_ALIASES={ar:'ar15',ar15:'ar15','ar-15':'ar15',ak:'ak47',ak47:'ak47','ak-47':'ak47',
  shotgun:'shotgun',pump:'shotgun','12ga':'shotgun',magnum:'magnum','44':'magnum','.44':'magnum'};
const number=(text,min,max)=>{const value=Number(text);return Number.isFinite(value)&&value>=min&&value<=max?value:undefined;};

const COMMANDS={
  help:{usage:'/help',about:'list admin commands',run:({reply})=>{
    for(const [name,{usage,about}] of Object.entries(COMMANDS))reply(`${usage} - ${about}`);
    for(const {usage,about} of Object.values(require('./modmenu1315.cjs').CHAT))reply(`${usage}${about?' - '+about:''}`,[245,165,36,255]);}},
  admin:{usage:'/admin',about:'show admin status',run:({reply,character,mode})=>
    reply(`${character.name}: local ADMIN (account owner), zone mode ${mode}.`)},
  speed:{usage:'/speed <1-40>',about:'run speed in m/s (default 5.5)',run:({args,send,reply})=>{
    const value=number(args[0],1,40);if(value===undefined)return reply('Usage: /speed <1-40>');
    send(statPacket(2,value));reply(`MaxMovementSpeed = ${value} m/s`);}},
  sprint:{usage:'/sprint <1-5>',about:'sprint multiplier (default 1.4)',run:({args,send,reply})=>{
    const value=number(args[0],1,5);if(value===undefined)return reply('Usage: /sprint <1-5>');
    send(statPacket(5,value));reply(`SprintSpeedModifier = ${value}`);}},
  stat:{usage:'/stat <id> <value>',about:'set any float stat (ids in stats1315.json)',run:({args,send,reply})=>{
    const id=number(args[0],0,500),value=number(args[1],-100000,100000);
    if(id===undefined||!Number.isInteger(id)||value===undefined)return reply('Usage: /stat <id> <value>');
    send(statPacket(id,value));reply(`stat ${id} = ${value}`);}},
  freeze:{usage:'/freeze <on|off>',about:'lock or release player input',run:({args,send,reply})=>{
    if(!['on','off'].includes(args[0]))return reply('Usage: /freeze <on|off>');
    send(freeze(args[0]==='on'));reply(`freeze ${args[0]}`);}},
  give:{usage:'/give <ar15|ak47|shotgun|magnum>',about:'add a loaded weapon to the inventory',run:({args,send,reply,character,session})=>{
    const key=WEAPON_ALIASES[(args[0]||'').toLowerCase()];if(!key)return reply('Usage: /give <ar15|ak47|shotgun|magnum>');
    const definition=weapons.WEAPONS[key],guid=0x7400000000000000n+BigInt(++session.serial);
    send(weapons.itemAdd(BigInt(character.id),{item:definition.item,guid,count:1,slot:0},definition));
    reply(`Added ${definition.name} to inventory.`);}},
  ammo:{usage:'/ammo [rounds]',about:'add reserve ammo for all four weapons',run:({args,send,reply,character,session})=>{
    const count=args[0]===undefined?120:number(args[0],1,9999);if(count===undefined||!Number.isInteger(count))return reply('Usage: /ammo [1-9999]');
    for(const {ammo} of Object.values(weapons.WEAPONS))
      send(weapons.itemAdd(BigInt(character.id),{item:ammo,guid:0x7500000000000000n+BigInt(++session.serial),count,slot:0}));
    reply(`Added ${count} rounds of .223, 7.62x39, 12 gauge and .44.`);}},
  loadout:{usage:'/loadout',about:'re-issue the spawn loadout',run:({send,reply,character})=>{
    for(const [,packet] of weapons.packets(character).slice(1))send(packet);reply('Spawn loadout re-issued.');}},
  say:{usage:'/say <text>',about:'server broadcast test',run:({args,reply})=>reply(`[SERVER] ${args.join(' ')}`,[120,200,255,255])},
  modmenu:{usage:'/modmenu',about:'open the Moderator Menu (admins and moderators; F10 in game)',
    run:({client,reply})=>require('./modmenu1315.cjs').openFor(client,reply)}
};
const BY_HASH=new Map();
for(const name of Object.keys(COMMANDS))for(const form of [name,name.toUpperCase(),`/${name}`])BY_HASH.set(flhash(form),name);

function parseInput(payload) {
  if(payload[0]===0x09&&payload.length>=11&&(payload[1]===0x40||payload[1]===0x41)&&payload[2]===0) {
    const hash=payload.readUInt32LE(3),length=payload.readUInt32LE(7);
    if(11+length>payload.length)return;
    const rest=payload.subarray(11,11+length).toString('utf8').trim();
    return {name:BY_HASH.get(hash),hash,args:rest?rest.split(/\s+/):[]};
  }
  if(payload[0]===0x06) { // chat: first length-prefixed printable string that starts a command
    for(let at=3;at+5<=payload.length;at++) {
      const length=payload.readUInt32LE(at);
      if(length<2||length>256||at+4+length>payload.length)continue;
      const text=payload.subarray(at+4,at+4+length).toString('utf8');
      if(!/^[\/!][A-Za-z]/.test(text)||/[^\x20-\x7e]/.test(text))continue;
      const [name,...args]=text.slice(1).trim().split(/\s+/);
      return {name:name.toLowerCase(),args};
    }
  }
}
const ATTACHED=Symbol.for('z1br.local.admin');
function attach(soe,protocol,log,authenticated,{defaultMode}={}) {
  if(soe[ATTACHED])soe.removeListener('appdata',soe[ATTACHED]);
  const sessions=new WeakMap();
  // Commands build and send real packets; a held key must not turn into a packet storm.
  const commandBudget=require('./packet-gate1315.cjs').limiter({perSecond:5,burst:5});
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client))return;
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name!=='TunnelPacket')return;
    const payload=Buffer.from(packet.tunnel_data);
    if(payload[0]!==0x09&&payload[0]!==0x06||payload.length>512)return;
    log(JSON.stringify({event:'admin-input',data:payload.toString('hex')}));
    const input=parseInput(payload);if(!input)return;
    if(!commandBudget(client))return;
    const character=authenticated.get(client);
    const send=value=>soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(value,0));
    const reply=(message,colour)=>send(chatText(message,colour));
    let session=sessions.get(client);if(!session){session={serial:0};sessions.set(client,session);}
    // Moderator Menu commands (/menu, /tp, /time, /spawn, ...) live in modmenu1315.cjs
    const menu=require('./modmenu1315.cjs');
    if(!input.name&&input.hash!==undefined)input.name=menu.nameForHash(input.hash);
    const command=COMMANDS[input.name];
    if(!command&&input.name&&menu.chat(client,input.name,input.args,reply)){
      log(JSON.stringify({event:'admin-command',name:input.name,args:input.args,via:'modmenu'}));return;
    }
    if(!command){
      if(input.hash!==undefined)log(JSON.stringify({event:'admin-unknown-hash',hash:input.hash,args:input.args}));
      else reply(`Unknown command "${input.name}". Try /help.`);
      return;
    }
    try{command.run({args:input.args,send,reply,character,session,client,mode:character.worldMode||defaultMode||'lobby'});
      log(JSON.stringify({event:'admin-command',name:input.name,args:input.args}));
    }catch(error){reply(`Command failed: ${error.message}`);log(JSON.stringify({event:'admin-error',name:input.name,message:error.message}));}
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
}
module.exports={flhash,chatText,freeze,parseInput,COMMANDS,attach};
