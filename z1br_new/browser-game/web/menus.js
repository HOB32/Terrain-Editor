const $=id=>document.getElementById(id);
let screen='title',requested=false;
export function showScreen(next){
 screen=next;document.body.dataset.screen=next;
 $('front-screen').hidden=['deploy','pause','playing'].includes(next);
 for(const name of ['title','main','settings','loading'])$(name+'-screen').hidden=next!==name;
 $('panel').hidden=!['deploy','pause'].includes(next);
 $('panel-title').textContent=next==='pause'?'PAUSED':'DEPLOY';
 $('session-description').textContent=next==='pause'?'Resume your session or choose a new deployment location.':'Choose your deployment location.';
 if(next!=='playing'&&document.pointerLockElement)document.exitPointerLock();
}
$('start-menu').onclick=()=>showScreen('main');
$('open-play').onclick=()=>{requested=true;showScreen($('play').disabled?'loading':'deploy');};
$('open-settings').onclick=()=>showScreen('settings');
$('settings-back').onclick=()=>showScreen('main');
$('back-title').onclick=()=>showScreen('title');
for(const id of ['return-menu','loading-back'])$(id).onclick=()=>{requested=false;showScreen('main');};
window.addEventListener('browser-pause',()=>{if(screen==='playing')showScreen('pause');});
window.addEventListener('browser-ready',()=>{if(requested&&screen==='loading')showScreen('deploy');});
window.addEventListener('browser-loading',()=>{if(['deploy','pause'].includes(screen)){requested=true;showScreen('loading');}});
document.addEventListener('pointerlockchange',()=>{if(document.pointerLockElement)showScreen('playing');else if(screen==='playing')showScreen('pause');});
setInterval(()=>{const w=window.browserLab?.world.state;$('loading-detail').textContent=w?`${w.chunks} terrain sections · ${w.instances.toLocaleString()} objects · ${w.pending} requests remaining`:$('status').textContent;},500);
showScreen('title');
