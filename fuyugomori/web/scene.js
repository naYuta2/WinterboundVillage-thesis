// 村の画面：カメラ、視野の闇、人や狼の動き、灯り、雪
import { drawVillager, drawWolf, drawCrow, drawBody, drawChanging, drawItem, drawBell, drawBellBody, drawLantern, drawSheep, drawWaterwheel, flame, renderMap } from './art.js';

const TAU = Math.PI * 2;
export const FONT = '"Zen Maru Gothic","Hiragino Maru Gothic ProN","BIZ UDPGothic","Yu Gothic UI","Noto Sans JP","IPAGothic",sans-serif';
const near = (a, b, c, d, r) => Math.abs(a - c) < r && Math.abs(b - d) < r;
// 灯り：[台の番号, 大きさ, 色, 炎の位置, 炎の大きさ]
const LIGHTS = [['hearth', 4.6, '255,150,60', [0, .22], .8], ['kiln', 2.4, '255,120,50', [0, .42], .34], ['beacon', 4.2, '255,170,70', [0, -.44], 1], ['anvil', 1.6, '255,130,60', null, 0], ['altar', 2, '255,190,100', null, 0]];
const SHEEP = [[22.2, 29.4], [24.3, 29.8], [25.1, 31.2]];
// 時刻（分）→ 画面にかける色
const TINTS = [[480, [214, 218, 248]], [560, [250, 244, 240]], [720, [255, 255, 255]], [840, [255, 240, 214]], [900, [255, 214, 172]], [935, [226, 170, 168]], [960, [150, 138, 190]]];

export class Scene {
  constructor(canvas) {
    this.cv = canvas; this.c = canvas.getContext('2d');
    this.fog = document.createElement('canvas'); this.f = this.fog.getContext('2d');
    this.mode = 'title';                   // title | play | watch
    this.reset();
    this.snow = Array.from({ length: 90 }, () => ({ x: Math.random() * 24, y: Math.random() * 16, z: .5 + Math.random(), p: Math.random() * TAU }));
    this.still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    this.t = 0; this.zoom = 1; this.view = { x: 31, y: 14, z: 20 };
    this.pads = { top: 0, right: 0, bottom: 0, left: 0 };
    this.q = 1; this.pace = { n: [], tried: null, wait: 0 };
    this.resize();
  }
  reset() {
    this.people = new Map(); this.beasts = new Map(); this.crows = new Map(); this.bodies = []; this.prints = [];
    this.me = null; this.sight = 5; this.minutes = 600; this.bubbles = []; this.follow = ''; this.targets = []; this.bells = null;
    this.input = { x: 0, y: 0 }; this.roles = {}; this.mates = []; this.floats = []; this.cuts = []; this.flash = 0; this.ring = 0;
  }
  setWorld(world) {
    this.world = world;
    const big = Math.min(innerWidth, innerHeight) > 600;
    this.map = renderMap(world, big ? 72 : 48);
  }
  resize() {
    const r = this.cv.getBoundingClientRect();
    this.W = Math.max(1, r.width); this.H = Math.max(1, r.height);
    const d = this.d = Math.max(.6, Math.min(2, devicePixelRatio || 1, Math.sqrt(5e6 / (this.W * this.H))) * this.q);
    this.cv.width = Math.round(this.W * d); this.cv.height = Math.round(this.H * d);
  }

  // 描くのが間に合わない端末では、画質を下げて滑らかさを取る（下げても速くならなければ、元に戻してそれ以上は試さない）
  adapt(ms) {
    const p = this.pace;
    if (ms > 400 || document.hidden) { p.n = []; return; }                      // 別の画面を見ていた間など
    p.n.push(ms);
    if (p.n.length < 36) return;
    const mid = p.n.sort((a, b) => a - b)[18]; p.n = [];
    if (p.wait > 0) { p.wait--; return; }
    if (p.tried) {
      if (mid > p.tried.ms * .93) { this.q = p.tried.q; p.wait = 40; p.tried = null; this.resize(); return; }
      p.tried = null;
    }
    if (mid > 21 && this.d > .62) { p.tried = { q: this.q, ms: mid }; this.q *= mid > 40 ? .62 : .8; this.resize(); }
  }

