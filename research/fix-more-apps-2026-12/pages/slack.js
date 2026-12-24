// STAND-IN for Slack's composer: Quill 2 (Slack's documented base) with Slack's published keys.
import Quill from 'quill';
const q=new Quill('#host',{placeholder:'Message #general',modules:{toolbar:false,keyboard:{bindings:{send:{key:'Enter',shiftKey:null,handler(r,c){ if(c.event?.shiftKey) return true; window.sent=(window.sent||0)+1; return true; }}}}}});
q.root.id='f'; q.root.setAttribute('role','textbox'); q.root.setAttribute('aria-label','Message to general'); q.root.setAttribute('aria-multiline','true'); q.root.setAttribute('spellcheck','true');
document.addEventListener('keydown',e=>{ if(e.ctrlKey&&(e.key==='PageUp'||e.key==='PageDown')) e.preventDefault(); },true); // switch tabs
q.focus();
