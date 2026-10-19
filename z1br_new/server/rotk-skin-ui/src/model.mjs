export const RARITIES = [5, 6, 7, 8, 12];
export const LIGHTING = ['midday', 'dawn', 'sunset', 'night'];
export const WEATHER = ['clear', 'overcast', 'fog', 'rain', 'storm'];
export const ACQUISITION_TYPES = ['crate', 'reward', 'event', 'purchase', 'promotion', 'other'];
export const text = value => typeof value === 'string' ? value : '';

const ITEM_CATEGORIES=['Weapons','Tops','Pants','Footwear','Gloves','Headgear','Hats','Helmets','Masks','Glasses','Backpacks','Armour','Body armor','Other items'];
export function itemGroups(items) {
  const groups=new Map();
  for(const row of items){
    if(!row || !text(row.key))continue;
    const category=text(row.category).trim() || (row.weapon ? 'Weapons' : 'Other items');
    if(!groups.has(category))groups.set(category,[]);
    groups.get(category).push({...row,label:text(row.label) || row.key});
  }
  const rank=category=>ITEM_CATEGORIES.includes(category) ? ITEM_CATEGORIES.indexOf(category) : ITEM_CATEGORIES.length;
  return [...groups].sort(([a],[b])=>rank(a)-rank(b) || a.localeCompare(b)).map(([category,rows])=>({category,items:rows.sort((a,b)=>a.label.localeCompare(b.label))}));
}

export function gameItemChoice(model,key) {
  const row=model.catalog.bases.find(row=>row.key===key);
  return {key:text(key),label:text(row?.label) || model.baseLabels?.get(key) || text(key),available:Boolean(row),missing:Boolean(key && !row)};
}

export function libraryItems(model) {
  const present=new Map(model.catalog.skins.filter(row=>row.suggestedBase).map(row=>[row.suggestedBase,row]));
  const items=model.catalog.bases.filter(row=>present.has(row.key));
  for(const [key,row] of present)if(!items.some(item=>item.key===key))items.push({key,label:model.baseLabels?.get(key) || text(row.itemLabel) || key,category:text(row.category) || 'Unavailable items',unavailable:true});
  return items;
}

export function acquisitionMetadata(value = {}) {
  const kind=text(value.acquisitionType).toLowerCase();
  return {acquisitionType:ACQUISITION_TYPES.includes(kind) ? kind : '',
    crateName:text(value.crateName).slice(0,120), obtainedFrom:text(value.obtainedFrom).slice(0,240)};
}

export function skinReadiness(row) {
  if(row?.ready) return {code:'ready',label:'Ready to test',badge:'READY TO TEST',reason:'',ready:true};
  let code=text(row?.readinessCode), reason=text(row?.reason) || text(row?.animationReason);
  if(!code || code==='ready') {
    if(/no matching ROTK|matching ROTK test item|unsupported (item|model)/i.test(reason)) code='unsupported_item';
    else if(/animation|animated.*layer|native.*effect|region channel/i.test(reason)) code='invalid_animation';
    else if(/baked colour|bake or apply|applied.*atlas|applied.*texture/i.test(reason)) code='needs_texture';
    else if(/missing|saved content check|pixel.*store|source.*data/i.test(reason)) code='missing_source_data';
    else code='needs_attention';
  }
  const statuses={
    unsupported_item:['Unsupported item','UNSUPPORTED ITEM','This model has no matching ROTK test item.'],
    unsupported_model:['Unsupported model','UNSUPPORTED MODEL','This saved model does not match the supported ROTK item.'],
    needs_texture:['Apply a texture','NO APPLIED TEXTURE','Apply a colour atlas or save usable texture layers in Skin Maker.'],
    invalid_animation:['Check animations','CHECK ANIMATIONS','Check the saved animation configuration before testing.'],
    missing_source_data:['Missing source data','MISSING SOURCE DATA','The saved skin references texture files that are unavailable.'],
    requires_bake:['Bake the texture','TEXTURE NEEDS BAKING','Bake the current colour texture in Skin Maker.'],
    unsaved:['Save current changes','UNSAVED CHANGES','Save this skin in Skin Maker to test the current changes.'],
    needs_attention:['Needs attention','NEEDS ATTENTION','Review this skin before testing.']
  };
  const [label,badge,fallback]=statuses[code] || statuses.needs_attention;
  return {code,label,badge,reason:reason || fallback,ready:false};
}

