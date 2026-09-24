const { timingSafeEqual } = require('node:crypto');

// BR1315 1.0.326.439939: request writer RVA 0x26f1bc0,
// reply reader RVA 0x26f26b0, location reader RVA 0x26f1fa0,
// empty character-list reader RVA 0x26f71d0. See PROTOCOL-NOTES.md.
class Reader {
  constructor(data) { this.data = data; this.offset = 0; }
  take(count) {
    if (!Number.isInteger(count) || count < 0 || count > this.data.length-this.offset) throw new Error('Truncated LoginUdp_16 field');
    const value = this.data.subarray(this.offset,this.offset+count); this.offset += count; return value;
  }
  byte() { return this.take(1)[0]; }
  uint32() { return this.take(4).readUInt32LE(); }
  string() {
    const length = this.uint32();
    if (length > 16384) throw new Error('Oversized LoginUdp_16 string');
    return this.take(length).toString('utf8');
  }
  end() { if (this.offset !== this.data.length) throw new Error('Unexpected trailing LoginUdp_16 data'); }
}
class Writer {
  constructor(opcode) { this.parts = [Buffer.from([opcode])]; }
  byte(value) { this.parts.push(Buffer.from([value ? 1 : 0])); return this; }
  uint8(value) { const data=Buffer.alloc(1); data.writeUInt8(value); this.parts.push(data); return this; }
  uint32(value) { const data=Buffer.alloc(4); data.writeUInt32LE(value); this.parts.push(data); return this; }
  uint64(value) { const data=Buffer.alloc(8); data.writeBigUInt64LE(BigInt(value)); this.parts.push(data); return this; }
  blob(value) { this.uint32(value.length); this.parts.push(value); return this; }
  string(value) { return this.blob(Buffer.from(value,'utf8')); }
  finish() { return Buffer.concat(this.parts); }
}
function parseLoginRequest(data) {
  if (!Buffer.isBuffer(data) || data.length > 65536) throw new Error('Invalid LoginUdp_16 request');
  const reader = new Reader(data);
  if (reader.byte() !== 1) throw new Error('Expected LoginRequest');
  const [session, fingerprint, locale, thirdPartyAuthTicket, thirdPartyUserId, thirdPartyId] =
    Array.from({length:6}, () => reader.string());
  reader.end();
  return {session,fingerprint,locale,thirdPartyAuthTicket,thirdPartyUserId,thirdPartyId};
}
function buildLoginReply({loggedIn=true, status=1, resultCode=0, applicationPayload=Buffer.alloc(0)} = {}) {
  return new Writer(2).byte(loggedIn).uint32(status).uint32(resultCode)
    .byte(false).byte(false).byte(false) // member, underage, internal
    .string('STATION').uint32(0) // empty account features
    .blob(applicationPayload).uint32(0) // empty error details
    .string('GB')
    .string('127.0.0.1').byte(false).string('GB').string('United Kingdom')
    .string('').string('').string('').string('').string('').string('')
    .string('').uint32(0).finish(); // email address, email status
}
function buildEmptyCharacterList() {
  return new Writer(0x0c).uint32(1).byte(false).uint32(0).finish();
}
function replyToNameCheck(data) {
  const outer=new Reader(data);
  if (outer.byte()!==16) throw new Error('Expected local name-check tunnel');
  const serverId=outer.take(8).readBigUInt64LE();
  const length=outer.uint32();
  const inner=new Reader(outer.take(length)); outer.end();
  const opcode=inner.byte();
  if ((serverId!==0n && serverId!==1n) || opcode!==0x95) throw new Error(`Unsupported local tunnel request: route=${serverId}, opcode=${opcode}`);
  const requestType=inner.byte();
  if (requestType!==1) throw new Error(`Unsupported name-check subtype: ${requestType}`);
  const firstName=inner.string(), lastName=inner.string(); inner.end();
  // The client uses status 1 for success and 3 for an invalid name.
  const valid=/^[A-Za-z0-9]{3,20}$/.test(firstName) && lastName.trim()==='';
  const payload=new Writer(0x95).uint8(2).string(firstName).string(lastName).uint32(valid?1:3).finish();
  return {data:new Writer(17).uint64(serverId).blob(payload).finish(),requestType,valid};
}
function buildServerList({training=false}={}) {
  // BR1315 reads login-host selection metadata from PopulationOobData XML.
  // This advertises the local development host, not a implemented gameplay world.
  const population='<Population PctCap="0" QPctCap="0" PingAdr="127.0.0.1:1115" Rulesets="" MName="Local development" Mode="0" IsLogin="1" IsWL="0" IsEvt="0" PL="0" PopLock="0" GP="50" BP="200" DC="AMS" Platform="0" StartupTime="0" MaxPop="1"><Fac/></Population>';
  const w=new Writer(0x0e).uint32(training?2:1)
    .uint64(1).string('Local Z1BR development').uint32(0)
    .string('Local protocol development; gameplay is not implemented').uint32(0)
    .string('<ServerInfo Region="EU" Subregion="Local"/>').string('')
    .byte(false).byte(false) // DbProcessor, State=0 (no locked/down bits)
    .byte(false).string(population).byte(true);
  if(training)w.uint64(2).string('Local Combat Training').uint32(0)
    .string('Local PracticeZone weapon and bot testing').uint32(0)
    .string('<ServerInfo Region="EU" Subregion="Local"/>').string('')
    .byte(false).byte(false).byte(false)
    .string(population.replace('Mode="0"','Mode="31"').replace('IsLogin="1"','IsLogin="0"')
      .replace('Rulesets=""','Rulesets="CombatPractice"')
      .replace('Local development','Combat Training')).byte(true);
  return w.finish();
}
function installLogin16(login, {ticket,log,storeFile,session,worldGatewayFactory}) {
  if(session&&storeFile!==session.account.storeFile) throw new Error('Character store does not belong to this local account');
  const soe=login._soeServer;
  const oldHandlers=soe.listeners('appdata');
  const authenticated=new WeakSet();
  soe.removeAllListeners('appdata');
  const send=(client,name,data) => {
    soe.sendAppData(client,data);
    log(JSON.stringify({event:'login16-reply',name,bytes:data.length}));
  };
  const context={authenticated,ticket:session?.ticket||ticket,log,send,storeFile,session,worldGatewayFactory};
  soe.on('appdata',async (client,data) => {
    if (client.protocolName !== 'LoginUdp_16') {
      for (const handler of oldHandlers) await handler(client,data);
      return;
    }
    // Reload trusted local development code while retaining session state.
    // The client retries requests, so subsequent packets use the latest handler.
    try {
      delete require.cache[__filename];
      return require(__filename).handleLogin16(context,client,data);
    } catch(error) {
      log(JSON.stringify({event:'login16-reload-error',message:error.message}));
    }
  });
}
function handleLogin16({authenticated,ticket,log,send,storeFile,session,worldGatewayFactory},client,data) {
    log(JSON.stringify({event:'login16-request',opcode:data[0],bytes:data.length}));
    try {
      if (data[0]===1) {
        authenticated.delete(client);
        const request=parseLoginRequest(data);
        const actual=Buffer.from(request.session), expected=Buffer.from(ticket);
        if (session ? !session.verify(request.session) : actual.length!==expected.length || !timingSafeEqual(actual,expected)) {
          log(JSON.stringify({event:'login16-rejected',reason:'Session does not match this local launch'}));
          send(client,'LoginReply',buildLoginReply({loggedIn:false,status:0,resultCode:5}));
          return;
        }
        authenticated.add(client);
        if(session) log(JSON.stringify({event:'local-account-authenticated',accountId:session.account.id,username:session.account.username}));
        log(JSON.stringify({event:'login16-decoded',locale:request.locale,fingerprintBytes:Buffer.byteLength(request.fingerprint)}));
        send(client,'LoginReply',buildLoginReply());
      } else if(session&&!session.active) {
        authenticated.delete(client);
        log(JSON.stringify({event:'login16-rejected',reason:'Local launch session expired'}));
      } else if (data[0]===0x0b && authenticated.has(client)) {
        if (data.length!==1) throw new Error('Unexpected character-list request payload');
        const characters=require('./characters16.cjs');
        send(client,'CharacterSelectInfoReply',characters.characterList(characters.readCharacters(storeFile)));
      } else if (data[0]===5 && authenticated.has(client)) {
        const characters=require('./characters16.cjs');
        const character=characters.createCharacter(data,storeFile);
        send(client,'CharacterCreateReply',characters.createReply(character.id));
        log(JSON.stringify({event:'login16-character-created',characterId:character.id}));
      } else if (data[0]===7 && authenticated.has(client)) {
        return require('./character-login16.cjs').handle(data,storeFile,log,{gatewayFactory:worldGatewayFactory,accountId:session?.account.id})
          .then(reply=>send(client,'CharacterLoginReply',reply))
          .catch(error=>log(JSON.stringify({event:'character-login-error',message:error.message})));
      } else if (data[0]===0x0d && authenticated.has(client)) {
        if (data.length!==1) throw new Error('Unexpected server-list request payload');
        send(client,'ServerListReply',buildServerList({training:true}));
      } else if (data[0]===0x10 && authenticated.has(client)) {
        log(JSON.stringify({event:'login16-tunnel-header',header:data.subarray(0,15).toString('hex')}));
        const reply=replyToNameCheck(data);
        send(client,'NameValidationReply',reply.data);
        log(JSON.stringify({event:'login16-name-check',requestType:reply.requestType,valid:reply.valid}));
      } else {
        if (data[0]===0x10 && authenticated.has(client)) log(JSON.stringify({event:'login16-tunnel-header',header:data.subarray(0,15).toString('hex')}));
        log(JSON.stringify({event:'login16-unimplemented',opcode:data[0],bytes:data.length}));
      }
    } catch(error) {
      log(JSON.stringify({event:'login16-invalid',message:error.message}));
      if(data[0]===5 && authenticated.has(client)) send(client,'CharacterCreateReply',require('./characters16.cjs').createReply(0,0));
    }
}
module.exports={Reader,Writer,parseLoginRequest,buildLoginReply,buildEmptyCharacterList,buildServerList,replyToNameCheck,handleLogin16,installLogin16};

