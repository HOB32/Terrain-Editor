const {Writer}=require('./login16.cjs');
const {loadInstalledSettings,encodeSettings,literalLz4}=require('./settings1315.cjs');

function initializationParameters() {
  // BR1315 consumer 0x140efce20, reader 0x140e48d38,
  // ruleset collection reader 0x140e37220. Empty rulesets are valid framing.
  return new Writer(0x63).string('LIVE_KOTK').string('SKU_Is_KotK').uint32(0).finish();
}
// The zone's sky (reader 0x140e2e910, decoded from the running client): 21 floats, the cloud
// texture name, then 12 floats - ClientProtocol_1080's skyData field for field (overcast, fog
// density/floor/gradient, precipitation, temperature, sky clarity, four cloud weights, transition,
// sun axis, wind, rain; then the stratus/cumulus cloud layers, silver lining and cloud shadows).
// It sets how the world looks as much as the lighting file does: the old placeholders (clarity 1,
// no fog, no clouds, 20 F) gave a flat, cold sky. The default is h1emu's `z1br` template, its
// recreation of the KotK (2016/17) weather; Z1BR_WEATHER names another template from the same
// 2016 weather.json (morning, sunset, foggyday, ...) and Z1BR_WEATHER=off restores the placeholders.
const SKY_FIELDS=['overcast','fogDensity','fogFloor','fogGradient','globalPrecipitation','temperature',
  'skyClarity','cloudWeight0','cloudWeight1','cloudWeight2','cloudWeight3','transitionTime','sunAxisX',
  'sunAxisY','sunAxisZ','windDirectionX','windDirectionY','windDirectionZ','wind','rainMinStrength',
  'rainRampupTimeSeconds'];
const CLOUD_FIELDS=['stratusCloudTiling','stratusCloudScrollU','stratusCloudScrollV','stratusCloudHeight',
  'cumulusCloudTiling','cumulusCloudScrollU','cumulusCloudScrollV','cumulusCloudHeight','cloudAnimationSpeed',
  'cloudSilverLiningThickness','cloudSilverLiningBrightness','cloudShadows'];