export function createModel(saved = {}) {
  return {
    source: saved.source === 'manual' ? 'manual' : 'hub',
    catalog: {skins: [], bases: [], hub: {}}, baseLabels:new Map(), state: {}, token: '', connected: false,
    identity: '', selectedKey: null, initialSelectionDone: false,
    testKeys:new Set(Array.isArray(saved.testKeys) ? saved.testKeys.filter(key=>typeof key==='string').slice(0,250) : []),
    testIdentity:text(saved.testIdentity), packagePath:text(saved.packagePath),
    filters: {query: '', status: 'all', item: 'all'},
    manual: {base: '', texturePath: '', modelPath: '', iconPath: '', actor: '', customName: saved.manual?.customName === true,
      ...acquisitionMetadata(saved.manual), customRarity:saved.manual?.customRarity === true ||
        (saved.manual?.customRarity === undefined && RARITIES.includes(saved.manual?.rarity)), customMetadata:saved.manual?.customMetadata === true,
      ...Object.fromEntries(Object.entries(saved.manual || {}).filter(([key, value]) =>
        ['name','base','texturePath','modelPath','iconPath','actor'].includes(key) && typeof value === 'string')),
      rarity: RARITIES.includes(saved.manual?.rarity) ? saved.manual.rarity : 12,
      name: text(saved.manual?.name).slice(0,80)},
    drafts: new Map(Array.isArray(saved.drafts) ? saved.drafts.filter(row => Array.isArray(row) && typeof row[0] === 'string' && row[1] && typeof row[1] === 'object') : []),
    settings: {sourceClient: text(saved.settings?.sourceClient), persona: text(saved.settings?.persona),
      timeOfDay: LIGHTING.includes(saved.settings?.timeOfDay) ? saved.settings.timeOfDay : '',
      weather: WEATHER.includes(saved.settings?.weather) ? saved.settings.weather : ''},
    busy: false, nativeBusy: false, error: '', feedback: '', lastResult: null
  };
}

export function hubIdentity(hub) {
  return [hub?.sourceFolder || hub?.folder || hub?.customRoot || '', hub?.project || '']
    .map(value => text(value).replaceAll('\\', '/').replace(/\/+$/, '').toLowerCase()).join('|');
}

export function visibleSkins(model) {
  const query = model.filters.query.trim().toLocaleLowerCase();
  return model.catalog.skins.filter(row =>
    (model.filters.item === 'all' || row.suggestedBase === model.filters.item) &&
    (model.filters.status === 'all' || Boolean(row.ready) === (model.filters.status === 'ready')) &&
    (!query || `${row.name} ${row.itemLabel || ''} ${row.category || ''} ${Array.isArray(row.animationNames) ? row.animationNames.join(' ') : ''}`.toLocaleLowerCase().includes(query)));
}

export function selectedSkin(model) {
  return model.source === 'hub' ? visibleSkins(model).find(row => row.key === model.selectedKey) || null : null;
}

