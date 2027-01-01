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
 const pagePort={onDisconnect:listener(),disconnect(){},postMessage(){}}; chrome.tabs.connect=()=>pagePort; chrome.scripting.executeScript=()=>Promise.resolve([]);
 const enabling=vm.runInContext('enableTab({id:8})',context); await new Promise(setImmediate);
 resolveReply({documentId:'8'.repeat(48)}); await enabling;
 vm.runInContext("routes.set('new-token',{documentId:'document',tabId:8});",context);
 // A new page closes the port to the page it replaces.
 chrome.tabs.onUpdated.listeners[0](8,{status:'loading'}); pagePort.onDisconnect.listeners[0]();
 assert.equal(ports[1].sent.at(-2).type,'invalidate', 'navigation revokes insertion without waiting for the content script');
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
 const injections=[], arms=[], timers=[], titles=[], sent=[], pagePorts=[], port={sent:[],onDisconnect:listener(),onMessage:listener(),postMessage(m){this.sent.push(m)}};
 const fixtureChrome={runtime:{connectNative:()=>port,onMessage:listener()},
  tabs:{sendMessage(tabId,message){sent.push({tabId,message});return message.type==='arm'?new Promise(resolve=>arms.push(resolve)):Promise.resolve({});},
   connect(tabId,options){const pagePort={tabId,options,open:true,sent:[],onDisconnect:listener(),disconnect(){this.open=false;},postMessage(m){this.sent.push(m.type)}};pagePorts.push(pagePort);return pagePort;},onRemoved:listener(),onUpdated:listener()},
  action:{onClicked:listener(),setTitle:({title})=>{titles.push(title);return Promise.resolve()},setBadgeText:()=>Promise.resolve()},
  scripting:{executeScript:()=>new Promise(resolve=>injections.push(resolve))}};
 const state=vm.createContext({chrome:fixtureChrome,setTimeout:(run,ms)=>{timers.push({run,ms})},console});
 vm.runInContext(fs.readFileSync('integrations/chromium/background.js','utf8'),state);
 vm.runInContext('connect(); ready=true;',state);
 return {state,port,injections,arms,timers,titles,sent,pagePorts,chrome:fixtureChrome,enable:()=>fixtureChrome.action.onClicked.listeners[0]({id:20})};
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
  assert.equal(f.titles.at(-1),'Start VOCO, then click again','a connection that ends before the tab is on says what to do');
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
 {
  // The host exits at once when VOCO isn't running, long before the wait for it ends.
  const f=enableFixture(); vm.runInContext('ready=false;',f.state);
  const pending=f.enable();
  f.port.onDisconnect.listeners[0](); f.timers[0].run(); await pending;
  assert.equal(f.titles.at(-1),'Start VOCO, then click again');
  assert.equal(vm.runInContext('tabs.has(20) || pendingTabs.has(20)',f.state),false,'the next click tries again');
 }
 {
  const f=enableFixture(); vm.runInContext("tabs.set(20,'document20');",f.state);
  f.port.onDisconnect.listeners[0]();
  assert.equal(f.titles.at(-1),'Enable VOCO in this tab','a tab that was on turns off when VOCO quits');
 }
 {
  const f=enableFixture(), pending=f.enable();
  await f.enable();
  f.port.onDisconnect.listeners[0](); f.injections[0]([]); await pending;
  assert.equal(f.titles.at(-1),'Enable VOCO in this tab','a click the person took back asks for nothing when VOCO quits');
 }
 console.log('Chromium pending enable lifecycle regressions passed');
 const enableAs=async(f,documentId)=>{const pending=f.enable(); f.injections.pop()([]); await new Promise(setImmediate); f.arms.pop()({documentId}); await pending;};
 {
  // Chromium fires no tab event when a page crashes. It only closes the ports to that page.
  const f=enableFixture(), crash=pagePorts=>{for (const p of pagePorts) p.onDisconnect.listeners[0]();};
  await enableAs(f,'a'.repeat(48));
  vm.runInContext("routes.set('token20',{created:Date.now(),tabId:20,browserDocumentId:'browser20',documentId:'a'.repeat(48)});",f.state);
  const first=f.pagePorts.splice(0); crash(first);
  assert.deepEqual(f.port.sent.filter(m=>m.type!=='hello').map(m=>`${m.type} ${m.token}`),['invalidate token20','stop token20'],'a crashed page revokes insertion, then stops its recording');
  assert.equal(vm.runInContext("tabs.has(20) || routes.has('token20')",f.state),false,'a crashed page turns its tab off');
  assert.equal(f.titles.at(-1),'Enable VOCO in this tab');
  assert.equal(first.every(p=>p.tabId===20&&p.options.frameId===0),true,'only the top frame holds the tab enabled');
  await enableAs(f,'b'.repeat(48));
  crash(first);
  assert.equal(vm.runInContext('tabs.get(20)',f.state),'b'.repeat(48),'a late crash report about an earlier page cannot turn off a newer authorization');
 }
 {
  // Chromium closes the extension's port to a page only with that page, however often its tab is turned off.
  const f=enableFixture(), open=()=>f.pagePorts.filter(p=>p.open).length;
  for (let round=0; round<3; round++) {
   await enableAs(f,'a'.repeat(48)); assert.equal(open(),1,'an enabled tab holds one port to its page');
   await f.enable(); assert.equal(open(),0,'turning the tab off closes the port to its page');
  }
  await enableAs(f,'a'.repeat(48));
  f.port.onDisconnect.listeners[0]();
  assert.equal(open(),0,'VOCO quitting closes the port to every page it turned off');
 }
 {
  // Chromium gives an error with the closing when Back can restore the page, and one left unread shows VOCO as faulty.
  const f=enableFixture(); let read=false;
  await enableAs(f,'a'.repeat(48));
  Object.defineProperty(f.chrome.runtime,'lastError',{get(){read=true; return {message:'moved into back/forward cache'};}});
  f.pagePorts[0].onDisconnect.listeners[0]();
  assert.equal(read,true,'a page kept for Back leaves no error on the extensions page');
  assert.equal(vm.runInContext('tabs.has(20)',f.state),false,'a page kept for Back turns its tab off');
 }
 console.log('Chromium page port regressions passed');
 // Chromium reports 'loading' for a page that only changed its address or one of
 // its frames, as it does for one that was left.
 const armed='c'.repeat(48);
 const recording=async()=>{
  const f=enableFixture(); await enableAs(f,armed);
  vm.runInContext(`routes.set('token20',{tabId:20,documentId:'${armed}',browserDocumentId:'browser20'});`,f.state);
  const before=f.port.sent.length;
  f.after=()=>f.port.sent.slice(before).map(m=>`${m.type} ${m.token}`);
  f.enabled=()=>vm.runInContext('tabs.get(20)',f.state);
  return f;
 };
 {
  const f=await recording(), asked=f.sent.length, waits=f.timers.length;
  for (const change of [{status:'loading'},{url:'http://127.0.0.1/?q=1'},{status:'loading',url:'http://127.0.0.1/#x'}]) f.chrome.tabs.onUpdated.listeners[0](20,change);
  await new Promise(setImmediate);
  assert.deepEqual(f.after(),[],'a change of address within the page keeps its recording');
  assert.equal(f.enabled(),armed); assert.equal(vm.runInContext("routes.has('token20')",f.state),true);
  assert.deepEqual([f.sent.length,f.timers.length],[asked,waits],'the page is neither disarmed nor asked, and may be busy for as long as it likes');
  assert.deepEqual(f.pagePorts[0].sent,['address','address','address'],'the page is told to look at its address');
  f.pagePorts[0].onDisconnect.listeners[0]();
  assert.deepEqual(f.after(),['invalidate token20','stop token20'],'the page leaving revokes insertion, then stops the recording'); assert.equal(f.enabled(),undefined);
 }
 {
  const f=enableFixture(); f.chrome.action.setBadgeText=()=>new Promise(()=>{});
  enableAs(f,armed); await new Promise(setImmediate);
  assert.equal(vm.runInContext('tabs.has(20) && pendingTabs.has(20)',f.state),true);
  f.chrome.tabs.onUpdated.listeners[0](20,{status:'loading'});
  assert.equal(vm.runInContext('tabs.get(20)',f.state),armed,'a change of address while the badge is drawn keeps the tab on');
 }
 console.log('Chromium page change regressions passed');
 {
  // A field session lasts 660 seconds from its claim, which follows its trigger.
  const f=await recording(); vm.runInContext("routes.get('token20').created=Date.now()-665_000; tabs.set(21,'"+'f'.repeat(48)+"');",f.state);
  f.chrome.runtime.onMessage.listeners[0]({protocol:1,type:'trigger',token:'1'.repeat(48),documentId:'f'.repeat(48)},{frameId:0,tab:{id:21},documentId:'browser21'});
  assert.deepEqual(f.after(),['trigger '+'1'.repeat(48)]);
  assert.equal(vm.runInContext("routes.has('token20')",f.state),true,"another tab's trigger keeps the route of a field session that can still be open");
 }
 console.log('Chromium route lifetime regression passed');
})();