  // ── サーバーから届いた姿 ──
  _put(map, id, x, y, extra, k) {
    let e = map.get(id);
    if (!e || Math.hypot(e.x - x, e.y - y) > 3) { e = { x, y, seed: map.size * 1.7, at: [] }; map.set(id, e); }
    Object.assign(e, extra, { tx: x, ty: y, seen: this.t });
    if (k !== undefined) { if (e.at.length && k <= e.at.at(-1)[0]) e.at = []; e.at.push([k, x, y]); if (e.at.length > 8) e.at.shift(); }
    return e;
  }
  // サーバーの時計（tick）と、こちらの時計のずれ。早く届いたものにすばやく、遅れたものにゆっくり合わせる
  _tick(k) {
    const now = performance.now(), off = now - k * 50;
    if (this.off === undefined || Math.abs(off - this.off) > 600) this.off = off;
    else this.off += (off - this.off) * (off < this.off ? .3 : .04);
    this.k = k;
  }
  // サーバーの位置は、通信のぶんだけ「自分が通った道の少し後ろ」にいる。道の上にいるならずれではないので、道から外れたぶんだけを直す
  _settle() {
    const me = this.me, P = me.path;
    let best = Infinity, fx = me.sx - me.x, fy = me.sy - me.y;
    if (P.length) for (let i = 0; i < P.length; i++) {
      const [, ax, ay] = P[i], [, bx, by] = P[i + 1] || [0, me.x, me.y], dx = bx - ax, dy = by - ay, n = dx * dx + dy * dy;
      const u = n ? Math.min(1, Math.max(0, ((me.sx - ax) * dx + (me.sy - ay) * dy) / n)) : 0, ex = me.sx - ax - dx * u, ey = me.sy - ay - dy * u, d = ex * ex + ey * ey;
      if (d < best) { best = d; fx = ex; fy = ey; }
    }
    me.fix = Math.hypot(fx, fy) < .015 ? [0, 0] : [fx, fy];
  }
  _keep(map, ids) { for (const k of [...map.keys()]) if (!ids.has(k)) map.delete(k); }

  snap(s, seat) {
    this.mode = 'play';
    this.minutes = s.min;
    const m = s.me;
    if (!this.me || Math.hypot(this.me.x - m.x, this.me.y - m.y) > 1.8) this.me = { x: m.x, y: m.y, path: [], fix: [0, 0] };
    this._tick(s.k);
    Object.assign(this.me, { name: seat, sx: m.x, sy: m.y, form: m.form, carry: m.carry, work: m.work, stun: m.stun, sa: m.a, mv: m.mv, fl: m.fl, crow: !!m.crow });
    if (m.crow) this.sight = this.cfg.sight_villager;
    this._settle();
    for (const [n, x, y, a, carry, work, changing, mv] of s.p) this._put(this.people, n, x, y, { a, carry, work, changing, mv, alive: 1, form: 0 }, s.k);
    this._keep(this.people, new Set(s.p.map(p => p[0])));
    for (const [id, x, y, a, name, mv] of s.w) this._put(this.beasts, id, x, y, { a, name, mv }, s.k);
    this._keep(this.beasts, new Set(s.w.map(b => b[0])));
    for (const [n, x, y, a, carry, mv] of s.c || []) this._put(this.crows, n, x, y, { a, carry, mv }, s.k);
    this._keep(this.crows, new Set((s.c || []).map(q => q[0])));
    this.bodies = s.b;
  }
  frame(f, names) {
    this.mode = 'watch'; this.me = null;
    if (f.min !== undefined) this.minutes = f.min;
    const alive = new Set(), beasts = new Set(), crows = new Set();
    f.p.forEach(([x, y, a, live, form, carry, work, prog, mv], i) => {
      const n = names[i];
      if (form === 4) { crows.add(n); this._put(this.crows, n, x, y, { a, carry, mv }); return; }
      if (!live) return;
      if (form === 2) { beasts.add(n); this._put(this.beasts, n, x, y, { a, name: n, mv }); }
      else { alive.add(n); this._put(this.people, n, x, y, { a, carry, work: work && [work, prog], changing: form, mv, alive: 1 }); }
    });
    this._keep(this.people, alive); this._keep(this.beasts, beasts); this._keep(this.crows, crows);
    this.bodies = f.b;
  }
  say(who, text, x, y) {
    this.bubbles = this.bubbles.filter(b => b.who !== who);
    this.bubbles.push({ who, text, x, y, until: this.t + 2.5 + text.length * .09 });
  }
  slash(x, y) { this.cuts.push({ x, y, t: 0 }); }
  float(x, y, text, color = '#fff') { this.floats.push({ x, y, text, color, t: 0 }); }

