// Moderator Menu for Z1BR (new) / BR1315: who may use it, the players online, and every action,
// each built from packets whose layouts are recovered (PROTOCOL-NOTES "Moderator Menu").
//
// The menu itself is an HTML page (modmenu1315.html) served by local-gateway at
// http://127.0.0.1:8090/modmenu. In game it opens in the client's own in-game browser from a Lua
// panel (client/modmenu.lua, added to data_x64_0 by patch-preview-assets); on the desktop the same
// page works in any browser on this PC. The page talks to /modmenu/api/* here.
//
// Roles: state/moderators.json {"admins":["name",...],"moderators":["name",...]} by character or
// account name. The local account owner is always an admin (it is the only account on a local
// server). Moderators get the player-safety actions; admins get everything.
//
// An action whose packet is not decoded yet is listed with ready:false and a reason, and the page
// shows it disabled - nothing is sent on a guess.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const admin=require('./admin1315.cjs');
const stats=require('./stats1315.cjs');
const world=require('./world1315.cjs');
const resources=require('./resources1315.cjs');

const STATE=path.join(__dirname,'state');
const ROLES_FILE=path.join(STATE,'moderators.json');
const CATALOG_FILE=path.join(__dirname,'modmenu-catalog1315.json');
const LAYOUTS=require('./modmenu-packets1315.cjs');

// ------------------------------------------------------------------ roles
function roles() {
  try {const r=JSON.parse(fs.readFileSync(ROLES_FILE,'utf8'));return {admins:(r.admins||[]).map(String),moderators:(r.moderators||[]).map(String)};}
  catch {return {admins:[],moderators:[]};}
}
function roleOf(session) {
  const r=roles(),names=[session.character?.name,session.account].filter(Boolean).map(s=>s.toLowerCase());
  if(session.localOwner||names.some(n=>r.admins.some(a=>a.toLowerCase()===n)))return 'admin';
  if(names.some(n=>r.moderators.some(m=>m.toLowerCase()===n)))return 'moderator';
  return 'player';
}
const RANK={player:0,moderator:1,admin:2};

// ------------------------------------------------------------------ live sessions
const sessions=new Map();      // client -> session
let serial=0;
function register(client,{character,send,mode,localOwner=true,account}) {
  let s=sessions.get(client);
  if(!s) {
    s={id:++serial,client,character,send,mode,localOwner,account,joined:Date.now(),position:null,yaw:0,
       flags:{god:false,frozen:false,flying:false,hidden:false},time:null,sky:null,tokens:new Set(),spawned:[],given:[]};
    sessions.set(client,s);
  }
  Object.assign(s,{character,send,mode:mode||s.mode});
  return s;
}
function forget(client) {const s=sessions.get(client);if(s){clearInterval(s.godTimer);sessions.delete(client);pushParticipants();}}
function prune(authenticated) {for(const c of [...sessions.keys()])if(!authenticated.has(c))forget(c);}
function list() {return [...sessions.values()];}
function byId(id) {return list().find(s=>s.id===Number(id));}

// tokens: the in-game menu is opened with ?t=<token>, issued to one session (see openUrl)
const tokens=new Map();        // token -> session id
function issueToken(session) {
  const t=crypto.randomBytes(18).toString('base64url');
  tokens.set(t,session.id);session.tokens.add(t);
  return t;
}
function sessionForToken(t) {
  if(t&&tokens.has(t))return byId(tokens.get(t));
  // no token: this PC's own browser. Allowed only while the one connected player is the local owner.
  const live=list();
  return !t&&live.length===1&&live[0].localOwner?live[0]:null;
}
function menuUrl(session) {return `http://127.0.0.1:8090/modmenu?t=${issueToken(session)}`;}

// ------------------------------------------------------------------ helpers
const chat=(s,text,colour)=>s.send(admin.chatText(text,colour));
const statPacket=(id,value)=>stats.updateStat([{id,type:1,base:value,modifier:0}]);
function needLayout(name) {return LAYOUTS[name]?null:`the ${name} packet is not decoded for this client yet`;}
function clampNum(v,min,max,dflt) {const n=Number(v);return Number.isFinite(n)?Math.min(max,Math.max(min,n)):dflt;}
function positionOf(s) {return s.position||(s.mode==='combat'?[-120,25.2,-450]:[0,0,0]);}
function heal(s) {
  const id=s.character.id;
  s.send(resources.setResource(id,{...resources.HEALTH}));
  s.send(resources.setResource(id,{...resources.STAMINA}));
}
function sendSky(s,sky) {s.sky=sky;s.send(LAYOUTS.updateWeather(sky));}
function sendClock(s) {
  const t=s.time;if(!t)return;
  s.send(world.gameTimeSync(Date.now(),t.setAt,t.seconds,t.flow));
}

// ------------------------------------------------------------------ actions
// target: 'self' (the moderator) or a player id. run(ctx) returns a short result line.
const A={};
function action(name,spec){A[name]=spec;}
const targetOf=(ctx)=>ctx.args.target==null||ctx.args.target==='self'?ctx.me:byId(ctx.args.target);

