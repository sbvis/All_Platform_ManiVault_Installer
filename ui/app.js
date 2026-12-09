const nativeHost = window.MANIVAULT_HOST || {name: "macos", architecture: "x64"};
/* Derive stage badges without treating a compiler sub-step as overall progress. */
function workflowStepStates(run, messages = [], includeSigning = false) {
  const result = Array(includeSigning ? 7 : 6).fill("pending");
  if (!run) return result;
  const action = run.action || run.Action;
  const status = String(run.status || run.Status || "").toLowerCase();
  const active = Boolean(run.active) || status === "running";
  const scope =
    {
      full: includeSigning ? [0, 1, 2, 3, 4, 5, 6] : [0, 1, 2, 3, 4, 5],
      build: [0, 1, 3],
      clone: [0],
      update: [0],
      dependencies: [1],
      check: [2],
      package: includeSigning ? [4, 5, 6] : [4, 5],
      sign: [4, 5, 6],
    }[action] || [];
  if (!scope.length) return result;
  for (let i = 0; i < result.length; i++) if (!scope.includes(i)) result[i] = "skipped";
  const lines = messages.map((row) =>
    typeof row === "string" ? row : String(row.Message || ""),
  );
  let current = null;
  for (const line of lines) {
    const marker = line.match(
      /\[studio-stage:(\d):(running|completed|failed)\]/,
    );
    if (marker) {
      current = Number(marker[1]) - 1;
      if (current >= result.length || !scope.includes(current)) { current = null; continue; }
      result[current] = marker[2];
      continue;
    }
    // Older engines have no stage events; use only explicit phase output.
    let inferred =
      /Installing universal Qt|Dependency handling|Build tools ready|Discovering available Qt/.test(
        line,
      )
        ? 1
        : /CHECK:|Project setup checks passed|Diagnosis found/.test(line)
          ? 2
          : /Building and installing the project|Preparing isolated .* source|Skip clean step|Configuring CMake/.test(
                line,
              )
            ? 3
            : /Creating.*installer|Creating disk image|Running macdeployqt|Staging.*bundle|installer package/.test(
                  line,
                )
              ? 4
              : null;
    if (
      inferred !== null &&
      scope.includes(inferred) &&
      (current === null || inferred > current)
    )
      current = inferred;
  }
  if (
    Number.isInteger(run.workflowStage) &&
    scope.includes(run.workflowStage - 1) && run.workflowStage <= result.length
  )
    current = run.workflowStage - 1;
  if (["succeeded", "success", "completed"].includes(status))
    scope.forEach((i) => { if (i < result.length && (i !== 6 || lines.some((line) => /studio-stage:7:completed/.test(line)))) result[i] = "completed"; });
  else if (status === "dry-run") scope.forEach((i) => (result[i] = "preview"));
  else {
    if (current === null && scope.length === 1) current = scope[0];
    if (current === null && active) current = scope[0];
    if (current !== null) {
      scope
        .filter((i) => i < current)
        .forEach((i) => (result[i] = "completed"));
      if (active) result[current] = run.paused ? "paused" : "running";
      else if (["failed", "error"].includes(status)) result[current] = "failed";
      else if (["interrupted", "cancelled", "canceled"].includes(status))
        result[current] = "interrupted";
    }
  }
  return result;
}

const workflowTimingCache = new Map();
const workflowTimingRequests = new Map();
function parseWorkflowTimings(messages = []) {
  const result = new Map();
  for (const row of messages) {
    const text = typeof row === "string" ? row : String(row.Message || "");
    const marker = text.match(/\[studio-stage-time:(\d+):(\d+)\]/);
    const readable = text.match(/Stage (\d+) · .*? duration: ((?:\d+h )?(?:\d+m )?\d+s);/);
    if (marker) result.set(Number(marker[1]), Number(marker[2]));
    else if (readable) {
      const duration = readable[2].match(/(?:(\d+)h )?(?:(\d+)m )?(\d+)s/);
      if (duration)
        result.set(Number(readable[1]), Number(duration[1] || 0) * 3600 + Number(duration[2] || 0) * 60 + Number(duration[3] || 0));
    }
  }
  return result;
}
function workflowTimingsForRun(run) {
  const runId = String(run?.run_id || run?.["Run ID"] || "");
  if (!runId) return Promise.resolve(new Map());
  if (workflowTimingCache.has(runId)) return Promise.resolve(workflowTimingCache.get(runId));
  if (workflowTimingRequests.has(runId)) return workflowTimingRequests.get(runId);
  const request = api(`/api/run-logs?id=${encodeURIComponent(runId)}`)
    .then((data) => {
      const durations = parseWorkflowTimings(data.logs || []);
      workflowTimingCache.set(runId, durations);
      return durations;
    })
    .catch(() => new Map())
    .finally(() => workflowTimingRequests.delete(runId));
  workflowTimingRequests.set(runId, request);
  return request;
}

const actionData = [
  ["Clone", "clone", "Clone this project’s pinned repositories.", "Prepare"],
  [
    "Update",
    "update",
    "Update clean checkouts to their pinned refs.",
    "Prepare",
  ],
  [
    "Dependencies",
    "dependencies",
    "Install and verify shared libraries in the dependency stage.",
    "Prepare",
  ],
  [
    "Check",
    "check",
    "Check tools, paths, repositories and libraries.",
    "Prepare",
  ],
  [
    "Build project",
    "build",
    "Build the selected application only.",
    "Build & package",
  ],
  [
    "Package",
    "package",
    "Create a installer from a completed build.",
    "Build & package",
  ],
  ["Step 7 · Sign installer", "sign", "Sign and verify this project's prepared installer using the local credentials in Settings.", "Build & package"],
  [
    "Build installer",
    "full",
    "Clone or update this project’s repositories, build dependencies, check setup, build the project, then create and verify its installer.",
    "Complete workflow",
    true,
  ],
];
if (localStorage.getItem("interfaceVersion") !== "11") {
  localStorage.setItem("workspaceView", "build");
  localStorage.setItem("buildSection", "workflow");
  localStorage.setItem("interfaceVersion", "11");
}
let managedProfile = "";
let pendingProfile = "";
let currentView = "build";
let buildSection = localStorage.getItem("buildSection") || "workflow";
let formSaving = false;
let state = {},
  selectedRun = "",
  runDetailPinned = false,
  selectedRecord = null,
  lastStatusKey = "",
  folderDirty = false,
  installerItems = [],
  dependencyState = { items: [], cacheFolders: [] },
  dependencyLoaded = false,
  dependencyLoading = false;
const $ = (s) => document.querySelector(s);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[c],
  );