  // ── 進める ──
  update(dt) {
    this.t += dt;
    if (this.mode === 'play' && this.off !== undefined) {                       // 届いた位置を 0.1 秒ぶんためて、その間を一定の速さでつなぐ
      let k = (performance.now() - this.off) / 50 - 2;
      if (k > this.k) { this.off += (k - this.k) * 50 * .25; k = this.k; }        // 知らせが遅れている
      for (const m of [this.people, this.beasts, this.crows]) for (const e of m.values()) {
        const A = e.at; let i = A.length - 1; while (i > 0 && A[i][0] > k) i--;
        const a = A[i], b = A[i + 1], u = b ? Math.min(1, Math.max(0, (k - a[0]) / (b[0] - a[0]))) : 0;
        if (a) { e.x = b ? a[1] + (b[1] - a[1]) * u : a[1]; e.y = b ? a[2] + (b[2] - a[2]) * u : a[2]; }
      }
    } else {
      const k = 1 - Math.exp(-dt * 9);
      for (const m of [this.people, this.beasts, this.crows]) for (const e of m.values()) { e.x += (e.tx - e.x) * k; e.y += (e.ty - e.y) * k; }
    }
    const me = this.me;
    if (me) {
      const mag = Math.min(1, Math.hypot(this.input.x, this.input.y));
      const busy = me.form === 'to_beast' || me.form === 'to_human' || me.stun;
      const go = mag > .05 && !busy;
      if (go) {
        me.idle = 0;
        const v = (me.crow ? this.cfg.crow_speed : me.form === 'beast' ? this.cfg.beast_speed : this.cfg.speed) * mag * dt, n = Math.hypot(this.input.x, this.input.y);
        if (me.crow) { me.x = Math.min(this.world.w - .5, Math.max(.5, me.x + this.input.x / n * v)); me.y = Math.min(this.world.h - .5, Math.max(.5, me.y + this.input.y / n * v)); }
        else [me.x, me.y] = this.world.slide(me.x, me.y, this.input.x / n * v, this.input.y / n * v, this.cfg.body_radius);
        me.a = Math.atan2(this.input.y, this.input.x);
      } else { me.a = me.sa; me.idle = (me.idle || 0) + dt; }
      me.go = go;
      if (me.idle > .3 && !me.mv) me.fix = [me.sx - me.x, me.sy - me.y];         // 止まって落ち着いたら、サーバーの位置にそっと合わせる
      const q = 1 - Math.exp(-dt * (go ? 9 : 5)), ox = me.fix[0] * q, oy = me.fix[1] * q;
      me.x += ox; me.y += oy; me.fix[0] -= ox; me.fix[1] -= oy;
      for (const p of me.path) { p[1] += ox; p[2] += oy; }
      me.path.push([this.t, me.x, me.y]); while (me.path.length > 2 && me.path[0][0] < this.t - .6) me.path.shift();
    }
    this.bubbles = this.bubbles.filter(b => b.until > this.t);
    for (const f of this.floats) f.t += dt;
    this.floats = this.floats.filter(f => f.t < 1.6);
    for (const f of this.cuts) f.t += dt;
    this.cuts = this.cuts.filter(f => f.t < .5);
    this.flash = Math.max(0, this.flash - dt * 1.4); this.ring = Math.max(0, this.ring - dt * .6);
    this._camera(dt);
  }
  _camera(dt) {
    const p = this.pads, W = this.W - p.left - p.right, H = this.H - p.top - p.bottom, v = this.view, w = this.world;
    if (!w) return;
    let x, y, z;
    if (this.mode === 'play' && this.me) { x = this.me.x; y = this.me.y - .2; z = Math.min(W, H) / (2 * this.sight + 1.7); }
    else if (this.mode === 'watch') {
      const e = this.people.get(this.follow) || this.beasts.get(this.follow) || this.crows.get(this.follow), fit = Math.min(W / w.w, H / w.h);
      if (e) { x = e.x; y = e.y; z = Math.max(fit * 1.6, Math.min(W, H) / 17) * this.zoom; }
      else { z = fit * this.zoom; x = this.pan?.x ?? w.w / 2; y = this.pan?.y ?? w.h / 2; }
    } else { const s = this.still ? 0 : this.t; x = 30 + Math.sin(s * .05) * 12; y = 15 + Math.sin(s * .037) * 6; z = Math.max(this.W / 26, this.H / 17); }
    const snapNow = this.mode === 'play' && this.last === 'play' && Math.hypot(v.x - x, v.y - y) < 3, q = this.last !== this.mode || dt === 0 ? 1 : 1 - Math.exp(-dt * 6);
    if (snapNow) { v.x = x; v.y = y; } else { v.x += (x - v.x) * q; v.y += (y - v.y) * q; }
    v.z = Math.abs(z - v.z) < z * .002 ? z : v.z + (z - v.z) * (this.last !== this.mode ? 1 : 1 - Math.exp(-dt * 5));
    this.last = this.mode;
    v.cx = p.left + W / 2; v.cy = p.top + H / 2;
    if (this.mode === 'title') { v.cx = this.W / 2; v.cy = this.H / 2; }
  }
  toScreen(x, y) { const v = this.view; return [(x - v.x) * v.z + v.cx, (y - v.y) * v.z + v.cy]; }
  toWorld(px, py) { const v = this.view; return [(px - v.cx) / v.z + v.x, (py - v.cy) / v.z + v.y]; }