export function draftFor(model, row) {
  const key = model.identity + '\n' + row.key;
  let draft = model.drafts.get(key);
  if (!draft) {
    draft = {name: text(row.name).slice(0,80), base: text(row.suggestedBase), textureName: text(row.preferredTexture),
      useModel: Boolean(row.hasModel && row.modelReady), rarity: RARITIES.includes(row.rarity) ? row.rarity : 12,
      ...acquisitionMetadata(row), customName: false, customBase: false, customRarity:false, customMetadata:false};
    model.drafts.set(key, draft);
  } else if(draft.customRarity === undefined && RARITIES.includes(draft.rarity)) {
    // Earlier launchers saved the choice without recording whether it was edited.
    draft.customRarity=true;
  }
  if (!draft.customName) draft.name = text(row.name).slice(0,80);
  draft.name = text(draft.name).slice(0,80);
  if (!draft.customBase || row.source === 'savedProject' || row.projectSkinId) draft.base = text(row.suggestedBase);
  if (!Array.isArray(row.textures) || !row.textures.includes(draft.textureName)) draft.textureName = text(row.preferredTexture);
  if (!row.hasModel || !row.modelReady) draft.useModel = false;
  if(!draft.customRarity) draft.rarity=RARITIES.includes(row.rarity) ? row.rarity : 12;
  if(!draft.customMetadata) Object.assign(draft,acquisitionMetadata(row));
  Object.assign(draft,acquisitionMetadata(draft));
  if (!RARITIES.includes(draft.rarity)) draft.rarity = 12;
  return draft;
}

export function applyCatalog(model, catalog, requestedKey = '') {
  const next = {skins: Array.isArray(catalog.skins) ? catalog.skins.filter(row => row && typeof row.key === 'string') : [],
    bases: Array.isArray(catalog.bases) ? catalog.bases.filter(row => row && typeof row.key === 'string') : [],
    hub: catalog.hub || {}};
  const identity = hubIdentity(next.hub);
  const changedHub = Boolean(model.identity && model.identity !== identity);
  for(const row of [...model.catalog.bases,...next.bases])model.baseLabels.set(row.key,text(row.label) || row.key);
  model.catalog = next;
  model.token = text(catalog.token) || model.token;
  model.identity = identity;
  if (changedHub) model.selectedKey = null;
  if((model.testIdentity && model.testIdentity!==identity) || changedHub)model.testKeys.clear();
  model.testIdentity=identity;
  const available=new Set(next.skins.map(row=>row.key));
  for(const key of model.testKeys)if(!available.has(key))model.testKeys.delete(key);
  if (requestedKey && next.skins.some(row => row.key === requestedKey)) {
    model.filters = {query: '', status: 'all', item: 'all'};
    model.selectedKey = requestedKey;
  } else if (!model.initialSelectionDone || changedHub) {
    const rows = visibleSkins(model);
    model.selectedKey = (rows.find(row => row.ready) || rows[0])?.key || null;
  }
  model.initialSelectionDone = true;
  // Deleted and filtered selections cannot remain eligible for submission.
  if (!visibleSkins(model).some(row => row.key === model.selectedKey)) model.selectedKey = null;
  next.skins.forEach(row => draftFor(model, row));
  return changedHub;
}

export function applyFilters(model, patch) {
  Object.assign(model.filters, patch);
  if (!visibleSkins(model).some(row => row.key === model.selectedKey)) model.selectedKey = null;
}

export function currentDraft(model) {
  const row = selectedSkin(model);
  return model.source === 'manual' ? model.manual : row ? draftFor(model, row) : null;
}