let refreshInFlight = false;
let pollTimer;
const tooltip = $("#appTooltip");
let tooltipTarget = null;
function placeTooltip(el) {
  const r = el.getBoundingClientRect(),
    b = tooltip.getBoundingClientRect();
  let left = Math.max(
      8,
      Math.min(innerWidth - b.width - 8, r.left + (r.width - b.width) / 2),
    ),
    top = r.bottom + 8;
  if (top + b.height > innerHeight - 8) top = Math.max(8, r.top - b.height - 8);
  tooltip.style.left = `${left}px`;
  tooltip.style.top = `${top}px`;
}
function showTooltip(el) {
  if (!el?.dataset.tip) return;
  tooltipTarget = el;
  tooltip.textContent = el.dataset.tip;
  tooltip.hidden = false;
  requestAnimationFrame(() => placeTooltip(el));
}
function hideTooltip() {
  tooltip.hidden = true;
  tooltipTarget = null;
}
document.addEventListener("pointerover", (e) => {
  const el = e.target.closest?.("[data-tip],[title]");
  if (el?.title && !el.dataset.tip) el.dataset.tip = el.title;
  if (el && el !== tooltipTarget) showTooltip(el);
});
document.addEventListener("pointerout", (e) => {
  if (tooltipTarget && !tooltipTarget.contains(e.relatedTarget)) hideTooltip();
});
document.addEventListener("focusin", (e) => {
  const el = e.target.closest?.("[data-tip],[title]");
  if (el?.title && !el.dataset.tip) el.dataset.tip = el.title;
  if (el) showTooltip(el);
});
document.addEventListener("focusout", (e) => {
  if (tooltipTarget && !tooltipTarget.contains(e.relatedTarget)) hideTooltip();
});
window.addEventListener(
  "scroll",
  () => tooltipTarget && placeTooltip(tooltipTarget),
  true,
);
window.addEventListener(
  "resize",
  () => tooltipTarget && placeTooltip(tooltipTarget),
);
const groupIcons = {
  Prepare:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16.5 9"/></svg>',
  "Build & package":
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v2m0 14v2M3 12h2m14 0h2M5.6 5.6 7 7m10 10 1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/><circle cx="12" cy="12" r="5"/></svg>',
  Release:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8h16v12H4zM3 8l2-4h14l2 4M12 11v6m-3-3 3 3 3-3"/></svg>',
  "Complete workflow":
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12h16M13 5l7 7-7 7"/><circle cx="5" cy="12" r="2"/></svg>',
};
function actionGroupMarkup(group) {
  return `<section class="action-group ${group === "Complete workflow" ? "complete-workflow" : ""}"><div class="action-group-title"><span class="group-icon">${groupIcons[group]}</span>${group}</div><div class="action-stack">${actionData
    .filter((a) => a[3] === group && (a[1] !== "sign" || state.signing?.configured))
    .map(
      (a) =>
        `<div class="action ${a[4] ? "primary-action" : ""}"><button class="btn ${a[4] ? "primary" : ""}" data-conflict data-tip="${esc(a[2])}" title="${esc(a[2])}" onclick="runAction('${a[1]}')">${esc(a[0])}</button></div>`,
    )
    .join("")}</div></section>`;
}
$("#prepareActions").innerHTML = actionGroupMarkup("Prepare");
$("#actions").innerHTML = ["Build & package"].map(actionGroupMarkup).join("");
function truth(x) {
  return x === true || ["true", "yes", "1"].includes(String(x).toLowerCase());
}
function dateLabel(value) {
  if (typeof value === "number") {
    const date = new Date((value - 25569) * 86400000);
    return Number.isNaN(date.valueOf())
      ? String(value)
      : date.toLocaleString([], {
          dateStyle: "medium",
          timeStyle: "short",
        });
  }
  const text = String(value || "");
  const date = new Date(text);
  return text && !Number.isNaN(date.valueOf())
    ? date.toLocaleString([], { dateStyle: "medium", timeStyle: "short" })
    : text;
}
function compactPath(value) {
  const path = String(value || "");
  const parts = path.split("/").filter(Boolean);
  return path.length > 58
    ? "…/" + parts.slice(-3).join("/") || path.slice(-58)
    : path || "Not set";
}
function folderField(name) {
  return document.getElementById({
    "Out path": "pathOut",
    "In path": "pathIn",
    "Test location": "pathTest",
  }[name]);
}
function updateFolderModeControls() {
  const testMode = $("#testInstaller")?.checked || false;
  const busy = Boolean(state.live?.active);
  document.querySelectorAll("[data-folder-mode]").forEach((el) => {
    el.disabled = busy || (el.dataset.folderMode === "test" ? !testMode : testMode);
  });
  if ($("#testInstaller")) $("#testInstaller").disabled = busy;
}
function drawFolderSettings() {
  if (!folderDirty && $("#testInstaller"))
    $("#testInstaller").checked = state.settings?.["Test installer"] === "true";
  for (const name of ["Out path", "In path", "Test location"]) {
    const field = folderField(name);
    if (field && !folderDirty) {
      field.value = state.settings?.[name] || "";
      field.title = state.settings?.[name] || name;
    }
  }
  updateFolderModeControls();
  $("#saveFolders").disabled = Boolean(state.live?.active) || !folderDirty;
}
function renderInstallers(items, settings) {
  if (settings) {
    state.settings = { ...state.settings, ...settings };
    if (!folderDirty) drawFolderSettings();
  }
  installerItems = items || [];
  const testMode = settings?.["Test installer"] === "true";
  const listPath = testMode ? settings?.["Test location"] : settings?.["Out path"];
  $("#pathSummary").textContent = `installers in ${compactPath(listPath || "")}`;
  $("#pathSummary").title = listPath || "";
  drawInstallerList();
}
function drawInstallerList() {
  const destinationName = state.settings?.["Test installer"] === "true" ? "Test location" : "Output folder";
  const query = ($("#installerSearch")?.value || "").trim().toLowerCase(),
    sort = $("#installerSort")?.value || "newest",
    items = installerItems.filter((item) =>
      `${item.project} ${item.name} ${item.version}`
        .toLowerCase()
        .includes(query),
    );
  items.sort((a, b) =>
    sort === "largest"
      ? parseFloat(b.size || 0) - parseFloat(a.size || 0)
      : sort === "oldest"
        ? Date.parse(a.modified) - Date.parse(b.modified)
        : Date.parse(b.modified) - Date.parse(a.modified),
  );
  registerSelectionList("installers", items, query + sort);
  $("#installerCount").textContent = query
    ? `${items.length} of ${installerItems.length}`
    : `${items.length} available`;
  const container = $("#installers"),
    signature = JSON.stringify({
      query,
      sort,
      items,
    });
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  const oldScroll = container.scrollTop;
  container.innerHTML = items.length
    ? items
        .map(
          (i) =>
            `<div class="run installer-selection-row ${managerSelections.installers.selected.has(i.id) ? "selected" : ""}" role="option" tabindex="0" data-selection-kind="installers" data-selection-key="${esc(i.id)}" onclick="selectManagerRow(event,'installers',${esc(JSON.stringify(i.id))})" onkeydown="selectManagerRow(event,'installers',${esc(JSON.stringify(i.id))})">${selectionMarkup("installers",i)}<span class="run-name" title="${esc(i.project)} · ${esc(i.version || "Installer")}">${esc(i.project)} · ${esc(i.version || "Installer")}</span><span><a class="btn" href="/download?id=${encodeURIComponent(i.id)}" title="Download ${esc(i.name)}">Download</a> ${i.signatureAvailable ? `<a class="btn" href="/download?id=${encodeURIComponent(i.id)}&part=signature">Signature</a>` : ""} ${i.publicKeyAvailable ? `<a class="btn" href="/download?id=${encodeURIComponent(i.id)}&part=public-key">Public key</a>` : ""} <button class="btn danger" data-conflict title="Delete this installer file" onclick="deleteInstaller('${esc(i.id)}')">Delete</button></span><span class="run-date" title="${esc(i.name)}">${esc(i.name)} · ${esc(i.size)} · ${i.signed ? i.notarized ? "Signed & notarized · " : "Signed · " : ""}${esc(dateLabel(i.modified))}</span><span></span></div>`,
        )
        .join("")
    : installerItems.length
      ? '<div class="empty">No installers match your search. Clear the search to see all files.</div>'
      : `<div class="empty">No installers found in the configured ${destinationName}. Choose a different folder above or create an installer.</div>`;
  container.scrollTop = oldScroll;
}
async function refreshInstallers() {
  try {
    const data = await api("/api/installers");
    renderInstallers(data.installers || [], data.settings);
  } catch (e) {
    $("#installers").innerHTML =
      `<div class="empty">Could not load installers · ${esc(e.message)}</div>`;
  }
}
async function copyInstaller(id) {
  try {
    const data = await api("/api/copy-installer", {
      method: "POST",
      body: JSON.stringify({ id }),
    });
    message("Installer copied to the In path", "success", data.destination);
  } catch (e) {
    message(e.message, "error");
  }
}
async function saveFolderSettings() {
  try {
    const values = {
      "Out path": folderField("Out path").value,
      "In path": folderField("In path").value,
      "Test installer": $("#testInstaller").checked ? "true" : "false",
      "Test location": folderField("Test location").value,
    };
    state.settings = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ values }),
    }).then((x) => x.settings);
    folderDirty = false;
    drawFolderSettings();
    message(
      "Installer folders saved",
      "success",
      state.settings["Test installer"] === "true"
        ? `Test installers are built and listed in ${state.settings["Test location"]}; Output and Copy to are bypassed`
        : "New installers are saved in Copy to and listed from Output",
    );
    await refreshInstallers();
  } catch (e) {
    folderDirty = true;
    updateFolderModeControls();
    $("#saveFolders").disabled = Boolean(state.live?.active);
    message(e.message, "error");
  }
}
async function runAction(action) {
  try {
    await api("/api/run", {
      method: "POST",
      body: JSON.stringify({
        profile: action === "all" ? "all" : selectedProfile(),
        action,
        mode: $("#mode").value,
        dry: $("#dry").checked,
        reuse: $("#reuse").checked,
        jobs: buildJobs(),
        portJobs: dependencyPackageJobs(),
        verboseBuild: $("#verboseBuild").checked,
      }),
    });
    runDetailPinned = false;
    message(
      `${actionData.find((x) => x[1] === action)[0]} is running`,
      "running",
      "Live output is appearing in this activity",
    );
    $("#stop").disabled = false;
    showView("build");
    await refresh();
  } catch (e) {
    message(e.message, "error");
  }
}
async function stopRun() {
  try {
    await api("/api/stop", { method: "POST", body: "{}" });
    message("Stopping after the current process is interrupted", "warning");
  } catch (e) {
    message(e.message, "error");
  }
}
async function togglePause() {
  try {
    const paused = Boolean(state.live?.paused);
    await api(paused ? "/api/resume" : "/api/pause", {
      method: "POST",
      body: "{}",
    });
    message(
      paused ? "Build resumed" : "Build paused",
      paused ? "running" : "warning",
      paused ? "The build is continuing." : "Resume when you are ready.",
    );
    await refresh();
  } catch (e) {
    message(e.message, "error");
  }
}
$("#prepareActions").innerHTML = actionGroupMarkup("Prepare");
$("#actions").innerHTML = ["Build & package"].map(actionGroupMarkup).join("");
let pendingRequests = 0;
let loadingTimer;
let workspaceReady = false;
let lastRefreshError = "";
function beginLoading() {
  pendingRequests++;
  if (pendingRequests === 1)
    loadingTimer = setTimeout(
      () => document.body.classList.add("fetching"),
      180,
    );
}
function endLoading() {
  pendingRequests = Math.max(0, pendingRequests - 1);
  if (!pendingRequests) {
    clearTimeout(loadingTimer);
    document.body.classList.remove("fetching");
  }
}
async function api(url, options = {}) {
  const visible = !workspaceReady || !url.startsWith("/api/state");
  if (visible) beginLoading();
  try {
    const response = await fetch(url, {
      headers: { "Content-Type": "application/json" },
      ...options,
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || "Request failed");
    return data;
  } catch (error) {
    error.dataRequest = true;
    throw error;
  } finally {
    if (visible) endLoading();
  }
}
function message(text, tone = "ready", sub = "") {
  $("#headerStatus").textContent = text;
  $("#headerStatus").dataset.tone = tone;
  const box = $("#status");
  box.className = `status glass ${tone}`;
  $("#statusText").textContent = text;
  $("#statusSub").textContent = sub;
  void box.offsetWidth;
  box.classList.add("status-pop");
  if (["success", "error", "warning"].includes(tone)) showToast(text, tone);
}
const recentToasts = new Map();
function showToast(text, tone) {
  const key = `${tone}:${text}`;
  if (Date.now() - (recentToasts.get(key) || 0) < 15000) return;
  recentToasts.set(key, Date.now());
  if (recentToasts.size > 50)
    recentToasts.delete(recentToasts.keys().next().value);
  let region = $("#toasts");
  if (!region) {
    region = document.createElement("div");
    region.id = "toasts";
    region.setAttribute("aria-live", "polite");
    document.body.append(region);
  }
  const toast = document.createElement("div");
  toast.className = `toast ${tone}`;
  const label = document.createElement("span");
  label.textContent = text;
  const close = document.createElement("button");
  close.textContent = "×";
  close.setAttribute("aria-label", "Dismiss notification");
  close.onclick = () => toast.remove();
  toast.append(label, close);
  region.append(toast);
  while (region.children.length > 3) region.firstChild.remove();
  setTimeout(
    () => {
      if (!toast.matches(":hover") && !toast.contains(document.activeElement))
        toast.remove();
    },
    tone === "error" ? 12000 : 6500,
  );
}
function setBusy(busy) {
  const selectors =
    "#createInstallerBtn,#addMenu button,.workflow-panel button,.workflow-panel input,.workflow-panel select,.workflow-panel textarea,#managerPanel button,#managerPanel input,#managerPanel select,#managerPanel textarea,.dependency-panel button,.dependency-panel input,.dependency-panel select,.dependency-panel textarea,.installers .folder-settings button,.installers .folder-settings input,.installers .folder-settings select,.installers-list button,.top-actions button,.modal button,.modal input,.modal select,.modal textarea";
  document.querySelectorAll(selectors).forEach((el) => {
    if (el.id === "dialogSubmit" && formSaving) {
      el.disabled = true;
      return;
    }
    if (dialogKind === "preferences" && el.closest("#dialog")) {
      el.disabled = el.dataset.idleDisabled === "true";
      return;
    }
    if (["stop", "pauseBuild", "saveFolders"].includes(el.id)) return;
    if (el.dataset.idleDisabled === undefined)
      el.dataset.idleDisabled = String(el.disabled);
    el.disabled =
      el.dataset.idleDisabled === "true" ||
      (busy && !el.hasAttribute("data-safe-while-busy"));
  });
  updateFolderModeControls();
  document.querySelectorAll("a.btn").forEach((el) => {
    if (el.dataset.idleTabindex === undefined)
      el.dataset.idleTabindex = el.getAttribute("tabindex") || "";
    el.setAttribute("aria-disabled", String(busy));
    el.tabIndex = busy
      ? -1
      : el.dataset.idleTabindex === ""
        ? 0
        : Number(el.dataset.idleTabindex);
  });
  document
    .querySelectorAll(".action")
    .forEach((el) => el.classList.toggle("busy", busy));
  $("#saveFolders").disabled = busy || !folderDirty;
  $("#pauseBuild").hidden = !busy;
  $("#pauseBuild").disabled = !busy || Boolean(state.live?.external);
  $("#pauseBuild").textContent = state.live?.paused ? "▶" : "Ⅱ";
  $("#pauseBuild").title = state.live?.paused ? "Resume build" : "Pause build";
  $("#pauseBuild").setAttribute(
    "aria-label",
    state.live?.paused ? "Resume build" : "Pause build",
  );
  $("#stop").disabled = !busy || Boolean(state.live?.external);
}
function formatElapsed(total) {
  const s = Math.max(0, Math.floor(total));
  return s >= 3600
    ? `${Math.floor(s / 3600)}h ${Math.floor((s % 3600) / 60)}m`
    : s >= 60
      ? `${Math.floor(s / 60)}m ${s % 60}s`
      : `${s}s`;
}
function progressEstimate(live, lines, elapsed) {
  const completedRuns = (state.runs || []).filter((run) =>
    run["Profile ID"] === live.profile && run.Action === live.action &&
    ["succeeded", "success", "completed"].includes(String(run.Status || "").toLowerCase()) &&
    run["Started UTC"] && run["Finished UTC"],
  );
  const previousDurations = completedRuns.slice(-3).map((run) =>
    Math.max(0, (Date.parse(run["Finished UTC"]) - Date.parse(run["Started UTC"])) / 1000),
  ).filter(Number.isFinite);
  if (previousDurations.length) {
    const typical = previousDurations.reduce((sum, value) => sum + value, 0) / previousDurations.length;
    const remaining = typical - elapsed;
    if (remaining > 0)
      return { text: `Estimated time left · ${formatElapsed(remaining)}`, title: `Rough estimate from ${previousDurations.length} previous successful ${live.action} run(s) for this profile.` };
  }
  if (Number(live.workflowStage) === 2) {
    const match = [...lines].reverse().map((line) =>
      line.match(/^Installing\s+(\d+)\/(\d+)\s+([^:\s]+):([^\s.]+)/),
    ).find(Boolean);
    if (match) {
      const current = Number(match[1]), total = Number(match[2]);
      const project = (state.projects || []).find((item) => item["Profile ID"] === live.profile);
      const field = nativeHost.name === "windows" ? "Windows architectures" : "Linux architectures";
      const defaultTargets = nativeHost.name === "windows" ? "x64" : "x64;arm64";
      const targets = nativeHost.name === "linux" ? 1 : String(project?.[field] || defaultTargets).split(";").filter(Boolean).length;
      const targetProgress = live.targetProgress || {};
      const stageStart = targetProgress.started || live.workflowStageStarted;
      const stageElapsed = stageStart ? Math.max(1, (Date.now() - Date.parse(stageStart)) / 1000) : Number(live.workflowStageElapsedSeconds) || elapsed;
      const unitsDone = Math.max(1, current - 1);
      const remainingUnits = Math.max(0, total - current + 1) + total * Math.max(0, targets - Number(targetProgress.completed || 0) - 1);
      const remaining = stageElapsed / unitsDone * remainingUnits;
      if (Number.isFinite(remaining) && remaining > 0)
        return { text: `Rough dependency time left · ${formatElapsed(remaining)}`, title: `Estimated from ${current - 1} of ${total} packages started and the selected architecture count. Application build and packaging time is not included.` };
    }
  }
  return { text: live.active ? "Time left · estimating from this run" : "", title: "Time estimate will improve as this profile completes builds." };
}
function drawProgress(live) {
  const panel = $("#buildProgress");
  if (!live) {
    panel.hidden = true;
    return;
  }
  const lines = (live.output || [])
    .map((x) => String(x).trim())
    .filter(Boolean);
  if (!lines.length && !live.active) {
    panel.hidden = true;
    return;
  }
  panel.hidden = false;
  panel.className = `progress-panel glass ${live.active ? (live.paused ? "paused" : "running") : live.status === "failed" ? "error" : live.status === "succeeded" ? "success" : ""}`;
  $("#progressTitle").textContent =
    `${live.profile || "Project"} · ${live.action || "Build"} ${live.active ? (live.paused ? "paused" : "in progress") : live.status === "failed" ? "failed" : "finished"}`;
  const elapsed = live.started
    ? Math.max(
        0,
        Math.floor((Date.now() - new Date(live.started).getTime()) / 1000),
      )
    : 0;
  $("#progressElapsed").textContent = `Elapsed · ${formatElapsed(elapsed)}`;
  const statuses = workflowStepStates(live, lines, Boolean(typeof state !== "undefined" && state.signing?.configured));
  const phase = statuses.findIndex((status) => ["running", "paused", "failed", "interrupted"].includes(status));
  const included = statuses.map((status, index) => ({ status, index })).filter((item) => !["skipped", "pending"].includes(item.status));
  const completed = included.filter((item) => item.status === "completed").length;
  const currentStep = included.findIndex((item) => item.index === phase) + 1;
  const names = [
    "Preparing repositories",
    "Installing dependencies",
    "Checking setup",
    "Building project",
    "Creating installer",
    "Verifying installer",
    "Signing installer",
  ];
  const estimate = progressEstimate(live, lines, elapsed);
  $("#progressEta").textContent = live.active
    ? live.paused ? "Paused — resume when ready" : estimate.text
    : live.status === "failed" ? "Stopped on an error" : "Operation finished";
  $("#progressEta").title = live.paused ? "The build is paused." : estimate.title;
  $("#progressPercent").textContent = live.active
    ? live.paused
      ? `${completed}/${included.length} steps complete · Paused`
      : `${completed}/${included.length} steps complete${currentStep ? ` · Step ${currentStep}/${included.length}` : ""}`
    : live.status === "failed"
      ? `${completed}/${included.length} steps complete · Failed`
      : `${completed}/${included.length} steps complete · Finished`;
  panel.setAttribute("aria-busy", String(Boolean(live.active && !live.paused)));
  panel.querySelector(".progress-bar").style.width = "100%";
  panel.classList.remove("indeterminate");
  panel.classList.toggle(
    "activity-motion",
    Boolean(live.active && !live.paused),
  );
  const meaningful = [...lines]
    .reverse()
    .find((line) => !line.startsWith("[studio-stage:") && !line.startsWith("[studio-stage-time:"));
  const install = [...lines].reverse().map((line) => line.match(/^Installing\s+(\d+)\/(\d+)\s+([^:]+):([^\s.]+)/)).find(Boolean);
  const target = live.targetProgress;
  const targetLabel = target ? `${target.target} target · ${target.completed}/${target.total} completed` : "";
  const packageLabel = install ? `Package ${install[1]}/${install[2]} · ${install[3]}` : "";
  $("#progressStage").textContent = [names[phase] || meaningful || "Preparing…", targetLabel, packageLabel].filter(Boolean).join(" · ");
  $("#progressLog").textContent = lines.slice(-5).join("\n");
}
function tag(status) {
  status = String(status || "").toLowerCase();
  return ["succeeded", "success", "completed"].includes(status)
    ? "success"
    : ["failed", "failure"].includes(status)
      ? "error"
      : status === "running"
        ? "running"
        : status === "needs-attention"
          ? "warning"
          : "warning";
}
const runSelections = new Set();
let runSelectionAnchor = null;
let runDisplayIds = [];
let runListPointerInside = false;
function runIsFinished(run) {
  return !["running", "paused"].includes(String(run.Status || "").toLowerCase());
}
function orderedActivityRuns() {
  const rows = [...(state.runs || [])].reverse();
  const byId = new Map(rows.map((row) => [String(row["Run ID"]), row]));
  runDisplayIds = runDisplayIds.filter((id) => byId.has(id));
  const known = new Set(runDisplayIds);
  const added = rows.map((row) => String(row["Run ID"])).filter((id) => !known.has(id));
  // Incoming runs must not move a row while the user is selecting or scrolling.
  if (runListPointerInside || runSelections.size || ($("#runs")?.scrollTop || 0) > 0)
    runDisplayIds.push(...added);
  else runDisplayIds.unshift(...added);
  return runDisplayIds.map((id) => byId.get(id));
}
function runSelectionRange(rows, anchor, target) {
  const ids = rows.map((row) => String(row["Run ID"]));
  const first = ids.indexOf(anchor), last = ids.indexOf(target);
  return first < 0 || last < 0 ? [target] : rows.slice(Math.min(first,last),Math.max(first,last)+1)
    .filter(runIsFinished).map((row) => String(row["Run ID"]));
}
function updateRunSelectionUI() {
  const container = $("#runs");
  for (const row of container.querySelectorAll(".run[data-run-id]")) {
    const id = row.dataset.runId;
    row.classList.toggle("selected", runSelections.has(id));
    row.classList.toggle("viewing", id === selectedRun);
    row.setAttribute("aria-selected", String(runSelections.has(id)));
    row.querySelector('input[type="checkbox"]').checked = runSelections.has(id);
  }
  $("#deleteSelectedRuns").disabled = !runSelections.size;
  $("#runSelectionCount").textContent = `${runSelections.size} selected`;
}
function toggleRunSelection(id, checked, event = {}) {
  const rows = orderedActivityRuns();
  const run = rows.find((row) => String(row["Run ID"]) === id);
  if (!run || !runIsFinished(run)) return;
  const ids = event.shiftKey && runSelectionAnchor ? runSelectionRange(rows,runSelectionAnchor,id) : [id];
  ids.forEach((key) => checked ? runSelections.add(key) : runSelections.delete(key));
  if (!event.shiftKey || !runSelectionAnchor) runSelectionAnchor = id;
  updateRunSelectionUI();
}
function selectActivityRun(event, id, checked) {
  if (event.type === "keydown" && ![" ", "Enter"].includes(event.key)) return;
  if (event.type === "keydown" || (event.shiftKey && typeof checked !== "boolean")) event.preventDefault();
  toggleRunSelection(id, typeof checked === "boolean" ? checked : !runSelections.has(id), event);
  selectRun(id, true);
}
function selectFinishedRuns() {
  (state.runs || []).filter(runIsFinished).forEach((row) => runSelections.add(String(row["Run ID"])));
  drawRuns();
}
function clearRunSelection() {
  runSelections.clear();
  runSelectionAnchor = null;
  drawRuns();
}
async function deleteSelectedRuns() {
  const ids = [...runSelections];
  if (!ids.length || !confirm(`Delete ${ids.length} selected runs and their logs? Installer files will be kept. This cannot be undone.`)) return;
  try {
    await api("/api/remove", {method: "POST", body: JSON.stringify({kind: "runs", values: {"Run IDs": ids}})});
    ids.forEach((id) => { runSelections.delete(id); logSelections.delete(id); logAnchors.delete(id); });
    if (ids.includes(selectedRun)) { selectedRun = null; selectedRecord = null; }
    await refresh();
    message(`${ids.length} runs and their logs deleted.`, "success");
  } catch (error) { message(error.message, "error"); }
}
function drawRuns() {
  const runs = orderedActivityRuns();
  const selectable = new Set(runs.filter(runIsFinished).map((row) => String(row["Run ID"])));
  for (const id of runSelections) if (!selectable.has(id)) runSelections.delete(id);
  if (!selectable.has(runSelectionAnchor)) runSelectionAnchor = null;
  $("#runCount").textContent = `${runs.length} saved runs`;
  const container = $("#runs");
  const signature = JSON.stringify(runs.map((r) => [r["Run ID"],r["Profile ID"],r.Action,r.Status,r["Started UTC"]]));
  if (container.dataset.signature !== signature) {
    const scroll = container.scrollTop;
    container.dataset.signature = signature;
    container.innerHTML = runs.length ? runs.map((r) => {
      const id = String(r["Run ID"]);
      return `<div class="run" data-run-id="${esc(id)}" role="option" tabindex="0" aria-selected="false" title="${esc(r["Profile ID"])} · ${esc(r.Action)} — click to select; Shift-click to select a range" onclick="selectActivityRun(event,'${esc(id)}')" onkeydown="selectActivityRun(event,'${esc(id)}')" onmousedown="if(event.shiftKey) event.preventDefault()"><span class="run-select"><input type="checkbox" aria-label="Select ${esc(r["Profile ID"])} ${esc(r.Action)} run ${esc(id)}" ${runIsFinished(r) ? "" : 'disabled title="Active runs cannot be deleted"'} onclick="event.stopPropagation(); selectActivityRun(event,'${esc(id)}',this.checked)" onkeydown="event.stopPropagation()"></span><span class="run-name">${esc(r["Profile ID"])} · ${esc(r.Action)}</span><span class="badge ${tag(r.Status)}">${esc(String(r.Status || "").replaceAll("-", " "))}</span><span class="run-date">${esc(dateLabel(r["Started UTC"]))}</span></div>`;
    }).join("") : '<div class="empty">No activity yet. Run a setup check to start.</div>';
    container.scrollTop = scroll;
  }
  updateRunSelectionUI();
}
async function selectRun(id, userSelected = false) {
  if (userSelected) runDetailPinned = true;
  selectedRun = id;
  selectedRecord = (state.runs || []).find((r) => r["Run ID"] === id);
  drawRuns();
  if (state.logRunId !== id) {
    $("#detail").dataset.signature = "";
    $("#detail").innerHTML = '<div class="empty">Loading logs…</div>';
    try {
      const data = await api(`/api/run-logs?id=${encodeURIComponent(id)}`);
      if (selectedRun !== id) return;
      state.logs = data.logs;
      state.logRunId = id;
      state.logRevision = data.logRevision || "";
    } catch (error) {
      if (selectedRun === id) message(error.message, "error");
      return;
    }
  }
  drawDetail();
}
const logSelections = new Map();
let shownLogIndexes = [];
function selectedLogLines() {
  if (!logSelections.has(selectedRun))
    logSelections.set(selectedRun, new Set());
  return logSelections.get(selectedRun);
}
const logAnchors = new Map();
function updateLogSelection() {
  const selected = selectedLogLines();
  document.querySelectorAll(".log[data-log-index]").forEach((row) => {
    const checked = selected.has(Number(row.dataset.logIndex));
    row.classList.toggle("selected", checked);
    row.setAttribute("aria-selected", String(checked));
    row.querySelector("input").checked = checked;
  });
  const button = $("#copySelectedLogs");
  if (button) {
    button.disabled = !selected.size;
    button.textContent = `Copy selected (${selected.size})`;
  }
}
function selectLogRow(event, index) {
  if (event.type === "keydown" && ![" ", "Enter"].includes(event.key)) return;
  // A text drag remains available for copying part of a message.
  if (
    !event.shiftKey &&
    event.target.type !== "checkbox" &&
    window.getSelection()?.toString()
  )
    return;
  event.preventDefault();
  const selected = selectedLogLines();
  const checked = !selected.has(index);
  const anchor = logAnchors.get(selectedRun);
  if (event.shiftKey && shownLogIndexes.includes(anchor)) {
    const start = shownLogIndexes.indexOf(anchor),
      end = shownLogIndexes.indexOf(index);
    shownLogIndexes
      .slice(Math.min(start, end), Math.max(start, end) + 1)
      .forEach((i) => (checked ? selected.add(i) : selected.delete(i)));
  } else {
    checked ? selected.add(index) : selected.delete(index);
    logAnchors.set(selectedRun, index);
  }
  updateLogSelection();
  // Native checkbox activation is reverted after click cancellation.
  queueMicrotask(updateLogSelection);
}
function selectShownLogs() {
  shownLogIndexes.forEach((index) => selectedLogLines().add(index));
  updateLogSelection();
}
function clearLogSelection() {
  selectedLogLines().clear();
  logAnchors.delete(selectedRun);
  updateLogSelection();
}
async function copySelectedLogs() {
  const all = (state.logs || []).filter(
    (row) => String(row["Run ID"]) === String(selectedRun),
  );
  const selected = selectedLogLines();
  const text = all
    .filter((row, index) => selected.has(index))
    .map(
      (row) =>
        `[${row.Level || "INFO"}] ${row.Stage || ""}: ${displayLogMessage(row.Message)}`,
    )
    .join("\n");
  if (!text) return message("Select log lines first.", "warning");
  try {
    await navigator.clipboard.writeText(text);
    message("Selected log lines copied", "success");
  } catch (error) {
    message(error.message, "error");
  }
}
async function copyLogTextSelection() {
  const text = window.getSelection()?.toString();
  if (!text) return message("Highlight some log text first.", "warning");
  try {
    await navigator.clipboard.writeText(text);
    message("Highlighted text copied", "success");
  } catch (error) {
    message(error.message, "error");
  }
}
function displayLogMessage(value) {
  const text = String(value || "");
  const timing = text.match(/^\[studio-stage-time:(\d+):(\d+)\]$/);
  return timing
    ? `Stage ${timing[1]} completed in ${formatElapsed(Number(timing[2]))}`
    : text;
}
function drawDetail() {
  if (!selectedRecord) {
    $("#detail").innerHTML =
      '<div class="empty">Select an activity to view its status and detailed messages.</div>';
    return;
  }
  const detail = $("#detail");
  const previousScroll = detail.querySelector(".log-viewport")?.scrollTop || 0;
  const r = selectedRecord,
    all = (state.logs || []).filter(
      (x) => String(x["Run ID"] || "") === String(selectedRun),
    ),
    level = $("#logLevel")?.value || "ALL",
    logs =
      level === "ALL"
        ? all
        : all.filter((x) => String(x.Level || "INFO").toUpperCase() === level),
    emptyMessage = all.length
      ? "No messages match this filter."
      : "No log messages were recorded for this run.";
  const detailSignature = JSON.stringify([
    r,
    level,
    all.length,
    all[0],
    all.at(-1),
  ]);
  if (detail.dataset.signature === detailSignature) return;
  const restoreScroll =
    detail.dataset.run === String(selectedRun) &&
    detail.dataset.level === level;
  detail.dataset.signature = detailSignature;
  detail.dataset.run = String(selectedRun);
  detail.dataset.level = level;
  const logIndexes = new Map(all.map((row, index) => [row, index]));
  shownLogIndexes = logs.map((row) => logIndexes.get(row));
  const selected = selectedLogLines();
  $("#detail").innerHTML =
    `<div class="detail-title">${esc(r["Profile ID"])} · ${esc(r.Action)}</div><div class="detail-meta">${esc(String(r.Status || "").replaceAll("-", " "))}　·　Started ${esc(dateLabel(r["Started UTC"]))}<br>Run ID ${esc(r["Run ID"])}</div><div class="summary">${esc(r.Summary || "No summary recorded.")}</div><div class="log-tools"><label class="small" for="logLevel">Show</label><select id="logLevel" aria-label="Filter log severity" onchange="drawDetail()"><option value="ALL" ${level === "ALL" ? "selected" : ""}>All messages (${all.length})</option><option value="ERROR" ${level === "ERROR" ? "selected" : ""}>Errors</option><option value="WARNING" ${level === "WARNING" ? "selected" : ""}>Warnings</option><option value="INFO" ${level === "INFO" ? "selected" : ""}>Info</option></select><button class="btn" onclick="selectShownLogs()">Select shown</button><button class="btn" onclick="clearLogSelection()">Deselect</button><button id="copySelectedLogs" class="btn" onclick="copySelectedLogs()" ${selected.size ? "" : "disabled"}>Copy selected (${selected.size})</button><details class="log-more"><summary class="btn" title="Copy highlighted text, download the complete log, or delete history">More</summary><div class="log-more-actions"><button class="btn" onclick="copyLogTextSelection()">Copy highlight</button><button class="btn" onclick="copyVisibleLogs()">Copy shown</button><a class="btn" href="/run-output?id=${encodeURIComponent(r["Run ID"])}" download title="Download the complete output, including lines outside the compact view">Full log</a><button class="btn danger" onclick="deleteSelected('logs')">Delete all logs</button><button class="btn danger" onclick="deleteSelected('run')">Delete run</button></div></details></div><div class="log-viewport" role="listbox" aria-label="Log messages — click a row or Shift-click a range" aria-multiselectable="true">${logs.length ? logs.map((x) => `<div class="log ${esc(String(x.Level || "INFO").toUpperCase())} ${String(x.Stage || "").toLowerCase().includes("timing") ? "timing" : ""} ${selected.has(logIndexes.get(x)) ? "selected" : ""}" data-log-index="${logIndexes.get(x)}" role="option" tabindex="0" aria-selected="${selected.has(logIndexes.get(x))}" onmousedown="if(event.shiftKey) event.preventDefault()" onclick="selectLogRow(event,${logIndexes.get(x)})" onkeydown="selectLogRow(event,${logIndexes.get(x)})" title="Click to select; Shift-click to select a range. Drag text to highlight a message."><input type="checkbox" aria-label="Select log line ${logIndexes.get(x) + 1}" ${selected.has(logIndexes.get(x)) ? "checked" : ""} tabindex="-1"><span class="log-level">${esc(String(x.Level || "INFO").toUpperCase())}</span><span class="log-stage">${esc(x.Stage || "run")}</span><span class="log-message">${esc(displayLogMessage(x.Message))}</span></div>`).join("") : `<div class="empty">${emptyMessage}</div>`}</div>`;
  if (restoreScroll)
    detail.querySelector(".log-viewport").scrollTop = previousScroll;
}
function selectedProfile() {
  return (
    $("#project")?.value ||
    localStorage.getItem("preferredProfile") ||
    state.projects?.[0]?.["Profile ID"] ||
    ""
  );
}
function projectOptionLabel(project, duplicateNames) {
  const id = project["Profile ID"];
  const displayName = project["Display name"] || id;
  return (
    `${displayName}${duplicateNames.has(displayName) ? ` · ${project["App version"]}` : ""}`
  );
}
function updatePlanMode() {
  $("#createInstallerBtn").textContent = $("#dry").checked
    ? "Preview plan"
    : "Create installer";
  document.body.classList.toggle("plan-mode", $("#dry").checked);
}
function openCreateInstaller() {
  const project =
    (state.projects || []).find((p) => p["Profile ID"] === selectedProfile()) ||
    state.projects?.[0];
  if (!project) return message("Add a project first.", "warning");
  dialog(
    $("#dry").checked ? "Preview build plan" : "Create installer",
    [
      {
        name: "Profile ID",
        label: "Project",
        options: (state.projects || []).map((p) => [
          projectOptionLabel(p, new Set()),
          p["Profile ID"],
        ]),
        value: project["Profile ID"],
      },
      {
        name: "App version",
        label: "Release version",
        hidden: $("#dry").checked,
        value: project["App version"],
        required: true,
      },
      {
        name: "action",
        label: "Create from",
        options: [
          ["Build project and package", "full"],
          ["Use existing build", "package"],
        ],
        value: "full",
      },
      {
        notice: $("#dry").checked
          ? "Uses saved project settings. No downloads, compilation or installer creation; a preview run is saved."
          : "Creates a native installer in your output folder.",
      },
    ],
    "create-installer",
  );
  $("#dialogSubmit").textContent = $("#dry").checked
    ? "Preview plan"
    : "Create installer";
  $("#form")
    .querySelector('[name="Profile ID"]')
    .addEventListener("change", (event) => {
      const selected = state.projects.find(
        (p) => p["Profile ID"] === event.target.value,
      );
      if (selected)
        $("#form").querySelector('[name="App version"]').value =
          selected["App version"];
    });
}
function projectPlatformDetails(project, host = nativeHost) {
  if (host.name === "macos") {
    return {
      architecture: String(project.Architectures || "Not set").split(";")
        .map((value) => ({ arm64: "Apple silicon", x86_64: "Intel" })[value.trim()] || value.trim()).join(" + "),
      platform: project["Minimum macOS"] ? `macOS ${project["Minimum macOS"]}+` : "macOS not set",
    };
  }
  if (host.name === "windows") {
    return {
      architecture: String(project["Windows architectures"] || "x64").split(";")
        .map((value) => ({ x64: "Intel/AMD x64", arm64: "ARM64" })[value.trim()] || value.trim()).join(" + "),
      platform: project["Minimum Windows"] === "10.0.22621" ? "Windows 11 22H2+" : "Windows 10 1809+",
    };
  }
  if (host.name === "linux") {
    const arches = String(project["Linux architectures"] || "x64;arm64").split(";").map((value) => value.trim());
    const baselines = [];
    if (arches.includes("x64")) baselines.push(`x64: Ubuntu ${project["Minimum Linux x64"] === "ubuntu-24.04" ? "24.04 / glibc 2.39+" : "22.04 / glibc 2.35+"}`);
    if (arches.includes("arm64")) baselines.push(`ARM64: Ubuntu ${project["Minimum Linux ARM64"] === "ubuntu-22.04" ? "22.04 / glibc 2.35+" : "24.04 / glibc 2.39+"}`);
    return {
      architecture: arches
        .map((value) => ({ x64: "Intel/AMD x64", arm64: "ARM64" })[value.trim()] || value.trim()).join(" + "),
      platform: baselines.join(" · ") || "Linux baseline not set",
    };
  }
  return {
    architecture: ({ x64: "64-bit (x64)", arm64: "ARM64" })[host.architecture] || host.architecture,
    platform: ({ windows: "Windows", linux: "Linux" })[host.name] || host.name,
  };
}
function updateProject() {
  const id = selectedProfile(),
    project = (state.projects || []).find((x) => x["Profile ID"] === id);
  if (!project) {
    $("#projectMeta").textContent =
      "Choose a project to see its build details.";
    return;
  }
  localStorage.setItem("preferredProfile", id);
  managedProfile = id;
  if (currentView === "build")
    $("#workspaceScope").textContent = project["Display name"] || id;
  if (currentView === "build" && buildSection === "project") {
    drawProjectManager();
    drawRepositoryManager();
  }
  const repos = (state.repositories || []).filter(
    (x) => x["Profile ID"] === id && truth(x.Enabled),
  );
  const { architecture: arch, platform: minimum } = projectPlatformDetails(project),
    version = project["App version"]
      ? `v${project["App version"]}`
      : "Version not set",
    core = project["Core ref"] || "Not set";
  $("#project").title =
    `${project["Display name"] || id} · ${id} · ${version} · Core ${core} · ${arch} · ${minimum}`;
  $("#projectMeta").innerHTML =
    `<span>${esc(version)} · ${esc(arch)} · ${esc(minimum)}</span>`;
  const missing = project["Missing dependencies"] || [];
  const building = state.live?.active && state.live.profile === id;
  $("#buildSummary").innerHTML =
    `<div class="build-intro"><span class="eyebrow">Your next release</span><h2>${esc(project["Display name"])}</h2><div class="build-chips"><span>${esc(version)}</span><span>${esc(arch)}</span><span>${esc(minimum)}</span></div></div><div class="build-health"><span class="health-symbol" aria-hidden="true">${building ? "↻" : missing.length ? "!" : "✓"}</span><button class="build-readiness ${missing.length ? "missing" : "ready"}" onclick="showProjectRequirements()" title="Review the selected project's dependency requirements">${building ? "Build in progress" : missing.length ? `${missing.length} need attention` : "Ready to build"}</button><span class="small">${repos.length} repositories · ${missing.length ? "Setup required" : "Dependencies installed"}</span></div>`;
  const signingStatus = $("#signingStatus");
  if (signingStatus) signingStatus.textContent = state.signing?.configured ? "Configured · Step 7 enabled" : "No credentials · signing step hidden";
  const actions = actionGroupMarkup("Build & package");
  if ($("#actions").innerHTML !== actions) $("#actions").innerHTML = actions;
  drawWorkflowSteps(id);
  const recent = (state.runs || [])
    .filter((run) => run["Profile ID"] === id)
    .slice(-3)
    .reverse();
  $("#recentBuilds").innerHTML = recent.length
    ? recent
        .map(
          (run) =>
            `<button class="recent-run" onclick="showView('activity');selectRun('${esc(run["Run ID"])}',true)"><span>${esc(run.Action)}</span><small>${esc(dateLabel(run["Started UTC"]))}</small><span class="badge ${tag(run.Status)}">${esc(run.Status)}</span></button>`,
        )
        .join("")
    : '<div class="empty">No builds yet.</div>';
}

function drawWorkflowSteps(profile) {
  const live = state.live?.profile === profile ? state.live : null;
  const run =
    live ||
    [...(state.runs || [])]
      .reverse()
      .find((row) => row["Profile ID"] === profile);
  const runId = run?.run_id || run?.["Run ID"];
  const logs =
    live?.output || (state.logs || []).filter((row) => row["Run ID"] === runId);
  const includeSigning = Boolean(state.signing?.configured);
  const statuses = workflowStepStates(run, logs, includeSigning);
  const labels = ["Repositories", "Dependencies", "Check", "Build", "Package", "Verify installer", "Sign installer"];
  const liveDurations = parseWorkflowTimings(logs);
  const estimatesEnabled = localStorage.getItem("estimateStepTimes") !== "false";
  const previousRuns = estimatesEnabled
    ? [...(state.runs || [])].filter((item) =>
        item["Profile ID"] === profile && item.Action === run?.Action &&
        ["succeeded", "success", "completed"].includes(String(item.Status || "").toLowerCase()) &&
        String(item["Run ID"]) !== String(runId),
      ).slice(-3)
    : [];
  const cachedHistory = previousRuns.map((item) => workflowTimingCache.get(String(item["Run ID"])));
  const averageFor = (stage) => {
    const values = cachedHistory.map((timings) => timings?.get(stage)).filter(Number.isFinite);
    return values.length ? Math.round(values.reduce((sum, value) => sum + value, 0) / values.length) : 0;
  };
  const words = {
    pending: "Pending",
    skipped: "Not part of this run",
    preview: "Preview only",
    completed: "Completed",
    running: "Running",
    failed: "Failed",
    interrupted: "Stopped",
    paused: "Paused",
  };
  const markup = statuses
    .map(
      (status, index) => {
        const stage = index + 1;
        const duration = liveDurations.get(stage) || averageFor(stage);
        const activeElapsed = stage === Number(run?.workflowStage)
          ? Number(run.workflowStageElapsedSeconds) || 0
          : 0;
        let detail = words[status];
        if (status === "completed" && duration) detail = `Completed · ${formatElapsed(duration)}`;
        else if (["running", "paused"].includes(status) && activeElapsed)
          detail = `${status === "paused" ? "Paused" : "Running"} · ${formatElapsed(activeElapsed)}`;
        else if (status === "failed" && duration) detail = `Failed · ${formatElapsed(duration)}`;
        else if (status === "pending" && estimatesEnabled)
          detail = duration ? `Estimated · ${formatElapsed(duration)}` : "Estimate after first run";
        const title = `${labels[index]}: ${detail}${duration && status !== "completed" ? ` · Based on recent successful runs` : ""}`;
        return `<div class="workflow-step ${status}" ${status === "running" ? 'aria-current="step"' : ""} title="${esc(title)}"><b class="step-number">${status === "completed" ? "✓" : status === "failed" ? "!" : index + 1}</b><span>${labels[index]}<small>${esc(detail)}</small></span></div>`;
      },
    )
    .join("");
  const container = $("#workflowSteps");
  if (container.dataset.signature !== markup) {
    container.innerHTML = markup;
    container.dataset.signature = markup;
  }
  if (previousRuns.some((item) => !workflowTimingCache.has(String(item["Run ID"])))) {
    Promise.all(previousRuns.map(workflowTimingsForRun)).then(() => {
      if (managedProfile === profile) drawWorkflowSteps(profile);
    });
  }
}

function showProjectRequirements() {
  const project = (state.projects || []).find(
    (p) => p["Profile ID"] === managedProfile,
  );
  if (!project) return;
  dialog(
    "Project dependencies",
    [
      {
        notice: project["Missing dependencies"]?.length
          ? "Missing or mismatched dependencies"
          : "All required dependencies are installed.",
      },
    ],
    "requirements",
  );
  $("#dialogSubmit").hidden = true;
  $("#form").innerHTML +=
    `<div class="field wide requirement-list">${(project["Missing dependencies"] || []).map((item) => `<div><strong>${esc(item.name)}</strong><span>${esc(item.version)} · ${esc(item.reason)}</span></div>`).join("")}<button type="button" class="btn" onclick="closeDialog();showView('dependencies')">Open Dependencies</button></div>`;
}
function drawProjectManager() {
  const profiles = state.projects || [],
    project =
      profiles.find((p) => p["Profile ID"] === managedProfile) || profiles[0];
  $("#projectManagerCount").textContent = "";
  if (!project) {
    $("#projectManagerList").innerHTML =
      '<div class="manager-empty">Add a project profile to start managing builds.</div>';
    return;
  }
  const { architecture: arch, platform } = projectPlatformDetails(project);
  const projectContainer = $("#projectManagerList"),
    projectSignature = JSON.stringify([project, profiles.length]);
  if (projectContainer.dataset.signature === projectSignature) return;
  projectContainer.dataset.signature = projectSignature;
  projectContainer.innerHTML = `<article class="project-card"><div><h2>${esc(project["Display name"])}</h2><span class="small">${esc(arch)} · ${esc(platform)}</span></div><button class="version-button" data-conflict onclick="editProjectVersion()" title="Change app version">v${esc(project["App version"])}</button><div class="row-actions"><button class="readiness-badge ${project["Dependency status"] === "ready" ? "ready" : "missing"}" onclick="showProjectRequirements()" title="Project dependency requirements">${project["Dependency status"] === "ready" ? "Ready" : `${project["Missing dependencies"]?.length || 0} missing`}</button><button class="btn" data-conflict onclick="editProjectSettings()">Settings</button><button class="btn" data-conflict onclick="openProjectMaterials()">Materials &amp; customization</button><button class="btn danger" data-conflict onclick="removeProjectProfile('${esc(project["Profile ID"])}')" ${profiles.length <= 1 ? "disabled" : ""}>Remove</button></div></article>`;
}
function drawRepositoryManager() {
  const profile = managedProfile,
    project = (state.projects || []).find((p) => p["Profile ID"] === profile),
    all = (state.repositories || [])
      .filter((r) => r["Profile ID"] === profile)
      .sort((a, b) => Number(a.Order || 0) - Number(b.Order || 0)),
    query = ($("#pluginSearch")?.value || "").trim().toLowerCase(),
    filter = $("#pluginFilter")?.value || "all";
  const rows = all.filter(
      (r) =>
        (filter === "all" || r.Group === filter) &&
        (!query ||
          `${r.Repository} ${r.Ref} ${r.Group}`.toLowerCase().includes(query)),
    ),
    plugInCount = all.filter((r) => r.Group !== "core").length;
  $("#repositoryManagerCount").textContent =
    `${plugInCount} plug-in${plugInCount === 1 ? "" : "s"} · ${all.filter((r) => r.Group === "core").length} core`;
  if (!project) {
    registerSelectionList("plugins", [], profile);
    $("#repositoryManagerList").innerHTML =
      '<div class="manager-empty">Choose or add a project profile first.</div>';
    return;
  }
  registerSelectionList("plugins", rows, profile + query + filter);
  if (!rows.length) {
    $("#repositoryManagerList").innerHTML =
      `<div class="manager-empty">${all.length ? "No repository pins match your search." : "No plug-ins or data plug-ins yet. Add one to this project."}</div>`;
    return;
  }
  const container = $("#repositoryManagerList"),
    signature = JSON.stringify({
      profile,
      query,
      filter,
      rows,
    });
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  const oldScroll = container.scrollTop;
  container.innerHTML = rows
    .map((row) => {
      const core = row.Group === "core",
        type = core
          ? "Core"
          : row.Group === "data_plugin"
            ? "Data plug-in"
            : "Plug-in",
        args = `'${esc(profile)}','${esc(row.Order)}','${esc(row.Repository)}'`;
      return `<article class="manager-repository selectable-repository ${managerSelections.plugins.selected.has(selectionKey("plugins",row)) ? "selected" : ""}" role="option" tabindex="${core ? -1 : 0}" aria-disabled="${core}" data-selection-kind="plugins" data-selection-key="${esc(selectionKey("plugins",row))}" onclick="selectManagerRow(event,'plugins',${esc(JSON.stringify(selectionKey("plugins",row)))})" onkeydown="selectManagerRow(event,'plugins',${esc(JSON.stringify(selectionKey("plugins",row)))})">${selectionMarkup("plugins",row)}<div class="repo-main"><strong title="${esc(type)} · ${esc(row.Repository)}">${esc(row.Repository)}</strong></div><div class="manager-repo-actions"><button class="version-button repo-version" type="button" data-conflict title="Change ${esc(row.Repository)} branch, tag or commit: ${esc(row.Ref)}" onclick="editRepositoryRef(${args})">${esc(row.Ref || "Set version")}</button>${core ? '<span class="manager-pill">Core</span>' : `<button class="btn danger icon-action" data-conflict aria-label="Remove ${esc(row.Repository)}" title="Remove from this project; local files are kept" onclick="removeProjectRepository('${esc(profile)}','${esc(row.Order)}','${esc(row.Repository)}')">×</button>`}</div></article>`;
    })
    .join("");
  container.scrollTop = oldScroll;
}
function editRepositoryRef(profile, order, repository) {
  const row = (state.repositories || []).find(
    (r) =>
      r["Profile ID"] === profile &&
      String(r.Order) === String(order) &&
      r.Repository === repository,
  );
  if (!row) return message("Repository pin is no longer available", "warning");
  dialog(
    "Change pinned version",
    [
      { name: "Profile ID", value: profile, hidden: true },
      { name: "Order", value: order, hidden: true },
      {
        name: "Repository",
        label: "Repository",
        value: repository,
        readonly: true,
      },
      {
        name: "Clone URL",
        label: "GitHub source",
        value: row["Clone URL"] || "",
        wide: true,
      },
      {
        name: "Ref",
        label: "Branch, tag, or commit",
        value: row.Ref || "",
        required: true,
        refs: true,
      },
    ],
    "repository-edit",
  );
}
async function fetchGitHubRefChoices() {
  const form = $("#form"),
    url = form
      .querySelector('[name="Source URL"],[name="Clone URL"]')
      ?.value?.trim(),
    input = form.querySelector("#refInput"),
    list = $("#githubRefOptions"),
    status = $("#githubRefStatus");
  status.hidden = false;
  if (!url) {
    status.textContent = "Add a GitHub source URL first.";
    return;
  }
  status.textContent = "Loading branches and tags from GitHub…";
  try {
    const refs = await api(`/api/github-refs?url=${encodeURIComponent(url)}`);
    list.innerHTML = [
      ...(input?.dataset.release === "true" ? [] : refs.branches || []).map(
        (x) =>
          `<option value="${esc(x.name)}" label="Branch · ${esc(x.name)}"></option>`,
      ),
      ...(refs.tags || []).map(
        (x) =>
          `<option value="${esc(input?.dataset.release === "true" ? x.name.replace(/^v(?=\d)/, "") : x.name)}" label="Tag · ${esc(x.name)}"></option>`,
      ),
    ].join("");
    status.textContent = `${refs.branches.length} branches and ${refs.tags.length} tags loaded. Select a suggestion or enter any ref.`;
    input?.focus();
  } catch (error) {
    status.textContent = `Could not fetch refs: ${error.message}`;
  }
}

async function confirmedDelete(kind, values, label) {
  const payload = { kind, values };
  const plan = await api("/api/deletion-plan", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  const messageText = `Permanently delete ${label}?\n\n${plan.files.length ? "Files/folders:\n" + plan.files.join("\n") : "No local files were found."}${plan.affectedProjects.length ? "\n\nAffected projects: " + plan.affectedProjects.join(", ") : ""}${plan.protected.length ? "\n\nShared/external paths are protected and will be kept:\n" + plan.protected.join("\n") : ""}\n\nThis cannot be undone.`;
  if (!confirm(messageText)) return false;
  message(`Deleting ${label}…`, "running");
  await api("/api/remove", {
    method: "POST",
    body: JSON.stringify({ ...payload, deleteFiles: true, confirmed: true }),
  });
  await Promise.all([refreshDependencies(), refreshInstallers(), refresh()]);
  message(`${label} deleted`, "success");
  return true;
}
async function deleteInstaller(id) {
  try {
    await confirmedDelete("installer", { id }, "installer");
  } catch (error) {
    message(error.message, "error");
  }
}
async function removeProjectProfile(profile) {
  try {
    await confirmedDelete("project", { "Profile ID": profile }, "project");
  } catch (error) {
    message(error.message, "error");
  }
}
async function removeProjectRepository(profile, order, repository) {
  try {
    await confirmedDelete(
      "repository",
      { "Profile ID": profile, Order: order, Repository: repository },
      repository,
    );
  } catch (error) {
    message(error.message, "error");
  }
}
function renderDependencies() {
  const all = dependencyState.items || [],
    query = ($("#dependencySearch")?.value || "").trim().toLowerCase(),
    filter = $("#dependencyFilter")?.value || "all";
  const items = all.filter(
    (item) =>
      (filter === "all" ||
        (filter === "recipe"
          ? item.kind === "recipe"
          : item.kind === filter)) &&
      (!query ||
        `${item.name} ${item.version} ${item.detail} ${item.linkage} ${item.sourceUrl || ""}`
          .toLowerCase()
          .includes(query)),
  );
  const ready = all.filter((item) => item.installed).length;
  $("#dependencyCount").textContent = `${ready}/${all.length} ready`;
  $("#dependencySummary").textContent = all.length
    ? `${all.length} tracked · ${ready} ready · ${(dependencyState.cacheFolders || []).length} cached versions`
    : "No dependency scripts or libraries found.";
  if (!items.length) {
    $("#dependencyList").dataset.signature = "";
    $("#dependencyList").innerHTML =
      `<div class="dependency-empty">${all.length ? "No dependencies match this search." : "Add a build library or cached source to see it here."}</div>`;
    return;
  }
  const container = $("#dependencyList");
  const signature = JSON.stringify([items, query, filter]);
  if (container.dataset.signature === signature) return;
  container.dataset.signature = signature;
  container.scrollTop = 0;
  container.innerHTML = items
    .map((item, index) => {
      const original = all.indexOf(item),
        kind =
          item.kind === "pin"
            ? "Source"
            : item.kind === "script"
              ? "Build script"
              : "Build library",
        action =
          item.kind === "script"
            ? "Register script"
            : item.kind === "pin"
              ? "Change version"
              : "Edit recipe",
        stateText = item.installed
          ? "Ready"
          : item.kind === "script"
            ? "Needs setup"
            : item.enabled
              ? "Missing"
              : "Paused";
      const blockers = item.requiredBy || [];
      const system = item.systemInstall || {};
      const usingSystem = Boolean(system.compatible);
      const managedPresent = Boolean(item.present) && !usingSystem;
      const canUninstall = Boolean(item.installed) && managedPresent;
      const primaryOperation = item.installed ? "uninstall" : "install";
      const visibleState = usingSystem
        ? "System ready"
        : item.installed
          ? "Ready"
          : item.present
            ? "Needs rebuild"
            : item.enabled
              ? "Not installed"
              : "Paused";
      const installDetail = system.configured
        ? usingSystem
          ? `Using compatible system install: ${system.prefix}`
          : `System install unavailable: ${system.reason}. The managed build will be used.`
        : "";
      return `<article class="dependency-row" style="--row-index:${index}"><div><div class="dependency-main"><span class="dependency-name">${esc(item.name)}</span><span class="dependency-state ${item.installed ? "ready" : ""} ${usingSystem ? "system" : ""}">${visibleState}</span></div><div class="dependency-details"><button data-conflict onclick="editDependencyVersion(${original})" title="Change version">${esc(item.version || "Set version")}</button><span class="type-label">${esc(kind)}</span><span class="usage-count" title="${esc((item.projects || []).map((p) => `${p.name}: ${p.version}`).join(" · ") || "No projects require this dependency")}">${(item.projects || []).length} projects</span>${installDetail ? `<details class="system-install-info"><summary>${usingSystem ? "System install" : "System fallback · Why?"}</summary><span>${esc(installDetail)}</span></details>` : ""}</div></div><div class="dependency-actions"><button class="btn ${canUninstall ? "danger" : "primary"}" data-conflict onclick="dependencyAction(${original},'${usingSystem ? "install" : primaryOperation}')" ${usingSystem ? `disabled title="${esc(installDetail)}"` : item.installed && blockers.length ? `title="Review dependent libraries: ${esc(blockers.join(", "))}"` : ""}>${usingSystem ? "Using system" : item.installed ? "Uninstall" : item.present ? "Rebuild" : "Install"}</button>${managedPresent && !item.installed ? `<button class="btn danger" data-conflict onclick="dependencyAction(${original},'uninstall')" title="Remove the outdated managed files">Remove</button>` : ""}<button class="btn icon-action" data-conflict onclick="manageDependency(${original})" aria-label="Settings for ${esc(item.name)}" title="Settings">⚙</button>${item.installed || item.present ? "" : `<button class="btn danger" data-conflict onclick="removeLibrary(${original})" title="Remove ${esc(item.name)} from the library catalog">Remove</button>`}</div></article>`;
    })
    .join("");
}

async function refreshDependencies() {
  if (dependencyLoading) return;
  dependencyLoading = true;
  $("#dependencySummary").textContent = "Checking local dependency versions…";
  try {
    dependencyState = await api("/api/dependencies");
    dependencyLoaded = true;
    renderDependencies();
  } catch (error) {
    $("#dependencyCount").textContent = "Unavailable";
    $("#dependencySummary").textContent =
      `Could not load dependencies: ${error.message}`;
    $("#dependencyList").innerHTML =
      '<div class="dependency-empty">Check that the installer dashboard is running, then refresh.</div>';
    message("Dependency inventory could not be loaded", "error", error.message);
  } finally {
    dependencyLoading = false;
  }
}
function newPinnedDependency(name = "", existing = null, versionOnly = false) {
  const caches = dependencyState.cacheFolders || [],
    suggested = existing?.sourceUrl || "",
    cacheFolder = existing?.source || "";
  dialog(
    existing ? "Add or upgrade cached source" : "Add dependency source",
    [
      {
        section: "Add a reusable source version",
        help: "Register a version, then use Install in Dependencies.",
      },
      {
        name: "Name",
        label: "Dependency name",
        value: name || existing?.name || "",
        hidden: Boolean(existing),
        required: true,
      },
      {
        name: "Version",
        label: "Branch, tag, or commit",
        value: existing?.version || "",
        required: true,
        refs: true,
      },
      {
        name: "Source URL",
        label: "GitHub repository",
        value: suggested,
        wide: true,
        required: !existing?.source,
      },
      {
        name: "Source folder",
        advanced: true,
        label: "Cache folder (optional)",
        value: cacheFolder,
      },
      {
        name: "Integration",
        advanced: true,
        label: "CMake integration",
        options: ["CPM", "FetchContent"],
        value: existing?.linkage === "FetchContent" ? "FetchContent" : "CPM",
      },
      {
        name: "CMake source variable",
        advanced: true,
        label: "Optional CMake variable",
        value: existing?.cmake_variable || "",
      },
    ],
    "dependency-pin",
  );
  appendUsageFields(existing, versionOnly);
}

function newDependency(seed = {}) {
  const name = seed.Name || "",
    version = seed["Version / commit"] || "",
    source = seed["Source URL"] || "",
    script = seed["Build Script"] || "GENERIC";
  dialog(
    "Add a build library",
    [
      {
        section: "Register a reusable library",
        help: "New recipes get a reusable build script. Existing dependency shell scripts are listed automatically.",
      },
      {
        name: "Name",
        label: "Library name (filled automatically)",
        value: name,
        advanced: true,
      },
      {
        name: "Version / commit",
        label: "Version, branch, or commit",
        value: version,
        required: true,
        refs: true,
      },
      {
        name: "Source URL",
        label: "GitHub repository",
        value: source,
        wide: true,
        required: script === "GENERIC",
      },
      {
        name: "Linkage",
        advanced: true,
        label: "Library type",
        options: ["static", "shared", "both", "header-only", "tool"],
        value: seed.Linkage || "static",
      },
      {
        name: "Build Script",
        advanced: true,
        label: "Build script",
        value: script,
        readonly: true,
      },
      {
        name: "Enabled",
        advanced: true,
        label: "Use in project builds",
        checkbox: true,
        value: true,
      },
      {
        name: "Artifacts JSON",
        advanced: true,
        label: "Expected build outputs",
        value: "[]",
        multiline: true,
        wide: true,
      },
      {
        name: "Runtime Files JSON",
        advanced: true,
        label: "Files copied into the app",
        value: "[]",
        multiline: true,
        wide: true,
      },
      {
        name: "Requires JSON",
        advanced: true,
        label: "Prerequisite library names",
        value: "[]",
        multiline: true,
        wide: true,
      },
      {
        name: "Recipe JSON",
        advanced: true,
        label: "Custom CMake recipe",
        value: "{}",
        multiline: true,
        wide: true,
      },
    ],
    "dependency",
  );
  appendUsageFields(null);
}
async function dependencyAction(index, operation) {
  const item = dependencyState.items[index];
  try {
    const plan = await api("/api/dependency-plan", {method: "POST", body: JSON.stringify({name: item.name, kind: item.kind, operation})});
    if (!plan.order.length) return message(operation === "install" ? "Already installed." : "Already uninstalled.", "success");
    const others = plan.order.filter((name) => name !== item.name);
    const prompt = operation === "install"
      ? (others.length ? `${item.name} needs ${others.join(", ")}. Install these prerequisites first, then ${item.name}?` : `Install ${item.name}?`)
      : (others.length ? `${others.join(", ")} depend on ${item.name}. Uninstall them first, then ${item.name}?` : `Uninstall ${item.name}?`);
    const impact = operation === "uninstall" && plan.projects.length ? `\n\nProjects needing dependency preparation afterwards: ${plan.projects.join(", ")}.` : "";
    if (operation === "uninstall") plan.notes = [...(plan.notes || []), "Installed files will be deleted. Download and build caches are kept for reinstalling."];
    if (!confirm(prompt + "\n\nOrder: " + plan.order.join(" → ") + impact + (plan.notes?.length ? "\n\n" + plan.notes.join("\n") : ""))) return;
    await api("/api/run", {method: "POST", body: JSON.stringify({action: `${operation}-dependency`, profile: "workspace", name: item.name, kind: item.kind, jobs: buildJobs(), portJobs: dependencyPackageJobs(), verboseBuild: $("#verboseBuild").checked, plan: plan.order})});
    message(`${operation === "install" ? "Installing" : "Uninstalling"} ${item.name}`, "running");
    showView("activity");
    dependencyLoaded = false;
    await refresh();
  } catch (error) { message(error.message, "error"); }
}

function appendUsageFields(item, versionOnly = false) {
  const fields = [...schema, ...projectUsageFields(item, versionOnly)];
  dialog($("#dialogTitle").textContent, fields, dialogKind);
}
function projectUsageFields(item, versionOnly = false) {
  const projects = item?.projects || [];
  const fields = [];
  if (projects.length)
    fields.push({
      notice: `Used by ${projects.length} project${projects.length === 1 ? "" : "s"}: ${projects.map((p) => p.name).join(", ")}`,
    });
  if (item?.name === "qt")
    fields.push({
      notice: "Qt is shared across these profiles. Changing its registered version updates each project's Qt requirement and default install folder.",
    });
  else if (item)
    fields.push({
      name: "Update projects",
      label: "When the version changes",
      options: [
        ["Update affected project requirements", "true"],
        ["Keep current project requirements", "false"],
      ],
      value: "true",
    });
  if (!versionOnly)
    fields.push({
      name: "Projects",
      label: "Used by projects",
      multi: true,
      options: (
        dependencyState.projects ||
        (state.projects || []).map((p) => ({
          id: p["Profile ID"],
          name: p["Display name"],
        }))
      ).map((p) => [p.name, p.id]),
      value: projects.map((p) => p.id),
    });
  return fields;
}
function editDependencyVersion(index) {
  const item = dependencyState.items[index];
  if (item.kind === "pin") {
    newPinnedDependency(item.name, item, true);
    return;
  }
  dialog(
    `${item.name} version`,
    [
      { name: "Name", value: item.name, hidden: true },
      {
        name: "Version / commit",
        label: [
          "openmp",
          "lz4",
          "flann",
          "cups",
          "qads",
          "fmt",
          "glfw",
          "libpng",
          "imagemagick",
        ].includes(item.name)
          ? "Release version"
          : item.name === "qt"
            ? "Qt release version"
          : item.name === "hdf5-zlib"
            ? "Library versions"
            : "Version, tag or commit",
        value: item.version,
        required: true,
        refs: ![
          "openmp",
          "lz4",
          "flann",
          "cups",
          "qads",
          "fmt",
          "glfw",
          "libpng",
          "imagemagick",
          "hdf5-zlib",
        ].includes(item.name),
      },
      {
        name: "Source URL",
        label: "Source URL",
        value: item.sourceUrl || "",
        hidden: true,
      },
      ...projectUsageFields(item, true),
    ],
    "dependency-version",
  );
}
async function removeLibrary(index) {
  const item = dependencyState.items[index];
  if (!item || item.installed || item.present) return message("Uninstall this dependency before removing its registration.", "warning");
  try {
    await confirmedDelete(
      item.kind === "pin" ? "dependency-pin" : "dependency",
      { Name: item.name },
      item.name,
    );
  } catch (error) {
    message(error.message, "error");
  }
}
function manageDependency(index) {
  const item = (dependencyState.items || [])[index];
  if (!item) return;
  const systemInstall = item.recipe?.system || {};
  if (item.kind === "pin") {
    newPinnedDependency(item.name, item);
    return;
  }
  if (item.kind === "script") {
    newDependency({
      Name: item.name,
      "Version / commit": item.version === "Unpinned" ? "" : item.version,
      "Source URL": item.sourceUrl || "",
      "Build Script": item.detail,
      Linkage: "shared",
    });
    return;
  }
  dialog(
    `Edit ${item.name}`,
    [
      {
        section: "Version and build recipe",
        help: "Choose a GitHub tag or branch, or type a commit. Other cached versions are kept.",
      },
      {
        name: "Name",
        label: "Dependency name",
        value: item.name,
        readonly: true,
      },
      {
        name: "Version / commit",
        label: "Pinned version or commit",
        value: item.version,
        required: true,
        refs: ![
          "openmp",
          "lz4",
          "flann",
          "cups",
          "qads",
          "fmt",
          "glfw",
          "libpng",
          "imagemagick",
          "hdf5-zlib",
        ].includes(item.name),
      },
      {
        name: "Source URL",
        label: "GitHub source",
        value: item.sourceUrl || "",
        wide: true,
      },
      {
        name: "Enabled",
        label: "Use in project builds",
        checkbox: true,
        value: item.enabled,
      },
      {
        section: "Use an existing system install",
        help: "When enabled, the installer checks the mapped install's version and target architecture. An incompatible mapping falls back to the managed build.",
      },
      {
        name: "System install enabled",
        label: "Prefer a compatible system install",
        checkbox: true,
        value: Boolean(systemInstall.enabled),
      },
      {
        name: "System install prefix",
        label: "System install folder",
        value: systemInstall.prefix || "",
        placeholder: "For example: /usr/local or C:\\Qt\\6.10.3\\msvc2022_64",
        path: true,
        wide: true,
      },
      {
        name: "System install components",
        label: item.name === "qt" ? "Required Qt components" : "Required system components",
        tags: true,
        value: Array.isArray(systemInstall.components)
          ? systemInstall.components
          : item.defaultSystemComponents || [],
        wide: true,
        help: item.name === "qt"
          ? "These components must exist in a mapped system Qt install. This list does not change the managed Qt module set. Add CMake package names such as Qt6Charts."
          : "Optional checks for a mapped install. Add CMake package, pkg-config, or library names that this library needs.",
      },
      ...(item.name === "qt"
        ? [{
            name: "Qt extra modules",
            label: "Additional Qt modules",
            value: item.recipe?.extra_modules || "",
            placeholder: "Leave blank to use the default set. Example: qtcharts",
            help: "Module names are shared across macOS, Windows, and Linux. Separate multiple names with commas or spaces.",
            multiline: true,
            wide: true,
          }]
        : []),
      {
        name: "Linkage",
        label: "Library type",
        options: ["static", "shared", "both", "header-only", "tool"],
        value: item.linkage || "shared",
      },
      {
        name: "Build Script",
        label: "Build script",
        value: item.detail || "GENERIC",
        readonly: true,
      },
      {
        name: "Artifacts JSON",
        label: "Expected build outputs",
        value: JSON.stringify(item.artifacts || []),
        multiline: true,
        wide: true,
      },
      {
        name: "Runtime Files JSON",
        label: "Files copied into the app",
        value: JSON.stringify(item.runtimeArtifacts || []),
        multiline: true,
        wide: true,
      },
      {
        name: "Requires JSON",
        label: "Prerequisite libraries",
        value: JSON.stringify(item.requires || []),
        multiline: true,
        wide: true,
      },
      {
        name: "Recipe JSON",
        label: "Build recipe",
        value: JSON.stringify(item.recipe || {}, null, 2),
        multiline: true,
        wide: true,
      },
    ],
    "dependency-recipe",
  );
  appendUsageFields(item);
}

async function refresh() {
  if (refreshInFlight) return;
  refreshInFlight = true;

  try {
    const previous = state;
    const incoming = await api(
      `/api/state?run=${encodeURIComponent(selectedRun || "")}&logs=${currentView === "activity" ? "1" : "0"}&logRevision=${encodeURIComponent(state.logRevision || "")}`,
    );
    state = {
      ...incoming,
      logs: incoming.logs ?? previous.logs ?? [],
      logRunId: incoming.logRunId ?? previous.logRunId,
      logRevision: incoming.logRevision ?? previous.logRevision,
    };
    const old = selectedRun;
    const select = $("#project"),
      cur =
        pendingProfile ||
        select.value ||
        localStorage.getItem("preferredProfile"),
      projects = state.projects || [],
      names = new Set(
        projects
          .filter(
            (p) =>
              projects.filter(
                (q) =>
                  (q["Display name"] || q["Profile ID"]) ===
                  (p["Display name"] || p["Profile ID"]),
              ).length > 1,
          )
          .map((p) => p["Display name"] || p["Profile ID"]),
      );
    const projectOptions = projects
      .map(
        (p) =>
          `<option value="${esc(p["Profile ID"])}" title="${esc(p["Profile ID"])}">${esc(projectOptionLabel(p, names))}</option>`,
      )
      .join("");
    if (select.dataset.signature !== projectOptions) {
      select.innerHTML = projectOptions;
      select.dataset.signature = projectOptions;
    }
    if (cur && [...select.options].some((o) => o.value === cur))
      select.value = cur;
    if (select.value === pendingProfile) pendingProfile = "";
    updateProject();
    if (!dependencyLoaded && currentView === "dependencies")
      refreshDependencies();
    if (typeof drawFolderSettings === "function") drawFolderSettings();
    if (currentView === "activity") drawRuns();
    if (currentView === "activity") {
      const activeRunId = state.live?.active ? state.live.run_id : "";
      const selectedStillExists = (state.runs || []).some(
        (run) => run["Run ID"] === old,
      );
      const nextRunId =
        (!runDetailPinned && activeRunId) ||
        (selectedStillExists
          ? old
          : state.runs?.at(-1)?.["Run ID"] || "");
      if (nextRunId) selectRun(nextRunId);
    }
    lastRefreshError = "";
    workspaceReady = true;
    document.body.classList.remove("page-loading", "load-failed");
    // Installer inventory is refreshed separately, not on every state poll.
    const active = Boolean(state.live?.active);
    $("#activityIndicator").hidden = !active;
    document.querySelector(".history").classList.toggle("has-current", active);
    drawProgress(active ? state.live : null);
    setBusy(active);
    if (active)
      message(
        state.live.paused
          ? "Build is paused"
          : `${state.live.action} is running`,
        state.live.paused ? "warning" : "running",
        state.live.output?.slice(-1)[0] ||
          "Live output is appearing in Activity",
      );
    else if (state.live) {
      const key = `${state.live.run_id}:${state.live.status}`;
      if (key !== lastStatusKey) {
        lastStatusKey = key;
        dependencyLoaded = false;
        refreshDependencies();
        const tone =
          state.live.status === "failed"
            ? "error"
            : state.live.status === "needs-attention"
              ? "warning"
              : "success";
        message(
          state.live.status === "failed"
            ? "The latest operation failed"
            : state.live.status === "needs-attention"
              ? "Setup needs attention"
              : "The latest operation completed",
          tone,
          state.live.output?.slice(-1)[0] ||
            "Select an activity for the full diagnostic record",
        );
      }
    }
  } catch (e) {
    const description = e.dataRequest
      ? `Workspace could not refresh · ${e.message}`
      : "The interface could not update. Reload this page to get the latest version.";
    if (lastRefreshError !== description) {
      message(description, "error");
      lastRefreshError = description;
    }
    document.body.classList.add("load-failed");
  } finally {
    refreshInFlight = false;
    document.body.classList.remove("page-loading");
    scheduleWorkspacePoll();
  }
}
async function copyRun() {
  if (!selectedRecord) {
    message("Choose an activity to copy its debugging details.", "warning");
    return;
  }
  const r = selectedRecord,
    logs = (state.logs || []).filter((x) => x["Run ID"] === selectedRun);
  const text = [
    "MANIVAULT INSTALLER RUN DETAILS",
    `Project: ${r["Profile ID"]}`,
    `Action: ${r.Action}`,
    `Status: ${r.Status}`,
    `Run ID: ${selectedRun}`,
    `Summary: ${r.Summary || ""}`,
    "",
    "ACTIVITY · FULL LOG",
    ...logs.map((x) => `[${x.Level}] [${x.Stage}] ${x.Message}`),
  ].join("\n");
  try {
    await navigator.clipboard.writeText(text);
    message("Full run and log copied to the clipboard.", "success");
  } catch {
    message(
      "Clipboard access was unavailable. Select and copy the activity details.",
      "warning",
    );
  }
}
async function copyVisibleLogs() {
  if (!selectedRecord) return message("Choose an activity first.", "warning");
  const entries = [...document.querySelectorAll("#detail .log")].map(
    (el) => el.innerText,
  );
  try {
    await navigator.clipboard.writeText(entries.join("\n"));
    message(`${entries.length} visible log entries copied.`, "success");
  } catch {
    message("Clipboard access was unavailable.", "warning");
  }
}
async function deleteSelected(kind) {
  if (!selectedRun || !selectedRecord) return;
  const verb = kind === "run" ? "run and its logs" : "all logs for this run";
  if (!confirm(`Delete ${verb}? This cannot be undone.`)) return;
  try {
    await api("/api/remove", {
      method: "POST",
      body: JSON.stringify({ kind, values: { "Run ID": selectedRun } }),
    });
    logSelections.delete(selectedRun);
    logAnchors.delete(selectedRun);
    selectedRun = null;
    selectedRecord = null;
    await refresh();
    message(
      kind === "run" ? "Run and logs deleted." : "Run logs deleted.",
      "success",
    );
  } catch (e) {
    message(e.message, "error");
  }
}
function showBuildSection(section) {
  buildSection = section;
  localStorage.setItem("buildSection", section);
  showView("build");
}
function showView(view) {
  hideTooltip();
  if (view === "projects") {
    view = "build";
    buildSection = "project";
    localStorage.setItem("buildSection", buildSection);
  }
  if (view !== "activity" && $("#detail").querySelector(".log-viewport")) {
    $("#detail").innerHTML = "";
    $("#detail").dataset.signature = "";
  }
  currentView = view;
  if (view === "installers") refreshInstallers();
  const context = {
    build: [
      "Build workflow",
      (state.projects || []).find(
        (p) => p["Profile ID"] === selectedProfile(),
      )?.["Display name"] || "Selected project",
    ],
    dependencies: ["Dependencies", "Shared across all projects"],
    installers: ["Installers", "Configured Copy to folder"],
    activity: ["Activity", "All projects and workspace operations"],
  }[view];
  document.body.dataset.view = view;
  $("#buildSections").hidden = view !== "build";
  $("#addMenu").hidden = !["build", "dependencies"].includes(view);
  $("#addMenu")
    .querySelectorAll("[data-add-scope]")
    .forEach((el) => (el.hidden = el.dataset.addScope !== view));
  const livePanel = $("#livePanel");
  if (livePanel)
    (view === "build" && buildSection === "workflow"
      ? $("#buildLive")
      : $("#activityLiveSlot")
    ).append(livePanel);
  $("#workspaceTitle").textContent = context[0];
  $("#workspaceScope").textContent = context[1];
  document
    .querySelectorAll(".workspace-view")
    .forEach(
      (el) =>
        (el.hidden =
          view === "build"
            ? el.id !==
              (buildSection === "project" ? "view-projects" : "view-build")
            : el.id !== `view-${view}`),
    );
  document.querySelectorAll(".tab[data-view]").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === view);
    el.setAttribute(
      "aria-current",
      el.dataset.view === view ? "page" : "false",
    );
  });
  document
    .querySelectorAll("[data-build-section]")
    .forEach((el) =>
      el.classList.toggle("active", el.dataset.buildSection === buildSection),
    );
  document.querySelector(".workspace-scroll").scrollTop = 0;
  document.querySelector(".app-layout").scrollTop = 0;
  document.body.dataset.buildSection = buildSection;
  localStorage.setItem("workspaceView", view);
  if (view === "dependencies" && !dependencyLoaded) refreshDependencies();
  if (view === "activity") {
    drawRuns();
    if (state.runs?.length)
      selectRun(selectedRun || state.runs.at(-1)["Run ID"]);
  }
  if (view === "build") updateProject();
}
let themeTransitionTimer;
function setTheme(value) {
  document.body.classList.add("theme-changing");
  clearTimeout(themeTransitionTimer);
  themeTransitionTimer = setTimeout(
    () => document.body.classList.remove("theme-changing"),
    450,
  );
  localStorage.setItem("uiTheme", value);
  applyUiPreferences();
}
document.addEventListener("pointerdown", (event) => {
  const button = event.target.closest(
    "button.btn.primary,button.tab,button.section-tab",
  );
  if (
    !button ||
    button.disabled ||
    document.body.classList.contains("reduce-motion") ||
    matchMedia("(prefers-reduced-motion: reduce)").matches
  )
    return;
  const bounds = button.getBoundingClientRect();
  const wave = document.createElement("i");
  wave.className = "press-wave";
  wave.setAttribute("aria-hidden", "true");
  const size = Math.max(bounds.width, bounds.height) * 2;
  wave.style.width = wave.style.height = `${size}px`;
  wave.style.left = `${event.clientX - bounds.left - size / 2}px`;
  wave.style.top = `${event.clientY - bounds.top - size / 2}px`;
  button.append(wave);
  setTimeout(() => wave.remove(), 500);
});