// Character state bits (0f 0a): the client sets exactly these and clears the rest, so every change
// re-sends the whole set (visible always on). Invincibility/Flying/GmHidden are the client's own names.
function pushState(s) {
  s.send(LAYOUTS.characterState(BigInt(s.character.id),{invincibility:s.flags.god,flying:s.flags.flying,gmHidden:s.flags.hidden}));
}
const toggle=(ctx,t,key)=>ctx.args.on!==undefined?!!ctx.args.on:!t.flags[key];

action('heal',{role:'moderator',group:'Players',about:'full health and stamina',run(ctx){const t=targetOf(ctx);heal(t);return `Healed ${t.character.name}.`;}});
action('god',{role:'admin',group:'Self',about:'no damage: health and stamina held full, the Invincibility state on',run(ctx){
  const t=targetOf(ctx),on=toggle(ctx,t,'god');t.flags.god=on;clearInterval(t.godTimer);
  if(on){heal(t);t.godTimer=setInterval(()=>{if(sessions.has(t.client))heal(t);},1000);t.godTimer.unref?.();}
  pushState(t);chat(t,`God mode ${on?'ON':'off'}.`,[255,210,80,255]);return `God mode ${on?'on':'off'} for ${t.character.name}.`;}});
action('fly',{role:'admin',group:'Self',about:'the client\'s own Flying state (experimental: not yet seen in game)',run(ctx){
  const t=targetOf(ctx),on=toggle(ctx,t,'flying');t.flags.flying=on;pushState(t);
  return `Flying ${on?'on':'off'} for ${t.character.name} (experimental).`;}});
action('hide',{role:'admin',group:'Self',about:'invisible to other players (the GmHidden state)',run(ctx){
  const t=targetOf(ctx),on=toggle(ctx,t,'hidden');t.flags.hidden=on;pushState(t);
  return `${t.character.name} ${on?'hidden':'visible'}.`;}});
action('observer',{role:'admin',group:'Self',about:'ride the game\'s Observer vehicle (1337, flying spectator; experimental)',run(ctx){
  const me=ctx.me,guid=0x7600000000000000n+BigInt(++serial);
  me.send(LAYOUTS.addVehicle({guid,vehicleId:1337,modelId:0,position:positionOf(me),yaw:me.yaw}));
  me.send(LAYOUTS.mount(BigInt(me.character.id),guid,me.character.name));me.spawned.push({kind:'vehicle',guid});me.riding=guid;
  return 'Observer spawned and mounted (experimental). "Leave vehicle" gets you out.';}});
action('dismount',{role:'admin',group:'Self',about:'leave the vehicle you are in',run(ctx){
  const me=ctx.me;if(!me.riding)throw new Error('not riding anything spawned from the menu');
  me.send(LAYOUTS.dismount(BigInt(me.character.id),me.riding));me.riding=null;return 'Dismounted.';}});
action('speed',{role:'admin',group:'Self',about:'run speed (m/s, 5.5 normal)',run(ctx){
  const t=targetOf(ctx),v=clampNum(ctx.args.value,1,40,5.5);t.send(statPacket(2,v));return `${t.character.name}: run speed ${v} m/s.`;}});
action('sprint',{role:'admin',group:'Self',about:'sprint multiplier (1.4 normal)',run(ctx){
  const t=targetOf(ctx),v=clampNum(ctx.args.value,1,5,1.4);t.send(statPacket(5,v));return `${t.character.name}: sprint x${v}.`;}});
action('freeze',{role:'moderator',group:'Players',about:'lock or release a player',run(ctx){
  const t=targetOf(ctx),on=toggle(ctx,t,'frozen');t.flags.frozen=on;t.send(admin.freeze(on));
  chat(t,on?'A moderator has frozen you.':'You can move again.',[120,200,255,255]);return `${t.character.name} ${on?'frozen':'released'}.`;}});
action('loadout',{role:'moderator',group:'Players',about:'full loadout: the four weapons, ammo and gear',run(ctx){
  const t=targetOf(ctx),weapons=require('./weapons1315.cjs');
  for(const [,packet] of weapons.packets(t.character).slice(1))t.send(packet);
  for(const {ammo} of Object.values(weapons.WEAPONS)){
    const guid=0x7500000000000000n+BigInt(++serial);t.given.push(guid);
    t.send(weapons.itemAdd(BigInt(t.character.id),{item:ammo,guid,count:240,slot:0}));}
  return `Full loadout given to ${t.character.name}.`;}});
action('strip',{role:'moderator',group:'Players',about:'no loadout: remove every item',run(ctx){
  const t=targetOf(ctx),weapons=require('./weapons1315.cjs'),plan=weapons.plan(t.character.id);
  const guids=new Set(t.given.map(String));
  for(const group of ['weapons','ammo','gear','containers'])for(const item of plan[group]||[])if(item.guid!==undefined)guids.add(String(item.guid));
  for(const g of guids)t.send(LAYOUTS.itemDelete(BigInt(t.character.id),BigInt(g)));
  t.given=[];return `Removed ${guids.size} items from ${t.character.name}.`;}});
action('give',{role:'admin',group:'Self',about:'give a loaded weapon',run(ctx){
  const t=targetOf(ctx),weapons=require('./weapons1315.cjs'),key=String(ctx.args.weapon||'').toLowerCase(),def=weapons.WEAPONS[key];
  if(!def)throw new Error(`weapon must be one of ${Object.keys(weapons.WEAPONS).join(', ')}`);
  const guid=0x7400000000000000n+BigInt(++serial);t.given.push(guid);
  t.send(weapons.itemAdd(BigInt(t.character.id),{item:def.item,guid,count:1,slot:0},def));
  return `Gave ${def.name} to ${t.character.name}.`;}});
