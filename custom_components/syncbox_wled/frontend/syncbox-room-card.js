/* Sync Box room card: place lights in the room; each follows the part of the screen in its direction.
 *
 *   type: custom:syncbox-room-card
 *   entry_id: <optional, defaults to the first Sync Box>
 *
 * Top-down plan, TV on the front (top) wall. Drag lamps and strip corners; set heights in the side
 * panel. Colours are live while the box streams, or use the test pattern to check the mapping.
 * The maths mirrors roommap.py.
 */
const CEILING = 0.85;
const SNAP = 0.05;
const WALL_SNAP = 0.15;
const OUT = 2.5;  // metres of "outside the room" shown around the plan when enabled
const PALETTE = ["#4f8cff", "#ff9f43", "#2ecc71", "#e056fd", "#ff6b6b", "#1dd1a1", "#feca57", "#54a0ff"];

const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const round = (v, s = SNAP) => Math.round(v / s) * s;
const uid = () => Math.random().toString(36).slice(2, 10);

const WALLS = ["front", "right", "back", "left"];
const rad = d => d * Math.PI / 180;

// TV = {x, y, angle, width}; angle = direction the screen faces (0 = from the plan's top wall into the room,
// 90 = facing right, ...). Older {wall,pos} / {x} layouts still load. Mirrors roommap.tv_of.
function tvOf(room) {
  const w = room.width, d = room.depth, t = room.tv || {};
  const width = t.width ?? Math.min(w * 0.4, 1.6);
  if (t.angle != null && t.y != null) return { x: t.x, y: t.y, angle: ((t.angle % 360) + 360) % 360, width };
  const wall = WALLS.includes(t.wall) ? t.wall : "front", L = (wall === "front" || wall === "back") ? w : d;
  const pos = t.pos ?? t.x ?? L / 2;
  const [x, y, angle] = { front: [pos, 0, 0], back: [w - pos, d, 180], left: [0, d - pos, 90], right: [w, pos, 270] }[wall];
  return { x, y, angle, width };
}

// [along, away]: sideways from the TV centre (viewer's right +) and distance in front of it. Mirrors roommap.to_local.
function toLocal(p, room) {
  const t = tvOf(room), a = rad(t.angle), dx = p.x - t.x, dy = p.y - t.y;
  return [dx * Math.cos(a) - dy * Math.sin(a), dx * Math.sin(a) + dy * Math.cos(a)];
}

function extent(room) {
  const loc = [[0, 0], [room.width, 0], [0, room.depth], [room.width, room.depth]].map(([x, y]) => toLocal({ x, y }, room));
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

function testPattern(cols, rows, t) {
  // hue runs left->right (and slowly rotates), brightness falls off top->bottom
  const z = [];
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) {
    const h = ((c / cols) * 300 + t * 40) % 360, l = 0.55 - (r / Math.max(1, rows - 1)) * 0.3;
    const k = n => (n + h / 30) % 12, a = 1 * Math.min(l, 1 - l);
    const f = n => l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)));
    z.push([f(0) * 255, f(8) * 255, f(4) * 255]);
  }
  return z;
}

const rgb = c => c ? `rgb(${c.map(v => clamp(Math.round(v), 0, 255)).join(",")})` : null;

class SyncBoxRoomCard extends HTMLElement {
  setConfig(config) { this._config = config || {}; }
  getCardSize() { return 12; }
  getGridOptions() { return { columns: "full", rows: "auto" }; }  // height follows the content
  static getStubConfig() { return {}; }

  set hass(hass) {
    this._hass = hass;
    if (!this._started) { this._started = true; this._init(); }
  }

  connectedCallback() { if (this._started && !this._unsub) this._subscribe(); }
  disconnectedCallback() { this._unsubscribe(); cancelAnimationFrame(this._raf); this._raf = null; }