let knownInstances = [];
let instanceDiscoveryAvailable = true;
async function refreshInstances() {
  try {
    const response = await fetch("/api/instances");
    if (response.status === 404) {
      instanceDiscoveryAvailable = false;
      const health = await fetch("/api/health").then((response) =>
        response.json(),
      );
      knownInstances = [
        {
          pid: health.pid,
          port: health.port,
          current: true,
          responding: true,
          canStop: false,
          terminalCommand: health.terminalCommand || (nativeHost.name === "windows" ? `taskkill /PID ${health.pid} /T /F` : `kill ${health.pid}`),
        },
      ];
    } else {
      if (!response.ok) throw Error("Instance discovery unavailable");
      knownInstances = (await response.json()).instances || [];
      instanceDiscoveryAvailable = true;
    }
    $("#instanceCount").textContent = String(knownInstances.length);
    $("#instanceButton").title =
      `${knownInstances.length} ${instanceDiscoveryAvailable ? "app instance(s) running" : "connected instance; restart app to discover other copies"}. View ports and stop options.`;
  } catch (error) {
    $("#instanceCount").textContent = "?";
  }
}
async function openInstances() {
  await refreshInstances();
  dialog("App instances", [], "instances");
  $("#dialogSubmit").hidden = true;
  $("#form").innerHTML =
    `<div class="field wide instance-help">${instanceDiscoveryAvailable ? "Servers running for your user account on this computer." : "Restart the app after the current build finishes to enable discovery and stop controls."} The last instance is stopped from Terminal.</div><div class="field wide instance-list">${knownInstances.map((item) => `<article class="instance-card"><div><strong>Port ${item.port}${item.current ? " · This window" : ""}</strong><span class="small">PID ${item.pid} · ${item.busy ? "Build running" : item.responding ? "Responding" : "Not responding"}</span><span class="small instance-path" title="${esc(item.workspace || "")}">${esc(item.workspace?.split(/[\\/]/).at(-1) || "Current workspace")}</span></div><div class="row-actions"><button type="button" class="btn" data-safe-while-busy onclick="copyInstanceCommand(${item.pid})" title="Copy a terminal command to stop this process">Terminal command</button><button type="button" class="btn danger" data-safe-while-busy ${item.canStop ? "" : "disabled"} onclick="stopInstance(${item.pid})" title="${item.busy ? "Finish or stop the running build first" : !item.canStop ? "The last instance is protected; use Terminal" : "Stop this app server"}">Stop</button></div></article>`).join("")}</div>`;
}
async function copyInstanceCommand(pid) {
  const instance = knownInstances.find((item) => item.pid === pid);
  await navigator.clipboard.writeText(instance?.terminalCommand || (nativeHost.name === "windows" ? `taskkill /PID ${pid} /T /F` : `kill ${pid}`));
  message("Terminal command copied", "success");
}
async function stopInstance(pid) {
  const target = knownInstances.find((item) => item.pid === pid);
  if (
    !target?.canStop ||
    !confirm(`Stop the app instance on port ${target.port} (PID ${pid})?`)
  )
    return;
  const remaining = knownInstances.find(
    (item) => item.pid !== pid && item.responding,
  );
  try {
    await api("/api/instances/stop", {
      method: "POST",
      body: JSON.stringify({ pid, confirmed: true }),
    });
    if (target.current && remaining) {
      location.assign(`http://127.0.0.1:${remaining.port}/`);
      return;
    }
    await openInstances();
    message("App instance stopped", "success");
  } catch (error) {
    if (target.current && remaining) {
      try {
        await fetch("/api/health", { signal: AbortSignal.timeout(1500) });
      } catch {
        location.assign(`http://127.0.0.1:${remaining.port}/`);
        return;
      }
    }
    message(error.message, "error");
  }
}
let schema = [],
  dialogKind = "";
