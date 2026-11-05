/* Whole-row and Shift-range selection shared by scrollable manager lists. */
const managerSelections = {
  plugins: {selected:new Set(),anchor:null,scope:"",rows:new Map(),order:[]},
  installers: {selected:new Set(),anchor:null,scope:"",rows:new Map(),order:[]},
};
function selectionKey(kind,row) { return kind === "plugins" ? JSON.stringify([row["Profile ID"],String(row.Order),row.Repository]) : row.id; }
function registerSelectionList(kind,rows,scope) {
  const model=managerSelections[kind];
  if(model.scope!==scope) {model.selected.clear();model.anchor=null;model.scope=scope;}
  model.rows=new Map(rows.filter((row)=>kind!=="plugins" || row.Group!=="core").map((row)=>[selectionKey(kind,row),row]));
  model.order=[...model.rows.keys()];
  for(const key of model.selected) if(!model.rows.has(key)) model.selected.delete(key);
  updateSelectionToolbar(kind);
}
function selectionMarkup(kind,row) {
  if(kind==="plugins" && row.Group==="core") return '<span title="The required core cannot be selected for removal" aria-label="Required core">▣</span>';
  const key=selectionKey(kind,row), checked=managerSelections[kind].selected.has(key);
  return `<input type="checkbox" class="manager-select" aria-label="Select ${esc(row.Repository || row.name)}" ${checked?"checked":""} onclick="selectManagerRow(event,'${kind}',${esc(JSON.stringify(key))})">`;
}
function selectManagerRow(event,kind,key) {
  const model=managerSelections[kind];
  if(!model.rows.has(key)) return;
  if(event.type==="keydown") {if(![" ","Enter"].includes(event.key)||event.target!==event.currentTarget)return;event.preventDefault();}
  if(event.target.closest?.("button,a,select,textarea") || event.target.tagName==="INPUT" && event.target.type!=="checkbox") return;
  event.stopPropagation();
  const target=model.order.indexOf(key),anchor=model.order.indexOf(model.anchor);
  if(event.shiftKey && anchor>=0) for(let i=Math.min(anchor,target);i<=Math.max(anchor,target);i++) model.selected.add(model.order[i]);
  else {if(model.selected.has(key))model.selected.delete(key);else model.selected.add(key);model.anchor=key;}
  updateManagerSelection(kind);
}
function updateManagerSelection(kind) {
  document.querySelectorAll(`[data-selection-kind="${kind}"]`).forEach((row)=>{
    const selected=managerSelections[kind].selected.has(row.dataset.selectionKey);
    row.classList.toggle("selected",selected);row.setAttribute("aria-selected",String(selected));
    const checkbox=row.querySelector('input[type="checkbox"]');if(checkbox)checkbox.checked=selected;
  });
  updateSelectionToolbar(kind);
}
function updateSelectionToolbar(kind) {
  const toolbar=document.querySelector(`#${kind}SelectionTools`);if(!toolbar)return;
  const model=managerSelections[kind],count=model.selected.size;
  const markup=`<button class="btn icon-action" type="button" onclick="selectManagerAll('${kind}')" title="Select all visible ${kind}" aria-label="Select all visible ${kind}" ${model.order.length?"":"disabled"}>☑</button><button class="btn icon-action" type="button" onclick="clearManagerSelection('${kind}')" title="Clear selection" aria-label="Clear selection" ${count?"":"disabled"}>×</button><button class="btn danger" data-conflict type="button" onclick="deleteManagerSelection('${kind}')" title="Remove selected ${kind}" ${count?"":"disabled"}>🗑 <span>${count}</span></button>`;
  if(toolbar.innerHTML!==markup)toolbar.innerHTML=markup;
}
function selectManagerAll(kind) {for(const key of managerSelections[kind].order)managerSelections[kind].selected.add(key);updateManagerSelection(kind);}
function clearManagerSelection(kind) {managerSelections[kind].selected.clear();managerSelections[kind].anchor=null;updateManagerSelection(kind);}
async function deleteManagerSelection(kind) {
  const model=managerSelections[kind],rows=[...model.selected].map((key)=>model.rows.get(key)).filter(Boolean);
  if(!rows.length)return;
  const items=rows.map((row)=>kind==="plugins"?{kind:"repository",values:{"Profile ID":row["Profile ID"],Order:String(row.Order),Repository:row.Repository}}:{kind:"installer",values:{id:row.id}});
  try {
    const plan=await api("/api/deletion-plan",{method:"POST",body:JSON.stringify({items})});
    const warning=`Permanently remove ${rows.length} selected ${kind==="plugins"?"plug-ins":"installers"}?\n\n${plan.files.length} managed files/folders will be deleted.${plan.protected.length?" Shared files will be kept.":""}${plan.affectedProjects.length?"\nProjects: "+plan.affectedProjects.join(", "):""}\n\nThis cannot be undone.`;
    if(!confirm(warning))return;
    await api("/api/remove",{method:"POST",body:JSON.stringify({items,deleteFiles:true,confirmed:true})});
    clearManagerSelection(kind);await Promise.all([refresh(),refreshInstallers()]);message("Selected items removed","success");
  } catch(error) {message(error.message,"error");}
}
