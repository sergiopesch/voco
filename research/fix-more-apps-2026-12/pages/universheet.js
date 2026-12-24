import {createUniver,LocaleType,mergeLocales} from '@univerjs/presets'; import {UniverSheetsCorePreset} from '@univerjs/preset-sheets-core'; import en from '@univerjs/preset-sheets-core/locales/en-US'; import '@univerjs/preset-sheets-core/lib/index.css';
const {univerAPI}=createUniver({locale:LocaleType.EN_US,locales:{[LocaleType.EN_US]:mergeLocales(en)},presets:[UniverSheetsCorePreset({container:'host'})]});
const w=univerAPI.createWorkbook({}); const sh=w.getActiveSheet(); for(let i=0;i<5;i++) sh.getRange(i,1).setValue('row '+i); sh.getRange(5,1).activate(); window.U=univerAPI;
