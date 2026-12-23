// STAND-IN for Discord's composer: Slate in a chat page. Its published keys: Page Up/Down scroll the chat,
// Shift+Page Up jumps to the oldest unread message. MODE says whether the page keeps those keys from the editor.
import React,{useMemo} from 'react'; import {createRoot} from 'react-dom/client'; import {createEditor} from 'slate'; import {Slate,Editable,withReact} from 'slate-react'; import {flushSync} from 'react-dom';
const chat=document.getElementById('chat');
document.addEventListener('keydown',e=>{ if(e.key==='PageUp'||e.key==='PageDown'){ const up=e.key==='PageUp'; chat.scrollTop=e.shiftKey?0:chat.scrollTop+(up?-200:200); window.jumped=(window.jumped||0)+(e.shiftKey?1:0); if(window.KEEPS){e.preventDefault(); e.stopPropagation();} } },true);
function A(){const e=useMemo(()=>withReact(createEditor()),[]); return React.createElement(Slate,{editor:e,initialValue:[{type:'line',children:[{text:''}]}]},React.createElement(Editable,{id:'f',autoFocus:true,role:'textbox','aria-multiline':true,'aria-label':'Message #general',spellCheck:true,style:{whiteSpace:'break-spaces',minHeight:22},onKeyDown(ev){ if(ev.key==='Enter'&&!ev.shiftKey){ev.preventDefault(); e.insertBreak();} }}));}
flushSync(()=>createRoot(document.getElementById('host')).render(React.createElement(A)));