const PLACEHOLDER_SKY=Object.freeze({name:'off',floats:[0,0,1,1,0,20,1,0,0,0,0,0,0,1,0,0,0,0,0,0,0],cloudFile:'',clouds:Array(12).fill(0)});
function skyTemplate(name=process.env.Z1BR_WEATHER||'z1br',templates,overrides={}) {
  if(name==='off')return PLACEHOLDER_SKY;
  if(!templates) {
    const file=require('node:path').join(require('./local-paths.cjs').serverRoot(),'data','2016','dataSources','weather.json');
    templates=JSON.parse(require('node:fs').readFileSync(file,'utf8'));
  }
  const found=templates[name];
  if(!found)throw new Error(`Z1BR_WEATHER: no weather template "${name}" (have: ${Object.keys(templates).join(', ')}, off)`);
  const t={...found,...overrides};
  const num=key=>{const v=Number(t[key]??t[key.replace('rainMin','rainmin')]??0);return Number.isFinite(v)?v:0;};
  return {name,floats:SKY_FIELDS.map(num),cloudFile:String(t.cloudFile||''),clouds:CLOUD_FIELDS.map(num)};
}
// What the client does with the sky (decoded, 0x142a70862..0x142a70c45): when globalPrecipitation
// (sky +0x48) is above 0 it sets the four weather flags and enables the pipeline's RainRead/Write
// and SnowRead/Write stages by name; otherwise they stay off. Then, with f = clamp((temperature -
// 30) * 0.2, 0, 1): rain = precipitation (ramped over rainRampupTimeSeconds, at least rainMinStrength)
// * f, and snow cover = 1 - f. So snow on every surface - roofs, roads, cars - needs precipitation
// > 0 AND temperature <= 30 F (no rain then, since f = 0); any precipitation above 35 F is rain.
// Hence the ordinary sky is kept dry (h1emu's z1br template has precipitation 1 at 75 F, which
// here is a permanent downpour) unless Z1BR_WEATHER names a template on purpose.
const DRY={globalPrecipitation:0};
const skyCache=new Map();
function skyFor(world={}) {
  const season=seasonFor(world);
  const key=season?'season':'plain';
  if(!skyCache.has(key)) {
    if(!season)skyCache.set(key,skyTemplate(undefined,undefined,process.env.Z1BR_WEATHER?{}:DRY));
    else {
      // The Christmas snow globe, from the season project (Terrain tool, Christmas tab): its cold
      // (end temperature, <= 30 F), fog, overcast and wind - the same mapping the old launcher's
      // season.js uses. Precipitation stays 0, so the engine's full-screen snow pass stays OFF:
      // it snows every upward surface, clothes and gear included (seen in game 2026-09-25). The
      // snow comes from the season's assets instead (season1315.py: ground types, frosted trees,
      // frosted far-ground tiles). Z1BR_SEASON_SNOW_PASS=1 turns the pass back on.
      const lerp=(a,b,t)=>a+(b-a)*t,fog=season.fog,overcast=season.overcast;
      skyCache.set(key,skyTemplate('winter',undefined,{temperature:season.temperature,globalPrecipitation:process.env.Z1BR_SEASON_SNOW_PASS==='1'?1:0,
        rainMinStrength:0,rainRampupTimeSeconds:1,overcast:overcast*100,skyClarity:lerp(0.9,0.15,overcast),
        fogDensity:lerp(0.00002,0.0009,fog*fog),fogFloor:60,fogGradient:lerp(0.0006,0.004,fog),
        cloudWeight0:lerp(0.01,0.12,overcast),cloudWeight1:lerp(0.01,0.06,overcast),
        cloudWeight2:lerp(0.01,0.12,overcast),cloudWeight3:lerp(0.01,0.1,overcast),wind:season.wind,
        windDirectionX:2,windDirectionY:0,windDirectionZ:1,cloudFile:'sky_Z_clouds.dds',transitionTime:0}));
    }
  }
  return skyCache.get(key);
}
// The installed Christmas season (z1br_new/server/season1315.py) dresses the combat zone only.
// Z1BR_SEASON=0 ignores it. Values come from the season project when the hub's data root is
// known, else the project's defaults.
let seasonInfo;
function seasonFor(world={}) {
  if(world.mode!=='combat'||process.env.Z1BR_SEASON==='0')return null;
  if(seasonInfo===undefined) {
    seasonInfo=null;
    const fs=require('node:fs'),path=require('node:path');
    try {
      const client=require('./local-paths.cjs').clientRoot();
      if(fs.existsSync(path.join(client,'season','manifest.json'))) {
        // The installed version's own project (<client>/season/project.json, written by the
        // Terrain tool's season install, with its theme) wins; else the hub's saved Christmas.
        let project={};
        try {project=JSON.parse(fs.readFileSync(path.join(client,'season','project.json'),'utf8'));}
        catch {
          try {
            const pointer=path.join(process.env.LOCALAPPDATA||'','h1z1-devhub','data-root.txt');
            const root=fs.existsSync(pointer)?fs.readFileSync(pointer,'utf8').trim():path.join(require('node:os').homedir(),'h1z1-devhub-data');
            project=JSON.parse(fs.readFileSync(path.join(root,'projects','seasons','christmas.json'),'utf8'));
          } catch {}
        }
        const theme=String(project.theme||'christmas').toLowerCase(),snow=project.snow||{};
        const number=(value,fallback)=>Number.isFinite(Number(value))?Number(value):fallback;
        seasonInfo=theme==='halloween'
          // Halloween: no snow (50 F), a heavy fog and overcast, the same moonlit night.
          ?{theme,temperature:number(project.weather?.temperature,50),fog:number(project.weather?.fog,0.85),
            overcast:number(project.weather?.overcast,0.8),wind:number(project.weather?.wind,1.5),
            time:process.env.Z1BR_SEASON_TIME||project.time||'21:00'}
          :{theme,temperature:Math.min(30,number(snow.end_temp,27)),fog:number(snow.fog,0.61),
            overcast:number(snow.overcast,0.65),wind:number(snow.wind,3),
            time:process.env.Z1BR_SEASON_TIME||'21:00'};
      }
    } catch {}
  }
  return seasonInfo;
}
function writeSky(w,sky=skyFor()) {
  const writeFloat=value=>{const b=Buffer.alloc(4);b.writeFloatLE(value);w.parts.push(b);};
  sky.floats.forEach(writeFloat);w.string(sky.cloudFile);sky.clouds.forEach(writeFloat);
}
const packedSettings=new WeakMap();
function zoneDetails(settings=loadInstalledSettings(),world={}) {
  // Reader 0x140e23d50; sky 0x140e2e910; compressed settings 0x140e2f8d0.
  // Scene metadata values are development defaults, pending live validation.
  const practice=world.mode==='combat';
  const w=new Writer(0x14).string(practice?'PracticeZone':'LoginZone').uint32(4).byte(false);
  writeSky(w,skyFor(world));
  // First u32 after the sky is the client's WORLD MODE (struct +0x2c -> setter 0x140f74010 ->
  // [game+0x389dc]). 4 = front-end lobby. Only in mode 4 does ClientSkinItemManager run
  // SelectEditorSkinItemCollectionId on ZoneDoneSendingInitialData (0x14114df33) and enable the
  // character / weapon / vehicle / skin previews. Mode 1 makes the client treat LoginZone as a
  // gameplay world, so the customisation screen stays empty ("AttachmentGroup has no entries").
  const WORLD_MODE=practice?1:4;
  w.uint32(WORLD_MODE).uint32(1).uint32(0).uint32(0).uint32(0).uint64(0)
    .byte(false).string('').string('').byte(true).byte(false).uint32(0);
  // This decoder REPLACES the client's defaults. An empty table crashes model
  // attachment initialization (null Model.DescriptorReplaceString lookup).
  // The settings table is the same for every login; encode and compress it once per table.
  let packed=packedSettings.get(settings);
  if(!packed){const encoded=encodeSettings(settings);packed={raw:encoded,compressed:literalLz4(encoded)};packedSettings.set(settings,packed);}
  const {raw,compressed}=packed;
  w.uint32(compressed.length).uint32(raw.length); w.parts.push(compressed);
  return w.finish();
}
const COMBAT_SPAWN=[-120,25.2,-450];
function beginZoning(world={}) {
  // In-world zone switch. Reader 0x140e220f0, consumer 0x140ef7880 ("RECEIVED=Begin
  // Zoning"): string zone | u32 type | vec4 position | vec4 rotation | sky 0x140e2e910 |
  // u8 | u32 world mode (+0x84 -> setter 0x140f74010) | f32 | u32 x4 | u64 | u8 x3 |
  // string | string | u32. The consumer drives the run-state transition and the
  // zone load (0x140f87a80); a reconnect alone leaves the client Running in the lobby.
  // world.position / world.sky: the Moderator Menu's re-zone teleport and weather (modmenu1315.cjs).
  const practice=world.mode==='combat';
  const w=new Writer(0x0b).string(practice?'PracticeZone':'LoginZone').uint32(4);
  const writeFloat=value=>{const b=Buffer.alloc(4); b.writeFloatLE(value); w.parts.push(b);};
  [...(world.position||(practice?COMBAT_SPAWN:[0,0,0])).slice(0,3),1,0,0,0,1].forEach(writeFloat);
  writeSky(w,world.sky||skyFor(world));
  w.byte(false).uint32(practice?1:4); writeFloat(0);
  w.uint32(1).uint32(0).uint32(0).uint32(0).uint64(0).byte(false).byte(false).byte(false)
    .string('').string('').uint32(0);
  return w.finish();
}
// Resolved from the installed HeadTypes table; the fixed list is only for a run with no client
// present (unit tests, the load harness), where no head is drawn anyway.
const FALLBACK_HEADS={1:'SurvivorMale_Head_01.adr',2:'SurvivorMale_Head_02.adr',
  3:'SurvivorFemale_Head_01.adr',4:'SurvivorFemale_Head_02.adr'};
