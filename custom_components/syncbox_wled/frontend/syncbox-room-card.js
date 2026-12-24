/* Sync Box room card: place lights in the room; each follows the part of the screen in its direction.
 *
 *   type: custom:syncbox-room-card
 *   entry_id: <optional, defaults to the first Sync Box>
 *
 * Top-down plan, TV on the front (top) wall. Drag lamps and strip corners; set heights in the side
 * panel. A static rainbow demonstrates each mapping. Live TV colours are opt-in.
 * The maths mirrors roommap.py.
 */
const CEILING = 0.85;
const SNAP = 0.05;
const WALL_SNAP = 0.15;
const PALETTE = ["#4f8cff", "#ff9f43", "#2ecc71", "#e056fd", "#ff6b6b", "#1dd1a1", "#feca57", "#54a0ff"];

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const round = (v, s = SNAP) => Math.round(v / s) * s;
const uid = () => Math.random().toString(36).slice(2, 10);

const INCH = 0.0254;
const WIDTH_PER_INCH = 16 * INCH / Math.hypot(16, 9);

function levels(tv) {
  const h = tv.width * 9 / 16;
  return [tv.bottom + h, tv.bottom + h / 2, tv.bottom];
}

function heightAt(z, room) {
  const value = clamp(z, 0, room.height);
  if (!room.snap_height) return value;
  const nearest = levels(tvOf(room)).reduce((a,b) => Math.abs(a-value) <= Math.abs(b-value) ? a : b);
  return Math.abs(nearest-value) <= 0.065 ? nearest : value;
}

// Rotate around the TV's centre in the floor plan. Vertical offsets use the
// bottom edge. Attachments keep their shape and their existing colour source.
function moveWithTV(room, next) {
  const old = tvOf(room);
  const delta = rad(next.angle - old.angle);
  const cs = Math.cos(delta), sn = Math.sin(delta);
  const moves = [];
  for (const o of room.objects) {
    if (!o.follow_tv) continue;
    for (const p of o.points || [o]) {
      const dx = p.x - old.x, dy = p.y - old.y;
      const q = {x: next.x + dx*cs + dy*sn, y: next.y - dx*sn + dy*cs};
      const z = p.z + next.bottom - old.bottom;
      if (distance(q, fitPoint(room,q)) > 1e-6 || z < -1e-6 || z > room.height+1e-6) return false;
      moves.push([p, {...q, z:clamp(z,0,room.height)}]);
    }
  }
  for (const [p, q] of moves) Object.assign(p, q);
  for(const o of room.objects) if(o.follow_tv && o.ring)
    o.ring.facing=((o.ring.facing||0)+next.angle-old.angle+360)%360;
  room.tv = next;
  return true;
}

const WALLS = ["front", "right", "back", "left"];
const rad = d => d * Math.PI / 180;

// TV = {x, y, angle, width}; angle = direction the screen faces (0 = from the plan's top wall into the room,
// 90 = facing right, ...). Older {wall,pos} / {x} layouts still load. Mirrors roommap.tv_of.
function tvOf(room) {
  const w = room.width, d = room.depth, t = room.tv || {};
  const width = t.width ?? Math.min(65 * WIDTH_PER_INCH, w, room.height * 16/9);
  const bottom = t.bottom ?? Math.max(0,(room.height - width * 9/16) / 2);
  if (t.angle != null && t.y != null) return { x: t.x, y: t.y, angle: ((t.angle % 360) + 360) % 360, width, bottom };
  const wall = WALLS.includes(t.wall) ? t.wall : "front", L = (wall === "front" || wall === "back") ? w : d;
  const pos = t.pos ?? t.x ?? L / 2;
  const [x, y, angle] = { front: [pos, 0, 0], back: [w - pos, d, 180], left: [0, d - pos, 90], right: [w, pos, 270] }[wall];
  return { x, y, angle, width, bottom };
}

// [along, away]: sideways from the TV centre (viewer's right +) and distance in front of it. Mirrors roommap.to_local.
function toLocal(p, room) {
  const t = tvOf(room), a = rad(t.angle), dx = p.x - t.x, dy = p.y - t.y;
  let along = dx * Math.cos(a) - dy * Math.sin(a);
  const away = dx * Math.sin(a) + dy * Math.cos(a);
  if (room.viewer) {
    const sx = room.viewer.x - t.x, sy = room.viewer.y - t.y;
    const distance = sx * Math.sin(a) + sy * Math.cos(a);
    if (distance > 0.05) along -= (sx * Math.cos(a) - sy * Math.sin(a)) * clamp(away / distance, 0, 1);
  }
  return [along, away];
}

const corners = r => r.walls || [{x:0,y:0}, {x:r.width,y:0}, {x:r.width,y:r.depth}, {x:0,y:r.depth}];
const edges = pts => pts.map((p,i) => [p, pts[(i+1)%pts.length]]);
const area = pts => edges(pts).reduce((sum,[a,b]) => sum + a.x*b.y - a.y*b.x, 0) / 2;
const distance = (a,b) => Math.hypot(a.x-b.x, a.y-b.y);
const coords = pts => pts.map(p => `${p.x},${p.y}`).join(" ");

function nearestWall(r, p) {
  const pts = corners(r), sign = Math.sign(area(pts));
  let best;
  for (const [a,b] of edges(pts)) {
    const dx=b.x-a.x, dy=b.y-a.y;
    const t=clamp(((p.x-a.x)*dx + (p.y-a.y)*dy)/(dx*dx+dy*dy),0,1);
    const q={x: a.x+t*dx, y: a.y+t*dy};
    const d=distance(q,p);
    if (!best || d < best.d) best={...q, d, angle:(360+Math.atan2(-sign*dy,sign*dx)*180/Math.PI)%360};
  }
  return best;
}

function fitPoint(r, p, snap = false) {
  const wall = nearestWall(r,p);
  let inside = false;
  for (const [a,b] of edges(corners(r))) {
    if ((a.y > p.y) !== (b.y > p.y) && p.x < a.x + (b.x-a.x)*(p.y-a.y)/(b.y-a.y)) inside = !inside;
  }
  return (!inside || (snap && wall.d < WALL_SNAP)) ? {x:wall.x,y:wall.y} : {x:p.x,y:p.y};
}

// Split crossings and follow the outside face, so overlapping loops form one floor.
function outline(points) {
  const lines = edges(points), vertices = new Map(), eps = 1e-7;
  const node = p => {
    const key = Math.round(p.x*1e6)+","+Math.round(p.y*1e6);
    if (!vertices.has(key)) vertices.set(key,{x:p.x,y:p.y,links:new Set()});
    return vertices.get(key);
  };
  const cross = (a,b) => a.x*b.y-a.y*b.x;
  const diff = (a,b) => ({x:a.x-b.x,y:a.y-b.y});
  for (const [a,b] of lines) {
    if (distance(a,b)<eps) continue;
    const ab=diff(b,a), cuts=[0,1];
    for (const [c,d] of lines) {
      const cd=diff(d,c), ac=diff(c,a), den=cross(ab,cd);
      if (Math.abs(den)<eps) {
        if (Math.abs(cross(ac,ab))<eps) cuts.push(Math.abs(ab.x)>eps ? ac.x/ab.x : ac.y/ab.y);
        continue;
      }
      const u=cross(ac,ab)/den;
      if (u>=-eps && u<=1+eps) cuts.push(cross(ac,cd)/den);
    }
    let prev;
    for (const t of cuts.filter(t=>t>=0 && t<=1).sort((x,y)=>x-y)) {
      const v=node({x:a.x+t*ab.x,y:a.y+t*ab.y});
      if (prev && prev!==v) { prev.links.add(v); v.links.add(prev); }
      prev=v;
    }
  }
  // Retracing a wall can leave a dangling line. Discard edges outside closed faces.
  const tips=[...vertices.values()].filter(v=>v.links.size===1);
  while (tips.length) {
    const tip=tips.pop();
    for(const other of tip.links) {
      other.links.delete(tip);
      if(other.links.size===1) tips.push(other);
    }
    tip.links.clear();
  }
  const start=[...vertices.values()].filter(p=>p.links.size).sort((a,b)=>a.y-b.y || a.x-b.x)[0];
  if (!start) return [];
  const result=[], circle=2*Math.PI;
  let v=start, back=-Math.PI/2;
  do {
    result.push({x:+v.x.toFixed(6),y:+v.y.toFixed(6)});
    const turn = q => (Math.atan2(q.y-v.y,q.x-v.x) - back + 2*circle - eps) % circle;
    const next = [...v.links].sort((a,b)=>turn(a)-turn(b))[0];
    if (!next || result.length>256) return [];
    back=Math.atan2(v.y-next.y,v.x-next.x);
    v=next;
  } while(v!==start);
  return result;
}

function extent(room) {
  const loc = corners(room).map(p => toLocal(p,room));
  return [Math.max(...loc.map(l => Math.abs(l[0])), 1e-6), Math.max(...loc.map(l => l[1]), 1e-6)];
}

function toUV(p, room) {
  const [along, away] = toLocal(p, room), [half, depth] = extent(room);
  const u = clamp(0.5 + along / (2 * half), 0, 1);
  const v = p.z >= CEILING * room.height ? Math.max(0, away) / depth : 1 - p.z / room.height;
  return [u, clamp(v, 0, 1)];
}

function sample(zones, cols, rows, u, v) {
  const fx = clamp(u * cols - 0.5, 0, cols - 1), fy = clamp(v * rows - 0.5, 0, rows - 1);
  const c0 = Math.floor(fx), r0 = Math.floor(fy), c1 = Math.min(c0 + 1, cols - 1), r1 = Math.min(r0 + 1, rows - 1);
  const tx = fx - c0, ty = fy - r0;
  const a = zones[r0 * cols + c0], b = zones[r0 * cols + c1], c = zones[r1 * cols + c0], d = zones[r1 * cols + c1];
  return [0, 1, 2].map(i => (a[i] * (1 - tx) + b[i] * tx) * (1 - ty) + (c[i] * (1 - tx) + d[i] * tx) * ty);
}

function pathPoints(o) {
  const pts = [...o.points];
  if (o.closed && pts.length >= 2 && o.close_led != null) pts.push({ ...pts[0], led: o.close_led });
  return pts;
}

function pathLeds(points, room) {
  const out = new Map();
  for (let s = 0; s + 1 < points.length; s++) {
    const a = points[s], b = points[s + 1], la = a.led | 0, lb = b.led | 0, n = Math.abs(lb - la);
    if (!n) { out.set(la, { ...a }); continue; }
    const step = lb > la ? 1 : -1;
    for (let k = 0; k <= n; k++) {
      const t = k / n;
      out.set(la + k * step, { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, z: a.z + (b.z - a.z) * t });
    }
  }
  return [...out.entries()].sort((p, q) => p[0] - q[0]);
}

// Reuse one still frame for the TV, screen cells and mapped lights.
const RAINBOW = { cols: 6, rows: 4, zones: testPattern(6, 4) };
function testPattern(cols, rows) {
  const z = [];
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const h = (345 + 53*c + 4*r) % 360, l = 0.72 - r * 0.125;
    const k = n => (n + h / 30) % 12, a = .82 * Math.min(l, 1 - l);
    const f = n => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
    z.push([f(0) * 255, f(8) * 255, f(4) * 255]);
  }
  return z;
}

const rgb = c => c ? `rgb(${c.map(v => clamp(Math.round(v), 0, 255)).join(",")})` : null;

const zoneName = i => `c${i%6} r${Math.floor(i/6)}`;
const zoneUV = i => [(i%6+0.5)/6, (Math.floor(i/6)+0.5)/4];
function pickColour(Z, cells, index, count, compress=true) {
  const get = i => sample(Z.zones,Z.cols,Z.rows,...zoneUV(i));
  if (compress && count<cells.length) {
    const values=cells.slice(Math.floor(index*cells.length/count), Math.floor((index+1)*cells.length/count)).map(get);
    return [0,1,2].map(k=>values.reduce((sum,v)=>sum+v[k],0)/values.length);
  }
  const x=index*(cells.length-1)/Math.max(1,count-1), i=Math.floor(x), t=x-i;
  const a=get(cells[i]), b=get(cells[Math.min(i+1,cells.length-1)]);
  return a.map((v,k)=>v*(1-t)+b[k]*t);
}

function ringColour(Z, cells, led, count, ring) {
  const side=ring.width/(2*(ring.width+ring.depth));
  const origin=ring.frame?[0,side,.5,.5+side][Math.floor(ring.start/90)%4]:ring.start/360;
  const direction=ring.reverse?-1:1;
  let phase=(1+origin+direction*led/count)%1;
  if(ring.frame && ring.breaks){
    const bounds=[...ring.breaks.map(n=>n-ring.breaks[0]),count];
    const i=bounds.findIndex(n=>n>led)-1;
    const corner=(4+Math.floor(ring.start/90)+direction*i)%4;
    const frac=(led-bounds[i])/Math.max(1,bounds[i+1]-bounds[i]);
    const len=(corner%2===0)===(direction===1)?side:.5-side;
    phase=(1+[0,side,.5,.5+side][corner]+direction*frac*len)%1;
  }
  if(ring.axis==="around") return pickColour(Z,[...cells,cells[0]],phase,2,false);
  if(ring.frame){
    const x=phase<.5?clamp(phase/side,0,1):clamp((.5+side-phase)/side,0,1);
    const y=clamp((Math.min(phase,1+side-phase)-side)/(.5-side),0,1);
    return pickColour(Z,cells,ring.axis==="horizontal"?x:y,2,false);
  }
  const offset=ring.axis==="horizontal" ? .75 : 0;
  return pickColour(Z,cells,Math.abs((phase-offset+1.5)%1-.5)*2,2,false);
}

function ringCentre(points) {
  const mid=axis=>{
    const values=points.map(p=>p[axis]);
    return (Math.min(...values)+Math.max(...values))/2;
  };
  return {x:mid("x"),y:mid("y"),z:mid("z")};
}

function numberPath(points,first,last,closed) {
  const path=closed?[...points,points[0]]:points;
  const steps=path.length-1;
  if(last-first<steps || steps<1) return false;
  const lengths=[0];
  for(let i=1;i<=steps;i++) lengths.push(lengths[i-1]+distance(path[i],path[i-1]));
  if(!lengths[steps]) return false;
  points[0].led=first;
  for(let i=1;i<points.length;i++){
    const estimate=Math.round(first+(last-first+Number(closed))*lengths[i]/lengths[steps]);
    points[i].led=clamp(estimate,points[i-1].led+1,last-steps+i);
  }
  return true;
}

function drawRing(o, centre, room) {
  const ring=o.ring, ids=pathPoints(o).map(p=>p.led);
  const first=Math.min(...ids), last=Math.max(...ids), count=last-first+1;
  const n=ring.frame?4:Math.min(64,count-1), theta=rad(ring.facing||0);
  const cs=Math.cos(theta),sn=Math.sin(theta);
  let a=ring.width/2, b=ring.depth/2;
  const z=ring.wall?clamp(centre.z,Math.min(b,room.height/2),Math.max(room.height-b,room.height/2)):clamp(centre.z,0,room.height);
  const offsets=Array.from({length:n},(_,i)=>{
    const t=rad(ring.start)+(ring.reverse?-1:1)*2*Math.PI*i/n;
    if(ring.frame){
      const k=(4+Math.round(ring.start/90)+(ring.reverse?-i:i))%4;
      return {u:[-1,1,1,-1][k],v:[-1,-1,1,1][k]};
    }
    return {u:Math.sin(t),v:-Math.cos(t),led:first+Math.round((count-1)*i/n)};
  });
  // Move the complete ellipse into the footprint. Never clamp its individual points.
  for(let attempt=0;attempt<24;attempt++,a*=.86,b*=.86){
    if(ring.frame){
      const path=offsets.map(p=>({x:p.u*a,y:p.v*b}));
      if(!numberPath(path,first,last,true)) return false;
      path.forEach((p,i)=>offsets[i].led=ring.breaks?.[i]??p.led);
    }
    const shape=offsets.map(({u,v,led})=>({
      x:cs*a*u+(ring.wall?0:sn*b*v), y:-sn*a*u+(ring.wall?0:cs*b*v),
      z:ring.wall?clamp(z,b,room.height-b)-b*v:z,led
    }));
    const dx=Math.max(...shape.map(p=>Math.abs(p.x))),dy=Math.max(...shape.map(p=>Math.abs(p.y)));
    if(dx*2>room.width+1e-6 || dy*2>room.depth+1e-6 || (ring.wall && b*2>room.height)) continue;
    const target={x:clamp(centre.x,dx,room.width-dx),y:clamp(centre.y,dy,room.depth-dy)};
    const positions=[target];
    if(room.walls){
      for(let i=0;i<=12;i++) for(let j=0;j<=12;j++)
        positions.push({x:dx+(room.width-2*dx)*i/12,y:dy+(room.depth-2*dy)*j/12});
      positions.sort((p,q)=>distance(p,target)-distance(q,target));
    }
    for(const c of positions){
      const points=shape.map(p=>({...p,x:c.x+p.x,y:c.y+p.y}));
      if(room.walls && points.some(p=>distance(p,fitPoint(room,p))>1e-5)) continue;
      ring.width=2*a; ring.depth=2*b;
      o.points=points; o.closed=true; o.close_led=last;
      return true;
    }
  }
  return false;
}

function liftRing(o,z,height){
  const first=o.points[0],zs=o.points.map(p=>p.z);
  const delta=clamp(z-first.z,-Math.min(...zs),height-Math.max(...zs));
  for(const p of o.points) p.z+=delta;
}

function singleColour(Z,cells,mode) {
  const values=cells.map(i=>pickColour(Z,[i],0,1));
  if(!mode || mode==="average") return pickColour(Z,cells,0,1);
  const score=c=>mode==="brightest" ? .2126*c[0]+.7152*c[1]+.0722*c[2] :
    mode==="vibrant" ? Math.max(...c)-Math.min(...c) :
    -values.reduce((n,v)=>n+v.reduce((s,x,i)=>s+Math.abs(x-c[i]),0),0);
  return values.reduce((a,b)=>score(a)>=score(b)?a:b);
}

// Recovery copies are not presets. The key is longer than any preset name may be, so the two never mix.
const BACKUP = "@backup:"+"-".repeat(48)+":";

// Answers that say for certain that nothing was changed. After any other error the change may still have been made.
const REFUSALS = new Set(["invalid","invalid_format","not_found","unauthorized","outdated","changed","live_changed","busy","area",
  "no_frames","sync_off","expired","not_saved","lost","damaged","unknown_command"]);
// Of those, the ones that also confirm that a trial has ended and the previous plan is back.
// "expired" isn't one: that trial was over already, and the live layout may have been changed since.
const RESTORED = new Set(["not_saved","lost","damaged"]);

