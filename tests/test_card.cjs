/* Run with node --test tests/test_card.cjs. No browser or npm packages needed. */
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { runInNewContext } = require("node:vm");
const test = require("node:test");
const assert = require("node:assert/strict");

const file = join(__dirname, "../custom_components/syncbox_wled/frontend/syncbox-room-card.js");
const context = { HTMLElement: class {}, customElements: { get: () => true }, window: {} };
const { tvOf, levels, heightAt, moveWithTV, ringColour, drawRing, ringCentre, liftRing, fitPoint, SyncBoxRoomCard, RAINBOW, numberPath } = runInNewContext(
  readFileSync(file, "utf8") + "\n({ tvOf, levels, heightAt, moveWithTV, ringColour, drawRing, ringCentre, liftRing, fitPoint, SyncBoxRoomCard, RAINBOW, numberPath })",
  context
);

function room() {
  return {
    width: 5, depth: 4, height: 2.5,
    tv: { x: 2, y: 1, width: 1.6, angle: 0, bottom: 0.8 },
    objects: [
      { follow_tv: true, points: [{ x: 1, y: 1, z: 0.8 }, { x: 3, y: 1, z: 1.7 }],
        mapping: "zones", cells: [5, 3, 1] },
      { x: 1, y: 2, z: 1 }
    ]
  };
}

test("legacy TV centres vertically and guide snapping is opt in", () => {
  const r = room();
  delete r.tv.bottom;
  const [top, middle, bottom] = levels(tvOf(r));
  assert.ok(Math.abs(top - 1.7) < 1e-6);
  assert.equal(middle, 1.25);
  assert.equal(bottom, 0.8);
  assert.equal(heightAt(1.21, r), 1.21);
  r.snap_height = true;
  assert.equal(heightAt(1.21, r), middle);
  assert.equal(heightAt(1.12, r), 1.12);
});

test("only attached lights move and the strip keeps its colours and order", () => {
  const r = room();
  assert.ok(moveWithTV(r, { ...r.tv, x: 3, y: 2, bottom: 1, angle: 90 }));
  const [strip, lamp] = r.objects;
  assert.deepEqual(strip.points.map(p => [p.x, p.y]), [[3, 3], [3, 1]]);
  assert.ok(Math.abs(strip.points[1].z - 1.9) < 1e-6);
  assert.deepEqual(strip.cells, [5, 3, 1]);
  assert.deepEqual(lamp, { x: 1, y: 2, z: 1 });
});

test("a blocked attachment cancels the entire move", () => {
  const r = room();
  const before = structuredClone(r);
  assert.equal(moveWithTV(r, { ...r.tv, x: 4.5 }), false);
  assert.deepEqual(r, before);
});

test("a wall ring retains its diameter and LED interval when lifted", () => {
  const r = room();
  const o = { points:[{led:0},{led:529}],ring:{start:270,width:1,depth:1,wall:true,facing:90} };
  assert.ok(drawRing(o,{x:0,y:1,z:1.2},r));
  const xs = o.points.map(p=>p.x);
  assert.ok(Math.max(...xs)-Math.min(...xs)<1e-6);
  liftRing(o,3,r.height);
  const zs=o.points.map(p=>p.z);
  assert.equal(Math.max(...zs), r.height);
  assert.equal(Math.min(...zs), r.height-1);
  assert.equal(o.close_led,529);
  assert.equal(o.points[0].led,0);
});

test("a flat ring fits inside an L-shaped room even when dropped in the missing corner", () => {
  const r = room();
  r.walls=[[0,0],[5,0],[5,2],[2,2],[2,4],[0,4]].map(([x,y])=>({x,y}));
  const o={points:[{led:0},{led:529}],ring:{start:270,width:1,depth:1}};
  assert.ok(drawRing(o,{x:4,y:3,z:1},r));
  const centre=ringCentre(o.points);
  for(const p of o.points){
    const q=fitPoint(r,p);
    assert.ok(Math.hypot(q.x-p.x,q.y-p.y)<1e-6);
    assert.ok(Math.abs(Math.hypot(p.x-centre.x,p.y-centre.y)-.5)<1e-6);
  }
});

test("screen-zone preview reflects both halves of a horizontal ring", () => {
  const pattern={cols:6,rows:4,zones:Array.from({length:24},(_,i)=>[10*i,0,0])};
  const ring={start:270,axis:"horizontal",reverse:false};
  const sample=i=>ringColour(pattern,[0,5],i,530,ring)[0];
  assert.equal(sample(0),0);
  assert.equal(sample(265),50);
  assert.ok(Math.abs(sample(1)-sample(529))<1e-6);
});

