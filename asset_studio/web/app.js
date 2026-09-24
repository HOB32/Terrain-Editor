const ROOT=(location.pathname.match(/^\/studio\d*/)||['/studio'])[0];const API='/api'+ROOT;const AS2=ROOT!=='/studio';
import{Viewer}from'./viewer.js';

const $=id=>document.getElementById(id);let viewer,models=[],token='',selected='',lod=0,shown=60,objText='',busy=false,requestNumber=0;

function notify(message,error=false){$('notice').textContent=message;$('notice').classList.toggle('error',error);$('notice').hidden=false;clearTimeout(notify.timer);notify.timer=setTimeout(()=>$('notice').hidden=true,error?12000:6500);}

function nice(name){return name.replace(/\.adr$/i,'').replaceAll('_',' ');}

async function api(url,body){const response=await fetch(url,body?{method:'POST',headers:{'Content-Type':'application/json','X-Studio-Token':token},body:JSON.stringify(body)}:{});const data=await response.json();if(!response.ok)throw Error(data.error||'The operation failed');return data;}

function matchingModels(){const q=$('search').value.trim().toLowerCase(),category=$('category').value;return models.filter(m=>m.available&&(category==='All models'||category===m.category||(m.tags||[]).includes(category))&&`${m.displayName||''} ${m.name} ${m.id} ${m.description} ${m.discoveryNote||''} ${(m.tags||[]).join(' ')}`.toLowerCase().includes(q));}

function renderList(){const filtered=matchingModels();$('results').textContent=`${filtered.length.toLocaleString()} models`;$('model-list').replaceChildren();for(const model of filtered.slice(0,shown)){const row=document.createElement('button');row.className='model-row'+(model.id===selected?' selected':'');row.title=model.name;const icon=document.createElement('span');icon.className='model-icon';icon.textContent='◇';const copy=document.createElement('span');copy.className='model-copy';const strong=document.createElement('strong');strong.textContent=model.displayName||nice(model.name);const small=document.createElement('small');small.textContent=model.kind==='skin'?`Cosmetic \u00b7 shader ${model.shaderGroup}`:model.kind==='recovered'?'Recovered actor':model.category;copy.append(strong,small);const id=document.createElement('span');id.className='model-id';id.textContent=model.kind==='skin'?model.itemId:model.kind==='recovered'?'NEW':model.id;row.append(icon,copy,id);row.onclick=()=>selectModel(model.id);$('model-list').append(row);}$('more').hidden=shown>=filtered.length;if(!filtered.length){const message=document.createElement('p');message.className='hint';message.textContent='No models match this search.';$('model-list').append(message);}}

function details(data){$('discovery-note').textContent=data.discoveryNote||'';$('discovery-note').hidden=!data.discoveryNote;$('model-name').textContent=data.displayName||nice(data.name);$('skin-reference').hidden=!data.icon;if(data.icon)$('skin-icon').src=data.icon;$('geometry-name').textContent=data.geometry+(data.sourcePack?' · '+data.sourcePack:'');for(const key of ['vertices','triangles','meshes','bones'])$(key).textContent=data.summary[key].toLocaleString();$('notes').replaceChildren();for(const warning of data.warnings||[]){const li=document.createElement('li');li.textContent=warning;$('notes').append(li);}$('dependencies').replaceChildren();for(const dep of data.dependencies||[]){const li=document.createElement('li');li.textContent=dep.name+(dep.available?(dep.pack?' · '+dep.pack:''):' · missing');if(!dep.available)li.className='missing';$('dependencies').append(li);}$('dependency-count').textContent=data.dependencies?.length||'';}