  async _init() {
    this.attachShadow({ mode: "open" });
    this.shadowRoot.innerHTML = `<style>${CSS}</style><ha-card><div class="wrap"><div class="msg">Loading room…</div></div></ha-card>`;
    try {
      const res = await this._hass.callWS({ type: "syncbox_wled/room/get", ...(this._config.entry_id ? { entry_id: this._config.entry_id } : {}) });
      this._entryId = res.entry_id;
      this._title = this._config.title || "Room layout";
      this._room = res.room;
      for (const o of this._room.objects) {
        const p = o.points, n = p ? p.length : 0;
        if (o.kind === "path" && !o.closed && n >= 4 && p[0].x === p[n - 1].x && p[0].y === p[n - 1].y && p[0].z === p[n - 1].z) {
          o.closed = true; o.close_led = p[n - 1].led; p.pop();
        }
      }
      if (!this._room.units) this._room.units = ((this._hass.config || {}).unit_system || {}).length === "mi" ? "imperial" : "metric";
      this._outputs = res.outputs;
      this._cands = res.candidates || { wled: [], lights: [] };
      this._colour = Object.fromEntries(res.outputs.map((o, i) => [o.id, PALETTE[i % PALETTE.length]]));
      this._sel = null;
      this._dirty = false;
      this._outside = this._anyOutside();
      this._test = false;
      this._live = null;
      this._build();
      this._subscribe();
    } catch (e) {
      this.shadowRoot.querySelector(".wrap").innerHTML = `<div class="msg err">Couldn't load the Sync Box room: ${e.message || e}</div>`;
    }
  }

  async _subscribe() {
    if (!this._entryId || this._unsub) return;
    try {
      this._unsub = await this._hass.connection.subscribeMessage(m => { this._live = m; this._paintColours(); },
        { type: "syncbox_wled/room/live", entry_id: this._entryId });
    } catch (e) { /* card still works without live colours */ }
  }
  _unsubscribe() { if (this._unsub) { this._unsub(); this._unsub = null; } }

  /* ------------------------------------------------------------------ units (storage is always metres) */
  get _imp() { return this._room.units === "imperial"; }
  get _u() { return this._imp ? "ft" : "m"; }
  _d(m) { return +(m * (this._imp ? 3.28084 : 1)).toFixed(2); }      // metres -> display
  _m(v) { return (+v) / (this._imp ? 3.28084 : 1); }                  // display -> metres
  get _step() { return this._imp ? 0.1 : 0.05; }
  get _b() { return this._outside ? OUT : 0; }   // how far outside the room things may go
  _anyOutside() {
    const r = this._room, out = p => p.x < -1e-6 || p.y < -1e-6 || p.x > r.width + 1e-6 || p.y > r.depth + 1e-6;
    return r.objects.some(o => o.kind === "path" ? o.points.some(out) : out(o));
  }

  /* ------------------------------------------------------------------ data helpers */
  _out(id) { return this._outputs.find(o => o.id === id); }
  _objName(o) {
    const out = this._out(o.output);
    if (!out) return "(removed output)";
    if (out.type === "hue") {
      const ch = (out.channels || []).find(c => c.channel === o.channel);
      return ch ? ch.name : `${out.title} ch ${o.channel}`;
    }
    if (out.type === "wled") {
      const runs = this._room.objects.filter(x => x.output === o.output);
      return runs.length > 1 ? `${out.title} (run ${runs.indexOf(o) + 1})` : out.title;
    }
    return out.title;
  }
  _unplaced() {
    const list = [];
    for (const out of this._outputs) {
      const objs = this._room.objects.filter(o => o.output === out.id);
      if (out.type === "hue") {
        for (const s of out.suggest || []) if (!objs.some(o => o.channel === s.channel))
          list.push({ out, s, name: ((out.channels || []).find(c => c.channel === s.channel) || {}).name || `Channel ${s.channel}` });
      } else if (out.type === "wled") {
        list.push({ out, s: out.suggest[0], name: out.title, more: objs.length > 0 });
      } else if (!objs.length) list.push({ out, s: out.suggest[0], name: out.title });
    }
    return list;
  }
  _zones() {
    const L = this._live;
    if (this._test) return { cols: 6, rows: 4, zones: testPattern(6, 4, performance.now() / 1000) };
    if (L && L.zones) return { cols: L.cols, rows: L.rows, zones: L.zones };
    return null;
  }