test("the static preview reuses one frame and live colours are opt-in", () => {
  const c = new SyncBoxRoomCard();
  c._live = {streaming:true, cols:6, rows:4, zones:Array(24).fill([255,0,0])};
  assert.equal(c._zones(), RAINBOW);
  assert.equal(new Set(RAINBOW.zones.map(String)).size,24);
  c._liveColours=true;
  assert.equal(c._zones(),c._live);
  c._live.streaming=false;
  assert.equal(c._zones(),RAINBOW);
});

test("frames and bends stay within their own controller range", () => {
  const frame=[{x:0,y:0},{x:2,y:0},{x:2,y:1},{x:0,y:1}];
  assert.ok(numberPath(frame,100,399,true));
  assert.deepEqual(frame.map(p=>p.led),[100,200,250,350]);
  assert.ok(numberPath(frame,100,300,false));
  assert.deepEqual(frame.map(p=>p.led),[100,180,220,300]);
  assert.equal(numberPath(frame,100,101,false),false);
});

test("matching names overwrite only after confirmation, even from a different draft", async () => {
  const c = new SyncBoxRoomCard(), calls = [], dialogs = [];
  const fields = { layouts: { value: "Movie" }, status: {}, layoutMsg: {}, naming: {}, layoutName: {},
    mixFold: { querySelector: () => ({}) } };
  Object.assign(c, {
    _title: "Den", _entryId: "box-a", _room: {objects: [], area_ref: "hue", area_config: "cfg"},
    _names: ["Movie", "Weekend"], _outputs: [], _layoutName: "Movie",
    _libraryRevision: 3, _revision: 6, _edited: true, _dirty: true, _layoutOptions() {},
    shadowRoot: { getElementById: id => fields[id] },
    _hass: { callWS: async msg => { calls.push(msg); return {revision: 4}; } }
  });
  context.confirm = msg => { dialogs.push(msg); return false; };
  await c._save("Movie", false, ["Film"]);
  assert.match(dialogs[0], /“Movie” in Den/);
  assert.equal(calls.length, 0);
  assert.ok(c._edited);
  fields.layouts.value = "Weekend";
  await c._save("weekend", false, ["Film"]);
  assert.match(dialogs[1], /“Weekend” in Den/);
  assert.equal(calls.length, 0);
  context.confirm = () => true;
  await c._save("weekend", false, ["Film"]);
  assert.equal(calls.length, 1);
  assert.equal(calls[0].entry_id, "box-a");
  assert.equal(calls[0].replace_name, "Weekend");
  assert.equal(calls[0].as_name, "Weekend");
  assert.equal(calls[0].preview_revision, 3);
  assert.equal(calls[0].room.area_config, "cfg");
  assert.deepEqual(calls[0].room.tags, ["Film"]);
  assert.equal(calls[0].trial, false);
  assert.ok(c._dirty);
  await c._save("New", false, ["Film"]);
  assert.equal(calls[1].as_name, "New");
  assert.ok(!("replace_name" in calls[1]));
});

test("Try uses the visible unedited room and asks before temporary output", async () => {
  for (const [code, mode] of [["no_frames","rainbow"],["sync_off","temporary_live"]]) {
    const c = new SyncBoxRoomCard(), calls = [];
    const fields = {layouts: {value:"Another"}, status:{}, trialHint:{}};
    Object.assign(c, {
      _entryId:"box", _room:{objects:[], width:5}, _layoutName:"", _names:[], _dirty:false, _outputs:[],
      shadowRoot:{getElementById:id=>fields[id]}, _showTrial() {},
      _hass:{callWS: async command=>{
        calls.push(command);
        if (!command.trial_mode) throw {code};
        return {mode,token:"trial",seconds:30};
      }}
    });
    context.confirm = () => false;
    await c._save(null,true);
    assert.equal(calls.length,1);
    assert.equal(c._trial,undefined);
    context.confirm = () => true;
    await c._save(null,true);
    assert.equal(calls.length,3);
    assert.equal(calls[2].trial_mode,mode);
    assert.ok(calls[2].trial && !calls[2].source_name);
    assert.equal(calls[2].room.width,5);
    assert.equal(c._trial,"trial");
    assert.equal(c._dirty,false);
  }
});