  // ── 描く ──
  draw() {
    const { c, d, W, H, view: v, world: w, map } = this;
    if (!w) return;
    c.setTransform(1, 0, 0, 1, 0, 0);
    c.fillStyle = '#10122b'; c.fillRect(0, 0, this.cv.width, this.cv.height);
    const k = v.z * d;
    c.setTransform(k, 0, 0, k, (v.cx - v.x * v.z) * d, (v.cy - v.y * v.z) * d);
    c.imageSmoothingQuality = 'low';
    const [x0, y0] = this.toWorld(0, 0), [x1, y1] = this.toWorld(W, H);
    const sx = Math.max(0, x0), sy = Math.max(0, y0), ex = Math.min(w.w, x1), ey = Math.min(w.h, y1);
    if (ex > sx && ey > sy) c.drawImage(map.canvas, sx * map.P, sy * map.P, (ex - sx) * map.P, (ey - sy) * map.P, sx, sy, ex - sx, ey - sy);
    this._prints(c);
    this._machines(c);
    // 奥から手前へ
    const list = [];
    for (const t of map.trees) if (t.x > x0 - 2 && t.x < x1 + 1 && t.y > y0 - 1 && t.y < y1 + 2) list.push([t.y + .85, () => this._tree(c, t)]);
    for (const [n, x, y] of this.bodies) list.push([y - .2, () => drawBody(c, x, y, n)]);
    for (const [n, e] of this.people) list.push([e.y, () => this._person(c, n, e)]);
    for (const e of this.beasts.values()) list.push([e.y, () => drawWolf(c, e.x, e.y, { angle: e.a, moving: e.mv, t: this.t })]);
    if (this.me && !this.me.crow) list.push([this.me.y + .001, () => this._self(c)]);
    if (this.mode === 'title') for (const [n, x, y, a, item] of TITLE_CAST) list.push([y, () => drawVillager(c, x, y, { name: n, angle: a, t: this.t, item, seed: x })]);
    list.sort((a, b) => a[0] - b[0]);
    for (const [, f] of list) f();
    for (const [n, e] of this.crows) drawCrow(c, e.x, e.y, { angle: e.a, moving: e.mv, t: this.t, item: e.carry, seed: e.seed });      // カラスは、木や屋根の上を飛ぶ
    if (this.me?.crow) this._self(c);
    this._light(c, sx, sy, ex, ey);
    if (this.mode === 'play' && this.me) this._darkness(c);
    this._snowfall(c, x0, y0, x1, y1);
    this._marks(c);
    for (const f of this.cuts) this._cut(c, f);
    c.setTransform(d, 0, 0, d, 0, 0);
    this._labels(c);
    if (this.flash > 0) { c.fillStyle = `rgba(160,16,30,${this.flash * .55})`; c.fillRect(0, 0, W, H); }
  }
  _tree(c, t) {
    const s = this.map.sprites[t.v], P = this.map.P;
    const cover = e => e && Math.abs(e.x - t.x - .5) < .8 && e.y < t.y + .5 && e.y > t.y - 1.1;
    let hide = !this.me?.crow && cover(this.me); if (!hide) for (const m of [this.people, this.beasts]) for (const e of m.values()) if (cover(e)) { hide = true; break; }
    if (hide) c.globalAlpha = .42;
    const q = this._sized();
    if (q) { const v = this.view, D = this.d; c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.drawImage(q[t.v], Math.round(((t.x - .35 - v.x) * v.z + v.cx) * D), Math.round(((t.y - 1.22 - v.y) * v.z + v.cy) * D)); c.restore(); }
    else c.drawImage(s, t.x - .35, t.y - 1.22, s.width / P, s.height / P);
    c.globalAlpha = 1;
  }
  // 木の絵を、今の拡大率に合わせて 1 度だけ作り直しておく（毎コマの拡大縮小をなくす）。拡大率が動いている間は使わない
  _sized() {
    const k = this.view.z * this.d, z = this.trees;
    if (z?.k === k && z.map === this.map) return z.at;
    if (this.sizing?.k !== k) { this.sizing = { k, t: this.t }; return null; }
    if (this.t - this.sizing.t < .15) return null;
    const at = this.map.sprites.map(s => { const w = Math.max(1, Math.round(s.width / this.map.P * k)), h = Math.max(1, Math.round(s.height / this.map.P * k)), cv = document.createElement('canvas'); cv.width = w; cv.height = h; const g = cv.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(s, 0, 0, w, h); return cv; });
    this.trees = { k, at, map: this.map };
    return at;
  }
  _person(c, n, e) {
    const o = { name: n, angle: e.a, moving: e.mv, t: this.t, item: e.carry, seed: e.seed };
    if (e.changing) drawChanging(c, e.x, e.y, o, .6); else drawVillager(c, e.x, e.y + this._nudge(e.work), o);
  }
  _nudge(work) { return work ? Math.abs(Math.sin(this.t * 8)) * -.035 : 0; }
  _self(c) {
    const m = this.me, o = { name: m.name, angle: m.a ?? 1.57, moving: m.go || m.mv, t: this.t, item: m.carry };
    c.beginPath(); c.ellipse(m.x, m.y + .2, .36, .13, 0, 0, TAU); c.strokeStyle = 'rgba(255,214,110,.9)'; c.lineWidth = .035; c.stroke();
    if (m.crow) drawCrow(c, m.x, m.y, { angle: m.a, moving: m.go, t: this.t, item: m.carry });
    else if (m.form === 'beast') drawWolf(c, m.x, m.y, { angle: m.a, moving: m.go, t: this.t });
    else if (m.form !== 'human') drawChanging(c, m.x, m.y, o, .7);
    else drawVillager(c, m.x, m.y + this._nudge(m.work), o);
  }
  _cut(c, f) {                                         // 襲われた所に残る、三本の爪あと
    const k = Math.min(1, f.t / .12), [x, y] = [f.x, f.y - .45];
    c.save(); c.globalAlpha = Math.max(0, 1 - Math.max(0, f.t - .15) / .35); c.strokeStyle = '#ff5a4a'; c.lineCap = 'round'; c.lineWidth = .09;
    for (const i of [-1, 0, 1]) { const a = [x + .42 + i * .2, y - .5], b = [x - .3 + i * .2, y + .5]; c.beginPath(); c.moveTo(...a); c.lineTo(a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k); c.stroke(); }
    c.restore();
  }
  _prints(c) {
    for (const [x, y, a, age, beast] of this.prints) {
      const old = Math.max(0, 1 - age / 20 / (beast ? this.cfg.pawprint_seconds : this.cfg.footprint_seconds));
      c.save(); c.translate(x, y + .16); c.rotate(a);
      c.fillStyle = beast ? `rgba(70,46,92,${.25 + old * .55})` : `rgba(140,136,180,${.12 + old * .4})`;
      const e = (ex, ey, rx, ry) => { c.beginPath(); c.ellipse(ex, ey, rx, ry, 0, 0, TAU); c.fill(); };
      if (beast) for (const s of [-1, 1]) { const q = s * .06; e(q, s * .13, .08, .07); for (const [i, j] of [[.1, -.07], [.13, 0], [.1, .07]]) e(q + i, s * .13 + j, .03, .024); }
      else for (const s of [-1, 1]) e(s * .1, s * .08, .08, .045);
      c.restore();
    }
  }
  _machines(c) {
    const s = this.world.spots, t = this.t, ww = s.waterwheel;
    if (ww) drawWaterwheel(c, Math.floor(ww.x) + 1.55, Math.floor(ww.y) + .4, t);
    for (const b of this.world.bells) if (!this.cfg?.day_bell) drawLantern(c, Math.floor(b.x) + .5, Math.floor(b.y) + .5, t); else { drawBell(c, Math.floor(b.x) + .5, Math.floor(b.y) + .5); drawBellBody(c, Math.floor(b.x) + .5, Math.floor(b.y) + .5, this.ring ? Math.sin(t * 14) * .35 * this.ring : Math.sin(t * 1.1 + b.x) * .02); }
    for (const [id, , , at, size] of LIGHTS) if (at && s[id]) flame(c, Math.floor(s[id].x) + .5 + at[0], Math.floor(s[id].y) + .5 + at[1], size, t + s[id].x);
    if (s.sheep) for (const [i, [x, y]] of SHEEP.entries()) drawSheep(c, x + Math.sin(t * .21 + i * 2) * .4, y + Math.cos(t * .17 + i) * .15, t + i);
  }
  _light(c, x, y, x1, y1) {
    const m = this.mode === 'title' ? 950 : this.minutes;
    let i = TINTS.findIndex(q => q[0] >= m); if (i < 0) i = TINTS.length - 1; if (i === 0) i = 1;
    const [t0, a] = TINTS[i - 1], [t1, b] = TINTS[i], k = Math.min(1, Math.max(0, (m - t0) / (t1 - t0)));
    const col = a.map((q, j) => Math.round(q + (b[j] - q) * k));
    this.tint = col;
    c.globalCompositeOperation = 'multiply'; c.fillStyle = `rgb(${col})`;
    if (this.mode === 'play' && this.me) { c.beginPath(); c.arc(this.me.x, this.me.y, this.sight + .1, 0, TAU); c.fill(); }      // 視野の外は暗がりに沈むので、見えている所だけ染める
    else c.fillRect(x, y, x1 - x, y1 - y);
    c.globalCompositeOperation = 'lighter';
    const dusk = 1 - (col[0] + col[1] + col[2]) / 765;
    for (const [id, r, rgb] of this.cfg?.day_bell ? LIGHTS : [...LIGHTS, ...this.world.bells.map(b => [b.id, 2, '255,176,84'])]) {
      const s = this.world.spots[id];
      if (!s || s.x < x - r || s.x > x1 + r || s.y < y - r || s.y > y1 + r) continue;
      if (this.mode === 'play' && this.me && Math.hypot(s.x - this.me.x, s.y - this.me.y) > this.sight + r) continue;
      const R = r * (1 + Math.sin(this.t * 7 + s.x) * .03), g = c.createRadialGradient(s.x, s.y, 0, s.x, s.y, R);
      g.addColorStop(0, `rgba(${rgb},${.2 + dusk * .75})`); g.addColorStop(1, `rgba(${rgb},0)`);
      c.fillStyle = g; c.fillRect(s.x - R, s.y - R, R * 2, R * 2);
    }
    c.globalCompositeOperation = 'source-over';
  }
  // 暗がり。視野を囲む四角の中だけを、小さな別の画面で切り抜いて重ねる（外側は一色で塗るだけ）
  _darkness(c) {
    const { f, fog, view: v } = this, me = this.me, R = this.sight, side = 2 * R + .2, n = Math.max(64, Math.ceil(side * v.z / 2)), q = n / side;
    if (fog.width !== n) fog.width = fog.height = n;
    const rgb = me.form === 'beast' ? [26, 8, 30] : [13, 16, 44], a = .84, D = this.d;
    // 視野の外には _light の色をかけていないので、そのぶん暗がりの色で合わせる（合わせないと、夕方に視野の縁が輪に見える）
    const out = `rgba(${rgb.map((v, i) => Math.max(0, Math.round(v - 200 * (1 - this.tint[i] / 255) * (1 - a) / a)))},${a})`;
    f.setTransform(1, 0, 0, 1, 0, 0);
    f.globalCompositeOperation = 'source-over'; f.clearRect(0, 0, n, n);
    f.fillStyle = out; f.fillRect(0, 0, n, n);
    f.setTransform(q, 0, 0, q, (side / 2 - me.x) * q, (side / 2 - me.y) * q);
    f.globalCompositeOperation = 'source-atop'; f.fillStyle = `rgb(${rgb})`; f.beginPath(); f.arc(me.x, me.y, R + .1, 0, TAU); f.fill();
    f.globalCompositeOperation = 'destination-out';
    const g = f.createRadialGradient(me.x, me.y, 0, me.x, me.y, R);
    g.addColorStop(0, '#000'); g.addColorStop(.93, '#000'); g.addColorStop(1, 'rgba(0,0,0,0)');
    f.fillStyle = g; f.beginPath();
    if (me.crow) f.arc(me.x, me.y, R, 0, TAU);                                    // カラスは上から見るので、さえぎられない
    else this.world.fov(me.x, me.y, R).forEach(([x, y], i) => i ? f.lineTo(x, y) : f.moveTo(x, y));
    f.closePath(); f.fill();
    const [px, py] = this.toScreen(me.x - side / 2, me.y - side / 2), W = this.cv.width, H = this.cv.height;
    const x0 = Math.round(px * D), y0 = Math.round(py * D), x1 = Math.round((px + side * v.z) * D), y1 = Math.round((py + side * v.z) * D);      // 継ぎ目が出ないように、画素の境目にそろえる
    c.save(); c.setTransform(1, 0, 0, 1, 0, 0); c.imageSmoothingQuality = 'low'; c.drawImage(fog, x0, y0, x1 - x0, y1 - y0);
    c.fillStyle = out; c.fillRect(0, 0, W, y0); c.fillRect(0, y1, W, H - y1); c.fillRect(0, y0, x0, y1 - y0); c.fillRect(x1, y0, W - x1, y1 - y0); c.restore();
  }
  _snowfall(c, x0, y0, x1, y1) {
    if (this.still) return;
    const w = x1 - x0, h = y1 - y0;
    c.fillStyle = 'rgba(255,255,255,.8)';
    for (const s of this.snow) {
      const x = x0 + (((s.x + this.t * .35 * s.z + Math.sin(this.t + s.p) * .2 - x0) % w) + w) % w, y = y0 + (((s.y + this.t * 1.1 * s.z - y0) % h) + h) % h;
      if (this.world.char(Math.floor(x), Math.floor(y)) === '_') continue;
      c.globalAlpha = .35 + .3 * s.z; c.beginPath(); c.arc(x, y, .028 * s.z * Math.max(1, 26 / this.view.z), 0, TAU); c.fill();
    }
    c.globalAlpha = 1;
  }

