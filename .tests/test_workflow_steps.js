const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(
  require("node:path").join(__dirname, "../ui/app.js"),
  "utf8",
);
const start = source.indexOf("function workflowStepStates(");
const end = source.indexOf("\nconst ", start);
const context = vm.createContext({});
vm.runInContext(source.slice(start, end), context);
context.state = { runs: [], projects: [] };
const states = (run, lines, signing = false) => Array.from(context.workflowStepStates(run, lines, signing));
assert.deepEqual(states({action:"full",active:true},["[studio-stage:3:running]"]),["completed","completed","running","pending","pending","pending"]);
assert.deepEqual(states({action:"full",status:"failed"},["[studio-stage:4:running]","[studio-stage:4:failed]"]),["completed","completed","completed","failed","pending","pending"]);
assert.deepEqual(states({Action:"package",Status:"succeeded"}),["skipped","skipped","skipped","skipped","completed","completed"]);
assert.deepEqual(states({action:"full",status:"dry-run"}),Array(6).fill("preview"));
assert.deepEqual(states({action:"full",status:"interrupted"},["[studio-stage:2:running]"]),["completed","interrupted","pending","pending","pending","pending"]);
assert.deepEqual(states({action:"build",active:true,paused:true},["Configuring CMake..."]),["completed","completed","skipped","paused","skipped","skipped"]);
assert.deepEqual(states({action:"full",status:"failed"}),Array(6).fill("pending"));
assert.equal(states(null,[],false).length,6);
assert.equal(states(null,[],true).length,7);
assert.deepEqual(states({action:"full",active:true},["[studio-stage:7:running]"],true),["completed","completed","completed","completed","completed","completed","running"]);
assert.equal(states({action:"full",status:"succeeded"},[],true)[6],"pending");
assert.equal(states({action:"full",status:"succeeded"},["[studio-stage:7:completed]"],true)[6],"completed");
console.log("Workflow stage checks passed.");
// A compiler counter must never become a shrinking overall progress bar.
const nodes = new Map();
context.$ = (selector) => {
  if (!nodes.has(selector))
    nodes.set(selector, {
      classList: {
        remove() {},
        toggle(name, value) {
          this[name] = value;
        },
      },
      style: {},
      setAttribute() {},
      querySelector() {
        return context.$("#testBar");
      },
    });
  return nodes.get(selector);
};
context.formatElapsed = () => "1m";
const estimateStart = source.indexOf("function progressEstimate(");
const estimateEnd = source.indexOf("\nfunction drawProgress(", estimateStart);
vm.runInContext(source.slice(estimateStart, estimateEnd), context);
vm.runInContext(
  source.slice(
    source.indexOf("function drawProgress("),
    source.indexOf("function tag("),
  ),
  context,
);
context.drawProgress({
  active: true,
  profile: "test",
  action: "full",
  output: ["Configuring CMake...", "[4/10] Compiling a plugin"],
  started: new Date().toISOString(),
});
assert.equal(nodes.get("#testBar").style.width, "100%");
assert.equal(nodes.get("#buildProgress").classList["activity-motion"], true);
assert.equal(nodes.get("#progressEta").textContent, "Time left · estimating from this run");
assert.ok(!nodes.get("#progressPercent").textContent.includes("%"));
context.drawProgress({
  active: true,
  paused: true,
  action: "full",
  output: ["Configuring CMake..."],
});
assert.equal(nodes.get("#buildProgress").classList["activity-motion"], false);
assert.match(nodes.get("#progressEta").textContent, /Paused/);
console.log("Activity indicator checks passed.");

assert.deepEqual(
  states({ action: "full", active: true, workflowStage: 4 }, [
    "[1/2] Compiler task",
  ]),
  ["completed", "completed", "completed", "running", "pending", "pending"],
);
const platformSource = source.slice(source.indexOf('function projectPlatformDetails('), source.indexOf('function updateProject()'));
vm.runInContext(platformSource, context);
const project = {Architectures: 'x86_64;arm64', 'Windows architectures': 'x64',
  'Linux architectures': 'arm64', 'Minimum macOS': '13.3'};