action('time',{role:'admin',group:'World',about:'time of day (the dragger); flow = let it run',run(ctx){
  const hours=clampNum(ctx.args.hours,0,24,13),flow=!!ctx.args.flow,seconds=Math.round(hours*3600)%86400;
  const targets=ctx.args.everyone===false?[ctx.me]:list();
  for(const s of targets){s.time={seconds,flow,setAt:Date.now()};sendClock(s);}
  const hh=String(Math.floor(seconds/3600)).padStart(2,'0'),mm=String(Math.floor(seconds%3600/60)).padStart(2,'0');
  return `Time ${hh}:${mm}${flow?' (running)':' (held)'} for ${targets.length} player${targets.length===1?'':'s'}.`;}});
action('weather',{role:'admin',group:'World',about:'a weather preset or your own sky, live (UpdateWeatherData)',run(ctx){
  const base=ctx.args.preset||'z1br',custom=ctx.args.custom||{},overrides={};
  for(const [k,v] of Object.entries(custom))if(Number.isFinite(Number(v)))overrides[k]=Number(v);
  const sky=world.skyTemplate(base,undefined,overrides);
  for(const s of list())sendSky(s,sky);
  return `Weather "${base}"${Object.keys(overrides).length?' (custom)':''} for ${list().length}.`;}});
action('teleport',{role:'moderator',group:'Players',about:'move a player to a point, to you, or you to them',run(ctx){
  const t=targetOf(ctx);let to=ctx.args.to;
  if(ctx.args.toPlayer!=null){const other=byId(ctx.args.toPlayer);if(!other)throw new Error('no such player');to=ahead(other,2);}
  if(!Array.isArray(to)||to.length<3||to.some(v=>!Number.isFinite(Number(v))))throw new Error('give to:[x,y,z] or toPlayer');
  to=to.slice(0,3).map(Number);t.position=to;
  t.send(LAYOUTS.updateLocation(to,Number(ctx.args.yaw)||t.yaw||0));
  if(t!==ctx.me)chat(t,'You were teleported by a moderator.',[120,200,255,255]);
  return `${t.character.name} -> ${to.map(v=>v.toFixed(1)).join(', ')}.`;}});
action('announce',{role:'moderator',group:'Fun',about:'a message to everyone: chat and the centre of the screen',run(ctx){
  const text=String(ctx.args.text||'').slice(0,200);if(!text)throw new Error('empty message');
  for(const s of list()){chat(s,`[${ctx.me.character.name}] ${text}`,[255,120,60,255]);s.send(LAYOUTS.systemMessage(text,'white'));}
  return `Announced to ${list().length}.`;}});
const NEAREST={'#ff5a4a':'red','#4ade80':'green','#62b3ff':'blue','#ffd24a':'yellow','#ffffff':'white'};
action('skytext',{role:'admin',group:'Fun',about:'huge text for everyone (the game\'s centre-screen message; true sky text with the in-game Lua)',run(ctx){
  const text=String(ctx.args.text||'').slice(0,80),seconds=clampNum(ctx.args.seconds,2,120,12),colour=String(ctx.args.colour||'#ffd24a');
  if(!text)throw new Error('empty text');
  for(const s of list()){
    if(LAYOUTS.executeScript&&s.luaMenu)s.send(LAYOUTS.executeScript(`ModMenuSkyText`,[seconds],text,colour));
    else s.send(LAYOUTS.systemMessage(text,NEAREST[colour]||'yellow'));
  }
  return `"${text}" shown to ${list().length}.`;}});
action('vehicle',{role:'admin',group:'Spawn',about:'spawn a vehicle in front of you (drive: experimental)',run(ctx){
  const v=catalog().vehicles.find(x=>x.id===Number(ctx.args.id));if(!v||!v.model)throw new Error('unknown vehicle');
  const me=ctx.me,at=ahead(me,6),guid=0x7600000000000000n+BigInt(++serial);
  for(const s of list())s.send(LAYOUTS.addVehicle({guid,vehicleId:v.id,modelId:v.model,position:at,yaw:me.yaw+Math.PI/2}));
  me.spawned.push({kind:'vehicle',guid});
  if(ctx.args.drive){me.send(LAYOUTS.mount(BigInt(me.character.id),guid,me.character.name));me.riding=guid;}
  return `${v.name} spawned${ctx.args.drive?' and mounted':''}.`;}});
action('npc',{role:'admin',group:'Spawn',about:'spawn an animal or zombie (standing still: no AI on this server)',run(ctx){
  const n=catalog().npcs.find(x=>x.model===Number(ctx.args.model));if(!n)throw new Error('unknown npc');
  const me=ctx.me,guid=0x7700000000000000n+BigInt(++serial);
  for(const s of list())s.send(LAYOUTS.addNpc({guid,modelId:n.model,position:ahead(me,5),yaw:me.yaw+Math.PI,name:n.kind}));
  me.spawned.push({kind:'npc',guid});return `${n.kind} spawned.`;}});
