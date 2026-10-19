import {createModel, text, applyCatalog, applyFilters, visibleSkins, selectedSkin, currentDraft, draftFor, readiness,
  testPayload, primaryTestAction, serializableModel, safeIconUrl, modelSelfTests, skinReadiness, RARITIES, LIGHTING, WEATHER,
  createExportModel, applyExportCatalog, exportDraftFor, visibleExportEntries, toggleExportSelection, selectAllExportReady,
  exportReadiness, exportPayload, safeExportIconUrl, itemGroups, libraryItems, gameItemChoice,
  testSelection, toggleTestSelection, selectAllTestReady, selectionReadiness, testSelectionPayload, packageImportPayload, importedEditPayload} from './model.mjs';
import {ModelPreview,previewVisibility} from './preview.mjs';

const $ = id => document.getElementById(id);
const STORAGE_KEY = 'rotk-skin-testing/workspace-v250';
let saved = {};
try { saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || '{}') || {}; } catch {}
let model = createModel(saved);
const nativeHost = Boolean(window.chrome?.webview?.postMessage);
const pendingNative = new Map();
let bridgeCounter = 0, refreshInFlight = false, stateInFlight = false, lastRevision = '', lastCatalogPoll = 0, ready = false;
let toastTimer, pollTimer, errorTimer, settingsInitialized = false;
let failedPreviewUrl = '';
let hubPathDraft = null;
let workspaceLoaded = false, workspaceTimer, workspaceSaving = false, workspaceQueued = false, lastWorkspace = '';
let exportPicker=createExportModel(), exportIdentity='', exportRefreshInFlight=false;
let connectionsInitialized=false, connectionsAutoExpanded=false;
let initialCatalogLoad=null;
let previewMode='model', modelPreviewLoad=null;
const importedIconPaths=new Map();
const modelViewer=new ModelPreview($('model-preview'),()=>renderModelState());
const requestedSkin = new URLSearchParams(location.search).get('hubSkin') || '';
if (requestedSkin) model.source = 'hub';

function persist() {
  const active=selectedSkin(model);
  if(active) {
    const key=model.identity+'\n'+active.key, draft=model.drafts.get(key);
    if(draft){model.drafts.delete(key);model.drafts.set(key,draft);}
  }
  try { localStorage.setItem(STORAGE_KEY, JSON.stringify(serializableModel(model))); } catch {}
  if(model.connected && model.token && workspaceLoaded) {
    clearTimeout(workspaceTimer); workspaceTimer=setTimeout(()=>void saveWorkspace(),500);
  }
}

function workspacePayload() {
  const value=serializableModel(model);
  // Draft histories can be large; keep the recent edits inside the API's 64KB cap.
  while(new TextEncoder().encode(JSON.stringify(value)).length>60000 && value.drafts.length) value.drafts.shift();
  return JSON.stringify(value);
}

async function saveWorkspace(keepalive = false) {
  if(!model.connected || !model.token || !workspaceLoaded) return;
  const body=workspacePayload();if(body===lastWorkspace)return;
  if(workspaceSaving && !keepalive){workspaceQueued=true;return;}
  workspaceSaving=true;
  try {
    const response=await fetch('/api/workspace',{method:'POST',headers:{'Content-Type':'application/json','X-SkinLab-Token':model.token},body,keepalive});
    if(!response.ok) throw new Error('Workspace preferences could not be saved.');
    lastWorkspace=body;
  } catch(error) {if(!keepalive) toast(error.message,true);}
  finally {
    workspaceSaving=false;
    if(workspaceQueued && !keepalive){workspaceQueued=false;void saveWorkspace();}
  }
}

function svg(name, extraClass = '') {
  const node = document.createElementNS('http://www.w3.org/2000/svg','svg');
  node.setAttribute('class','icon '+extraClass); node.setAttribute('aria-hidden','true');
  const use = document.createElementNS('http://www.w3.org/2000/svg','use');
  use.setAttribute('href','#i-'+name); node.append(use); return node;
}

function toast(message, isError = false) {
  clearTimeout(toastTimer); const notice = document.createElement('div');
  notice.className = 'alert'+(isError ? ' error' : ''); notice.textContent = message;
  $('toast-region').replaceChildren(notice);
  toastTimer = setTimeout(()=>$('toast-region').replaceChildren(), isError ? 9500 : 5000);
}

function showError(error) {
  const message = error?.message || String(error);
  model.error = message; model.feedback = ''; toast(message,true); renderDock();
  clearTimeout(errorTimer); errorTimer = setTimeout(()=>{model.error=''; renderDock();},15000);
}

async function api(path, options = {}) {
  const response = await fetch(path,{cache:'no-store',...options});
  let data;
  try {data = await response.json();} catch {throw new Error('The local launcher returned an unreadable response. Refresh the workspace.');}
  if (!response.ok) throw new Error(data.error || 'The local launcher could not finish that action.');
  return data;
}

function nativeRequest(action, current = '', extra = {}) {
  if (!nativeHost) return Promise.reject(new Error('Use the desktop launcher to open a native file picker, or paste a local path.'));
  const id = 'ui-'+Date.now()+'-'+(++bridgeCounter);
  return new Promise((resolve,reject)=>{
    const timer = setTimeout(()=>{pendingNative.delete(id);reject(new Error('The native dialog did not respond. Try again.'));},20*60*1000);
    pendingNative.set(id,{resolve,reject,timer});
    try {window.chrome.webview.postMessage({id,action,current,...extra});}
    catch(error) {clearTimeout(timer);pendingNative.delete(id);reject(error);}
  });
}

if (nativeHost) window.chrome.webview.addEventListener('message', event=>{
  const data = event.data;
  if (data?.type === 'native-status') {toast(text(data.message),true);return;}
  if (data?.type !== 'native-result' || !pendingNative.has(data.id)) return;
  const pending = pendingNative.get(data.id); clearTimeout(pending.timer); pendingNative.delete(data.id);
  if (data.error) pending.reject(new Error(typeof data.error === 'string' ? data.error : data.error.message || 'The native action failed.'));
  else pending.resolve(data.result || {});
});

function option(value, label) {
  const node = document.createElement('option'); node.value = value; node.textContent = label; return node;
}

function appendItemGroups(select,rows) {
  for(const {category,items} of itemGroups(rows)){
    const group=document.createElement('optgroup');group.label=category;
    for(const row of items)group.append(option(row.key,row.label+(row.unavailable ? ' — unavailable' : '')));
    select.append(group);
  }
}

function renderSelectedBase(draft,row) {
  const select=$('base-select'), choice=gameItemChoice(model,draft?.base);
  select.querySelectorAll('optgroup[data-unavailable]').forEach(group=>group.remove());
  if(choice.missing){
    const group=document.createElement('optgroup');group.label='Unavailable saved item';group.dataset.unavailable='true';
    const missing=option(choice.key,choice.label+' — unavailable');missing.disabled=true;group.append(missing);select.append(group);
  }
  select.value=draft?.base || '';
  const note=$('base-choice-note');note.hidden=!choice.missing;
  note.textContent=choice.missing ? row && (row.source==='savedProject' || row.projectSkinId) ?
    'This saved skin needs an item unavailable in the launcher. Update and refresh, or select a supported skin.' :
    'Your saved item is unavailable. Choose a supported item; your files and skin details are preserved.' : '';
}

function renderBaseOptions() {
  const base = $('base-select'), filter = $('item-filter');
  base.replaceChildren(option('','Choose an item'));
  appendItemGroups(base,model.catalog.bases);
  filter.replaceChildren(option('all','All items'));
  appendItemGroups(filter,libraryItems(model));
  if (![...filter.options].some(row=>row.value===model.filters.item))filter.append(option(model.filters.item,(model.baseLabels.get(model.filters.item) || model.filters.item)+' — unavailable'));
  filter.value = model.filters.item;
}

function renderConnections() {
  const hub = model.catalog.hub, gameConfigured = Boolean(model.settings.sourceClient || model.state.prepared || model.state.sourceAvailable);
  if (document.activeElement !== $('game-path')) $('game-path').value = model.settings.sourceClient;
  if (document.activeElement !== $('hub-path')) $('hub-path').value = hubPathDraft ?? text(hub.sourceFolder || hub.folder);
  $('connect-hub').hidden = nativeHost && hubPathDraft === null;
  $('game-path').title = model.settings.sourceClient;
  $('hub-path').title = text(hub.project || hub.folder || hub.sourceFolder);
  $('game-status').textContent = !model.connected ? 'Checking' : gameConfigured ? model.state.prepared ? 'Test client ready' : 'Found' : 'Choose game';
  $('game-status').classList.toggle('warning',model.connected && !gameConfigured);
  $('hub-status').textContent = hubPathDraft !== null ? 'Click Connect' : !model.connected ? 'Checking' : hub.connected ? hub.origin === 'automatic' ? 'Auto-detected' : 'Connected' : 'Not connected';
  $('hub-status').classList.toggle('warning',model.connected && !hub.connected);
  const importedAvailable=model.catalog.skins.some(row=>row.importKey);
  $('hub-live-label').textContent = hub.connected ? hub.project ? 'Following your saved Hub project' : 'Connected to the exported skin library' : importedAvailable ? 'Imported skins available · Connect a Hub to add saved projects' : 'Choose a Hub folder or import a skin ZIP';
  $('hub-live-dot').style.background = hub.connected ? '' : '#8b96a3';
  const complete=model.connected && gameConfigured;
  document.body.classList.toggle('workspace-ready',complete);
  const details=$('workspace-connections');
  $('workspace-connection-status').textContent=complete ? 'Local client ready · Skin Hub optional' : !model.connected ? 'Connecting to your workspace' : 'Choose your game installation';
  $('workspace-status-dot').classList.toggle('warning',!complete);
  if(!complete){details.open=true;connectionsAutoExpanded=true;}
  else if(!connectionsInitialized || connectionsAutoExpanded){details.open=false;connectionsAutoExpanded=false;}
  if(model.connected)connectionsInitialized=true;
}

