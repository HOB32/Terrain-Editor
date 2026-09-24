const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),crypto=require('node:crypto');
const {applyPrepared,FILES}=require('./apply-preview-update.cjs');
function fixture(callback) {
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'z1br-update-'));
  try {
    fs.writeFileSync(path.join(root,'.z1br-local-copy'),'test');
    const files={};
    for(const name of FILES) {
      const target=path.join(root,name);fs.mkdirSync(path.dirname(target),{recursive:true});
      fs.writeFileSync(target,'original '+name);fs.writeFileSync(target+'.tmp','new '+name);
      files[name]=crypto.createHash('sha256').update('new '+name).digest('hex');
    }
    fs.writeFileSync(path.join(root,'PreviewAssets/pending-update.json'),JSON.stringify({version:1,files}));
    callback(root);
  } finally {
    assert.equal(path.dirname(path.resolve(root)),path.resolve(os.tmpdir()));
    assert.ok(path.basename(root).startsWith('z1br-update-'));
    fs.rmSync(root,{recursive:true,force:true});
  }
}
test('prepared update verifies all files before mutation',()=>fixture(root=>{
  fs.writeFileSync(path.join(root,FILES.at(-1))+'.tmp','changed');
  assert.throws(()=>applyPrepared(root,{checkRunning:false}),/changed/);
  for(const name of FILES)assert.equal(fs.readFileSync(path.join(root,name),'utf8'),'original '+name);
}));
test('prepared update installs together, preserves backups and is consumed once',()=>fixture(root=>{
  assert.equal(applyPrepared(root,{checkRunning:false}),true);
  for(const name of FILES) {
    assert.equal(fs.readFileSync(path.join(root,name),'utf8'),'new '+name);
    assert.equal(fs.readFileSync(path.join(root,name)+'.before-local-wardrobe','utf8'),'original '+name);
  }
  assert.equal(applyPrepared(root,{checkRunning:false}),false);
}));
test('stale marker with no staged files is consumed without aborting startup',()=>fixture(root=>{
  for(const name of FILES)fs.unlinkSync(path.join(root,name)+'.tmp');
  assert.equal(applyPrepared(root,{checkRunning:false}),false);
  assert.equal(fs.existsSync(path.join(root,'PreviewAssets/pending-update.json')),false);
  for(const name of FILES)assert.equal(fs.readFileSync(path.join(root,name),'utf8'),'original '+name);
}));
test('partially staged update fails clearly without mutation',()=>fixture(root=>{
  fs.unlinkSync(path.join(root,FILES[0])+'.tmp');
  assert.throws(()=>applyPrepared(root,{checkRunning:false}),/Incomplete prepared preview update/);
  assert.equal(fs.existsSync(path.join(root,'PreviewAssets/pending-update.json')),true);
  for(const name of FILES)assert.equal(fs.readFileSync(path.join(root,name),'utf8'),'original '+name);
}));