for (const [name, architecture, label] of [['windows', 'x64', '64-bit (x64)'], ['linux', 'arm64', 'ARM64']]) {
  const details = context.projectPlatformDetails(project, {name, architecture});
  assert.equal(details.architecture, name === 'windows' ? 'Intel/AMD x64' : label);
  assert.equal(details.platform, name === 'windows' ? 'Windows 10 1809+' : 'ARM64: Ubuntu 24.04 / glibc 2.39+');
  assert.doesNotMatch(JSON.stringify(details), /Apple silicon|macOS|13\.3/);
}
const macDetails = context.projectPlatformDetails(project, {name: 'macos'});
assert.equal(macDetails.architecture, 'Intel + Apple silicon');
assert.equal(macDetails.platform, 'macOS 13.3+');
console.log('Platform metadata checks passed.');
vm.runInContext(source.slice(source.indexOf('function drawProjectManager()'), source.indexOf('function drawRepositoryManager()')), context);
context.state = {projects: [{...project, 'Profile ID': 'sample', 'Display name': 'Sample', 'App version': '2026.0.0'}]};
context.managedProfile = 'sample';
context.esc = (value) => String(value);
for (const [name, architecture] of [['macos', 'arm64'], ['windows', 'x64'], ['linux', 'arm64']]) {
  context.nativeHost = {name, architecture};
  const card = context.$('#projectManagerList');
  card.dataset = {};
  context.drawProjectManager();
  assert.match(card.innerHTML, /v2026\.0\.0/);
  if (name === 'macos') {
    assert.match(card.innerHTML, /Intel \+ Apple silicon/);
    assert.match(card.innerHTML, /macOS 13\.3\+/);
  } else {
    assert.doesNotMatch(card.innerHTML, /Apple silicon|macOS|13\.3/);
    assert.match(card.innerHTML, name === 'windows' ? /Windows 10 1809\+/ : /ARM64: Ubuntu 24\.04/);
  }
}
console.log('Rendered project card checks passed.');
const selectionNodes = new Map();
const selectionContext = vm.createContext({
  state: {runs: [1,2,3,4,5].map((id) => ({'Run ID': 'r'+id, Status: id===3?'running':'succeeded'}))},
  $: (selector) => {
    if (!selectionNodes.has(selector)) selectionNodes.set(selector,{scrollTop:0,querySelectorAll:()=>[]});
    return selectionNodes.get(selector);
  },
  selectedRun: '',
  selectRun() {},
});
vm.runInContext(source.slice(source.indexOf('const runSelections = new Set();'),source.indexOf('async function deleteSelectedRuns()')),selectionContext);
vm.runInContext('function drawRuns(){updateRunSelectionUI();}',selectionContext);
const selectedIds = () => Array.from(vm.runInContext('[...runSelections]',selectionContext)).sort();
const click = {type:'click',shiftKey:false,preventDefault(){}};
selectionContext.selectActivityRun(click,'r5');
assert.deepEqual(selectedIds(),['r5']);
selectionContext.selectActivityRun({...click,shiftKey:true},'r2');
assert.deepEqual(selectedIds(),['r2','r4','r5']);
selectionContext.selectActivityRun(click,'r4');
assert.deepEqual(selectedIds(),['r2','r5']);
selectionContext.selectActivityRun(click,'r3');
assert.deepEqual(selectedIds(),['r2','r5']);
selectionContext.clearRunSelection();
selectionContext.selectActivityRun(click,'r1');
selectionContext.selectActivityRun({...click,shiftKey:true},'r5');
assert.deepEqual(selectedIds(),['r1','r2','r4','r5']);
const oldOrder=Array.from(selectionContext.orderedActivityRuns(),row=>row['Run ID']);
selectionContext.state.runs.push({'Run ID':'r6',Status:'running'});
assert.deepEqual(Array.from(selectionContext.orderedActivityRuns(),row=>row['Run ID']),[...oldOrder,'r6']);
console.log('Whole-row, Shift range, active-run protection, and stable run ordering checks passed.');