function previewImage(row, className) {
  const source = safeIconUrl(row,location.origin);
  if (!source) return null;
  const image = document.createElement('img');
  image.src = source; image.alt = row.name+' inventory icon'; image.decoding = 'async';
  if (className) image.className = className;
  return image;
}

function placeholder(label) {
  const node = document.createElement('div'); node.className='card-placeholder';
  const copy = document.createElement('span'); copy.textContent=label;
  node.append(svg('grid'),copy); return node;
}

function renderGallery() {
  const rows = visibleSkins(model), total = model.catalog.skins.length;
  const scrollTop=$('skin-gallery').scrollTop;
  $('library-count').textContent = total ? `${rows.length} ${rows.length===1 ? 'match' : 'matches'} · ${total} ${total===1 ? 'skin' : 'skins'} total` : 'Your saved designs, ready for a test.';
  $('clear-search').hidden=!model.filters.query;$('search-key').hidden=Boolean(model.filters.query);
  const fragment = document.createDocumentFragment();
  for(const row of rows) {
    const skinStatus=skinReadiness(row);
    const card = document.createElement('div');card.className='skin-card';card.dataset.key=row.key;
    card.classList.toggle('selected',row.key===model.selectedKey);card.classList.toggle('test-chosen',model.testKeys.has(row.key));
    const inspect=document.createElement('button');inspect.type='button';inspect.className='skin-inspect';inspect.setAttribute('aria-pressed',String(row.key===model.selectedKey));
    inspect.setAttribute('aria-label',`Preview ${row.name}, ${row.itemLabel || row.category || 'skin'}, ${skinStatus.label}`);
    const preview = document.createElement('div'); preview.className='card-preview';
    const image = previewImage(row);
    if(image) {image.addEventListener('error',()=>preview.replaceChildren(placeholder('Preview unavailable')),{once:true});preview.append(image);}
    else preview.append(placeholder('Preview not saved'));
    const copy=document.createElement('div');copy.className='card-copy';
    const item=document.createElement('div');item.className='card-item';item.textContent=row.itemLabel || row.category || 'Skin';
    const name=document.createElement('div');name.className='card-name';name.textContent=row.name;name.title=row.name;
    const meta=document.createElement('div');meta.className='card-metadata'+(row.ready ? '' : ' draft');
    const status=document.createElement('span');status.textContent=row.key===model.selectedKey ? 'Previewing' : row.source==='imported' ? 'Imported · '+skinStatus.label : skinStatus.label;status.title=skinStatus.reason || skinStatus.label;meta.append(status);
    if(row.animationCount) {const badge=document.createElement('span');badge.className='card-animation';badge.append(svg('spark'),document.createTextNode(String(row.animationCount)));meta.append(badge);}
    copy.append(item,name,meta);inspect.append(preview,copy);card.append(inspect);
    inspect.addEventListener('click',()=>{model.selectedKey=row.key;model.error='';model.feedback='';renderGallery();renderDetail();renderDock();persist();});
    const checkLabel=document.createElement('label');checkLabel.className='skin-check';checkLabel.title=row.ready ? 'Include '+row.name+' in the next test' : skinStatus.reason;
    const check=document.createElement('input');check.type='checkbox';check.checked=model.testKeys.has(row.key);check.disabled=!row.ready;
    check.setAttribute('aria-label','Include '+row.name+' in the next test');
    check.addEventListener('change',()=>{if(!toggleTestSelection(model,row.key,check.checked))toast('Select up to 250 ready skins for one test.',true);model.error='';model.feedback='';renderGallery();renderDock();persist();});
    checkLabel.append(check);card.append(checkLabel);
    fragment.append(card);
  }
  $('skin-gallery').replaceChildren(fragment); $('skin-gallery').hidden=rows.length===0;
  $('skin-gallery').scrollTop=scrollTop;
  const chosen=testSelection(model), shown=new Set(rows.map(row=>row.key)), outside=chosen.filter(row=>!shown.has(row.key)).length;
  $('test-selection-count').textContent=chosen.length ? `${chosen.length} checked for testing${outside ? ' · '+outside+' outside this view' : ''}` : 'Check skins to test together';
  $('test-clear').disabled=!chosen.length;
  $('test-select-ready').disabled=!rows.some(row=>row.ready && !model.testKeys.has(row.key));
  $('library-empty').hidden=rows.length>0;
  const filtered = Boolean(model.filters.query || model.filters.status!=='all' || model.filters.item!=='all');
  $('empty-title').textContent = filtered ? 'No skins match these filters' : model.catalog.hub.connected ? 'No saved skins yet' : 'Connect your Skin Hub';
  $('empty-copy').textContent = filtered ? 'Try another search or clear the filters to see your library.' : model.catalog.hub.connected ? 'Save a skin in Skin Maker, then refresh this library.' : 'Choose the Hub project folder above, or switch to your own files.';
  $('reset-filters').hidden=!filtered;
  document.querySelectorAll('[data-status]').forEach(node=>{
    const active=node.dataset.status===model.filters.status;node.classList.toggle('active',active);node.setAttribute('aria-pressed',String(active));
  });
}

function renderSource() {
  const hub=model.source==='hub';
  $('hub-panel').hidden=!hub; $('manual-panel').hidden=hub;
  $('hub-tab').classList.toggle('tab-active',hub);$('manual-tab').classList.toggle('tab-active',!hub);
  $('hub-tab').setAttribute('aria-selected',String(hub));$('manual-tab').setAttribute('aria-selected',String(!hub));
  $('hub-tab').tabIndex=hub ? 0 : -1;$('manual-tab').tabIndex=hub ? -1 : 0;
  if(document.activeElement!==$('package-path'))$('package-path').value=model.packagePath;
  $('package-selection').textContent=model.packagePath ? model.packagePath.split(/[\\/]/).at(-1) : 'Models, textures and animations stay together.';
  for(const [id,key] of [['texture-path','texturePath'],['model-path','modelPath'],['icon-path','iconPath'],['actor-name','actor']]) {
    if(document.activeElement!==$(id)) $(id).value=model.manual[key];
  }
}

