/* Signing files/passwords stay in this dialog's memory until saved to the OS vault. */
let signingDraft = null;
let signingPublic = null;
const signingPlatforms = {macos: "macOS", windows: "Windows", linux: "Linux"};
function signingInput(name, label, {secret = false, placeholder = "", required = false} = {}) {
  const value = secret ? "" : signingDraft[name] || "";
  return `<div class="field"><label for="sign-${esc(name)}">${esc(label)}</label><input id="sign-${esc(name)}" name="${esc(name)}" type="${secret ? "password" : "text"}" autocomplete="${secret ? "new-password" : "off"}" value="${esc(value)}" placeholder="${esc(secret && signingPublic.saved?.[name] ? "Saved — leave blank to keep" : placeholder)}" ${required ? "required" : ""}></div>`;
}
function signingFile(name, label, accept, savedName) {
  const selected = signingDraft.files[name]?.name || savedName;
  return `<div class="field wide"><label for="sign-${esc(name)}">${esc(label)}</label><input id="sign-${esc(name)}" type="file" name="${esc(name)}" accept="${esc(accept)}" onchange="captureSigningFile('${name}',this)">${selected ? `<small>${esc(selected)}</small>` : ""}</div>`;
}
function signingSelect(name, label, options) {
  return `<div class="field wide"><label for="sign-${name}">${esc(label)}</label><select id="sign-${name}" name="${name}" onchange="changeSigningMode()">${options.map(([label, value]) => `<option value="${value}" ${signingDraft[name] === value ? "selected" : ""}>${esc(label)}</option>`).join("")}</select></div>`;
}
function captureSigningDraft() {
  for (const field of $("#form").querySelectorAll("input[name]:not([type=file]),select[name]")) signingDraft[field.name] = field.value;
}
function captureSigningFile(name, input) {
  const file = input.files?.[0];
  if (file && file.size > 4 * 1024 * 1024) { input.value = ""; return message("Signing files must be smaller than 4 MB.", "error"); }
  if (file) signingDraft.files[name] = file;
}
function changeSigningMode() { captureSigningDraft(); renderSigningForm(); }
function renderSigningForm() {
  const platform = nativeHost.name;
  let html = `<div class="impact-note wide">${signingPublic.configured ? "Signing is configured. Step 7 appears in the workflow." : "No signing credentials configured. Step 7 is hidden and installers use the default unsigned/local signing mode."} Credentials and certificate copies are encrypted outside the repository; the encryption key stays in your system credential store.</div>`;
  if (platform === "macos" || platform === "windows") {
    html += signingSelect("certificate_mode", "Signing certificate", [["Use a certificate already in the system store", "system"], [platform === "macos" ? "Import a P12 certificate" : "Import a PFX certificate", "file"]]);
    if (signingDraft.certificate_mode === "file") {
      html += signingFile("certificate_data", "Certificate including its private key", ".p12,.pfx", signingDraft.certificate_name);
      html += signingInput("certificate_password", "Certificate password", {secret: true});
      if (signingDraft.certificate_subject) html += `<small class="wide">${esc(signingDraft.certificate_subject)}${signingDraft.certificate_expires ? " · expires " + esc(dateLabel(signingDraft.certificate_expires)) : ""}</small>`;
    } else html += signingInput("identity", platform === "macos" ? "Developer ID Application identity or certificate hash" : "Certificate thumbprint (Current User → Personal)", {required: true});
  }
  if (platform === "macos") {
    html += signingSelect("notary_mode", "Apple notarization", [["Sign without notarization", "none"], ["App Store Connect API key", "api-key"], ["Apple ID and app-specific password", "apple-id"]]);
    if (signingDraft.notary_mode === "api-key") {
      html += signingInput("key_id", "App Store Connect key ID", {required: true});
      html += signingInput("issuer_id", "Issuer ID", {required: true});
      html += signingFile("api_key_data", "App Store Connect private key (.p8)", ".p8", signingDraft.api_key_name);
    } else if (signingDraft.notary_mode === "apple-id") {
      html += signingInput("apple_id", "Apple ID", {required: true});
      html += signingInput("team_id", "Apple Developer Team ID", {required: true});
      html += signingInput("apple_password", "App-specific password", {secret: true});
    }
    html += '<small class="wide">Notarization automatically uploads the signed application and disk image to Apple, waits for approval, and staples their tickets. Developer ID signing requires an Apple-issued Developer ID Application certificate.</small>';
  } else if (platform === "windows") {
    html += signingInput("timestamp_url", "Timestamp service", {required: true});
    html += '<small class="wide">The application, generated uninstaller and setup executable are signed and verified automatically using Windows SDK SignTool.</small>';
  } else {
    html += signingSelect("key_source", "GPG signing key", [["Use a key in this system’s GPG keyring", "system"], ["Import an ASCII-armored private key", "file"]]);
    html += signingInput("gpg_key_id", "Full GPG signing-key fingerprint", {required: true});
    if (signingDraft.key_source === "file") html += signingFile("gpg_private_key", "GPG private signing key", ".asc", signingDraft.gpg_key_name);
    html += signingInput("gpg_passphrase", "Key passphrase (optional when already unlocked)", {secret: true});
    html += '<small class="wide">Linux does not require application signing. When configured, Step 7 creates and verifies a detached GPG signature and exports its public verification key alongside the AppImage.</small>';
  }
  if (signingPublic.configured) html += '<div class="wide"><button type="button" class="btn danger" data-conflict onclick="deleteSigningSettings()">Delete saved signing credentials</button></div>';
  $("#form").innerHTML = html;
  setBusy(Boolean(state.live?.active));
}
async function openSigningSettings() {
  try {
    signingPublic = await api("/api/signing");
    signingDraft = {...signingPublic.values, files: {}};
    dialog(`${signingPlatforms[nativeHost.name]} signing settings`, [], "signing");
    $("#dialogSubmit").textContent = "Save signing credentials";
    renderSigningForm();
  } catch (error) { message(error.message, "error"); }
}
async function encodedSigningFile(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  let binary = "";
  for (let offset = 0; offset < bytes.length; offset += 16384) binary += String.fromCharCode(...bytes.subarray(offset, offset + 16384));
  return btoa(binary);
}
async function saveSigningSettings(event) {
  event.preventDefault();
  if (formSaving || !$("#form").reportValidity()) return;
  captureSigningDraft();
  formSaving = true;
  $("#dialogSubmit").disabled = true;
  try {
    const values = {...signingDraft};
    delete values.files;
    for (const [name, file] of Object.entries(signingDraft.files)) {
      values[name] = await encodedSigningFile(file);
      values[{certificate_data: "certificate_name", api_key_data: "api_key_name", gpg_private_key: "gpg_key_name"}[name]] = file.name;
    }
    await api("/api/signing", {method: "POST", body: JSON.stringify({values})});
    signingDraft = null;
    $("#dialog").close();
    message("Signing credentials saved securely on this computer", "success");
    await refresh();
  } catch (error) {
    $("#dialogError").textContent = error.message;
    $("#dialogError").hidden = false;
  } finally { formSaving = false; $("#dialogSubmit").disabled = false; }
}
async function deleteSigningSettings() {
  if (!confirm("Delete this app’s locally saved signing settings, credentials and certificate copies? Step 7 will disappear from the workflow.")) return;
  try {
    await api("/api/signing/delete", {method: "POST", body: JSON.stringify({confirmed: true})});
    signingDraft = null;
    $("#dialog").close();
    message("Saved signing credentials deleted", "success");
    await refresh();
  } catch (error) { message(error.message, "error"); }
}
