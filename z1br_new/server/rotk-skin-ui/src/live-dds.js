/* Isolated native DDS workflow; the existing launcher still owns game launch. */
(()=>{
  const host=document.getElementById('settings-dialog')?.querySelector('.workspace-tools');
  if(!host)return;
  const panel=document.createElement('section');panel.className='field';
  panel.innerHTML='<strong>Live DDS preview</strong><p class="field-help">Choose the native DDS used by your test skin, enable preview, then open the game once. Keep saving the DDS to preview colours or animation atlas pixels. Preserve its dimensions, format and mip count. Models and animation XML still need a new test launch.</p><p class="field-help">Preview changes stay in the running test. Reimport the edited skin to update your saved test library.</p><div style="display:flex;gap:8px;margin:10px 0"><input id="live-dds-path" class="input" style="flex:1;min-width:0" placeholder="Choose a native .dds file" aria-label="Live DDS path"><button id="live-dds-browse" class="btn btn-outline">Choose DDS</button></div><div style="display:flex;gap:8px"><button id="live-dds-enable" class="btn btn-primary">Enable live preview</button><button id="live-dds-disable" class="btn btn-outline">Disable</button></div><p id="live-dds-status" class="field-help" role="status">Checking live preview...</p>';
  host.before(panel);
  const input=panel.querySelector('input'),message=panel.querySelector('[role="status"]');
  let token='',busy=false,picking=null,pathFocused=false,pathDirty=false;
  input.addEventListener('input',()=>pathDirty=true);
  input.addEventListener('focus',()=>pathFocused=true);input.addEventListener('blur',()=>pathFocused=false);
  async function request(options){
    const response=await fetch('/api/live-dds',{cache:'no-store',...options});
    const value=await response.json();if(!response.ok)throw Error(value.error||'Live preview could not update.');return value;
  }
  function render(value){message.textContent=value.message;if(!pathFocused&&!busy&&!pathDirty)input.value=value.path||'';}
  async function refresh(){
    if(document.visibilityState==='hidden'||busy)return;
    try{const value=await request();token=value.token||token;render(value);}catch(error){message.textContent=error.message;}
  }
  async function change(enabled){
    if(busy)return;busy=true;
    try{if(!token){const response=await fetch('/api/health');token=(await response.json()).token;}
      const result=await request({method:'POST',headers:{'Content-Type':'application/json','X-SkinLab-Token':token},body:JSON.stringify({enabled,path:input.value})});
      pathDirty=false;render(result);
    }catch(error){message.textContent=error.message;}finally{busy=false;}
  }
  panel.querySelector('#live-dds-enable').addEventListener('click',()=>void change(true));
  panel.querySelector('#live-dds-disable').addEventListener('click',()=>void change(false));
  panel.querySelector('#live-dds-browse').addEventListener('click',()=>{
    if(!window.chrome?.webview){message.textContent='Paste the full DDS path above.';input.focus();return;}
    if(picking)return;picking='live-dds-'+crypto.randomUUID();
    window.chrome.webview.postMessage({id:picking,action:'chooseTexture',current:input.value});
  });
  window.chrome?.webview?.addEventListener('message',event=>{
    const value=event.data;if(value?.id!==picking||value?.type!=='native-result')return;picking=null;
    if(value.error)message.textContent=value.error;else if(value.result?.path){input.value=value.result.path;pathDirty=true;}
  });
  void refresh();setInterval(()=>void refresh(),1500);
})();