test("advanced settings follow HA and ignore events from the previous box", async () => {
  const c = new SyncBoxRoomCard(), writes = [];
  const fields = { advancedSync: {}, smoothing: {id:"smoothing", min:"0.05", max:"1", isConnected:true},
    snapThreshold: {id:"snapThreshold", min:"10", max:"255", isConnected:true},
    smoothingValue:{}, snapThresholdValue:{}, syncError:{} };
  c.shadowRoot = { getElementById: id => fields[id] };
  c._entryId = "a";
  c._numbers = {smoothing:"number.fade", snap:"number.jump"};
  c._hass = {states: {"number.fade":{state:"1"}, "number.jump":{state:"80"}},
    callService: async (...args) => writes.push(args)};
  c._bindNumbers();
  assert.equal(fields.snapThreshold.disabled, true);
  c._hass.states["number.fade"].state="0.6";
  c._syncNumbers();
  assert.equal(fields.smoothingValue.value, "0.6");
  assert.equal(fields.snapThreshold.disabled, false);
  assert.equal(writes.length, 0);
  fields.snapThreshold.valueAsNumber=135;
  await fields.snapThreshold.onchange();
  assert.equal(writes[0][2].entity_id,"number.jump");
  assert.equal(writes[0][2].value,135);
  c._entryId = "b";
  await fields.snapThreshold.onchange();
  assert.equal(writes.length,1);
});

const liveCard = (over = {}) => {
  const fields = {status:{}, layoutMsg:{}, trialHint:{}, save:{}, naming:{}, layoutName:{}, workspace:{},
    mixFold:{querySelector: () => ({})}};
  const c = Object.assign(new SyncBoxRoomCard(), {
    _entryId:"box", _room:{objects:[], width:5}, _layoutName:"", _outputs:[], _names:[], _backups:[], _tags:{}, _drafts:new Map(),
    _libraryRevision:"p1", _liveRevision:"l1", _edited:true, _dirty:true,
    _layoutOptions() {}, _drawAll() {}, _build() {}, _showTrial() {}, _loadDraft(room) { this._room = room; },
    shadowRoot:{getElementById:id=>fields[id]}
  }, over);
  return {c, fields};
};

test("Apply asks before replacing a newer live layout, and only covers the version asked about", async () => {
  for (const trial of [false, true]) {
    let live, calls;
    const {c, fields} = liveCard();
    c._hass = {callWS: async m => {
      if (m.type.endsWith("/layout")) return {live_revision:live};
      calls.push(structuredClone(m));
      if (m.live_revision !== live) throw {code:"live_changed"};
      return trial ? {token:"t", seconds:30, mode:"live"} : {revision:"p9", live_revision:"l9"};
    }};
    const attempt = answer => { live = "l2"; calls = []; context.confirm = answer; return c._save(null, trial); };
    await attempt(() => false);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].live_revision, "l1");
    assert.ok(c._dirty && c._edited && !c._trial);
    await attempt(() => { live = "l3"; return true; });  // changed again while the question was open
    assert.deepEqual(calls.map(m => m.live_revision), ["l1", "l2"]);
    assert.match((trial ? fields.trialHint : fields.status).textContent, /changed again/);
    assert.ok(c._dirty && c._edited && !c._trial);
    await attempt(() => true);
    assert.deepEqual(calls.map(m => m.live_revision), ["l1", "l2"]);
    if (trial) assert.equal(c._trial, "t");
    else assert.equal(c._liveRevision, "l9");
    assert.equal(c._libraryRevision, "p1");  // applying says nothing about the presets
    assert.equal(fields.workspace.inert, false);
  }
});

test("a rainbow retry stays tied to the confirmed live layout", async () => {
  const {c} = liveCard(), calls = [];
  c._hass = {callWS: async m => {
    if (m.type.endsWith("/layout")) return {live_revision:"l2"};
    calls.push(structuredClone(m));
    if (m.live_revision !== "l2") throw {code:"live_changed"};
    if (!m.trial_mode) throw {code:"no_frames"};
    return {token:"t", seconds:30, mode:"rainbow"};
  }};
  context.confirm = () => true;
  await c._save(null, true);
  assert.deepEqual(calls.map(m => [m.live_revision, m.trial_mode]), [["l1", undefined], ["l2", undefined], ["l2", "rainbow"]]);
  assert.equal(c._trial, "t");
});