async function selectModel(id,newLod=0){if(busy)return;const request=++requestNumber;selected=id;lod=newLod;renderList();for(const key of ['export','skin-source','skin-edit','workbench'])$(key).disabled=true;$('download').hidden=true;$('stage-message').textContent='Reading geometry and textures…';viewer.clear();try{const data=await api(`${API}/model?id=${encodeURIComponent(id)}&lod=${newLod}`);if(request!==requestNumber)return;details(data);$('lod').replaceChildren();data.lods.forEach((entry,i)=>{const option=new Option(entry.label,String(i));option.selected=i===newLod;$('lod').add(option);});$('lod').hidden=data.lods.length<2;await viewer.load(data.meshes);$('stage-message').textContent='';for(const key of ['export','skin-source','skin-edit','workbench'])$(key).disabled=false;if(data.vehicle){$('skin-edit').disabled=true;$('skin-edit').title='A vehicle skin is a shader group the server gives a vehicle. It has no base item, so it cannot be opened in Skin Maker.';}else $('skin-edit').title='';if(AS2){$('skin-edit').title='Starts a Skin Maker draft using this model; its files are added to the overlay pack on build.';}$('view-note').textContent=data.kind==='skin'?'Cosmetic preview \u00b7 approximate tint and decal':data.summary.skinned?'Stored character pose · geometry export only':'Static model · original game geometry';}catch(error){if(request!==requestNumber)return;$('stage-message').textContent=error.message;notify(error.message,true);}}

function showDownload(result){$('download').hidden=false;$('download-link').href=result.download;$('download-link').download='z1br-project.zip';$('project-path').textContent='Saved to '+result.folder;}

async function operation(button,label,action){if(busy)return;busy=true;const previous=button.textContent;button.disabled=true;button.textContent=label;try{await action();}catch(error){notify(error.message,true);}finally{busy=false;button.textContent=previous;button.disabled=false;}}

$('skin-source').onclick=()=>operation($('skin-source'),'Extracting source files…',async()=>{const r=await api(API+'/source',{id:selected,lod});showDownload(r);notify(`Source ready: ${r.manifest.files.length} files; ${r.manifest.missingDependencies.length} unresolved references.`);});
$('skin-edit').onclick=()=>{if(parent===window){location.href='/?tool=skin&source='+encodeURIComponent(selected);return;}parent.postMessage({type:'studio-skin',id:selected},location.origin);};
$('workbench').onclick=()=>operation($('workbench'),'Locating source…',async()=>{const r=await api(API+'/workbench?id='+encodeURIComponent(selected));if(parent===window){location.href=r.url;return;}parent.postMessage({type:'studio-workbench',url:r.url},location.origin);});
$('export').onclick=()=>operation($('export'),'Exporting local files…',async()=>{const result=await api(API+'/export',{id:selected,lod});showDownload(result);notify('Export ready. Open model.glb in Blender to start editing.');});

$('obj-file').onchange=async()=>{const file=$('obj-file').files[0];if(!file)return;if(file.size>8*1024*1024){notify('Choose an OBJ smaller than 8 MiB.',true);return;}objText=await file.text();$('file-label').textContent=file.name;$('build').disabled=false;};

$('sample').onclick=async()=>{objText=await(await fetch('./example.obj')).text();$('file-label').textContent='Example_Crate.obj';$('build').disabled=false;notify('Example prop loaded. Click Build & preview prop.');};

$('build').onclick=()=>operation($('build'),'Building model files…',async()=>{const result=await api(API+'/build',{name:$('prop-name').value,obj:objText});++requestNumber;details(result.preview);await viewer.load(result.preview.meshes);$('stage-message').textContent='';$('lod').hidden=true;$('export').disabled=true;$('view-note').textContent='New static prop · experimental DME build';showDownload(result);notify('New prop built and reparsed successfully. Its game loading path still needs validation.');});

$('search').oninput=()=>{shown=60;renderList();};$('category').onchange=()=>{shown=60;renderList();};$('more').onclick=()=>{shown+=60;renderList();};$('lod').onchange=()=>selectModel(selected,Number($('lod').value));$('reset').onclick=()=>viewer.reset();$('wireframe').onclick=()=>{viewer.wireframe=!viewer.wireframe;$('wireframe').setAttribute('aria-pressed',String(viewer.wireframe));viewer.draw();};$('texture-toggle').onclick=()=>{viewer.textures=!viewer.textures;$('texture-toggle').setAttribute('aria-pressed',String(viewer.textures));viewer.draw();};

