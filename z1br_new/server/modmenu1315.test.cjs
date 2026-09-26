const test=require('node:test'),assert=require('node:assert/strict');
const http=require('node:http');
const menu=require('./modmenu1315.cjs');
const {startGateway}=require('./local-gateway.cjs');

function fakePlayer(name,id,{localOwner=true}={}) {
  const sent=[];
  const client={name};
  const s=menu.register(client,{character:{id,name,gender:1,profileId:270},send:p=>sent.push(p),mode:'combat',localOwner});
  return {client,s,sent};
}
function call(port,method,path,body,origin) {
  return new Promise((resolve,reject)=>{
    const data=body?JSON.stringify(body):null;
    const req=http.request({host:'127.0.0.1',port,method,path,headers:{'content-type':'application/json',
      ...(origin?{origin}:{}),...(data?{'content-length':Buffer.byteLength(data)}:{})}},res=>{
      let text='';res.on('data',c=>text+=c);res.on('end',()=>resolve({status:res.statusCode,body:text,type:res.headers['content-type']}));});
    req.on('error',reject);if(data)req.write(data);req.end();
  });
}

test('time dragger sends GameTimeSync and holds for the 1b replies',()=>{
  const {client,s,sent}=fakePlayer('Mod','5507897539445753685');
  try{
    const token=new URL(menu.menuUrl(s)).searchParams.get('t');
    const r=menu.act(token,'time',{hours:21.5});
    assert.equal(r.ok,true,r.error);
    const packet=sent.at(-1);
    assert.equal(packet[0],0x1b);assert.equal(packet.length,14);
    assert.equal(Number(packet.readBigUInt64LE(1))%86400,21*3600+30*60);
    assert.equal(packet.readFloatLE(9),0);             // held, not flowing
    const again=menu.clockOverride(client);
    assert.equal(Number(again.readBigUInt64LE(1))%86400,21*3600+30*60);
  }finally{menu.forget(client);}
});
test('god mode sends full health and stamina (family 0x7d) and stops when turned off',()=>{
  const {client,s,sent}=fakePlayer('Mod','5507897539445753685');
  try{
    const token=new URL(menu.menuUrl(s)).searchParams.get('t');
    assert.equal(menu.act(token,'god',{on:true}).ok,true);
    const resources=sent.filter(p=>p[0]===0x7d);
    assert.equal(resources.length,2);
    assert.equal(resources[0].readUInt32LE(18+12),10000);   // health value
    assert.equal(resources[1].readUInt32LE(18+12),600);     // stamina value
    assert.equal(menu.act(token,'god',{on:false}).ok,true);
    assert.equal(s.flags.god,false);
  }finally{menu.forget(client);}
});
test('roles: players cannot use the menu, moderators cannot use admin actions',()=>{
  const {client,s}=fakePlayer('Randy','42',{localOwner:false});
  try{
    const token=new URL(menu.menuUrl(s)).searchParams.get('t');
    assert.equal(menu.state(token).me.role,'player');
    assert.equal(menu.act(token,'heal',{}).status,403);
    let replied='';menu.openFor(client,t=>replied=t);
    assert.match(replied,/admins and moderators/);
  }finally{menu.forget(client);}
});
test('undecoded actions refuse instead of guessing',()=>{
  const {client,s}=fakePlayer('Mod','1');
  try{
    const token=new URL(menu.menuUrl(s)).searchParams.get('t');
    const st=menu.state(token);
    for(const [name,a] of Object.entries(st.actions)) if(a.blocked) assert.equal(menu.act(token,name,{}).status,409,name);
  }finally{menu.forget(client);}
});
test('gateway serves the page and the API only to this PC and the page\'s own origin',async()=>{
  const {client,s}=fakePlayer('Mod','1');
  const gw=await startGateway({port:0,log:()=>{}});
  try{
    const port=gw.server.address().port,token=new URL(menu.menuUrl(s)).searchParams.get('t');
    const page=await call(port,'GET','/modmenu');
    assert.equal(page.status,200);assert.match(page.type,/text\/html/);assert.match(page.body,/Moderator Menu/);
    const st=await call(port,'GET',`/modmenu/api/state?t=${token}`);
    assert.equal(st.status,200);assert.equal(JSON.parse(st.body).me.name,'Mod');
    const ok=await call(port,'POST','/modmenu/api/act',{t:token,action:'heal',args:{}},`http://127.0.0.1:${port}`);
    assert.equal(ok.status,200,ok.body);
    const evil=await call(port,'POST','/modmenu/api/act',{t:token,action:'heal',args:{}},'http://evil.example');
    assert.equal(evil.status,403);
  }finally{gw.server.close();menu.forget(client);}
});
test('decoded actions emit the recovered layouts (sizes from the client readers)',()=>{
  const {client,s,sent}=fakePlayer('Mod','5507897539445753685');
  try{
    const token=new URL(menu.menuUrl(s)).searchParams.get('t');
    s.position=[-120,24.88,-450];s.yaw=0;
    const last=()=>sent.at(-1),run=(name,args)=>{const r=menu.act(token,name,args);assert.equal(r.ok,true,`${name}: ${r.error}`);return last();};
    let p=run('teleport',{to:[10,20,30]});assert.equal(p.length,38);assert.equal(p.readUInt16LE(1),0x0a);assert.equal(p.readFloatLE(3),10);assert.equal(p[35],1);
    p=run('weather',{preset:'foggyday'});assert.equal(p[0],0xb7);
    p=run('announce',{text:'hello'});assert.equal(p[0],0x3c);assert.equal(p.length,14+5);
    p=run('prop',{model:9218});assert.equal(p[0],0x81);assert.equal(p.length,75);
    p=run('npc',{model:9002});assert.equal(p[0],0xc3);assert.equal(p.length,215+4);          // name "Deer"
    p=run('vehicle',{id:1});assert.equal(p[0],0xc4);assert.equal(p.length,242);
    p=run('fly',{on:true});assert.equal(p.readBigUInt64LE(10),1n|(1n<<29n));              // visible + Flying
    const before=sent.length;run('strip',{});
    const deletes=sent.slice(before).filter(x=>x[0]===0x11&&x[1]===0x04);
    assert.ok(deletes.length>=12);assert.ok(deletes.every(x=>x.length===28));
    const removed=sent.length;run('cleanup',{});
    assert.equal(sent.slice(removed).filter(x=>x[0]===0x0f&&x[1]===0x01).length,3);          // prop, npc, vehicle
  }finally{menu.forget(client);}
});
test('player positions are read from the client\'s own channel-2 updates',()=>{
  const P=require('./modmenu-packets1315.cjs');
  assert.deepEqual(P.readPosition(Buffer.from('0200be1e0000001d7701c24d257e05','hex')).position,[-120.03,24.88,-449.96]);
  assert.deepEqual(P.readPosition(Buffer.from('ff01d8100000000511057701c24d457e05008000','hex')).position,[-120,24.88,-450]);
  assert.equal(P.readPosition(Buffer.from('0008dc1b00000000','hex')),null);
});
test('the menu page script parses (the in-game browser gets no second chance)',()=>{
  const html=require('node:fs').readFileSync(require('node:path').join(__dirname,'modmenu1315.html'),'utf8');
  const js=html.slice(html.indexOf('<script>')+8,html.lastIndexOf('</script>'));
  assert.doesNotThrow(()=>new Function(js));
  assert.doesNotMatch(js,/=>|\bconst |\blet |`/,'keep the page ES5 for the embedded browser');
});
test('in game: /menu is numbered, typed commands act, players are refused',()=>{
  const admin=require('./admin1315.cjs');
  const {client,s,sent}=fakePlayer('Mod','5507897539445753685');
  const other=fakePlayer('Randy','42',{localOwner:false});
  try{
    const lines=[];const reply=t=>lines.push(t);
    assert.equal(menu.chat(client,'menu',[],reply),true);assert.match(lines[0],/MODERATOR MENU/);
    lines.length=0;menu.chat(client,'menu',['1','1'],reply);assert.match(lines[0],/God mode on/);assert.equal(s.flags.god,true);
    lines.length=0;menu.chat(client,'time',['21:30'],reply);assert.match(lines[0],/21:30/);
    lines.length=0;menu.chat(client,'tp',['1','2','3'],reply);assert.match(lines[0],/1\.0, 2\.0, 3\.0/);assert.equal(sent.at(-1).length,38);
    lines.length=0;menu.chat(client,'weather',['snow'],reply);assert.equal(sent.at(-1)[0],0xb7);
    lines.length=0;menu.chat(client,'spawn',['atv'],reply);assert.match(lines[0],/ATV spawned/);
    // the client sends ExecuteCommand with flhash(UPPER(name))
    assert.equal(menu.nameForHash(admin.flhash('MENU')),'menu');assert.equal(menu.nameForHash(admin.flhash('TP')),'tp');
    lines.length=0;menu.chat(other.client,'menu',[],reply);assert.match(lines[0],/admins and moderators/);
    lines.length=0;menu.chat(other.client,'god',[],reply);assert.match(lines[0],/admins and moderators/);
    assert.equal(menu.chat(client,'notacommand',[],reply),false);
  }finally{menu.act(new URL(menu.menuUrl(s)).searchParams.get('t'),'god',{on:false});menu.forget(client);menu.forget(other.client);}
});
test('the host panel: role in SendSelf (combat only), panel requests act through the menu',()=>{
  const world=require('./world1315.cjs'),P=require('./modmenu-packets1315.cjs'),{Writer}=require('./login16.cjs');
  const character={id:'5507897539445753685',name:'HOB32',gender:1,headId:1,skinToneId:1,profileId:270};
  const combat=world.playerData(character,{mode:'combat'}),lobby=world.playerData(character,{mode:'lobby'});
  // the blob gains its name strings before 825, so the role sits at len-16 (where reader 0x140e16d80 takes it)
  assert.equal(combat.readUInt32LE(combat.length-16),4);assert.equal(lobby.readUInt32LE(lobby.length-16),0);
  const {client,s,sent}=fakePlayer('HOB32','5507897539445753685');
  try{
    const w=new Writer(0x09);w.parts.push(Buffer.from([0x59,0]));w.uint32(6).uint64(0n);
    for(const f of [0,0,0,1]){const b=Buffer.alloc(4);b.writeFloatLE(f);w.parts.push(b);}w.string('').uint32(21).uint32(0);
    menu.organizedRequest(client,P.parseOrganizedRequest(w.finish()));
    const clock=sent.find(p=>p[0]===0x1b);assert.ok(clock);assert.equal(Number(clock.readBigUInt64LE(1))%86400,21*3600);
    const list=P.participants([{guid:1n,name:'A'},{guid:2n,name:''}]);
    assert.equal(list.length,3+8+84+1+84+4);
  }finally{menu.forget(client);}
});
test('login handoff is untouched: the menu says nothing until the client has finished loading',()=>{
  const {EventEmitter}=require('node:events');
  const soe=new EventEmitter(),out=[],client={id:'c'};
  soe.sendAppData=(c,p)=>out.push(p);
  const protocol={pack_tunnel_data_packet_for_client:p=>p};
  const gate=require('./packet-gate1315.cjs'),parse=gate.parse;
  const packets=[];gate.parse=(proto,data)=>packets.shift()||{};
  const authenticated=new Map([[client,{id:'5507897539445753685',name:'HOB32',worldMode:'combat'}]]);
  try{
    menu.attach(soe,protocol,()=>{},authenticated,{defaultMode:'combat'});
    packets.push({name:'TunnelPacket',channel:0,tunnel_data:Buffer.from([0x1b,0,0,0,0,0,0,0,0,0,0,0,0,0])});
    soe.emit('appdata',client,Buffer.alloc(1),false);
    assert.equal(out.length,0,'nothing sent while loading');
    packets.push({name:'TunnelPacket',channel:0,tunnel_data:Buffer.from([0x02,0x01])});
    soe.emit('appdata',client,Buffer.alloc(1),false);
    assert.ok(out.length>1);assert.ok(out.every(p=>(p[0]===0x09&&p[1]===0x3e)||(p[0]===0xcf&&p[1]===0x02)));
    const n=out.length;packets.push({name:'TunnelPacket',channel:0,tunnel_data:Buffer.from([0x02,0x01])});
    soe.emit('appdata',client,Buffer.alloc(1),false);assert.equal(out.length,n,'once per session');
  }finally{gate.parse=parse;menu.forget(client);}
});
