const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { JSDOM } = require('jsdom');

const html = fs.readFileSync('web/index.html', 'utf8');
const js = fs.readFileSync('web/app.js', 'utf8');

function setup(injectTitle=false) {
  const dom = new JSDOM(html, { url:'http://127.0.0.1:8790/?mode=demo', runScripts:'outside-only' });
  const w=dom.window, calls=[];
  w.structuredClone=structuredClone;
  w.WebSocket=class { constructor(){w.deckSocket=this;} send(){} };
  w.fetch=async(url,options)=>{calls.push({url,options});return {ok:true,json:async()=>({ok:true,message:'Aceptado'})};};
  w.eval(injectTitle?js.replace('Review deployment plan','<img src=x onerror=alert(1)>'):js);
  const click=(selector)=>{const el=w.document.querySelector(selector);assert.ok(el,selector);el.click();};
  return {dom,w,calls,click,doc:w.document};
}

function chooseTool(doc,w,value){const el=doc.querySelector('#tool-filter');assert.ok(el);el.value=value;el.dispatchEvent(new w.Event('change',{bubbles:true}));}

test('home renders twelve complete touch targets and four navigation choices',()=>{
  const {dom,doc}=setup();
  assert.equal(doc.querySelectorAll('.favorite').length,12);
  assert.equal(doc.querySelectorAll('.deck-nav button').length,4);
  assert.equal(doc.querySelector('#source-pill').textContent,'DEMO');
  for(const button of doc.querySelectorAll('.favorite'))assert.ok(button.getAttribute('aria-label'));
  dom.window.close();
});

test('demo actions never execute Mac commands; details keep the selected identity',async()=>{
  const {dom,click,calls,doc}=setup();
  click('[data-favorite="herdr"]');
  click('.deck-nav [data-nav="agents"]');
  click('[data-session="demo/t1"]');
  assert.match(doc.querySelector('.detail-heading').textContent,/Hermes host/);
  click('#focus-session');
  await Promise.resolve();
  assert.equal(calls.length,0);
  assert.match(doc.querySelector('#toast').textContent,/Demo/);
  dom.window.close();
});

test('tool filters, state filters and pagination return to the complete list',()=>{
  const {dom,click,doc}=setup();
  click('[data-show-state="blocked"]');
  assert.equal(doc.querySelectorAll('.agent-card').length,2);
  click('[data-activity="all"]');
  chooseTool(doc,dom.window,'all');
  assert.equal(doc.querySelectorAll('.agent-card').length,6);
  chooseTool(doc,dom.window,'hermes');
  assert.equal(doc.querySelectorAll('.agent-card').length,2);
  assert.match(doc.querySelector('.agent-card').textContent,/Hermes/);
  dom.window.close();
});

test('link loss disables session commands and reconnect restores them',()=>{
  const {dom,click,doc}=setup();
  click('.deck-nav [data-nav="agents"]');
  click('#demo-offline');
  click('[data-session="demo/t1"]');
  assert.equal(doc.querySelector('#focus-session').disabled,true);
  assert.match(doc.querySelector('.detail-panel').textContent,/Disconnected/);
  click('[data-back-agents]');
  click('#demo-offline');
  click('[data-session="demo/t1"]');
  assert.equal(doc.querySelector('#focus-session').disabled,false);
  dom.window.close();
});

test('a reported event updates the selected agent and adds an unread notice',()=>{
  const {dom,click,doc}=setup();
  click('.deck-nav [data-nav="agents"]');
  click('#demo-event');
  assert.match(doc.querySelector('[data-session="demo/t2"]').textContent,/Needs you/);
  click('.deck-nav [data-nav="notices"]');
  assert.equal(doc.querySelectorAll('.notice').length,3);
  click('[data-seen="demo-event-1"]');
  assert.equal(doc.querySelectorAll('.notice:not(.seen)').length,2);
  dom.window.close();
});

test('favorite order and labels can change in demo without touching live settings',()=>{
  const {dom,click,doc,w,calls}=setup();
  click('#settings-button');
  const input=doc.querySelector('[data-label="hermes"]');
  input.value='Mi Hermes';input.dispatchEvent(new w.Event('input',{bubbles:true}));
  click('[data-move="1"][data-direction="-1"]');
  click('#save-settings');
  assert.equal(doc.querySelector('.favorite strong').textContent,'Mi Hermes');
  assert.equal(calls.length,0);
  dom.window.close();
});