function headActor(character) {
  try{return require('./identity1315.cjs').headActor(character);}
  catch{return FALLBACK_HEADS[character.headId]||'';}
}
function playerData(character,world={}) {
  if(!character || !/^[A-Za-z0-9]{3,20}$/.test(character.name)) throw new Error('Invalid local player');
  // Minimal empty-collection path through BR1315 reader 0x140e16d80.
  // Isolated native-decoder trace consumes exactly 841 bytes before names.
  const data=Buffer.alloc(841);
  data.writeBigUInt64LE(BigInt(character.id),0);
  data.writeBigUInt64LE(BigInt(character.id),8);
  // Installed Skin_01 survivor models. FullBody 9441 references a missing LOD material.
  data.writeUInt32LE(character.gender===2?9474:9469,24);
  data.writeUInt32LE(character.headId,56);
  data.writeUInt32LE(character.skinToneId,64);
  const position=world.mode==='combat'?COMBAT_SPAWN:require('./menu-scene1315.cjs').PREVIEW_POSITION;
  position.forEach((value,index)=>data.writeFloatLE(value,76+index*4));
  data.writeFloatLE(1,88); // position W
  data.writeFloatLE(1,104); // rotation W
  data.writeUInt32LE(character.gender,250);
  // Host role (reader 0x140e16d80, write 0x140e18285; blob len-16): >= 3 lets the client open its own
  // ADMIN_PANEL on O (UIBindingOrganizedPlay.IsModerator). The Moderator Menu decides who gets it.
  // Combat world only: in the lobby a non-zero role would also make the client think it is in a hosted
  // game (IsInHostedGame = role != 0) and change the play menu.
  if(world.mode==='combat')data.writeUInt32LE(require('./modmenu1315.cjs').hostRoleFor(character),825);
  const profileId=character.profileId??270;
  if(!Number.isInteger(profileId)||profileId<=0||profileId>0xffffffff) throw new Error('Invalid local profile');
  data.writeUInt32LE(1,222); // profile count
  data.writeUInt32LE(profileId,226); // selected profile, after profile collection
  // BR1315 profile reader 0x140e18980 consumes 88 bytes with no abilities.
  const profile=Buffer.alloc(88); profile.writeUInt32LE(profileId,0);
  // HeadTypes.txt carries eight faces, not the four an earlier fixed map assumed; ids 5-8 were
  // being sent as an empty head, which is a different character from the one that was created.
  const replacements=[[28,headActor(character)],[120,character.name],[132,character.name]];
  const parts=[]; let previous=0;
  for(const [offset,text] of replacements) {
    parts.push(data.subarray(previous,offset));
    const value=Buffer.from(text),field=Buffer.alloc(4+value.length);
    field.writeUInt32LE(value.length); value.copy(field,4); parts.push(field);
    previous=offset+4;
  }
  parts.push(data.subarray(previous,226),profile,data.subarray(226));
  return Buffer.concat(parts);
}
function sendSelf(character,world={}) {
  return new Writer(3).blob(playerData(character,world)).string('').string('').finish();
}
// Re-read per connection so the order can be changed between queue attempts
// without restarting the server: state/combat-strategy.json {"beginZoning":
// "before" | "after" | "only" | "none"}.
function combatStrategy() {
  try {
    const file=require('node:path').join(__dirname,'state','combat-strategy.json');
    const value=JSON.parse(require('node:fs').readFileSync(file,'utf8')).beginZoning;
    if(['before','after','only','none'].includes(value)) return {beginZoning:value};
  } catch {}
  return {beginZoning:'before'};
}
// GameTimeSync `1b | u64 unix seconds | f32 cycle speed | u8` (reader 0x141468a00, 14 bytes,
// handler 0x141469180 -> EVENT_GAME_TIME_UPDATED). The client asks for it with the same packet
// every ~11 s until it is answered. Weapon timers run on this clock: without it the client
// reports `ReloadWeapon / weapon is busy` forever and input locks as if the link were dead.
// The client reads the value modulo 86400 as the time of day (h1emu's IngameTimeManager keeps the
// same seconds-into-the-day clock). Every zone - the LoginZone menu and the combat zone - holds
// Z1BR_TIME_OF_DAY ("HH:MM", default 13:00 = 1 pm) STATIC: the same value in every reply, cycle
// speed 0, which is h1emu's frozen-time GameTimeSync (IngameTimeManager.getCycleSpeed). The weapon
// lock above was fixed by answering the sync at all; that a static answer keeps weapons working in
// BR1315 is not yet confirmed in game. Z1BR_TIME_FLOW=1 restores the clock that starts at that time
// and advances in real time (cycle speed 1).
function timeOfDaySeconds(text=process.env.Z1BR_TIME_OF_DAY||'13:00') {
  const match=/^\s*(\d{1,2})(?::(\d{2}))?\s*$/.exec(text);
  if(!match||Number(match[1])>23||Number(match[2]||0)>59) throw new Error('Z1BR_TIME_OF_DAY must be HH:MM (00:00-23:59)');
  return Number(match[1])*3600+Number(match[2]||0)*60;
}
const GAME_CLOCK_ORIGIN=Date.now(),GAME_CLOCK_START=timeOfDaySeconds();
// The zone's clock: the season's night (Z1BR_SEASON_TIME, default 21:00) in the season's zone,
// otherwise Z1BR_TIME_OF_DAY. Both static.
function clockFor(world={}) {
  const season=seasonFor(world);
  return gameTimeSync(undefined,undefined,season?timeOfDaySeconds(season.time):GAME_CLOCK_START);
}
function gameTimeSync(now=Date.now(), origin=GAME_CLOCK_ORIGIN, start=GAME_CLOCK_START, flow=process.env.Z1BR_TIME_FLOW==='1') {
  const seconds=Math.floor(origin/86400000)*86400+start+(flow?Math.floor((now-origin)/1000):0);
  const out=Buffer.alloc(14);out[0]=0x1b;
  out.writeBigUInt64LE(BigInt(seconds),1);out.writeFloatLE(flow?1:0,9);out[13]=0;
  return out;
}
function initialize(send,log,character,settings=loadInstalledSettings(),world={}) {
  const zoning=world.mode==='combat'?combatStrategy().beginZoning:'none';
  const packets=[['InitializationParameters',initializationParameters()]];
  if(zoning==='before'||zoning==='only') packets.push(['ClientBeginZoning',beginZoning(world)]);
  if(zoning!=='only') {
    packets.push(['SendZoneDetails',zoneDetails(settings,world)]);
    if(character) packets.push(['SendSelfToClient',sendSelf(character,world)]);
  }
  if(zoning==='after') packets.push(['ClientBeginZoning',beginZoning(world)]);
  packets.push(['GameTimeSync',clockFor(world)]);
  if(zoning!=='none') log(JSON.stringify({event:'combat-strategy',beginZoning:zoning}));
  for(const [name,packet] of packets) {
    send(packet);
    log(JSON.stringify({event:'world-reply',name,bytes:packet.length}));
  }
  log(JSON.stringify({event:'world-settings-sent',count:settings.length}));
}
module.exports={initializationParameters,zoneDetails,beginZoning,gameTimeSync,clockFor,timeOfDaySeconds,skyTemplate,skyFor,seasonFor,playerData,sendSelf,initialize};
