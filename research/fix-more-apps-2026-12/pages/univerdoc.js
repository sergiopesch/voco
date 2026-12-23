// Univer Docs (real, open source): a canvas document with a hidden editable element.
import {createUniver,LocaleType,mergeLocales,UniverInstanceType} from '@univerjs/presets'; import {UniverDocsCorePreset} from '@univerjs/preset-docs-core'; import en from '@univerjs/preset-docs-core/locales/en-US'; import '@univerjs/preset-docs-core/lib/index.css';
import {DocSelectionManagerService} from '@univerjs/docs';
const {univer,univerAPI}=createUniver({locale:LocaleType.EN_US,locales:{[LocaleType.EN_US]:mergeLocales(en)},presets:[UniverDocsCorePreset({container:'host'})]});
const doc=univer.createUnit(UniverInstanceType.UNIVER_DOC,{id:'d',body:{dataStream:'\r\n',paragraphs:[{startIndex:0}],sectionBreaks:[{startIndex:1}]},documentStyle:{pageSize:{width:700,height:900},marginTop:20,marginLeft:20,marginRight:20,marginBottom:20}}); window.U=univerAPI; const sel=univer.__getInjector().get(DocSelectionManagerService); window.S=sel;
setTimeout(()=>{sel.replaceDocRanges([{startOffset:0,endOffset:0}],{unitId:'d',subUnitId:'d'},true);},600);
const t=x=>x.replace(/\r\n$/,'').replace(/[\x00-\x09\x0b\x0c\x0e-\x1f]/g,'').replace(/\r/g,'\n');
window.vocoState=()=>{const s=doc.getBody().dataStream,r=sel.getActiveTextRange?.(); return {text:t(s),before:r?t(s.slice(0,r.focusOffset??r.endOffset)):'',collapsed:r?r.collapsed:true,html:'',focused:document.hasFocus()&&!!document.activeElement?.isContentEditable};};