  /* ------------------------------------------------------------------ layout */
  _build() {
    const r = this._room;
    this.shadowRoot.querySelector(".wrap").innerHTML = `
      <div class="head">
        <div class="title">${this._title}</div>
        <label>Width <input id="w" type="number" step="0.1" value="${this._d(r.width)}"> ${this._u}</label>
        <label>Depth <input id="d" type="number" step="0.1" value="${this._d(r.depth)}"> ${this._u}</label>
        <label>Height <input id="h" type="number" step="0.1" value="${this._d(r.height)}"> ${this._u}</label>
        <span class="units"><button id="um" class="${this._imp ? "" : "on"}">m</button><button id="uf" class="${this._imp ? "on" : ""}">ft</button></span>
        <label class="chk"><input id="test" type="checkbox"> Test pattern</label>
        <label class="chk"><input id="outside" type="checkbox" ${this._outside ? "checked" : ""}> Area outside the room</label>
        <span class="status" id="status"></span>
        <button id="save" disabled>Save</button>
      </div>
      <div class="body">
        <div class="planbox"><svg id="plan"></svg>
          <div class="hint">Top-down view. Drag the TV, lamps, strips (by their line) and strip corners to where they are (select the TV to turn it); heights are in the panel.</div></div>
        <div class="side">
          <div class="screen"><div class="lbl">Screen</div><div id="screen"></div></div>
          <div id="panel"></div>
          <div id="palette"></div>
        </div>
      </div>`;
    const $ = id => this.shadowRoot.getElementById(id);
    for (const [id, key] of [["w", "width"], ["d", "depth"], ["h", "height"]])
      $(id).addEventListener("change", e => {
        const v = this._m(parseFloat(e.target.value));
        if (v >= (key === "height" ? 1 : 0.5)) {
          this._room[key] = +v.toFixed(3); this._changed(true);
        }
      });
    $("test").addEventListener("change", e => { this._test = e.target.checked; this._loop(); });
    $("outside").addEventListener("change", e => {
      if (!e.target.checked && this._anyOutside()) { e.target.checked = true; return; }  // can't hide placed things
      this._outside = e.target.checked; this._drawPlan();
    });
    $("save").addEventListener("click", () => this._save());
    const setUnits = u => { if ((this._room.units || "metric") !== u) { this._room.units = u; this._dirty = true; this._build(); this._changed(true); } };
    $("um").addEventListener("click", () => setUnits("metric"));
    $("uf").addEventListener("click", () => setUnits("imperial"));
    this._drawAll();
  }

  _changed(redraw = true) {
    this._dirty = true;
    const b = this.shadowRoot.getElementById("save");
    b.disabled = false;
    this.shadowRoot.getElementById("status").textContent = "Unsaved changes";
    if (redraw) this._drawAll(); else this._drawPlan();
  }

  async _save() {
    const st = this.shadowRoot.getElementById("status");
    try {
      await this._hass.callWS({ type: "syncbox_wled/room/save", entry_id: this._entryId, room: this._room });
      this._dirty = false;
      this.shadowRoot.getElementById("save").disabled = true;
      st.textContent = "Saved — lights now follow this layout";
    } catch (e) { st.textContent = `Save failed: ${e.message || e}`; }
  }

  _drawAll() { this._drawPlan(); this._drawPanel(); this._drawPalette(); this._drawScreen(); }