action('prop',{role:'admin',group:'Spawn',about:'spawn any world model (props, structures)',run(ctx){
  const model=Number(ctx.args.model),scale=clampNum(ctx.args.scale,0.1,20,1);if(!Number.isInteger(model)||model<=0)throw new Error('model id');
  const me=ctx.me,guid=0x7800000000000000n+BigInt(++serial);
  for(const s of list())s.send(LAYOUTS.addSimpleNpc({guid,modelId:model,position:ahead(me,4),yaw:me.yaw,scale}));
  me.spawned.push({kind:'prop',guid});return `Model ${model} spawned.`;}});
action('effect',{role:'admin',group:'Fun',about:'fire a stock effect (fireworks, bats, smoke)',get blocked(){return needLayout('playEffect');},run(ctx){
  const e=catalog().effects.find(x=>x.id===Number(ctx.args.id));if(!e)throw new Error('unknown effect');
  for(const s of list())s.send(LAYOUTS.playEffect({effectId:e.id,position:ahead(ctx.me,ctx.args.distance??15)}));
  return `${e.name} fired.`;}});
action('cleanup',{role:'admin',group:'Spawn',about:'remove everything you spawned',run(ctx){
  const me=ctx.me,n=me.spawned.length;
  if(me.riding){me.send(LAYOUTS.dismount(BigInt(me.character.id),me.riding));me.riding=null;}
  for(const x of me.spawned.splice(0))for(const s of list())s.send(LAYOUTS.removeObject(x.guid));
  return `Removed ${n} spawned object${n===1?'':'s'}.`;}});

function ahead(s,metres) {
  const p=positionOf(s),yaw=s.yaw||0;
  return [p[0]+Math.sin(yaw)*metres,p[1]+0.5,p[2]+Math.cos(yaw)*metres];
}

// ------------------------------------------------------------------ API used by local-gateway
let catalogCache;
function catalog() {
  if(!catalogCache){try{catalogCache=JSON.parse(fs.readFileSync(CATALOG_FILE,'utf8'));}catch{catalogCache={vehicles:[],npcs:[],props:[],effects:[],weather:[]};}}
  return catalogCache;
}
function state(token) {
  const me=sessionForToken(token);
  if(!me)return {error:'Open the menu from the game (F10 or /modmenu) - no session for this page.',status:401};
  const role=roleOf(me);
  return {me:{id:me.id,name:me.character.name,role,mode:me.mode},
    players:list().map(s=>({id:s.id,name:s.character.name,role:roleOf(s),mode:s.mode,flags:s.flags,position:s.position})),
    actions:Object.fromEntries(Object.entries(A).map(([k,a])=>[k,{role:a.role,group:a.group,about:a.about,
      allowed:RANK[role]>=RANK[a.role],blocked:a.blocked||null}])),
    catalog:catalog(),time:me.time?{hours:me.time.seconds/3600,flow:me.time.flow}:null};
}
function act(token,name,args={}) {
  const me=sessionForToken(token);
  if(!me)return {error:'no session',status:401};
  const a=A[name];if(!a)return {error:`unknown action ${name}`,status:404};
  const role=roleOf(me);
  if(RANK[role]<RANK[a.role])return {error:`${name} needs ${a.role}; you are ${role}`,status:403};
  if(a.blocked)return {error:a.blocked,status:409};
  const target=args.target==null||args.target==='self'?me:byId(args.target);
  if(!target)return {error:'that player is not online',status:404};
  if(target!==me&&RANK[roleOf(target)]>RANK[role])return {error:`${target.character.name} outranks you`,status:403};
  const result=a.run({me,args});
  log({event:'modmenu-action',by:me.character.name,role,action:name,target:target.character.name});
  return {ok:true,result};
}
let log=()=>{};