export function readiness(model, noImport = false) {
  if (!model.connected || !model.token) return {ready: false, title: 'Connecting to the launcher', copy: 'Loading your local workspace.'};
  if (model.busy || model.nativeBusy || model.state.job?.state === 'running') return {ready: false, title: model.state.job?.stage || 'Working', copy: 'Keep the launcher open while your test is prepared.'};
  const settings = model.settings;
  if (!settings.sourceClient.trim() && !model.state.prepared && !model.state.sourceAvailable) return {ready: false, title: 'Choose your ROTK installation', copy: 'Select the installed game folder at the top.'};
  if (!/^[A-Za-z0-9_]{3,24}$/.test(settings.persona)) return {ready: false, title: 'Check your character name', copy: 'Open Settings and use 3–24 letters, numbers or underscores.'};
  if (!LIGHTING.includes(settings.timeOfDay) || !WEATHER.includes(settings.weather)) return {ready: false, title: 'Choose your test environment', copy: 'Select lighting and weather for the next test.'};
  if (noImport) return {ready: true, title: 'Ready to open the local client', copy: 'Skin Hub and a selected skin are optional. Open your local game directly.'};
  const row = selectedSkin(model);
  if (model.source === 'hub' && !row) return {ready: false, title: 'Choose a skin', copy: visibleSkins(model).length ? 'Select a design from the visible library.' : 'Connect your Hub, adjust the filters, or choose your own files.'};
  if (row && !row.ready) {const status=skinReadiness(row);return {ready:false,title:status.label,copy:status.reason};}
  if(row?.importKey)return {ready:true,title:'Ready to test in game',copy:'This imported skin keeps its packaged model, textures and animated effects.'};
  const draft = currentDraft(model);
  const item=gameItemChoice(model,draft?.base);
  if(item.missing)return {ready:false,title:'Selected item is unavailable',copy:row && (row.source==='savedProject' || row.projectSkinId) ?
    `This saved skin's matching item (${item.label}) is unavailable. Update the launcher and refresh, or select a supported skin.` :
    `Your saved item (${item.label}) is unavailable. Choose a supported game item to continue; your skin files and details are preserved.`};
  if(!item.available)return {ready: false, title: 'Choose the matching game item', copy: 'Match the item to the model and texture you are testing.'};
  if (model.source === 'manual' && !draft.texturePath.trim() && !draft.modelPath.trim()) return {ready: false, title: 'Choose your skin files', copy: 'Add a skin texture, a native model, or both.'};
  if (model.source === 'manual' && [draft.texturePath, draft.modelPath, draft.iconPath].some(path => /[\r\n]/.test(path))) return {ready: false, title: 'Check your file paths', copy: 'Use one local file path per field.'};
  if (model.source === 'manual') {
    if ([draft.texturePath, draft.iconPath].some(path => path.trim() && !/\.(dds|png|jpe?g|tga)$/i.test(path.trim()))) return {ready: false, title: 'Choose a supported image', copy: 'Skin textures and icons support DDS, PNG, JPG, JPEG and TGA.'};
    if (draft.modelPath.trim() && !/\.(zip|adr)$/i.test(draft.modelPath.trim())) return {ready: false, title: 'Choose a native model', copy: 'Choose a native model ZIP or ADR. Convert FBX, GLB and OBJ models in Skin Maker first.'};
  }
  if (!draft.name.trim() || draft.name.trim().length > 80) return {ready: false, title: 'Give your skin a name', copy: 'Use an in-game skin name of up to 80 characters.'};
  if (row && (!draft.textureName || !row.textures?.includes(draft.textureName))) return {ready: false, title: 'Choose the applied texture', copy: 'Refresh the saved skin and choose a current texture.'};
  return {ready: true, title: model.state.running ? 'Ready for a new test' : 'Ready to test in game', copy: model.state.running ? 'The launcher will restart the test and apply your selection.' : 'One click imports your skin and opens the local test game.'};
}

export function testPayload(model, noImport = false) {
  const valid = readiness(model, noImport);
  if (!valid.ready) throw new Error(valid.copy);
  const payload = {action: 'test', sourceClient: model.settings.sourceClient.trim(), persona: model.settings.persona,
    timeOfDay: model.settings.timeOfDay, weather: model.settings.weather, restart: true};
  if (noImport) return {...payload,clientOnly:true};
  const row=selectedSkin(model);
  if(row?.importKey)return {...payload,importKey:row.importKey};
  const draft = currentDraft(model);
  const metadata=acquisitionMetadata(draft);
  Object.assign(payload, {base: draft.base, name: draft.name.trim(), rarity: draft.rarity,...metadata,
    crateName:metadata.acquisitionType==='crate' ? metadata.crateName.trim() : '', obtainedFrom:metadata.obtainedFrom.trim()});
  if (model.source === 'hub') Object.assign(payload, {hubKey: selectedSkin(model).key,
    textureName: draft.textureName, useModel: Boolean(draft.useModel)});
  else Object.assign(payload, {texturePath: draft.texturePath.trim(), modelPath: draft.modelPath.trim(),
    iconPath: draft.iconPath.trim(), actor: draft.actor.trim()});
  return payload;
}

