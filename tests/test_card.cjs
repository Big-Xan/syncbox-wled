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
    _names: ["Movie", "Weekend", "Before first edit"], _outputs: [], _layoutName: "Movie",
    _libraryRevision: 3, _revision: 6, _edited: true, _dirty: true, _layoutOptions() {},
    shadowRoot: { getElementById: id => fields[id] },
    _hass: { callWS: async msg => { calls.push(msg); return {revision: 4}; } }
  });
  context.confirm = msg => { dialogs.push(msg); return false; };
  await c._save("Before first edit");
  assert.equal(dialogs.length, 0);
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
      _entryId:"box", _room:{objects:[], width:5}, _layoutName:"", _dirty:false, _outputs:[],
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

test("Apply asks before replacing a live layout that changed elsewhere", async () => {
  for (const trial of [false, true]) {
    const c = new SyncBoxRoomCard(), calls = [], fields = {status:{}, layoutMsg:{}, trialHint:{}, save:{}, naming:{}, layoutName:{}};
    Object.assign(c, {
      _entryId:"box", _room:{objects:[]}, _layoutName:"", _outputs:[], _names:[], _liveRevision:5, _edited:true, _dirty:true,
      _layoutOptions() {}, _showTrial() {}, shadowRoot:{getElementById:id=>fields[id]},
      _hass:{callWS: async command=>{
        calls.push(command);
        if ("live_revision" in command) throw {code:"live_changed"};
        return trial ? {token:"t", seconds:30, mode:"live"} : {revision:9, live_revision:8};
      }}
    });
    context.confirm = () => false;
    await c._save(null, trial);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].live_revision, 5);
    assert.ok(c._dirty && c._edited && !c._trial);
    context.confirm = () => true;
    await c._save(null, trial);
    assert.equal(calls.length, 3);
    assert.ok(!("live_revision" in calls[2]));
    if (trial) assert.equal(c._trial, "t");
    else assert.equal(c._liveRevision, 8);
  }
});
