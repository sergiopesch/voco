const assert=require('node:assert/strict');const fs=require('node:fs');const vm=require('node:vm');
const ports=[];const messages=[];const badges=[],titles=[];let resolveReply;
const listener=()=>({listeners:[],addListener(fn){this.listeners.push(fn)}});
const chrome={runtime:{connectNative(){const p={sent:[],onDisconnect:listener(),onMessage:listener(),postMessage(m){this.sent.push(m)}};ports.push(p);return p;},onMessage:listener()},
 tabs:{sendMessage(...args){messages.push(args);return new Promise(r=>resolveReply=r)},onRemoved:listener(),onUpdated:listener()},
 action:{onClicked:listener(),setTitle(value){titles.push(value);return Promise.resolve()},setBadgeText(value){badges.push(value);return Promise.resolve()}},scripting:{}};
const context=vm.createContext({chrome,setTimeout,console});
vm.runInContext(fs.readFileSync('integrations/chromium/background.js','utf8'),context);
(async()=>{
 vm.runInContext("connect(); ready=true; routes.set('old-token',{documentId:'old-document',tabId:5,browserDocumentId:'browser-doc'});",context);
 const pending=ports[0].onMessage.listeners[0]({protocol:1,type:'append',token:'old-token',documentId:'old-document'});
 ports[0].onDisconnect.listeners[0]();
 vm.runInContext('connect(); ready=true;',context);
 resolveReply({protocol:1,type:'receipt',token:'old-token',documentId:'old-document',outcome:'applied'});
 await pending;
 assert.equal(ports[1].sent.some(m=>m.type==='receipt'), false, 'late receipt must stay in its original native connection generation');
 ports[0].onDisconnect.listeners[0]();
 assert.equal(vm.runInContext('native !== null', context), true, 'old disconnect cannot clear a new native port');
 vm.runInContext("tabs.set(8,'document'); routes.set('new-token',{documentId:'document',tabId:8});",context);
 const navigated=chrome.tabs.onUpdated.listeners[0](8,{status:'loading'});
 assert.equal(messages.at(-1)[1].type,'identify'); assert.equal(messages.at(-1)[2].frameId,0);
 resolveReply(null); await navigated;
 assert.equal(ports[1].sent.at(-2).type,'invalidate', 'navigation revokes insertion once the top frame no longer holds the armed page');
 assert.equal(ports[1].sent.at(-2).token,'new-token');
 assert.equal(ports[1].sent.at(-2).documentId,'document');
 assert.equal(ports[1].sent.at(-1).type,'stop', 'navigation stops the tab recording');
 assert.equal(ports[1].sent.at(-1).token,'new-token');
 assert.equal(badges.at(-1).text,''); assert.equal(titles.at(-1).title,'Enable VOCO in this tab');
 assert.equal(vm.runInContext('tabs.has(8) || routes.has(\'new-token\')',context),false);
 vm.runInContext("tabs.set(12,'document12'); routes.set('closed-token',{documentId:'document12',tabId:12});",context);
 chrome.tabs.onRemoved.listeners[0](12);
 assert.equal(ports[1].sent.at(-2).type,'invalidate', 'tab close revokes insertion without a content reply');
 assert.equal(ports[1].sent.at(-2).token,'closed-token');
 assert.equal(ports[1].sent.at(-1).type,'stop', 'tab close stops the tab recording');
 assert.equal(ports[1].sent.at(-1).token,'closed-token');
 vm.runInContext("tabs.set(9,'doc');",context); ports[1].onDisconnect.listeners[0]();
 assert.equal(badges.at(-1).tabId,9); assert.equal(badges.at(-1).text,'');
 vm.runInContext("connect(); ready=true; tabs.set(10,'doc10'); tabs.set(11,'doc11'); routes.set('token10',{tabId:10,documentId:'doc10'});",context);
 const disable=vm.runInContext('enableTab({id:10})',context);
 resolveReply({}); await disable;
 assert.equal(vm.runInContext('tabs.has(10)',context),false); assert.equal(vm.runInContext('tabs.has(11)',context),true);
 assert.equal(ports[2].sent.filter(m=>m.type==='stop').length,1); assert.equal(ports[2].sent.find(m=>m.type==='stop').token,'token10');
 const beforeRevoke=messages.length;
 const revoke=ports[2].onMessage.listeners[0]({protocol:1,type:'revoke',token:'token11',documentId:'doc11'});
 await revoke; assert.equal(messages.length,beforeRevoke); // No route: never dispatch elsewhere.
 vm.runInContext("routes.set('token11',{tabId:11,documentId:'doc11',browserDocumentId:'browser11'});",context);
 const routedRevoke=ports[2].onMessage.listeners[0]({protocol:1,type:'revoke',token:'token11',documentId:'doc11'});
 assert.equal(messages.at(-1)[0],11); assert.equal(messages.at(-1)[1].type,'revoke'); assert.equal(messages.at(-1)[2].documentId,'browser11');
 resolveReply({}); await routedRevoke;
 assert.equal(vm.runInContext("routes.has('token11')",context),true,'delivery revocation keeps the Stop route');
 chrome.tabs.onRemoved.listeners[0](11);
 assert.equal(ports[2].sent.at(-1).type,'stop','a revoked tab still stops its recording'); assert.equal(ports[2].sent.at(-1).token,'token11');
 console.log('Chromium background reconnect regression passed');
})();