// ------------------------------------------------------------------ game side
const ATTACHED=Symbol.for('z1br.local.modmenu');
// Called once per world connection set-up (character-login16 attaches the runtimes).
function attach(soe,protocol,logFn,authenticated,{defaultMode}={}) {
  log=entry=>logFn(JSON.stringify(entry));
  if(soe[ATTACHED])soe.removeListener('appdata',soe[ATTACHED]);
  const handler=(client,data,isRaw)=>{
    if(isRaw||!authenticated.has(client)){if(!authenticated.has(client))forget(client);return;}
    const character=authenticated.get?.(client);
    if(!character||!character.id)return;           // logged in but no character yet
    const send=value=>soe.sendAppData(client,protocol.pack_tunnel_data_packet_for_client(value,0));
    const s=register(client,{character,send,mode:character.worldMode||defaultMode||'lobby'});
    if(!s.kick)s.kick=()=>soe.deleteClient?.(client);
    const packet=require('./packet-gate1315.cjs').parse(protocol,data);
    if(packet.name==='TunnelPacket'&&packet.tunnel_data&&packet.tunnel_data.length<=1024){
      const payload=Buffer.from(packet.tunnel_data);
      // Nothing is sent during the login handoff (InitializationParameters .. GameTimeSync must stay
      // exactly as world1315.initialize sends them): the command registrations and the host panel's
      // player list wait for the client's own "finished loading" (02 <bool> on channel 0, as
      // world-runtime1315 reads it).
      if(!s.welcomed&&payload.length===2&&payload[0]===2&&payload[1]<=1&&(packet.channel===undefined||packet.channel===0)){
        s.welcomed=true;welcome(s);
      }
      const org=payload[0]===0x09?LAYOUTS.parseOrganizedRequest(payload):null;
      if(org)organizedRequest(client,org);
      const wl=payload[0]===0xd0?LAYOUTS.parseWhitelist(payload):null;
      if(wl)whitelistRequest(client,wl);
    }
    if(packet.name==='TunnelPacket'&&packet.channel===2){
      const p=LAYOUTS.readPosition(Buffer.from(packet.tunnel_data));
      if(p){
        // facing = the direction the player last walked (the heading field is not plain in 1315)
        const last=s.position;
        if(last&&Math.hypot(p.position[0]-last[0],p.position[2]-last[2])>0.25)s.yaw=Math.atan2(p.position[0]-last[0],p.position[2]-last[2]);
        s.position=p.position;
      }
    }
    prune(authenticated);
  };
  soe[ATTACHED]=handler;soe.on('appdata',handler);
}
// The clock the world runtime answers the client's 1b requests with, when a moderator set one.
function clockOverride(client) {
  const s=sessions.get(client);
  return s&&s.time?world.gameTimeSync(Date.now(),s.time.setAt,s.time.seconds,s.time.flow):null;
}
// /modmenu typed in game (admin1315 COMMANDS) or the menu key (modmenu.lua sends the command).
function openFor(client,reply) {
  const s=sessions.get(client);
  if(!s)return reply('The menu is not ready yet.');
  const role=roleOf(s);
  if(role==='player')return reply('The Moderator Menu is for admins and moderators.');
  const url=menuUrl(s);
  if(LAYOUTS.executeScript)s.send(LAYOUTS.executeScript(`ModMenuOpen(${JSON.stringify(url)})`));
  else {reply('Moderator Menu: type /menu in chat (numbered), or /help for every command.',[245,165,36,255]);
    reply(`Web menu for a second screen on this PC: ${url}`,[163,171,183,255]);}
}
// ------------------------------------------------------------------ in game: chat commands and /menu
// Everything the web menu does, typed in game. Names avoid the client's own local commands (goto,
// observer, vehicle, run, fog, spectate, respawn, item ... are handled by the client itself and never
// reach the server).
function actFor(client,name,args={}) {
  const me=sessions.get(client);
  if(!me)return {error:'not ready yet'};
  const a=A[name];if(!a)return {error:`unknown action ${name}`};
  const role=roleOf(me);
  if(RANK[role]<RANK[a.role])return {error:`${name} is for ${a.role}s`};
  if(a.blocked)return {error:a.blocked};
  const target=args.target==null||args.target==='self'?me:byId(args.target);
  if(!target)return {error:'that player is not online'};
  if(target!==me&&RANK[roleOf(target)]>RANK[role])return {error:`${target.character.name} outranks you`};
  try{const result=a.run({me,args});log({event:'modmenu-action',by:me.character.name,role,action:name,target:target.character.name,via:'chat'});return {ok:true,result};}
  catch(error){return {error:error.message};}
}
function findPlayer(text) {
  if(text==null||text==='')return null;
  const t=String(text).toLowerCase();
  return list().find(s=>String(s.id)===t)||list().find(s=>s.character.name.toLowerCase()===t)||list().find(s=>s.character.name.toLowerCase().startsWith(t));
}
const onOff=v=>v==='on'?true:v==='off'?false:undefined;
function hhmm(text) {const m=/^(\d{1,2})(?::(\d{2}))?$/.exec(String(text||''));return m&&+m[1]<24&&+(m[2]||0)<60?+m[1]+(+(m[2]||0))/60:undefined;}
const SKY_QUICK={snow:['winter',{globalPrecipitation:1,temperature:25,fogDensity:0.004,overcast:0.8}],rain:['z1br',{globalPrecipitation:1,temperature:60,overcast:0.9}],
  clear:['z1br',{globalPrecipitation:0,overcast:0.05,fogDensity:0.0005,skyClarity:1}],fog:['foggyday',{}],storm:['z1br',{globalPrecipitation:1,temperature:60,overcast:1,wind:8,fogDensity:0.006}]};