class SyncBoxRoomCard extends HTMLElement {
  setConfig(config) {
    const changed = this._config?.entry_id !== config?.entry_id;
    this._config = config || {};
    if (this._started && changed) {
      this._viewEntry=null;
      this._unsubscribe();
      this._entryId = null;
      this._init();
    }
  }
  static getConfigElement() { return document.createElement("syncbox-room-editor"); }
  getCardSize() { return 12; }
  getGridOptions() { return { columns: "full", rows: "auto" }; }  // height follows the content
  static async getStubConfig(hass) {
    try {
      const boxes = await hass.callWS({ type: "syncbox_wled/boxes" });
      if (boxes.length) return { entry_id: boxes[0].id };
    } catch { /* an unloaded integration can still be configured */ }
    return {};
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._started) { this._started = true; this._init(); }
    else this._syncNumbers();
  }

  _syncNumbers() {
    const $=id=>this.shadowRoot.getElementById(id);
    if(!$("advancedSync")) return;
    for(const key of ["smoothing","snap"]){
      const input=$(key==="snap"?"snapThreshold":key);
      if(input.editing || input.pending) continue;
      const state=this._hass.states?.[this._numbers[key]]?.state;
      const available=Number.isFinite(+state) && +state>=+input.min && +state<=+input.max;
      if(available) input.value=state;
      const inactive=key==="snap" && !$("smoothing").disabled && +$("smoothing").value===1;
      input.disabled=!available || inactive;
      const out=$(input.id+"Value");
      const value=available ? input.value : "Unavailable";
      if(out.value!==value) out.value=value;
    }
  }

  _bindNumbers() {
    const entry=this._entryId, $=id=>this.shadowRoot.getElementById(id);
    for(const [key,id] of [["smoothing","smoothing"],["snap","snapThreshold"]]){
      const input=$(id), entity=this._numbers[key];
      input.oninput=()=>{
        input.editing=true;
        $(id+"Value").value=input.value;
      };
      input.onpointercancel=input.onblur=()=>{input.editing=false;this._syncNumbers()};
      input.onchange=async()=>{
        input.editing=false;
        if(!entity || input.disabled || !input.isConnected || entry!==this._entryId || this._numbers[key]!==entity) return;
        input.pending=input.disabled=true;
        const error=$("syncError");
        error.textContent="";
        try {
          await this._hass.callService("number","set_value",{entity_id:entity,value:input.valueAsNumber});
        } catch(e) {
          error.textContent="Couldn’t update this box. "+(e.message||e);
        } finally {
          input.pending=false;
          if(input.isConnected) this._syncNumbers();
        }
      };
    }
    this._syncNumbers();
  }

  connectedCallback() { if (this._started && !this._unsub) this._subscribe(); }
  disconnectedCallback() { this._endDrag?.(); this._unsubscribe(); }

  async _init() {
    // Every answer to an earlier request is now out of date, including its unlock.
    const request = this._request = Symbol();
    this._saving=this._trialOn=false;
    this._trial=this._focused=null;
    const target=this._viewEntry || this._config.entry_id;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<style>${CSS}</style><ha-card><div class="wrap"><div class="msg">Loading room…</div></div></ha-card>`;
    try {
      const res = await this._hass.callWS({ type: "syncbox_wled/room/get", ...(target ? { entry_id: target } : {}) });
      if (request !== this._request) return;
      this._entryId = res.entry_id;
      this._boxes=res.boxes || [];
      this._title = (this._viewEntry ? res.title : this._config.title) || res.title || "Room layout";
      this._activeArea=res.area;
      // Live notifications can advance _revision while the list on screen is stale.
      this._libraryRevision=res.revision;
      this._liveRevision=res.live_revision;
      this._numbers=res.numbers || {};
      this._identify=false;
      this._stepIndex=null;
      this._readLists(res);
      this._layoutName = this._names.includes(res.room.active_copy) ? res.room.active_copy : "";
      this._edited = false;
      this._outputs = res.outputs;
      this._loadDraft(res.room);
      this._cands = res.candidates || { wled: [], lights: [] };
      this._colour = Object.fromEntries(res.outputs.map((o, i) => [o.id, PALETTE[i % PALETTE.length]]));
      this._sel = null;
      this._hover=null;
      this._dirty = false;
      this._liveColours ??= false;
      this._live = null;
      this._build();
      this._subscribe();
      for (const obj of this._room.objects) this._loadPlan(obj);
    } catch (e) {
      if (request !== this._request) return;
      this.shadowRoot.querySelector(".wrap").innerHTML = `<div class="msg err" role="alert">Couldn't load the Sync Box room: ${escapeText(e.message || e)}<br><button id="retry">Try again</button></div>`;
      this.shadowRoot.getElementById("retry").onclick=()=>this._init();
    }
  }

  /** Lists and versions sent with every response. _revision and _liveSeen only track what was announced. */
  _readLists(result) {
    this._names=result.layouts || this._names || [];
    this._tags=result.tags || this._tags || {};
    this._backups=result.backups || this._backups || [];
    this._revision=result.revision;
    this._liveSeen=result.live_revision;
  }

  /** Lock the card while a request is out, so its answer can't land on top of newer work. */
  _setBusy(busy) {
    const box=this.shadowRoot.getElementById("workspace");
    if(busy) this._focused=this.shadowRoot.activeElement;
    this._saving=busy;
    if(!box) return;
    box.inert=busy || !!this._trialOn;
    box.ariaBusy=String(busy);
    if(!busy && !box.inert && this._focused?.isConnected && !this.shadowRoot.activeElement) this._focused.focus({preventScroll:true});
  }

  /** No clear answer to a change: look at what is stored now. The versions this drawing is based on stay as they
      are, so it still can't replace anything unseen. Returns nothing when the card has moved on. */
  async _unclear(request, what, key, before, lead="Home Assistant didn’t confirm this") {
    let now, known;
    try { now=await this._hass.callWS({type:"syncbox_wled/room/layout",entry_id:this._entryId,name:"",action:"preview"}); }
    catch(err) { if(["lost","damaged"].includes(err.code)) known=err.message; }
    if(request!==this._request) return;
    if(!now) return known || `${lead}, so it’s unclear whether ${what} changed. Reload the page before you change anything else.`;
    this._readLists(now);
    this._layoutOptions();
    const have=what==="your presets"?"have":"has";
    return now[key]===before ? `${lead}, and ${what} didn’t change. Try again.` :
      `${lead}, but ${what} ${have} changed. Open ${what==="your presets"?"the preset":"Live layout"} to check it.`;
  }

  _layoutTitle(key) {
    if(key.startsWith(BACKUP)) return this._backups.find(b=>BACKUP+b.id===key)?.title || "Backup";
    return key.startsWith("@area:") ? this._out(key.slice(6))?.title || "Hue area" : key || "Live layout";
  }

  _loadDraft(room) {
    this._room = structuredClone(room);
    const r=this._room;
    delete r.active_copy;
    const area=this._out(r.area_ref || this._activeArea);
    if(area?.type==="hue" && !r.area_ref) {
      r.area_ref=area.id;
      r.area_config=area.area;
    }
    if(area?.type==="hue") r.levels??={};
    r.pause_unplaced ??= r.objects.length > 0;
    r.preserve_segments ??= !r.objects.length;
    r.snap_tv ??= true;
    r.guides ??= true;
    r.snap_height ??= false;
    r.tv = tvOf(r);
    r.units ??= this._hass.config?.unit_system?.length==="mi" ? "imperial" : "metric";
    this._segmentCheck=null;
    this._stripDraft=null;
    this._drawing = this._sel = this._hover = null;
    this._angled = true;
    this._camera=0;
    this._elevation = false;
    this._plans = new Map();
    this._drafts = new Map();
    this._stripTools=false;
    this._zoneTools=false;
    this._addNote = "";
    for (const o of r.objects) {
      o.mapping ??= "position";
      if(o.inherit && !o.follow_tv) this._huePosition(o);
      const p=o.points, n=p?.length || 0;
      if (o.kind==="path" && !o.closed && !o.channels && n>=4 &&
          p[0].x===p[n-1].x && p[0].y===p[n-1].y && p[0].z===p[n-1].z) {
        o.closed=true; o.close_led=p.pop().led;
      }
    }
  }

  async _subscribe() {
    if (!this.isConnected || !this._entryId || this._unsub) return;
    const request = this._subscription = Symbol();
    try {
      const unsubscribe = await this._hass.connection.subscribeMessage(m => { if (request !== this._subscription) return; this._live = m; this._activeArea=m.area;
        const hue=this._out(m.area);
        if(m.positions && hue?.channels){
          for(const c of hue.channels){
            const data=m.positions[c.channel];
            if(!data || c.member!==data.member) continue;
            c.position=data.position;
            if(!c.override) c.cells=[Math.round((1-c.position.z)*1.5)*6+Math.round((1+c.position.x)*2.5)];
          }
          if(!this._endDrag){
            for(const o of this._room.objects) if(o.output===m.area && o.inherit && !o.follow_tv) this._huePosition(o);
            this._drawPlan();
          }
        }
        this._showTrial(m.trial);
        if((m.revision!==this._revision || m.live_revision!==this._liveSeen) && !this._saving && !this._trial && !this._dirty && !this._drawing && !this._drafts.size && this.shadowRoot.getElementById("naming")?.hidden) {
          this._unsubscribe(); this._init();
          return;
        }
        this._revision=m.revision; this._liveSeen=m.live_revision;
        this._paintColours(); },
        { type: "syncbox_wled/room/live", entry_id: this._entryId, colours: this._liveColours });
      if (request !== this._subscription) unsubscribe();
      else this._unsub = unsubscribe;
    } catch (e) { /* card still works without live colours */ }
  }
  _unsubscribe() { this._subscription = null; if (this._unsub) { this._unsub(); this._unsub = null; } }

  /* ------------------------------------------------------------------ units (storage is always metres) */
  get _imp() { return this._room.units === "imperial"; }
  get _u() { return this._imp ? "ft" : "m"; }
  _d(m) { return +(m * (this._imp ? 3.28084 : 1)).toFixed(2); }      // metres -> display
  _m(v) { return (+v) / (this._imp ? 3.28084 : 1); }                  // display -> metres
  get _step() { return this._imp ? 0.1 : 0.05; }
  get _measureUnit() { return this._imp ? "in" : "cm"; }
  _measure(m) { return +(m / (this._imp ? INCH : 0.01)).toFixed(1); }
  get _b() { return 0; }   // everything stays inside the room

  /* ------------------------------------------------------------------ data helpers */
  _out(id) { return this._outputs.find(o => o.id === id); }
  _objName(o) {
    const out = this._out(o.output);
    if (!out) return "(removed output)";
    if (out.type === "hue") {
      const ch = (out.channels || []).find(c => c.channel === o.channel);
      if (o.channels) return (out.channels?.find(c=>c.channel===o.channels[0])?.name || "Hue strip") + " · " + out.title;
      return ch ? ch.name : `${out.title} ch ${o.channel}`;
    }
    if (out.type === "wled") {
      const runs = this._room.objects.filter(x => x.output === o.output);
      return runs.length > 1 ? `${out.title} (strip ${runs.indexOf(o) + 1})` : out.title;
    }
    return out.title;
  }
  _unplaced() {
    const list = [];
    for (const out of this._outputs) {
      const objs = this._room.objects.filter(o => o.output === out.id);
      if (out.type === "hue") {
        if (this._room.area_ref && this._room.area_ref!==out.id) continue;
        const placed = new Set(objs.filter(o=>!o.area || o.area===out.area).flatMap(o=>o.channels || [o.channel]));
        for (const [service,channels] of Object.entries(out.strips || {})) {
          if (channels.some(ch=>placed.has(ch))) continue;
          const points = channels.map((ch,led)=> {
            const {x,y,z}=out.suggest.find(p=>p.channel===ch);
            return {x,y,z,led};
          });
          const name = out.channels.find(c=>c.channel===channels[0]).name;
          list.push({out, name:`${name} · ${channels.length} zones`,s:{kind:"path",points,service,channels}});
          channels.forEach(ch=>placed.add(ch));
        }
        for (const s of out.suggest || []) if (!placed.has(s.channel))
          list.push({ out, s, name: ((out.channels || []).find(c => c.channel === s.channel) || {}).name || `Channel ${s.channel}` });
      } else if (out.type === "wled") {
        list.push({ out, s: out.suggest[0], name: out.title, more: objs.length > 0 });
      } else if (!objs.length) list.push({ out, s: out.suggest[0], name: out.title });
    }
    return list;
  }
  _zones() {
    const L = this._live;
    return this._liveColours && L?.streaming && L.zones?.length ? L : RAINBOW;
  }

  /* ------------------------------------------------------------------ layout */
  _build() {
    const r = this._room;
    this._folds??={};
    const narrow=this.shadowRoot.querySelector(".wrap").clientWidth<560;
    this.shadowRoot.querySelector(".wrap").innerHTML = `
      <div id="trialBar" class="tools" hidden>
        <strong id="trialClock" role="status"></strong>
        <button id="keep">Keep changes</button><button id="undoTrial">Restore now</button>
      </div>
      <div id="workspace">
      <header>
        <div class="box-row">
          <div class="identity">
            <svg class="tv-icon" viewBox="0 0 36 36" aria-hidden="true">
              <defs><linearGradient id="spectrum" x2="1" y2="1"><stop stop-color="#4eead0"/><stop offset=".45" stop-color="#52adfc"/><stop offset="1" stop-color="#ea89e6"/></linearGradient></defs>
              <g fill="none" stroke="url(#spectrum)" stroke-width="2.7" stroke-linecap="round">
                <rect x="3" y="6" width="30" height="21" rx="4"/><path d="M12 31h12m-12-14 4 3 8-8"/>
              </g>
            </svg>
            <div class="title">${this._boxes.length>1 ? '<select aria-label="Sync box" id="boxPicker"></select>' : escapeText(this._title)}
              <div class="status" role="status" id="status"></div>
            </div>
          </div>
          <div class="actions">
            <button id="save" disabled>Apply to lights</button>
          </div>
        </div>
        <div class="layouts choices">
          <button id="layouts" aria-label="Choose layout" aria-expanded="false" aria-controls="library"></button>
          <button id="copyLayout">Save this layout</button>
          <button id="roomTools" class="mobileMenu" aria-expanded="false" aria-controls="toolBar"><svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M1 5h5m4 0h9M1 15h9m4 0h5"/><circle cx="8" cy="5" r="2"/><circle cx="12" cy="15" r="2"/></svg>Room tools</button>
          <button id="deleteLayout" class="danger" title="Delete this saved copy after confirmation. The drawing and lights stay unchanged." aria-label="Delete copy" hidden>
            <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/></svg>
          </button>
        </div>
        <div id="library" hidden>
          <input id="filter" type="search" placeholder="Find a layout or tag" aria-label="Find a layout or tag">
          <div class="muted" id="deleteHint">Delete removes only the saved preset after confirmation. The drawing and live lights stay unchanged.</div>
          <div id="layoutList"></div>
        </div>
      </header>
      <div class="head" id="dimensions" hidden>
        <label>Width <input id="w" type="number" step="0.1" value="${this._d(r.width)}"> ${this._u}</label>
        <label>Depth <input id="d" type="number" step="0.1" value="${this._d(r.depth)}"> ${this._u}</label>
        <label>Height <input id="h" type="number" step="0.1" value="${this._d(r.height)}"> ${this._u}</label>
        <span class="units"><button id="um" class="${this._imp ? "" : "on"}">m</button><button id="uf" class="${this._imp ? "on" : ""}">ft</button></span>
        <label class="chk" id="snapLabel"><input type="checkbox" id="snap"> Snap TV to walls</label>
        <label class="chk" id="seatLabel"><input type="checkbox" id="viewer"> Viewing position</label>
      </div>
      <form id="naming" class="layouts" hidden>
        <input id="layoutName" aria-label="Layout name" aria-describedby="copyHint" placeholder="Name this layout" maxlength="48" required>
        <input id="tags" placeholder="Up to 5 tags, comma-separated" aria-label="Preset tags" maxlength="98">
        <button type="submit">Save this layout</button><button type="button" id="cancelCopy">Cancel</button>
        <div class="muted" id="copyHint">Use up to five optional tags, separated by commas. Your lights stay as they are.</div>
      </form>
      <div id="layoutMsg" class="muted" role="status"></div>
      <div id="guide" hidden>
        <div class="steps"><button data-stage="0">Placement</button><button data-stage="1">Screen zones</button><button data-stage="2">Balance</button></div>
        <div id="guideHint" role="status"></div><button id="nextStep"></button>
      </div>
      <div class="body">
        <div class="planbox">
        <div class="tools toolbar" id="toolBar">
        <button id="helpSetup" aria-expanded="false" aria-controls="guide">Guided setup</button>
        <button id="settings" aria-expanded="false" aria-controls="dimensions">Room settings</button>
        <button id="setupTV">TV setup</button>
        <button id="draw">Draw walls</button><button id="rectangle">Reset walls</button>
      </div>
          <div class="tabs" role="tablist" aria-label="Light placement">
            <button role="tab" aria-controls="scene" id="top"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4h18v16H3zM10 4v7H3m11 9v-6h7"/></svg>Placement</button>
            <button role="tab" aria-controls="scene" id="height"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 3v18m-4-4 4 4 4-4M3 7l4-4 4 4m3-3h7m-7 8h4m-4 8h7"/></svg>Height</button>
          </div>
          <div class="angleBar">
          <button id="viewOptions" class="mobileMenu" aria-expanded="false" aria-controls="heightTools">View options</button>
          <div id="heightTools" class="tools" hidden>
            <label class="chk"><input type="checkbox" id="guides"> Guides</label>
            <label class="chk"><input type="checkbox" id="snapHeight"> Snap to guides</label>
            <label class="chk"><input type="checkbox" id="angled"> Angled view</label>
          </div>
          <div class="tools camera" id="camera" hidden>
            <button id="viewLeft" aria-label="Rotate view left">↶</button>
            <button id="front" title="Reset view">Front</button>
            <button id="viewRight" aria-label="Rotate view right">↷</button>
          </div>
          </div>
          <div id="scene" role="tabpanel"><svg id="plan"></svg></div>
          <div class="below"><div class="hint" id="hint"></div><label class="chk"><input id="identify" type="checkbox"> Identify on tap</label></div>
          <div id="identifyMsg" class="muted" role="status"></div>
          <div id="devices" aria-label="Lights on plan"></div>
          <details id="mixFold"><summary>Brightness balance<span class="summary-note">This layout</span></summary>
            <div class="balance-head"><span>Light</span><span>Zones</span><span>Brightness</span></div>
            <div id="mixer"></div>
            <div class="muted">One slider per Hue light, strip controller or light group. Choose Save this layout to keep these levels.</div>
          </details>
      <div id="tvsettings" hidden class="group">
        <div class="section-title">TV setup</div>
        <div class="tools">
          <label>Screen size <input id="diagonal" type="number" min="5" step="any"> in</label>
          <label>Floor to bottom of screen <input id="bottom" type="number" min="0" step="any"> ${this._measureUnit}</label>
        </div>
        <div class="muted">Enter the diagonal size of your 16:9 TV.</div>
        <div id="tvError" class="err" role="alert"></div>
      </div>
          <div id="movement" role="status" class="err"></div>
          <div id="calibrate" hidden class="group"></div>
          <div class="tools" id="drawing" hidden><button id="undo">Undo corner</button><button id="close">Close room</button><button id="cancel">Cancel</button></div>
          <details id="roomOptions"><summary>Sync options<span class="summary-note" id="area"></span></summary>
          <label class="chk pause"><input type="checkbox" id="pause"> Pause outputs left off the plan</label>
          <div class="muted" id="notice"></div>
          <details id="advancedSync"><summary>Advanced</summary>
            <div class="muted">Applies immediately to this box across all layouts.</div>
            <label for="smoothing">Smoothing <output id="smoothingValue" for="smoothing"></output></label>
            <input type="range" id="smoothing" min="0.05" max="1" step="0.05" aria-describedby="smoothingHint" disabled>
            <div class="muted" id="smoothingHint">Lower values fade more gently. At 1, colours change instantly.</div>
            <label for="snapThreshold">Snap threshold <output id="snapThresholdValue" for="snapThreshold"></output></label>
            <input type="range" id="snapThreshold" min="10" max="255" step="5" aria-describedby="snapHint" disabled>
            <div class="muted" id="snapHint">Lower values make smaller colour changes jump instantly. Raise it for smoother fades. This has no effect at smoothing 1.</div>
            <div id="syncError" class="err" role="alert"></div>
          </details>
          </details>
        </div>
        <div class="side">
          <details id="lampSettings" hidden><summary>Light settings</summary><div id="placement" hidden></div></details>
          <details id="mappingFold"><summary>Screen mapping</summary>
            <div class="tools"><label class="chk"><input id="liveColours" type="checkbox" aria-describedby="liveHint"> Live TV colours</label><span id="colourMode" class="muted"></span></div>
            <div class="muted" id="liveHint">For live colours, the selected box must be actively syncing. Enable Wi-Fi sync and play video. Otherwise the card shows a rainbow.</div>
            <div class="screen"><div id="screen"></div><div class="muted" id="cellhint"></div><div id="route"></div></div>
            <button id="try" aria-describedby="trialHint">Try on lights · 30 s</button>
            <div class="muted" id="trialHint" role="status">Tests the drawing on screen with TV colours, then restores the previous plan. No signal? Try a still rainbow.</div>
          </details>
          <details id="geometryFold"><summary>Position and height</summary><div id="panel"></div><div id="attachments"></div></details>
          <details id="addFold"><summary>Add lights</summary><div id="palette"></div></details>
        </div>
      </div></div>`;
    const $ = id => this.shadowRoot.getElementById(id);
    for(const fold of this.shadowRoot.querySelectorAll("details")){
      fold.open=this._folds[fold.id]??(fold.id==="mappingFold" || (fold.id==="addFold"&&!r.objects.length) ||
        (!narrow && ["lampSettings","geometryFold"].includes(fold.id)));
      fold.ontoggle=()=>{if(fold.isConnected) this._folds[fold.id]=fold.open};
    }
    this._bindNumbers();
    $("mixFold").addEventListener("toggle",()=>this._swatches());
    $("mixFold").addEventListener("toggle",()=>{if(!$("mixFold").open && this._stepIndex===2) this._guide(null)});
    for(const id of ["roomTools","viewOptions"]){
      $(id).onclick=()=>$(id).setAttribute("aria-expanded",$(id).getAttribute("aria-expanded")!=="true");
    }
    $("helpSetup").onclick=()=>this._guide(this._stepIndex==null?0:null);
    this.shadowRoot.querySelectorAll("[data-stage]").forEach(b=>b.onclick=()=>this._guide(+b.dataset.stage));
    $("nextStep").onclick=()=>this._guide(this._stepIndex===2?null:this._stepIndex+1);
    this._stepIndex=null;
    const settings=()=>{
      $("dimensions").hidden=!this._settings;
      $("settings").classList.toggle("on",!!this._settings);
      $("settings").setAttribute("aria-expanded",!!this._settings);
    };
    $("settings").onclick=()=>{this._settings=!this._settings;settings()};
    settings();
    const picker=$("boxPicker");
    if(picker){
      for(const b of this._boxes) picker.add(new Option(b.ip && !b.name.includes(b.ip) ? `${b.name} (${b.ip})` : b.name,b.id));
      picker.value=this._entryId;
      picker.onchange=()=>{
        if(this._saving || this._trial || ((this._edited || this._drawing || this._drafts.size || !$("naming").hidden) &&
            !confirm("Discard unsaved edits and open the other box?"))){ picker.value=this._entryId; return; }
        this._viewEntry=picker.value;
        this._endDrag?.(); this._unsubscribe();
        this._entryId=null;
        this._init();
      };
    }
    $("try").onclick=async()=>{
      $("trialHint").textContent="Tests the drawing on screen for 30 seconds, then restores the previous plan.";
      await this._save(null,true);
    };
    $("keep").onclick=()=>this._finishTrial(true);
    $("undoTrial").onclick=()=>this._finishTrial(false);
    $("identify").checked=this._identify;
    $("identify").onchange=e=>this._setIdentify(e.target.checked);
    this.shadowRoot.querySelector(".tabs").onkeydown=e=>{
      if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key)) return;
      e.preventDefault();
      const tab=$(["ArrowLeft","Home"].includes(e.key)?"top":"height");
      tab.click(); tab.focus();
    };
    for (const [id, key] of [["w", "width"], ["d", "depth"], ["h", "height"]])
      $(id).addEventListener("change", e => {
        const v = this._m(parseFloat(e.target.value));
        if (v >= (key === "height" ? 1 : 0.5) && v <= (key === "height" ? 10 : 50)) {
          const next=+v.toFixed(3), ratio=next/r[key], axis={width:"x",depth:"y",height:"z"}[key];
          const tv=tvOf(r);
          const nextTV={...tv};
          if (axis!=="z") nextTV[axis]*=ratio;
          else if (levels(tv)[0]>next+1e-6) {
            e.target.value=this._d(r.height);
            $("movement").textContent="Lower the TV before lowering the ceiling.";
            return;
          }
          const walls=r.walls;
          const previous=r[key];
          if (walls && axis!=="z") r.walls=walls.map(p=>({...p,[axis]:p[axis]*ratio}));
          r[key]=next;
          if (!this._moveTV(nextTV)) {
            r[key]=previous;
            if (walls) r.walls=walls;
            e.target.value=this._d(previous);
            return;
          }
          for(const o of r.objects.filter(o=>o.ring&&!o.follow_tv)){
            const centre=ringCentre(o.points);
            centre[axis]*=ratio;
            drawRing(o,centre,r);
          }
          const loose=r.objects.filter(o=>!o.follow_tv&&!o.ring).flatMap(o=>o.points||[o]);
          for (const p of [...loose,r.viewer]) if (p && p[axis]!=null) p[axis]*=ratio;
          this._changed(true);
        }
      });
    this._layoutOptions();
    $("deleteLayout").onclick=()=>this._readLayout("delete");
    $("copyLayout").onclick=()=>this._openName();
    $("cancelCopy").onclick=()=>{$("naming").hidden=true;$("copyLayout").focus()};
    $("naming").onsubmit=e=>{
      e.preventDefault();
      const tags=[...new Set($("tags").value.split(",").map(s=>s.trim()).filter(Boolean))];
      if(tags.length>5 || tags.some(t=>t.length>18)){
        $("layoutMsg").textContent="Use up to five tags of 18 characters each."; return;
      }
      if(this._tagName) { this._readLayout("tags",this._tagName,tags);return; }
      const name=$("layoutName").value.trim();
      if (!name) { $("layoutMsg").textContent="Enter a name."; return; }
      this._save(name,false,tags);
    };
    $("setupTV").onclick=()=>{
      this._sel=this._sel?.tv ? null : {tv:true};
      this._drawAll();
    };
    $("diagonal").onchange=()=>this._setSize("diagonal");
    $("bottom").onchange=()=>this._setSize("bottom");
    $("guides").onchange=e=>{
      r.guides=e.target.checked;
      if (!r.guides) r.snap_height=false;
      this._changed();
    };
    $("snapHeight").onchange=e=>{
      r.snap_height=e.target.checked;
      if (r.snap_height) r.guides=true;
      this._changed();
    };
    const rotate=delta=>{this._camera=delta?(this._camera+delta+360)%360:0;this._drawPlan()};
    $("viewLeft").onclick=()=>rotate(-45);
    $("viewRight").onclick=()=>rotate(45);
    $("front").onclick=()=>rotate(0);
    $("angled").onchange=e=>{this._angled=e.target.checked;this._drawAll()};
    const plan=$("plan");
    plan.ondragover=e=>{if (this._dropItem && !this._drawing && !this._elevation) e.preventDefault()};
    plan.ondrop=e=>{
      if (!this._dropItem || this._drawing || this._elevation) return;
      e.preventDefault();
      this._put(this._dropItem,this._svgPoint(e));
      this._dropItem=null;
    };
    $("liveColours").checked = this._liveColours;
    $("top").onclick = () => {this._elevation=false; this._drawAll()};
    $("height").onclick = () => {this._elevation=true; this._drawAll()};
    $("draw").onclick = () => {this._drawing=[]; this._sel=null; this._elevation=false; this._drawAll()};
    $("undo").onclick = () => {this._drawing.pop(); this._drawPlan()};
    $("cancel").onclick=()=>{
      if(this._stripDraft) this._sel={obj:r.objects.indexOf(this._stripDraft),pt:0};
      this._stripDraft=this._drawing=null; this._drawAll();
    };
    $("close").onclick=()=>this._stripDraft?this._finishStrip(false):this._finishWalls();
    $("rectangle").onclick = () => {delete r.walls; this._changed()};
    $("snap").checked=r.snap_tv;
    $("snap").onchange=e=>{r.snap_tv=e.target.checked;this._changed()};
    $("pause").checked=r.pause_unplaced;
    $("pause").onchange=e=>{r.pause_unplaced=e.target.checked;this._changed()};
    $("viewer").checked=!!r.viewer;
    $("viewer").onchange=e=>{
      if(e.target.checked) r.viewer=fitPoint(r,{x:r.width/2,y:r.depth*0.72});
      else delete r.viewer;
      this._changed();
    };
    $("liveColours").onchange = e => {
      this._liveColours = e.target.checked;
      this._unsubscribe();
      if(this._live) this._live = {...this._live, zones:null};
      this._paintColours();
      this._subscribe();
    };
    $("save").addEventListener("click", () => this._save());
    const setUnits = u => { if ((this._room.units || "metric") !== u) { this._room.units = u; this._dirty = true; this._build(); this._changed(true); } };
    $("um").addEventListener("click", () => setUnits("metric"));
    $("uf").addEventListener("click", () => setUnits("imperial"));
    this._drawAll();
  }

  _guide(step){
    const $=id=>this.shadowRoot.getElementById(id);
    if(this._drawing) return;
    const entering=this._stepIndex==null;
    this._stepIndex=step;
    $("guide").hidden=step==null;
    $("workspace").classList.toggle("balancing",step===2);
    $("helpSetup").setAttribute("aria-expanded",String(step!=null));
    $("helpSetup").textContent=step==null?"Guided setup":"Exit guide";
    if(step==null){
      for(const [id,open] of Object.entries(this._priorFolds||{})) $(id).open=open;
      return;
    }
    if(entering) this._priorFolds=Object.fromEntries([...this.shadowRoot.querySelectorAll("details")].map(d=>[d.id,d.open]));
    const r=this._room;
    if((step===1 || step===2) && this._sel?.obj==null && r.objects.length) this._sel={obj:0,pt:r.objects[0].points?0:null};
    const o=r.objects[this._sel?.obj];
    const wall=o?.ring?.wall || (o?.points && !o.ring && o.points.some(p=>Math.abs(p.z-o.points[0].z)>.05));
    if(wall || (step===0 && this._sel?.tv)) this._elevation=this._angled=true;
    $("addFold").open=step===0 || !r.objects.length;
    $("geometryFold").open=step===0;
    $("lampSettings").open=step===0;
    $("mappingFold").open=step!==0;
    $("mixFold").open=step===2;
    this.shadowRoot.querySelectorAll("[data-stage]").forEach(b=>b.setAttribute("aria-pressed",String(+b.dataset.stage===step)));
    this.shadowRoot.querySelectorAll("[data-stage]").forEach(b=>{
      b.dataset.number=+b.dataset.stage<step?"✓":String(+b.dataset.stage+1);
    });
    $("guideHint").textContent=[
      "Add a light or pick one on the plan. Use Height for a wall mount.",
      "Pick a light. Tap cells in order for a strip, or leave Configured to keep its colours.",
      "Balance the lights, then try them for 30 seconds. Finish closes the guide without saving."
    ][step];
    $("nextStep").textContent=["Next · Screen zones","Next · Balance","Finish"][step];
    this._drawAll();
  }

  _moveTV(next) {
    const ok = moveWithTV(this._room,next);
    this.shadowRoot.getElementById("movement").textContent = ok ? "" :
      "An attached light would leave the room. Move it closer or turn off Follow TV.";
    return ok;
  }

  _setSize(key) {
    const $=id=>this.shadowRoot.getElementById(id);
    const tv=tvOf(this._room), input=$(key);
    const value=input.valueAsNumber;
    if (!Number.isFinite(value) || value < (key==="diagonal" ? 5 : 0)) {
      $("tvError").textContent=key==="diagonal" ? "Enter a screen size of at least 5 inches." : "Enter a height of 0 or more.";
      input.value=key==="diagonal" ? +(tv.width/WIDTH_PER_INCH).toFixed(1) : this._measure(tv.bottom);
      return;
    }
    if (key==="diagonal") tv.width=value*WIDTH_PER_INCH;
    else tv.bottom=value*(this._imp ? INCH : 0.01);
    if (levels(tv)[0] > this._room.height+1e-6) {
      $("tvError").textContent="The top is above the ceiling. Lower the TV or check the size.";
      this._syncTVFields();
      return;
    }
    $("tvError").textContent="";
    if (this._moveTV(tv)) this._changed();
    else this._syncTVFields();
  }

  _syncTVFields() {
    const $=id=>this.shadowRoot.getElementById(id), tv=tvOf(this._room);
    $("diagonal").value=+(tv.width/WIDTH_PER_INCH).toFixed(1);
    $("bottom").value=this._measure(tv.bottom);
  }

  _matchingName(name){
    return this._names.find(n=>n.toLowerCase()===name.trim().toLowerCase());
  }

  _openName(name=""){
    const $=id=>this.shadowRoot.getElementById(id);
    const selected=$("layouts").value;
    const current=this._names.includes(selected) ? selected : "";
    this._tagName=name;
    $("library").hidden=true;
    $("layouts").setAttribute("aria-expanded","false");
    $("naming").hidden=false;
    const linked=this._room.objects.some(o=>o.mapping==="configured" && this._out(o.output)?.type==="wled");
    $("layoutMsg").textContent="";
    $("layoutName").disabled=!!name;
    $("layoutName").value=name||current;
    let tagsEdited=false;
    $("tags").oninput=()=>{tagsEdited=true};
    $("layoutName").oninput=()=>{
      const match=this._matchingName($("layoutName").value);
      const key=match||this._layoutName;
      if(!tagsEdited) $("tags").value=(Object.hasOwn(this._tags,key)?this._tags[key]:[]).join(", ");
      const button=$("naming").querySelector("button");
      button.textContent=name?"Save tags":match?"Overwrite preset…":"Save this layout";
      $("copyHint").textContent=name ? "Use up to five tags, separated by commas." :
        (match ? `Confirm to overwrite “${match}” with the drawing on screen, or enter a new name to keep both. ` :
          "Save the drawing and brightness settings. Use an existing name to overwrite a preset after confirmation. ") +
        "Your lights stay as they are." + (linked ? " Configured strips follow future changes to the WLED output." : "");
    };
    $("layoutName").oninput();
    $(name?"tags":"layoutName").focus();
    if(!name) $("layoutName").select();
  }

  _layoutOptions() {
    const $=id=>this.shadowRoot.getElementById(id), select=$("layouts");
    const items=[{key:"",title:"Live layout",type:"Live"},
      ...this._backups.map(b=>({key:BACKUP+b.id,title:b.title,type:"Backup",when:b.saved && b.id!=="first" ?
        new Date(b.saved).toLocaleString(this._hass.language,{day:"numeric",month:"short",hour:"numeric",minute:"2-digit"}) : ""})),
      ...this._names.map(key=>({key,title:key,type:"Custom"})),
      ...this._outputs.filter(o=>o.type==="hue").map(o=>({key:"@area:"+o.id,title:o.title,type:"Hue"}))];
    const badges=item=>`<span class="optionName">${escapeText(item.title)}</span>
        <span class="badge ${item.type}">${item.type==="Hue"?"HUE REFERENCE":item.type.toUpperCase()}</span>`+
        (item.when?[item.when]:Object.hasOwn(this._tags,item.key)?this._tags[item.key]:[]).map(t=>`<span class="badge">${escapeText(t)}</span>`).join("");
    const open=value=>{
      $("library").hidden=!value;
      select.setAttribute("aria-expanded",String(value));
      if(value){$("filter").value="";render();$("filter").focus()}
    };
    const pick=item=>{
      select.value=item.key;
      select.innerHTML=badges(item);
      $("deleteLayout").hidden=item.type!=="Custom";
      $("deleteLayout").setAttribute("aria-label","Delete "+item.title);
      $("deleteHint").hidden=!items.some(i=>i.type==="Custom");
      open(false);
    };
    const render=()=>{
      $("layoutList").replaceChildren();
      const term=$("filter").value.toLowerCase();
      for(const item of items){
        const row=document.createElement("div"), b=document.createElement("button");
        b.innerHTML=badges(item);
        if(!b.textContent.toLowerCase().includes(term)) continue;
        b.dataset.key=item.key;
        b.onclick=async()=>{
          $("naming").hidden=true;
          open(false);select.focus();
          await this._readLayout("preview",item.key);
          $("layouts")?.focus();   // opening rebuilds the card
        };
        row.append(b);
        if(item.type==="Custom"){
          const edit=document.createElement("button");
          edit.textContent="Edit tags";
          edit.onclick=()=>{open(false);this._openName(item.key)};
          row.append(edit);
          const remove=document.createElement("button");
          remove.className="mobileDelete danger";
          remove.textContent="Delete";
          remove.setAttribute("aria-label","Delete "+item.title);
          remove.setAttribute("aria-describedby","deleteHint");
          remove.onclick=()=>this._readLayout("delete",item.key);
          row.append(remove);
        }
        $("layoutList").append(row);
      }
      if(!$("layoutList").childElementCount) $("layoutList").textContent="No layouts found.";
    };
    pick(items.find(i=>i.key===this._layoutName)||items[0]);
    select.onclick=()=>open($("library").hidden);
    $("filter").oninput=render;
    $("library").onkeydown=e=>{if(e.key==="Escape"){e.stopPropagation();open(false);select.focus()}};
  }

  async _readLayout(action,target=null,tags=[]) {
    const $=id=>this.shadowRoot.getElementById(id);
    const name=target??$("layouts").value, entry=this._entryId;
    if(this._saving || this._drawing) return;
    if(action==="delete") {
      if(!name || !this._names.includes(name)) return;
      const box=$("boxPicker")?.selectedOptions[0]?.text || this._title;
      if(!confirm(`Delete preset “${name}” from ${box}? Its saved layout and tags will be lost. The drawing on screen and your lights won’t change.`)) return;
    } else if(action==="preview" && (this._edited || this._drafts.size) && !confirm(`Open “${this._layoutTitle(name)}” and discard your unsaved edits? Cancel to keep editing.`)) return;
    this._setBusy(true);
    const edits=this._edits, request=this._request;
    try {
      const hue=name.startsWith("@area:") ? name.slice(6) : null;
      const result=await this._hass.callWS({type:"syncbox_wled/room/layout",entry_id:entry,action,tags,
        ...(name.startsWith(BACKUP) ? {backup:name.slice(BACKUP.length)} : {name:hue?"":name}),
        ...(action!=="preview" ? {preview_revision:this._libraryRevision} : {})});
      if(request!==this._request) return;
      // Check the whole answer before any of it replaces what is on screen.
      const outputs=result.outputs || this._outputs;
      if(hue && !outputs.find(o=>o.id===hue)?.channels?.length) throw Error("Can’t read this Hue area. Check the bridge and try again.");
      if(action==="preview" && edits!==this._edits) throw Error(`“${this._layoutTitle(name)}” was not opened because the drawing changed while it was loading.`);
      this._readLists(result);
      this._libraryRevision=result.revision;
      if(action==="preview") this._liveRevision=result.live_revision;
      if(action==="tags"){
        this._layoutOptions(); $("naming").hidden=true;
        $("layoutMsg").textContent="Tags saved."; return;
      }
      if(action==="delete"){
        if(this._layoutName===name) {
          this._layoutName="";
          if(this._dirty) this._edited=true;
          $("mixFold").querySelector(".summary-note").textContent="This layout";
        }
        $("naming").hidden=true;
        this._layoutOptions();
        $("layoutMsg").textContent=`Deleted “${name}”. The drawing and lights are unchanged.`;
        if(this._edited) $("status").textContent="Unsaved changes";
        return;
      }
      this._outputs=outputs;
      this._activeArea=result.area || this._live?.area;
      this._layoutName=name;
      if(hue) {
        const base=structuredClone(result.room);
        Object.assign(base,{objects:[],area_ref:hue,area_config:this._out(hue).area,pause_unplaced:false,levels:{}});
        this._loadDraft(base);
        for(const it of this._unplaced().filter(it=>it.out.id===hue)) this._put(it,null,true);
      } else this._loadDraft(result.room);
      this._dirty=!!name;
      this._edited=false;
      this._build();
      for(const obj of this._room.objects) this._loadPlan(obj);
      $("layoutMsg").textContent=hue ? "Using Hue positions and configured colours. Choose Save this layout to keep your changes." : name ? `Previewing “${this._layoutTitle(name)}”. Your lights haven’t changed.` : "Showing the live layout.";
      if (name) $("status").textContent="Preview only";
    } catch(err) {
      if(request!==this._request) return;
      const text=action==="preview" || REFUSALS.has(err.code) ? err.message||String(err) :
        await this._unclear(request,"your presets","revision",this._libraryRevision);
      if(text) $("layoutMsg").textContent=text;
    } finally { if(request===this._request) this._setBusy(false); }
  }

  _changed(redraw = true) {
    this._dirty = this._edited = true;
    this._edits=(this._edits||0)+1;
    this.shadowRoot.getElementById("layoutMsg").textContent="";
    const b = this.shadowRoot.getElementById("save");
    b.disabled = false;
    this.shadowRoot.getElementById("status").textContent = "Unsaved changes";
    if (redraw) this._drawAll(); else this._drawPlan();
  }

  async _save(asName=null,trial=false,tags=[]) {
    const st = this.shadowRoot.getElementById("status");
    const fail = message => {
      st.textContent=message;
      if(asName) this.shadowRoot.getElementById("layoutMsg").textContent=message;
      if(trial) this.shadowRoot.getElementById("trialHint").textContent=message;
    };
    if(this._saving) return;
    const request=this._request;
    let sent=null;
    try {
      for (const o of this._room.objects) {
        const reason = o.mapping==="advanced" && (this._drafts.has(o.id) || !o.segments) ? "Check the segment draft first." :
          o.mapping==="zones" && !o.cells?.length ? "Select screen zones or change mapping." : "";
        if (reason) {
          this._sel={obj:this._room.objects.indexOf(o),pt:null};
          this._drawAll();
          fail(this._objName(o)+" · "+reason);
          return;
        }
      }
      const replace=asName && this._matchingName(asName);
      if(replace){
        asName=replace;
        const box=this.shadowRoot.getElementById("boxPicker")?.selectedOptions[0]?.text || this._title;
        if(!confirm(`Overwrite preset “${asName}” in ${box} with the drawing on screen? The previous version will be lost. Your lights won’t change.`)) return;
      }
      const snapshot=JSON.stringify(this._room);
      const payload=JSON.parse(snapshot);
      if(asName) payload.tags=tags;
      const source=this._out(payload.area_ref || this._activeArea);
      if(source?.type==="hue" && !payload.area_ref){
        payload.area_ref=source.id;
        payload.area_config=source.area;
      }
      this._setBusy(true);
      const entry=this._entryId;
      const command={type:"syncbox_wled/room/save",entry_id:entry,room:payload,trial,
        ...(this._libraryRevision!=null ? {preview_revision:this._libraryRevision} : {}),
        ...(replace ? {replace_name:asName} : {}),
        ...(!asName && !this._edited && this._names.includes(this._layoutName) ? {source_name:this._layoutName} : {}),
        ...(asName!==null ? {as_name:asName} : this._liveRevision!=null ? {live_revision:this._liveRevision} : {})};
      let asked=false;
      const send=async extra=>{
        try { sent=command; return await this._hass.callWS({...command,...extra}); }
        catch(err){
          if(err.code!=="live_changed" || request!==this._request) throw err;
          sent=null;
          if(asked) throw Error("The live layout changed again. Nothing was sent. Open Live layout to see it, or save your drawing under a new name.");
          asked=true;
          // Fetched before asking: the answer covers this version and no later one.
          const newer=await this._hass.callWS({type:"syncbox_wled/room/layout",entry_id:entry,name:"",action:"preview"});
          if(request!==this._request) return null;
          if(!confirm("The live layout was changed somewhere else after you opened this one. "+
            (trial ? "Try your drawing anyway? The newer layout returns afterwards unless you choose Keep changes." :
              "Replace it with your drawing? The newer layout stays in the list."))) return null;
          command.live_revision=newer.live_revision;
          return send(extra);
        }
      };
      let result;
      try { result=await send(); }
      catch(err){
        if(!trial || request!==this._request || !["no_frames","sync_off"].includes(err.code)) throw err;
        const rainbow=err.code==="no_frames";
        const reason=rainbow ? "No TV colours are arriving from this box. Check Wi-Fi sync and playback. Test a still rainbow instead?" :
          "TV colours are arriving, but Screen sync is off. Temporarily send those colours to the lights?";
        if(!confirm(reason+" Enabled outputs will run for up to 30 seconds. Your switches won’t change.")) return;
        result=await send({trial_mode:rainbow?"rainbow":"temporary_live"});
      }
      if(request!==this._request) return;
      if(!result){
        this.shadowRoot.getElementById("layoutMsg").textContent="Nothing was sent. Choose Live layout to see the newer version.";
        return;
      }
      const $=id=>this.shadowRoot.getElementById(id);
      if(trial){
        this._trial=result.token;
        this._trialDraft=snapshot;
        this._trialLive=command.live_revision;
        this._trialMode=result.mode;
        this._showTrial(result.seconds);
        return;
      }
      this._readLists(result);
      if(asName!==null && !result.stale) this._libraryRevision=result.revision;
      this._layoutName=asName || (!this._edited && this._names.includes(this._layoutName) ? this._layoutName : "");
      this._layoutOptions();
      $("naming").hidden=true;
      $("layoutName").value="";
      if (snapshot===JSON.stringify(this._room)) this._edited=false;
      if(asName!==null) {
        $("layoutMsg").textContent=`${replace?"Replaced":"Saved"} “${asName}”. Your lights haven’t changed.`;
        $("mixFold").querySelector(".summary-note").textContent=asName;
        if(this._dirty && !this._edited) st.textContent="Preview only";
        return;
      }
      this._liveRevision=result.live_revision;
      $("layoutMsg").textContent="Applied to lights. Earlier layouts are in the list, marked BACKUP.";
      if(snapshot!==JSON.stringify(this._room)) return;
      this._dirty = false;
      $("save").disabled=true;
      st.textContent = "Saved";
    } catch (e) {
      if(request!==this._request) return;
      const known=!sent || REFUSALS.has(e.code);
      if(trial) fail(known ? "Couldn’t try this layout. "+(e.message || e) :
        "Home Assistant didn’t confirm the trial. If it did start, the previous plan returns within 30 seconds.");
      else if(known) fail("Save failed. "+(e.message || e));
      else {
        const text=asName!==null ? await this._unclear(request,"your presets","revision",sent.preview_revision) :
          await this._unclear(request,"the live layout","live_revision",sent.live_revision);
        if(text) fail(text+" Your drawing is still here.");
      }
    }
    finally { if(request===this._request) this._setBusy(false); }
  }

  _drawAll() {
    this._drawPlan(); this._drawPanel(); this._drawPalette(); this._drawScreen(); this._drawRoute();
    this._drawPlacement(); this._devices(); this._drawMixer();
  }

  _showTrial(seconds) {
    if(seconds==null) return;
    const $=id=>this.shadowRoot.getElementById(id);
    if(!$("trialBar")) return;
    this._trialOn=seconds>0;
    $("workspace").inert=this._trialOn || !!this._saving;
    $("trialBar").hidden=!seconds;
    $("trialClock").textContent=(this._trial && this._trialMode==="rainbow"?"Rainbow · ":"")+`Restoring in ${seconds}s`;
    $("keep").hidden=$("undoTrial").hidden=!this._trial;
    if(!seconds && this._trial && !this._saving){
      this._trial=null;
      $("layoutMsg").textContent=this._live?.live_revision===this._trialLive ? "Trial ended. Previous plan restored." :
        "Trial ended. The live layout has changed since. Open Live layout to check it.";
    }
  }

  async _finishTrial(keep){
    if(!this._trial || this._saving) return;
    this._setBusy(true);
    const request=this._request;
    const msg=text=>{this.shadowRoot.getElementById("layoutMsg").textContent=text};
    try {
      const result=await this._hass.callWS({type:"syncbox_wled/room/trial",entry_id:this._entryId,token:this._trial,keep});
      if(request!==this._request) return;
      this._trial=null;
      this._showTrial(0);
      if(keep){
        this._readLists(result);
        this._liveRevision=result.live_revision;
        // Only what was tried is live now. Anything changed since is still unsaved.
        const same=this._trialDraft===JSON.stringify(this._room);
        if(this._edited || !same || !this._names.includes(this._layoutName)) this._layoutName="";
        this._layoutOptions();
        this._dirty=this._edited=!same;
        this.shadowRoot.getElementById("save").disabled=same;
        this.shadowRoot.getElementById("status").textContent=same?"Saved":"Unsaved changes";
        this._drawAll();
      }
      msg(keep?"Layout applied.":"Previous plan restored.");
    } catch(err) {
      if(request!==this._request) return;
      this._trial=null;
      this._showTrial(0);
      if(REFUSALS.has(err.code) && !(keep && err.code==="expired")) msg(!keep ? err.message||String(err) :
        (RESTORED.has(err.code) ? "Not kept, and the previous plan is back." : "Not kept. The previous plan returns when the 30 seconds are over.")+
        " Your drawing is still here. "+(err.message||err));
      else if(!keep) msg("Home Assistant didn’t confirm this. The previous plan returns within 30 seconds of the start of the trial.");
      else {
        const text=await this._unclear(request,"the live layout","live_revision",this._trialLive,
          ...(err.code==="expired" ? ["The trial had already ended"] : []));
        if(text) msg(text+" Your drawing is still here.");
      }
    }
    finally {if(request===this._request) this._setBusy(false);}
  }

  _huePosition(o){
    const out=this._out(o.output), r=this._room;
    if(!out || out.area!==o.area || (o.service && String(out.strips?.[o.service])!==String(o.channels))) return;
    for(const [i,p] of (o.points || [o]).entries()){
      const c=out.channels?.find(k=>k.channel===(o.channels?.[i] ?? o.channel));
      if(!c?.position || (o.member && c.member!==o.member)) continue;
      const {x,y,z}=c.position;
      Object.assign(p,fitPoint(r,{x:(x+1)*r.width/2,y:(1-y)*r.depth/2}),{z:(z+1)*r.height/2});
    }
  }

  _tone(o) {
    if(!o.points && o.kind==="point"){
      const sample=this._preview(o,o,0,RAINBOW);
      if(sample) return rgb(sample);
    }
    return this._colour[o.output]||"#87a5d8";
  }

  _devices(){
    const el=this.shadowRoot.getElementById("devices");
    const scroll=el.scrollLeft;
    el.replaceChildren();
    if(this._drawing) return;
    this._room.objects.forEach((o,i)=>{
      const b=document.createElement("button");
      b.textContent=this._objName(o);
      b.title=b.textContent;
      b.setAttribute("aria-pressed",this._sel?.obj===i);
      b.style.setProperty("--dot",this._tone(o));
      b.onclick=()=>{
        this._sel={obj:i,pt:o.points?0:null};
        if(this._stepIndex!=null && o.ring?.wall) this._angled=this._elevation=true;
        this._pulse(o);
        this._drawAll();
      };
      el.append(b);
    });
    el.scrollLeft=scroll;
  }

  _setIdentify(on){
    this._identify=on;
    this._taps=(this._taps || 0)+1; // answers to earlier taps no longer matter
    this.shadowRoot.getElementById("identifyMsg").textContent=on ? "Tap a light to make it flash. Without sync, only WLED and Hue outputs can." : "";
  }

  async _pulse(o,pt=null){
    if(!this._identify) return;
    const command={type:"syncbox_wled/room/identify",entry_id:this._entryId,output:o.output};
    if(o.channels) command.channels=pt==null?o.channels:[o.channels[pt]];
    else if(o.channel!=null) command.channels=[o.channel];
    else if(o.points){
      const ids=pathPoints(o).map(p=>p.led);
      command.first=Math.min(...ids); command.last=Math.max(...ids);
      if(pt!=null){
        command.first=Math.max(command.first,ids[pt]-4);
        command.last=Math.min(command.last,ids[pt]+4);
      }
    }
    const tap=this._taps=(this._taps || 0)+1; // a Hue bridge can answer after a later tap has been refused
    const msg=text=>{if(tap===this._taps && this._identify && this._entryId===command.entry_id) this.shadowRoot.getElementById("identifyMsg").textContent=text};
    try {await this._hass.callWS(command); msg("");}
    catch(err){msg(err.message);}
  }

  _calibrate(o){
    const el=this.shadowRoot.getElementById("calibrate");
    el.hidden=!o?.points || !!o.channels || !!this._drawing || !!(o.ring && !o.ring.frame);
    if(el.hidden || this._segmentCheck?.id!==o.id) this._segmentCheck=null;
    if(el.hidden) return;
    if(!this._segmentCheck){
      el.innerHTML='<button id="checkSides">Check LED lengths</button>';
      el.firstChild.onclick=()=>{this._segmentCheck={id:o.id,index:0};this._drawAll()};
      return;
    }
    const check=this._segmentCheck, points=pathPoints(o);
    const increasing=points.every((p,i)=>!i||p.led>points[i-1].led);
    const last=points.length-2;
    const limit=this._count(o);
    if(!increasing || points.at(-1).led>=limit) {
      el.innerHTML=`<div class="muted">Use increasing LED numbers within 0–${limit-1}. For reverse wiring, reverse the colour order instead.</div><button>Done</button>`;
      el.querySelector("button").onclick=()=>{this._segmentCheck=null;this._drawAll()};
      return;
    }
    check.index=Math.min(check.index,last);
    const i=check.index;
    const first=points[i].led, end=points[i+1].led-Number(i<last);
    const max=i===last?end-first+1:points[i+2].led-first-Number(i+1<last);
    const count=end-first+1;
    const fixed=i===last;
    el.innerHTML=`<div class="section-title">Check LED lengths</div>
      <div class="tools">${points.slice(1).map((_,k)=>`<button data-span="${k}" class="${k===i?"on":""}">Side ${k+1}</button>`).join("")}</div>
      <div id="rangeLabel"></div>
      ${fixed?'<div class="muted">The last side uses the LEDs left over. Adjust the previous side to change it.</div>':
        `<div class="tools"><button id="shorter" aria-label="One fewer LED">−</button>
        <input aria-label="LED count" type="number" id="length" min="1" max="${max}" value="${count}">
        <button id="longer" aria-label="One more LED">+</button></div>
        <input type="range" aria-label="Adjust length" id="lengthBar" min="1" max="${max}" value="${count}">`}
      <div class="tools"><label class="chk"><input type="checkbox" id="physical" ${check.physical?"checked":""}> Test on WLED</label>
        <button id="shine">Highlight</button><button id="doneChecking">Done</button></div>
      <div class="muted" id="checkHint">Green marks this side. White starts it, orange ends it. WLED tests last 4 seconds.</div>`;
    const get=id=>el.querySelector("#"+id);
    const display=()=>{
      const stop=points[i+1].led-Number(i<last);
      check.first=first;check.last=stop;
      get("rangeLabel").textContent=`LEDs ${first}–${stop} · ${stop-first+1} lights`;
    };
    const shine=()=>{
      clearTimeout(this._checkTimer);
      if(!check.physical) return;
      const entry=this._entryId;
      this._checkTimer=setTimeout(async()=>{
        if(this._segmentCheck!==check || !check.physical || !this.isConnected || entry!==this._entryId) return;
        try{await this._hass.callWS({type:"syncbox_wled/room/identify",entry_id:entry,output:o.output,section:true,first:check.first,last:check.last})}
        catch(err){if(get("checkHint"))get("checkHint").textContent=err.message}
      },90);
    };
    const set=n=>{
      if(!Number.isFinite(n)) return;
      n=clamp(Math.round(n),1,max);
      points[i+1].led=first+n;
      if(o.ring) o.ring.breaks=o.points.map(p=>p.led);
      get("length").value=get("lengthBar").value=n;
      display();this._changed(false);this._drawPanel();shine();
    };
    if(!fixed){
      get("shorter").onclick=()=>set(+get("length").value-1);
      get("longer").onclick=()=>set(+get("length").value+1);
      get("length").onchange=e=>set(e.target.valueAsNumber);
      get("lengthBar").oninput=e=>set(e.target.valueAsNumber);
    }
    el.querySelectorAll("[data-span]").forEach(b=>b.onclick=()=>{
      check.index=+b.dataset.span;this._drawAll();shine();
    });
    get("physical").onchange=e=>{check.physical=e.target.checked;shine()};
    get("shine").onclick=()=>{if(!check.physical)get("checkHint").textContent="The card is highlighting this side. Turn on Test on WLED for a physical check.";shine()};
    get("doneChecking").onclick=()=>{this._segmentCheck=null;this._drawAll()};
    display(); this._drawPlan();
  }

  _levelFor(o) {
    if(this._out(o.output)?.type==="hue") return o.gain??100;
    return this._room.levels?.[o.output]??this._out(this._room.area_ref)?.levels?.[o.output]??100;
  }

  _changeLevel(o,value) {
    if(this._out(o.output)?.type==="hue") o.gain=value;
    else (this._room.levels??={})[o.output]=value;
    this._changed(false);
  }

  _drawMixer(){
    const panel=this.shadowRoot.getElementById("mixer");
    panel.replaceChildren();
    const rows=[];
    for(const out of this._outputs){
      if(out.type==="hue"){
        for(const o of this._room.objects){
          if(o.output===out.id && (!this._room.area_ref || o.output===this._room.area_ref))
            rows.push([o,this._objName(o)]);
        }
      } else rows.push([this._room.objects.find(o=>o.output===out.id) || {output:out.id},out.title]);
    }
    if(!rows.length) panel.textContent="Add lights to the plan to balance them.";
    for(const [o,name] of rows){
      const row=document.createElement("label");
      row.style.setProperty("--tone",this._tone(o));
      const index=this._room.objects.indexOf(o);
      row.dataset.object=index;
      row.classList.toggle("current",index>=0 && this._sel?.obj===index);
      row.innerHTML=`<span>${escapeText(name)}</span><i aria-hidden="true"></i><input type="range" min="0" max="100"><output></output>`;
      const slider=row.querySelector("input"), value=row.querySelector("output");
      slider.value=this._levelFor(o);
      slider.oninput=()=>{value.textContent=slider.value+"%"};
      slider.oninput();
      slider.onchange=()=>{
        this._changeLevel(o,+slider.value);
        this._drawPlacement();
      };
      panel.append(row);
    }
    this._swatches();
  }

  _swatches(){
    const root=this.shadowRoot;
    if(!root.getElementById("mixFold")?.open) return;
    const samples=new Map();
    for(const led of root.querySelectorAll("#plan [data-o]")){
      const key=led.dataset.o;
      if(!samples.has(key)) samples.set(key,[]);
      if(led.style.fill) samples.get(key).push(led.style.fill);
    }
    for(const row of root.querySelectorAll("#mixer label")){
      const colours=samples.get(row.dataset.object);
      const stops=colours?.filter((_,i)=>i%Math.ceil(colours.length/12)===0);
      row.querySelector("i").style.background=stops?.length>1?`linear-gradient(90deg,${stops.join(",")})`:stops?.[0]||"var(--divider-color)";
    }
  }

  _drawPlacement() {
    const el=this.shadowRoot.getElementById("placement"), r=this._room;
    const o=r.objects[this._sel?.obj];
    const section=this.shadowRoot.getElementById("lampSettings");
    section.hidden=!o||!!this._drawing;
    if(o){
      section.querySelector("summary").textContent=this._objName(o);
      section.style.setProperty("--tone",this._tone(o));
    }
    this._calibrate(o);
    el.hidden=!o || !!this._drawing;
    const attachments=this.shadowRoot.getElementById("attachments");
    attachments.replaceChildren();
    if (el.hidden) return;
    const point=o.points ? o.points[this._sel.pt] : o;
    const hue=this._out(o.output)?.type==="hue";
    const level=this._levelFor(o);
    el.innerHTML=`
      <label class="gain">Brightness <input id="gain" type="range" min="0" max="100" value="${level}"><output>${level}%</output></label>
      <div class="muted">${hue?"At 0% the light stays in Hue and shows black.":"0% skips this controller or group."}</div>
      ${hue?`<div class="tools"><button id="hueReset" ${o.inherit?"disabled":""}>${o.inherit?"Position from Hue":"Reset position to Hue"}</button></div>`:""}
      `;
    attachments.innerHTML=`<label class="chk attach"><input type="checkbox" id="follow" ${o.follow_tv?"checked":""}> Follow TV</label>
      <div class="muted">${o.points?"The whole strip":"This light"} moves and turns with the TV when checked.</div>
      ${this._elevation && point ? `<div class="tools align">${o.points?"Point "+(this._sel.pt+1):"Light"} height · ${this._measure(point.z)} ${this._measureUnit}
        ${["Top","Middle","Bottom"].map((label,i)=>`<button data-align="${i}">${label}</button>`).join("")}</div>` : ""}`;
    const gain=el.querySelector("#gain");
    gain.oninput=()=>{el.querySelector("output").textContent=gain.value+"%"};
    gain.onchange=()=>{
      this._changeLevel(o,+gain.value);
      this._drawMixer();
    };
    if(hue) el.querySelector("#hueReset").onclick=()=>{
      o.inherit=true; o.follow_tv=false;
      this._huePosition(o);
      this._changed();
    };
    attachments.querySelector("#follow").onchange=e=>{
      if(e.target.checked) o.inherit=false;
      o.follow_tv=e.target.checked;
      this.shadowRoot.getElementById("movement").textContent="";
      this._changed();
    };
    attachments.querySelectorAll("[data-align]").forEach(b=>b.onclick=()=>{
      o.inherit=false;
      const z=levels(tvOf(r))[+b.dataset.align];
      if(o.ring) liftRing(o,z,r.height); else point.z=z;
      this._changed();
    });
  }

  /* ------------------------------------------------------------------ plan (SVG) */
  _finishStrip(closed){
    const o=this._stripDraft, ids=pathPoints(o).map(p=>p.led);
    const first=Math.min(...ids),last=Math.max(...ids);
    const points=this._drawing.map(p=>({...p,z:o.points[0].z}));
    if(!numberPath(points,first,last,closed)){
      this.shadowRoot.getElementById("hint").textContent="Use fewer turns for this LED range.";return;
    }
    o.points=points;
    o.closed=closed; o.close_led=closed?last:null;
    this._sel={obj:this._room.objects.indexOf(o),pt:0};
    this._drawing=this._stripDraft=null;
    this._changed();
  }

  _finishWalls() {
    const walls=outline(this._drawing);
    if (walls.length<3 || Math.abs(area(walls))<0.01 || walls.length>256) {
      this.shadowRoot.getElementById("hint").textContent="Add at least three corners enclosing a floor.";
      return;
    }
    const previous=this._room.walls;
    this._room.walls=walls;
    if (!this._fitRoom()) {
      if(previous) this._room.walls=previous;
      else delete this._room.walls;
      return;
    }
    this._drawing=null;
    this._changed();
  }

  _fitRoom() {
    const r=this._room;
    const tv=tvOf(r);
    if(!this._moveTV({...tv,...fitPoint(r,tv,r.snap_tv)})) return false;
    for(const o of r.objects.filter(o=>o.ring&&!o.follow_tv)) drawRing(o,ringCentre(o.points),r);
    const loose=r.objects.filter(o=>!o.follow_tv&&!o.ring).flatMap(o=>o.points||[o]);
    for (const p of [...loose,r.viewer]) if (p) Object.assign(p,fitPoint(r,p));
    return true;
  }

  _dragViewer(e) {
    e.stopPropagation(); e.preventDefault();
    const move=ev=>{
      this._room.viewer=fitPoint(this._room,this._svgPoint(ev));
      this._changed(false);
    };
    this._track(move,()=>this._drawAll());
  }

  _track(move,finish) {
    this._endDrag?.();
    const end=()=>{
      window.removeEventListener("pointermove",move);
      window.removeEventListener("pointerup",end);
      window.removeEventListener("pointercancel",end);
      this._endDrag=null;
      finish();
    };
    this._endDrag=end;
    window.addEventListener("pointermove",move);
    window.addEventListener("pointerup",end);
    window.addEventListener("pointercancel",end);
  }

  _highlightSide(project=p=>p){
    const check=this._segmentCheck, obj=this._room.objects[this._sel.obj];
    if(!check || obj.id!==check.id) return "";
    const points=pathPoints(obj), i=check.index;
    if(!points[i+1]) return "";
    const a=project(points[i]),b=project(points[i+1]);
    return `<g pointer-events="none"><path stroke="#00edaa" stroke-width=".07" d="M${a.x} ${a.y}L${b.x} ${b.y}"/>
      <circle r=".072" cx="${a.x}" cy="${a.y}" fill="white"/><circle r=".072" cx="${b.x}" cy="${b.y}" fill="#ff781f"/></g>`;
  }

  _resizeHandles(o,index,project=p=>p) {
    const ring=o.ring;
    if(!ring || !!ring.wall!==this._elevation || this._sel?.obj!==index) return "";
    const centre=ringCentre(o.points), angle=rad(ring.facing||0);
    const cs=Math.cos(angle),sn=Math.sin(angle);
    const point=(u,v)=>project({x:centre.x+cs*u+(ring.wall?0:sn*v),y:centre.y-sn*u+(ring.wall?0:cs*v),z:centre.z-(ring.wall?v:0)});
    const {x,y}=point(0,0), a=point(1,0), b=point(0,1);
    const ax=a.x-x,ay=a.y-y,bx=b.x-x,by=b.y-y,det=ax*by-ay*bx;
    if(Math.abs(det)<.1) return "";
    const corners=[[-1,-1],[1,-1],[1,1],[-1,1]];
    const bounds=corners.map(([u,v])=>point(u*ring.width/2,v*ring.depth/2));
    let html=ring.frame?"":`<polygon class="guide" points="${coords(bounds)}"/>`;
    for(const [i,p] of bounds.entries()){
      if(ring.frame && distance(p,project(o.points[0]))<.01) continue;
      html+=`<rect class="resize" x="${p.x-.09}" y="${p.y-.09}" width=".18" height=".18" rx=".035"><title>Drag to resize</title></rect>`;
    }
    this._resizeStart=event=>{
      event.preventDefault();event.stopPropagation();
      this._track(ev=>{
        const p=this._svgPoint(ev),dx=p.x-x,dy=p.y-y;
        const w=clamp(2*Math.abs((dx*by-dy*bx)/det),.1,50);
        const d=clamp(2*Math.abs((ax*dy-ay*dx)/det),.1,50);
        const size=ring.locked?Math.max(w,d):0;
        const next={...o,ring:{...ring,width:size||w,depth:size||d}};
        if(drawRing(next,centre,this._room)){Object.assign(o,next);this._changed(false)}
      },()=>this._drawAll());
    };
    return html;
  }

  _dragHeight(e,h) {
    e.stopPropagation(); e.preventDefault();
    const obj=+h.dataset.obj, pt=h.dataset.pt===undefined ? null : +h.dataset.pt;
    const o=this._room.objects[obj], target=pt===null ? o : o.points[pt];
    this._sel={obj,pt}; this._pulse(o,pt); this._drawAll();
    const z=target.z, y=this._svgPoint(e).y;
    this._track(ev=>{
      o.inherit=false;
      const next=heightAt(z+y-this._svgPoint(ev).y,this._room);
      if(o.ring) liftRing(o,next,this._room.height); else target.z=next;
      this._changed(false);
    },()=>this._drawAll());
  }

  _raiseTV(e) {
    e.stopPropagation(); e.preventDefault();
    const r=this._room, tv=tvOf(r);
    this._sel={tv:true};
    this._drawAll();
    const y=this._svgPoint(e).y;
    this._track(ev=>{
      const bottom=clamp(tv.bottom+y-this._svgPoint(ev).y,0,Math.max(0,r.height-tv.width*9/16));
      if(this._moveTV({...tv,bottom})){
        this._syncTVFields();
        this._changed(false);
      }
    },()=>this._drawAll());
  }

  _drawElevation(svg,r) {
    // View the screen straight on. The angled option separates lights at different depths.
    const tv=tvOf(r), camera=rad(this._angled?this._camera:0);
    const angle=rad(tv.angle)+camera, cs=Math.cos(angle), sn=Math.sin(angle);
    const faceX=.98*Math.cos(camera)-.43*Math.sin(camera);
    const faceY=.17*Math.cos(camera)+.44*Math.sin(camera);
    const project=p=>{
      const dx=p.x-tv.x, dy=p.y-tv.y, away=this._angled ? dx*sn+dy*cs : 0;
      const along=dx*cs-dy*sn;
      return this._angled ? {x:.98*along-.43*away,y:.17*along+.44*away-(p.z||0)}
                          : {x:along,y:-(p.z||0)};
    };
    const floor=corners(r).map(project);
    const left=Math.min(...floor.map(p=>p.x),-tv.width/2), right=Math.max(...floor.map(p=>p.x),tv.width/2);
    const high=Math.min(...floor.map(p=>p.y),-.1*tv.width)-r.height, low=Math.max(...floor.map(p=>p.y),.1*tv.width);
    const pad=r.guides && !this._angled ? 1.15 : .6, w=right-left, h=tv.width*9/16;
    svg.setAttribute("viewBox",`${left-pad} ${high-.55} ${w+pad+.65} ${low-high+1.15}`);
    let g="";
    if (this._angled) {
      // Draw only the far walls. The open front keeps every height handle accessible.
      const winding=Math.sign(area(floor));
      floor.forEach((a,i)=>{
        const b=floor[(i+1)%floor.length];
        if((b.x-a.x)*winding<=0) return;
        const top=p=>({...p,y:p.y-r.height});
        g+=`<polygon points="${coords([a,b,top(b),top(a)])}" class="wall-face ${a.y>b.y?"shade":""}"/>`;
      });
      g+=`<defs><clipPath id="floor-clip"><polygon points="${coords(floor)}"/></clipPath></defs>
          <polygon class="room floor-face" points="${coords(floor)}"/><g clip-path="url(#floor-clip)">`;
      const step=this._imp ? .6096 : 1;
      for(const [axis,max,other,end] of [["x",r.width,"y",r.depth],["y",r.depth,"x",r.width]]){
        for(let i=step;i<max;i+=step){
          const a=project({[axis]:i,[other]:0}), b=project({[axis]:i,[other]:end});
          g+=`<path class="floor-grid" d="M${a.x} ${a.y}L${b.x} ${b.y}"/>`;
        }
      }
      g+="</g>";
      if(r.viewer){
        const p=project(r.viewer);
        // The optional viewing position doubles as a seat in the angled view.
        const scale=Math.min(1,r.width/3.2,r.depth/2.6);
        const awayX=-.98*Math.sin(camera)-.43*Math.cos(camera);
        const awayY=-.17*Math.sin(camera)+.44*Math.cos(camera);
        g+=`<g pointer-events="none" transform="translate(${p.x} ${p.y}) scale(${scale})">
            <g transform="matrix(${faceX} ${faceY} ${awayX} ${awayY} 0 0)">
              <rect x="-.92" y="-.72" width="1.84" height=".84" fill="#101c2b" rx=".06" opacity=".7"/>
              <rect x="-.86" y="-.78" width="1.72" height=".8" fill="#40506a" rx=".06" transform="translate(0 -.14)"/>
            </g>
            <g transform="translate(0 -.3) matrix(${faceX} ${faceY} ${awayX} ${awayY} 0 0)">
              <rect x="-.86" y="-.78" width="1.72" height=".8" fill="#617292" rx=".06"/>
              <path d="M0 -.78V0" stroke="#34415a" stroke-width=".016"/>
            </g>
          </g>`;
        g+=`<g pointer-events="none" transform="translate(${p.x} ${p.y}) scale(${scale})">
          <g transform="matrix(${faceX} ${faceY} 0 1 0 0)">
            <rect x="-.86" y="-.4" width="1.72" height=".45" rx=".09" fill="#172235"/>

            <rect x="-.9" y="-.42" width="1.8" height=".34" rx=".07" fill="#455370" stroke="#7386a2" stroke-width=".012"/>
            <path d="M0 -.42V-.08" stroke="#34415a" stroke-width=".015"/>
          </g></g>`;

      }
    } else {
      g+=`<rect class="front-wall" x="${left}" y="${-r.height}" width="${w}" height="${r.height}" rx=".05"/>`;
      g+=`<path class="floor" d="M${left} 0H${right}"/><text x="${left}" y=".23" class="guide-label">Floor</text>`;
    }
    if (r.guides) {
      levels(tv).forEach((z,i)=>{
        const selected=r.objects[this._sel?.obj];
        const target=selected?.points ? selected.points[this._sel.pt] : selected;
        const active=target && Math.abs(target.z-z)<1e-5;
        const label=["Top","Middle","Bottom"][i];
        if(this._angled){
          const along=tv.width*.85;
          g+=`<g class="level ${active?"matched":""}"><path d="M${-faceX*along} ${-z-faceY*along}L${faceX*along} ${-z+faceY*along}"/></g>`;
        } else g+=`<g class="level ${active?"matched":""}">
          <path d="M${left} ${-z} H${right}"/>
          <text x="${left-.08}" y="${-z-.02}" text-anchor="end">${label}</text>
          <text x="${left-.08}" y="${-z+.13}" text-anchor="end">${this._measure(z)} ${this._measureUnit}</text></g>`;
        if(this._angled && target){
          const q=project({...target,z});
          g+=`<path class="height-tick" d="M${q.x-.23} ${q.y}h.46"/>`;
        }
      });
    }
    // Reuse the same 24 sampled cells for the screen and its diffuse spill.
    g+=`<defs>
        <filter id="tvBlur" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="${tv.width*.04}"/></filter>
        <filter id="ambient" x="-50%" y="-80%" width="200%" height="260%"><feGaussianBlur stdDeviation="${tv.width*.115}"/></filter>
        <g id="tvPixels">`;
    for(let i=0;i<24;i++) {
      const dx=tv.width/6, dy=h/4;
      g+=`<rect data-tvcell="${i}" x="${(i%6)*dx-.02}" y="${Math.floor(i/6)*dy-.02}" width="${dx+.04}" height="${dy+.04}"/>`;
    }
    g+=`</g></defs>
        <g class="mount" transform="${this._angled?`matrix(${faceX} ${faceY} 0 1 0 0)`:""} translate(${-tv.width/2} ${-tv.bottom-h})">
        <use class="tv-glow" href="#tvPixels" filter="url(#ambient)" pointer-events="none"/>
        <rect width="${tv.width}" height="${h}" rx=".035" fill="#111827" stroke="${this._sel?.tv?"var(--primary-color)":"#8291a6"}" stroke-width=".05"/>
        <svg width="${tv.width}" height="${h}" overflow="hidden"><use href="#tvPixels" filter="url(#tvBlur)"/></svg>
        <rect class="bezel" width="${tv.width}" height="${h}" fill="none" stroke="#10151f" stroke-width=".04" rx=".025"/>
      <text class="tv-caption" x="${tv.width/2}" y="${h/2+.05}">${this._sel?.tv && (!this._angled || faceX>.7) ? +(tv.width/WIDTH_PER_INCH).toFixed(1)+"″" : ""}</text></g>`;
    r.objects.forEach((o,i)=>{
      const points=o.points||[o], col=this._tone(o);
      if (o.points) {
        g+=`<polyline points="${coords(pathPoints(o).map(project))}" class="path sel" stroke="${col}"/>`;
        const leds=pathLeds(pathPoints(o),r);
        leds.forEach(([led,p],k)=>{
          if (k%Math.ceil(leds.length/140) && !(this._segmentCheck?.id===o.id && [this._segmentCheck.first,this._segmentCheck.last].includes(led))) return;
          const q=project(p);
          g+=`<circle class="led" cx="${q.x}" cy="${q.y}" r="0.04" data-o="${i}" data-led="${led}"/>`;
        });
      }
      points.forEach((p,j)=>{
        if(o.ring && j) return;
        const {x,y}=project(p), active=this._sel?.obj===i && (!o.points || this._sel.pt===j);
        const name=this._objName(o);
        const label=o.ring?"Start":o.points ? `Point ${j+1}` : (name.length>22 ? name.slice(0,21)+"…" : name);
        const caption=this._angled && !active ? "" : active ? `${label} · ${this._measure(p.z)} ${this._measureUnit}` : o.points ? "" : label;
        const yLabel=y-(o.ring?.wall ? Math.max(0,y-Math.min(...points.map(p=>project(p).y))) : 0);
        const half=Math.min(w/2,caption.length*.044+.11);
        const xLabel=clamp(x,left-pad+half,right+.65-half);
        if(!o.points && this._angled) g+=`<circle class="aura" cx="${x}" cy="${y}" r=".28" fill="${col}"/>`;
        const stem=this._angled && (active || !o.points || !j || j===points.length-1);
        if(stem) g+=`<ellipse class="foot" cx="${x}" cy="${y+p.z}" rx=".085" ry=".045" fill="${col}"/>`;
        g+=`<path class="stem ${active?"strong":""}" opacity="${this._angled?1:0}" d="M${x} ${y}v${p.z}" style="display:${stem?"inline":"none"}"/>
          <g class="handle lift ${active?"vsel":""}" data-obj="${i}" ${o.points?'data-pt="'+j+'"':""}>
          <circle class="lamp" cx="${x}" cy="${y}" r="${o.points?.length ? (active?.105:.075) : .17}" stroke="${col}" data-o="${i}" ${o.points?'data-led="'+p.led+'"':""}/>
          ${active&&caption?`<rect class="caption" x="${xLabel-half}" y="${yLabel-.61}" rx=".07" width="${half*2}" height=".31"/>`:""}
          <text text-anchor="middle" x="${xLabel}" y="${yLabel-(active?.4:.24)}">${escapeText(caption)}</text></g>`;
      });
    });
    if(this._sel?.obj!=null) g+=this._resizeHandles(r.objects[this._sel.obj],this._sel.obj,project)+this._highlightSide(project);
    svg.innerHTML=g;
    svg.querySelectorAll(".resize").forEach(el=>el.onpointerdown=this._resizeStart);
    svg.querySelector(".mount").onpointerdown=e=>this._raiseTV(e);
    svg.querySelectorAll(".lift").forEach(h=>h.onpointerdown=e=>this._dragHeight(e,h));
    this._paintColours();
  }

  _drawPlan() {

    const svg = this.shadowRoot.getElementById("plan"), r = this._room, pad = 0.6;
    const $=id=>this.shadowRoot.getElementById(id), draft=this._drawing;
    $("top").classList.toggle("on", !this._elevation);
    $("height").classList.toggle("on", this._elevation);
    $("drawing").hidden=!draft;
    $("helpSetup").disabled=!!draft;
    $("guide").hidden=!!draft||this._stepIndex==null;
    $("workspace").classList.toggle("drawing",!!draft);
    $("mixFold").querySelector(".summary-note").textContent=this._names.includes(this._layoutName) ? this._layoutName : "This layout";
    $("mixFold").hidden=!!draft;
    for (const id of ["draw","rectangle","height","w","d","h","viewer"]) $(id).disabled=!!draft;
    $("rectangle").hidden=!r.walls || this._elevation;
    $("setupTV").disabled=!!draft;
    $("setupTV").classList.toggle("on",!!this._sel?.tv);
    $("tvsettings").hidden=!this._sel?.tv;
    if (!this._sel?.tv) $("tvError").textContent="";
    if(this._sel?.tv && this.shadowRoot.activeElement!==$("diagonal") && this.shadowRoot.activeElement!==$("bottom")) this._syncTVFields();
    $("heightTools").hidden=!this._elevation;
    $("draw").hidden=this._elevation;
    $("guides").checked=r.guides;
    $("snapHeight").checked=r.snap_height;
    $("angled").checked=this._angled;
    $("camera").hidden=!this._elevation||!this._angled;
    $("front").textContent=this._camera?`${this._camera}° · Reset view`:"Front";
    $("undo").disabled=!draft?.length;
    $("close").textContent=this._stripDraft?"Finish strip":"Close room";
    $("close").disabled=!(draft?.length>=(this._stripDraft?2:3));
    $("addFold").hidden=!!draft;
    $("um").disabled=$("uf").disabled=!!draft;
    $("save").disabled=!!draft || !this._dirty;
    $("try").disabled=!!draft;
    for(const id of ["top","height"]){
      const selected=(id==="height")===this._elevation;
      $(id).setAttribute("aria-selected",selected);
      $(id).tabIndex=selected?0:-1;
    }
    for (const id of ["layouts","copyLayout","deleteLayout"]) $(id).disabled=!!draft;
    if(draft) $("naming").hidden=true;
    $("hint").textContent=draft ? "Tap connected corners. Tap the first point or Close room to join the walls. Overlaps merge." :
      this._elevation ? "Drag the TV or a light up or down. Use Angled view if lights overlap." :
      "Drag to position. Select the TV to turn it. Use Height to adjust lamps and strips.";
    if(this._stripDraft) $("hint").textContent="Tap the start, then each bend. Finish the strip or tap its start to close it. Check the estimated LED numbers.";
    if(!draft && !this._elevation && r.objects.some(o=>o.ring?.wall))
      $("hint").textContent+=" Wall rings and frames look like lines from above. Open Height to see their shape.";
    if(r.viewer && toLocal(r.viewer,r)[1]<=.05) $("hint").textContent+=" Move the viewing dot in front of the TV to activate it.";
    $("notice").textContent=(r.pause_unplaced ? "Trying or applying a nonempty plan pauses unplaced outputs." : "Unplaced outputs keep their own settings.");
    svg.onpointerdown=()=>{ if(this._sel){ this._sel=null; this._drawAll(); } };
    if (this._elevation) return this._drawElevation(svg,r);
    svg.setAttribute("viewBox", `${-pad} ${-pad} ${r.width + 2 * pad} ${r.depth + 2 * pad}`);
    const tv = tvOf(r), tvSel = this._sel && this._sel.tv;
    const shape=coords(draft && !this._stripDraft ? corners({width:r.width,depth:r.depth}) : corners(r));
    let g=`<defs><clipPath id="bounds"><polygon points="${shape}"/></clipPath></defs>
           <polygon class="room" points="${shape}"/><g clip-path="url(#bounds)">`;
    const gs = this._imp ? 0.6096 : 1;  // grid: 2 ft or 1 m
    for (let x = gs; x < r.width - 1e-6; x += gs) g += `<line class="grid" x1="${x}" y1="0" x2="${x}" y2="${r.depth}"/>`;
    for (let y = gs; y < r.depth - 1e-6; y += gs) g += `<line class="grid" x1="0" y1="${y}" x2="${r.width}" y2="${y}"/>`;
    {
      g+="</g>";
      if (draft) {
        if(draft.length) g+=`<polyline class="wallpath" points="${coords(draft)}"/>`;
        draft.forEach((p,i)=>g+=`<circle cx="${p.x}" cy="${p.y}" class="vertex" r="${i?.07:.13}"/>`);
        svg.innerHTML=g;
        svg.onpointerdown=e=>{
          e.preventDefault();
          const p=this._svgPoint(e);
          if (draft.length>=3 && distance(p,draft[0])<.18)
            return this._stripDraft ? this._finishStrip(true) : this._finishWalls();
          const q={x:clamp(+round(p.x).toFixed(3),0,r.width),y:clamp(+round(p.y).toFixed(3),0,r.depth)};
          if(this._stripDraft) Object.assign(q,fitPoint(r,q));
          if (draft.length<96 && (!draft.length || distance(q,draft.at(-1))>.02)) draft.push(q);
          this._drawPlan();
        };
        return;
      }
      if(r.viewer) g+=`<path class="guide" d="M${tv.x} ${tv.y} L${r.viewer.x} ${r.viewer.y}"/>
        <circle class="seat" cx="${r.viewer.x}" cy="${r.viewer.y}" r=".145"><title>Drag viewing position</title></circle>
        <text class="walltxt" x="${r.viewer.x}" y="${r.viewer.y+.36}">Viewer</text>`;
      const t = 0.14;
      g += `<g class="tvh ${tvSel ? "vsel" : ""}" transform="translate(${tv.x} ${tv.y}) rotate(${-tv.angle})">
              <path class="tvview" d="M ${-tv.width / 2} 0 L ${-tv.width * 0.9} 0.9 L ${tv.width * 0.9} 0.9 L ${tv.width / 2} 0 Z"/>
              <rect class="tv" x="${-tv.width / 2}" y="${-t}" width="${tv.width}" height="${t}" rx="0.03"/>
              <line class="tvface" x1="${-tv.width / 2}" y1="0" x2="${tv.width / 2}" y2="0"/>
              <text class="walltxt" x="0" y="${-t - 0.08}" transform="rotate(${tv.angle} 0 ${-t - 0.08})">TV</text>
              ${tvSel ? `<line class="rotline" x1="0" y1="0" x2="0" y2="0.55"/><circle class="rot" cx="0" cy="0.55" r="0.09"><title>Drag to rotate</title></circle>` : ""}
            </g>`;
    }
    r.objects.forEach((o, oi) => {
      const col = this._tone(o), sel = this._sel && this._sel.obj === oi;
      if (o.kind === "path") {
        const pts = o.points.map(p => `${p.x},${p.y}`).join(" ");
        g += `<${o.closed ? "polygon" : "polyline"} class="path ${sel ? "sel" : ""}" points="${pts}" stroke="${col}" data-obj="${oi}"/>`;
        const leds = pathLeds(pathPoints(o), r), every = Math.max(1, Math.ceil(leds.length / 160));
        leds.forEach(([led, p], i) => {
          if (i % every === 0 || (this._segmentCheck?.id===o.id && [this._segmentCheck.first,this._segmentCheck.last].includes(led))) g += `<circle class="led" data-o="${oi}" data-led="${led}" cx="${p.x}" cy="${p.y}" r="0.045"/>`;
        });
        o.points.forEach((p, pi) => {
          if(o.ring){
            if(pi) return;
            const label=`${p.led} ${o.ring.reverse?"↺":"↻"}`;
            g+=`<g class="handle start-pin" data-obj="${oi}" data-pt="0">
              <circle cx="${p.x}" cy="${p.y}" r=".14" fill="${col}"/>
              <text x="${p.x}" y="${p.y-.2}" text-anchor="middle">${label}</text></g>`;
            return;
          }
          const vs = sel && this._sel.pt === pi;
          const ceil = p.z >= CEILING * r.height;
          g += `<g class="handle ${vs ? "vsel" : ""}" data-obj="${oi}" data-pt="${pi}">
                  <rect x="${p.x - 0.1}" y="${p.y - 0.1}" width="0.2" height="0.2" rx="0.03" stroke="${col}" ${o.channels ? `data-o="${oi}" data-led="${p.led}"` : ""} ${ceil ? 'stroke-dasharray="0.04 0.03"' : ""}/>
                  <text x="${p.x + 0.14}" y="${p.y - 0.12}">${p.led}${o.closed && pi === 0 ? " / " + o.close_led : ""}</text></g>`;
        });
      } else {
        const ceil = o.z >= CEILING * r.height;
        g += `<g class="handle point ${sel ? "vsel" : ""}" data-obj="${oi}">
                <circle class="lamp" data-o="${oi}" cx="${o.x}" cy="${o.y}" r="0.17" stroke="${col}" ${ceil ? 'stroke-dasharray="0.05 0.04"' : ""}/>
                <text x="${o.x}" y="${o.y + 0.36}" text-anchor="middle">${escapeText(this._objName(o))}</text>
                <text class="z" x="${o.x}" y="${o.y + 0.52}" text-anchor="middle">${this._d(o.z).toFixed(1)} ${this._u}</text></g>`;
      }
    });
    if(this._sel?.obj!=null) g+=this._resizeHandles(r.objects[this._sel.obj],this._sel.obj)+this._highlightSide();
    svg.innerHTML = g;
    svg.querySelectorAll(".resize").forEach(el=>el.onpointerdown=this._resizeStart);
    svg.querySelector(".seat")?.addEventListener("pointerdown",e=>this._dragViewer(e));
    svg.querySelectorAll(".handle").forEach(h => h.addEventListener("pointerdown", e => this._startDrag(e, h)));
    svg.querySelector(".tvh").addEventListener("pointerdown", e => this._dragTv(e, e.target.classList.contains("rot")));
    svg.querySelectorAll(".path").forEach(p => p.addEventListener("pointerdown", e => this._dragPath(e, +p.dataset.obj)));

    this._paintColours();
  }

  _svgPoint(e) {
    const svg = this.shadowRoot.getElementById("plan"), pt = svg.createSVGPoint();
    pt.x = e.clientX; pt.y = e.clientY;
    return pt.matrixTransform(svg.getScreenCTM().inverse());
  }

  _startDrag(e, h) {
    e.stopPropagation(); e.preventDefault();
    const oi = +h.dataset.obj, pi = h.dataset.pt !== undefined ? +h.dataset.pt : null;
    this._sel = { obj: oi, pt: pi };
    const shape=this._room.objects[oi].ring;
    if(!shape?.wall && !shape?.frame) this._pulse(this._room.objects[oi],pi);
    this._drawPanel(); this._drawScreen(); this._drawRoute(); this._drawPlacement(); this._devices();
    const ringObj=this._room.objects[oi];
    if(ringObj.ring){
      const r=ringObj.ring, centre=ringCentre(ringObj.points);
      if(r.wall || r.frame) return this._dragPath(e,oi);
      this._track(ev=>{
        const p=this._svgPoint(ev);
        const c=Math.cos(rad(r.facing||0)),s=Math.sin(rad(r.facing||0)),x=p.x-centre.x,y=p.y-centre.y;
        r.start=(360+Math.round(Math.atan2((x*c-y*s)/r.width,(-x*s-y*c)/r.depth)*180/Math.PI))%360;
        drawRing(ringObj,centre,this._room);
        this._changed(false);
      },()=>this._drawAll());
      return;
    }
    const target = pi === null ? this._room.objects[oi] : this._room.objects[oi].points[pi];
    const r = this._room;
    const move = ev => {
      const p = this._svgPoint(ev);
      const B = this._b;
      let x = clamp(p.x, -B, r.width + B), y = clamp(p.y, -B, r.depth + B);
      // snap onto a wall when close to it (from either side)
      if (Math.abs(x) < WALL_SNAP) x = 0; if (Math.abs(r.width - x) < WALL_SNAP) x = r.width;
      if (Math.abs(y) < WALL_SNAP) y = 0; if (Math.abs(r.depth - y) < WALL_SNAP) y = r.depth;
      r.objects[oi].inherit=false;
      Object.assign(target,fitPoint(r,{x:+round(x).toFixed(3),y:+round(y).toFixed(3)},true));
      this._dirty = true;
      this._drawPlan(); this._drawScreen();
    };
    const up = () => {
      if (this._dirty) this._changed(true); else this._drawAll();
    };
    this._track(move,up);
  }

  _dragTv(e, rotate) {
    e.stopPropagation(); e.preventDefault();
    this._sel = { tv: true }; this._drawAll();
    const r = this._room, start = this._svgPoint(e), t0 = tvOf(r);
    const move = ev => {
      const q = this._svgPoint(ev), t = tvOf(r);
      if (rotate) {
        // handle points along the facing direction: angle = atan2(dx, dy); snap to 15 degrees
        let ang = Math.atan2(q.x - t.x, q.y - t.y) * 180 / Math.PI;
        ang = ((Math.round(ang / 15) * 15) % 360 + 360) % 360;
        if(!this._moveTV({...t,angle:ang})) return;
      } else {
        let x = clamp(t0.x + q.x - start.x, 0, r.width), y = clamp(t0.y + q.y - start.y, 0, r.depth);
        if(!this._moveTV({...t,...fitPoint(r,{x:+round(x).toFixed(3),y:+round(y).toFixed(3)},r.snap_tv)})) return;
      }
      this._dirty = true; this._drawPlan(); this._drawScreen();
    };
    const up = () => {
      if (this._dirty) this._changed(true);
    };
    this._track(move,up);
  }

  _dragPath(e, oi) {
    // drag the whole strip: every corner moves together, kept inside the room
    e.stopPropagation(); e.preventDefault();
    this._sel = { obj: oi, pt: null }; this._drawAll();
    const r = this._room, o = r.objects[oi], start = this._svgPoint(e);
    this._pulse(o);
    const orig = o.points.map(p => ({ x: p.x, y: p.y }));
    const xs = orig.map(p => p.x), ys = orig.map(p => p.y);
    const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const move = ev => {
      const q = this._svgPoint(ev);
      let dx = round(q.x - start.x), dy = round(q.y - start.y);
      const B = this._b;
      dx = clamp(dx, -B - minX, r.width + B - maxX); dy = clamp(dy, -B - minY, r.depth + B - maxY);
      // snap the shape's edges onto the walls when close
      if (Math.abs(minX + dx) < WALL_SNAP) dx = -minX; if (Math.abs(r.width - (maxX + dx)) < WALL_SNAP) dx = r.width - maxX;
      if (Math.abs(minY + dy) < WALL_SNAP) dy = -minY; if (Math.abs(r.depth - (maxY + dy)) < WALL_SNAP) dy = r.depth - maxY;
      if (r.walls && orig.some(p=>{
        const next={x:p.x+dx,y:p.y+dy};
        return distance(fitPoint(r,next),next)>1e-6;
      })) return;
      o.inherit=false;
      o.points.forEach((p, i) => { p.x = +(orig[i].x + dx).toFixed(3); p.y = +(orig[i].y + dy).toFixed(3); });
      this._dirty = true; this._drawPlan(); this._drawScreen();
    };
    const up = () => {
      if (this._dirty) this._changed(true); else this._drawAll();
    };
    this._track(move,up);
  }

  _flatOnWall() {
    // put the TV flat against the nearest wall, facing into the room
    const r = this._room, t = tvOf(r);
    const {x,y,angle}=nearestWall(r,t);
    if(this._moveTV({...t,x,y,angle})) this._changed(true);
  }

  /* ------------------------------------------------------------------ live colours */
  _paintColours() {
    const svg = this.shadowRoot && this.shadowRoot.getElementById("plan");
    if (!svg) return;
    const Z = this._zones(), r = this._room, cache = new Map();
    svg.querySelectorAll("[data-tvcell]").forEach(cell=>{
      const i=+cell.dataset.tvcell;
      cell.style.fill=Z ? rgb(sample(Z.zones,Z.cols,Z.rows,...zoneUV(i))) : "#172232";
    });
    const area=this._out(this._live?.area), ref=this._out(r.area_ref);
    this.shadowRoot.getElementById("area").textContent=ref && area?.id!==ref.id ? "Layout · "+ref.title+"  /  Live · "+(area?.title||"None") : area ? "Selected area · "+area.title : "";
    const ledPos = (oi, led) => {
      if (!cache.has(oi)) cache.set(oi, new Map(pathLeds(pathPoints(r.objects[oi]), r)));
      return cache.get(oi).get(led);
    };
    svg.querySelectorAll("[data-o]").forEach(el => {
      const oi = +el.dataset.o, o = r.objects[oi];
      if (!o) return;
      let c = null;
      if (Z) {
        const p = o.kind === "path" ? ledPos(oi, +el.dataset.led) : o;
        if (p) c = this._preview(o, p, +el.dataset.led, Z);
      }
      const check=this._segmentCheck, led=+el.dataset.led;
      if(check && check.id===o.id && led>=check.first && led<=check.last){
        c=led===check.first?[255,255,255]:led===check.last?[255,100,0]:[0,240,170];
      }
      el.style.fill = rgb(c) || (el.classList.contains("lamp") ? "var(--card-background-color, #fff)" : "#999");
    });
    this._drawScreen();
    this._swatches();
  }

  _count(o) { return o.channels?.length || this._out(o.output)?.led_count; }

  async _loadPlan(o, text, apply=false) {
    const out=this._out(o.output);
    if (!o.points || !out) return;
    if (text===undefined && o.mapping==="advanced" && out.segments && !this._plans.has(out.segments)) this._loadPlan(o,out.segments);
    text ??= o.mapping==="advanced" ? o.segments : out.segments;
    if (!text) return;
    const plan=await this._hass.callWS({type:"syncbox_wled/room/segments",count:this._count(o),text})
      .catch(err=>{ if(apply) throw err; return null; });
    if (!plan || !this._room.objects.includes(o)) return;
    this._plans.set(text,plan);
    if(apply && o.mapping==="advanced" && this._drafts.get(o.id)?.trim()===text){
      o.segments=text;
      this._drafts.delete(o.id);
      this._changed();
    } else this._paintColours();
  }

  _preview(o,p,led,Z) {
    const out=this._out(o.output);
    if(!out) return null;
    if (o.mapping==="zones" && o.cells?.length) {
      if(!o.points) return singleColour(Z,o.cells,o.sampling);
      const ids=pathPoints(o).map(v=>v.led), start=Math.min(...ids);
      const count=Math.max(...ids)-start+1;
      return o.ring ? ringColour(Z,o.cells,led-start,count,o.ring) : pickColour(Z,o.cells,led-start,count);
    }
    if (o.mapping==="position") return sample(Z.zones,Z.cols,Z.rows,...toUV(p,this._room));
    if(o.points){
      for (const text of [o.mapping==="advanced" && o.segments,out.segments]) {
        const match=this._plans.get(text)?.findLast(s=>s.first<=led && led<=s.last);
        if (match) return match.path ? pickColour(Z,match.cells,led-match.first,match.last-match.first+1,false) :
                                     pickColour(Z,match.cells,0,1);
      }
    }
    const ch=o.channels?.[led] ?? o.channel;
    const cells=out.channels?.find(c=>c.channel===ch)?.cells || out.cells;
    if(cells?.length) return pickColour(Z,cells,0,1);
    return null;
  }

  _drawRoute(){
    const el=this.shadowRoot.getElementById("route"), o=this._room.objects[this._sel?.obj];
    el.replaceChildren();
    if (!o) return;
    const out=this._out(o.output);
    if(!out) return;
    const strip=!!o.points, advanced=o.mapping==="advanced", zones=o.mapping==="zones";
    const labels={configured:"Configured",position:"Room position",zones:"Screen zones"};
    if(strip) labels.advanced="Advanced segments";
    const count=this._count(o);
    const info={
      configured:out.type==="wled" ? "Colours follow the WLED output settings. Moving corners only changes the drawing." :
        out.type==="hue" ? "Follows the Hue area and configured channel overrides." : "Uses the original output settings.",
      position:"Follows location and height on the plan.",
      zones:strip ? "Tap cells in order. Colour 1 starts at the lowest numbered "+(o.channels?"segment.":"LED.") : "Choose how to combine the selected colours.",
      advanced: o.channels ? `Hue segments 0–${count-1}. Unlisted segments use Hue settings.` :
        `LEDs 0–${count-1}. Ranges address the controller directly. Later lines take priority.`
    };
    el.innerHTML=`<div class="target">${escapeText(this._objName(o))}</div>
      <label class="source">Mapping<select id="mode">${Object.entries(labels).map(([k,v])=>`<option value="${k}" ${k===o.mapping?"selected":""}>${v}</option>`).join("")}</select></label>
      ${zones&&!strip?"":`<div class="muted">${info[o.mapping]||""}</div>`}
      ${o.mapping==="configured" && out.type==="wled" && out.segments ? `
        <details class="ranges" ${this._openRanges?.has(o.id)?"open":""}>
          <summary>Configured LED ranges<span class="summary-note">Read only</span></summary>
          <pre></pre>
          <div class="muted">To keep these ranges even if the output changes, use Advanced segments → Copy configured → Check &amp; preview, then Save this layout.</div>
        </details>`:""}
      ${zones && !strip ? `<label class="source">Combine colours<select id="sampling">
        <option value="average">Average</option><option value="dominant">Dominant</option>
        <option value="brightest">Brightest</option><option value="vibrant">Most vibrant</option>
      </select></label>`:""}
      ${zones ? `<div class="tools zoneActions">
        ${strip?`<button id="reverse">⇄ Reverse</button><button id="perimeter">Perimeter ↻</button>
          <button id="zoneTools" aria-expanded="${this._zoneTools}" aria-controls="edges perimeter">Edges</button>`:""}
        <button id="clear">Clear</button></div>
        <div id="edges" class="tools edges"><button data-side="0">Top →</button><button data-side="1">Right ↓</button><button data-side="2">Bottom ←</button><button data-side="3">Left ↑</button></div>` : ""}
      ${advanced?`<textarea rows="4" spellcheck="false" aria-label="Custom segment ranges"></textarea>
        <div class="muted">One inclusive range per line. Try <code>0-${count-1} top R&gt;L</code>, <code>left B&gt;T</code>, <code>center</code> or <code>c0-1 r0-3</code>.</div>
        <div class="tools"><button id="check">Check &amp; preview</button>${out.segments?'<button id="copy">Copy configured</button>':""}</div>
        <div class="muted" id="validation" role="status"></div>`:""}`;
    const $=s=>el.querySelector(s);
    const ranges=$(".ranges");
    if(ranges){
      ranges.querySelector("pre").textContent=out.segments.trim();
      this._openRanges??=new Set();
      ranges.ontoggle=()=>{
        if(ranges.isConnected) ranges.open ? this._openRanges.add(o.id) : this._openRanges.delete(o.id);
      };
    }
    if($("#sampling")){
      $("#sampling").value=o.sampling||"average";
      $("#sampling").onchange=e=>{o.sampling=e.target.value;this._changed()};
    }
    $("#mode").onchange=e=>{
      o.mapping=e.target.value;
      this._changed();
      this._loadPlan(o);
    };
    if (zones) {
      const assign=cells=>{o.cells=cells;this._changed()};
      const sides=[[0,1,2,3,4,5],[5,11,17,23],[23,22,21,20,19,18],[18,12,6,0]];
      if(strip){
        $("#zoneTools").onclick=()=>$("#zoneTools").setAttribute("aria-expanded",this._zoneTools=!this._zoneTools);
        $("#reverse").onclick=()=>assign([...(o.cells||[])].reverse());
        $("#perimeter").onclick=()=>assign(sides.flatMap(s=>s.slice(0,-1)));
      }
      $("#clear").onclick=()=>assign([]);
      el.querySelectorAll("[data-side]").forEach(b=>b.onclick=()=>assign(sides[+b.dataset.side]));
    }
    if(advanced){
      const field=$("textarea"), note=$("#validation");
      field.value=this._drafts.get(o.id) ?? o.segments ?? out.segments ?? `0-${count-1} top L>R`;
      const change=()=>{
        this._drafts.set(o.id,field.value);
        note.textContent="Check this draft before saving.";
      };
      field.oninput=change;
      if($("#copy")) $("#copy").onclick=()=>{field.value=out.segments;change()};
      if(field.value===o.segments && !this._drafts.has(o.id)) note.textContent="Checked. Choose Save this layout to keep these ranges.";
      else change();
      $("#check").onclick=async()=>{
        try {
          if (!field.value.trim()) {note.textContent="Enter at least one range.";return;}
          this._drafts.set(o.id,field.value);
          await this._loadPlan(o,field.value.trim(),true);
        } catch(err){note.textContent=err.message||String(err)}
      };
    }
  }

  _drawScreen() {
    const el=this.shadowRoot.getElementById("screen"), hint=this.shadowRoot.getElementById("cellhint");
    const Z=this._zones(), sel=this._room.objects[this._sel?.obj];
    if (!el.firstChild) {
      el.innerHTML='<div class="grid6"></div><div class="marks"></div>';
      for(let i=0;i<24;i++) {
        const b=document.createElement("button"), x=i%6, y=Math.floor(i/6);
        const name=`${["Top","Upper","Lower","Bottom"][y]} ${x<2?"left":x>3?"right":"centre"} · ${zoneName(i)}`;
        b.title=name; b.setAttribute("aria-label",name);
        b.onpointerenter=b.onfocus=()=>{hint.textContent=name;this._hover=i};
        b.onpointerleave=b.onblur=()=>{this._hover=null;this._drawScreen()};
        b.onclick=()=>{
          const o=this._room.objects[this._sel?.obj];
          if (!o) {hint.textContent=name; return;}
          const cells=o.cells||[];
          o.cells=cells.includes(i) ? cells.filter(c=>c!==i) : [...cells,i];
          o.mapping="zones";
          this._changed();
        };
        el.firstChild.append(b);
      }
    }
    const selected=sel?.mapping==="zones" ? sel.cells||[] : [];
    [...el.firstChild.children].forEach((b,i)=>{
      b.style.background=Z ? rgb(sample(Z.zones,Z.cols,Z.rows,...zoneUV(i))) : "#33363c";
      const j=selected.indexOf(i);
      b.setAttribute("aria-pressed",String(j>=0));
      b.textContent=j<0 ? "" : sel.points ? j+1 : "✓";
    });
    if(this._hover==null) hint.textContent=sel ? (selected.length?`${selected.length} zone${selected.length===1?"":"s"} selected · Tap again to remove`:"Tap a cell to assign its colour.") : "Select a light or strip to map screen zones.";
    let marks="";
    if(sel?.mapping==="position"){
      const pts=sel.points ? (this._sel.pt!=null ? [sel.points[this._sel.pt]] : sel.points) : [sel];
      for(const p of pts){
        const [u,v]=toUV(p,this._room);
        marks+=`<span class="mark" style="left:${u*100}%;top:${v*100}%"></span>`;
      }
    }
    el.lastChild.innerHTML=marks;
    this.shadowRoot.getElementById("colourMode").textContent = Z !== RAINBOW ? "Live" :
      this._liveColours ? "Waiting for TV · Rainbow" : "Rainbow preview";
    const st = this.shadowRoot.getElementById("status");
    if (st && !this._dirty && !st.textContent.startsWith("Saved"))
      st.textContent = this._live?.streaming ? (this._live.enabled===false ? "Receiving TV colours · Screen sync off" : "Syncing") : "Sync box idle";
  }

  /* ------------------------------------------------------------------ side panel */
  _drawPanel() {
    const el = this.shadowRoot.getElementById("panel"), r = this._room;
    const section=this.shadowRoot.getElementById("geometryFold");
    section.hidden=!this._sel;
    const selected=r.objects[this._sel?.obj];
    section.querySelector("summary").textContent=this._sel?.tv ? "TV position and angle" :
      selected?.points && !selected.channels ? "Strip shape and LEDs" : "Position and height";
    if (!this._sel) { el.innerHTML = `<div class="muted">Select a lamp, strip or the TV to edit it.</div>`; return; }
    if (this._sel.tv) {
      const tv = tvOf(r);
      el.innerHTML = `<div class="ptitle">TV</div>
        <div class="row">x <input data-k="x" type="number" step="${this._step}" value="${this._d(tv.x)}">
          y <input data-k="y" type="number" step="${this._step}" value="${this._d(tv.y)}"> ${this._u}</div>
        <div class="row">Facing <input data-k="angle" type="number" step="5" value="${Math.round(tv.angle)}">°
          <button data-rot="-15">↺</button><button data-rot="15">↻</button></div>
        <div class="btns"><button data-act="flat">Flat on nearest wall</button><button data-act="corner">Into nearest corner</button></div>
        <div class="muted">Drag the TV in Placement to move it or use the round handle to turn it.</div>`;
      el.querySelectorAll("input").forEach(i => i.addEventListener("change", e => {
        const k = e.target.dataset.k, v = +e.target.value;
        const next={...tv};
        if (k==="angle") next.angle=((v%360)+360)%360;
        else next[k]=clamp(this._m(v),0,k==="x" ? r.width : r.depth);
        this._moveTV({...next,...fitPoint(r,next)});
        this._changed(true);
      }));
      el.querySelectorAll("[data-rot]").forEach(b => b.addEventListener("click", () => {
        if(this._moveTV({...tv,angle:((tv.angle + +b.dataset.rot) % 360 + 360) % 360})) this._changed();
      }));
      el.querySelector("[data-act=flat]").addEventListener("click", () => this._flatOnWall());
      el.querySelector("[data-act=corner]").hidden=!!r.walls;
      el.querySelector("[data-act=corner]").addEventListener("click", () => {
        // nearest corner, set back so the screen fits across it, facing the room's centre diagonally
        const cx = tv.x < r.width / 2 ? 0 : r.width, cy = tv.y < r.depth / 2 ? 0 : r.depth;
        const ang = Math.atan2(r.width / 2 - cx, r.depth / 2 - cy) * 180 / Math.PI;
        const back = tv.width / 2;  // centre sits this far out from the corner along the diagonal
        const next={...tv, angle:((Math.round(ang)%360)+360)%360,
                    x:cx+Math.sin(rad(ang))*back, y:cy+Math.cos(rad(ang))*back};
        if(this._moveTV({...next,...fitPoint(r,next)})) this._changed();
      });
      return;
    }
    const o = r.objects[this._sel.obj];
    const zInput = (val, attr) => `
      <div class="zrow"><input type="range" min="0" max="${this._d(r.height)}" step="${this._step}" value="${this._d(val)}" ${attr}>
      <input type="number" min="0" max="${this._d(r.height)}" step="${this._step}" value="${this._d(val)}" ${attr}> ${this._u}</div>
      <div class="presets" ${attr}>${[["Floor", 0], ["Table", 0.8], ["Shelf", 1.5], ["Ceiling", r.height]]
        .map(([n, z]) => `<button data-z="${z}">${n}</button>`).join("")}</div>`;
    let html = "";
    if (o.channels) {
      html+=`<div class="muted">${o.channels.length} Hue segments · drag each handle in Placement or Height. The bridge configuration stays unchanged.</div>`;
    } else if (o.kind === "point") {
      html += `<div class="row">x <input class="xy" data-k="x" type="number" step="${this._step}" value="${this._d(o.x)}">
               y <input class="xy" data-k="y" type="number" step="${this._step}" value="${this._d(o.y)}"> ${this._u}</div>
               <div class="lbl">Height</div>${zInput(o.z, 'data-z-target="obj"')}`;
    } else if(o.ring) {
      const ring=o.ring;
      html+=`<div class="tools">
        <button data-plane="flat" class="${!ring.wall?"on":""}">Flat</button>
        <button data-plane="wall" class="${ring.wall?"on":""}">Wall</button>
        <label>Facing <input type="number" id="ringFacing" value="${ring.facing||0}" step="5">°</label>
      </div><div class="tools">
        <label>Width <input type="number" min="0.05" data-size="width" value="${this._d(ring.width)}"> ${this._u}</label>
        <label>${ring.wall?"Height":"Depth"} <input type="number" min="0.05" data-size="depth" value="${this._d(ring.depth)}"> ${this._u}</label>
        <label class="chk"><input id="lockShape" type="checkbox" ${ring.locked?"checked":""}> Keep ${ring.frame?"square":"round"}</label>
      </div>
      <label class="source">Gradient<select id="axis">
        <option value="horizontal">Horizontal</option><option value="vertical">Vertical</option>
        <option value="around">Around the ${ring.frame?"frame":"ring"}</option></select></label>
      <div class="tools">Start ${(ring.frame?["Top left","Top right","Bottom right","Bottom left"]:["Top","Right","Bottom","Left"]).map((t,i)=>`<button data-start="${i*90}" class="${ring.start===i*90?"on":""}">${t}</button>`).join("")}</div>
      <div class="tools"><button id="direction">${ring.reverse?"↺ Counterclockwise":"↻ Clockwise"}</button>
      <button id="unring">Restore path</button></div>
              <div class="muted">${ring.wall?"Use Start for the first LED. Drag the dot in Height to lift it.":"Drag a corner to resize. Drag the line to move."} Choose Screen zones to change colours.</div>`;
    } else {
      const current=this._sel.pt??o.points.length-1;
      html += `<div class="stripNav">
          <button id="stripCorners" aria-pressed="${!this._stripTools}">Corners</button>
          <button id="stripTools" aria-pressed="${this._stripTools}">Shape &amp; tools</button>
        </div>
        <div class="cornerPicker">
          <button id="prevCorner" aria-label="Previous corner" ${current===0?"disabled":""}>‹</button>
          <select id="corner" aria-label="Strip corner">${o.points.map((p,i)=>`<option value="${i}" ${i===current?"selected":""}>Corner ${i+1} of ${o.points.length} · LED ${p.led}</option>`).join("")}</select>
          <button id="nextCorner" aria-label="Next corner" ${current===o.points.length-1?"disabled":""}>›</button>
        </div>
        <div class="tools stripShapes"><button id="makeRing">Circle or oval</button><button id="makeFrame">Frame</button><button id="drawStrip">Draw strip</button></div><table class="pts"><tr><th></th><th>LED</th><th>x</th><th>y</th><th>z (${this._u})</th><th></th></tr>${o.points.map((p, i) => `
        <tr class="${this._sel.pt === i ? "cur" : ""}" data-pt="${i}"><td>${i + 1}</td>
        <td><label><span>LED</span><input data-k="led" type="number" step="1" min="0" value="${p.led}"></label></td>
        ${["x","y","z"].map(k=>`<td><label><span>${k==="z"?"Height":k.toUpperCase()} (${this._u})</span><input data-k="${k}" type="number" step="${this._step}" value="${this._d(p[k])}"></label></td>`).join("")}
        <td><button class="icon" data-act="del" title="Remove corner" ${o.points.length<=(o.closed?3:2)?"disabled":""}>✕<span> Remove corner</span></button></td></tr>`).join("")}
        ${o.closed ? `<tr class="closing"><td>↺</td><td><input aria-label="Closing LED" data-close type="number" step="1" min="0" value="${o.close_led}"></td>
          <td colspan="4" class="muted">back to corner 1</td></tr>` : ""}</table>
        <label class="chk"><input type="checkbox" data-loop ${o.closed ? "checked" : ""}> Closed loop (last corner joins back to corner 1)</label>
        <div class="btns"><button data-act="add">+ Corner after ${this._sel.pt !== null ? this._sel.pt + 1 : "last"}</button>
        <button data-act="ceil">All at ceiling</button><button data-act="rev">Reverse LEDs</button></div>`;
    }
    html += `<div class="btns"><button class="danger" data-act="remove">Remove from room</button></div>`;
    el.innerHTML = html;

    const ring=o.ring;
    if(ring){
      const centre=ringCentre(o.points);
      const redraw=()=>{
        drawRing(o,centre,r); this._sel.pt=0; this._changed();
      };
      el.querySelectorAll("[data-plane]").forEach(b=>b.onclick=()=>{
        ring.wall=b.dataset.plane==="wall";
        if(ring.wall) {
          ring.facing=tvOf(r).angle;
          if(this._stepIndex!=null) this._angled=this._elevation=true;
        }
        redraw();
      });
      el.querySelector("#ringFacing").onchange=e=>{ring.facing=((+e.target.value%360)+360)%360;redraw()};
      const axis=el.querySelector("#axis");
      axis.value=ring.axis;
      axis.onchange=()=>{ring.axis=axis.value;this._changed()};
      el.querySelector("#direction").onclick=()=>{ring.reverse=!ring.reverse;redraw()};
      el.querySelectorAll("[data-start]").forEach(b=>b.onclick=()=>{ring.start=+b.dataset.start;redraw()});
      el.querySelectorAll("[data-size]").forEach(input=>input.onchange=()=>{
        const key=input.dataset.size;
        ring[key]=clamp(this._m(input.value),.05,key==="depth" && ring.wall?r.height:r[key]);
        if(ring.locked) ring.width=ring.depth=ring[key];
        redraw();
      });
      el.querySelector("#lockShape").onchange=e=>{
        ring.locked=e.target.checked;
        if(ring.locked) ring.depth=ring.width;
        redraw();
      };
      el.querySelector("#unring").onclick=()=>{
        Object.assign(o,o.original_path);
        delete o.original_path;delete o.ring;
        this._sel.pt=0;this._changed();
      };
    }
    const make=el.querySelector("#makeRing");
    if(make){
      const corner=el.querySelector("#corner");
      const select=index=>{
        this._sel.pt=index;
        this._drawAll();
      };
      corner.onchange=()=>select(+corner.value);
      el.querySelector("#prevCorner").onclick=()=>select(+corner.value-1);
      el.querySelector("#nextCorner").onclick=()=>select(+corner.value+1);
      for(const id of ["stripCorners","stripTools"]){
        el.querySelector("#"+id).onclick=()=>{
          this._stripTools=id==="stripTools";
          el.querySelector("#stripTools").setAttribute("aria-pressed",this._stripTools);
          el.querySelector("#stripCorners").setAttribute("aria-pressed",!this._stripTools);
        };
      }
    }
    if(make) el.querySelector("#drawStrip").onclick=()=>{
      this._stripDraft=o;this._drawing=[];this._elevation=false;this._sel=null;this._drawAll();
    };
    const createShape=frame=>{
      const ids=pathPoints(o).map(p=>p.led);
      if(Math.max(...ids)-Math.min(...ids)<4){
        this.shadowRoot.getElementById("movement").textContent="Use at least five LEDs for a closed shape.";return;
      }
      const width=Math.min(r.width,r.depth,1.15);
      o.original_path={points:structuredClone(o.points),closed:!!o.closed,close_led:o.close_led??null};
      o.ring={width,depth:width,start:frame?0:270,reverse:false,axis:frame?"around":"horizontal",frame,locked:true};
      drawRing(o,ringCentre(o.points),r);
      this._sel.pt=0;this._changed();
    };
    if(make){
      make.onclick=()=>createShape(false);
      el.querySelector("#makeFrame").onclick=()=>createShape(true);
    }
    const setZ = z => {
      o.inherit=false;
      z = clamp(+z, 0, r.height);  // metres
      if (o.kind === "point") o.z = z; else if (this._sel.pt !== null) o.points[this._sel.pt].z = z;
      this._changed(true);
    };
    el.querySelectorAll('[data-z-target] input').forEach(i => i.addEventListener("change", e => setZ(this._m(e.target.value))));
    el.querySelectorAll('[data-z-target] input[type=range]').forEach(i => i.addEventListener("input", e => {
      o.z = this._m(e.target.value); this._dirty = true; this._drawPlan(); this._drawScreen();
    }));
    el.querySelectorAll(".presets button").forEach(b => b.addEventListener("click", () => setZ(b.dataset.z)));
    el.querySelectorAll("input.xy").forEach(i => i.addEventListener("change", e => {
      const B = this._b;
      o.inherit=false;
      o[e.target.dataset.k] = clamp(this._m(e.target.value), -B, (e.target.dataset.k === "x" ? r.width : r.depth) + B); Object.assign(o,fitPoint(r,o)); this._changed(true);
    }));
    el.querySelectorAll("table.pts tr[data-pt]").forEach(tr => {
      const pi = +tr.dataset.pt;
      tr.addEventListener("focusin", () => { if (this._sel.pt !== pi) { this._sel.pt = pi; this._drawPlan(); this._drawScreen(); } });
      tr.querySelectorAll("input").forEach(i => i.addEventListener("change", e => {
        const k = e.target.dataset.k, lim = { x: r.width, y: r.depth, z: r.height, led: 99999 }[k];
        const B = k === "z" ? 0 : this._b;
        o.points[pi][k] = k === "led" ? Math.max(0, parseInt(e.target.value) || 0) : clamp(this._m(e.target.value), -B, lim + B);
        Object.assign(o.points[pi],fitPoint(r,o.points[pi]));
        this._changed(true);
      }));
    });
    el.querySelectorAll("[data-act]").forEach(b => b.addEventListener("click", () => this._act(b.dataset.act, o, b)));
    const ci = el.querySelector("[data-close]");
    if (ci) ci.addEventListener("change", e => { o.close_led = Math.max(0, parseInt(e.target.value) || 0); this._changed(true); });
    const lp = el.querySelector("[data-loop]");
    if (lp) lp.addEventListener("change", e => {
      o.closed = e.target.checked;
      if (o.closed && o.close_led == null) {
        const ids=o.points.map(p=>p.led);
        const first=Math.min(...ids), last=Math.max(...ids);
        if(!numberPath(o.points,first,last,true)){
          o.closed=false;
          e.target.checked=false;
          this.shadowRoot.getElementById("movement").textContent="Use fewer corners for this LED range.";
          return;
        }
        o.close_led=last;
      }
      this._changed(true);
    });
  }

  _act(act, o, b) {
    const r = this._room;
    if (act === "remove") { r.objects.splice(this._sel.obj, 1); this._sel = null; }
    else if (act === "ceil") o.points.forEach(p => p.z = r.height);
    else if (act === "rev") {
      const seq = o.points.map(p => p.led);
      if (o.closed) { seq.push(o.close_led); seq.reverse(); o.close_led = seq.pop(); }
      else seq.reverse();
      o.points.forEach((p, i) => p.led = seq[i]);
    }
    else if (act === "del") {
      const pi = +b.closest("tr").dataset.pt;
      if (o.points.length <= (o.closed ? 3 : 2)) return;
      o.points.splice(pi, 1); this._sel.pt = Math.min(pi,o.points.length-1);
    } else if (act === "add") {
      const i = this._sel.pt !== null ? this._sel.pt : o.points.length - 1;
      const a = o.points[i], c = o.points[i + 1] || (o.closed ? { ...o.points[0], led: o.close_led } : null);
      const p = c ? { x: (a.x + c.x) / 2, y: (a.y + c.y) / 2, z: (a.z + c.z) / 2, led: Math.round((a.led + c.led) / 2) }
                  : { x: clamp(a.x + 0.5, 0, r.width), y: a.y, z: a.z, led: a.led + 10 };
      o.points.splice(i + 1, 0, p); this._sel.pt = i + 1;
    }
    this._changed(true);
  }

  _drawPalette() {
    const el = this.shadowRoot.getElementById("palette"), list = this._unplaced(), C = Object.assign({ wled: [], twinkly: [], lights: [] }, this._cands || {});
    const addNew = `<div class="lbl" style="margin-top:12px">Connect a new light</div>
      <div class="addrow"><select id="newlight" aria-label="Add more lights to this room"><option value="">Add more lights to this room</option>
        ${C.wled.length ? `<optgroup label="WLED controllers">${C.wled.map(w => `<option value="wled|${escapeText(w.host)}">${escapeText(w.title)} (${escapeText(w.host)})</option>`).join("")}</optgroup>` : ""}
        ${C.twinkly.length ? `<optgroup label="Twinkly">${C.twinkly.map(w => `<option value="twinkly|${escapeText(w.host)}">${escapeText(w.title)} (${escapeText(w.host)})</option>`).join("")}</optgroup>` : ""}
        ${C.lights.length ? `<optgroup label="Colour lights">${C.lights.map(l => `<option value="light|${l.entity_id}">${escapeText(l.name)}${l.area ? " · " + l.area : ""}</option>`).join("")}</optgroup>` : ""}
      </select><button id="addlight">Add</button></div>
      <div class="muted" id="addmsg">${escapeText(this._addNote || "") || "Add connects the light now and briefly restarts sync on this box."}</div>`;
    if (!this._outputs.length) {
      el.innerHTML = `<div class="muted">No outputs yet.</div>` + addNew;
      this._wireAdd(el);
      return;
    }
    el.innerHTML = `<div class="lbl">Already connected</div>` + (list.length ? list.map((it, i) =>
      `<button class="place" data-i="${i}"><span class="dot" style="background:${this._colour[it.out.id]}"></span>
       ${it.more ? "Add another strip on " : ""}${escapeText(it.name)}<span class="t">${it.out.type==="hue" ? escapeText(it.out.title) : it.out.type}</span></button>`).join("")
      : `<div class="muted">Everything is placed.</div>`) + addNew;
    this._wireAdd(el);
    el.querySelectorAll(".place").forEach(b=>{
      const item=list[+b.dataset.i];
      if(item.more){
        b.setAttribute("aria-expanded","false");
        b.onclick=()=>this._stripRange(b,item);
        return;
      }
      b.draggable=true;
      b.ondragstart=e=>{this._dropItem=item;e.dataTransfer.setData("text/plain",item.name)};
      b.ondragend=()=>{this._dropItem=null};
      b.onclick=()=>this._put(item);
    });
  }

  _stripRange(button,item) {
    const existing=button.nextElementSibling;
    if(existing?.classList.contains("range-form")){
      existing.remove();
      button.setAttribute("aria-expanded","false");
      return;
    }
    const last=item.out.led_count-1;
    const form=document.createElement("form");
    form.className="range-form";
    form.innerHTML=`<div class="muted">Use this controller’s LED numbers (0–${last}). Overlapping LEDs follow the last mapped strip.</div>
      <div class="tools">
        <label>First LED <input type="number" min="0" max="${last-1}" required></label>
        <label>Last LED <input type="number" min="1" max="${last}" required></label>
        <button type="submit">Place strip</button>
      </div>`;
    const [firstLED,lastLED]=form.querySelectorAll("input");
    form.oninput=()=>lastLED.min=String(Number(firstLED.value)+1);
    form.onsubmit=e=>{
      e.preventDefault();
      const {width,depth,height}=this._room;
      const points=[{x:width*.25,y:depth*.5,z:height*.5,led:firstLED.valueAsNumber},
                    {x:width*.75,y:depth*.5,z:height*.5,led:lastLED.valueAsNumber}];
      this._put({...item,s:{kind:"path",points}});
    };
    button.after(form);
    button.setAttribute("aria-expanded","true");
    firstLED.focus();
  }

  _put(it,at,batch=false) {
    const s=structuredClone(it.s);
    const obj = { id: uid(), output: it.out.id, kind: s.kind, mapping:"configured" };
    if(it.out.type==="hue") {
      obj.area=it.out.area;
      obj.inherit=!at;
      const key=it.out.channels.find(c=>c.channel===s.channel)?.member;
      if(key) obj.member=key;
    }
    if(s.channels) Object.assign(obj,{channels:s.channels,service:s.service});
    if (s.kind === "path") { obj.closed = !!s.closed; obj.close_led = s.close_led ?? null; }
    if (s.kind === "path") obj.points = s.points.map(p => ({ x: +(+p.x).toFixed(2), y: +(+p.y).toFixed(2), z: +(+p.z).toFixed(2), led: p.led }));
    else Object.assign(obj, { channel: s.channel ?? null, x: +(+s.x).toFixed(2), y: +(+s.y).toFixed(2), z: +(+s.z).toFixed(2) });
    const points=obj.points||[obj],r=this._room;
    if(at) {
      for(const [axis,max] of [["x",r.width],["y",r.depth]]) {
        const minP=Math.min(...points.map(p=>p[axis])),maxP=Math.max(...points.map(p=>p[axis]));
        const delta=clamp(at[axis]-(maxP+minP)/2,-minP,max-maxP);
        for(const p of points) p[axis]+=delta;
      }
    }
    for(const p of points) Object.assign(p,fitPoint(r,p));
    if(obj.inherit) this._huePosition(obj);
    this._room.objects.push(obj);
    if(batch) return;
    this._loadPlan(obj);
    this._sel = { obj: this._room.objects.length - 1, pt: null };
    this._changed(true);
  }

  _wireAdd(el) {
    const btn = el.querySelector("#addlight"), sel = el.querySelector("#newlight"), msg = el.querySelector("#addmsg");
    btn.addEventListener("click", async () => {
      if (!sel.value) return;
      const [kind, id] = sel.value.split("|");
      btn.disabled = true; msg.textContent = "Adding…";
      const entry=this._entryId;
      try {
        const res = await this._hass.callWS({ type: "syncbox_wled/room/add_output", entry_id: entry, kind,
          ...(kind === "light" ? { entity_id: [id] } : { host: id }) });
        // the sync box reloads with the new output; wait for it, keeping any unsaved edits on the plan
        let fresh = null;
        for (let i = 0; i < 20 && !fresh; i++) {
          await new Promise(r => setTimeout(r, 500));
          try {
            if(entry!==this._entryId) return;
            const g = await this._hass.callWS({ type: "syncbox_wled/room/get", entry_id: entry });
            if(entry!==this._entryId) return;
            if (g.outputs.some(o => o.id === res.output)) fresh = g;
          } catch (e) { /* reloading */ }
        }
        if (!fresh) throw new Error("the sync box didn't come back with the new light");
        this._outputs = fresh.outputs; this._cands = fresh.candidates;
        this._outputs.forEach((o, i) => { if (!this._colour[o.id]) this._colour[o.id] = PALETTE[i % PALETTE.length]; });
        this._unsubscribe(); this._subscribe();
        const out = this._out(res.output);
        this._addNote = `Added ${res.title}. Drag it into place, then apply.`;
        this._put({out, s:out.suggest[0]});
      } catch (e) {
        msg.textContent = `Couldn't add it: ${escapeText(e.message || e)}`;
        btn.disabled = false;
      }
    });
  }
}

