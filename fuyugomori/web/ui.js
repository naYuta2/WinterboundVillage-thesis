// 画面の部品と、全体で使う小さな道具
import { drawCrow, drawItem, drawVillager, drawWolf } from './art.js';

export const $ = id => document.getElementById(id);
export function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else if (k === 'class') e.className = v;
    else if (k in e && k !== 'list' && typeof v !== 'string') e[k] = v;
    else e.setAttribute(k, v === true ? '' : v);
  }
  e.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false && k !== ''));
  return e;
}
// 中身を入れ替える（入れ子の並びはほどき、空は飛ばす）
export const fill = (node, ...kids) => { node.replaceChildren(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false && k !== '')); return node; };
export const btn = (text, onclick, cls = 'plain', attrs = {}) => el('button', { type: 'button', class: cls, onclick, ...attrs }, text);
export const pressed = v => ({ 'aria-pressed': v ? 'true' : 'false' });

const cache = new Map();
function picture(key, w, h, scale, draw) {
  if (!cache.has(key)) { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d'); g.scale(scale, scale); draw(g); cache.set(key, c.toDataURL()); }
  return cache.get(key);
}
export const portrait = (name, alt = '') => el('img', { alt, src: picture('p' + name, 124, 136, 116, g => drawVillager(g, .535, .87, { name, seed: 0 })) });
export const wolfPicture = () => el('img', { alt: '', src: picture('wolf', 264, 200, 150, g => drawWolf(g, .87, 1.05, { angle: 0 })) });
export const crowPicture = () => el('img', { alt: '', src: picture('crow', 220, 170, 170, g => drawCrow(g, .66, .82, { angle: 0, moving: true, t: .1 })) });
export const itemIcon = item => el('img', { alt: '', src: picture('i' + item, 64, 64, 64, g => drawItem(g, item, .5, .5, 1)) });

export const lotName = t => t.replaceAll('初期案', 'くじの表');            // 記録の中での呼び名を、画面での呼び名にする
export const ROLE = { villager: '村人', wolf: '人狼' };
export const clockText = m => `${Math.floor(m / 60)}:${String(Math.floor(m / 10) * 10 % 60).padStart(2, '0')}`;

let bannerTimer;
export function banner(text, small = '', ms = 2600) {
  const b = $('banner'); b.replaceChildren(text, small ? el('small', {}, small) : '');
  b.classList.add('show'); clearTimeout(bannerTimer); bannerTimer = setTimeout(() => b.classList.remove('show'), ms);
}
export function toast(text, hot = false, ms = 3600) {
  if ($('toasts').lastChild?.textContent === text) $('toasts').lastChild.remove();
  const t = el('div', { class: 'toast' + (hot ? ' hot' : '') }, text);
  $('toasts').append(t); setTimeout(() => t.remove(), ms);
  while ($('toasts').children.length > 3) $('toasts').firstChild.remove();
}
export function cover(...kids) { const c = $('cover'); c.className = 'cover'; c.replaceChildren(...kids); c.hidden = false; return c; }
export const uncover = () => { $('cover').hidden = true; };
export function sheet(title, ...body) {
  const c = cover(el('div', { class: 'sheet', role: 'dialog', 'aria-label': title }, el('header', {}, el('h2', {}, title), btn('閉じる', uncover, 'tool')), body));
  c.querySelector('button').focus();
}

// ── 発言の並び（寄り合い・結果・再生で同じ形） ──
export const STAGE = { report: '申告', testimony: '証言', discuss: '議論', answer: '議論', nominate: '指名', defense: '弁明', verdict: '決選' };
export function saidRow({ who, to, text, lies, role, think, did }, mine) {
  return el('div', { class: 'said' + (mine ? ' mine' : '') }, portrait(who),
    el('b', {}, who, role === 'wolf' && el('span', { class: 'wolfish' }, '（人狼）'), to && el('span', {}, ` → ${to} に`), did && el('span', { class: 'did' }, `申告：${did}`)),
    el('p', {}, text), lies?.length ? el('p', { class: 'lie' }, `嘘：${lies.join('、')}`) : null, think ? el('p', { class: 'think' }, `考え：${think}`) : null);
}
export function ballotBox(b, names = {}) {
  const by = {};
  if (b.votes) for (const [who, to] of Object.entries(b.votes)) (by[to] ||= []).push(who);
  const rows = b.votes ? Object.entries(by).map(([to, w]) => [to, w.length, w.join('・')]) : Object.entries(b.counts).map(([to, n]) => [to, n, '']);
  rows.sort((p, q) => (p[0] === '') - (q[0] === '') || q[1] - p[1]);
  return el('div', { class: 'votes' }, rows.map(([to, n, who]) => el('div', { class: b.top.includes(to) ? 'top' : '' }, el('b', {}, names[to] || to || '棄権'), el('span', {}, `${n} 票`), el('span', { class: 'quiet' }, who))));
}
// lines: [{stage, who, to, text, lies, role}]、ballots: [{stage, …}] を、進んだ順に並べる
export function transcript(lines, ballots, seat) {
  const out = [], done = new Set();
  let head = '';
  const title = t => { if (t !== head) { head = t; out.push(el('h3', {}, t)); } };
  const vote = stage => { const b = ballots.find(x => x.stage === stage); if (b && !done.has(stage)) { done.add(stage); title(STAGE[stage]); out.push(ballotBox(b)); } };
  for (const x of lines) { if (x.stage === 'defense') vote('nominate'); title(STAGE[x.stage]); out.push(saidRow(x, x.who === seat)); }
  vote('nominate'); vote('verdict');
  return out;
}