function renderDetail() {
  const row=selectedSkin(model), draft=currentDraft(model), manual=model.source==='manual', exists=manual || Boolean(row);
  const skinStatus=row ? skinReadiness(row) : null;
  $('detail-fields').hidden=!exists;
  $('selected-title').textContent=manual ? draft.name || 'Your custom skin' : row?.name || 'Select a skin';
  $('selection-eyebrow').textContent=manual ? 'FROM YOUR FILES' : row?.source==='imported' ? 'IMPORTED SKIN PACKAGE' : row?.source==='savedProject' ? 'CURRENT SAVED PROJECT' : row ? 'FROM YOUR SKIN HUB' : 'YOUR NEXT TEST';
  $('selected-description').textContent=manual ? 'Choose the matching item. Your skin becomes an independent version in CUSTOMIZE.' : row?.detail || 'Select a skin from the library to preview and test it.';
  $('preview-item').textContent=manual ? model.catalog.bases.find(item=>item.key===draft.base)?.label || 'CUSTOM SKIN' : row?.itemLabel || 'SKIN WORKSPACE';
  $('preview-origin').textContent=manual ? 'LOCAL FILES' : row?.source==='imported' ? 'IMPORTED PACKAGE' : row?.source==='savedProject' ? 'CURRENT HUB PROJECT' : row ? 'SKIN HUB LIBRARY' : 'SAVED IN YOUR HUB';
  $('preview-status').textContent=manual ? 'YOUR FILES' : skinStatus?.badge || 'SELECT A SKIN';
  $('preview-status').title=skinStatus?.reason || '';
  $('preview-status').classList.toggle('draft',Boolean(row && !row.ready));
  const icon=safeIconUrl(row,location.origin), image=$('preview-image'), failed=Boolean(icon && icon===failedPreviewUrl);
  image.hidden=!icon || failed;$('preview-placeholder').hidden=Boolean(icon && !failed);
  $('preview-placeholder-label').textContent=failed ? 'Preview unavailable. Save the inventory icon and refresh.' : manual ? 'See your skin in game' : row ? 'Save an inventory icon in Skin Maker, then refresh the library.' : 'Select a skin from the library to preview and test it.';
  if(icon) {if(image.src!==icon) image.src=icon;image.alt=row.name+' rendered inventory icon';}
  else {image.removeAttribute('src');image.alt='';}
  const warning=skinStatus && !skinStatus.ready ? skinStatus.reason : row?.animationReason;
  $('selection-warning').hidden=!warning; $('selection-warning').querySelector('span').textContent=warning || '';
  if(draft) {
    $('skin-name').value=draft.name;renderSelectedBase(draft,row);
    $('base-select').disabled=Boolean(row && (row.source==='savedProject' || row.projectSkinId || row.importKey));
    $('skin-rarity').value=String(draft.rarity);
    $('acquisition-type').value=draft.acquisitionType || '';
    $('crate-name').value=draft.crateName || '';
    $('obtained-from').value=draft.obtainedFrom || '';
  } else {$('skin-name').value='';renderSelectedBase(null,null);$('base-select').disabled=false;}
  for(const id of ['skin-name','skin-rarity','acquisition-type','crate-name','obtained-from'])$(id).disabled=Boolean(model.busy || model.nativeBusy);
  $('imported-editor').hidden=!row?.importKey;
  if(document.activeElement!==$('import-icon-path'))$('import-icon-path').value=importedIconPaths.get(row?.key) || '';
  $('skin-metadata').hidden=!exists;
  const fromCrate=Boolean(draft?.acquisitionType==='crate');
  $('crate-name-field').hidden=!fromCrate;
  $('metadata-fields').classList.toggle('has-crate',fromCrate);
  const animationCount=Number(row?.animationCount)||0;
  $('animation-count').hidden=!animationCount;$('animation-count').querySelector('span').textContent=animationCount+' FX';
  $('animation-list').hidden=!animationCount;
  $('animation-list').replaceChildren();
  for(const name of row?.animationNames || []) {
    const chip=document.createElement('span');chip.className='effect-chip';chip.title=name;
    chip.textContent=String(name).replace(/\s*\([^)]*\)/g,'');
    $('animation-list').append(chip);
  }
  $('model-control').hidden=!row?.hasModel || Boolean(row?.importKey);
  $('use-model').checked=Boolean(draft?.useModel);$('use-model').disabled=!row?.modelReady;
  $('model-description').textContent=row?.modelReady ? row.model || 'Use the saved native model family.' : row?.modelReason || 'The installed game model will be used.';
  const textures=Array.isArray(row?.textures) ? row.textures : [];
  $('texture-choice').hidden=textures.length<=1 || Boolean(row?.importKey);
  $('texture-select').replaceChildren(...textures.map(name=>option(name,name)));
  if(draft) $('texture-select').value=draft.textureName || '';
  updateModelPreview(row);
}

function renderModelState() {
  const row=selectedSkin(model), status=modelViewer.status, isModel=previewMode==='model';
  const icon=safeIconUrl(row,location.origin), failed=Boolean(icon && icon===failedPreviewUrl);
  const visibility=previewVisibility({mode:previewMode,hasSelection:Boolean(row),modelReady:status.ready,hasIcon:Boolean(icon),iconFailed:failed});
  $('model-mode').classList.toggle('active',isModel);$('icon-mode').classList.toggle('active',!isModel);
  $('model-mode').setAttribute('aria-pressed',String(isModel));$('icon-mode').setAttribute('aria-pressed',String(!isModel));
  $('preview-type-label').textContent=isModel ? 'SAVED MODEL PREVIEW' : 'INVENTORY PREVIEW';
  $('preview-kind-label').textContent=isModel ? 'REAL MODEL · SAVED TEXTURE' : 'SAVED INVENTORY ICON';
  $('model-preview').hidden=!visibility.modelVisible;
  $('preview-controls').hidden=!visibility.modelVisible;
  $('preview-generate').hidden=!visibility.generateVisible;
  $('generate-preview').disabled=status.loading || model.busy || model.nativeBusy || model.state.job?.state==='running';
  if(isModel) {
    $('preview-image').hidden=true;
    $('preview-placeholder').hidden=Boolean(row && status.ready);
    $('preview-placeholder-label').textContent=!row ? model.source==='manual' ? 'A 3D preview is available for saved Hub skins. Test your local files in game.' : 'Select a skin from the library to preview and test it.' : status.loading ? 'Loading the actual saved model and painted textures…' : status.error ? '3D preview unavailable. '+status.error : 'Choose a saved skin to load its model.';
  } else {
    $('preview-image').hidden=!icon || failed;$('preview-placeholder').hidden=Boolean(icon && !failed);
    $('preview-placeholder-label').textContent=failed ? 'Preview unavailable. Save the inventory icon and refresh.' : row ? 'Save an inventory icon in Skin Maker, then refresh the library.' : model.source==='manual' ? 'Test your chosen local files in game.' : 'Select a skin from the library to preview and test it.';
  }
  const note=isModel && row ? status.ready ? [...status.warnings,...(row.modelLabelNote ? [row.modelLabelNote] : []),
    row.hasModel && !currentDraft(model)?.useModel ? 'This preview shows the saved custom model. Your test is set to use the installed game model.' : '',
    row.animationCount ? 'Static model preview. Inspect native animated effects in game.' : 'Drag the actual model to rotate it. Preview lighting approximates the selected scene.'].filter(Boolean).join(' ') : status.error ? 'You can still inspect the saved inventory icon or test a ready skin in game.' : '' : '';
  $('model-preview-note').hidden=!note;$('model-preview-note').textContent=note;
  modelViewer.setLighting(model.settings.timeOfDay,model.settings.weather);modelViewer.resize();
}

function updateModelPreview(row) {
  if(!row){if(modelViewer.fingerprint)modelViewer.clear();renderModelState();return;}
  const fingerprint=[model.identity,row.key,model.catalog.hub.catalogRevision || '',currentDraft(model)?.textureName || '',model.settings.sourceClient || model.state.sourceClient || ''].join('|');
  if(fingerprint!==modelViewer.fingerprint)modelPreviewLoad=modelViewer.load(row.key,fingerprint,api,model.settings.sourceClient || model.state.sourceClient || '');
  renderModelState();
}

function renderDock() {
  const job=model.state.job || {}, lifecycle=model.state.clientLifecycle || {}, cleanupPending=lifecycle.cleanup==='pending';
  const running=model.busy || model.nativeBusy || job.state==='running' || cleanupPending;
  const valid=selectionReadiness(model), gameValid=readiness(model,true);
  const primary=primaryTestAction(model), active=Boolean(model.state.running || model.state.clientRunning);
  let title=valid.title, copy=valid.copy, kind=valid.ready ? 'ready' : '';
  if(model.error && !running) {title='Needs attention';copy=model.error;kind='error';}
  else if(cleanupPending || job.state==='running' && job.action==='clientExit') {title='Restoring the test client';copy=text(lifecycle.message) || 'The test game closed. Restoring your client automatically.';kind='running';}
  else if(running) {title=job.state==='running' ? job.stage || 'Preparing your test' : model.nativeBusy ? 'Opening native dialog' : 'Starting your request';copy=job.state==='running' ? job.log?.at(-1) || 'Keep the launcher open while this completes.' : 'Please wait a moment.';kind='running';}
  else if(lifecycle.cleanup==='failed') {title='Client restoration needs attention';copy=text(lifecycle.cleanupError) || text(lifecycle.message) || 'Automatic restoration could not finish. Use Restore client to try again.';kind='error';}
  else if(job.state==='failed' && job.action!=='clientExit') {title='Needs attention';copy=job.error || job.stage;kind='error';}
  else if(active) {title='Test is running';copy='Your tested skins are available in CUSTOMIZE. Stop the test to restore the client.';kind='running';}
  else if(model.state.serverRunning) {title='Test server is still running';copy='The test game is closed. Use the recovery button to stop the server and finish restoring the client.';kind='error';}
  else if(['failed','finished','stopped'].includes(lifecycle.state)) {title=lifecycle.state==='failed' ? 'Test game crashed' : lifecycle.state==='stopped' ? 'Test stopped' : 'Test finished';copy=[text(lifecycle.message),lifecycle.restored===true ? 'Your client has been restored.' : 'Use Restore client to finish cleanup.',primary.hidden ? 'Select a skin to test again.' : valid.ready ? 'Your selection is ready to test again.' : valid.copy].filter(Boolean).join(' ');kind=lifecycle.state==='failed' ? 'error' : valid.ready ? 'ready' : '';}
  else if(primary.hidden) {title=gameValid.title;copy=gameValid.copy;kind=gameValid.ready ? 'ready' : '';}
  else if(model.feedback) {title=model.feedback;copy=/restored|stopped/i.test(model.feedback) ? 'Your client has been restored. Choose a skin to test again.' : valid.copy;}
  $('readiness-title').textContent=title;$('readiness-copy').textContent=copy;
  $('readiness-symbol').className='readiness-symbol'+(kind ? ' '+kind : '');
  $('readiness-symbol').replaceChildren(svg(kind==='ready' || kind==='running' ? 'check' : 'info'));
  $('job-progress').hidden=!running;
  $('test-skin').disabled=primary.disabled;
  $('test-skin').hidden=primary.hidden;
  $('test-skin').querySelector('span').textContent=primary.label;
  $('test-skin').classList.toggle('stop-primary',primary.action==='stop');
  $('test-skin').querySelector('use').setAttribute('href',primary.action==='stop' ? '#i-stop' : '#i-arrow');
  $('open-game').disabled=running || !gameValid.ready || active;
  $('open-game').classList.toggle('btn-primary',primary.hidden);
  $('open-game').classList.toggle('btn-ghost',!primary.hidden);
  $('stop-test').disabled=running || !primary.recovery;
  $('stop-test').hidden=!primary.recovery;
  $('stop-test').lastChild.textContent=model.state.serverRunning && lifecycle.restored===true ? 'Stop test server' : 'Restore client';
  $('export-button').disabled=running || !model.connected || !model.token;
  $('settings-export-button').disabled=$('export-button').disabled;
  $('validate-button').disabled=running || !model.state.prepared;
  $('save-settings').disabled=running || !model.connected;
  for(const id of ['choose-game','choose-hub','connect-hub','choose-texture','choose-model','choose-icon','choose-package','import-button','refresh-button','test-select-ready','test-clear']) $(id).disabled=running || (id==='test-clear' && !model.testKeys.size) || (id==='test-select-ready' && !visibleSkins(model).some(row=>row.ready && !model.testKeys.has(row.key)));
  $('package-path').disabled=running;$('import-package').disabled=running || !model.connected || !model.token || !/\.zip$/i.test(model.packagePath.trim());
  $('package-file').disabled=running;
  for(const id of ['save-imported','reset-imported','choose-import-icon','import-icon-path','import-icon-file'])$(id).disabled=running || !selectedSkin(model)?.importKey;
  $('import-package').textContent=running && model.state.job?.action==='importPackage' ? 'Importing…' : 'Import ZIP';
  $('game-path').disabled=running;$('hub-path').disabled=running;
  $('generate-preview').disabled=running || modelViewer.status.loading;
  renderLog();
  renderExportStatus();
}