  // 支度の目印・鐘の目印・作業の進み
  _marks(c) {
    if (this.mode === 'title') return;
    const bob = Math.sin(this.t * 3.2) * .05;
    for (const t of this.targets) {
      const s = this.world.spots[t.spot];
      if (s) this._mark(c, s, t.item, '#ffcf5a', t.faint ? .5 : 1, bob);
    }
    if (this.bells) for (const b of this.world.bells) this._mark(c, b, null, '#ff6a4d', 1, bob);
    const ring = (x, y, k, col) => { c.beginPath(); c.arc(x, y - 1.05, .17, -Math.PI / 2, -Math.PI / 2 + TAU * k); c.strokeStyle = col; c.lineWidth = .075; c.lineCap = 'butt'; c.stroke(); };
    const back = (x, y) => { c.beginPath(); c.arc(x, y - 1.05, .21, 0, TAU); c.fillStyle = 'rgba(18,20,48,.8)'; c.fill(); };
    if (this.me?.work) { back(this.me.x, this.me.y); ring(this.me.x, this.me.y, this.me.work[1], this.me.work[0] === 'ring' ? '#ff6a4d' : '#ffcf5a'); }
    if (this.mode === 'watch') for (const e of this.people.values()) if (e.work) { back(e.x, e.y); ring(e.x, e.y, e.work[1], '#ffcf5a'); }
  }
  _mark(c, s, item, color, alpha, bob) {
    const me = this.me, edge = this.sight - .35;
    let x = s.x, y = s.y, off = false;
    if (me) {
      const d = Math.hypot(s.x - me.x, s.y - me.y);
      if (d > this.sight) { off = true; x = me.x + (s.x - me.x) / d * edge; y = me.y + (s.y - me.y) / d * edge; }
    }
    c.save(); c.globalAlpha = alpha; c.translate(x, y + (off ? 0 : -1.15 + bob));
    const z = Math.max(.8, 26 / this.view.z);
    c.scale(z, z);
    const a = off ? Math.atan2(s.y - me.y, s.x - me.x) : Math.PI / 2;
    c.save(); c.rotate(a); c.beginPath(); c.moveTo(.4, 0); c.lineTo(.2, -.16); c.lineTo(.2, .16); c.closePath(); c.fillStyle = color; c.fill(); c.restore();
    c.beginPath(); c.arc(0, 0, .27, 0, TAU); c.fillStyle = '#1b1e44'; c.fill(); c.lineWidth = .045; c.strokeStyle = color; c.stroke();
    if (item) drawItem(c, item, 0, .01, .42);
    else { c.fillStyle = color; c.beginPath(); c.moveTo(-.05, -.14); c.quadraticCurveTo(-.09, .02, -.14, .09); c.lineTo(.14, .09); c.quadraticCurveTo(.09, .02, .05, -.14); c.closePath(); c.fill(); c.beginPath(); c.arc(0, .12, .035, 0, TAU); c.fill(); }
    c.restore();
  }