function enableFixture() {
 const injections=[], arms=[], sent=[], titles=[], pagePorts=[], port={sent:[],onDisconnect:listener(),onMessage:listener(),postMessage(m){this.sent.push(m)}};
 const fixtureChrome={runtime:{connectNative:()=>port,onMessage:listener()},
  tabs:{sendMessage(tabId,message){sent.push({tabId,message});return message.type==='arm'?new Promise(resolve=>arms.push(resolve)):Promise.resolve({});},
   connect(tabId,options){const pagePort={tabId,options,onDisconnect:listener()};pagePorts.push(pagePort);return pagePort;},onRemoved:listener(),onUpdated:listener()},
  action:{onClicked:listener(),setTitle(value){titles.push(value);return Promise.resolve();},setBadgeText:()=>Promise.resolve()},
  scripting:{executeScript:()=>new Promise(resolve=>injections.push(resolve))}};
 const state=vm.createContext({chrome:fixtureChrome,setTimeout,console});
 vm.runInContext(fs.readFileSync('integrations/chromium/background.js','utf8'),state);
 vm.runInContext('connect(); ready=true;',state);
 return {state,port,injections,arms,sent,titles,pagePorts,chrome:fixtureChrome,enable:()=>fixtureChrome.action.onClicked.listeners[0]({id:20})};
}
(async()=>{
 {
  const f=enableFixture(), pending=f.enable();
  f.chrome.tabs.onUpdated.listeners[0](20,{status:'loading'});
  f.injections[0]([]); await pending;
  assert.equal(f.arms.length,0,'navigation during script injection must not arm the replacement page');
  assert.equal(vm.runInContext('tabs.has(20) || pendingTabs.has(20)',f.state),false);
 }
 {
  const f=enableFixture(), pending=f.enable();
  f.injections[0]([]); await new Promise(setImmediate);
  assert.equal(f.arms.length,1);
  f.port.onDisconnect.listeners[0]();
  assert.equal(f.sent.at(-1).message.type,'disarm','disconnect disarms tabs whose authorization is still pending');
  f.arms[0]({documentId:'a'.repeat(48)}); await pending;
  assert.equal(vm.runInContext('tabs.has(20) || pendingTabs.has(20)',f.state),false,'late arm must not revive disconnected authorization');
 }
 {
  const f=enableFixture(), first=f.enable();
  await f.enable();
  const replacement=f.enable();
  f.injections[0]([]); await first;
  assert.equal(f.arms.length,0,'cancelled enable attempt cannot arm a newer attempt');
  assert.equal(vm.runInContext('pendingTabs.has(20)',f.state),true,'old cleanup preserves a newer attempt');
  f.injections[1]([]); await new Promise(setImmediate);
  f.arms[0]({documentId:'b'.repeat(48)}); await replacement;
  assert.equal(vm.runInContext('tabs.get(20)',f.state),'b'.repeat(48));
  assert.equal(vm.runInContext('pendingTabs.has(20)',f.state),false);
 }
 for (const phase of ['before VOCO answers','after VOCO answers']) {
  // The host exits at once when it can't reach VOCO, and never starts where the browser has no manifest for it.
  const f=enableFixture(); vm.runInContext(`ready=${phase==='after VOCO answers'}`,f.state);
  const pending=f.enable();
  f.port.onDisconnect.listeners[0](); f.injections[0]?.([]); await pending;
  assert.equal(f.titles.at(-1).tabId,20);
  assert.equal(f.titles.at(-1).title,'Start VOCO, then click again',`a click that loses its connection ${phase} says that VOCO is out of reach`);
  assert.equal(vm.runInContext('tabs.has(20) || pendingTabs.has(20)',f.state),false);
 }
 {
  const f=enableFixture(), pending=f.enable();
  vm.runInContext("tabs.set(21,'f'.repeat(48));",f.state);
  await f.enable();
  f.port.onDisconnect.listeners[0](); f.injections[0]([]); await pending;
  for (const tabId of [20,21]) assert.equal(f.titles.findLast(t=>t.tabId===tabId).title,'Enable VOCO in this tab','a cancelled click, or a tab that was on when VOCO quit, only offers to turn it on');
 }
 {
  // Chrome fires no tab event when a page crashes. It only closes the ports to that page.
  const f=enableFixture(), crash=pagePorts=>{for (const p of pagePorts) p.onDisconnect.listeners[0]();};
  const enable=async documentId=>{const pending=f.enable(); f.injections.pop()([]); await new Promise(setImmediate); f.arms.pop()({documentId}); await pending;};
  await enable('a'.repeat(48));
  vm.runInContext("routes.set('t'.repeat(48),{created:Date.now(),tabId:20,browserDocumentId:'browser20',documentId:'a'.repeat(48)});",f.state);
  const first=f.pagePorts.splice(0); crash(first);
  assert.deepEqual(f.port.sent.filter(m=>m.type!=='hello').map(m=>m.type),['invalidate','stop'],'a crashed page revokes insertion, then stops its recording');
  assert.equal(vm.runInContext("tabs.has(20) || routes.has('t'.repeat(48))",f.state),false,'a crashed page turns its tab off');
  assert.equal(f.titles.at(-1).title,'Enable VOCO in this tab');
  assert.equal(first.every(p=>p.tabId===20&&p.options.frameId===0),true,'only the top frame holds the tab enabled');
  await enable('b'.repeat(48));
  crash(first);
  assert.equal(vm.runInContext('tabs.get(20)',f.state),'b'.repeat(48),'a late crash report about an earlier page cannot turn off a newer authorization');
 }
 console.log('Chromium pending enable lifecycle regressions passed');
})();