test('titles from tools are rendered as text, never markup',()=>{
  const {dom,doc,click}=setup(true);
  click('.deck-nav [data-nav="agents"]');
  assert.equal(doc.querySelectorAll('.agent-card img[src="x"]').length,0);
  assert.ok([...doc.querySelectorAll('.agent-card img')].every(i=>i.getAttribute('src').startsWith('/assets/brands/')));
  assert.match(doc.querySelector('.agent-card').textContent,/<img/);
  dom.window.close();
});


test('grouped demo events keep a single card and read only the displayed group',()=>{
  const {dom,click,doc}=setup();
  click('.deck-nav [data-nav="agents"]');
  click('#demo-event'); click('#demo-event');
  click('.deck-nav [data-nav="notices"]');
  assert.equal(doc.querySelectorAll('.notice').length,3);
  assert.match(doc.querySelector('.notice').textContent,/2 events/);
  assert.match(doc.querySelector('.deck-nav [data-nav="notices"]').textContent,/3/);
  click('[data-seen="demo-event-2"]');
  assert.equal(doc.querySelectorAll('.notice:not(.seen)').length,2);
  assert.match(doc.querySelector('.deck-nav [data-nav="notices"]').textContent,/2/);
  dom.window.close();
});

test('home counters reset machine/tool filters and attention includes errors',()=>{
  const {dom,click,doc}=setup();
  click('[data-show-state="working"]');
  assert.equal(doc.querySelectorAll('.agent-card').length,2);
  chooseTool(doc,dom.window,'hermes');
  assert.equal(doc.querySelectorAll('.agent-card').length,0);
  click('.deck-nav [data-nav="home"]');
  click('[data-show-state="blocked"]');
  assert.equal(doc.querySelectorAll('.agent-card').length,2);
  click('.deck-nav [data-nav="home"]');
  click('[data-show-state="all"]');
  assert.equal(doc.querySelectorAll('.agent-card').length,6);
  dom.window.close();
});


test('an interrupted action retries its original request ID',async()=>{
  const {dom,click,w,doc}=setup();
  const requests=[];
  try {
  w.fetch=async(url,options)=>{requests.push(JSON.parse(options.body));if(requests.length===1)throw new Error('Connection interrupted');return {ok:true,json:async()=>({ok:true,message:'Open request sent'})};};
  click('#live-mode');
  w.deckSocket.onmessage({data:JSON.stringify({connected:true,sessions:[],counts:{},favorites:[{id:'project',label:'Project',kind:'folder',subtitle:'Files',icon:'folder',color:'yellow'}],notices:[],machines:[],stats:{}})});
  click('[data-favorite="project"]');
  await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(doc.querySelector('#retry-action').hidden,false);
  click('#retry-action');
  await new Promise(resolve=>setTimeout(resolve,0));
  assert.equal(requests.length,2);
  assert.equal(requests[0].request_id,requests[1].request_id);
  assert.equal(doc.querySelector('#retry-action').hidden,true);
  } finally { dom.window.close(); }
});

test('launcher uses generic vector icons and names each action',()=>{
  const {dom,doc}=setup();
  try {
    for(const tile of doc.querySelectorAll('.favorite')){
      assert.ok(tile.querySelector('svg[aria-hidden="true"]'));
      assert.ok(tile.getAttribute('aria-label'));
      assert.equal(tile.querySelectorAll('img').length,0);
    }
    assert.match(doc.querySelector('[data-favorite="project"]').textContent,/Open folder/);
    assert.match(doc.querySelector('[data-favorite="vscode"]').textContent,/Open workspace/);
  } finally {dom.window.close();}
});

test('four larger session cards paginate and tool selection resets the page',()=>{
  const {dom,doc,click}=setup();
  try {
    click('#density-toggle');
    click('[data-show-state="all"]');
    assert.equal(doc.querySelectorAll('.agent-card').length,4);
    assert.equal(doc.querySelector('#prev-page').disabled,true);
    click('#next-page');
    assert.equal(doc.querySelectorAll('.agent-card').length,2);
    assert.equal(doc.querySelector('#next-page').disabled,true);
    assert.equal(doc.querySelector('#prev-page').disabled,false);
    chooseTool(doc,dom.window,'hermes');
    assert.equal(doc.querySelectorAll('.agent-card').length,2);
    assert.equal(doc.querySelector('#prev-page').disabled,true);
    assert.match(doc.querySelector('.pagination').textContent,/1 \/ 1/);
  } finally {dom.window.close();}
});