export function testSelection(model) {
  return model.catalog.skins.filter(row=>model.testKeys.has(row.key));
}

export function toggleTestSelection(model,key,selected) {
  const row=model.catalog.skins.find(row=>row.key===key);
  if(!row?.ready){model.testKeys.delete(key);return false;}
  if(selected && !model.testKeys.has(key) && model.testKeys.size>=250)return false;
  if(selected)model.testKeys.add(key);else model.testKeys.delete(key);
  return true;
}

export function selectAllTestReady(model) {
  for(const row of visibleSkins(model))if(row.ready && model.testKeys.size<250)model.testKeys.add(row.key);
}

export function selectionReadiness(model) {
  if(model.source!=='hub' || !model.testKeys.size)return readiness(model);
  const common=readiness(model,true);if(!common.ready)return common;
  const rows=testSelection(model);
  if(rows.length!==model.testKeys.size)return {ready:false,title:'Refresh the test selection',copy:'A selected skin is no longer available. Refresh your library.'};
  if(rows.length>250)return {ready:false,title:'Too many skins selected',copy:'Select up to 250 skins for one test.'};
  for(const row of rows){
    const view={...model,selectedKey:row.key,filters:{query:'',item:'all',status:'all'}};
    const valid=readiness(view);
    if(!valid.ready)return {...valid,copy:row.name+': '+valid.copy};
  }
  return {ready:true,title:`${rows.length} ${rows.length===1 ? 'skin' : 'skins'} ready to test`,copy:'All checked skins will be available together in CUSTOMIZE. Each keeps its own model and animated effects.'};
}

export function testSelectionPayload(model) {
  if(model.source!=='hub' || !model.testKeys.size)return testPayload(model);
  const valid=selectionReadiness(model);if(!valid.ready)throw new Error(valid.copy);
  const skins=testSelection(model).map(row=>{
    const payload=testPayload({...model,selectedKey:row.key,filters:{query:'',item:'all',status:'all'}});
    const {action,sourceClient,persona,timeOfDay,weather,restart,...skin}=payload;return skin;
  });
  return {action:'testMany',sourceClient:model.settings.sourceClient.trim(),persona:model.settings.persona,
    timeOfDay:model.settings.timeOfDay,weather:model.settings.weather,restart:true,skins};
}

export function packageImportPayload(path) {
  const value=text(path).trim();
  if(!value || /[\r\n]/.test(value) || !/\.zip$/i.test(value))throw new Error('Choose a local skin package ZIP.');
  return {action:'importPackage',path:value};
}

export function primaryTestAction(model) {
  const lifecycle=model.state.clientLifecycle || {}, cleanupPending=lifecycle.cleanup==='pending';
  const working=model.busy || model.nativeBusy || model.state.job?.state==='running' || cleanupPending;
  const active=Boolean(model.state.running || model.state.clientRunning);
  if(active)return {action:'stop',label:working ? 'Working…' : 'Stop test',disabled:working,recovery:false,hidden:false};
  const valid=selectionReadiness(model), count=model.source==='hub' ? model.testKeys.size : 0;
  const restored=lifecycle.restored===true && (!lifecycle.cleanup || lifecycle.cleanup==='complete');
  const again=restored && ['failed','finished','stopped'].includes(lifecycle.state) || /restored|stopped/i.test(model.feedback);
  return {action:'test',label:working ? cleanupPending || model.state.job?.action==='clientExit' ? 'Restoring…' : 'Preparing…' : count ? `Test ${count} ${count===1 ? 'skin' : 'skins'}${again ? ' again' : ''}` : again ? 'Test again' : 'Test in game',disabled:working || !valid.ready,
    recovery:!working && Boolean(model.state.serverRunning || lifecycle.cleanup==='failed' ||
      !restored && model.state.job?.state==='failed' && model.state.restoreAvailable),
    hidden:!working && model.source==='hub' && !selectedSkin(model) && !count};
}

