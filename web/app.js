'use strict';
const paths = {
  home:'M3 10.5 12 3l9 7.5M5 9v11h5v-6h4v6h5V9',
  agents:'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M16 4a4 4 0 0 1 0 8M22 21v-2a4 4 0 0 0-3-3.87M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',
  bell:'M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4',
  system:'M3 4h18v12H3zM8 21h8M12 16v5M7 10h2l2-3 2 6 2-3h2',
  settings:'M9 3h6l1 3 3 1 2 5-2 5-3 1-1 3H9l-1-3-3-1-2-5 2-5 3-1zM15 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  herdr:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
  spark:'m12 2 2.7 7.3L22 12l-7.3 2.7L12 22l-2.7-7.3L2 12l7.3-2.7z',
  code:'m8 6-6 6 6 6M16 6l6 6-6 6M14 3l-4 18',
  terminal:'M3 4h18v16H3zM7 9l3 3-3 3M13 15h4',
  editor:'m16 3 5 2v14l-5 2-12-9zM16 3v18M4 5l12 7L4 19',
  folder:'M3 6h7l2 2h9v12H3zM3 6V4h7l2 2',
  record:'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0M12 8a4 4 0 1 1-4 4M12 8V3M8 12l-4 3M12 16l4 4',
  chip:'M6 6h12v12H6zM9 9h6v6H9zM9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4',
  arrow:'M6 18 18 6M6 6h12v12',
  chevron:'m9 5 7 7-7 7',
  back:'m15 5-7 7 7 7',
  up:'m5 15 7-7 7 7',
  down:'m5 9 7 7 7-7',
  check:'m5 12 4 4L19 6',
  expand:'M8 3H3v5M16 3h5v5M3 16v5h5M21 16v5h-5',
  wifi:'M2 8a16 16 0 0 1 20 0M5 12a11 11 0 0 1 14 0M8 16a6 6 0 0 1 8 0M12 20h.01',
  play:'m8 4 12 8-12 8z',
  refresh:'M20 8a8 8 0 1 0 0 8M20 3v5h-5',
  moon:'M20 15a8 8 0 0 1-11-11A9 9 0 1 0 20 15',
  close:'m6 6 12 12M6 18 18 6',
};
const icon = (name) => `<svg viewBox="0 0 24 24" aria-hidden="true"><path d="${paths[name] || paths.terminal}"/></svg>`;
const brandIds={herdr:'herdr',hermes:'hermes',codex:'codex',terminal:'terminal',claude:'claude',opencode:'opencode',chrome:'chrome',downloads:'downloads',vscode:'vscode',project:'project',obs:'obs',ollama:'ollama','claude-code':'claude'};
const brand=(id)=>icon(({hermes:"spark",codex:"code",vscode:"code",project:"folder",downloads:"folder",ollama:"chip",obs:"record",chrome:"system"})[id]||"terminal");
const intent=(f)=>({view:'View sessions',folder:'Open folder',workspace:'Open workspace'})[f.kind]||'Open app';
const esc = (v) => String(v ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const $ = (s) => document.querySelector(s);
const labels = {working:'Working',blocked:'Needs attention',done:'Done',idle:'Idle',unknown:'No status',disconnected:'Disconnected',error:'Error'};
const colors = {codex:'green',hermes:'purple','claude-code':'orange',opencode:'blue'};
const glyphs = {codex:'code',hermes:'spark','claude-code':'spark',opencode:'terminal'};
const navs = {home:['home','Home'],agents:['agents','Agents'],notices:['bell','Alerts'],system:['system','System']};
let live = {connected:false,sessions:[],counts:{},favorites:[],notices:[],machines:[],stats:{}};
let mode='live', route='home', filter='all', machine='all', page=0, selected=null, detail=null, settingsDraft=null, socket=null, toastTimer=null, rendered='', lastMessage=0, retry=0, demoStep=0;
let pending = new Set(), retryRequest=null,previewDense=true,homeOffset=0;
const demoFavorites = [
  ['herdr','Herdr','Your agent hub','herdr','orange','app'],['hermes','Hermes','Open your assistant','spark','purple','app'],['codex','Codex','Sessions & activity','code','green','view'],['terminal','Ghostty','Open Ghostty','terminal','blue','app'],['vscode','VS Code','Desk Deck workspace','editor','blue','workspace'],['project','Project','Desk Deck files','folder','yellow','folder'],['obs','OBS Studio','Your recording studio','record','pink','app'],['ollama','Ollama','Models on your Mac','chip','neutral','app'],
['claude','Claude','Open Claude','claude','orange','app'],['opencode','OpenCode','Open OpenCode','opencode','neutral','app'],['chrome','Chrome','Open browser','chrome','blue','app'],['downloads','Downloads','Downloaded files','folder','blue','folder'],
].map(([id,label,subtitle,icon,color,kind])=>({id,label,subtitle,icon,color,kind,target:id}));
function createDemo(){
  const now=Date.now()/1000;
  const sessions=[
    ['demo/t1','Hermes','hermes','blocked','Hermes host','Review deployment plan','Example project / Release plan',7],
    ['demo/t2','Codex','codex','working','Mac','Building Desk Deck','Desktop / Desk Deck',12],
    ['demo/t3','Claude','claude-code','working','homelab','Checking services','Infrastructure / Homelab',4],
    ['demo/t4','Hermes','hermes','done','Hermes host','Documentation update','Example project / Docs',18],
    ['demo/t5','Codex','codex','idle','Mac','Website review','Development / Website',9],
    ['demo/t6','Claude','claude-code','error','homelab','Test needs review','Infrastructure / Diagnostics',3],
  ].map(([id,name,agent,state,machine,title,where,turn])=>({id,address:id,name,agent,state,machine,title,where,turn,is_agent:true,cwd:'/proyectos/ejemplo',provider:'demo',status_ms:(now-134)*1000,capabilities:['focus']}));
  return {source:'demo',connected:true,sessions,counts:{},favorites:structuredClone(demoFavorites),notices:[{id:'demo-notice-1',session_id:'demo/t1',title:'Hermes needs your reply',agent:'Hermes',state:'blocked',machine:'Hermes host',created:now-45,seen:false},{id:'demo-notice-2',session_id:'demo/t4',title:'Documentation update finished',agent:'Hermes',state:'done',machine:'Hermes host',created:now-180,seen:false}],machines:[{name:'Mac',state:'connected'},{name:'homelab',state:'connected'},{name:'Hermes host',state:'connected'}],stats:{cpu:24,ram:43,ram_used_gb:27.5,ram_total_gb:64},last_update:now,server_time:now,uptime:245};
}
let demo=createDemo();
function data(){
  const d=mode==='demo'?demo:live;
  d.counts={total:d.sessions.filter(a=>a.is_agent).length};
  for(const k of Object.keys(labels))d.counts[k]=d.sessions.filter(a=>a.is_agent&&a.state===k).length;
  return d;
}
function stateBadge(state){return `<span class="state ${esc(state)}"><i class="state-dot"></i>${esc(labels[state]||labels.unknown)}</span>`;}
function shortState(state){return ({blocked:'Needs you',working:'Working',done:'Done',idle:'Idle',error:'Error',unknown:'No status',disconnected:'Offline'})[state]||'No status';}
function attention(d){return d.connected ? (d.counts.blocked||0)+(d.counts.error||0) : 0;}
function groups(d){
  if(d.notice_groups)return d.notice_groups;
  const result=new Map();
  for(const n of d.notices){if(!result.has(n.session_id))result.set(n.session_id,{...n,through:n.id,count:0,unread:0});const g=result.get(n.session_id);g.count++;if(!n.seen)g.unread++;}
  return [...result.values()].sort((a,b)=>Number(!a.unread)-Number(!b.unread)||b.created-a.created);
}
function relative(t){if(!t)return '—';const sec=Math.max(0,Math.floor(Date.now()/1000-t));return sec<60?'now':sec<3600?`${Math.floor(sec/60)} min ago`:`${Math.floor(sec/3600)} h ago`;}
function setRoute(next){route=next;rendered='';if(next!=='detail'){selected=null;detail=null;}if(next==='settings')settingsDraft=structuredClone(data().favorites);render();}
function setMode(next){mode=next;selected=null;detail=null;page=0;filter='all';machine='all';setRoute('home');}
function render(){
  const d=data();$('#deck').classList.toggle('more-space',previewDense);$('#density-toggle').textContent=previewDense?'More space':'Standard';
  $('#live-mode').classList.toggle('active',mode==='live');$('#demo-mode').classList.toggle('active',mode==='demo');
  const pill=$('#source-pill');pill.textContent=mode==='demo'?'DEMO':d.connected?'HERDR LIVE':'OFFLINE';pill.className=`source-pill ${mode==='demo'?'demo':d.connected?'':'offline'}`;
  $('#preview-caption').textContent=mode==='demo'?'Demo · sample data and simulated actions.':d.connected?`Connected to Herdr · ${d.counts.total} agents · ${d.machines.filter(m=>m.state==='connected').length} machines${d.device?.connected?' · CrowPanel USB':''}`:'Connecting to the local Mac service…';
  for(const [key,[glyph,label]] of Object.entries(navs)){
    const el=$(`.deck-nav [data-nav="${key}"]`);
    const count=key==='notices'?groups(d).filter(n=>n.unread).length:key==='agents'?attention(d):0;
    el.innerHTML=`${icon(glyph)}<span>${label}</span>${count?`<b class="nav-count">${count}</b>`:''}`;
    el.classList.toggle('active',route===key||(route==='detail'&&key==='agents'));
  }
  if(route==='settings'&&rendered==='settings')return;
  const signature=JSON.stringify([route,mode,previewDense,homeOffset,d.connected,filter,stateFilter,machine,page,selected,route==='home'?[d.favorites,d.counts,d.stats]:route==='system'?[d.stats,d.machines,Math.floor(d.uptime/60)]:route==='notices'?groups(d):route==='detail'?[d.sessions.find(a=>a.id===selected),detail]:d.sessions]);
  if(signature===rendered)return;
  const scroll=$('.notices-list')?.scrollTop||0;
  rendered=signature;
  $('#content').innerHTML=route==='home'?home(d):route==='agents'?agents(d):route==='detail'?session(d):route==='notices'?notices(d):route==='system'?system(d):settings(d);
  if(route==='settings')rendered='settings';
  if(route==='notices'&&$('.notices-list'))$('.notices-list').scrollTop=scroll;
}
function home(d){return `<div class="intro"><div><h1>Launchpad</h1><p>CPU ${Math.round(d.stats.cpu||0)}% · RAM ${Math.round(d.stats.ram||0)}%</p>${!previewDense?`<button class="home-more" id="home-more">${homeOffset?'First apps':'More apps'}</button>`:''}</div><div class="intro-stats"><button class="working" data-show-state="working"><b>${d.counts.working||0}</b><small>Working</small></button><button class="attention" data-show-state="blocked"><b>${attention(d)}</b><small>Needs you</small></button><button data-show-state="all"><b>${d.counts.total||0}</b><small>Agents</small></button></div></div><div class="favorites">${(d.favorites.length?d.favorites:demoFavorites).slice(previewDense?0:homeOffset,previewDense?12:homeOffset+8).map(f=>`<button class="favorite" data-favorite="${esc(f.id)}" aria-label="${esc(f.label)}: ${intent(f)}"><span class="tile-icon">${brand(f.id)}</span><span class="tile-arrow">${icon('chevron')}</span><strong>${esc(f.label)}</strong><small>${intent(f)}</small></button>`).join('')}</div>`;}
let stateFilter='recent';
function filtered(d){return d.sessions.filter(a=>a.is_agent&&(filter==='all'||a.agent===filter)&&(machine==='all'||a.machine===machine)&&(!stateFilter||stateFilter==='all'||(stateFilter==='recent'?(a.recent!==false):(stateFilter==='blocked'?['blocked','error'].includes(a.state):a.state===stateFilter))));}
function pager(count,pages,unit='sessions'){return `<div class="list-footer"><span>${count} ${unit}${route==='agents'&&stateFilter==='recent'?' · 24h, active or unknown age':''}</span><div class="pagination"><button id="prev-page" ${page===0?'disabled':''} aria-label="Previous page">${icon('back')}</button><span>${page+1} / ${pages}</span><button id="next-page" ${page+1>=pages?'disabled':''} aria-label="Next page">${icon('chevron')}</button></div></div>`;}
function agents(d){
  const list=filtered(d),perPage=previewDense?6:4,pages=Math.max(1,Math.ceil(list.length/perPage));page=Math.min(page,pages-1);
  return `<div class="page-heading agent-heading"><h1>Agents</h1><select id="tool-filter" aria-label="Filter by tool">${[['all','All tools'],['codex','Codex'],['hermes','Hermes'],['claude-code','Claude']].map(([id,label])=>`<option value="${id}" ${filter===id?'selected':''}>${label}</option>`).join('')}</select><select aria-label="Filter by machine" id="machine-filter"><option value="all">All machines</option>${[...new Set(d.sessions.filter(a=>a.is_agent).map(a=>a.machine))].map(m=>`<option ${machine===m?'selected':''} value="${esc(m)}">${esc(m)}</option>`).join('')}</select></div><div class="activity-filters">${[['working','Working'],['blocked','Needs you'],['recent','Recent'],['all','All']].map(([id,label])=>`<button class="filter ${stateFilter===id?'active':''}" data-activity="${id}">${label}</button>`).join('')}</div>${list.length?`<div class="agent-grid">${list.slice(page*perPage,page*perPage+perPage).map(a=>`<button class="agent-card" data-session="${esc(a.id)}" aria-label="${esc(a.name)} · ${esc(a.title)} · ${esc(a.machine)}">${brand(a.agent)}<strong class="task-title">${esc(a.title)}</strong><span class="session-meta">${esc(a.name)} · ${esc(a.machine)}</span><span class="state ${esc(a.state)}">${esc(shortState(a.state))}</span></button>`).join('')}</div>`:`<div class="empty"><strong>${d.connected?'No matching sessions':'Waiting for Herdr'}</strong><p>${d.connected?'Try another filter, or choose All for history.':'Sessions will return when your Mac reconnects.'}</p></div>`}${pager(list.length,pages)}${mode==='demo'?`<div class="demo-controls"><button class="text-button" id="demo-event">${icon('play')}Simulate event</button><button class="text-button" id="demo-offline">${icon('wifi')}${d.connected?'Disconnect':'Reconnect'}</button></div>`:''}`;
}
function session(d){
  const current=d.sessions.find(a=>a.id===selected);
  if(!current)return `<div class="empty"><strong>This session is no longer available</strong><button class="secondary" data-nav="agents">Back to Agents</button></div>`;
  const a=detail?.id===selected?{...current,...detail,state:current.state}:current;
  return `<div class="detail-heading"><button class="back" data-back-agents aria-label="Back to Agents">${icon('back')}</button>${brand(a.agent)}<div><h1>${esc(a.name)} <span>/ ${esc(a.machine)}</span></h1><p>${esc(a.id)}</p></div></div><div class="detail-panel"><div class="detail-main"><h2>${esc(a.title)}</h2>${stateBadge(a.state)}<p>${esc(a.where)}</p></div><div class="detail-facts"><div><small>MACHINE</small><b>${esc(a.machine)}</b></div><div><small>PROJECT</small><b title="${esc(a.cwd)}">${esc(a.cwd?.split('/').filter(Boolean).pop()||'Not available')}</b></div><div><small>REPORTED TURN</small><b>${a.turn||'0'}</b></div></div></div><div class="detail-actions"><button class="primary" id="focus-session" ${!d.connected||pending.has('focus')?'disabled':''}>${pending.has('focus')?'Opening…':'Open on Mac'} ${icon('chevron')}</button><span>${mode==='demo'?'Simulated action':d.connected?'Opens this session in Herdr':'Waiting for Herdr to reconnect'}</span></div>`;
}
function notices(d){const list=groups(d),pages=Math.max(1,Math.ceil(list.length/3));page=Math.min(page,pages-1);return `<div class="page-heading"><h1>Alerts</h1><span class="support">${list.filter(n=>n.unread).length} unread groups${mode==='demo'?' · Samples':''}</span></div>${list.length?`<div class="notices-list">${list.slice(page*3,page*3+3).map(n=>`<div class="notice ${n.unread?'':'seen'}"><button class="notice-copy" data-session="${esc(n.session_id)}">${brand(({Codex:'codex',Hermes:'hermes',Claude:'claude-code'})[n.agent])}<strong>${esc(n.title)}</strong><span class="notice-time">${esc(n.time_label||new Date(n.created*1000).toLocaleString('en-US',{month:'short',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}))}</span><p>${esc(n.agent)} · ${esc(n.machine)} · ${esc(shortState(n.state))}</p><span class="event-count">${n.count} ${n.count===1?'event':'events'} · ${n.unread} unread</span></button><button class="read-group" data-seen="${esc(n.through)}" ${!n.unread?'disabled':''} aria-label="Mark displayed group as read">Read</button></div>`).join('')}</div>${pager(list.length,pages,'groups')}`:`<div class="empty"><strong>All clear</strong><p>Completed work and requests for attention appear here.</p>${mode==='live'?'<button class="text-button" id="try-demo">See examples in Demo →</button>':''}</div>`}`;}
function system(d){return `<div class="page-heading"><h1>Your desk, at a glance</h1><span class="support">${mode==='demo'?'Sample readings':'This Mac · live readings'}</span></div><div class="system-grid"><div class="metric"><p class="eyebrow">PROCESSOR <span>MAC</span></p><strong>${Math.round(d.stats.cpu??0)}<small> %</small></strong><div class="meter"><i style="width:${Math.min(100,d.stats.cpu||0)}%"></i></div></div><div class="metric"><p class="eyebrow">MEMORY <span>RAM</span></p><strong>${Math.round(d.stats.ram??0)}<small> %</small></strong><p>${d.stats.ram_used_gb??'—'} of ${d.stats.ram_total_gb??'—'} GB</p></div><div class="metric"><p class="eyebrow">CONNECTED AGENTS</p><strong>${d.connected?d.counts.total:'—'}<small> sessions</small></strong><p>${d.connected?'Available through Herdr':'Waiting for connection'}</p></div><div class="metric"><p class="eyebrow">DECK SERVICE</p><strong style="font-size:23px;color:var(--green)">${mode==='demo'?'Demo':'Online'}</strong><p>${mode==='demo'?'Controls do not execute real actions':`Running for ${Math.floor((d.uptime||0)/60)} min · interface on Mac`}</p></div></div><div class="machines">${d.machines.map(m=>`<span class="${m.state==='connected'?'connected':''}"><i class="state-dot"></i>${esc(m.name)}</span>`).join('')}<span style="margin-left:auto;color:#738187">${mode==='demo'?'SAMPLE':'HERDR ON MAC'}</span></div>`;}
function settings(d){return `<div class="page-heading"><h1>Make it yours</h1><span class="support">Shortcut names and order${mode==='demo'?' · Sample':''}</span></div><div class="settings-list">${(settingsDraft||d.favorites).map((f,i)=>`<div class="setting-row"><span class="setting-index">${String(i+1).padStart(2,'0')}</span><span class="agent-mark ${esc(f.color)}">${brand(f.id)}</span><input aria-label="Name for ${esc(f.id)}" data-label="${esc(f.id)}" value="${esc(f.label)}" maxlength="24"><small>${esc(f.subtitle)}</small><button class="icon-button" data-move="${i}" data-direction="-1" ${i===0?'disabled':''} aria-label="Move up ${esc(f.label)}">${icon('up')}</button><button class="icon-button" data-move="${i}" data-direction="1" ${i===(settingsDraft||d.favorites).length-1?'disabled':''} aria-label="Move down ${esc(f.label)}">${icon('down')}</button></div>`).join('')}</div><div class="settings-footer"><p>Changes are saved on this Mac.</p><button class="primary" id="save-settings">${icon('check')}Save shortcuts</button></div>`;}
function toast(message,error=false){const el=$('#toast');el.textContent=message;el.className=`toast show ${error?'error':''}`;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el.classList.remove('show'),3700);}
async function api(path,method='GET',body,signal){
  const response=await fetch(path,{method,signal,headers:{'Content-Type':'application/json','X-Deck-Token':$('meta[name="deck-token"]').content},...(body?{body:JSON.stringify(body)}:{})});
  const result=await response.json();if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:'The action could not be completed');return result;
}
async function action(kind,target,reuse=null){
  if(mode==='demo'){toast(kind==='focus'?'Demo · this would open the session in Herdr.':'Demo · application launch simulated.');return;}
  const key=kind==='focus'?'focus':target;if(pending.has(key))return;
  pending.add(key);retryRequest=null;$('#retry-action').hidden=true;toast('Opening… waiting for your Mac');rendered='';render();
  const request=reuse||{request_id:crypto.randomUUID(),kind,target};
  const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),12000);
  try{const result=await api('/api/action','POST',request,controller.signal);toast(result.message,!result.ok);}
  catch(e){retryRequest=request;$('#retry-action').hidden=false;toast(e.name==='AbortError'?'No reply yet. Check your Mac or retry the same request.':e.message,true);}
  finally{clearTimeout(timeout);pending.delete(key);rendered='';render();}
}
async function selectSession(id){selected=id;detail=null;route='detail';rendered='';render();await refreshDetail();}
async function refreshDetail(){
  const id=selected;if(!id)return;
  if(mode==='demo'){detail=demo.sessions.find(a=>a.id===id);render();return;}
  try{const result=await api(`/api/session?id=${encodeURIComponent(id)}`);if(selected===id&&route==='detail'){detail=result;render();}}
  catch(e){toast(e.message,true);}
}
function simulateEvent(){
  const a=demo.sessions[1];const states=['blocked','done','working'];a.state=states[demoStep++%states.length];a.status_ms=Date.now();a.turn+=1;
  if(a.state!=='working')demo.notices.unshift({id:`demo-event-${demoStep}`,session_id:a.id,title:a.title,agent:a.name,state:a.state,machine:a.machine,created:Date.now()/1000,seen:false});
  render();toast(`Sample: Codex ${labels[a.state].toLowerCase()}.`);
}
document.addEventListener('click',async(e)=>{
  const b=e.target.closest('button');if(!b||b.disabled)return;
  if(b.dataset.nav){stateFilter='recent';page=0;setRoute(b.dataset.nav);}
  else if(b.id==='live-mode')setMode('live');
  else if(b.id==='demo-mode'||b.id==='try-demo')setMode('demo');
  else if(b.id==='density-toggle'){previewDense=!previewDense;page=0;homeOffset=0;rendered='';render();}
  else if(b.id==='home-more'){homeOffset=homeOffset?0:8;render();}
  else if(b.id==='frame-toggle')document.body.classList.toggle('screen-only');
  else if(b.id==='settings-button')setRoute('settings');
  else if(b.dataset.favorite){const f=data().favorites.find(f=>f.id===b.dataset.favorite);if(!f)return;if(f.kind==='view'){filter=f.target||f.id;stateFilter='all';page=0;setRoute('agents');}else await action('launch',f.id);}
  else if(b.dataset.filter){filter=b.dataset.filter;page=0;render();}
  else if(b.dataset.activity){stateFilter=b.dataset.activity;page=0;render();}
  else if(b.dataset.showState){filter='all';machine='all';stateFilter=b.dataset.showState;page=0;setRoute('agents');}
  else if(b.id==='clear-state'){stateFilter=null;page=0;rendered='';render();}
  else if(b.dataset.session)await selectSession(b.dataset.session);
  else if(b.hasAttribute('data-back-agents')){route='agents';selected=null;detail=null;rendered='';render();}
  else if(b.id==='prev-page'){page--;render();}
  else if(b.id==='next-page'){page++;render();}
  else if(b.id==='retry-action'&&retryRequest)await action(retryRequest.kind,retryRequest.target,retryRequest);
  else if(b.id==='focus-session')await action('focus',selected);
  else if(b.id==='refresh-session')await refreshDetail();
  else if(b.dataset.seen){if(mode==='demo'){const anchor=demo.notices.findIndex(n=>n.id===b.dataset.seen),session=demo.notices[anchor].session_id;demo.notices.forEach((n,i)=>{if(i>=anchor&&n.session_id===session)n.seen=true;});render();}else await action('seen_group',b.dataset.seen);}
  else if(b.id==='demo-event')simulateEvent();
  else if(b.id==='demo-offline'){
    demo.connected=!demo.connected;
    for(const a of demo.sessions){if(!demo.connected){a.before=a.state;a.state='disconnected';}else a.state=a.before||'idle';}
    render();toast(demo.connected?'Demo · connection restored.':'Demo · connection lost.');
  }
  else if(b.dataset.move){const i=Number(b.dataset.move),j=i+Number(b.dataset.direction);[settingsDraft[i],settingsDraft[j]]=[settingsDraft[j],settingsDraft[i]];rendered='';render();}
  else if(b.id==='save-settings'){
    if(mode==='demo'){demo.favorites=structuredClone(settingsDraft);toast('Demo · shortcuts updated.');setRoute('home');return;}
    b.disabled=true;
    try{await api('/api/favorites','PUT',{ids:settingsDraft.map(f=>f.id),labels:Object.fromEntries(settingsDraft.map(f=>[f.id,f.label]))});toast('Shortcuts saved.');live=await api('/api/state');setRoute('home');}catch(e){toast(e.message,true);b.disabled=false;}
  }
});
document.addEventListener('change',e=>{if(e.target.id==='machine-filter'){machine=e.target.value;page=0;render();}else if(e.target.id==='tool-filter'){filter=e.target.value;page=0;render();}});
document.addEventListener('input',e=>{if(e.target.dataset.label){const f=settingsDraft.find(f=>f.id===e.target.dataset.label);if(f)f.label=e.target.value;}});
function connect(){
  const ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws`);socket=ws;
  ws.onopen=()=>{retry=0;ws.send(JSON.stringify({token:$('meta[name="deck-token"]').content}));};
  ws.onmessage=e=>{live=JSON.parse(e.data);lastMessage=Date.now();render();};
  ws.onclose=(event)=>{if(event.code===1008){location.reload();return;}live.connected=false;render();setTimeout(connect,Math.min(12000,1000*2**retry++));};
  ws.onerror=()=>ws.close();
}
$('#frame-toggle').innerHTML=icon('expand');$('#settings-button').innerHTML=icon('settings');
if(new URLSearchParams(location.search).get('mode')==='demo')mode='demo';
if(new URLSearchParams(location.search).has('screen'))document.body.classList.add('screen-only');
render();connect();
setInterval(()=>{
  $('#clock').textContent=new Date().toLocaleTimeString('en-GB',{hour:'2-digit',minute:'2-digit',hour12:false});
  if(mode==='live'&&lastMessage&&Date.now()-lastMessage>10000){live.connected=false;render();}
},1000);
