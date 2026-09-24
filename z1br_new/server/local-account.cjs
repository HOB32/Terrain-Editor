const fs=require('node:fs');
const path=require('node:path');
const {randomUUID,randomBytes,timingSafeEqual}=require('node:crypto');

function ensureLocalAccount(stateRoot) {
  fs.mkdirSync(stateRoot,{recursive:true});
  const file=path.join(stateRoot,'local-account.json');
  if(!fs.existsSync(file)) {
    const record={version:1,id:randomUUID(),provider:'local',username:'admin',
      characterStore:'characters16.json',createdAt:new Date().toISOString()};
    try {fs.writeFileSync(file,JSON.stringify(record,null,2)+'\n',{flag:'wx'});}
    catch(error) {if(error.code!=='EEXIST') throw error;}
  }
  const account=JSON.parse(fs.readFileSync(file,'utf8'));
  if(account.version!==1||account.provider!=='local'||account.username!=='admin'||
      !/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/.test(account.id)||
      account.characterStore!=='characters16.json') throw new Error('Invalid local account file');
  // This single local account owns the existing character store. No character
  // IDs or appearance data are regenerated when adopting that store.
  return Object.freeze({...account,storeFile:path.join(stateRoot,account.characterStore)});
}

function createLaunchSession(account,{now=Date.now,ttlMs=8*60*60*1000}={}) {
  if(!account?.id||account.provider!=='local') throw new Error('Expected local account');
  if(!Number.isSafeInteger(ttlMs)||ttlMs<=0) throw new Error('Invalid session lifetime');
  const ticket=randomBytes(32).toString('base64url'),expected=Buffer.from(ticket);
  const expiresAt=now()+ttlMs; let revoked=false;
  return Object.freeze({account,ticket,expiresAt,
    get active(){return !revoked&&now()<expiresAt;},
    verify(value){
      if(!this.active||typeof value!=='string') return false;
      const actual=Buffer.from(value);
      return actual.length===expected.length&&timingSafeEqual(actual,expected);
    },
    revoke(){revoked=true;}
  });
}
module.exports={ensureLocalAccount,createLaunchSession};