export function serializableModel(model) {
  const active=model.identity+'\n'+model.selectedKey;
  const drafts=[...model.drafts.entries()].filter(([key])=>key!==active);
  if(model.drafts.has(active)) drafts.push([active,model.drafts.get(active)]);
  return {source: model.source, testKeys:[...model.testKeys].slice(0,250),testIdentity:model.testIdentity,packagePath:model.packagePath,
    manual: {...model.manual,...acquisitionMetadata(model.manual),name:text(model.manual.name).slice(0,80)}, settings: {...model.settings},
    drafts: drafts.slice(-250).map(([key,value])=>[key,{...value,...acquisitionMetadata(value),name:text(value.name).slice(0,80),
      customRarity:value.customRarity === true || (value.customRarity === undefined && RARITIES.includes(value.rarity))}])};
}

export function safeIconUrl(row, origin) {
  if (!row?.hasIcon || typeof row.iconUrl !== 'string') return null;
  try {
    const url = new URL(row.iconUrl, origin);
    return url.origin === origin && url.pathname === '/api/icon' ? url.href : null;
  } catch { return null; }
}

// Export edits belong to this picker, never to the Hub project or test drafts.
export function createExportModel() {
  return {entries:[],drafts:new Map(),selected:new Set(),activeId:null,query:'',source:'all',
    sourceAvailable:false,loading:false,busy:false,error:'',notice:'',result:null,loaded:false};
}

export function exportDraftFor(picker, entry) {
  let draft=picker.drafts.get(entry.id);
  if(!draft || !draft.edited) {
    draft={id:entry.id,name:text(entry.name).slice(0,80),rarity:RARITIES.includes(entry.rarity) ? entry.rarity : 12,
      ...acquisitionMetadata(entry),edited:false};
    picker.drafts.set(entry.id,draft);
  }
  return draft;
}

export function applyExportCatalog(picker, catalog) {
  const unique=new Set();
  picker.entries=(Array.isArray(catalog.entries) ? catalog.entries : []).filter(entry=>{
    if(!entry || typeof entry.id!=='string' || !/^(hub|import):.+/.test(entry.id) || unique.has(entry.id)) return false;
    unique.add(entry.id);return true;
  });
  const usable=new Set(picker.entries.filter(entry=>entry.ready).map(entry=>entry.id));
  let removed=0;
  for(const id of picker.selected) if(!usable.has(id)){picker.selected.delete(id);removed++;}
  for(const id of picker.drafts.keys()) if(!unique.has(id)) picker.drafts.delete(id);
  picker.entries.forEach(entry=>exportDraftFor(picker,entry));
  if(!unique.has(picker.activeId)) picker.activeId=picker.entries.find(entry=>entry.ready)?.id || picker.entries[0]?.id || null;
  picker.sourceAvailable=Boolean(catalog.sourceAvailable);picker.loaded=true;
  return removed;
}

export function visibleExportEntries(picker) {
  const query=picker.query.trim().toLocaleLowerCase();
  return picker.entries.filter(entry=>(picker.source==='all' || entry.id.startsWith(picker.source+':')) &&
    (!query || `${entry.name} ${entry.itemLabel || ''} ${(Array.isArray(entry.animationNames) ? entry.animationNames : []).join(' ')}`.toLocaleLowerCase().includes(query)));
}

export function toggleExportSelection(picker, id, selected) {
  const entry=picker.entries.find(row=>row.id===id);
  if(!entry?.ready) {picker.selected.delete(id);return false;}
  if(selected && !picker.selected.has(id) && picker.selected.size>=250) return false;
  if(selected) picker.selected.add(id);else picker.selected.delete(id);
  picker.activeId=id;picker.result=null;return true;
}