test("a late answer never replaces newer work", async () => {
  const {c, fields} = liveCard({_edited:false, _dirty:false});
  let answer;
  c._hass = {callWS: () => new Promise(done => { answer = done; })};
  fields.layouts = {value:""};
  const opening = c._readLayout("preview", "Gaming");
  assert.equal(fields.workspace.inert, true);
  await c._readLayout("preview", "Movie");  // ignored while the first is loading
  c._room.width = 8;
  c._changed();
  answer({room:{objects:[], width:5}, layouts:["Gaming"], revision:"p2", live_revision:"l2"});
  await opening;
  assert.equal(c._room.width, 8);
  assert.ok(c._edited);
  assert.deepEqual([c._layoutName, c._libraryRevision, c._liveRevision], ["", "p1", "l1"]);
  assert.match(fields.layoutMsg.textContent, /“Gaming” was not opened/);
  assert.equal(fields.workspace.inert, false);
});

test("an unreadable Hue area leaves the drawing and its versions alone", async () => {
  const {c, fields} = liveCard({_edited:false, _dirty:false});
  c._hass = {callWS: async () => ({room:{objects:[]}, outputs:[{id:"hue", type:"hue"}], revision:"p2", live_revision:"l2"})};
  await c._readLayout("preview", "@area:hue");
  assert.match(fields.layoutMsg.textContent, /Can’t read this Hue area/);
  assert.deepEqual([c._room.width, c._libraryRevision, c._liveRevision, c._outputs.length], [5, "p1", "l1", 0]);
});

test("Keep marks only what was tried as saved", async () => {
  for (const [later, keepFails] of [[false, false], [true, false], [false, true]]) {
    const {c, fields} = liveCard();
    c._hass = {callWS: async m => {
      if (!m.type.endsWith("/trial")) return {token:"t", seconds:30, mode:"live"};
      if (keepFails) throw {code:"not_saved", message:"could not save"};
      return {layouts:[], tags:{}, backups:[], revision:"p2", live_revision:"l2"};
    }};
    await c._save(null, true);
    if (later) { c._room.width = 11; c._changed(); }
    await c._finishTrial(true);
    assert.equal(c._trial, null);
    assert.equal(c._edited, later || keepFails);
    assert.equal(c._dirty, later || keepFails);
    assert.equal(c._liveRevision, keepFails ? "l1" : "l2");
    assert.equal(c._libraryRevision, "p1");
    if (keepFails) assert.match(fields.layoutMsg.textContent, /Not kept.*still here/);
    else assert.equal(fields.save.disabled, !later);
  }
});

test("saving a new preset does not make an outdated card look current", async () => {
  for (const stale of [true, false]) {
    const {c} = liveCard();
    c._hass = {callWS: async () => ({layouts:["New"], stale, revision:"p2", live_revision:"l1"})};
    await c._save("New");
    assert.equal(c._libraryRevision, stale ? "p1" : "p2");
  }
});

test("an answer for the previous box or an earlier view is ignored", async () => {
  const actions = {
    keep: c => { c._trial = "t"; return c._finishTrial(true); },
    restore: c => { c._trial = "t"; return c._finishTrial(false); },
    apply: c => c._save(),
    open: c => c._readLayout("preview", "Gaming")
  };
  for (const [name, start] of Object.entries(actions)) for (const fails of [false, true]) {
    const {c, fields} = liveCard({_edited:name !== "open", _drafts:new Map()});
    const other = {_trial:"other box", _names:["Other"], _liveRevision:"l9", _libraryRevision:"p9", _saving:true};
    let done, asked = 0;
    c._hass = {callWS: () => { asked++; return new Promise((yes, no) => { done = fails ? no : yes; }); }};
    const job = start(c);
    // What _init does for a new view. The box can be the same one again.
    Object.assign(c, {_request:Symbol(), ...other});
    fields.layoutMsg.textContent = fields.status.textContent = "untouched";
    done(fails ? {code:3} : {room:{objects:[]}, layouts:["Gaming"], revision:"p2", live_revision:"l2"});
    await job;
    assert.deepEqual(Object.fromEntries(Object.keys(other).map(k => [k, c[k]])), other, name);
    assert.deepEqual([fields.layoutMsg.textContent, fields.status.textContent, asked], ["untouched", "untouched", 1], name);
  }
});