  /* ------------------------------------------------------------------ plan (SVG) */
  _drawPlan() {
    const svg = this.shadowRoot.getElementById("plan"), r = this._room, pad = 0.6 + this._b;
    svg.setAttribute("viewBox", `${-pad} ${-pad} ${r.width + 2 * pad} ${r.depth + 2 * pad}`);
    const tv = tvOf(r), tvSel = this._sel && this._sel.tv;
    let g = this._outside ? `<rect class="outside" x="${-OUT}" y="${-OUT}" width="${r.width + 2 * OUT}" height="${r.depth + 2 * OUT}" rx="0.1"/>
      <text class="walltxt" x="${-OUT + 0.15}" y="${-OUT + 0.3}" text-anchor="start">outside the room</text>` : "";
    g += `<rect class="room" x="0" y="0" width="${r.width}" height="${r.depth}"/>`;
    const gs = this._imp ? 0.6096 : 1;  // grid: 2 ft or 1 m
    for (let x = gs; x < r.width - 1e-6; x += gs) g += `<line class="grid" x1="${x}" y1="0" x2="${x}" y2="${r.depth}"/>`;
    for (let y = gs; y < r.depth - 1e-6; y += gs) g += `<line class="grid" x1="0" y1="${y}" x2="${r.width}" y2="${y}"/>`;
    {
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
      const col = this._colour[o.output] || "#888", sel = this._sel && this._sel.obj === oi;
      if (o.kind === "path") {
        const pts = o.points.map(p => `${p.x},${p.y}`).join(" ");
        g += `<${o.closed ? "polygon" : "polyline"} class="path ${sel ? "sel" : ""}" points="${pts}" stroke="${col}" data-obj="${oi}"/>`;
        const leds = pathLeds(pathPoints(o), r), every = Math.max(1, Math.ceil(leds.length / 160));
        leds.forEach(([led, p], i) => {
          if (i % every === 0) g += `<circle class="led" data-o="${oi}" data-led="${led}" cx="${p.x}" cy="${p.y}" r="0.045"/>`;
        });
        o.points.forEach((p, pi) => {
          const vs = sel && this._sel.pt === pi;
          const ceil = p.z >= CEILING * r.height;
          g += `<g class="handle ${vs ? "vsel" : ""}" data-obj="${oi}" data-pt="${pi}">
                  <rect x="${p.x - 0.1}" y="${p.y - 0.1}" width="0.2" height="0.2" rx="0.03" stroke="${col}" ${ceil ? 'stroke-dasharray="0.04 0.03"' : ""}/>
                  <text x="${p.x + 0.14}" y="${p.y - 0.12}">${p.led}${o.closed && pi === 0 ? " / " + o.close_led : ""}</text></g>`;
        });
      } else {
        const ceil = o.z >= CEILING * r.height;
        g += `<g class="handle point ${sel ? "vsel" : ""}" data-obj="${oi}">
                <circle class="lamp" data-o="${oi}" cx="${o.x}" cy="${o.y}" r="0.17" stroke="${col}" ${ceil ? 'stroke-dasharray="0.05 0.04"' : ""}/>
                <text x="${o.x}" y="${o.y + 0.36}" text-anchor="middle">${this._objName(o)}</text>
                <text class="z" x="${o.x}" y="${o.y + 0.52}" text-anchor="middle">${this._d(o.z).toFixed(1)} ${this._u}</text></g>`;
      }
    });
    svg.innerHTML = g;
    svg.querySelectorAll(".handle").forEach(h => h.addEventListener("pointerdown", e => this._startDrag(e, h)));
    svg.querySelector(".tvh").addEventListener("pointerdown", e => this._dragTv(e, e.target.classList.contains("rot")));
    svg.querySelectorAll(".path").forEach(p => p.addEventListener("pointerdown", e => this._dragPath(e, +p.dataset.obj)));
    svg.onpointerdown = () => { if (this._sel) { this._sel = null; this._drawAll(); } };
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
    this._drawPanel(); this._drawScreen();
    const target = pi === null ? this._room.objects[oi] : this._room.objects[oi].points[pi];
    const r = this._room;
    const move = ev => {
      const p = this._svgPoint(ev);
      const B = this._b;
      let x = clamp(p.x, -B, r.width + B), y = clamp(p.y, -B, r.depth + B);
      // snap onto a wall when close to it (from either side)
      if (Math.abs(x) < WALL_SNAP) x = 0; if (Math.abs(r.width - x) < WALL_SNAP) x = r.width;
      if (Math.abs(y) < WALL_SNAP) y = 0; if (Math.abs(r.depth - y) < WALL_SNAP) y = r.depth;
      target.x = +round(x).toFixed(2); target.y = +round(y).toFixed(2);
      this._dirty = true;
      this._drawPlan(); this._drawScreen();
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      if (this._dirty) this._changed(true); else this._drawAll();
    };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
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
        r.tv = { ...t, angle: ang };
      } else {
        let x = clamp(t0.x + q.x - start.x, 0, r.width), y = clamp(t0.y + q.y - start.y, 0, r.depth);
        if (x < WALL_SNAP) x = 0; if (r.width - x < WALL_SNAP) x = r.width;
        if (y < WALL_SNAP) y = 0; if (r.depth - y < WALL_SNAP) y = r.depth;
        r.tv = { ...t, x: +round(x).toFixed(3), y: +round(y).toFixed(3) };
      }
      this._dirty = true; this._drawPlan(); this._drawScreen();
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      if (this._dirty) this._changed(true);
    };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  }

  _dragPath(e, oi) {
    // drag the whole strip: every corner moves together, kept inside the room
    e.stopPropagation(); e.preventDefault();
    this._sel = { obj: oi, pt: null }; this._drawAll();
    const r = this._room, o = r.objects[oi], start = this._svgPoint(e);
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
      o.points.forEach((p, i) => { p.x = +(orig[i].x + dx).toFixed(3); p.y = +(orig[i].y + dy).toFixed(3); });
      this._dirty = true; this._drawPlan(); this._drawScreen();
    };
    const up = () => {
      window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up);
      if (this._dirty) this._changed(true); else this._drawAll();
    };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  }

  _flatOnWall() {
    // put the TV flat against the nearest wall, facing into the room
    const r = this._room, t = tvOf(r);
    const dist = { front: t.y, back: r.depth - t.y, left: t.x, right: r.width - t.x };
    const wall = WALLS.reduce((a, b) => dist[b] < dist[a] ? b : a);
    r.tv = { ...t, ...{ front: { y: 0, angle: 0 }, back: { y: r.depth, angle: 180 }, left: { x: 0, angle: 90 }, right: { x: r.width, angle: 270 } }[wall] };
    this._changed(true);
  }

  /* ------------------------------------------------------------------ live colours */
  _paintColours() {
    const svg = this.shadowRoot && this.shadowRoot.getElementById("plan");
    if (!svg) return;
    const Z = this._zones(), r = this._room, cache = new Map();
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
        if (p) c = sample(Z.zones, Z.cols, Z.rows, ...toUV(p, r));
      }
      el.style.fill = rgb(c) || (el.classList.contains("lamp") ? "var(--card-background-color, #fff)" : "#999");
    });
    this._drawScreen();
  }

  _loop() {
    cancelAnimationFrame(this._raf);
    if (!this._test) { this._paintColours(); return; }
    let last = 0;
    const slow = ts => { if (ts - last > 100) { last = ts; this._paintColours(); } if (this._test) this._raf = requestAnimationFrame(slow); };
    this._raf = requestAnimationFrame(slow);
  }

  _drawScreen() {
    const el = this.shadowRoot.getElementById("screen");
    if (!el) return;
    const Z = this._zones(), cols = Z ? Z.cols : 6, rows = Z ? Z.rows : 4;
    let cells = "";
    for (let i = 0; i < cols * rows; i++) cells += `<div style="background:${Z ? rgb(Z.zones[i]) : "#333"}"></div>`;
    let marks = "";
    const sel = this._sel && this._room.objects[this._sel.obj];
    if (sel) {
      const pts = sel.kind === "path" ? (this._sel.pt !== null ? [sel.points[this._sel.pt]] : sel.points) : [sel];
      for (const p of pts) {
        const [u, v] = toUV(p, this._room);
        marks += `<span class="mark" style="left:${u * 100}%;top:${v * 100}%"></span>`;
      }
    }
    el.innerHTML = `<div class="grid6" style="grid-template-columns:repeat(${cols},1fr)">${cells}</div>${marks}`;
    const st = this.shadowRoot.getElementById("status");
    if (st && !this._dirty && !st.textContent.startsWith("Saved"))
      st.textContent = this._test ? "Test pattern (preview only)" : (this._live && this._live.streaming ? "Live" : "Sync box idle");
  }

  /* ------------------------------------------------------------------ side panel */
  _drawPanel() {
    const el = this.shadowRoot.getElementById("panel"), r = this._room;
    if (!this._sel) { el.innerHTML = `<div class="muted">Select a lamp, strip or the TV to edit it.</div>`; return; }
    if (this._sel.tv) {
      const tv = tvOf(r);
      el.innerHTML = `<div class="ptitle">TV</div>
        <div class="row">x <input data-k="x" type="number" step="${this._step}" value="${this._d(tv.x)}">
          y <input data-k="y" type="number" step="${this._step}" value="${this._d(tv.y)}"> ${this._u}</div>
        <div class="row">Facing <input data-k="angle" type="number" step="5" value="${Math.round(tv.angle)}">°
          <button data-rot="-15">↺</button><button data-rot="15">↻</button></div>
        <div class="row">Width <input data-k="width" type="number" step="${this._step}" value="${this._d(tv.width)}"> ${this._u}</div>
        <div class="btns"><button data-act="flat">Flat on nearest wall</button><button data-act="corner">Into nearest corner</button></div>
        <div class="muted">Drag the TV to move it; drag the round handle to turn it (15° steps). The shaded wedge is the way it faces.
          Lights map as seen by someone facing the screen.</div>`;
      el.querySelectorAll("input").forEach(i => i.addEventListener("change", e => {
        const k = e.target.dataset.k, v = +e.target.value;
        if (k === "angle") r.tv = { ...tv, angle: ((v % 360) + 360) % 360 };
        else if (k === "x") r.tv = { ...tv, x: clamp(this._m(v), 0, r.width) };
        else if (k === "y") r.tv = { ...tv, y: clamp(this._m(v), 0, r.depth) };
        else r.tv = { ...tv, width: Math.max(0.1, this._m(v)) };
        this._changed(true);
      }));
      el.querySelectorAll("[data-rot]").forEach(b => b.addEventListener("click", () => {
        r.tv = { ...tv, angle: ((tv.angle + +b.dataset.rot) % 360 + 360) % 360 }; this._changed(true);
      }));
      el.querySelector("[data-act=flat]").addEventListener("click", () => this._flatOnWall());
      el.querySelector("[data-act=corner]").addEventListener("click", () => {
        // nearest corner, set back so the screen fits across it, facing the room's centre diagonally
        const cx = tv.x < r.width / 2 ? 0 : r.width, cy = tv.y < r.depth / 2 ? 0 : r.depth;
        const ang = Math.atan2(r.width / 2 - cx, r.depth / 2 - cy) * 180 / Math.PI;
        const back = tv.width / 2;  // centre sits this far out from the corner along the diagonal
        r.tv = { ...tv, angle: ((Math.round(ang) % 360) + 360) % 360,
                 x: +(cx + Math.sin(rad(ang)) * back).toFixed(3), y: +(cy + Math.cos(rad(ang)) * back).toFixed(3) };
        this._changed(true);
      });
      return;
    }
    const o = r.objects[this._sel.obj];
    const zInput = (val, attr) => `
      <div class="zrow"><input type="range" min="0" max="${this._d(r.height)}" step="${this._step}" value="${this._d(val)}" ${attr}>
      <input type="number" min="0" max="${this._d(r.height)}" step="${this._step}" value="${this._d(val)}" ${attr}> ${this._u}</div>
      <div class="presets" ${attr}>${[["Floor", 0], ["Table", 0.8], ["Shelf", 1.5], ["Ceiling", r.height]]
        .map(([n, z]) => `<button data-z="${z}">${n}</button>`).join("")}</div>`;
    let html = `<div class="ptitle"><span class="dot" style="background:${this._colour[o.output]}"></span>${this._objName(o)}</div>`;
    if (o.kind === "point") {
      html += `<div class="row">x <input class="xy" data-k="x" type="number" step="${this._step}" value="${this._d(o.x)}">
               y <input class="xy" data-k="y" type="number" step="${this._step}" value="${this._d(o.y)}"> ${this._u}</div>
               <div class="lbl">Height</div>${zInput(o.z, 'data-z-target="obj"')}`;
    } else {
      html += `<table class="pts"><tr><th></th><th>LED</th><th>x</th><th>y</th><th>z (${this._u})</th><th></th></tr>${o.points.map((p, i) => `
        <tr class="${this._sel.pt === i ? "cur" : ""}" data-pt="${i}"><td>${i + 1}</td>
        <td><input data-k="led" type="number" step="1" min="0" value="${p.led}"></td>
        <td><input data-k="x" type="number" step="${this._step}" value="${this._d(p.x)}"></td>
        <td><input data-k="y" type="number" step="${this._step}" value="${this._d(p.y)}"></td>
        <td><input data-k="z" type="number" step="${this._step}" value="${this._d(p.z)}"></td>
        <td><button class="icon" data-act="del" title="Remove corner">✕</button></td></tr>`).join("")}
        ${o.closed ? `<tr class="closing"><td>↺</td><td><input data-close type="number" step="1" min="0" value="${o.close_led}"></td>
          <td colspan="4" class="muted">back to corner 1</td></tr>` : ""}</table>
        <label class="chk"><input type="checkbox" data-loop ${o.closed ? "checked" : ""}> Closed loop (last corner joins back to corner 1)</label>
        <div class="btns"><button data-act="add">+ Corner after ${this._sel.pt !== null ? this._sel.pt + 1 : "last"}</button>
        <button data-act="ceil">All at ceiling</button><button data-act="rev">Reverse LEDs</button></div>`;
    }
    html += `<div class="btns"><button class="danger" data-act="remove">Remove from room</button></div>`;
    el.innerHTML = html;

    const setZ = z => {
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
      o[e.target.dataset.k] = clamp(this._m(e.target.value), -B, (e.target.dataset.k === "x" ? r.width : r.depth) + B); this._changed(true);
    }));
    el.querySelectorAll("table.pts tr[data-pt]").forEach(tr => {
      const pi = +tr.dataset.pt;
      tr.addEventListener("focusin", () => { if (this._sel.pt !== pi) { this._sel.pt = pi; this._drawPlan(); this._drawScreen(); } });
      tr.querySelectorAll("input").forEach(i => i.addEventListener("change", e => {
        const k = e.target.dataset.k, lim = { x: r.width, y: r.depth, z: r.height, led: 99999 }[k];
        const B = k === "z" ? 0 : this._b;
        o.points[pi][k] = k === "led" ? Math.max(0, parseInt(e.target.value) || 0) : clamp(this._m(e.target.value), -B, lim + B);
        this._changed(true);
      }));
    });
    el.querySelectorAll("[data-act]").forEach(b => b.addEventListener("click", () => this._act(b.dataset.act, o, b)));
    const ci = el.querySelector("[data-close]");
    if (ci) ci.addEventListener("change", e => { o.close_led = Math.max(0, parseInt(e.target.value) || 0); this._changed(true); });
    const lp = el.querySelector("[data-loop]");
    if (lp) lp.addEventListener("change", e => {
      o.closed = e.target.checked;
      if (o.closed && o.close_led == null) o.close_led = Math.max(...o.points.map(p => p.led)) + 10;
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
      o.points.splice(pi, 1); this._sel.pt = null;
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
    const el = this.shadowRoot.getElementById("palette"), list = this._unplaced(), C = this._cands || { wled: [], lights: [] };
    const addNew = `<div class="lbl" style="margin-top:12px">Add a light to the sync</div>
      <div class="addrow"><select id="newlight"><option value="">Choose a WLED or colour bulb…</option>
        ${C.wled.length ? `<optgroup label="WLED controllers">${C.wled.map(w => `<option value="wled|${w.host}">${w.title} (${w.host})</option>`).join("")}</optgroup>` : ""}
        ${C.lights.length ? `<optgroup label="Colour lights">${C.lights.map(l => `<option value="light|${l.entity_id}">${l.name}</option>`).join("")}</optgroup>` : ""}
      </select><button id="addlight">Add</button></div>
      <div class="muted" id="addmsg">${this._addNote || "It's added as an output of the sync box, then placed on the plan. It can sit outside the room too."}</div>`;
    if (!this._outputs.length) {
      el.innerHTML = `<div class="muted">No outputs yet.</div>` + addNew;
      this._wireAdd(el);
      return;
    }
    el.innerHTML = `<div class="lbl">Add to room</div>` + (list.length ? list.map((it, i) =>
      `<button class="place" data-i="${i}"><span class="dot" style="background:${this._colour[it.out.id]}"></span>
       ${it.more ? "Another strip run: " : ""}${it.name}<span class="t">${it.out.type}</span></button>`).join("")
      : `<div class="muted">Everything is placed.</div>`) + addNew;
    this._wireAdd(el);
    el.querySelectorAll(".place").forEach(b => b.addEventListener("click", () => {
      const it = list[+b.dataset.i], s = JSON.parse(JSON.stringify(it.s));
      const obj = { id: uid(), output: it.out.id, kind: s.kind };
      if (s.kind === "path") { obj.closed = !!s.closed; obj.close_led = s.close_led ?? null; }
      if (s.kind === "path") obj.points = s.points.map(p => ({ x: +(+p.x).toFixed(2), y: +(+p.y).toFixed(2), z: +(+p.z).toFixed(2), led: p.led }));
      else Object.assign(obj, { channel: s.channel ?? null, x: +(+s.x).toFixed(2), y: +(+s.y).toFixed(2), z: +(+s.z).toFixed(2) });
      this._room.objects.push(obj);
      this._sel = { obj: this._room.objects.length - 1, pt: null };
      this._changed(true);
    }));
  }

  _wireAdd(el) {
    const btn = el.querySelector("#addlight"), sel = el.querySelector("#newlight"), msg = el.querySelector("#addmsg");
    btn.addEventListener("click", async () => {
      if (!sel.value) return;
      const [kind, id] = sel.value.split("|");
      btn.disabled = true; msg.textContent = "Adding…";
      try {
        const res = await this._hass.callWS({ type: "syncbox_wled/room/add_output", entry_id: this._entryId, kind,
          ...(kind === "wled" ? { host: id } : { entity_id: [id] }) });
        // the sync box reloads with the new output; wait for it, keeping any unsaved edits on the plan
        let fresh = null;
        for (let i = 0; i < 20 && !fresh; i++) {
          await new Promise(r => setTimeout(r, 500));
          try {
            const g = await this._hass.callWS({ type: "syncbox_wled/room/get", entry_id: this._entryId });
            if (g.outputs.some(o => o.id === res.output)) fresh = g;
          } catch (e) { /* reloading */ }
        }
        if (!fresh) throw new Error("the sync box didn't come back with the new light");
        this._outputs = fresh.outputs; this._cands = fresh.candidates;
        this._outputs.forEach((o, i) => { if (!this._colour[o.id]) this._colour[o.id] = PALETTE[i % PALETTE.length]; });
        this._unsubscribe(); this._subscribe();
        // place it straight away, just outside the TV wall's far corner if it came from elsewhere
        const out = this._out(res.output), s = JSON.parse(JSON.stringify(out.suggest[0]));
        const obj = { id: uid(), output: out.id, kind: s.kind };
        if (s.kind === "path") Object.assign(obj, { closed: false, close_led: null,
          points: s.points.map(p => ({ x: +(+p.x).toFixed(2), y: +(+p.y).toFixed(2), z: +(+p.z).toFixed(2), led: p.led })) });
        else Object.assign(obj, { channel: null, x: +(+s.x).toFixed(2), y: +(+s.y).toFixed(2), z: +(+s.z).toFixed(2) });
        this._room.objects.push(obj);
        this._sel = { obj: this._room.objects.length - 1, pt: null };
        this._addNote = `Added ${res.title}. Drag it into place, then Save.`;
        this._changed(true);
      } catch (e) {
        msg.textContent = `Couldn't add it: ${e.message || e}`;
        btn.disabled = false;
      }
    });
  }
}

