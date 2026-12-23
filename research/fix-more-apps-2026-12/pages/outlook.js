// STAND-IN for Outlook on the web: Microsoft's own open editor, RoosterJS.
import {Editor} from 'roosterjs-content-model-core';
import {EditPlugin,PastePlugin,ShortcutPlugin} from 'roosterjs-content-model-plugins';
const d=document.getElementById('f'); const e=new Editor(d,{plugins:[new EditPlugin(),new PastePlugin(),new ShortcutPlugin()]}); e.focus();
