// canvas-editor (real, open source): draws on a canvas, takes keys in a hidden textarea, writes the clipboard itself.
import Editor from '@hufe921/canvas-editor'; const e=new Editor(document.getElementById('host'),{main:[{value:''}]},{}); window.E=e; e.command.executeSetRange(0,0); e.command.executeFocus&&e.command.executeFocus();
const plain=l=>l.map(x=>x.value).join('').replace(/\u200b/g,'');
window.vocoState=()=>{const m=e.command.getValue().data.main, r=e.command.getRange(); const chars=[...plain(m)]; const t=e.command.getText().main.replace(/\u200b/g,''); return {text:t.replace(/^\n/,''),before:chars.slice(0,r.endIndex).join('').replace(/^\n/,''),collapsed:r.startIndex===r.endIndex,html:'',focused:document.hasFocus()&&/TEXTAREA/.test(document.activeElement?.tagName)};};