function exportEntryImage(entry) {
  const source=safeExportIconUrl(entry,location.origin);if(!source)return null;
  const image=document.createElement('img');image.src=source;image.alt=entry.name+' saved inventory icon';image.decoding='async';return image;
}

function renderExportGallery() {
  const rows=visibleExportEntries(exportPicker), fragment=document.createDocumentFragment();
  const locked=exportPicker.busy || exportPicker.loading || model.busy || model.nativeBusy || model.state.job?.state==='running';
  for(const entry of rows) {
    const status=skinReadiness(entry), chosen=exportPicker.selected.has(entry.id);
    const card=document.createElement('article');card.className='export-card';card.dataset.id=entry.id;
    card.classList.toggle('chosen',chosen);card.classList.toggle('active',entry.id===exportPicker.activeId);card.classList.toggle('blocked',!entry.ready);
    const label=document.createElement('label');label.className='export-card-select';label.title=entry.ready ? 'Include this skin in the ZIP' : status.reason;
    const checkbox=document.createElement('input');checkbox.type='checkbox';checkbox.className='checkbox checkbox-primary';checkbox.checked=chosen;checkbox.disabled=locked || !entry.ready;
    checkbox.setAttribute('aria-label','Export '+entry.name);label.append(checkbox);
    checkbox.addEventListener('change',()=>{const changed=toggleExportSelection(exportPicker,entry.id,checkbox.checked);exportPicker.notice=changed ? '' : 'Choose up to 250 skins for one export.';exportPicker.error='';renderExportGallery();renderExportDetail();renderExportStatus();});
    const button=document.createElement('button');button.type='button';button.className='export-card-body';button.disabled=locked;button.setAttribute('aria-label',(entry.ready ? 'Select and edit export details for ' : 'View export readiness for ')+entry.name);
    const preview=document.createElement('div');preview.className='export-card-preview';const image=exportEntryImage(entry);
    if(image){image.addEventListener('error',()=>preview.replaceChildren(placeholder('Preview unavailable')),{once:true});preview.append(image);}else preview.append(placeholder('No saved icon'));
    const copy=document.createElement('div');copy.className='export-card-copy';
    const origin=document.createElement('div');origin.className='export-card-source';origin.textContent=entry.id.startsWith('hub:') ? 'SKIN HUB' : 'IMPORTED';
    if(entry.animationCount){const fx=document.createElement('span');fx.textContent=Number(entry.animationCount)+' FX';origin.append(fx);}
    const name=document.createElement('div');name.className='export-card-name';name.textContent=exportDraftFor(exportPicker,entry).name || entry.name;name.title=entry.name;
    const item=document.createElement('div');item.className='export-card-item';item.textContent=entry.itemLabel || 'Skin';
    const readyLabel=document.createElement('div');readyLabel.className='export-card-status';readyLabel.textContent=entry.ready ? 'Ready to export' : status.label;readyLabel.title=status.reason;
    copy.append(origin,name,item,readyLabel);button.append(preview,copy);
    button.addEventListener('click',()=>{exportPicker.activeId=entry.id;if(entry.ready){const changed=toggleExportSelection(exportPicker,entry.id,true);exportPicker.notice=changed ? '' : 'Choose up to 250 skins for one export.';}renderExportGallery();renderExportDetail();renderExportStatus();});
    card.append(label,button);fragment.append(card);
  }
  $('export-gallery').replaceChildren(fragment);$('export-gallery').hidden=!rows.length;
  $('export-empty').hidden=Boolean(rows.length) || exportPicker.loading;
  $('export-library-count').textContent=exportPicker.loading ? 'Loading skins…' : `${rows.length} of ${exportPicker.entries.length} skins`;
  $('export-empty-title').textContent=exportPicker.error && !exportPicker.loaded ? 'Could not load saved skins' : exportPicker.entries.length ? 'No skins match your search' : 'No saved skins available';
  $('export-empty-copy').textContent=exportPicker.entries.length ? 'Try another search or choose All sources.' : 'Save a skin in your Hub or import one with the launcher, then refresh.';
}

function renderExportDetail() {
  const entry=exportPicker.entries.find(row=>row.id===exportPicker.activeId), exists=Boolean(entry);
  $('export-detail').hidden=!exists;$('export-detail-empty').hidden=exists;if(!entry)return;
  const draft=exportDraftFor(exportPicker,entry), status=skinReadiness(entry), image=exportEntryImage(entry), preview=$('export-preview');
  if(image){image.addEventListener('error',()=>preview.replaceChildren(placeholder('Preview unavailable')),{once:true});preview.replaceChildren(image);}else preview.replaceChildren(placeholder('No saved inventory icon'));
  $('export-detail-source').textContent=entry.id.startsWith('hub:') ? 'CURRENT SAVED HUB SKIN' : 'IMPORTED SKIN';
  $('export-detail-title').textContent=entry.name;$('export-detail-item').textContent=entry.itemLabel || 'Skin';
  $('export-skin-warning').hidden=Boolean(entry.ready);$('export-skin-warning').textContent=status.reason;
  const effects=Array.isArray(entry.animationNames) ? entry.animationNames : [];
  $('export-detail-effects').hidden=!entry.animationCount;
  $('export-detail-effects').textContent=entry.animationCount ? `${entry.animationCount} saved ${entry.animationCount===1 ? 'effect' : 'effects'}${effects.length ? ' · '+effects.join(' · ') : ''}` : '';
  for(const [id,key] of [['export-name','name'],['export-rarity','rarity'],['export-acquisition','acquisitionType'],['export-crate','crateName'],['export-obtained','obtainedFrom']]) $(id).value=draft[key] || '';
  $('export-crate-field').hidden=draft.acquisitionType!=='crate';
}

function renderExportStatus() {
  if(!$('export-dialog'))return;
  const picker=exportPicker, locked=picker.loading || picker.busy || model.busy || model.nativeBusy || model.state.job?.state==='running';
  const valid=exportReadiness(picker,model.settings.sourceClient), count=picker.selected.size;
  const visible=new Set(visibleExportEntries(picker).map(entry=>entry.id)), hidden=[...picker.selected].filter(id=>!visible.has(id)).length;
  $('export-selection-count').textContent=`${count} ${count===1 ? 'skin' : 'skins'} selected${hidden ? ' · '+hidden+' outside this view' : ''}`;
  $('export-selection-hint').textContent=picker.notice || valid.copy;
  $('export-submit').disabled=locked || !valid.ready || !model.connected || !model.token || Boolean(picker.error);
  $('export-submit').querySelector('span').textContent=picker.busy ? 'Exporting…' : count ? `Export ${count} ${count===1 ? 'skin' : 'skins'}` : 'Export ZIP';
  for(const id of ['export-search','export-source','export-refresh','export-select-ready','export-clear','export-target']) $(id).disabled=locked;
  $('export-target-hint').textContent=$('export-target').value==='assets' ? "Only the selected skin textures, icon and required animation files. No server data, asset packs or stock runtime." : "Portable package for importing into another Skin Tester installation.";
  for(const id of ['export-name','export-rarity','export-acquisition','export-crate','export-obtained']) $(id).disabled=locked || !picker.activeId;
  $('export-select-ready').disabled=locked || !picker.entries.some(entry=>entry.ready);
  $('export-clear').disabled=locked || !count;
  for(const id of ['close-export','export-cancel']) $(id).disabled=picker.busy;
  $('export-cancel').textContent=picker.result ? 'Done' : 'Cancel';
  for(const node of $('export-gallery').querySelectorAll('input,button')) node.disabled=locked || (node.type==='checkbox' && !picker.entries.find(entry=>entry.id===node.closest('.export-card').dataset.id)?.ready);
  $('export-error').hidden=!picker.error;$('export-error').textContent=picker.error;
  const job=model.state.job || {};$('export-job').hidden=!picker.busy;
  $('export-job-stage').textContent=job.state==='running' ? job.stage || 'Building the selected skin bundle' : 'Starting export';
  $('export-job-log').textContent=job.log?.at(-1) || 'Validating the selected files and their native asset dependencies.';
  $('export-result').hidden=!picker.result;
  if(picker.result){const exported=picker.result.skinCount ?? picker.result.count ?? count;$('export-result-title').textContent=`${exported} ${exported===1 ? 'skin' : 'skins'} exported`; $('export-result-path').textContent=picker.result.path || picker.result.file || 'Your ZIP is ready.';}
  $('export-reveal').disabled=!picker.result?.path && !picker.result?.file;
}