  // 名前・吹き出し（画面の座標で、文字の大きさを一定に）
  _labels(c) {
    if (this.mode === 'title') return;
    const z = this.view.z, size = Math.max(11, Math.min(15, z * .26));
    c.textAlign = 'center'; c.textBaseline = 'alphabetic';
    const tag = (x, y, text, color, lift = .9) => {
      const [px, py] = this.toScreen(x, y - lift);
      c.font = `700 ${size}px ${FONT}`; c.lineWidth = 3.5; c.lineJoin = 'round'; c.strokeStyle = 'rgba(14,16,40,.85)'; c.strokeText(text, px, py - 3); c.fillStyle = color; c.fillText(text, px, py - 3);
    };
    const wolfish = n => this.roles[n] === 'wolf' || this.mates.includes(n);
    if (this.world && this.me) for (const s of [...this.world.stations, ...(this.cfg?.day_bell ? this.world.bells : [])])
      if (near(s.x, s.y, this.me.x, this.me.y, 2.1)) { const [px, py] = this.toScreen(s.x, s.y + .72); c.font = `500 ${size - 1}px ${FONT}`; c.lineWidth = 3; c.strokeStyle = 'rgba(14,16,40,.75)'; const n = this.left?.[s.id], text = n === undefined ? s.label : n ? `${s.label}（あと ${n}）` : `${s.label}（もうそろった）`; c.strokeText(text, px, py); c.fillStyle = n ? '#ffe08a' : '#dfe3ff'; c.fillText(text, px, py); }
    if (z > 9) {
      for (const [n, x, y] of this.bodies) tag(x, y, n + 'の亡骸', '#ff9c93', .5);
      for (const [n, e] of this.people) tag(e.x, e.y, n, wolfish(n) ? '#ff8f7d' : '#fff', e.work && this.mode === 'watch' ? 1.32 : .85);
      for (const [n, e] of this.crows) tag(e.x, e.y, n, wolfish(n) ? '#ff8f7d' : '#c9c6e6', .95);
      for (const e of this.beasts.values()) tag(e.x, e.y, e.name || '狼', '#ff8f7d', .95);
    }
    if (this.me) tag(this.me.x, this.me.y, this.me.name, '#ffd76e', this.me.work ? 1.32 : this.me.form === 'beast' ? .95 : .85);
    for (const b of this.bubbles) {
      const e = this.people.get(b.who) || (this.me?.name === b.who ? this.me : null) || (b.x !== undefined ? b : null);
      if (e) this._bubble(c, e.x, e.y, b.text);
    }
    for (const f of this.floats) { c.globalAlpha = Math.max(0, 1 - f.t / 1.6); tag(f.x, f.y - f.t * .5, f.text, f.color, 1.25); c.globalAlpha = 1; }
  }
  _bubble(c, x, y, text) {
    const size = Math.max(12, Math.min(15, this.view.z * .27)), max = 14;
    const rows = []; for (let i = 0; i < text.length; i += max) rows.push(text.slice(i, i + max));
    c.font = `500 ${size}px ${FONT}`;
    const w = Math.max(...rows.map(r => c.measureText(r).width)) + size * 1.3, h = rows.length * size * 1.35 + size * .7;
    let [px, py] = this.toScreen(x, y - 1.2);
    py -= 12; px = Math.min(this.W - w / 2 - 6, Math.max(w / 2 + 6, px)); py = Math.max(h + 6, py);
    c.fillStyle = 'rgba(255,254,250,.96)'; c.beginPath(); c.roundRect(px - w / 2, py - h, w, h, 9); c.fill();
    c.beginPath(); c.moveTo(px - 6, py - 1); c.lineTo(px + 6, py - 1); c.lineTo(px, py + 8); c.closePath(); c.fill();
    c.fillStyle = '#23243f'; rows.forEach((r, i) => c.fillText(r, px, py - h + size * 1.25 + i * size * 1.35));
  }
}
const TITLE_CAST = [['アキラ', 27.2, 21.2, .6, '水'], ['ヒナタ', 30.6, 23.4, 3.4, ''], ['ナギサ', 33.2, 17.4, 1.4, '薪'], ['ミナト', 24.1, 17.6, 0, '羊毛'], ['カエデ', 36.4, 21.3, 3, ''], ['リツカ', 31.3, 9.9, -1.4, ''], ['ユズル', 41.4, 7.9, 2.2, '油']];
