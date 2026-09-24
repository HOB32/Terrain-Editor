// Read a session log and say what actually happened in the combat zone.
//
// "It is broken" is not actionable; "the client sent WeaponPacket 26 times and the server never
// answered" is. This reads state/session-*.jsonl, names every packet the client sent using the
// client's own registry, lists what the server replied with, and pulls out the client's own
// diagnostic lines (missing assets, failed downloads), which is usually where the real answer is.
//
//   node combat-report1315.cjs            # newest session log
//   node combat-report1315.cjs <file>     # a specific one
const fs=require('node:fs');
const path=require('node:path');
const names=require('./packet-names1315.cjs');

function newestLog(stateRoot=path.join(__dirname,'state')) {
  const logs=fs.readdirSync(stateRoot).filter(name=>/^session-.*\.jsonl$/.test(name)&&!name.endsWith('-shutdown.jsonl'))
    .map(name=>({name,at:fs.statSync(path.join(stateRoot,name)).mtimeMs}))
    .sort((a,b)=>b.at-a.at);
  if(!logs.length)throw new Error(`No session logs in ${stateRoot}`);
  return path.join(stateRoot,logs[0].name);
}

// The client's own log lines arrive as diagnostics. Most are the process list it dumps on start,
// which says nothing; asset and HTTP failures are the ones that matter.
const NOISE=/^[A-Z]:\\|^\s*$|^Total = |^First \d+ bytes/;
function interesting(message) {
  return message&&!NOISE.test(message)&&
    /fail|error|missing|not found|not in pack|cannot|unable|invalid|denied|timeout/i.test(message);
}

function read(file) {
  const requests=new Map(),replies=new Map(),diagnostics=new Map();
  const states=[],milestones=[];
  let lines=0,malformed=0;
  for(const line of fs.readFileSync(file,'utf8').split(/\r?\n/)) {
    if(!line.startsWith('{'))continue;
    lines++;
    let event; try{event=JSON.parse(line);}catch{malformed++;continue;}
    switch(event.event) {
      case 'client-request': {
        const payload=Buffer.from(event.data||'','hex');
        const label=names.describe(payload)?.label||`family ${names.hex(payload[0]??0)}`;
        const seen=requests.get(label)||{count:0,sample:event.data};
        requests.set(label,{count:seen.count+1,sample:seen.sample});
        break;
      }
      case 'client-request-census':
        for(const row of event.requests||[]) {
          const seen=requests.get(row.packet)||{count:0,census:0};
          requests.set(row.packet,{...seen,census:(seen.census||0)+row.count});
        }
        break;
      case 'world-reply': replies.set(event.name,(replies.get(event.name)||0)+1); break;
      case 'client-state': states.push(event.state); break;
      case 'client-diagnostic': {
        const message=String(event.message||'').trim();
        if(interesting(message))diagnostics.set(message,(diagnostics.get(message)||0)+1);
        break;
      }
      case 'combat-initialized': case 'combat-loadout': case 'world-queue-exit':
      case 'combat-stats': case 'world-client-finished-loading':
        milestones.push(event); break;
    }
  }
  return {file,lines,malformed,requests,replies,diagnostics,states,milestones};
}

function report(result) {
  const out=[`session ${path.basename(result.file)} - ${result.lines} logged events`+
    (result.malformed?` (${result.malformed} malformed)`:'')];
  out.push('');
  out.push('client run states:');
  out.push('  '+(result.states.join(' -> ')||'(none recorded)'));
  out.push('');
  out.push('what the server sent:');
  for(const [name,count] of [...result.replies].sort((a,b)=>b[1]-a[1]))
    out.push(`  ${String(count).padStart(4)}x  ${name}`);
  out.push('');
  out.push('what the client asked for (sampled / total seen):');
  if(!result.requests.size)out.push('  (nothing captured)');
  for(const [label,row] of [...result.requests].sort((a,b)=>(b.census||b.count)-(a.census||a.count))) {
    out.push(`  ${String(row.count||0).padStart(4)} / ${String(row.census??'?').padStart(5)}  ${label}`);
    if(row.sample)out.push(`                  ${row.sample.slice(0,96)}`);
  }
  out.push('');
  out.push('client complaints:');
  if(!result.diagnostics.size)out.push('  (none)');
  for(const [message,count] of [...result.diagnostics].sort((a,b)=>b[1]-a[1]))
    out.push(`  ${String(count).padStart(4)}x  ${message.replace(/\s+/g,' ').slice(0,140)}`);
  out.push('');
  const combat=result.milestones.filter(event=>event.event==='combat-initialized');
  out.push(`combat zone entered: ${combat.length?'yes':'NO'}`+
    (combat.length?` (${combat[0].zone}, character ${combat[0].characterId})`:''));
  out.push(`loadout packets sent: ${result.milestones.filter(event=>event.event==='combat-loadout').length}`);
  return out.join('\n');
}

module.exports={newestLog,read,report,interesting};
if(require.main===module)console.log(report(read(process.argv[2]||newestLog())));
