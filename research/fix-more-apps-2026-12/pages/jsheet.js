import j from 'jspreadsheet-ce'; import 'jspreadsheet-ce/dist/jspreadsheet.css'; import 'jsuites/dist/jsuites.css'; window.J=j(document.getElementById('host'),{worksheets:[{data:Array.from({length:12},(_,i)=>i<5?['a'+i,'row '+i,'','']:['','','','']),minDimensions:[4,12]}]});
J[0].updateSelectionFromCoords(1,5,1,5);