// name -> {usage, run(client, args, reply)}; each maps onto an action above
const CHAT={
  menu:{usage:'/menu [section] [item]',about:'the Moderator Menu in chat'},
  god:{usage:'/god [on|off] [player]',run:(c,a)=>actFor(c,'god',{on:onOff(a[0]),target:targetArg(a[1]??(onOff(a[0])===undefined?a[0]:undefined))})},
  fly:{usage:'/fly [on|off]',run:(c,a)=>actFor(c,'fly',{on:onOff(a[0])})},
  invis:{usage:'/invis [on|off]',run:(c,a)=>actFor(c,'hide',{on:onOff(a[0])})},
  heal:{usage:'/heal [player]',run:(c,a)=>actFor(c,'heal',{target:targetArg(a[0])})},
  kit:{usage:'/kit [player]',about:'full loadout',run:(c,a)=>actFor(c,'loadout',{target:targetArg(a[0])})},
  strip:{usage:'/strip [player]',about:'no loadout',run:(c,a)=>actFor(c,'strip',{target:targetArg(a[0])})},
  freezep:{usage:'/freezep <player> [on|off]',about:'freeze a player',run:(c,a)=>actFor(c,'freeze',{target:targetArg(a[0]),on:onOff(a[1])})},
  tp:{usage:'/tp <x> <y> <z> | /tp <player>',about:'teleport yourself',run:(c,a)=>a.length>=3&&a.slice(0,3).every(v=>Number.isFinite(+v))
    ?actFor(c,'teleport',{to:a.slice(0,3).map(Number)}):actFor(c,'teleport',{toPlayer:playerId(a[0])})},
  bring:{usage:'/bring <player>',run:(c,a)=>actFor(c,'teleport',{target:playerId(a[0]),toPlayer:sessions.get(c)?.id})},
  time:{usage:'/time <HH:MM> [flow]',run:(c,a)=>{const h=hhmm(a[0]);return h===undefined?{error:'Usage: /time 21:30 [flow]'}:actFor(c,'time',{hours:h,flow:a[1]==='flow'});}},
  weather:{usage:`/weather <${[...Object.keys(SKY_QUICK),...catalog().weather].join('|')}>`,run:(c,a)=>{
    const q=SKY_QUICK[a[0]];return q?actFor(c,'weather',{preset:q[0],custom:q[1]}):actFor(c,'weather',{preset:a[0]||'z1br'});}},
  spawn:{usage:'/spawn <offroader|pickup|police|sedan|atv> [drive]',run:(c,a)=>{
    const v=catalog().vehicles.find(x=>x.model&&x.name.toLowerCase().startsWith(String(a[0]||'').toLowerCase()));
    return v?actFor(c,'vehicle',{id:v.id,drive:a[1]==='drive'}):{error:'Usage: '+CHAT.spawn.usage};}},
  npc:{usage:'/npc <deer|wolf|bear|rabbit|zombie>',run:(c,a)=>{
    const n=catalog().npcs.find(x=>x.kind.toLowerCase()===String(a[0]||'').toLowerCase());return n?actFor(c,'npc',{model:n.model}):{error:'Usage: '+CHAT.npc.usage};}},
  prop:{usage:'/prop <model id | name part> [scale]',run:(c,a)=>{
    const q=String(a[0]||'').toLowerCase(),p=/^\d+$/.test(q)?{model:+q}:catalog().props.find(x=>x.file.toLowerCase().includes(q));
    return p&&q?actFor(c,'prop',{model:p.model,scale:a[1]}):{error:'Usage: '+CHAT.prop.usage};}},
  sky:{usage:'/sky <text>',about:'text for everyone',run:(c,a)=>actFor(c,'skytext',{text:a.join(' ')})},
  announce:{usage:'/announce <text>',run:(c,a)=>actFor(c,'announce',{text:a.join(' ')})},
  observe:{usage:'/observe',about:'the Observer vehicle',run:(c)=>actFor(c,'observer',{})},
  leave:{usage:'/leave',about:'leave a vehicle',run:(c)=>actFor(c,'dismount',{})},
  cleanup:{usage:'/cleanup',about:'remove what you spawned',run:(c)=>actFor(c,'cleanup',{})},
  speed:{usage:'/speed <1-40>',run:(c,a)=>actFor(c,'speed',{value:a[0]})},
  players:{usage:'/players',about:'who is online'},
  mod:{usage:'/mod <player> <add|remove|admin>',about:'give or take moderator (admins)'},
  menuurl:{usage:'/menuurl',about:'the web menu for a second screen'},
};
function playerId(text){return findPlayer(text)?.id;}
function targetArg(text){if(text==null)return undefined;const p=findPlayer(text);return p?p.id:-1;}
// the numbered menu: /menu, /menu 2, /menu 2 3
const MENU=[
  ['Self',[['God mode on/off','god',{}],['Fly on/off','fly',{}],['Invisible on/off','hide',{}],['Heal','heal',{}],['Full loadout','loadout',{}],['No loadout','strip',{}],['Observer vehicle','observer',{}],['Leave vehicle','dismount',{}]]],
  ['World',[['Dawn (06:00)','time',{hours:6}],['Noon','time',{hours:12}],['Sunset (19:30)','time',{hours:19.5}],['Midnight','time',{hours:0}],
    ['Clear sky','weather',{preset:'z1br',custom:SKY_QUICK.clear[1]}],['Rain','weather',{preset:'z1br',custom:SKY_QUICK.rain[1]}],['Snow','weather',{preset:'winter',custom:SKY_QUICK.snow[1]}],['Fog','weather',{preset:'foggyday'}],['Storm','weather',{preset:'z1br',custom:SKY_QUICK.storm[1]}]]],
  ['Spawn',[['Offroader','vehicle',{id:1}],['Pickup truck','vehicle',{id:2}],['Police car','vehicle',{id:3}],['Sedan','vehicle',{id:4}],['ATV','vehicle',{id:5}],
    ['Deer','npc',{model:9002}],['Wolf','npc',{model:9003}],['Bear','npc',{model:9187}],['Zombie','npc',{model:9001}],['Remove what I spawned','cleanup',{}]]],
  ['Fun',[['Fireworks message: GG','skytext',{text:'GG'}],['Announce: match starting','announce',{text:'Match starting - good luck!'}],['Speed x2','speed',{value:11}],['Normal speed','speed',{value:5.5}]]],
];
function chatCommand(client,name,args,reply) {
  const me=sessions.get(client);if(!me){reply('The menu is not ready yet.');return true;}
  const role=roleOf(me);
  if(name==='menu'||name==='mm'){
    if(role==='player'){reply('The Moderator Menu is for admins and moderators.');return true;}
    const i=+args[0],j=+args[1];
    if(!i||!MENU[i-1]){reply(`== MODERATOR MENU == (${me.character.name}, ${role})`,[245,165,36,255]);
      MENU.forEach(([title,items],k)=>reply(`  /menu ${k+1}  ${title}  (${items.length})`,[233,236,240,255]));
      reply('  /players · /tp · /bring · /time 21:30 · /weather snow · /spawn atv · /sky <text> · /menuurl',[163,171,183,255]);return true;}
    const [title,items]=MENU[i-1];
    if(!j||!items[j-1]){reply(`== ${title.toUpperCase()} ==`,[245,165,36,255]);items.forEach(([label],k)=>reply(`  /menu ${i} ${k+1}  ${label}`,[233,236,240,255]));return true;}
    const [label,action,a]=items[j-1],r=actFor(client,action,{...a});
    reply(r.ok?r.result:`${label}: ${r.error}`,r.ok?[143,227,184,255]:[255,180,168,255]);return true;
  }
  if(name==='players'){list().forEach(s=>reply(`  #${s.id} ${s.character.name} [${roleOf(s)}] ${s.mode}${s.position?' @ '+s.position.map(v=>v.toFixed(0)).join(','):''}`));return true;}
  if(name==='menuurl'){if(role==='player')reply('The Moderator Menu is for admins and moderators.');else reply(`Web menu (this PC): ${menuUrl(me)}`);return true;}
  if(name==='mod'){
    if(role!=='admin'){reply('/mod is for admins.');return true;}
    const who=findPlayer(args[0]),what=args[1];
    if(!who||!['add','remove','admin'].includes(what)){reply('Usage: '+CHAT.mod.usage);return true;}
    const r=roles(),n=who.character.name;
    r.moderators=r.moderators.filter(x=>x.toLowerCase()!==n.toLowerCase());r.admins=r.admins.filter(x=>x.toLowerCase()!==n.toLowerCase());
    if(what==='add')r.moderators.push(n);if(what==='admin')r.admins.push(n);
    fs.mkdirSync(STATE,{recursive:true});fs.writeFileSync(ROLES_FILE,JSON.stringify(r,null,1));
    reply(`${n} is now ${what==='remove'?'a player':what==='add'?'a moderator':'an admin'}.`);return true;
  }
  const c=CHAT[name];if(!c||!c.run)return false;
  if(role==='player'){reply('That command is for admins and moderators.');return true;}
  const r=c.run(client,args);
  reply(r.ok?r.result:(r.error||'failed'),r.ok?[143,227,184,255]:[255,180,168,255]);return true;
}
// ExecuteCommand carries flhash(UPPER(name)); resolve our names too
let hashNames;
function nameForHash(hash) {
  if(!hashNames){hashNames=new Map();for(const n of [...Object.keys(CHAT),'mm'])for(const f of [n,n.toUpperCase(),'/'+n])hashNames.set(admin.flhash(f),n);}
  return hashNames.get(hash);
}

