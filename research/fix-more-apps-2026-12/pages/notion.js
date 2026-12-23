// STAND-IN for Notion: each paragraph a block. BlockNote (ProseMirror), nested blocks.
import {BlockNoteEditor} from '@blocknote/core'; const e=BlockNoteEditor.create(); e.mount(document.getElementById('host')); e.prosemirrorView.dom.id='f'; e.focus();