export function selectAllExportReady(picker) {
  const ready=picker.entries.filter(entry=>entry.ready);
  for(const entry of ready) {if(picker.selected.size>=250)break;picker.selected.add(entry.id);}
  picker.result=null;
  return ready.length>250 ? 'Selected up to 250 ready skins. Export additional skins in another ZIP.' : '';
}

export function exportReadiness(picker, sourceClient='') {
  if(picker.loading || picker.busy) return {ready:false,copy:'Keep the launcher open while this completes.'};
  if(!picker.selected.size) return {ready:false,copy:'Choose one or more ready skins to export.'};
  if(picker.selected.size>250) return {ready:false,copy:'Choose up to 250 skins for one export.'};
  if(!picker.sourceAvailable && !text(sourceClient).trim()) return {ready:false,copy:'Choose your installed ROTK folder to resolve native game assets.'};
  for(const id of picker.selected) {
    const entry=picker.entries.find(row=>row.id===id);
    if(!entry?.ready) return {ready:false,copy:entry ? skinReadiness(entry).reason : 'A selected skin is no longer available. Refresh the export list.'};
    const draft=exportDraftFor(picker,entry);
    if(!text(draft.name).trim() || draft.name.trim().length>80) return {ready:false,copy:`Give ${entry.name} an export name of 1–80 characters.`};
    if(!RARITIES.includes(draft.rarity)) return {ready:false,copy:`Choose a valid rarity for ${entry.name}.`};
    if(draft.acquisitionType && !ACQUISITION_TYPES.includes(draft.acquisitionType)) return {ready:false,copy:`Choose a valid acquisition type for ${entry.name}.`};
    if(text(draft.crateName).length>120 || text(draft.obtainedFrom).length>240) return {ready:false,copy:`Shorten the acquisition details for ${entry.name}.`};
  }
  return {ready:true,copy:'Selected textures, models and supported animations are packaged after validation.'};
}

export function exportPayload(picker, sourceClient='') {
  const valid=exportReadiness(picker,sourceClient);if(!valid.ready) throw new Error(valid.copy);
  const selections=picker.entries.filter(entry=>picker.selected.has(entry.id)).map(entry=>{
    const draft=exportDraftFor(picker,entry), metadata=acquisitionMetadata(draft);
    return {id:entry.id,name:draft.name.trim(),rarity:draft.rarity,...metadata,
      crateName:metadata.acquisitionType==='crate' ? metadata.crateName.trim() : '',obtainedFrom:metadata.obtainedFrom.trim()};
  });
  return {action:'export',...(text(sourceClient).trim() ? {sourceClient:sourceClient.trim()} : {}),selections};
}

export function safeExportIconUrl(entry, origin) {
  if(!entry?.hasIcon || typeof entry.iconUrl!=='string') return null;
  try {const url=new URL(entry.iconUrl,origin);
    return url.origin===origin && ['/api/icon','/api/export/icon'].includes(url.pathname) ? url.href : null;
  } catch {return null;}
}