async function refreshExportCatalog() {
  if(exportRefreshInFlight || exportPicker.busy)return;
  if(exportIdentity && exportIdentity!==model.identity){exportPicker=createExportModel();$('export-search').value='';$('export-source').value='all';}
  exportRefreshInFlight=true;exportPicker.loading=true;exportPicker.error='';renderExportGallery();renderExportStatus();
  try {
    const catalog=await api('/api/export/catalog'), removed=applyExportCatalog(exportPicker,catalog);
    exportPicker.notice=removed ? `${removed} selected ${removed===1 ? 'skin is' : 'skins are'} no longer ready and ${removed===1 ? 'was' : 'were'} removed.` : '';
    exportIdentity=model.identity;
  } catch(error) {exportPicker.error=error.message;}
  finally {exportRefreshInFlight=false;exportPicker.loading=false;renderExportGallery();renderExportDetail();renderExportStatus();}
}

async function openExport() {
  if(!model.connected || !model.token)throw new Error('Wait for the local launcher to connect.');
  if($('settings-dialog').open)$('settings-dialog').close();
  if(exportIdentity && exportIdentity!==model.identity)exportPicker=createExportModel();
  $('export-search').value=exportPicker.query;$('export-source').value=exportPicker.source;
  if(!$('export-dialog').open)$('export-dialog').showModal();
  await refreshExportCatalog();
  return getExportSnapshot();
}

async function revealExport() {
  const result=exportPicker.result;if(!result)return;
  if(result.path && nativeHost)await nativeRequest('revealExport',result.path);
  else if(result.file){const link=document.createElement('a');link.href='/api/download?file='+encodeURIComponent(result.file);link.download=result.file;document.body.append(link);link.click();link.remove();}
}

async function submitExport() {
  try {
    const payload={...exportPayload(exportPicker,model.settings.sourceClient),target:$('export-target').value};exportPicker.busy=true;exportPicker.error='';exportPicker.notice='';exportPicker.result=null;renderExportStatus();
    const result=await performAction('export',payload);exportPicker.result=result;toast('Selected skins exported.');
  } catch(error) {exportPicker.error=error.message;}
  finally {exportPicker.busy=false;renderExportStatus();}
}

function getExportSnapshot() {
  const dialog=$('export-dialog'), bounds=dialog.querySelector('.export-modal').getBoundingClientRect();
  const entry=exportPicker.entries.find(row=>row.id===exportPicker.activeId), draft=entry ? exportDraftFor(exportPicker,entry) : null;
  return {open:dialog.open,loading:exportPicker.loading,busy:exportPicker.busy,entryCount:exportPicker.entries.length,
    visibleCount:visibleExportEntries(exportPicker).length,readyCount:exportPicker.entries.filter(row=>row.ready).length,
    selectedCount:exportPicker.selected.size,selectedIds:[...exportPicker.selected],activeId:exportPicker.activeId,
    activeMetadata:draft ? {name:draft.name,rarity:draft.rarity,acquisitionType:draft.acquisitionType,crateName:draft.crateName,obtainedFrom:draft.obtainedFrom} : null,
    sourceAvailable:exportPicker.sourceAvailable,exportEnabled:!$('export-submit').disabled,error:exportPicker.error || null,
    layout:{left:bounds.left,top:bounds.top,right:bounds.right,bottom:bounds.bottom,width:bounds.width,height:bounds.height,
      footerVisible:$('export-submit').getBoundingClientRect().bottom<=innerHeight+1}};
}

function renderLog() {
  const job=model.state.job || {};
  $('log-status').textContent=job.stage || 'No test started';
  const lines=Array.isArray(job.log) ? job.log.slice() : [];
  if(job.error && !lines.includes(job.error)) lines.push(job.error);
  $('test-log').textContent=lines.length ? lines.join('\n') : "Your test's progress and any errors appear here.";
}

function renderAll() {
  renderConnections();renderBaseOptions();renderSource();renderGallery();renderDetail();renderDock();
  $('lighting').value=model.settings.timeOfDay || 'midday';$('weather').value=model.settings.weather || 'clear';
  if(document.activeElement!==$('persona')) $('persona').value=model.settings.persona || 'SkinTester';
  renderWorld();
}

function renderWorld() {
  const world=model.state.world || {};
  $('world-layout-status').textContent=world.issue || (world.layoutAvailable ?
    `${world.layoutName || 'Terrain editor layout'} · ${world.spawnCount || 0} spawn points · applies on your next test.` :
    'Apply a spawn layout in the terrain editor to use it in your next test.');
}

async function refreshCatalog(initial = false) {
  if(refreshInFlight) return;
  refreshInFlight=true;
  try {
    const catalog=await api('/api/catalog');
    applyCatalog(model,catalog,initial ? requestedSkin : '');
    lastRevision=text(catalog.hub?.catalogRevision);renderAll();persist();
    if($('export-dialog').open && !exportPicker.busy) await refreshExportCatalog();
  } finally {refreshInFlight=false;}
}

function initializeSettings(state) {
  if(settingsInitialized) return;
  settingsInitialized=true;
  model.settings.sourceClient ||= text(state.sourceClient);
  model.settings.persona ||= text(state.persona) || 'SkinTester';
  model.settings.timeOfDay ||= LIGHTING.includes(state.timeOfDay) ? state.timeOfDay : 'midday';
  model.settings.weather ||= WEATHER.includes(state.weather) ? state.weather : 'clear';
  if(!saved.manual?.rarity && RARITIES.includes(state.defaultRarity)) model.manual.rarity=state.defaultRarity;
}

async function pollState() {
  if(stateInFlight) return;
  stateInFlight=true;
  try {
    const state=await api('/api/state');
    model.state=state;model.connected=true;initializeSettings(state);
    renderConnections();renderDock();renderWorld();
    if(!refreshInFlight && (performance.now()-lastCatalogPoll>5000 || state.hub?.catalogRevision && state.hub.catalogRevision!==lastRevision)) {
      lastCatalogPoll=performance.now();
      // A library refresh failure must not disconnect working client controls.
      void refreshCatalog().catch(()=>{});
    }
  } catch(error) {if(ready) {model.connected=false;renderDock();}}
  finally {stateInFlight=false;}
}

async function performAction(action, body = {}) {
  if(model.busy || model.nativeBusy || model.state.job?.state==='running') throw new Error('Wait for the current launcher operation to finish.');
  model.busy=true;model.error='';model.feedback='';renderDock();
  try {
    const response=await api('/api/action',{method:'POST',headers:{'Content-Type':'application/json','X-SkinLab-Token':model.token},body:JSON.stringify({...body,action})});
    model.state.job=response.job;
    while(true) {
      renderDock();
      await new Promise(resolve=>setTimeout(resolve,500));
      const state=await api('/api/state');model.state=state;
      if(state.job?.state!=='running') {
        if(state.job?.state==='failed') throw new Error(state.job.error || 'The launcher could not complete this action.');
        model.lastResult=state.job?.result;
        if(['test','testMany','importPackage','stop','connectHub','detectHub','saveSettings','updateImported'].includes(action)) {
          if(body.clientOnly)void refreshCatalog().catch(()=>{});
          else try {await refreshCatalog();}catch(error){toast('The local client is available. The optional skin library could not refresh: '+error.message,true);}
        }
        persist();return state.job?.result || {};
      }
    }
  } finally {model.busy=false;renderAll();}
}

async function browse(action, field, onSelected) {
  if(!nativeHost) {toast('Paste the local path in the field. Native file pickers are available in the desktop launcher.');$(field).focus();return;}
  model.nativeBusy=true;renderDock();
  try {
    const result=await nativeRequest(action,$(field).value);
    if(result.path) {$(field).value=result.path;await onSelected(result.path);persist();}
  } catch(error) {showError(error);}
  finally {model.nativeBusy=false;renderAll();}
}

function updateManualFile(key, value) {
  model.manual[key]=value;
  if((key==='texturePath' || key==='modelPath') && !model.manual.customName) {
    const filename=(value || model.manual.texturePath || model.manual.modelPath).split(/[\\/]/).at(-1) || '';
    model.manual.name=filename.replace(/\.[^.]+$/,'').replaceAll('_',' ').replaceAll('-',' ').slice(0,80);
  }
}