test("without a clear answer the card looks at what is stored", async () => {
  for (const [stored, expected] of [["l1", /live layout didn’t change/], ["l2", /live layout has changed/], [null, /unclear/]]) {
    for (const keep of [true, false]) {
      const {c, fields} = liveCard();
      c._hass = {callWS: async m => {
        if (m.trial) return {token:"t", seconds:30, mode:"live"};
        if (!m.type.endsWith("/layout") || !stored) throw {type:"result", success:false, error:{code:3}};
        return {room:{objects:[]}, layouts:[], revision:"p1", live_revision:stored};
      }};
      if (keep) { await c._save(null, true); await c._finishTrial(true); }
      else await c._save();
      const text = fields[keep ? "layoutMsg" : "status"].textContent;
      assert.match(text, expected);
      assert.match(text, /drawing is still here/);
      assert.doesNotMatch(text, /object Object|previous plan is back|Save failed/);
      // The drawing stays unsaved and based on what it was opened from, so a conflict is still noticed.
      assert.deepEqual([c._edited, c._liveRevision, c._saving], [true, "l1", false]);
    }
  }
});

test("an ended trial is never called restored without looking", async () => {
  // Expired after a restore, after someone else's change, after this card's own Keep, or with no way to look.
  for (const [stored, expected] of [["l1", /had already ended, and the live layout didn’t change/],
    ["l2", /had already ended, but the live layout has changed/], [null, /had already ended, so it’s unclear/]]) {
    const {c, fields} = liveCard();
    c._hass = {callWS: async m => {
      if (m.trial) return {token:"t", seconds:30, mode:"live"};
      if (m.type.endsWith("/trial")) throw {code:"expired", message:"The trial has ended."};
      if (!stored) throw {code:3};
      return {room:{objects:[]}, layouts:[], revision:"p1", live_revision:stored};
    }};
    await c._save(null, true);
    await c._finishTrial(true);
    assert.match(fields.layoutMsg.textContent, expected);
    assert.match(fields.layoutMsg.textContent, /drawing is still here/);
    assert.doesNotMatch(fields.layoutMsg.textContent, /plan is back|Not kept/);
    assert.deepEqual([c._edited, c._liveRevision, c._trial], [true, "l1", null]);
  }
});

test("the end of a trial is compared with the live layout", () => {
  for (const [now, expected] of [["l1", /^Trial ended\. Previous plan restored\.$/], ["l2", /^Trial ended\. The live layout has changed since/]]) {
    const {c, fields} = liveCard();
    for (const id of ["trialBar", "trialClock", "keep", "undoTrial"]) fields[id] ??= {};
    delete c._showTrial;
    Object.assign(c, {_trial:"t", _trialLive:"l1", _live:{live_revision:now}, _saving:false});
    c._showTrial(0);
    assert.match(fields.layoutMsg.textContent, expected);
    assert.equal(c._trial, null);
  }
});

test("Identify says why nothing flashed, next to its switch", async () => {
  for (const fails of [true, false]) {
    const {c, fields} = liveCard({_identify:true});
    fields.identifyMsg = {textContent:"Tap a light to make it flash."};
    c._hass = {callWS: async () => { if (fails) throw {code:"inactive", message:"This light isn’t connected."}; }};
    await c._pulse({output:"lamp", kind:"point"});
    assert.equal(fields.identifyMsg.textContent, fails ? "This light isn’t connected." : "");
  }
});

test("only the latest tap says what Identify did", async () => {
  const replies = [];
  const {c, fields} = liveCard({_identify:true});
  fields.identifyMsg = {textContent:""};
  c._hass = {callWS: () => new Promise((resolve, reject) => replies.push({resolve, reject}))};
  const tap = () => c._pulse({output:"lamp", kind:"point"});
  const refuse = i => replies[i].reject({message:"Only while syncing."});

  let taps = [tap(), tap()];  // a slow Hue bridge, then a plain light that is refused at once
  refuse(1); await taps[1];
  replies[0].resolve(); await taps[0];
  assert.equal(fields.identifyMsg.textContent, "Only while syncing.");

  taps = [tap(), tap()];  // the other way round
  replies[3].resolve(); await taps[1];
  refuse(2); await taps[0];
  assert.equal(fields.identifyMsg.textContent, "");

  taps = [tap()];
  c._setIdentify(false); c._setIdentify(true);
  const hint = fields.identifyMsg.textContent;
  assert.match(hint, /Tap a light/);
  refuse(4); await taps[0];
  assert.equal(fields.identifyMsg.textContent, hint);
  c._setIdentify(false);
  assert.equal(fields.identifyMsg.textContent, "");
});