function navigationFixture(top) {
 const sent=[], port={sent:[],onDisconnect:listener(),onMessage:listener(),postMessage(m){this.sent.push(m)}};
 const fixtureChrome={runtime:{connectNative:()=>port,onMessage:listener()},
  tabs:{sendMessage(tabId,message,options){sent.push({tabId,message,options});return message.type==='identify'?top():Promise.resolve({});},onRemoved:listener(),onUpdated:listener()},
  action:{onClicked:listener(),setTitle:()=>Promise.resolve(),setBadgeText:()=>Promise.resolve()},scripting:{}};
 const state=vm.createContext({chrome:fixtureChrome,setTimeout,console});
 vm.runInContext(fs.readFileSync('integrations/chromium/background.js','utf8'),state);
 vm.runInContext("connect(); ready=true; tabs.set(30,'c'.repeat(48)); routes.set('t'.repeat(48),{created:Date.now(),tabId:30,browserDocumentId:'browser30',documentId:'c'.repeat(48)});",state);
 const posted=()=>port.sent.filter(m=>m.type!=='hello').map(m=>m.type);
 return {state,sent,posted,enabled:()=>vm.runInContext("tabs.has(30) && routes.has('t'.repeat(48))",state),update:change=>fixtureChrome.tabs.onUpdated.listeners[0](30,change)};
}
(async()=>{
 // Chrome reports a frame that navigates inside the page as {status:'loading'}, and a URL
 // the page changes without loading another document as {status:'loading',url}.
 for (const change of [{status:'loading'},{status:'loading',url:'http://127.0.0.1/?q=hello'},{url:'http://127.0.0.1/#x'}]) {
  const f=navigationFixture(()=>Promise.resolve({documentId:'c'.repeat(48)}));
  await f.update(change);
  assert.deepEqual(f.posted(),[],`the armed page still in the top frame keeps its recording: ${JSON.stringify(change)}`);
  assert.equal(f.enabled(),true,'the armed page still in the top frame keeps the tab enabled');
  assert.equal(f.sent.some(s=>s.message.type==='disarm'),false,'the armed page still in the top frame is not disarmed');
  assert.equal(f.sent[0].message.type,'identify'); assert.equal(f.sent[0].options.frameId,0,'only the top frame is asked which page it holds');
 }
 for (const [name,top] of [
  ['a new page, which has no content script',()=>Promise.reject(new Error('Could not establish connection. Receiving end does not exist.'))],
  ['another page restored with its own content script',()=>Promise.resolve({documentId:'d'.repeat(48)})],
  ['a page that is no longer armed',()=>Promise.resolve(null)],
 ]) {
  const f=navigationFixture(top);
  await f.update({status:'loading'});
  assert.deepEqual(f.posted(),['invalidate','stop'],`navigation revokes insertion, then stops the recording: ${name}`);
  assert.equal(f.enabled(),false,`navigation turns the tab off: ${name}`);
  assert.equal(f.sent.at(-1).message.type,'disarm',`navigation disarms the tab: ${name}`);
 }
 {
  const f=navigationFixture(()=>new Promise(()=>{})), started=Date.now();
  await f.update({status:'loading'});
  assert.deepEqual(f.posted(),['invalidate','stop'],'a page that does not answer never keeps a recording');
  assert.ok(Date.now()-started<2500,'a page that does not answer is given up after a second');
 }
 {
  const f=navigationFixture(()=>new Promise(()=>{}));
  const pending=f.update({status:'loading'});
  vm.runInContext("invalidateTab(30); tabs.set(30,'e'.repeat(48));",f.state);
  await pending;
  assert.equal(vm.runInContext("tabs.get(30)",f.state),'e'.repeat(48),'a late answer about an earlier page cannot turn off a newer authorization');
 }
 console.log('Chromium tab update regressions passed');
})();