function switchSource(source) {
  model.source=source;model.error='';model.feedback='';renderConnections();renderSource();renderDetail();renderDock();persist();
}

async function connectEnteredHub() {
  try {
    await performAction('connectHub',{folder:(hubPathDraft ?? $('hub-path').value).trim()});
    hubPathDraft=null;renderConnections();toast('Skin Hub connected.');
  } catch(error) {showError(error);}
}

function packageFeedback(message,error=false) {
  const node=$('package-feedback');node.hidden=!message;node.textContent=message;
  node.classList.toggle('error',error);node.setAttribute('role',error?'alert':'status');
}

function setPackagePath(path) {
  model.packagePath=path;model.error='';packageFeedback('');renderSource();renderDock();persist();
}

async function choosePackage() {
  if($('choose-package').disabled)return;
  $('package-file').value='';$('package-file').click();
}

async function uploadPackage(file) {
  if(!file)return;
  if(!/\.zip$/i.test(file.name)){packageFeedback('Choose a ZIP file.',true);return;}
  if(!model.connected||!model.token){packageFeedback('Wait for the local tester to connect.',true);return;}
  model.nativeBusy=true;renderDock();packageFeedback('Reading '+file.name+'…');
  try {
    const name=file.name.replace(/[^A-Za-z0-9_. ()-]/g,'_');
    const result=await api('/api/upload?name='+encodeURIComponent(name),{method:'POST',
      headers:{'X-SkinLab-Token':model.token,'Content-Type':'application/octet-stream'},body:file});
    setPackagePath(result.path);packageFeedback(file.name+' is selected. Click Import ZIP to add its skins.');
  }catch(error){packageFeedback(error.message,true);showError(error);}
  finally{model.nativeBusy=false;renderAll();}
}

async function importSelectedPackage() {
  try {
    packageFeedback('Importing the selected ZIP…');
    const result=await performAction('importPackage',packageImportPayload(model.packagePath));
    const keys=Array.isArray(result.importedKeys)?result.importedKeys.map(key=>String(key).startsWith('import:')?String(key):'import:'+key):[];
    model.source='hub';
    if(keys.length){model.testKeys.clear();for(const key of keys)toggleTestSelection(model,key,true);model.selectedKey=keys[0];applyFilters(model,{query:'',item:'all',status:'all'});$('skin-search').value='';}
    const count=keys.length||result.skinCount||0;
    const message=count?`${count} ${count===1?'skin':'skins'} imported. Select from the library below to preview or test.`:'ZIP imported. Choose its skins from the library below.';
    packageFeedback(message);model.feedback=message;renderAll();persist();toast(message);
  }catch(error){packageFeedback(error.message,true);showError(error);}
}