try{viewer=new Viewer($('preview'));const catalog=await api(API+'/catalog');models=catalog.models;token=catalog.token;$('count').textContent=models.length.toLocaleString();$('index-status').textContent=`${catalog.assets.toLocaleString()} assets · ${catalog.archives} ${catalog.format||'pack2'} archives`;if(catalog.root){$('index-status').title=catalog.root;}document.title=(catalog.label||'Asset Studio')+' · '+(catalog.format||'pack2');const al=$('audit-link');if(al)al.href=API+'/audit';const badge=$('source-badge');if(badge){badge.textContent=(catalog.label||'')+' · .'+(catalog.format||'pack2');badge.title=catalog.root||'';}$('catalogue-summary').textContent=`+${catalog.audit.recoveredActors.toLocaleString()} recovered actors \u00b7 ${catalog.audit.cosmeticVariants.toLocaleString()} skin variants`;renderList();const query=new URLSearchParams(location.search);if(query.has('search')){$('search').value=query.get('search');renderList();}if(query.has('category')&&Array.from($('category').options).some(o=>o.value===query.get('category'))){$('category').value=query.get('category');renderList();}const requested=models.find(m=>m.available&&m.id===query.get('id'));const filtered=query.has('search')||query.has('category');const initial=requested||(filtered?matchingModels()[0]:models.find(m=>m.available&&m.name==='SurvivorFemale_Skin_01.adr')||models.find(m=>m.available));if(initial)await selectModel(initial.id);else $('stage-message').textContent='No available models match this collection and search.';}catch(error){$('stage-message').textContent=error.message;notify(error.message,true);}



// ---------------------------------------------------------------- quick DDS search
// Every build here names its own entries, so a texture can be found without
// opening an archive. It sits beside the model list, so it works the same in
// AS1, AS2 and AS3.
(function(){
  const library=document.querySelector('.library'); if(!library) return;
  const panel=document.createElement('div'); panel.className='tex-search';
  panel.innerHTML='<label class="filter-label" for="texq">FIND A TEXTURE</label>'
    +'<label class="search"><span>\u2315</span><input id="texq" type="search" placeholder="Name contains\u2026 e.g. riotshotgun_c"></label>'
    +'<div id="texcount" class="filter-label"></div><div id="texlist"></div>';
  library.append(panel);
  let timer=null;
  $('texq').oninput=()=>{ clearTimeout(timer); timer=setTimeout(search,200); };
  async function search(){
    const q=$('texq').value.trim();
    if(q.length<2){ $('texlist').replaceChildren(); $('texcount').textContent=q?'keep typing\u2026':''; return; }
    $('texcount').textContent='searching\u2026';
    try{
      const found=await api(API+'/textures?q='+encodeURIComponent(q));
      $('texcount').textContent=found.total
        ? found.total.toLocaleString()+' match'+(found.total===1?'':'es')
          +(found.total>found.textures.length?' \u00b7 showing '+found.textures.length:'')
        : 'no .dds matches that name';
      $('texlist').replaceChildren(...found.textures.map(row=>{
        const item=document.createElement('button');
        item.className='tex-row'; item.type='button';
        item.title=row.name+(row.pack?'\n'+row.pack:'');
        const thumb=document.createElement('img');
        thumb.loading='lazy'; thumb.alt='';
        thumb.src=API+'/texture?name='+encodeURIComponent(row.name);
        thumb.onerror=()=>{ const mark=document.createElement('i'); mark.textContent='\u2715';
          mark.title='no preview decoder for this DDS'; thumb.replaceWith(mark); };
        const label=document.createElement('span'); label.textContent=row.name;
        const size=document.createElement('small');
        size.textContent=(row.bytes>=1048576?(row.bytes/1048576).toFixed(1)+' MB':Math.round(row.bytes/1024)+' KB');
        item.append(thumb,label,size);
        item.onclick=()=>reveal(row);
        return item; }));
    }catch(error){ $('texcount').textContent=error.message; }
  }
  function reveal(row){
    const url=API+'/texture?name='+encodeURIComponent(row.name);
    let box=$('texview');
    if(!box){ box=document.createElement('div'); box.id='texview'; document.body.append(box); }
    box.replaceChildren();
    const bar=document.createElement('div'); bar.className='bar';
    const name=document.createElement('b'); name.textContent=row.name; bar.append(name);
    if(row.pack){ const from=document.createElement('small'); from.textContent=row.pack; bar.append(from); }
    const save=document.createElement('a'); save.href=url;
    save.download=row.name.replace(/\.dds$/i,'.png'); save.textContent='Save PNG';
    const close=document.createElement('button'); close.type='button'; close.textContent='\u2715';
    close.onclick=()=>box.remove();
    bar.append(save,close);
    const image=document.createElement('img'); image.src=url; image.alt=row.name;
    box.append(bar,image);
  }
})();
