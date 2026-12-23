// xterm.js with a program that echoes; the person then selects the dictation in it.
import {Terminal} from '@xterm/xterm'; const t=new Terminal(); t.open(document.getElementById('host')); t.focus(); let got='';
t.onData(d=>{got+=d.replace(/\x1b\[20[01]~/g,''); t.write(d.replace(/\x1b/g,'^['));});
let n=0; setInterval(()=>{ const i=got.lastIndexOf('meet me'); if(i>=0&&!n){n=1; setTimeout(()=>{const x=got.length-i; t.select(i%t.cols,Math.floor(i/t.cols),x);},250);} },50);
window.vocoState=()=>({text:got,before:got,collapsed:true,html:'',focused:document.hasFocus()&&t.textarea===document.activeElement});