export function modelSelfTests() {
  const errors = [], check = (value, message) => {if (!value) errors.push(message);};
  const model = createModel();
  model.connected = true; model.settings = {sourceClient: 'C:\\Games\\ROTK', persona: 'SkinTester', timeOfDay: 'midday', weather: 'clear'};
  const row = (key, base, ready = true) => ({key, name: key, suggestedBase: base, ready,
    preferredTexture: key+'.dds', textures: [key+'.dds'], source: 'savedProject'});
  const catalog = {token:'local-test-only', hub:{folder:'C:/HubOne', project:'C:/HubOne/project.json'},
    bases:[{key:'weapon:ak47'},{key:'weapon:ar15'}], skins:[row('One','weapon:ak47'),row('Two','weapon:ar15'),row('Draft','weapon:ak47',false)]};
  applyCatalog(model, catalog); const draft = currentDraft(model); draft.name = 'Edited name'; draft.customName = true;
  model.source = 'manual'; model.manual.name = 'Own files'; model.manual.texturePath = 'C:/Skins/own.dds'; model.manual.base = 'weapon:ar15';
  const manual = testPayload(model); check(!('hubKey' in manual) && manual.texturePath === 'C:/Skins/own.dds', 'Manual source leaked Hub fields.');
  model.source = 'hub'; check(currentDraft(model).name === 'Edited name', 'Switching source lost the Hub draft.');
  applyCatalog(model, {...catalog, skins: [...catalog.skins].reverse()}); check(currentDraft(model).name === 'Edited name', 'Refresh/reorder lost the selected draft.');
  applyFilters(model, {item:'weapon:ar15'}); check(!readiness(model).ready && model.selectedKey === null, 'Hidden filtered selection remained testable.');
  model.selectedKey = 'Two'; check(testPayload(model).hubKey === 'Two', 'Visible selection submitted the wrong Hub skin.');
  applyFilters(model, {item:'all'}); model.selectedKey = 'Draft'; check(!readiness(model).ready, 'Draft skin remained testable.');
  model.selectedKey = 'One'; applyCatalog(model, {...catalog, skins: [catalog.skins[1]]}); check(model.selectedKey === null, 'Deleted skin remained selected.');
  applyCatalog(model, {...catalog, hub:{folder:'C:/HubTwo',project:'C:/HubTwo/project.json'}});
  check(currentDraft(model).name === 'One', 'A different Hub inherited another project\'s draft.');
  check(!safeIconUrl({hasIcon:true,iconUrl:'https://example.com/icon'},'http://127.0.0.1:8768'), 'External preview URL was allowed.');
  check(!safeIconUrl({hasIcon:true,iconUrl:'javascript:alert(1)'},'http://127.0.0.1:8768'), 'Script preview URL was allowed.');
  check(!('hubKey' in testPayload(model, true)), 'Open-game action included import fields.');
  const metadataDraft=currentDraft(model);Object.assign(metadataDraft,{rarity:8,customRarity:true,acquisitionType:'crate',crateName:'Season crate',obtainedFrom:'A saved reward',customMetadata:true});
  const withMetadata=testPayload(model);check(withMetadata.rarity===8 && withMetadata.crateName==='Season crate' && withMetadata.acquisitionType==='crate', 'Per-skin metadata was absent from the import payload.');
  model.source='manual';model.manual.acquisitionType='event';model.manual.obtainedFrom='Manual event';
  check(testPayload(model).obtainedFrom==='Manual event', 'Manual acquisition metadata was lost.');
  model.source='hub';check(currentDraft(model).crateName==='Season crate', 'Changing source lost per-skin acquisition metadata.');
  check(skinReadiness({ready:false,readinessCode:'unsupported_item'}).label==='Unsupported item', 'A supported readiness code was mislabeled as unsaved.');
  check(skinReadiness({ready:true,readinessCode:'ready'}).label==='Ready to test', 'A saved ready skin has the wrong status.');
  return {passed: errors.length === 0, assertions: 16, errors};
}


export function importedEditPayload(model, iconPath='') {
  const row=selectedSkin(model), draft=currentDraft(model);
  if(!row?.importKey || !draft)throw new Error('Select an imported skin to edit.');
  const name=text(draft.name).trim();
  if(!name || name.length>80 || /[\x00-\x1f]/.test(name))throw new Error('Use a skin name of 1–80 characters.');
  if(!RARITIES.includes(draft.rarity))throw new Error('Choose a supported rarity.');
  if(typeof iconPath!=='string' || /[\r\n]/.test(iconPath) || iconPath.length>4096)throw new Error('Choose a valid icon file.');
  if(iconPath.trim() && !/\.(dds|png|jpe?g|tga)$/i.test(iconPath.trim()))throw new Error('Choose a DDS, PNG, JPG or TGA icon.');
  const metadata=acquisitionMetadata(draft);
  if(metadata.acquisitionType!=='crate')metadata.crateName='';
  return {action:'updateImported',importKey:row.importKey,name,rarity:draft.rarity,...metadata,iconPath:iconPath.trim()};
}
