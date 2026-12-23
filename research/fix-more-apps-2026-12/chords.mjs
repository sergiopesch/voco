// Every key and modifier Chromium knows, on a one-line input, a text area and two web terminals:
// which select text back from the caret, and what each makes a terminal send its program.
import {chromium} from 'playwright-core'; import fs from 'fs';
const P='built/';
const FH='<input id=i style="width:600px"><textarea id=t rows=5 cols=60></textarea>';
const b=await chromium.launch({executablePath:'/usr/bin/google-chrome',args:['--no-sandbox']});
const page=async h=>{const p=await b.newPage(); await p.setContent('<!doctype html><meta charset=utf-8>'+h); return [p,await p.context().newCDPSession(p)];};
let [fld,fc]=await page(FH); const left=[];
const [xt,xc]=await page('<div id=host></div>'); await xt.addScriptTag({content:fs.readFileSync('node_modules/@xterm/xterm/lib/xterm.js','utf8')});
await xt.evaluate(()=>{const t=new Terminal();t.open(document.getElementById('host'));window.sent='';t.onData(d=>sent+=d);t.focus();});
const [ht,hc]=await page('<div id=host style="position:relative;width:700px;height:300px"></div>'); await ht.addScriptTag({content:fs.readFileSync(P+'hterm.out.js','utf8')});
await ht.evaluate(()=>new Promise(r=>{window.sent='';H.defaultStorage=new L.Storage.Memory();L.init(()=>{const t=new H.Terminal();t.decorate(document.getElementById('host'));t.onTerminalReady=()=>{const io=t.io.push();io.onVTKeystroke=s=>{sent+=s};io.sendString=s=>{sent+=s};t.installKeyboard();t.focus();r();};});}));
// Every virtual key code; names where the DOM has one.
const names={8:'Backspace',9:'Tab',12:'Clear',13:'Enter',19:'Pause',20:'CapsLock',27:'Escape',32:' ',33:'PageUp',34:'PageDown',35:'End',36:'Home',37:'ArrowLeft',38:'ArrowUp',39:'ArrowRight',40:'ArrowDown',41:'Select',42:'Print',43:'Execute',44:'PrintScreen',45:'Insert',46:'Delete',47:'Help',93:'ContextMenu'};
for(let i=0;i<26;i++)names[65+i]=String.fromCharCode(97+i); for(let i=0;i<10;i++){names[48+i]=''+i;names[96+i]=''+i;} for(let i=0;i<24;i++)names[112+i]='F'+(i+1);
for(const [k,v] of Object.entries({186:';',187:'=',188:',',189:'-',190:'.',191:'/',192:'`',219:'[',220:'\\',221:']',222:"'"}))names[k]=v;
const press=async(c,vk,m)=>{let key=names[vk]??'Unidentified'; if((m&8)&&key.length===1)key=key.toUpperCase(); const e={modifiers:m,windowsVirtualKeyCode:vk,nativeVirtualKeyCode:vk,key,code:''}; const ch=key.length===1&&!(m&7); await c.send('Input.dispatchKeyEvent',{type:ch?'keyDown':'rawKeyDown',...e,...(ch?{text:key}:{})}); await c.send('Input.dispatchKeyEvent',{type:'keyUp',...e});};
const T='some words\nmeet me at the beach on Friday ', I=T.replace('\n',' ');
let n=0; const out={input:[],textarea:[]};
for(let vk=1;vk<255;vk++) for(let m=0;m<16;m++){ // alt 1, ctrl 2, meta 4, shift 8
 if([16,17,18,91,92].includes(vk)) continue; if(vk===9&&0) continue; n++;
 for(const id of ['i','t']){ try{ const text=id==='i'?I:T; await fld.evaluate(([id,t])=>{const f=document.getElementById(id);f.value=t;f.focus();f.setSelectionRange(t.length,t.length);},[id,text]);
  await press(fc,vk,m); const r=await fld.evaluate(id=>{const f=document.getElementById(id);return [f.value,f.selectionStart,f.selectionEnd]},id);
  if(r[0]===text&&r[1]!==r[2]){ const say=[]; for(const [p,c] of [[xt,xc],[ht,hc]]){await p.evaluate(()=>{window.sent=''}); await press(c,vk,m); say.push(await p.evaluate(()=>sent));}
   out[id==='i'?'input':'textarea'].push({key:names[vk]??vk,mods:['Alt','Ctrl','Meta','Shift'].filter((_,i)=>m>>i&1).join('+'),selects:text.slice(r[1],r[2]).slice(0,60),xterm:say[0],hterm:say[1]}); } }catch(e){ left.push((names[vk]??vk)+'/'+m); const old=fld; [fld,fc]=await page(FH); await old.close().catch(()=>{});} } }
console.log('left the page:',left.join(' '));
console.log(n,'keys and modifiers tried'); for(const k in out){console.log(k); for(const r of out[k]) console.log('  ',JSON.stringify(r));}
for(const [k,vk,m] of [['Shift+PageUp',33,8],['Shift+PageDown',34,8],['Ctrl+Insert',45,2]]){const s=[];for(const [p,c] of [[xt,xc],[ht,hc]]){await p.evaluate(()=>{window.sent=''});await press(c,vk,m);s.push(await p.evaluate(()=>sent));}console.log(k,'xterm',JSON.stringify(s[0]),'hterm',JSON.stringify(s[1]));}
await b.close(); process.exit();
