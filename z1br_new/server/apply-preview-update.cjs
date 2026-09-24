const fs=require('node:fs');
const path=require('node:path');
const crypto=require('node:crypto');
const {execFileSync}=require('node:child_process');
const FILES=Object.freeze(['PreviewAssets/data_x64_0.pack2','PreviewAssets/dynamic-appearance.bin',
  'PreviewAssets/preview-model-manifest.json','Locale/en_us_data.dat','Locale/en_us_data.dir']);
const hash=data=>crypto.createHash('sha256').update(data).digest('hex');

function applyPrepared(clientRoot,{checkRunning=true}={}) {
  const root=path.resolve(clientRoot),pending=path.join(root,'PreviewAssets/pending-update.json');
  if(!fs.existsSync(pending))return false;
  if(!fs.existsSync(path.join(root,'.z1br-local-copy')))throw new Error('Expected an isolated local client');
  const manifest=JSON.parse(fs.readFileSync(pending,'utf8'));
  if(manifest.version!==1||Object.keys(manifest.files).sort().join('|')!==[...FILES].sort().join('|'))
    throw new Error('Invalid prepared preview update');
  if(checkRunning&&process.platform==='win32') {
    // Pass the root as encoded script data, not interpolated shell syntax.
    const encoded=Buffer.from(path.join(root,'H1Z1.exe'),'utf16le').toString('base64');
    const script=`$ErrorActionPreference='Stop'; $target=[Text.Encoding]::Unicode.GetString([Convert]::FromBase64String('${encoded}')); $games=@(Get-CimInstance Win32_Process -Filter \"Name='H1Z1.exe'\"); if($games | Where-Object { -not $_.ExecutablePath -or $_.ExecutablePath -eq $target }) { exit 3 }`;
    try {execFileSync('powershell.exe',['-NoLogo','-NoProfile','-NonInteractive','-EncodedCommand',Buffer.from(script,'utf16le').toString('base64')],{windowsHide:true,stdio:'pipe'});}
    catch {throw new Error('Close the existing local game before applying its prepared wardrobe update.');}
  }
  const targets=FILES.map(relative=>{
    const target=path.resolve(root,relative),temporary=target+'.tmp';
    // lstatSync is deliberately used here so a broken link is still rejected,
    // but a missing temporary file is handled as an incomplete staged update
    // below instead of aborting the launcher with an opaque ENOENT.
    for(const file of [path.dirname(target),target,temporary]) {
      try {
        if(fs.lstatSync(file).isSymbolicLink())throw new Error('Refusing to replace linked preview files');
      } catch(error) {
        if(error?.code!=='ENOENT')throw error;
      }
    }
    return {target,temporary,relative};
  });
  const missing=targets.filter(entry=>!fs.existsSync(entry.temporary));
  if(missing.length) {
    // A direct (non-staged) install can leave the manifest from an older
    // --stage run behind.  When none of the staged files remain there is
    // nothing safe to apply, so consume that stale marker and let startup
    // continue with the already-installed preview assets.
    if(missing.length===targets.length) {
      fs.unlinkSync(pending);
      return false;
    }
    throw new Error('Incomplete prepared preview update; missing temporary files: '+
      missing.map(entry=>entry.relative).join(', '));
  }
  for(const entry of targets) {
    const bytes=fs.readFileSync(entry.temporary);
    if(hash(bytes)!==manifest.files[entry.relative])throw new Error('Prepared preview file changed: '+entry.relative);
    entry.bytes=bytes;
    entry.original=fs.readFileSync(entry.target);
  }
  for(const {target,original} of targets) {
    const backup=target+'.before-local-wardrobe';
    if(!fs.existsSync(backup))fs.writeFileSync(backup,original,{flag:'wx'});
  }
  const changed=[];
  try {
    for(const entry of targets) {fs.renameSync(entry.temporary,entry.target);changed.push(entry);}
    fs.unlinkSync(pending);
  } catch(error) {
    for(const {target,temporary,original,bytes} of changed.reverse()) {
      fs.writeFileSync(temporary,bytes);fs.writeFileSync(target,original);
    }
    throw error;
  }
  return true;
}
module.exports={applyPrepared,FILES};
if(require.main===module) {
  try {console.log(JSON.stringify({applied:applyPrepared(process.argv[2]||path.resolve(__dirname,'../../work/z1br-client'))}));}
  catch(error) {console.error(error.message);process.exitCode=1;}
}
