// Non-blocking session log.
//
// Node runs the whole server on one thread. The old logger did `console.log` plus
// `fs.appendFileSync` for EVERY packet; on Windows both block, so while the process was printing
// it could not acknowledge SOE packets. More input meant more packets, more blocking and later
// acks until the client treated the link as dead. Per-packet events are therefore counted and
// summarised, the file is written through a buffered stream, and the console is rate limited.
const fs=require('node:fs');

// Emitted once per packet (or more): never worth a line each.
const HIGH_FREQUENCY=new Set(['world-packet','world-position-sample','login-packet','login16-request','login16-reply']);
const CONSOLE_LINES_PER_SECOND=40;
const SUMMARY_INTERVAL_MS=5000;

function createLogger(logPath,{verbose=process.env.Z1BR_VERBOSE==='1',quiet=false,now=Date.now}={}) {
  const stream=fs.createWriteStream(logPath,{flags:'a',highWaterMark:1<<16});
  stream.on('error',()=>{}); // a full disk must not take the game server down
  const traffic={packets:0,bytes:0,headers:new Map(),suppressed:0};
  let consoleBudget=CONSOLE_LINES_PER_SECOND,consoleWindow=now();
  const write=line=>{stream.write(line+'\n');};
  const print=line=>{
    if(quiet)return;
    const time=now();
    if(time-consoleWindow>=1000){consoleWindow=time;consoleBudget=CONSOLE_LINES_PER_SECOND;}
    if(consoleBudget>0){consoleBudget--;process.stdout.write(line+'\n');}else traffic.suppressed++;
  };
  const flush=()=>{
    if(!traffic.packets&&!traffic.suppressed)return;
    const busiest=[...traffic.headers].sort((a,b)=>b[1]-a[1]).slice(0,6).map(([header,count])=>`${header}:${count}`);
    write(JSON.stringify({event:'traffic',seconds:SUMMARY_INTERVAL_MS/1000,packets:traffic.packets,
      bytes:traffic.bytes,busiest,consoleSuppressed:traffic.suppressed}));
    traffic.packets=0;traffic.bytes=0;traffic.headers.clear();traffic.suppressed=0;
  };
  const timer=setInterval(flush,SUMMARY_INTERVAL_MS);timer.unref?.();
  const log=line=>{
    // Cheap pre-check: the event name sits at the front of every line this project emits.
    const match=/^\{"event":"([^"]+)"/.exec(line);
    if(match&&HIGH_FREQUENCY.has(match[1])) {
      traffic.packets++;
      const bytes=/"bytes":(\d+)/.exec(line);if(bytes)traffic.bytes+=Number(bytes[1]);
      const header=/"header":"([0-9a-f]{2})/.exec(line);
      if(header)traffic.headers.set(header[1],(traffic.headers.get(header[1])||0)+1);
      if(verbose)write(line);
      return;
    }
    write(line);print(line);
  };
  log.flush=flush;
  log.close=()=>new Promise(resolve=>{clearInterval(timer);flush();stream.end(resolve);});
  return log;
}
module.exports={createLogger,HIGH_FREQUENCY};