function wireEvents() {
  for(const id of ['game-path','hub-path','texture-path','model-path','icon-path','package-path']) $(id).maxLength=4096;
  $('actor-name').maxLength=256;
  document.querySelectorAll('.browser-only').forEach(node=>node.hidden=nativeHost);
  $('hub-tab').addEventListener('click',()=>switchSource('hub'));
  $('manual-tab').addEventListener('click',()=>switchSource('manual'));
  $('import-button').addEventListener('click',()=>{
    $('package-import-panel').scrollIntoView({block:'center'});void choosePackage();
  });
  $('choose-package').addEventListener('click',()=>void choosePackage());
  $('package-file').addEventListener('change',event=>void uploadPackage(event.target.files?.[0]));
  $('package-path').addEventListener('input',()=>{setPackagePath($('package-path').value);});
  $('import-package').addEventListener('click',()=>void importSelectedPackage());
  const drop=$('package-drop');
  for(const eventName of ['dragenter','dragover'])drop.addEventListener(eventName,event=>{
    event.preventDefault();if(!$('choose-package').disabled)drop.classList.add('drag-over');
  });
  for(const eventName of ['dragleave','drop'])drop.addEventListener(eventName,()=>drop.classList.remove('drag-over'));
  drop.addEventListener('drop',event=>{
    event.preventDefault();if($('choose-package').disabled)return;
    if(event.dataTransfer.files.length!==1){packageFeedback('Choose one ZIP at a time.',true);return;}
    void uploadPackage(event.dataTransfer.files[0]);
  });
  $('package-path').addEventListener('keydown',event=>{
    if(event.key==='Enter'&&!$('import-package').disabled){event.preventDefault();void importSelectedPackage();}
  });
  $('test-select-ready').addEventListener('click',()=>{selectAllTestReady(model);model.error='';model.feedback='';renderGallery();renderDock();persist();});
  $('test-clear').addEventListener('click',()=>{model.testKeys.clear();model.error='';model.feedback='';renderGallery();renderDock();persist();});
  for(const id of ['hub-tab','manual-tab']) $(id).addEventListener('keydown',event=>{
    if(event.key==='ArrowLeft' || event.key==='ArrowRight') {event.preventDefault();switchSource(model.source==='hub' ? 'manual' : 'hub');$(model.source==='hub' ? 'hub-tab' : 'manual-tab').focus();}
  });
  $('skin-search').addEventListener('input',()=>{applyFilters(model,{query:$('skin-search').value});renderGallery();renderDetail();renderDock();});
  $('clear-search').addEventListener('click',()=>{applyFilters(model,{query:''});$('skin-search').value='';renderGallery();renderDetail();renderDock();$('skin-search').focus();});
  $('workspace-connections').querySelector('summary').addEventListener('click',()=>{connectionsAutoExpanded=false;});
  $('item-filter').addEventListener('change',()=>{applyFilters(model,{item:$('item-filter').value});renderGallery();renderDetail();renderDock();});
  document.querySelectorAll('[data-status]').forEach(node=>node.addEventListener('click',()=>{
    applyFilters(model,{status:node.dataset.status});renderGallery();renderDetail();renderDock();
  }));
  $('reset-filters').addEventListener('click',()=>{applyFilters(model,{query:'',item:'all',status:'all'});$('skin-search').value='';$('item-filter').value='all';renderGallery();renderDetail();renderDock();});
  $('game-path').addEventListener('input',()=>{model.settings.sourceClient=$('game-path').value;renderDock();persist();});
  $('game-path').addEventListener('change',()=>updateModelPreview(selectedSkin(model)));
  $('choose-game').addEventListener('click',()=>browse('chooseGame','game-path',path=>{model.settings.sourceClient=path;}));
  $('choose-hub').addEventListener('click',()=>browse('chooseHub','hub-path',async path=>{
    // The dialog is closed before acquiring the backend's single-operation lock.
    hubPathDraft=path;model.nativeBusy=false;await performAction('connectHub',{folder:path});hubPathDraft=null;model.feedback='Skin Hub connected';
  }));
  $('hub-path').addEventListener('input',()=>{hubPathDraft=$('hub-path').value;renderConnections();});
  $('hub-path').addEventListener('keydown',event=>{if(event.key==='Enter'){event.preventDefault();void connectEnteredHub();}});
  $('connect-hub').addEventListener('click',()=>void connectEnteredHub());
  $('refresh-button').addEventListener('click',async()=>{
    try {failedPreviewUrl='';$('preview-image').removeAttribute('src');modelViewer.clear();if(!model.catalog.hub.connected) await performAction('detectHub');else await refreshCatalog();toast('Saved skins refreshed.');}catch(error) {showError(error);}
  });
  for(const [id,action,field,key] of [['choose-texture','chooseTexture','texture-path','texturePath'],['choose-model','chooseModel','model-path','modelPath'],['choose-icon','chooseIcon','icon-path','iconPath']]) {
    $(id).addEventListener('click',()=>browse(action,field,path=>updateManualFile(key,path)));
  }
  for(const [id,key] of [['texture-path','texturePath'],['model-path','modelPath'],['icon-path','iconPath'],['actor-name','actor']]) {
    $(id).addEventListener('input',()=>{updateManualFile(key,$(id).value);$('skin-name').value=model.manual.name;renderDock();persist();});
    $(id).addEventListener('change',()=>{renderDetail();renderDock();});
  }
  $('import-icon-path').addEventListener('input',()=>{const row=selectedSkin(model);if(row?.importKey)importedIconPaths.set(row.key,$('import-icon-path').value);});
  $('choose-import-icon').addEventListener('click',()=>{
    if(nativeHost)void browse('chooseIcon','import-icon-path',path=>{const row=selectedSkin(model);if(row?.importKey)importedIconPaths.set(row.key,path);});
    else {$('import-icon-file').value='';$('import-icon-file').click();}
  });
  $('import-icon-file').addEventListener('change',async event=>{
    const file=event.target.files?.[0],row=selectedSkin(model);if(!file || !row?.importKey)return;
    model.nativeBusy=true;renderDock();
    try {
      if(!/\.(dds|png|jpe?g|tga)$/i.test(file.name))throw new Error('Choose a DDS, PNG, JPG or TGA icon.');
      const name=file.name.replace(/[^A-Za-z0-9_. ()-]/g,'_');
      const result=await api('/api/upload?name='+encodeURIComponent(name),{method:'POST',headers:{'X-SkinLab-Token':model.token,'Content-Type':'application/octet-stream'},body:file});
      importedIconPaths.set(row.key,result.path);renderDetail();toast('Icon selected. Save imported changes to apply it.');
    } catch(error){showError(error);} finally {model.nativeBusy=false;renderDock();}
  });
  $('reset-imported').addEventListener('click',()=>{
    const row=selectedSkin(model),draft=currentDraft(model);if(!row?.importKey || !draft)return;
    draft.customName=false;draft.customRarity=false;draft.customMetadata=false;importedIconPaths.delete(row.key);renderDetail();persist();
  });
  $('save-imported').addEventListener('click',async()=>{
    const row=selectedSkin(model);if(!row?.importKey)return;
    try {
      const body=importedEditPayload(model,importedIconPaths.get(row.key) || '');
      await performAction('updateImported',body);
      const draft=draftFor(model,row);draft.customName=false;draft.customRarity=false;draft.customMetadata=false;
      importedIconPaths.delete(row.key);failedPreviewUrl='';$('preview-image').removeAttribute('src');renderAll();persist();
      toast('Imported skin saved. Your next test and exports use these details.');
    } catch(error){showError(error);}
  });
  $('skin-name').addEventListener('input',()=>{
    const draft=currentDraft(model);if(!draft)return;draft.name=$('skin-name').value;draft.customName=true;
    if(model.source==='manual')$('selected-title').textContent=draft.name || 'Your custom skin';renderDock();persist();
  });
  $('base-select').addEventListener('change',()=>{const draft=currentDraft(model);if(!draft)return;draft.base=$('base-select').value;if(model.source==='hub')draft.customBase=true;renderDetail();renderDock();persist();});
  $('use-model').addEventListener('change',()=>{const draft=currentDraft(model);if(draft)draft.useModel=$('use-model').checked;renderDock();persist();});
  $('texture-select').addEventListener('change',()=>{const draft=currentDraft(model);if(draft)draft.textureName=$('texture-select').value;renderDock();persist();});
  for(const [id,key] of [['lighting','timeOfDay'],['weather','weather']]) $(id).addEventListener('change',()=>{model.settings[key]=$(id).value;renderModelState();renderDock();persist();});
  $('model-mode').addEventListener('click',()=>{previewMode='model';renderModelState();});
  $('icon-mode').addEventListener('click',()=>{previewMode='icon';renderModelState();});
  $('preview-zoom-in').addEventListener('click',()=>modelViewer.zoom(.82));$('preview-zoom-out').addEventListener('click',()=>modelViewer.zoom(1.22));$('preview-reset').addEventListener('click',()=>modelViewer.reset());
  $('generate-preview').addEventListener('click',()=>{previewMode='model';modelViewer.clear();updateModelPreview(selectedSkin(model));});
  $('persona').addEventListener('input',()=>{model.settings.persona=$('persona').value.trim();renderDock();persist();});
  $('skin-rarity').addEventListener('change',()=>{const draft=currentDraft(model);if(draft){draft.rarity=Number($('skin-rarity').value);draft.customRarity=true;}renderDock();persist();});
  $('acquisition-type').addEventListener('change',()=>{const draft=currentDraft(model);if(!draft)return;draft.acquisitionType=$('acquisition-type').value;draft.customMetadata=true;renderDetail();renderDock();persist();});
  for(const [id,key] of [['crate-name','crateName'],['obtained-from','obtainedFrom']]) $(id).addEventListener('input',()=>{const draft=currentDraft(model);if(!draft)return;draft[key]=$(id).value;draft.customMetadata=true;persist();});
  $('settings-button').addEventListener('click',()=>{$('persona').value=model.settings.persona;$('settings-dialog').showModal();});
  for(const id of ['logs-button','dock-log']) $(id).addEventListener('click',()=>{renderLog();$('logs-dialog').showModal();});
  document.querySelectorAll('[data-close-dialog]').forEach(button=>button.addEventListener('click',()=>button.closest('dialog').close()));
  $('save-settings').addEventListener('click',async()=>{
    if(!/^[A-Za-z0-9_]{3,24}$/.test(model.settings.persona)) {showError(new Error('Use 3–24 letters, numbers or underscores for the character name.'));return;}
    try {const draft=currentDraft(model);await performAction('saveSettings',{...model.settings,rarity:draft?.rarity || model.manual.rarity});$('settings-dialog').close();toast('Preferences saved.');}catch(error){showError(error);}
  });
  $('validate-button').addEventListener('click',()=>performAction('check').then(()=>toast('Textures and native models passed validation.')).catch(showError));
  $('test-skin').addEventListener('click',async()=>{try {if(primaryTestAction(model).action==='stop'){await performAction('stop');model.feedback='Test stopped and client restored';renderDock();toast(model.feedback);}else{const body=testSelectionPayload(model);await performAction(body.action,body);toast('Your test game is opening. Your tested skins are available in CUSTOMIZE.');}}catch(error){showError(error);}});
  $('open-game').addEventListener('click',async()=>{try {await performAction('test',testPayload(model,true));toast('Your local test game is opening.');}catch(error){showError(error);}});
  $('stop-test').addEventListener('click',()=>performAction('stop').then(()=>{model.feedback='Test stopped and client restored';renderDock();toast(model.feedback);}).catch(showError));
  for(const id of ['export-button','settings-export-button']) $(id).addEventListener('click',()=>void openExport().catch(showError));
  for(const id of ['close-export','export-cancel']) $(id).addEventListener('click',()=>{if(!exportPicker.busy)$('export-dialog').close();});
  $('export-dialog').addEventListener('cancel',event=>{if(exportPicker.busy)event.preventDefault();});
  $('export-search').addEventListener('input',()=>{exportPicker.query=$('export-search').value;renderExportGallery();renderExportStatus();});
  $('export-source').addEventListener('change',()=>{exportPicker.source=$('export-source').value;renderExportGallery();renderExportStatus();});
  $('export-target').addEventListener('change',()=>{exportPicker.result=null;renderExportStatus();});
  $('export-select-ready').addEventListener('click',()=>{exportPicker.notice=selectAllExportReady(exportPicker);renderExportGallery();renderExportStatus();});
  $('export-clear').addEventListener('click',()=>{exportPicker.selected.clear();exportPicker.notice='';exportPicker.result=null;renderExportGallery();renderExportStatus();});
  $('export-refresh').addEventListener('click',()=>void refreshExportCatalog());
  for(const [id,key] of [['export-name','name'],['export-rarity','rarity'],['export-acquisition','acquisitionType'],['export-crate','crateName'],['export-obtained','obtainedFrom']]) {
    $(id).addEventListener(id==='export-rarity' || id==='export-acquisition' ? 'change' : 'input',()=>{
      const entry=exportPicker.entries.find(row=>row.id===exportPicker.activeId);if(!entry)return;
      const draft=exportDraftFor(exportPicker,entry);draft[key]=key==='rarity' ? Number($(id).value) : $(id).value;draft.edited=true;
      exportPicker.error='';exportPicker.notice='';exportPicker.result=null;
      if(key==='acquisitionType')$('export-crate-field').hidden=draft.acquisitionType!=='crate';
      if(key==='name')for(const card of $('export-gallery').querySelectorAll('.export-card'))if(card.dataset.id===entry.id)card.querySelector('.export-card-name').textContent=draft.name || entry.name;
      renderExportStatus();
    });
  }
  $('export-submit').addEventListener('click',()=>void submitExport());
  $('export-reveal').addEventListener('click',()=>void revealExport().catch(error=>{exportPicker.error=error.message;renderExportStatus();}));
  $('copy-log').addEventListener('click',async()=>{try {await navigator.clipboard.writeText($('test-log').textContent);toast('Test log copied.');}catch {toast('Select and copy the text in the log.');}});
  $('preview-image').addEventListener('error',()=>{failedPreviewUrl=$('preview-image').src;renderModelState();});
  document.addEventListener('keydown',event=>{if(event.key==='/' && !['INPUT','SELECT','TEXTAREA'].includes(document.activeElement.tagName) && !$('settings-dialog').open && !$('logs-dialog').open && model.source==='hub') {event.preventDefault();$($('export-dialog').open ? 'export-search' : 'skin-search').focus();}});
}

function getSnapshot() {
  const row=selectedSkin(model), valid=selectionReadiness(model), image=$('preview-image'), dock=$('test-skin').hidden ? $('open-game').getBoundingClientRect() : $('test-skin').getBoundingClientRect();
  return {ready, version:'2.8.10', nativeHost, source:model.source, connected:model.connected,
    hubConnected:Boolean(model.catalog.hub.connected), skinCount:model.catalog.skins.length, visibleCount:visibleSkins(model).length,
    selectedKey:row?.key || null, selectedName:row?.name || null, item:currentDraft(model)?.base || null,
    checkedKeys:[...model.testKeys],checkedCount:model.testKeys.size,packagePath:model.packagePath,
    selectedReadiness:row ? skinReadiness(row) : null,
    gameItems:{count:model.catalog.bases.length,categories:itemGroups(model.catalog.bases).map(group=>group.category),selected:gameItemChoice(model,currentDraft(model)?.base)},
    animationCount:row?.animationCount || 0, testEnabled:!$('test-skin').disabled, primaryAction:primaryTestAction(model),readiness:valid,
    metadata:{rarity:currentDraft(model)?.rarity || null,acquisitionType:currentDraft(model)?.acquisitionType || '',
      crateName:currentDraft(model)?.crateName || '',obtainedFrom:currentDraft(model)?.obtainedFrom || '',
      visible:!$('skin-metadata').hidden,crateFieldVisible:!$('crate-name-field').hidden},
    running:Boolean(model.state.running), clientRunning:Boolean(model.state.clientRunning), jobState:model.state.job?.state || 'idle',
    preview:{mode:previewMode,visible:!image.hidden,complete:image.complete,naturalWidth:image.naturalWidth,naturalHeight:image.naturalHeight,model:modelViewer.snapshot(),generateActionVisible:!$('preview-generate').hidden},
    layout:{viewportWidth:innerWidth,viewportHeight:innerHeight,documentWidth:document.documentElement.scrollWidth,
      dockVisible:dock.top>=0 && dock.bottom<=innerHeight+1}, export:getExportSnapshot(), error:model.error || null};
}

