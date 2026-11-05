/* Project-scoped installer materials browser and editor. */
let materialState = null, materialProfile = "", materialFolder = "", materialSelected = "", materialDirty = false;
function materialURL(path, raw = false) { return `/api/material-file?profile=${encodeURIComponent(materialProfile)}&path=${encodeURIComponent(path)}${raw ? "&raw=1" : ""}`; }
async function openProjectMaterials() {
  materialProfile = managedProfile || selectedProfile();
  try {
    materialState = await api("/api/materials?profile=" + encodeURIComponent(materialProfile));
    materialFolder = ""; materialSelected = ""; materialDirty = false;
    dialog("Installer materials & customization", [], "materials");
    $("#form").classList.add("materials-form");
    $("#dialogSubmit").textContent = "Save file";
    renderProjectMaterials();
  } catch (error) { message(error.message, "error"); }
}
function renderProjectMaterials() {
  const entries = materialState.files.filter((file) => {
    const parent = file.path.includes("/") ? file.path.slice(0, file.path.lastIndexOf("/")) : "";
    return parent === materialFolder;
  }).sort((a,b) => Number(b.directory)-Number(a.directory) || a.path.localeCompare(b.path));
  const choose = (key, value) => {
    const directories = ["License directory", "Assets directory", "Folder icons directory"].includes(key);
    const files = materialState.files.filter((file) => file.directory === directories);
    return `<div class="field"><label>${esc(key)}<select data-material-role="${esc(key)}"><option value="">None / disabled</option>${files.map((file) => `<option value="${esc(file.path)}" ${value === file.path ? "selected" : ""}>${esc(file.path)}</option>`).join("")}</select></label></div>`;
  };
  $("#form").innerHTML = `<div class="materials-head wide"><span class="small">${esc(materialState.root)}</span><button type="button" class="btn" onclick="newMaterial('file')">New file</button><button type="button" class="btn" onclick="newMaterial('folder')">New folder</button>${materialFolder ? `<button type="button" class="btn danger" onclick="removeMaterial(${esc(JSON.stringify(materialFolder))})">Remove folder</button>` : ""}<label class="btn material-upload">Upload files<input type="file" multiple hidden onchange="uploadMaterials(this.files)"></label></div><div class="materials-layout wide"><div class="materials-browser"><div class="materials-path"><button type="button" class="btn icon-action" onclick="materialUp()" ${materialFolder ? "" : "disabled"} aria-label="Parent folder">↑</button><span>${esc(materialFolder || "Project materials")}</span></div><div class="materials-list">${entries.map((file) => `<button type="button" data-material-path="${esc(file.path)}" class="material-file ${materialSelected === file.path ? "selected" : ""}" onclick="selectMaterial(${esc(JSON.stringify(file.path))},${file.directory})"><span>${file.directory ? "▸" : "◇"}</span><span>${esc(file.path.split("/").pop())}</span><small>${file.directory ? "Folder" : Math.ceil(file.size / 1024) + " KB"}</small></button>`).join("") || '<div class="empty">No materials in this folder. Upload or add a file.</div>'}</div></div><div id="materialPreview" class="material-preview"><div class="empty">Select a file to preview or edit.</div></div></div><details class="field wide material-roles"><summary>Installer customization and material roles</summary><label class="check"><input id="materialCustomization" type="checkbox" ${materialState.customization ? "checked" : ""}> Include project customization</label>${nativeHost.name === "macos" ? `<label class="check"><input id="materialFolderIcons" type="checkbox" ${materialState.applyFolderIcons ? "checked" : ""}> Apply folder icons</label>` : ""}<div class="form">${Object.entries(materialState.mappings).map(([key, value]) => choose(key,value)).join("")}</div><button type="button" class="btn primary" onclick="saveMaterialRoles()">Save customization settings</button></details>`;
  $("#dialogSubmit").hidden = true;
}
function discardMaterialEdits() { return !materialDirty || confirm("Discard unsaved material changes?"); }
async function materialUp() { if (!discardMaterialEdits()) return; materialFolder = materialFolder.includes("/") ? materialFolder.slice(0,materialFolder.lastIndexOf("/")) : ""; materialSelected = ""; materialDirty = false; renderProjectMaterials(); }
async function selectMaterial(path, directory = false) {
  if (!discardMaterialEdits()) return;
  materialDirty = false; materialSelected = path;
  if (directory) { materialFolder = path; renderProjectMaterials(); return; }
  try {
    const file = await api(materialURL(path));
    if (materialSelected !== path) return;
    const actions = `<div class="materials-head"><strong>${esc(path)}</strong><a class="btn icon-action" href="${esc(materialURL(path,true))}" target="_blank" rel="noopener" title="Open material">↗</a><button class="btn danger icon-action" type="button" onclick="removeMaterial()" title="Delete this material" aria-label="Delete material">×</button></div>`;
    let content = file.editable ? `<textarea id="materialEditor" aria-label="Edit material contents" spellcheck="false" oninput="materialDirty=true">${esc(file.content)}</textarea>` : file.mime.startsWith("image/") ? `<img class="material-image" src="${esc(materialURL(path,true))}" alt="${esc(path)}">` : `<div class="empty">Binary material · ${Math.ceil(file.size/1024)} KB</div>`;
    if (file.editable && file.mime.startsWith("image/")) content = `<img class="material-image" src="${esc(materialURL(path,true))}" alt="${esc(path)}"><details><summary>Edit image source</summary>${content}</details>`;
    $("#materialPreview").innerHTML = actions + content;
    $("#dialogSubmit").hidden = !file.editable;
    document.querySelectorAll(".material-file").forEach((button) => button.classList.toggle("selected", button.dataset.materialPath === path));
  } catch (error) { message(error.message,"error"); }
}
async function materialMutation(values) { return api("/api/materials", {method:"POST", body:JSON.stringify({profile:materialProfile,...values})}); }
async function saveProjectMaterial(event) {
  event.preventDefault();
  const editor = $("#materialEditor");
  if (!editor || !materialSelected || formSaving) return;
  formSaving = true; $("#dialogSubmit").disabled = true;
  try { materialState = await materialMutation({action:"write",path:materialSelected,content:editor.value}); materialDirty=false; message("Material saved", "success"); }
  catch(error) { message(error.message,"error"); }
  finally { formSaving=false; $("#dialogSubmit").disabled=false; }
}
async function newMaterial(type) {
  if (!discardMaterialEdits()) return;
  const name = prompt(type === "folder" ? "New folder name" : "New file name (for example app.json or license.txt)");
  if (!name) return;
  const path = [materialFolder,name].filter(Boolean).join("/");
  try {
    if (materialState.files.some((file) => file.path===path)) return message("A material with this name already exists.","error");
    materialState = await materialMutation({action:type === "folder" ? "mkdir" : "write",path,content:name.endsWith(".json") ? "{}\n" : ""});
    materialDirty=false; renderProjectMaterials();
    if(type !== "folder") await selectMaterial(path);
  } catch(error) { message(error.message,"error"); }
}
async function uploadMaterials(files) {
  if (!discardMaterialEdits() || !files?.length) return;
  if (files.length > 1000) return message("Upload at most 1000 materials at once.","error");
  const replacements = [...files].filter((file) => materialState.files.some((old) => old.path === [materialFolder,file.name].filter(Boolean).join("/")));
  if (replacements.length && !confirm(`Replace ${replacements.length} existing material files?`)) return;
  try {
    for (let index=0;index<files.length;index++) {
      const file=files[index];
      if(file.size>32*1024*1024) throw new Error(file.name+" exceeds 32 MB.");
      message(`Uploading material ${index+1} of ${files.length}`,"running");
      materialState=await materialMutation({action:"upload",path:[materialFolder,file.name].filter(Boolean).join("/"),data:await encodedSigningFile(file)});
    }
    materialDirty=false; renderProjectMaterials(); message("Materials uploaded","success");
  } catch(error) {message(error.message,"error");}
}
async function removeMaterial(path = materialSelected) {
  const folder = materialState.files.find((file) => file.path === path)?.directory;
  if (!path || !confirm(`Delete ${path}${folder ? " and all its contents" : ""}? Any installer role using it will be disabled.`)) return;
  try { materialState=await materialMutation({action:"delete",path}); if (folder && materialFolder === path) materialFolder = path.includes("/") ? path.slice(0,path.lastIndexOf("/")) : ""; materialSelected="";materialDirty=false;renderProjectMaterials();message("Material removed","success"); }
  catch(error){message(error.message,"error");}
}
async function saveMaterialRoles() {
  const mappings=Object.fromEntries([...document.querySelectorAll("[data-material-role]")].map((field)=>[field.dataset.materialRole,field.value]));
  try { materialState=await materialMutation({action:"settings",mappings,customization:$("#materialCustomization").checked,applyFolderIcons:$("#materialFolderIcons")?.checked||false});message("Installer customization saved","success");await refresh(); }
  catch(error){message(error.message,"error");}
}
