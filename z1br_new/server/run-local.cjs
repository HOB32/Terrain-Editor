const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { startGateway } = require('./local-gateway.cjs');
const { installLogin16 } = require('./login16.cjs');
const { ensureLocalAccount, createLaunchSession } = require('./local-account.cjs');

async function main() {
  process.env.Z1BR_WORLD=process.argv.includes('--combat')?'combat':'lobby';
  const paths = require('./local-paths.cjs');
  const clientRoot = paths.clientRoot();
  process.env.Z1BR_CLIENT = clientRoot; // every module reads the client from here
  const repoRoot = paths.serverRoot();
  if (!process.argv.includes('--services-only') && !fs.existsSync(path.join(clientRoot,'.z1br-local-copy'))) {
    throw new Error('Prepare the test client first: ' + clientRoot);
  }
  if(require('./apply-preview-update.cjs').applyPrepared(clientRoot))
    console.log(JSON.stringify({event:'preview-assets-updated',customItems:18}));
  const stateRoot = path.join(__dirname, 'state');
  fs.mkdirSync(stateRoot, { recursive:true });
  const logPath = path.join(stateRoot, 'session-' + new Date().toISOString().replace(/[:.]/g,'-') + '.jsonl');
  const log = line => { console.log(line); fs.appendFileSync(logPath, line + '\n'); };
  const settings=require('./settings1315.cjs').loadInstalledSettings(clientRoot);
  log(JSON.stringify({event:'client-settings-ready',count:settings.length}));
  process.env.APPDATA = stateRoot;
  process.env.SERVER_BIND_ADDRESS = '127.0.0.1';
  process.env.SERVER_BIND_ADDRESS_V6 = '::1';
  process.env.SOLO_PLAY_IP = '127.0.0.1';
  process.env.DISABLE_PLUGINS = 'true';
  // The SOE layer prints a line per physical packet when DEBUG is set, which stalls the event
  // loop on a Windows console. Opt in with Z1BR_DEBUG=1 only when tracing the transport.
  if(process.env.Z1BR_DEBUG==='1') process.env.DEBUG = 'LoginServer,SOEServer';
  else delete process.env.DEBUG;
  const account=ensureLocalAccount(stateRoot),session=createLaunchSession(account);
  log(JSON.stringify({event:'local-account-ready',accountId:account.id,username:account.username,provider:account.provider}));
  const gateway = await startGateway({log,session});
  const { LoginServer } = paths.serverModule('out/servers/LoginServer/loginserver.js',repoRoot);
  const login = new LoginServer(1115);
  const parse = login.parseData.bind(login);
  login.parseData = (protocol, data) => {
    log(JSON.stringify({event:'login-packet', protocol, bytes:data.length, opcode:data[0]}));
    return parse(protocol, data);
  };
  installLogin16(login,{ticket:gateway.ticket,log,session,storeFile:account.storeFile});
  login._soeServer._connection.prependListener('message', (data) => {
    if (data.length >= 15 && data.readUInt16BE(0) === 1) {
      const end = data.indexOf(0,14);
      log(JSON.stringify({event:'session-request', protocol:data.subarray(14,end < 0 ? undefined : end).toString('ascii')}));
    }
  });
  await login.start();
  log(JSON.stringify({event:'ready', gateway:gateway.url, login:'127.0.0.1:1115', mode:process.env.Z1BR_WORLD, gameplayReady:false}));
  if (process.argv.includes('--services-only')) return;
  const logs = path.join(clientRoot,'Logs','local-test');
  fs.writeFileSync(path.join(clientRoot,'steam_persona_name.txt'),account.username,'utf8');
  for (const dir of [logs,path.join(logs,'local'),path.join(logs,'failure')]) fs.mkdirSync(dir,{recursive:true});
  const args = [ `sessionid=${gateway.ticket}`, 'server=127.0.0.1:1115', `SteamGatewayUrl=${gateway.url}`,
    'CommandQueue:motd_uri=http://127.0.0.1:8090/', 'CommandQueue:cb_uri=http://127.0.0.1:8090/',
    'CommandQueue:eula_uri=http://127.0.0.1:8090/', 'LaunchTelemetry:Url=http://127.0.0.1:8090/h1z1xx/live/',
    'Logging:ConsoleLogLevel=999','Logging:FileLogLevel=999','Logging:LocalLogLevel=999','Logging:ServerLogLevel=999',
    `Logging:Directory=${logs}`,`Logging:LocalDirectory=${path.join(logs,'local')}`,
    `Logging:FailureDirectory=${path.join(logs,'failure')}` ];
  if (process.argv.includes('--auto-login')) args.push('AutoLogin=1');
  const startedAt=Math.floor(Date.now()/1000);
  const consolePath=path.join(logs,'client-console-'+startedAt+'.log');
  const consoleFd=fs.openSync(consolePath,'a');
  let child;
  try {
    child = spawn(path.join(clientRoot,'H1Z1.exe'),args,{cwd:clientRoot, stdio:['ignore',consoleFd,consoleFd], windowsHide:false,
      env:{...process.env,H1Z1_STEAMSHIM_LOG:'1'}});
  } finally { fs.closeSync(consoleFd); }
  child.on('spawn',() => {
    log(JSON.stringify({event:'client-start',pid:child.pid}));
    const stackMarker=path.join(stateRoot,'capture-world-stack-once');
    if(fs.existsSync(stackMarker)) {
      fs.unlinkSync(stackMarker);
      const destination=path.resolve(__dirname,'../../work/world-stacks-'+child.pid+'.jsonl');
      const observer=spawn('python',[path.resolve(__dirname,'../../work/sample-world-stacks.py'),String(child.pid),clientRoot,logPath,destination],
        {windowsHide:true,stdio:['ignore','ignore','pipe']});
      observer.stderr.on('data',data=>fs.appendFileSync(destination+'.error.log',data));
      observer.on('error',error=>log(JSON.stringify({event:'world-observer-error',message:error.message})));
      log(JSON.stringify({event:'world-observer-armed',pid:child.pid}));
    }
    const marker=path.join(stateRoot,'snapshot-scene-code-once');
    if(fs.existsSync(marker)) {
      fs.unlinkSync(marker);
      const destination=path.resolve(__dirname,'../../work/scene-code-'+child.pid);
      const snapshot=spawn('python',[path.resolve(__dirname,'../../work/snapshot-scene-code.py'),String(child.pid),destination],
        {windowsHide:true,stdio:['ignore','pipe','pipe']});
      snapshot.stdout.on('data',data=>fs.appendFileSync(logPath,data));
      snapshot.stderr.on('data',()=>log(JSON.stringify({event:'scene-code-snapshot-error'})));
      snapshot.on('error',()=>log(JSON.stringify({event:'scene-code-snapshot-error'})));
    }
  });
  let reportedState='';
  const stateTimer=setInterval(()=>{
    try {
      const status=fs.readFileSync(path.join(clientRoot,'ClientStatus.xml'),'utf8');
      const currentRun=[...status.matchAll(/<Run\b[^>]*\/>/g)]
        .map(match=>match[0]).find(run=>Number(/statusTime="(\d+)"/.exec(run)?.[1])>=startedAt);
      const state=currentRun&&/statusName="([^"]+)"/.exec(currentRun)?.[1];
      if (state && state!==reportedState) {
        reportedState=state;
        log(JSON.stringify({event:'client-state',state}));
      }
    } catch(error) {
      if (error.code!=='ENOENT' && error.code!=='EBUSY') clearInterval(stateTimer);
    }
  },2000);
  stateTimer.unref();
  child.on('error',error => { log(JSON.stringify({event:'client-error',message:error.message})); process.exit(1); });
  child.on('exit',(code,signal) => { log(JSON.stringify({event:'client-exit',code,signal})); process.exit(code === 0 ? 0 : 1); });
  const stop = () => { child.kill(); process.exit(0); };
  process.on('SIGINT',stop); process.on('SIGTERM',stop);
}
main().catch(error => { console.error(error); process.exit(1); });