async function runSelfTests() {
  // The client controls are ready before the optional library; inspection tests
  // wait for that initial catalog so its arrival cannot resemble an export edit.
  if(initialCatalogLoad)await initialCatalogLoad;
  const pure=modelSelfTests(), errors=pure.errors.slice();
  const image=$('preview-image'), row=selectedSkin(model);
  if(modelPreviewLoad){try {await Promise.race([modelPreviewLoad,new Promise((_,reject)=>setTimeout(()=>reject(new Error('Model preview timeout')),30000))]);}catch(error){errors.push(error.message);}}
  if(modelViewer.status.ready && (modelViewer.snapshot().canvasWidth<100 || modelViewer.snapshot().vertices<3))errors.push('The native model preview has no rendered geometry.');
  if(modelViewer.status.ready){const frame=modelViewer.snapshot().framing;if(!frame || Math.max(frame.projectedWidth,frame.projectedHeight)<.55 || Math.max(frame.projectedWidth,frame.projectedHeight)>1.05)errors.push('The native model is not framed for inspection.');}
  if(safeIconUrl(row,location.origin)) {
    try {await Promise.race([image.decode(),new Promise((_,reject)=>setTimeout(()=>reject(new Error('Preview timeout')),5000))]);}
    catch {errors.push('The selected saved inventory preview did not load.');}
    if(!image.naturalWidth) errors.push('Saved preview has no decoded image pixels.');
  }
  const buttonStyle=getComputedStyle($('test-skin')), inputStyle=getComputedStyle($('skin-name'));
  if(buttonStyle.backgroundColor==='rgba(0, 0, 0, 0)' || parseFloat(buttonStyle.borderRadius)<4) errors.push('Compiled Tailwind/daisyUI button styling is missing.');
  if(parseFloat(inputStyle.fontSize)<11) errors.push('Form input text is too small.');
  if(model.catalog.bases.some(base=>text(base.category))){
    const expected=itemGroups(model.catalog.bases).map(group=>group.category), actual=[...$('base-select').querySelectorAll('optgroup:not([data-unavailable])')].map(group=>group.label);
    if(JSON.stringify(expected)!==JSON.stringify(actual))errors.push('Game items are not grouped by their catalog categories.');
    const expectedFilter=itemGroups(libraryItems(model)).map(group=>group.category), actualFilter=[...$('item-filter').querySelectorAll('optgroup')].map(group=>group.label);
    if(JSON.stringify(expectedFilter)!==JSON.stringify(actualFilter))errors.push('The library item filter does not use the catalog categories.');
  }
  if(document.documentElement.scrollWidth>innerWidth+2) errors.push('The workspace overflows horizontally.');
  const firstCard=$('skin-gallery').querySelector('.skin-card');
  if(model.source==='hub' && firstCard && firstCard.getBoundingClientRect().height<180) errors.push('The thumbnail gallery cards have collapsed.');
  const firstIcon=$('skin-gallery').querySelector('img');
  if(model.source==='hub' && firstIcon) {
    try {await firstIcon.decode();} catch {errors.push('The visible library thumbnail could not decode.');}
    if(!firstIcon.naturalWidth || firstIcon.getBoundingClientRect().height<80) errors.push('The library thumbnail is missing or clipped.');
  }
  const search=$('skin-search').closest('label').getBoundingClientRect(), panel=$('hub-panel').getBoundingClientRect();
  if(model.source==='hub' && (search.right>panel.right-8 || search.left<panel.left+8)) errors.push('The search field extends beyond the library padding.');
  const snapshot=getSnapshot();if(!snapshot.layout.dockVisible) errors.push('The test action is outside the visible viewport.');
  if((model.source==='manual' || row) && ($('skin-metadata').hidden || $('skin-rarity').closest('.field').getBoundingClientRect().height<40)) errors.push('Per-skin rarity and acquisition controls are unavailable.');
  if(Boolean(currentDraft(model)?.acquisitionType==='crate')!==!$('crate-name-field').hidden) errors.push('The conditional crate field does not match the skin origin.');
  if($('test-skin').hidden!==primaryTestAction(model).hidden)errors.push('The primary test control does not match the current selection state.');
  if(modelViewer.status.ready && previewMode==='model' && row) {
    const previousFailure=failedPreviewUrl;
    image.dispatchEvent(new Event('error'));
    if($('model-preview').hidden || !$('preview-placeholder').hidden)errors.push('A missing inventory icon obscured the available 3D model.');
    failedPreviewUrl=previousFailure;renderModelState();
  }
  const exportWasOpen=$('export-dialog').open, workspaceBefore=workspacePayload();
  let exportSnapshot;
  try {
    await openExport();await new Promise(resolve=>setTimeout(resolve,300));exportSnapshot=getExportSnapshot();
    const bounds=exportSnapshot.layout;
    const modalStyle=getComputedStyle($('export-dialog')), boxStyle=getComputedStyle($('export-dialog').querySelector('.export-modal'));
    const backgroundAlpha=boxStyle.backgroundColor.match(/^rgba\([^,]+,[^,]+,[^,]+,\s*([\d.]+)\s*\)$/)?.[1] ?? '1';
    if(Number(modalStyle.opacity)<.95 || Number(boxStyle.opacity)<.95 || Number(backgroundAlpha)<.95)errors.push('The export picker is transparent after its opening transition.');
    if(exportSnapshot.error)errors.push('The saved export catalog could not load: '+exportSnapshot.error);
    if(!exportSnapshot.open || bounds.left<0 || bounds.top<0 || bounds.right>innerWidth+1 || bounds.bottom>innerHeight+1)errors.push('The export picker is outside the viewport.');
    if(!bounds.footerVisible)errors.push('The export action is clipped in the picker.');
    if(exportSnapshot.entryCount && ($('export-name').hidden || !$('export-detail').getBoundingClientRect().height))errors.push('Export-only name and acquisition controls are missing.');
    const firstExportCard=$('export-gallery').querySelector('.export-card');
    if(firstExportCard && firstExportCard.getBoundingClientRect().height<180)errors.push('The export thumbnail cards have collapsed.');
    const exportIcon=$('export-gallery').querySelector('img');
    if(exportIcon){try {await exportIcon.decode();}catch{errors.push('The saved export thumbnail did not load.');}if(!exportIcon.naturalWidth)errors.push('The saved export thumbnail has no image pixels.');}
    if(workspaceBefore!==workspacePayload())errors.push('Opening the export picker changed the test workspace drafts.');
  }catch(error){errors.push('The export picker self-test failed: '+error.message);}
  finally {if(!exportWasOpen && $('export-dialog').open)$('export-dialog').close();}
  return {passed:errors.length===0,assertions:pure.assertions+20,errors,snapshot,exportSnapshot,
    css:{buttonBackground:buttonStyle.backgroundColor,buttonRadius:buttonStyle.borderRadius,inputFontSize:inputStyle.fontSize}};
}

window.rotkUI={get ready(){return ready;},getSnapshot,runSelfTests,openExport,getWorkspace:()=>JSON.parse(workspacePayload())};
wireEvents();renderSource();renderDock();

async function initialize() {
  try {
    // Local client control starts independently of Hub discovery and skin parsing.
    const [health,state,workspace]=await Promise.all([api('/api/health'),api('/api/state'),api('/api/workspace').catch(()=>({}))]);
    if(!workspaceLoaded) {
      if(workspace && Object.keys(workspace).length) saved=workspace;
      model=createModel(saved);if(requestedSkin)model.source='hub';workspaceLoaded=true;
    }
    model.token=text(health.token);model.catalog.hub=state.hub || {};model.state=state;model.connected=true;
    initializeSettings(state);renderAll();persist();ready=true;
    pollTimer=setInterval(()=>void pollState(),1400);
    initialCatalogLoad=refreshCatalog(true).catch(error=>toast('Skin Hub is optional. Open local client is ready; the skin library could not load: '+error.message,true));
  } catch(error) {showError(error);setTimeout(initialize,2500);}
}
void initialize();
window.addEventListener('pagehide',()=>{modelViewer.dispose();clearInterval(pollTimer);clearTimeout(workspaceTimer);persist();clearTimeout(workspaceTimer);void saveWorkspace(true);});