function dialog(title, fields, kind = "") {
  $("#dialogError").hidden = true;
  $("#addMenu").open = false;
  $("#dialogSubmit").hidden = false;
  if ($("#dialog").open) $("#dialog").close();
  $("#dialogTitle").textContent = title;
  schema = fields;
  const releaseOnly = [
    "openmp",
    "lz4",
    "flann",
    "cups",
    "qads",
    "fmt",
    "glfw",
    "libpng",
    "imagemagick",
  ].includes(fields.find((field) => field.name === "Name")?.value);
  dialogKind =
    kind ||
    (title.startsWith("Create")
      ? "project"
      : title.startsWith("Add a pinned")
        ? "repository"
        : "dependency");
  $("#dialogSubmit").textContent =
    {
      preferences: "Save preferences",
      project: "Create profile",
      "project-edit": "Save settings",
      "create-installer": "Create installer",
      repository: "Add repository",
      "repository-edit": "Save version",
      dependency: "Add build library",
      "dependency-pin": "Save version",
      "dependency-recipe": "Save changes",
      "dependency-version": "Save version",
    }[dialogKind] || "Save";
  $("#form").className = "form";
  $("#form").innerHTML = fields
    .map((f) => {
      if (f.platform && f.platform !== nativeHost.name) {
        if (f.section || f.notice) return "";
        const values = f.multi
          ? f.value || []
          : [f.value == null ? "" : f.value];
        return values
          .map((value) => `<input type="hidden" name="${esc(f.name)}"${f.multi ? ' data-multiple="true"' : ""} value="${esc(value)}">`)
          .join("");
      }
      if (f.hidden)
        return `<input type="hidden" name="${esc(f.name)}" value="${esc(f.value || "")}">`;
      if (f.section)
        return `<div class="form-section"><strong>${esc(f.section)}</strong>${f.help ? `<span>${esc(f.help)}</span>` : ""}</div>`;
      if (f.notice)
        return `<div class="impact-note wide">${esc(f.notice)}</div>`;
      if (f.multi)
        return `<details class="field wide"><summary>${esc(f.label)}</summary><div class="project-checks">${f.options.map((option) => `<label class="check"><input type="checkbox" data-multiple name="${esc(f.name)}" value="${esc(option[1])}" ${(f.value || []).includes(option[1]) ? "checked" : ""}>${esc(option[0])}</label>`).join("")}</div></details>`;
      if (f.checkbox)
        return `<div class="field wide"><label class="check"><input type="checkbox" name="${esc(f.name)}" ${f.value ? "checked" : ""}> ${esc(f.label)}</label></div>`;
      const fieldId = f.refs
        ? "refInput"
        : f.path
          ? `path-${f.name}`
          : `field-${f.name.replace(/[^a-z0-9]/gi, "-")}`;
      const listField = f.multiline && f.name !== "Recipe JSON";
      let fieldValue = f.value || "";
      if (listField) {
        try {
          fieldValue = JSON.parse(fieldValue).join("\n");
        } catch {}
      }
      const input = f.tags
        ? `<div class="component-editor" data-component-editor id="${esc(fieldId)}"><div class="component-tag-list" data-component-list aria-label="Selected components"></div><div class="component-add-row"><input id="${esc(fieldId)}-input" data-component-input aria-label="Add ${esc(f.label)}" placeholder="Type a component name"><button type="button" class="btn" onclick="addSystemComponent('${esc(fieldId)}')">Add</button><button type="button" class="btn" onclick="clearSystemComponents('${esc(fieldId)}')" title="Remove all selected components">Clear all</button></div><small class="component-editor-status" data-component-status role="status" aria-live="polite"></small><input type="hidden" name="${esc(f.name)}" data-component-values value="${esc(JSON.stringify(Array.isArray(f.value) ? f.value : []))}"></div>`
        : f.multiline
        ? `<textarea name="${esc(f.name)}" rows="4" ${f.required ? "required" : ""} placeholder="${esc(f.placeholder || (listField ? "One item per line" : ""))}">${esc(fieldValue)}</textarea>`
        : f.refs
          ? `<div class="ref-picker"><input id="refInput" data-release="${releaseOnly}" name="${esc(f.name)}" list="githubRefOptions" value="${esc(f.value || "")}" ${f.required ? "required" : ""}><button type="button" class="btn" onclick="fetchGitHubRefChoices()">Fetch GitHub refs</button><datalist id="githubRefOptions"></datalist><small id="githubRefStatus" class="small wide" hidden>Fetch available branches and tags or type a commit.</small></div>`
          : f.options
            ? `<select name="${esc(f.name)}">${f.options
                .map((o) => {
                  const value = Array.isArray(o) ? o[1] : o,
                    label = Array.isArray(o) ? o[0] : o;
                  return `<option value="${esc(value)}" ${String(value) === String(f.value) ? "selected" : ""}>${esc(label)}</option>`;
                })
                .join("")}</select>`
            : f.path
              ? `<div class="path-field"><input id="path-${esc(f.name)}" name="${esc(f.name)}" value="${esc(f.value || "")}" ${f.required ? "required" : ""}><button type="button" class="btn" onclick="browsePath('${esc(f.name)}')" title="Choose this folder">Choose…</button><button type="button" class="btn" onclick="openPath('${esc(f.name)}')" title="Open this folder">Open folder</button></div>`
          : `<input name="${esc(f.name)}" value="${esc(f.value || "")}" ${f.required ? "required" : ""} ${f.readonly ? "readonly" : ""} ${f.placeholder ? `placeholder="${esc(f.placeholder)}"` : ""}>`;
      const accessibleInput =
        f.refs || f.path || f.tags
          ? input
          : input.replace(
              /^(<input|<select|<textarea)/,
              `$1 id="${esc(fieldId)}"`,
            );
      if (f.tags)
        return `<details class="field wide component-picker"><summary>${esc(f.label)} · ${(Array.isArray(f.value) ? f.value.length : 0)} selected</summary>${accessibleInput}${f.help ? `<small class="form-help">${esc(f.help)}</small>` : ""}</details>`;
      const field = `<div class="field ${f.wide ? "wide" : ""}"><label for="${esc(fieldId)}">${esc(f.label)}</label>${accessibleInput}${f.help ? `<small class="form-help">${esc(f.help)}</small>` : ""}</div>`;
      return (dialogKind === "project-edit" &&
        ![
          "Display name",
          "App version",
          "Architectures",
          "Minimum macOS",
          "Minimum Windows",
          "Minimum Linux x64",
          "Minimum Linux ARM64",
          "Build type",
        ].includes(f.name)) ||
        f.multiline ||
        ([
          "Source folder",
          "Integration",
          "CMake source variable",
          "Build Script",
        ].includes(f.name) &&
          !f.hidden)
        ? `<details class="field wide"><summary>${esc(f.label)}</summary>${field}</details>`
        : field;
    })
    .join("");
  const sourceInput = $("#form").querySelector('[name="Source URL"]');
  const nameInput = $("#form").querySelector('[name="Name"]');
  if (sourceInput && nameInput && !nameInput.value) {
    nameInput.addEventListener("input", () => (nameInput.dataset.manual = "1"));
    sourceInput.addEventListener("input", () => {
      const match = sourceInput.value
        .trim()
        .match(/github\.com[/:][^/]+\/([^/#?]+)/);
      if (match && !nameInput.dataset.manual)
        nameInput.value = match[1].replace(/\.git$/, "");
    });
  }
  const advanced = fields.filter((field) => field.advanced).map((field) => {
    let container = $("#form").querySelector(`[name="${CSS.escape(field.name)}"]`)?.closest(".field");
    while (container?.parentElement !== $("#form") && container?.parentElement?.closest(".field")) container = container.parentElement.closest(".field");
    return container;
  });
  if (advanced.some(Boolean)) {
    const details = document.createElement("details");
    details.className = "field wide";
    details.innerHTML = '<summary>Advanced settings · automatic defaults</summary><div class="form advanced-fields"></div>';
    const contents = details.querySelector(".advanced-fields");
    for (const field of advanced) if (field) contents.append(field);
    $("#form").append(details);
  }
  if (["dependency", "dependency-pin"].includes(dialogKind) && sourceInput) {
    let suggestionTimer;
    sourceInput.addEventListener("input", () => {
      clearTimeout(suggestionTimer);
      suggestionTimer = setTimeout(async () => {
        const url = sourceInput.value.trim(), input = $("#form").querySelector("#refInput"), status = $("#githubRefStatus");
        if (!/^https:\/\/github\.com\/[^/]+\/[^/]+/.test(url) || !input || input.value) return;
        try {
          const refs = await api("/api/github-refs?url=" + encodeURIComponent(url));
          if (!$("#form").contains(sourceInput) || input.value || sourceInput.value.trim() !== url) return;
          const tags = (refs.tags || []).filter((tag) => /^v?\d+\.\d+(?:\.\d+)?$/.test(tag.name)).sort((a,b) => b.name.localeCompare(a.name, undefined, {numeric:true}));
          const branch = (refs.branches || []).find((branch) => ["main", "master"].includes(branch.name)) || refs.branches?.[0];
          const suggested = tags[0]?.name || refs.tags?.[0]?.name || branch?.sha || branch?.name;
          if (suggested) { input.value = suggested; status.hidden = false; status.textContent = "Suggested version: " + suggested + ". You can change it."; }
        } catch { if (status) { status.hidden = false; status.textContent = "Enter a tag or commit when version suggestions are unavailable."; } }
      }, 650);
    });
  }
  $("#dialog").showModal();
  $("#form").querySelectorAll("[data-component-editor]").forEach((editor) => {
    renderSystemComponentEditor(editor);
    editor.querySelector("[data-component-list]")?.addEventListener("click", (event) => {
      const removeButton = event.target.closest("[data-remove-component]");
      if (removeButton) removeSystemComponent(editor.id, removeButton.dataset.removeComponent);
    });
    editor.querySelector("[data-component-input]")?.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        addSystemComponent(editor.id);
      }
    });
  });
}
function systemComponentValues(editor) {
  try {
    const values = JSON.parse(editor.querySelector("[data-component-values]")?.value || "[]");
    return Array.isArray(values) ? values : [];
  } catch {
    return [];
  }
}
function renderSystemComponentEditor(editor) {
  const hidden = editor.querySelector("[data-component-values]");
  const components = systemComponentValues(editor);
  hidden.value = JSON.stringify(components);
  const summary = editor.closest("details")?.querySelector("summary");
  if (summary) summary.textContent = `${summary.dataset.componentLabel || summary.textContent.split(" · ")[0]} · ${components.length} selected`;
  if (summary && !summary.dataset.componentLabel) summary.dataset.componentLabel = summary.textContent.split(" · ")[0];
  editor.querySelector("[data-component-list]").innerHTML = components.map((component) =>
    `<button type="button" class="component-tag" data-remove-component="${esc(component)}" aria-label="Remove ${esc(component)}" title="Remove ${esc(component)}"><span>${esc(component)}</span><span aria-hidden="true">×</span></button>`,
  ).join("");
}
function addSystemComponent(editorId) {
  const editor = document.getElementById(editorId);
  if (!editor) return;
  const input = editor.querySelector("[data-component-input]");
  const added = input.value.split(/[,;\n]+/).map((value) => value.trim()).filter(Boolean);
  if (!added.length) return;
  const invalid = added.find((value) => !/^[A-Za-z0-9_.:+-]{1,120}$/.test(value));
  const status = editor.querySelector("[data-component-status]");
  if (invalid) {
    status.textContent = `“${invalid}” is not a valid component name. Use letters, numbers, dots, underscores, colons, plus signs, or hyphens.`;
    input.focus();
    return;
  }
  const current = systemComponentValues(editor);
  const values = [...new Set([...current, ...added])];
  const addedCount = values.length - current.length;
  editor.querySelector("[data-component-values]").value = JSON.stringify(values);
  input.value = "";
  status.textContent = addedCount ? `${addedCount} component${addedCount === 1 ? "" : "s"} added.` : "Those components are already selected.";
  renderSystemComponentEditor(editor);
  input.focus();
}
function removeSystemComponent(editorId, component) {
  const editor = document.getElementById(editorId);
  if (!editor) return;
  editor.querySelector("[data-component-values]").value = JSON.stringify(
    systemComponentValues(editor).filter((value) => value !== component),
  );
  editor.querySelector("[data-component-status]").textContent = `${component} removed.`;
  renderSystemComponentEditor(editor);
}
function clearSystemComponents(editorId) {
  const editor = document.getElementById(editorId);
  if (!editor) return;
  editor.querySelector("[data-component-values]").value = "[]";
  editor.querySelector("[data-component-status]").textContent = "All components removed.";
  renderSystemComponentEditor(editor);
  editor.querySelector("[data-component-input]")?.focus();
}
function applyUiPreferences() {
  const theme = localStorage.getItem("uiTheme") || "system",
    resolved =
      theme === "system"
        ? matchMedia("(prefers-color-scheme: dark)").matches
          ? "dark"
          : "light"
        : theme,
    dark = ["dark", "ocean", "graphite", "midnight", "aurora"].includes(
      resolved,
    );
  document.body.dataset.theme = resolved;
  if ($("#themePicker")) $("#themePicker").value = theme;
  document.body.classList.toggle("dark-theme", resolved === "dark");
  document.body.classList.toggle("ocean-theme", resolved === "ocean");
  document.body.classList.toggle("graphite-theme", resolved === "graphite");
  document.body.classList.toggle("sand-theme", resolved === "sand");
  document.body.classList.toggle("forest-theme", resolved === "forest");
  document.body.classList.toggle("sunset-theme", resolved === "sunset");
  document.body.classList.toggle(
    "compact-ui",
    (localStorage.getItem("uiDensity") || "comfortable") === "compact",
  );
  document.body.classList.toggle(
    "reduce-motion",
    (localStorage.getItem("uiMotion") || "standard") === "reduced",
  );
  document.body.classList.toggle(
    "expressive-motion",
    localStorage.getItem("uiMotion") === "expressive",
  );
  document.body.classList.toggle(
    "large-text",
    localStorage.getItem("uiTextSize") === "large",
  );
  document.body.classList.toggle(
    "solid-surfaces",
    localStorage.getItem("uiSurface") === "solid",
  );
}
function openPreferences() {
  dialog(
    "Appearance settings",
    [
      {
        section: "Appearance",
        help: "Appearance and animation preferences are remembered on this browser.",
      },
      {
        name: "density",
        label: "Layout density",
        options: [
          ["Comfortable", "comfortable"],
          ["Compact", "compact"],
        ],
        value: localStorage.getItem("uiDensity") || "comfortable",
      },
      {
        name: "motion",
        label: "Animations",
        options: [
          ["Expressive motion", "expressive"],
          ["Standard motion", "standard"],
          ["Reduced motion", "reduced"],
        ],
        value: localStorage.getItem("uiMotion") || "standard",
      },
      {
        name: "textSize",
        label: "Text size",
        options: [
          ["Standard", "standard"],
          ["Larger", "large"],
        ],
        value: localStorage.getItem("uiTextSize") || "standard",
      },
      {
        name: "surface",
        label: "Surface style",
        options: [
          ["Soft depth", "soft"],
          ["Solid — less transparency", "solid"],
        ],
        value: localStorage.getItem("uiSurface") || "soft",
      },
    ],
    "preferences",
  );
  document
    .querySelectorAll(
      "#dialog button,#dialog input,#dialog select,#dialog textarea",
    )
    .forEach((el) => {
      el.disabled = el.dataset.idleDisabled === "true";
    });
  setBusy(Boolean(state.live?.active));
}
async function browsePath(name) {
  try {
    const data = await api("/api/browse-folder", {
      method: "POST",
      body: JSON.stringify({ name }),
    });
    const field = folderField(name);
    if (field) {
      field.value = data.path;
      field.dispatchEvent(new Event("input", { bubbles: true }));
    }
  } catch (e) {
    if (!/cancel/i.test(e.message)) message(e.message, "error");
  }
}
async function openPath(name) {
  try {
    const field = folderField(name);
    const data = await api("/api/open-folder", {
      method: "POST",
      body: JSON.stringify({ name, path: field?.value || "" }),
    });
    message("Folder opened", "success", data.path);
  } catch (e) {
    message(e.message, "error");
  }
}
document.addEventListener("input", (event) => {
  if (event.target.classList.contains("folder-path")) {
    folderDirty = true;
    $("#saveFolders").disabled = Boolean(state.live?.active);
  }
});
async function testInstallerChanged() {
  folderDirty = true;
  updateFolderModeControls();
  $("#saveFolders").disabled = Boolean(state.live?.active);
  await saveFolderSettings();
}
function closeDialog() {
  if (formSaving) return;
  if (dialogKind === "signing") signingDraft = null;
  $("#dialog").close();
}
function projectTemplateOptions() {
  return (state.projects || []).map((p) => {
    const names = new Set(
      (state.projects || []).map((q) => q["Display name"] || q["Profile ID"]),
    );
    return [projectOptionLabel(p, names), p["Profile ID"]];
  });
}
function newRepository() {
  const p = (state.projects || []).find(
      (x) => x["Profile ID"] === managedProfile,
    ),
    base = String(
      p?.["Repository base URL"] || "https://github.com/ManiVaultStudio",
    ).replace(/\/$/, "");
  dialog(
    "Add a repository",
    [
      {
        section: "Add a repository to this project",
        help: "Pin a branch, tag, or commit. You can fetch current refs from GitHub.",
      },
      {
        name: "Profile ID",
        label: "Project",
        options: (state.projects || []).map((p) => [
          projectOptionLabel(p, new Set()),
          p["Profile ID"],
        ]),
        value: managedProfile,
      },
      {
        name: "Group",
        label: "Repository type",
        options: [
          ["Plug-in", "plugin"],
          ["Data plug-in", "data_plugin"],
        ],
        value: "plugin",
      },
      { name: "Repository", label: "Repository name", required: true },
      {
        name: "Clone URL",
        label: "GitHub source",
        value: base + "/",
        wide: true,
      },
      {
        name: "Ref",
        label: "Branch, tag, or commit",
        value: p?.["Core ref"] || "main",
        required: true,
        refs: true,
      },
    ],
    "repository",
  );
  const repo = $("#form").querySelector('[name="Repository"]'),
    url = $("#form").querySelector('[name="Clone URL"]');
  repo.addEventListener("input", () => {
    if (!url.dataset.touched)
      url.value = base + "/" + repo.value.trim() + ".git";
  });
  url.addEventListener("input", () => {
    url.dataset.touched = "1";
    const match = url.value.trim().match(/github\.com[/:][^/]+\/([^/#?]+)/);
    if (match) repo.value = match[1].replace(/\.git$/, "");
  });
}

function newProject() {
  const templates = state.projects || [],
    defaultTemplate =
      templates.find((p) => p["Profile ID"] === managedProfile) || templates[0];
  dialog(
    "Add a project profile",
    [
      {
        section: "Start from a working project",
        help: "Settings, repository pins, and installer materials are copied from the selected profile. You only need to set the project name, ID, and version.",
      },
      {
        name: "Display name",
        label: "Project name",
        value: "",
        required: true,
      },
      {
        name: "Profile ID",
        label: "Short project ID",
        value: "",
        required: true,
      },
      {
        name: "App version",
        label: "Version",
        value: defaultTemplate?.["App version"] || "1.0.0",
        required: true,
      },
      {
        name: "Template profile",
        label: "Copy settings from",
        options: projectTemplateOptions(),
        value: defaultTemplate?.["Profile ID"] || "",
      },
    ],
    "project",
  );
  const form = $("#form"),
    name = form.querySelector('[name="Display name"]'),
    id = form.querySelector('[name="Profile ID"]'),
    version = form.querySelector('[name="App version"]'),
    template = form.querySelector('[name="Template profile"]');
  let manuallyEdited = false;
  id.addEventListener("input", () => {
    manuallyEdited = true;
  });
  name.addEventListener("input", () => {
    if (!manuallyEdited)
      id.value = name.value
        .toLowerCase()
        .normalize("NFKD")
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "");
  });
  template.addEventListener("change", () => {
    const project = templates.find((p) => p["Profile ID"] === template.value);
    if (project) version.value = project["App version"] || "1.0.0";
  });
}
function editProjectVersion() {
  const project = (state.projects || []).find(
    (p) => p["Profile ID"] === managedProfile,
  );
  if (!project) return;
  dialog(
    "App version",
    [
      { name: "Profile ID", value: project["Profile ID"], hidden: true },
      {
        name: "App version",
        label: "Version",
        value: project["App version"],
        required: true,
      },
    ],
    "project-edit",
  );
}
function editProjectSettings() {
  const p = (state.projects || []).find(
    (item) => item["Profile ID"] === managedProfile,
  );
  if (!p) return message("Choose a project profile first.", "warning");
  dialog(
    `Edit ${p["Display name"]} settings`,
    [
      {
        section: "Project configuration",
        help: "These settings apply to the selected profile only. Repository pins and installer materials are managed in their own tabs.",
      },
      {
        name: "Profile ID",
        label: "Project ID",
        value: p["Profile ID"],
        hidden: true,
      },
      {
        name: "Display name",
        label: "Project name",
        value: p["Display name"],
      },
      {
        name: "Executable name",
        label: "Executable name (without extension)",
        value: p["Executable name"] || p["Display name"],
      },
      {
        notice: "Used for the application executable on all platforms. Windows adds .exe; macOS and Linux use the name without an extension.",
      },
      { name: "App version", label: "Version", value: p["App version"] },
      { section: "macOS", platform: "macos", help: "Universal app architecture and deployment target." },
      {
        name: "Architectures",
        platform: "macos",
        label: "macOS architectures",
        multi: true,
        value: String(p.Architectures || "x86_64;arm64").split(";"),
        options: [["Intel 64-bit (x86_64)", "x86_64"], ["Apple silicon (ARM64)", "arm64"]],
      },
      {
        name: "Minimum macOS",
        platform: "macos",
        label: "Minimum macOS version",
        value: p["Minimum macOS"],
      },
      {
        platform: "macos",
        notice: "macOS builds a universal app from the selected architectures. The minimum macOS version applies to the whole app.",
      },
      { section: "Windows", platform: "windows", help: "Choose the architectures in one setup EXE and the oldest supported Windows release." },
      {
        platform: "windows",
        notice: "Intel/AMD x64 is the standard default. ARM64 can be enabled when you need it; the setup then chooses the native payload when installed. Windows 10 version 1809 is the broadest supported minimum; 32-bit Windows is not supported by the pinned Qt/WebEngine stack.",
      },
      {
        name: "Windows architectures",
        platform: "windows",
        label: "Windows architecture targets",
        multi: true,
        value: String(p["Windows architectures"] || "x64").split(";"),
        options: [["Intel/AMD 64-bit (x64)", "x64"], ["ARM 64-bit (ARM64)", "arm64"]],
      },
      {
        name: "Minimum Windows",
        platform: "windows",
        label: "Minimum Windows version",
        value: p["Minimum Windows"] || "10.0.17763",
        options: [["Windows 10 version 1809 or newer", "10.0.17763"], ["Windows 11 version 22H2 or newer", "10.0.22621"]],
      },
      { section: "Linux", platform: "linux", help: "Choose native AppImage architectures and independent glibc baselines." },
      {
        name: "Linux architectures",
        platform: "linux",
        label: "Linux architecture targets",
        multi: true,
        value: String(p["Linux architectures"] || "x64;arm64").split(";"),
        options: [["Intel/AMD 64-bit (x86_64)", "x64"], ["ARM 64-bit (aarch64)", "arm64"]],
      },
      {
        name: "Minimum Linux x64",
        platform: "linux",
        label: "Minimum Linux version / build baseline (x64)",
        value: p["Minimum Linux x64"] || p["Minimum Linux"] || "ubuntu-22.04",
        options: [["Ubuntu 22.04 · glibc 2.35 (broadest support)", "ubuntu-22.04"], ["Ubuntu 24.04 · glibc 2.39", "ubuntu-24.04"]],
      },
      {
        name: "Minimum Linux ARM64",
        platform: "linux",
        label: "Minimum Linux version / build baseline (ARM64)",
        value: p["Minimum Linux ARM64"] || "ubuntu-24.04",
        options: [["Ubuntu 22.04 · glibc 2.35", "ubuntu-22.04"], ["Ubuntu 24.04 · glibc 2.39 (standard ARM64 baseline)", "ubuntu-24.04"]],
      },
      {
        platform: "linux",
        notice: "Linux uses architecture-specific AppImages. x64 defaults to Ubuntu 22.04 and ARM64 to Ubuntu 24.04; each selection controls its AppImage build baseline. The pinned Qt/WebEngine desktop build does not support 32-bit Linux.",
      },
      {
        name: "Minimum core version",
        label: "Minimum core version",
        value: p["Minimum core version"],
      },
      {
        name: "Core source directory",
        label: "Core source folder (optional)",
        value: p["Core source directory"] || "",
        path: true,
        wide: true,
      },
      {
        name: "Build type",
        label: "Build type",
        options: ["Release", "RelWithDebInfo", "Debug"],
        value: p["Build type"],
      },
      {
        name: "Repository base URL",
        label: "Repository base URL",
        value: p["Repository base URL"],
        wide: true,
      },
      {
        name: "Dependency mode",
        label: "Dependency handling",
        options: [
          ["Build missing only", "if-missing"],
          ["Rebuild all", "always"],
          ["Skip builds", "skip"],
        ],
        value: p["Dependency mode"],
      },
      {
        name: "Customization folder",
        label: "Project installer customization",
        options: [
          ["Enabled", "true"],
          ["Disabled", "false"],
        ],
        value: String(p["Customization folder"]),
      },
      { name: "Qt version", label: "Qt version", value: p["Qt version"] },
      {
        name: "Qt directory",
        hidden: nativeHost.name !== "macos",
        label: "Qt installation folder",
        value: p["Qt directory"],
        wide: true,
      },
      {
        name: "Vulkan SDK version",
        hidden: nativeHost.name !== "macos",
        label: "Vulkan SDK version",
        value: p["Vulkan SDK version"],
      },
      {
        name: "Vulkan SDK directory",
        hidden: nativeHost.name !== "macos",
        label: "Vulkan SDK folder",
        value: p["Vulkan SDK directory"],
        wide: true,
      },
    ],
    "project-edit",
  );
}
async function saveEntry(event) {
  event.preventDefault();
  if (dialogKind === "signing") return saveSigningSettings(event);
  if (dialogKind === "materials") return saveProjectMaterial(event);
  if (formSaving || !$("#form").reportValidity()) return;
  const values = Object.fromEntries(new FormData($("#form")).entries());
  schema
    .filter((field) => field.multiline && field.name !== "Recipe JSON")
    .forEach((field) => {
      values[field.name] = JSON.stringify(
        String(values[field.name] || "")
          .split("\n")
          .map((line) => line.trim())
          .filter(Boolean),
      );
    });
  schema
    .filter((field) => field.multi)
    .forEach((field) => {
      values[field.name] = JSON.stringify(
        new FormData($("#form")).getAll(field.name),
      );
    });
  $("#form")
    .querySelectorAll('input[type="checkbox"]:not([data-multiple])')
    .forEach(
      (input) => (values[input.name] = input.checked ? "true" : "false"),
    );
  if (dialogKind === "preferences") {
    localStorage.setItem("uiDensity", values.density || "comfortable");
    localStorage.setItem("uiMotion", values.motion || "standard");
    localStorage.setItem("uiTextSize", values.textSize || "standard");
    localStorage.setItem("uiSurface", values.surface || "soft");
    applyUiPreferences();
    closeDialog();
    message(
      "Preferences saved",
      "success",
      "Your appearance settings are saved on this browser.",
    );
    return;
  }
  const newSource =
    dialogKind === "dependency-pin" &&
    !schema.find((field) => field.name === "Name")?.hidden;
  const newEntry =
    ["project", "repository", "dependency"].includes(dialogKind) || newSource;
  if (
    newEntry &&
    !confirm(
      `Add this ${dialogKind === "repository" ? "plug-in" : dialogKind === "project" ? "project" : "dependency"} to this computer? ${dialogKind === "project" || dialogKind === "repository" ? "Its repositories will be cloned." : "It will be downloaded and installed."}`,
    )
  )
    return;
  if (dialogKind === "dependency-version" && values.Name === "qt") {
    const currentQt = (dependencyState.items || []).find((item) => item.name === "qt");
    if (currentQt && values["Version / commit"] !== currentQt.version &&
        !confirm(`Change the registered Qt version from ${currentQt.version} to ${values["Version / commit"]}? This updates every project requirement using the current Qt pin. Existing version folders stay cached.`)) return;
  }
  formSaving = true;
  $("#dialogSubmit").disabled = true;
  try {
    if (dialogKind === "create-installer") {
      await api("/api/create-installer", {
        method: "POST",
        body: JSON.stringify({
          profile: values["Profile ID"],
          version: values["App version"],
          action: values.action,
          mode: $("#mode").value,
          reuse: $("#reuse").checked,
          dry: $("#dry").checked,
          jobs: buildJobs(),
          portJobs: dependencyPackageJobs(),
          verboseBuild: $("#verboseBuild").checked,
        }),
      });
      pendingProfile = values["Profile ID"];
      formSaving = false;
      closeDialog();
      buildSection = "workflow";
      showView("build");
      await refresh();
      message(
        $("#dry").checked ? "Previewing build plan" : "Creating installer",
        "running",
      );
      return;
    }
    if (dialogKind === "repository-edit") {
      await api("/api/repository/update", {
        method: "POST",
        body: JSON.stringify({ values }),
      });
      formSaving = false;
      closeDialog();
      await refresh();
      message(
        "Pinned repository version updated",
        "success",
        `${values.Repository} now uses ${values.Ref}.`,
      );
      return;
    }
    if (dialogKind === "project-edit") {
      await api("/api/project/update", {
        method: "POST",
        body: JSON.stringify({ values }),
      });
      formSaving = false;
      closeDialog();
      await refresh();
      message(
        "Project settings saved",
        "success",
        "Only the selected profile was updated.",
      );
      return;
    }
    if (
      dialogKind === "dependency-pin" ||
      dialogKind === "dependency-recipe" ||
      dialogKind === "dependency-version"
    ) {
      await api("/api/dependencies", {
        method: "POST",
        body: JSON.stringify({
          mode: dialogKind === "dependency-pin" ? "pin" : "recipe",
          values,
        }),
      });
      formSaving = false;
      closeDialog();
      message(
        "Dependency settings saved",
        "success",
        "Previous version folders remain available in the shared cache.",
      );
      await refreshDependencies();
      await refresh();
      if (newSource) {
        const index = dependencyState.items.findIndex((item) => item.name === values.Name && item.kind === "pin");
        if (index >= 0) await dependencyAction(index, "install");
      }
      return;
    }
    const route = dialogKind === "settings" ? "/api/settings" : "/api/add";
    await api(route, {
      method: "POST",
      body: JSON.stringify({ kind: dialogKind, values }),
    });
    formSaving = false;
    closeDialog();
    if (dialogKind === "project") {
      pendingProfile = values["Profile ID"];
      showView("projects");
    }
    if (dialogKind === "repository") {
      pendingProfile = values["Profile ID"];
      showView("projects");
    }
    if (dialogKind === "dependency") showView("dependencies");
    const savedMessage =
      {
        settings: "Installer paths saved.",
        project:
          "Project profile created with copied settings and installer materials.",
        repository: "Repository added to the selected project.",
        dependency: "Build library added to the shared recipes.",
      }[dialogKind] || "Saved to the project database.";
    message(savedMessage, "success");
    if (dialogKind === "dependency") await refreshDependencies();
    await refresh();
    if (dialogKind === "dependency") {
      const index = dependencyState.items.findIndex((item) => item.name === values.Name && item.kind === "recipe");
      if (index >= 0) await dependencyAction(index, "install");
      return;
    }
    if (["project", "repository"].includes(dialogKind)) {
      await api("/api/run", {
        method: "POST",
        body: JSON.stringify({ action: "clone", profile: values["Profile ID"], jobs: buildJobs(), portJobs: dependencyPackageJobs(), verboseBuild: $("#verboseBuild").checked }),
      });
      showView("build");
      await refresh();
    }
  } catch (e) {
    $("#dialogError").textContent = e.message;
    $("#dialogError").hidden = false;
    message(e.message, "error");
  } finally {
    formSaving = false;
    $("#dialogSubmit").disabled = false;
  }
}
showView(
  ["build", "projects", "dependencies", "installers", "activity"].includes(
    localStorage.getItem("workspaceView"),
  )
    ? localStorage.getItem("workspaceView")
    : "build",
);
refresh();
refreshInstallers();
refreshInstances();
setInterval(() => {
  if (!document.hidden) refreshInstances();
}, 30000);
function scheduleWorkspacePoll() {
  clearTimeout(pollTimer);
  pollTimer = setTimeout(
    pollWorkspace,
    document.hidden ? 30000 : state.live?.active ? 2000 : 10000,
  );
}
async function pollWorkspace() {
  if (document.hidden) scheduleWorkspacePoll();
  else await refresh();
}
document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    clearTimeout(pollTimer);
    refresh();
  }
});
function buildJobs() {
  const pace = $("#buildPace").value;
  if (pace === "low-memory") return 1;
  if (pace !== "custom") return 0;
  const saved = Number(localStorage.getItem("buildJobs") ?? $("#buildJobs").value ?? 0);
  return Number.isInteger(saved) && saved >= 0 && saved <= 128 ? saved : 0;
}
function dependencyPackageJobs() {
  const pace = $("#buildPace").value;
  if (pace === "low-memory") return 1;
  if (pace === "libraries") return 128;
  if (pace !== "custom") return 0;
  const saved = Number(localStorage.getItem("portJobs") ?? $("#portJobs").value ?? 0);
  return Number.isInteger(saved) && saved >= 0 && saved <= 128 ? saved : 0;
}
function saveNumericBuildOption(element, key, max) {
  if (!element.value.trim()) {
    element.setCustomValidity("");
    localStorage.removeItem(key);
    return;
  }
  const value = Number(element.value);
  if (!Number.isInteger(value) || value < 1 || value > max) {
    element.setCustomValidity(`Enter a whole number from 1 to ${max}, or leave it blank for Automatic.`);
    element.reportValidity();
    element.value = localStorage.getItem(key) || "";
    return;
  }
  element.setCustomValidity("");
  localStorage.setItem(key, String(value));
}
function savedBuildPace() {
  const saved = localStorage.getItem("buildPace");
  if (["balanced", "libraries", "low-memory", "custom"].includes(saved)) return saved;
  const priorLimits = [localStorage.getItem("buildJobs"), localStorage.getItem("portJobs")]
    .map(Number)
    .some((value) => Number.isInteger(value) && value > 0);
  return priorLimits ? "custom" : "balanced";
}
function syncBuildPace() {
  const pace = $("#buildPace").value;
  const custom = pace === "custom";
  $("#customBuildLimits").hidden = !custom;
  const descriptions = {
    balanced: "Automatically chooses a safe worker limit from this computer’s available CPU and memory.",
    libraries: "Uses the same safe total worker budget, but assigns more workers to independent libraries.",
    "low-memory": "Builds one task at a time to reduce memory use. Builds take longer.",
    custom: "Set maximums below. Automatic values remain available by leaving a field blank.",
  };
  $("#buildPaceHelp").textContent = descriptions[pace] || descriptions.balanced;
  localStorage.setItem("buildPace", pace);
}
$("#buildPace").value = savedBuildPace();
$("#buildJobs").value = localStorage.getItem("buildJobs") || "";
$("#portJobs").value = localStorage.getItem("portJobs") || "";
syncBuildPace();
$("#buildPace").addEventListener("change", syncBuildPace);
$("#verboseBuild").checked = localStorage.getItem("verboseBuild") === "true";
$("#buildJobs").addEventListener("change", (event) => saveNumericBuildOption(event.target, "buildJobs", 128));
$("#portJobs").addEventListener("change", (event) => saveNumericBuildOption(event.target, "portJobs", 128));
$("#verboseBuild").addEventListener("change", () => localStorage.setItem("verboseBuild", String($("#verboseBuild").checked)));
const savedMode = localStorage.getItem("dependencyMode");
$("#mode").value = ["if-missing", "always", "skip"].includes(savedMode)
  ? savedMode
  : "if-missing";
$("#reuse").checked = localStorage.getItem("reuseBuild") !== "false";
$("#mode").addEventListener("change", () =>
  localStorage.setItem("dependencyMode", $("#mode").value),
);
$("#reuse").addEventListener("change", () =>
  localStorage.setItem("reuseBuild", String($("#reuse").checked)),
);
applyUiPreferences();
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  if ((localStorage.getItem("uiTheme") || "system") === "system")
    applyUiPreferences();
});

document.addEventListener("click", hideTooltip);
