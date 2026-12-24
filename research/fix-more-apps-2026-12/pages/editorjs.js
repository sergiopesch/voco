// Editor.js: each paragraph its own editable element, so a selection can't pass a block.
import EditorJS from '@editorjs/editorjs'; const e=new EditorJS({holder:'host',autofocus:true});
window.vocoState=()=>{const h=document.getElementById('host'),bs=[...h.querySelectorAll('[contenteditable=true]')],s=getSelection(),a=document.activeElement; let before='',i=bs.indexOf(a);
 if(i>=0&&s.rangeCount){const r=document.createRange();r.setStart(a,0);r.setEnd(s.focusNode,s.focusOffset);before=bs.slice(0,i).map(b=>b.innerText+'\n').join('')+r.toString();}
 return {text:bs.map(b=>b.innerText.replace(/\n$/,'')).join('\n'),before,collapsed:s.isCollapsed,html:h.innerHTML.slice(0,2000),focused:document.hasFocus()&&i>=0};};