const CSS = `
  ha-card { overflow: hidden; }
  .wrap { padding: 12px 16px 16px; }
  .msg { padding: 24px; color: var(--secondary-text-color); } .err { color: var(--error-color); }
  .head { display: flex; flex-wrap: wrap; gap: 10px 16px; align-items: center; margin-bottom: 10px; }
  .title { font-size: 1.2em; font-weight: 500; margin-right: auto; }
  .head input[type=number] { width: 56px; }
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
  .planbox { flex: 1 1 420px; min-width: 280px; }
  svg { width: 100%; height: auto; max-height: 70vh; touch-action: none; user-select: none; display: block; }
  .hint, .muted { color: var(--secondary-text-color); font-size: .85em; margin-top: 4px; }
  .side { flex: 0 1 320px; min-width: 260px; display: flex; flex-direction: column; gap: 14px; }
  .lbl { font-size: .8em; text-transform: uppercase; letter-spacing: .05em; color: var(--secondary-text-color); margin: 2px 0 6px; }
  #screen { position: relative; }
  .grid6 { display: grid; gap: 2px; aspect-ratio: 16/9; background: #111; padding: 2px; border-radius: 6px; }
  .grid6 div { border-radius: 2px; }
  .mark { position: absolute; width: 12px; height: 12px; margin: -6px 0 0 -6px; border: 2px solid #fff; border-radius: 50%; box-shadow: 0 0 0 2px #000; pointer-events: none; }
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
  .outside { fill: none; stroke: var(--divider-color); stroke-width: .02; stroke-dasharray: .1 .08; }
  .addrow { display: flex; gap: 6px; } .addrow select { flex: 1; min-width: 0; font: inherit; color: var(--primary-text-color);
    background: var(--secondary-background-color); border: 1px solid var(--divider-color); border-radius: 8px; padding: 4px; }
  .place { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; margin-bottom: 4px; }
  .place .t { margin-left: auto; font-size: .75em; color: var(--secondary-text-color); text-transform: uppercase; }
`;

if (!customElements.get("syncbox-room-card")) customElements.define("syncbox-room-card", SyncBoxRoomCard);
window.customCards = window.customCards || [];
if (!window.customCards.some(c => c.type === "syncbox-room-card"))
  window.customCards.push({ type: "syncbox-room-card", name: "Sync Box room layout",
    description: "Place lights in the room; each follows the part of the screen in its direction.", preview: false });