const CSS = `
  ha-card { overflow:clip; }
  .wrap {container: room / inline-size}
  header {border-bottom:1px solid var(--divider-color);padding:4px 0 6px}
  .box-row,.identity,.actions,.choices {display:flex;align-items:center;gap:9px}
  .box-row {justify-content:space-between;flex-wrap:wrap;margin-bottom:7px}
  .identity {min-width:0;flex:1}
  .identity .title {font-weight:600;font-size:1.16em;max-width:100%;overflow-wrap:anywhere}
  .identity .tv-icon {width:35px;height:35px;flex:none}
  .identity .status {font-size:.74em;font-weight:400;margin-top:2px}
  .identity #boxPicker {cursor:pointer;border:0;font:inherit;margin-left:-3px;background:transparent;color:var(--primary-text-color);max-width:100%}
  select option {background:var(--card-background-color);color:var(--primary-text-color)}
  .actions button,header button,#workspace #layouts {border-radius:11px;min-height:39px;padding:7px 13px;font-weight:500;font-size:.95em}
  header #deleteLayout {padding:6px 10px;line-height:0}
  #workspace .choices {flex-wrap:wrap;justify-content:flex-start}
  #workspace #layouts {min-width:0;flex:1 1 145px;max-width:100%}
  .toolbar button {min-height:34px;border-radius:18px;padding:5px 14px}
  #dimensions {margin-top:9px;background:var(--secondary-background-color);padding:14px 10px;border-radius:12px;font-size:.93em}
  #workspace input[type=checkbox] {accent-color:var(--primary-color);width:16px;height:16px}
  .mobileMenu {display:none}
  #deleteHint,#liveHint {font-size:.81em;line-height:1.4;margin:6px 0 10px}
  #layouts,#layoutList button:first-child {display:flex;align-items:center;gap:6px;min-width:0;flex-wrap:wrap;text-align:left}
  #layouts::after {content:"⌄";margin-left:auto;color:var(--secondary-text-color);transform:translateY(-2px)}
  .optionName {overflow-wrap:anywhere;font-weight:600}
  .badge {background:color-mix(in srgb,var(--primary-text-color) 9%,transparent);color:var(--primary-text-color);padding:3px 7px;font-size:.8em;border-radius:8px;overflow-wrap:anywhere}
  .badge:is(.Custom,.Live,.Backup,.Hue) {font-size:.69em;letter-spacing:.065em;line-height:1.35;font-weight:700;background:color-mix(in srgb,var(--badge) 15%,transparent);color:color-mix(in srgb,var(--badge) 63%,var(--primary-text-color))}
  .Custom {--badge:#b77afa}.Live {--badge:#3bcc94}.Hue {--badge:#5c9cff}.Backup {--badge:#ecac42}
  #library {max-height:290px;overflow-y:auto;padding:8px 0}
  #filter {font:inherit;border-radius:10px;padding:10px;width:100%;background:var(--secondary-background-color);border:1px solid var(--divider-color)}
  #layoutList>div {display:flex;gap:6px;margin-top:5px}
  #layoutList button:first-child {flex:1}
  #layoutList button:hover {border-color:var(--primary-color)}
  details {border:1px solid var(--divider-color);background:color-mix(in srgb,var(--secondary-background-color) 43%,transparent);border-radius:15px;min-width:0}
  details[open] {padding:0 12px 12px}
  details>summary {display:flex;align-items:center;gap:10px;min-height:44px;list-style:none;text-align:left;font-weight:550;cursor:pointer;overflow-wrap:anywhere;padding:0 12px;font-size:.94em}
  details>summary::-webkit-details-marker {display:none}
  details[open]>summary {padding-inline:0}
  details>summary:after {content:"";width:7px;height:7px;flex:none;border:solid var(--secondary-text-color);border-width:0 1.6px 1.6px 0;transform:rotate(45deg);margin:-3px 5px 0 auto}
  details[open]>summary:after {transform:rotate(225deg);margin-top:3px}
  .summary-note {font-weight:400;color:var(--secondary-text-color);font-size:.87em}
  .planbox details {margin-top:10px}
  .planbox .pause {margin-top:0}
  .tabs {display:flex;max-width:430px;gap:12px;margin:8px auto 12px}
  .tabs button {display:flex;justify-content:center;align-items:center;gap:8px;flex:1;min-height:44px;border:1px solid var(--divider-color);border-radius:100px;font-weight:600;font-size:1em;background:var(--secondary-background-color)}
  .tabs button svg {width:19px;height:19px;fill:none;stroke:currentColor;stroke-width:1.8;stroke-linejoin:round;stroke-linecap:round}
  .tabs button.on,#trialBar #keep {border-color:var(--primary-color);background:var(--primary-color);color:var(--text-primary-color,#fff)}
  #devices {display:flex;overflow-x:auto;gap:8px;scrollbar-width:thin;padding-bottom:5px}
  #devices:empty {display:none}
  #devices button {flex:0 0 auto;max-width:174px;text-overflow:ellipsis;white-space:nowrap;overflow:hidden;min-height:42px;font-size:.91em;border-radius:13px}
  #devices button:before {content:"";display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--dot);margin-right:7px}
  #devices button[aria-pressed=true] {border-color:var(--dot);background:color-mix(in srgb,var(--dot) 17%,var(--card-background-color));box-shadow:inset 0 0 0 1px var(--dot)}
  .wall-face {fill:color-mix(in srgb,#7081ab 30%,var(--card-background-color));stroke:var(--divider-color);stroke-width:.015}
  .wall-face.shade {fill:color-mix(in srgb,#64739a 48%,var(--card-background-color))}
  .room.floor-face {fill:color-mix(in srgb,#899bc4 19%,var(--card-background-color));stroke:var(--divider-color);stroke-width:.02}
  .floor-grid {stroke:var(--primary-text-color);stroke-width:.01;opacity:.16}
  .lift[data-pt] .lamp {stroke-width:.026}
  .stem {stroke:var(--primary-text-color);stroke-width:.028;opacity:.38;pointer-events:none}
  .stem.strong {opacity:.92;stroke-width:.045}
  .foot {pointer-events:none}
  .gain {display:flex;align-items:center;justify-content:center;gap:8px;flex-wrap:wrap;margin-top:10px}
  .gain input {width:min(44%,200px);accent-color:var(--primary-color)}
  .gain output {width:3em}
  #workspace[inert] {opacity:.6}
  #workspace[aria-busy="true"] {transition:opacity .2s .3s}
  #trialBar {position:sticky;top:0;padding:10px;border:1px solid var(--primary-color);border-radius:12px;background:var(--card-background-color)}
  #boxPicker {max-width:min(270px,60vw);font-size:.86em}
  #try {min-height:42px;width:100%;border-radius:12px;font-weight:600;margin-top:14px}
  #try:enabled {border-color:var(--primary-color);background:color-mix(in srgb,var(--primary-color) 14%,var(--card-background-color))}
  #trialBar {z-index:2;top:8px}
  .title .source {margin:0}
  .title {min-width:0}
  .wrap { padding: 12px 16px 16px; }
  .msg { padding: 24px; color: var(--secondary-text-color); } .err { color: var(--error-color); }
  .resize {cursor:nwse-resize;fill:var(--card-background-color);stroke:var(--primary-color);stroke-width:.038}
  .resize:hover {fill:var(--primary-color)}
  .start-pin {cursor:grab}
  .start-pin circle {stroke:var(--primary-text-color);stroke-width:.035}
  input[data-size],#ringFacing {width:58px}
  #lengthBar {width:90%;accent-color:var(--primary-color)}
  #calibrate {padding:9px}
  #calibrate:has(#checkSides) {background:none;border:0;margin:0;padding-bottom:0}
  .camera button {min-width:39px;min-height:34px;border-radius:14px}
  .camera button:not(#front) {font-size:1.25em;padding:2px 10px}
  .head { justify-content:center;display: flex; flex-wrap: wrap; gap: 10px 16px; align-items: center; margin-bottom: 10px; }
  .title { font-size: 1.2em; font-weight: 500; margin-right: auto; }
  .head input[type=number] { width: 68px; }
  input, button { font: inherit; color: var(--primary-text-color); }
  input[type=number] { background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 6px; padding: 3px 5px; }
  button { background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 8px; padding: 5px 10px; cursor: pointer; }
  button:disabled { opacity: .5; cursor: default; }
  #save:not(:disabled) { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .danger { color: var(--error-color); }
  .status { color: var(--secondary-text-color); font-size: .9em; }
  .units { display: inline-flex; } .units button { border-radius: 0; padding: 3px 9px; }
  .units button:first-child { border-radius: 8px 0 0 8px; } .units button:last-child { border-radius: 0 8px 8px 0; border-left: none; }
  .units button.on { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .chk { display: flex; align-items: center; gap: 4px; }
  .body { display: flex; gap: 16px; flex-wrap: wrap; }
  .planbox { flex: 1 1 420px; min-width: min(280px,100%); text-align:center; }
  #plan { width: 100%; height: auto; max-height: 70vh; touch-action: none; user-select: none; display: block; }
  .hint, .muted { color: var(--secondary-text-color); font-size: .85em; margin-top: 4px; }
  .side { flex: 0 1 382px; max-width:100%; min-width:min(260px,100%); margin-inline:auto; text-align:center; display: flex; flex-direction: column; gap: 14px; }
  @container room (min-width:680px) and (max-width:820px) {
    .body {display:grid;grid-template-columns:minmax(0,1fr) 332px;gap:12px;align-items:start}
    .planbox,.side {min-width:0;width:100%}
    .side {font-size:.94em}
  }
  .lbl { font-size: .8em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); margin: 2px 0 6px; }
  #screen { position: relative; }
  .grid6 { display: grid; gap: 2px; aspect-ratio: 16/9; background: #111; padding: 2px; border-radius: 6px; }
  .grid6 { grid-template-columns: repeat(6,1fr); grid-template-rows: repeat(4,1fr); }
  .grid6 button { padding:0; min-width:0; border-radius:3px; border:0; font-weight:700; color:white; text-shadow:0 1px 3px black,0 0 4px black; }
  .grid6 button:is(:hover,:focus-visible) {outline:2px solid white;outline-offset:-3px}
  .grid6 button[aria-pressed=true] {box-shadow:inset 0 0 0 2px #fff,inset 0 0 0 3px #0009}
  #route .ranges {margin-top:8px;border:1px solid var(--divider-color);border-radius:10px;background:var(--card-background-color);padding-inline:11px}
  #route .ranges summary {font-size:.9em;min-height:40px}
  #route .ranges pre {margin:0 0 7px;text-align:left;white-space:pre-wrap;overflow-wrap:anywhere;max-height:10em;overflow:auto;color:var(--primary-color);line-height:1.6}
  #cellhint {margin:7px auto;min-height:1.3em}
  .tools,.source {display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:7px;margin:9px auto}
  [hidden] {display:none !important}
  .tools button {font-size:.92em}
  .edges button {font-size:.87em;padding:5px 8px}
  .target {font-weight:600; margin-top:12px}
  .source select,textarea {font:inherit; color:var(--primary-text-color); background:var(--secondary-background-color); padding:6px 10px;border:1px solid var(--divider-color);border-radius:8px}
  textarea {box-sizing:border-box;width:100%;resize:vertical;margin-top:8px;font-family:monospace}
  .pause {justify-content:center;margin-top:14px}
  .layouts {display:flex;align-items:center;justify-content:center;gap:8px;flex-wrap:wrap;padding:8px 0}
  .layouts label {display:flex;align-items:center;gap:8px;max-width:100%}
  .layouts select,.layouts input {font:inherit;min-width:0;max-width:min(280px,55vw);padding:6px 9px;color:var(--primary-text-color);background:var(--secondary-background-color);border:1px solid var(--divider-color);border-radius:7px}
  #layoutMsg {text-align:center;overflow-wrap:anywhere}
  #naming .muted {width:100%;text-align:center}
  .group { background:var(--secondary-background-color); border:1px solid var(--divider-color); border-radius:12px; padding:12px; margin:10px auto; text-align:center; }
  .group input[type=number] { width:65px; background:var(--card-background-color); }
  .group .tools label { white-space:nowrap; }
  .section-title { font-size:1em; font-weight:600; }
  .attach { justify-content:center; margin-top:8px; font-weight:500; }
  .align { margin-bottom:0; }
  .tools button.on { background:var(--primary-color);color:var(--text-primary-color,#fff); }
  #movement:empty {display:none}
  .front-wall {fill:var(--secondary-background-color)}
  .floor {stroke:var(--secondary-text-color);stroke-width:.02}
  .level path,.height-tick {fill:none;stroke:var(--secondary-text-color);stroke-width:.014;stroke-dasharray:.06 .05}
  .level text,.guide-label {font-size:.125px;fill:var(--secondary-text-color)}
  .level.matched path,.height-tick {stroke:var(--primary-color); stroke-width:.025;stroke-dasharray:none}
  .level.matched text {fill:var(--primary-color);font-weight:600}
  .mount {cursor:ns-resize}
  .tv-caption {font-size:.17px;text-anchor:middle;font-weight:600;fill:white;paint-order:stroke;stroke:#1118;stroke-width:.025}
  .guide,.wallpath {fill:none;stroke:var(--primary-color);stroke-width:.02;stroke-dasharray:.07 .06;opacity:.6;pointer-events:none}
  .wallpath {stroke-width:.05;opacity:1;stroke-dasharray:none}
  .vertex,.seat {fill:var(--primary-color);stroke:var(--card-background-color);stroke-width:.035}
  .seat {cursor:grab}
  .tvview.display {opacity:.3;stroke:var(--primary-color);stroke-width:.05}
  .handle.lift {cursor:ns-resize}
  .ptitle,.btns,.presets,.row {justify-content:center}
  #panel {overflow-x:auto}
  #notice,.hint {max-width:46em;margin-inline:auto}
  .tools label {font-size:.92em}
  .place .t {max-width:46%; overflow-wrap:anywhere}
  .mark { box-sizing:border-box; position: absolute; width: 12px; height: 12px; margin: -6px 0 0 -6px; border: 2px solid #fff; border-radius: 50%; box-shadow: 0 0 0 2px #000; pointer-events: none; }
  .room { fill: var(--secondary-background-color); stroke: var(--primary-text-color); stroke-width: .04; }
  .grid { stroke: var(--divider-color); stroke-width: .01; }
  .tv { fill: var(--primary-text-color); } .tvh { cursor: grab; } .tvh.vsel .tv { fill: var(--primary-color); }
  .tvview { fill: var(--primary-color); opacity: .08; pointer-events: none; }
  .tvface { stroke: var(--primary-color); stroke-width: .03; }
  .rotline { stroke: var(--primary-color); stroke-width: .015; stroke-dasharray: .04 .03; }
  .rot { fill: var(--card-background-color, #fff); stroke: var(--primary-color); stroke-width: .03; cursor: crosshair; } .tvh.vsel .tv { fill: var(--primary-color); }
  .walltxt { font-size: .16px; fill: var(--secondary-text-color); text-anchor: middle; }
  .path { fill: none; stroke-width: .12; stroke-opacity: .25; cursor: move; }
  .path.sel { stroke-opacity: .8; }
  .led { stroke: none; pointer-events: none; }
  .handle { cursor: grab; }
  .handle rect { fill: var(--card-background-color, #fff); stroke-width: .035; }
  .handle text { font-size: .14px; fill: var(--primary-text-color); pointer-events: none; }
  .handle text.z { fill: var(--secondary-text-color); font-size: .12px; }
  .lamp { stroke-width: .05; }
  .vsel rect, .vsel .lamp { stroke-width: .07; filter: drop-shadow(0 0 .05px var(--primary-color)); }
  .vsel rect { fill: var(--primary-color); }
  .ptitle { font-weight: 500; display: flex; align-items: center; gap: 6px; margin-bottom: 8px; }
  .dot { display: inline-block; width: 10px; height: 10px; border-radius: 50%; flex: none; }
  .row { display: flex; gap: 6px; align-items: center; margin-bottom: 8px; } .row input { width: 64px; }
  .zrow { display: flex; gap: 6px; align-items: center; } .zrow input[type=range] { flex: 1; } .zrow input[type=number] { width: 60px; }
  .presets { display: flex; gap: 4px; margin: 6px 0; flex-wrap: wrap; } .presets button { padding: 3px 8px; font-size: .85em; }
  .btns { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  table.pts { border-collapse: collapse; width: 100%; font-size: .9em; }
  table.pts th { font-weight: 400; color: var(--secondary-text-color); text-align: left; }
  table.pts input { width: 46px; padding: 2px 3px; } table.pts tr.cur { background: var(--secondary-background-color); }
  .icon { padding: 1px 6px; }
  .range-form {margin-bottom:10px}
  .range-form input {width:62px}
  .addrow { display: flex; gap: 6px; } .addrow select { flex: 1; min-width: 0; font: inherit; color: var(--primary-text-color);
    background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 8px; padding: 4px; }
  .place { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; margin-bottom: 4px; }
  .place .t { margin-left: auto; font-size: .75em; color: var(--secondary-text-color); text-transform: uppercase; }

  /* Room first. Keep the plan and controls together on landscape tablets. */
  ha-card {
    --card-background-color:#111922; --secondary-background-color:#1a2533;
    --primary-color:#64e4da; --text-primary-color:#0b282e;
    --primary-text-color:#f3f7fc; --secondary-text-color:#b2c2d6;
    --divider-color:#304050; --error-color:#ff979d; color-scheme:dark;
    color:var(--primary-text-color); background:var(--card-background-color);
    border-radius:21px; border:1px solid var(--divider-color);
  }
  .wrap {padding:0;line-height:1.4}
  #workspace {background:#111922}
  header {padding:12px 17px;background:var(--secondary-background-color)}
  #workspace button {font-weight:550}
  #workspace button:enabled:hover {border-color:var(--primary-color)}
  #workspace button:focus-visible {outline:2px solid var(--primary-color);outline-offset:2px}
  #workspace #layouts,header button:not(#save) {background:#15202c}
  .badge.Custom {--badge:#62e4db}
  .side,.planbox {box-sizing:border-box;min-width:0}
  .planbox {padding:14px 18px;background:radial-gradient(closest-side at 50% 40%,#1c2a38,transparent)}
  .side {background:var(--secondary-background-color);padding:8px 17px 14px;gap:0;margin:0;width:100%}
  .side details {background:none;border:none;border-bottom:1px solid var(--divider-color);border-radius:0;padding-inline:0}
  .side details:last-child {border:none}
  .side summary {padding-inline:0;min-height:48px}
  #lampSettings summary {font-size:1.17em}
  #lampSettings summary:before {content:"";width:11px;height:11px;background:var(--primary-color);border-radius:50%;box-shadow:0 0 14px #62e4db66}
  #lampSettings .gain {margin:0 0 4px}
  .side :is(button,select), .side .source select {background:#14202d}
  .side .target {display:none}
  #try:enabled {color:var(--primary-color);background:#213841;border-color:#478789}
  .grid6 {gap:3px;padding:0;background:transparent}
  .grid6 button {border-radius:5px}
  .toolbar {margin:0 0 12px}
  .toolbar button {padding:5px 10px;font-size:.87em}
  .tabs {max-width:366px}
  .hint {margin-bottom:12px}
  #layoutMsg:empty {margin:0}
  #workspace .tools label {font-size:.88em}
  #workspace .side details[open] {padding-bottom:12px}
  #workspace .side .muted {line-height:1.32}
  #scene .lift text {font-size:.16px}
  .side #lampSettings .muted {margin-top:5px}
  #layoutMsg:not(:empty),#dimensions,#naming {padding:10px 14px}
  #guide {display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:12px;padding:12px 18px;background:#13232d;border-bottom:1px solid var(--divider-color)}
  .steps {display:flex;gap:5px;flex-wrap:wrap;justify-content:center}
  #guide button {font-size:.88em;min-height:36px}
  #guide button[aria-pressed=true],#helpSetup[aria-expanded=true] {border-color:var(--primary-color);color:var(--primary-color)}
  #guideHint {font-size:.9em;flex:1 1 230px;color:var(--secondary-text-color)}
  #nextStep {background:var(--primary-color);color:var(--text-primary-color)}
  #mixer label {display:grid;grid-template-columns:minmax(80px,1fr) minmax(70px,1.3fr) 44px;gap:10px;align-items:center;text-align:left;min-height:44px;border-top:1px solid var(--divider-color);font-size:.92em}
  #mixer span {overflow-wrap:anywhere}
  #mixer span:before {content:"";display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--tone);margin-right:8px}
  #mixer input {min-width:0;width:100%;accent-color:var(--tone)}
  #mixer output {text-align:right;font-variant-numeric:tabular-nums}
  #scene .wall-face {fill:#35445a;stroke:#45546c}
  #scene .wall-face.shade {fill:#303d54}
  #scene .floor-face {fill:#283449;stroke:#52617b}
  #scene .room:not(.floor-face) {fill:#1c2a38;stroke:#8298b1}
  #scene .grid {stroke:#3c5167}
  #scene .lift:not([data-pt]) .lamp {stroke:white;stroke-width:.025}
  #scene .lift:not([data-pt]).vsel .lamp {filter:drop-shadow(0 0 .12px var(--primary-color))}
  #scene .handle text {paint-order:stroke;stroke:#142131;stroke-width:.045}
  #scene .level path {stroke-width:.014}
  #scene .stem.strong {stroke-width:.022}
  #scene .stem {stroke-width:.018}
  #scene .tv-glow {opacity:.53}
  #advancedSync {text-align:left}
  #advancedSync label {display:flex;justify-content:space-between;margin-top:14px;font-weight:550}
  #advancedSync output {color:var(--primary-color);font-variant-numeric:tabular-nums}
  #advancedSync input {width:100%;margin:0;min-height:36px;accent-color:var(--primary-color)}
  #workspace #advancedSync input:disabled {cursor:default;opacity:.55}
  #scene .aura {opacity:.33;filter:blur(.16px);pointer-events:none}
  #lampSettings summary:before {background:var(--tone);box-shadow:0 0 14px var(--tone)}
  #scene .lift:not([data-pt]).vsel .lamp {filter:none}
  #workspace .side .source {font-size:.93em}
  #workspace #try {display:flex;align-items:center;justify-content:center;gap:9px}
  #workspace #try:before {content:"▷";font-size:1.2em}
  #workspace #trialHint {font-size:.81em}
  #workspace .side .source select {border-radius:10px}
  #guide + .body .planbox {min-width:0}
  #workspace .side .gain input {accent-color:var(--primary-color)}
  #workspace .side .gain {justify-content:space-between}
  #workspace .side .gain output {text-align:right}
  #workspace .side .gain input {flex:1}
  #workspace .toolbar button,#workspace .camera button {min-height:36px}
  #workspace #devices button {font-size:.88em}
  #workspace #devices {gap:9px}
  #workspace .grid6 button {border-radius:5px}
  #workspace #colourMode {margin-top:0;order:-1;margin-right:auto}
  #workspace .planbox #scene {clear:both}

  #scene .lift .caption {fill:#142230;stroke:none;filter:none;pointer-events:none}
  .below,.angleBar {display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
  .below {margin:6px 0 15px;color:var(--secondary-text-color)}
  .below .hint {margin:0;text-align:left;flex:1 1 180px}
  .below label {font-size:.86em}
  .angleBar {justify-content:center}
  #workspace input[type=checkbox] {appearance:none;position:relative;display:inline-block;flex:none;width:31px;height:18px;border-radius:20px;background:#435367;cursor:pointer}
  #workspace input[type=checkbox]:checked {background:var(--primary-color)}
  #workspace input[type=checkbox]:before {content:"";position:absolute;top:3px;left:3px;width:12px;height:12px;background:white;border-radius:50%}
  #workspace input[type=checkbox]:checked:before {left:16px;background:#133039}
  #workspace input[type=range] {cursor:pointer}
  #workspace .source {justify-content:space-between;margin:10px 0}
  #workspace .source select {max-width:65%}
  .side .tools.edges {gap:5px}
  .side .edges button {flex:1;padding:6px 3px;min-height:33px}
  #workspace .side .tools {margin:5px auto 9px}
  #workspace .side #try {margin:7px 0 3px}
  .planbox .toolbar button {border-radius:10px}
  #devices button {max-width:200px}
  #workspace .steps button {display:flex;align-items:center;gap:7px;background:transparent;border:0;border-radius:40px;padding:4px 6px}
  .steps button:before {content:attr(data-number);display:grid;place-items:center;background:#314254;border-radius:50%;width:25px;height:25px}
  .steps button[aria-pressed=true]:before {background:var(--primary-color);color:#092326}
  #workspace .steps button[data-number="✓"]:before {background:#254849;color:var(--primary-color)}
  #guide .steps {gap:10px}
  .balance-head,#mixer label {display:grid;grid-template-columns:minmax(85px,1.15fr) minmax(44px,.55fr) minmax(70px,1.35fr) 42px;gap:12px;padding:8px 10px}
  #mixer label {min-height:38px}
  .balance-head {font-size:.73em;font-weight:600;letter-spacing:.07em;color:var(--secondary-text-color);text-transform:uppercase;text-align:left}
  #mixer i {height:12px;border-radius:7px;display:block}
  #mixer .current {background:#243444;border-radius:8px}
  #mixer .current span {font-weight:650}
  #workspace.balancing .planbox:has(#mixFold[open]):not(:has(#drawing:not([hidden]))) :is(#scene,.angleBar,.below,.tabs,#tvsettings,#calibrate) {display:none}
  #workspace.balancing #mixFold {border-radius:16px;padding:8px 14px 16px}
  #workspace.balancing #mixFold summary {font-size:1.15em}
  #workspace.balancing #mixFold summary:after {content:"Show room";width:auto;height:auto;transform:none;border:0;font-size:.77em;color:var(--primary-color)}
  #workspace.balancing #mixFold:not([open]) summary:after {content:"Show mixer"}
  .drawing .below label {display:none}
  .planbox .toolbar:has(#draw[hidden]) {gap:8px}
  @container room (min-width:1040px) {
    .planbox:has(#height[aria-selected=true]) .toolbar {float:right;margin:3px 0 5px 8px}
    .planbox:has(#height[aria-selected=true]) .tabs {margin:0 0 12px;max-width:325px}
    .angleBar {clear:both;justify-content:space-between}
    .planbox .angleBar .tools {margin:0}
    #workspace:not(.balancing) .planbox:has(#height[aria-selected=true]) .toolbar {max-width:51%}
    #workspace.balancing .planbox .toolbar {float:none;max-width:none;margin-bottom:15px}
  }
  @container room (max-width:860px) {
    #mixer label,.balance-head {grid-template-columns:minmax(70px,1fr) minmax(60px,1fr) 38px;gap:5px;padding-inline:0}
    #mixer i,.balance-head span:nth-child(2) {display:none}
    #guide .steps {gap:4px}
    #guide .steps button {font-size:.8em}
    .planbox .below {justify-content:center}
    .planbox .below .hint {text-align:center}
  }
  #plan {max-height:430px}
  #workspace .angleBar:has(#heightTools[hidden]) {display:none}
  #workspace .side .muted:empty {display:none}
  @container room (min-width:680px) {
    #workspace .edges {justify-content:space-between}
  }
  @container room (min-width:680px) {
    .body {display:grid;grid-template-columns:minmax(0,1fr) clamp(325px,36%,395px);gap:0;align-items:stretch}
    .side {border-left:1px solid var(--divider-color);font-size:.96em}
    .planbox {align-self:start}
    .toolbar label {font-size:.88em}
  }
  @container room (max-width:679px) {
    .body {display:block}
    .side,.planbox {padding:10px 12px}
    header {padding:12px}
    .side {border-top:1px solid var(--divider-color)}
    .actions button {width:100%}
    #plan {max-height:52vh}
    .steps button {padding:4px 6px}
  }
  @container room (min-width:930px) {
    header {display:grid;grid-template-columns:minmax(210px,auto) 1fr auto;align-items:center;gap:0 14px;padding:10px 20px}
    .box-row {display:contents}
    .actions {grid-column:3;grid-row:1}
    .identity {max-width:286px}
    .identity .title {font-size:1.24em}
    #library {grid-column:1/-1}
    #workspace .choices {flex-wrap:nowrap}
    #workspace #layouts {max-width:380px;position:relative;padding-right:25px}
    #layouts::after {position:absolute;right:9px;top:50%;transform:translateY(-55%)}
    #workspace #layouts .badge:nth-child(n+4) {display:none}
    .tabs {margin-bottom:10px}
    .planbox {padding:20px 24px}
    .side {padding-inline:20px}
    .planbox:has(#camera:not([hidden])) :is(#heightTools,#camera) {display:inline-flex;margin:0 4px 4px}
  }
  .stripNav,.cornerPicker,.pts span,#zoneTools {display:none}
  @container room (max-width:679px) {
    #workspace .side :is(.zoneActions,.edges,#panel) button,
    #workspace .side :is(#mode,#corner,.pts input,#try) {min-height:44px}
    #workspace .side .zoneActions:has(#zoneTools) {display:grid;grid-template-columns:1.25fr 1fr 1fr;gap:7px}
    #zoneTools {display:block}
    #zoneTools:after {content:" ⌄"}
    #zoneTools[aria-expanded=true]:after {content:" ⌃"}
    #perimeter {order:1;grid-column:1/-1}
    #route:has(#zoneTools[aria-expanded=false]) :is(.edges,#perimeter) {display:none}
    #workspace .side .edges {display:grid;grid-template-columns:1fr 1fr;gap:7px}
    #workspace .side .zoneActions button {padding-inline:3px}
    #workspace .stripNav {display:grid;grid-template-columns:1fr 1fr;background:#111922;padding:4px;gap:4px;border-radius:13px;margin-bottom:14px}
    #workspace .stripNav button {background:none;border-color:transparent;color:var(--secondary-text-color)}
    #workspace .stripNav [aria-pressed=true] {color:var(--primary-color);background:#243841;border-color:#408780}
    #panel:has(#stripTools[aria-pressed=false]) :is(.stripShapes,.chk,[data-act=ceil],[data-act=rev],[data-act=remove]),
    #panel:has(#stripTools[aria-pressed=true]) :is(.cornerPicker,.pts,[data-act=add]) {display:none}
    .cornerPicker {display:grid;grid-template-columns:44px minmax(0,1fr) 44px;gap:7px;margin-bottom:10px}
    .cornerPicker button {font-size:1.4em}
    .cornerPicker select {color:inherit;font:inherit;text-align:center;border-radius:9px;border:1px solid var(--divider-color);min-width:0}
    table.pts,table.pts tbody {display:block}
    table.pts tr {display:none}
    table.pts tr.cur,table.pts:not(:has(.cur)) tr[data-pt]:not(:has(~ tr[data-pt])) {display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}
    table.pts td {padding:0;min-width:0}
    table.pts td:first-child,table.pts button:disabled {display:none}
    table.pts span {display:inline;color:var(--secondary-text-color)}
    table.pts input {display:block;width:100%;box-sizing:border-box;appearance:textfield;background:#111922;font-size:16px;text-align:center;margin-top:4px}
    table.pts input::-webkit-inner-spin-button {appearance:none}
    table.pts td:last-child {grid-column:1/-1}
    table.pts .closing {display:flex;gap:10px;align-items:center;justify-content:center}
    table.pts .closing input {width:84px}
    #panel:has(.stripNav) .btns button {flex:1}
    #panel:has(.stripNav) .btns:has([data-act=remove]) {margin:0}
    #panel:has(.stripNav) [data-act=remove] {margin-top:8px}
    #panel:has(.stripNav) .chk {text-align:left;min-height:44px}
    #panel:has(.stripNav) + #attachments {border-top:1px solid var(--divider-color);margin-top:14px;text-align:left}
    #panel:has(.stripNav) + #attachments .attach {justify-content:start;margin-top:5px}
  }
  @container room (max-width:559px) {
    .box-row {flex-wrap:nowrap;margin-bottom:10px}
    .identity .title {flex:1}
    .identity #boxPicker {width:100%;text-overflow:ellipsis}
    #workspace header {padding:10px 12px}
    #workspace .choices {display:grid;grid-template-columns:1fr minmax(0,1fr) auto;gap:8px;padding:0}
    #workspace #layouts {grid-column:1/-1}
    #workspace #roomTools {grid-column:2/4}
    #workspace #layouts .badge:nth-child(n+3),#deleteLayout {display:none}
    #workspace #copyLayout {color:var(--primary-color);border-color:#408780}
    #layoutList>div:has(.mobileDelete) {display:grid;grid-template-columns:1fr 1fr}
    #layoutList>div:has(.mobileDelete) button:first-child {grid-column:1/-1}
    .mobileDelete {display:block}
    .mobileMenu {display:flex;align-items:center;justify-content:center;gap:7px}
    .mobileMenu:after {content:"";width:6px;height:6px;border:solid currentColor;border-width:0 1.5px 1.5px 0;transform:translateY(-2px) rotate(45deg)}
    .mobileMenu[aria-expanded=true]:after {transform:translateY(2px) rotate(225deg)}
    #workspace:has(#roomTools[aria-expanded=false]) :is(.toolbar,#dimensions),
    #viewOptions[aria-expanded=false] ~ #heightTools {display:none}
    #workspace :is(header button,#layouts,#naming button,.toolbar button,.camera button,#devices button,.chk,#viewOptions) {min-height:44px}
    #workspace header button,#workspace #layouts,#viewOptions {padding:6px 8px;font-size:14px}
    #workspace #naming {display:grid;grid-template-columns:1fr auto}
    #naming input,#copyHint {grid-column:1/-1}
    #naming input {width:100%;min-height:44px;max-width:none;box-sizing:border-box;font-size:16px}
    #workspace .planbox {padding-top:0}
    .planbox .toolbar {margin:8px auto}
    .tabs {gap:8px;margin:10px auto 4px}
    .tabs button {padding-inline:4px;gap:5px;font-size:14px}
    .angleBar {justify-content:space-between;gap:4px}
    .angleBar .tools {gap:4px;margin:4px auto}
    .angleBar #camera {margin-inline:0}
    #workspace .camera button {min-width:44px}
    #heightTools {order:1;flex:1 0 100%}
    #workspace .below {margin:0 0 8px}
    #workspace .below .hint {text-align:left;flex-basis:138px}
    #workspace .summary-note {min-width:0}
    #advancedSync input {min-height:44px}
  }
  @container room (max-width:340px) {
    table.pts tr.cur,table.pts:not(:has(.cur)) tr[data-pt]:not(:has(~ tr[data-pt])) {grid-template-columns:repeat(2,minmax(0,1fr))}
    .identity .tv-icon,.mobileMenu svg {display:none}
    #workspace .choices button {padding-inline:4px}
    #workspace .below {justify-content:center}
    #workspace .below .hint {text-align:center;flex-basis:100%}
  }
`;