// ------------------------------------------------------------------ the game's own host panel (press O)
// SendSelf carries a host role (world1315.playerData -> hostRoleFor): 4 admin, 3 moderator, 0 player.
// With role >= 3 the client's ADMIN_PANEL opens on O (ToggleHostPanel) and its buttons send
// OrganizedGameRequest 09 59 / whitelist d0, answered here through the same actions as /menu.
// Z1BR_HOST_PANEL=0 sends role 0 (panel off, the client is then not "in a hosted game" either).
function hostRoleFor(character) {
  if(process.env.Z1BR_HOST_PANEL==='0'||!character)return 0;
  const r=roles(),n=String(character.name||'').toLowerCase();
  if(r.admins.some(a=>a.toLowerCase()===n))return 4;
  if(r.moderators.some(m=>m.toLowerCase()===n))return 3;
  if((r.players||[]).some(p=>String(p).toLowerCase()===n))return 0;
  return 4;                                  // the local account owner's characters
}
const CLIENT_LOCAL=new Set(['goto','observer','vehicle','run','fog','spectate','respawn','item','host','hosted','whitelist','afk']);
function welcome(s) {
  // register the menu's commands with the client, so /menu, /tp ... are sent to this server
  for(const name of ['menu','mm',...Object.keys(CHAT)])if(!CLIENT_LOCAL.has(name))s.send(LAYOUTS.registerCommand(name));
  pushParticipants();
}
function pushParticipants() {
  const players=list().map(p=>({guid:BigInt(p.character.id),name:p.character.name}));
  for(const s of list())if(hostRoleFor(s.character)>=3)s.send(LAYOUTS.participants(players));
}
const bySessionGuid=guid=>list().find(p=>BigInt(p.character.id)===BigInt(guid));
let hostState={paused:false,vehicleMax:null,autoStart:false};
function hostReply(me,r,label){chat(me,r.ok?r.result:`${label}: ${r.error}`,r.ok?[143,227,184,255]:[255,180,168,255]);}
function kick(me,target) {
  if(!target)return {error:'no such player'};
  if(target===me)return {error:'you cannot kick yourself'};
  if(RANK[roleOf(target)]>=RANK[roleOf(me)])return {error:`${target.character.name} is not below you`};
  chat(target,`You were kicked by ${me.character.name}.`,[255,120,60,255]);
  const name=target.character.name;setTimeout(()=>{try{target.kick?.();}catch{}},300);
  return {ok:true,result:`Kicked ${name}.`};
}
function organizedRequest(client,req) {
  const me=sessions.get(client);if(!me||RANK[roleOf(me)]<RANK.moderator)return;
  const target=bySessionGuid(req.guid)||findPlayer(req.text);
  let r;
  switch(req.name){
    case 'message':r=actFor(client,'announce',{text:req.text});break;
    case 'kick':r=kick(me,target);break;
    case 'summon':r=target?actFor(client,'teleport',{target:target.id,toPlayer:me.id}):{error:'no such player'};break;
    case 'goto':r=target?actFor(client,'teleport',{toPlayer:target.id}):{error:'no such player'};break;
    case 'teleport':r=req.vec.slice(0,3).some(v=>v)?actFor(client,'teleport',{to:req.vec.slice(0,3)}):{error:'no position'};break;
    case 'hour':r=actFor(client,'time',{hours:req.arg%24});break;
    case 'hourpause':{const flow=!(me.time&&me.time.flow),h=me.time?me.time.seconds/3600:13;r=actFor(client,'time',{hours:h,flow});break;}
    case 'observer':r=actFor(client,'observer',{});break;
    case 'vehicleMax':hostState.vehicleMax=req.arg;r={ok:true,result:`Max vehicle occupancy ${req.arg}.`};break;
    case 'gasPaused':case 'gasOn':hostState.paused=req.name==='gasPaused';
      for(const s of list())if(hostRoleFor(s.character)>=3)s.send(LAYOUTS.hostPaused(hostState.paused));
      r={ok:true,result:hostState.paused?'Paused.':'Running.'};break;
    case 'startMatch':case 'endMatch':r=actFor(client,'announce',{text:req.name==='startMatch'?'The match is starting!':'The match has ended.'});break;
    case 'spawnItem':{const weapons=require('./weapons1315.cjs'),guid=0x7400000000000000n+BigInt(++serial);
      if(!req.arg){r={error:'no item id'};break;}
      me.given.push(guid);me.send(weapons.itemAdd(BigInt(me.character.id),{item:req.arg,guid,count:1,slot:0}));r={ok:true,result:`Item ${req.arg} given.`};break;}
    default:r={error:`${req.name} is not handled yet`};
  }
  log({event:'host-panel',by:me.character.name,request:req.name,target:target?.character.name,ok:!!r.ok});
  hostReply(me,r,req.name);
}
function whitelistRequest(client,req) {
  const me=sessions.get(client);if(!me||RANK[roleOf(me)]<RANK.moderator)return;
  let r;
  if(req.sub===1||req.sub===2){
    if(roleOf(me)!=='admin'){hostReply(me,{error:'only admins change roles'},'whitelist');return;}
    const key=req.perm===2?'moderators':req.perm===1?'admins':req.perm===3?'blocked':null;
    if(!key||!req.name){hostReply(me,{error:'unknown list'},'whitelist');return;}
    const all=roles(),file=(()=>{try{return JSON.parse(fs.readFileSync(ROLES_FILE,'utf8'));}catch{return {};}})();
    const listNow=(file[key]||[]).filter(x=>String(x).toLowerCase()!==req.name.toLowerCase());
    if(req.sub===1)listNow.push(req.name);
    fs.mkdirSync(STATE,{recursive:true});fs.writeFileSync(ROLES_FILE,JSON.stringify({...all,...file,[key]:listNow},null,1));
    r={ok:true,result:`${req.name} ${req.sub===1?'added to':'removed from'} ${key}.`};
    if(key==='blocked'&&req.sub===1)kick(me,findPlayer(req.name));
    pushParticipants();
  } else if(req.sub===4||req.sub===5)r=actFor(client,'announce',{text:req.sub===4?'The match is starting!':'The match has ended.'});
  else if(req.sub===6)r=kick(me,findPlayer(req.name));
  else if(req.sub===7)r=actFor(client,'announce',{text:req.text||''});
  else if(req.sub===8)r=actFor(client,'time',{hours:(req.value||0)%24});
  else if(req.sub===12){hostState.autoStart=!!req.value;r={ok:true,result:`Auto start ${req.value?'on':'off'}.`};}
  else r={error:`whitelist ${req.sub} is not handled yet`};
  log({event:'host-panel',by:me.character.name,whitelist:req.sub,name:req.name,ok:!!r.ok});
  hostReply(me,r,'whitelist');
}

module.exports={hostRoleFor,pushParticipants,organizedRequest,whitelistRequest,chat:chatCommand,actFor,nameForHash,CHAT,attach,register,forget,list,roleOf,state,act,openFor,clockOverride,menuUrl,catalog,ACTIONS:A,_sessions:sessions};