function escapeText(value) {
  const el = document.createElement("span");
  el.textContent = value;
  return el.innerHTML.replaceAll('"', "&quot;");
}

class SyncBoxRoomEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    if (this._select) this._select.value = config.entry_id || "";
  }
  set hass(hass) {
    if (this._select) return;
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = '<style>select{display:block;width:100%;margin:8px 0;padding:12px;border:1px solid var(--divider-color);border-radius:8px;background:var(--card-background-color);color:inherit;font:inherit}</style><label>Sync box<select disabled></select></label>';
    const select = this._select = root.querySelector("select");
    select.add(new Option("Loading boxes…", ""));
    select.onchange = () => {
      this._config = { ...this._config, entry_id: select.value };
      this.dispatchEvent(new CustomEvent("config-changed", {
        bubbles: true, composed: true, detail: { config: this._config }
      }));
    };
    hass.callWS({ type: "syncbox_wled/boxes" }).then(boxes => {
      select.replaceChildren(new Option(boxes.length ? "Choose a sync box" : "No boxes loaded", ""));
      select.options[0].disabled = true;
      for (const box of boxes) {
        const label = box.ip && !box.name.includes(box.ip) ? box.name + " (" + box.ip + ")" : box.name;
        select.add(new Option(label, box.id));
      }
      select.value = this._config?.entry_id || "";
      select.disabled = !boxes.length;
    }).catch(() => { select.options[0].text = "Could not load sync boxes"; });
  }
}

if (!customElements.get("syncbox-room-editor")) customElements.define("syncbox-room-editor", SyncBoxRoomEditor);
if (!customElements.get("syncbox-room-card")) customElements.define("syncbox-room-card", SyncBoxRoomCard);
window.customCards = window.customCards || [];
if (!window.customCards.some(c => c.type === "syncbox-room-card"))
  window.customCards.push({ type: "syncbox-room-card", name: "Sync Box room layout",
    description: "Place lights in the room; each follows the part of the screen in its direction.", preview: true, documentationURL: "https://github.com/jkomaha/syncbox-wled/blob/main/docs/room-card.md" });
