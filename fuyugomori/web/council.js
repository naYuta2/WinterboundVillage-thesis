// 朝の相談（案を作る・案に投票する・決選投票）と、日没の申告の画面。どちらも、村の仕事の数を扱う盤で見せる
import { $, el, btn, fill, pressed, portrait, itemIcon, ballotBox, uncover } from './ui.js';

let app = null, ui = null, plan = null, tab = '', voted = {}, did = {}, sent = null, drag = null, settled = null;      // sent: 答えを送り終えた問い、settled: 決まった案を見ているところ

export function openCouncil(a) { app = a; ui = null; plan = null; tab = ''; voted = {}; did = {}; sent = settled = null; }
export function setCouncilTimer(sec) { const t = document.querySelector('#council .left'); if (t) { t.textContent = `残り ${sec} 秒`; t.classList.toggle('soon', sec <= 10); } }
export function setReportDraft(text) { const a = document.querySelector('#council textarea'); if (a) { a.value = text.slice(0, a.maxLength); a.focus(); } }

const place = item => { const k = app.info.chores[item]; return app.world.spots[k.src].place; };
const route = item => { const k = app.info.chores[item]; return `${app.world.spots[k.src].place} → ${app.world.spots[k.dst].place}`; };
const counts = list => { const n = {}; for (const x of list) n[x] = (n[x] || 0) + 1; return n; };
const textOf = n => Object.entries(n).filter(([, k]) => k > 0).map(([x, k]) => `${x} ${k}`).join('、');

// 画面の枠。段（stage）が変わったときだけ作り直し、書きかけの文が消えないようにする
function frame(key, title, lead) {
  if (ui?.key === key) return ui;
  ui = { key, tabs: el('div', { class: 'plan-tabs' }), board: el('div', { class: 'board' }), panel: el('aside', { class: 'panel' }), lead: el('p', {}, lead) };
  fill($('council'), el('header', {}, el('h2', {}, title), ui.lead, el('div', { class: 'tools' }, btn('やめる', () => app.quit(), 'tool'))), ui.tabs, el('div', { class: 'council-main' }, ui.board, ui.panel));
  $('council').scrollTop = 0;
  return ui;
}
const row = (name, chips, count, { changed = false, extra = null } = {}) => el('div', { class: 'brow' + (name === app.seat ? ' me' : ''), 'data-drop': name },
  el('div', { class: 'who' }, portrait(name), el('span', {}, el('b', {}, name), name === app.seat && el('small', {}, 'あなた'))),
  el('div', { class: 'chips' }, chips.length ? chips : el('span', { class: 'quiet' }, '何も任されていない')), extra, el('span', { class: 'count' + (changed ? ' changed' : '') }, count));
const chip = (item, note, cls = '', attrs = null) => el(attrs ? 'button' : 'div', { class: `chip ${cls}`, ...(attrs ? { type: 'button', ...attrs } : {}) }, itemIcon(item), el('span', {}, el('b', {}, item), el('small', {}, note)));

// ── 朝の相談 ──
export function renderCouncil(a, m) {
  app = a;
  const mine = m.mine && m.mine.id !== sent ? m.mine : null;
  if (m.stage === 'plan') renderPlan(m, mine); else renderVote(m, mine);
}

// 案を作る
function renderPlan(m, mine) {
  const first = ui?.key !== `plan${m.day}`;
  const f = frame(`plan${m.day}`, `${m.day}日目の朝の相談`, '');
  if (first) {
    let id = 0;
    plan = { units: Object.entries(m.draft).flatMap(([from, items]) => items.map(item => ({ id: id++, item, from, who: from }))), sel: null, past: [] };
    const n = Object.values(m.today).reduce((x, y) => x + y, 0);
    fill(f.lead, '今日の分 ', el('b', {}, n), ' 個　全体の残り ', el('b', {}, m.total - m.done), ' 個　くじで配った表です。', app.seat && !m.crow ? '好きなだけ動かして、自分の案を作れます。' : 'みんなが案を考えています。');
    f.text = el('input', { type: 'text', maxLength: app.game.config.speech_max_chars, placeholder: 'この案にするわけ', 'aria-label': 'ひとこと' });
    f.head = el('div', { class: 'panel-head' }); f.hint = el('p', {}); f.moves = el('div', { class: 'moves' });
    f.go = btn('', () => submitPlan(), 'main'); f.undo = btn('1 つ戻す', () => { if (plan.past.length) { plan.units = plan.past.pop(); plan.sel = null; paint(); } }, 'plain');
    f.wait = el('p', { class: 'quiet push-down' }, 'ほかの人も、いま同時に考えています。案は全員そろってから見えます。');
    fill(f.panel, f.head, f.hint, f.moves, el('label', { class: 'word' }, 'ひとこと（なくてもよい）', f.text), f.go, f.undo, f.wait);
    fill(f.head, el('h3', {}, 'あなたの案'), f.n = el('span', { class: 'quiet' }), el('span', { class: 'timer left' }));
  }
  f.mine = mine; f.people = m.people;
  if (mine && f.asked !== mine.id) { f.asked = mine.id; app.play('turn'); }
  paint();
}
function paint() {
  if (!ui?.moves || drag) return;
  const { units, sel } = plan, edit = !!ui.mine, picked = edit && units.find(u => u.id === sel), moved = units.filter(u => u.who !== u.from);
  fill(ui.board, ...ui.people.map(n => {
    const mine = units.filter(u => u.who === n), base = units.filter(u => u.from === n).length;
    const chips = mine.map(u => { const cls = (u.who !== u.from ? 'moved' : '') + (u.id === sel ? ' sel' : ''), note = u.who !== u.from ? `${u.from}から` : place(u.item);
      return edit ? chip(u.item, note, cls + ' grab', { ...pressed(u.id === sel), onclick: () => { if (Date.now() < (plan.quiet || 0)) return; plan.sel = u.id === sel ? null : u.id; paint(); }, onpointerdown: e => grab(e, u.id) }) : chip(u.item, note, cls); });
    return row(n, chips, mine.length === base ? `${mine.length} 個` : `${base} → ${mine.length} 個`, { changed: mine.length !== base, extra: picked && picked.who !== n ? btn('ここへ移す', () => move(u => u.id === sel, n), 'main here') : null });
  }));
  const watching = !app.seat || app.crow || app.dead;
  ui.n.textContent = `変更 ${moved.length} 個`;
  ui.hint.textContent = watching ? 'みんなが分担の案を考えています。' : !edit ? (sent ? '案を出しました。ほかの人を待っています。' : 'もうすぐ始まります。') : picked ? `「${picked.item}」を、誰に任せるかを選んでください。` : '品をつかんで、任せたい人の段に置いてください。';
  fill(ui.moves, ...moved.map(u => el('p', {}, `${u.item}：${u.from} → ${u.who}`)));
  ui.go.textContent = moved.length ? 'この案を出す' : '今回は案を出さない'; ui.go.disabled = !edit; ui.undo.disabled = !edit || !plan.past.length; ui.text.disabled = !edit;
  ui.panel.classList.toggle('mine', edit); ui.wait.hidden = watching;
}
function move(which, to) {
  const u = plan.units.find(which);
  if (!u || u.who === to) return;
  plan.past.push(plan.units); plan.units = plan.units.map(x => x === u ? { ...x, who: to } : x); plan.sel = null; app.play('pick'); paint();
}
// つかんで運ぶ。少し動くまでは「押した」とみなし、押して選ぶ操作も残す
function grab(e, id) {
  if (e.button > 0 || drag) return;
  const box = e.currentTarget, x0 = e.clientX, y0 = e.clientY;
  drag = { id, on: false };
  const at = ev => document.elementsFromPoint(ev.clientX, ev.clientY).filter(x => !box.contains(x)).map(x => x.closest?.('[data-drop]')).find(Boolean);
  const mark = r => { for (const x of ui.board.querySelectorAll('.over')) if (x !== r) x.classList.remove('over'); r?.classList.add('over'); };
  const go = ev => {
    const dx = ev.clientX - x0, dy = ev.clientY - y0;
    if (!drag.on && Math.hypot(dx, dy) < 6) return;
    drag.on = true; box.classList.add('drag'); box.style.transform = `translate(${dx}px, ${dy}px)`; mark(at(ev));
    const pane = $('council'), r = pane.getBoundingClientRect(); if (ev.clientY > r.bottom - 40) pane.scrollTop += 8; else if (ev.clientY < r.top + 40) pane.scrollTop -= 8;
  };
  const end = ev => {
    box.removeEventListener('pointermove', go); box.removeEventListener('pointerup', end); box.removeEventListener('pointercancel', end);
    const was = drag.on, to = ev.type === 'pointerup' && was ? at(ev)?.dataset.drop : null;
    drag = null;
    if (!was) return;
    plan.quiet = Date.now() + 60;                                     // 離したときに出る click を、選ぶ操作と取り違えない
    if (to && ui.mine) move(u => u.id === id, to);
    paint();
  };
  try { box.setPointerCapture(e.pointerId); } catch { /* 取れなくても、離すまでは追える */ }
  box.addEventListener('pointermove', go); box.addEventListener('pointerup', end); box.addEventListener('pointercancel', end);
}
function submitPlan() {
  if (!ui.mine) return;
  app.send({ t: 'plan', ask: ui.mine.id, say: ui.text.value.trim(), moves: plan.units.filter(u => u.who !== u.from).map(u => ({ item: u.item, from: u.from, to: u.who })) });
  sent = ui.mine.id; ui.mine = null; plan.sel = null; app.play('vote'); paint();
}

// 案に投票する（決選投票も同じ画面）
function renderVote(m, mine) {
  const runoff = m.stage === 'runoff', cards = runoff ? m.cards.filter(c => m.tied.includes(c.key)) : m.cards;
  if (!cards.length) return;
  const key = `${m.stage}${m.day}`, first = ui?.key !== key;
  const f = frame(key, runoff ? '決選投票' : 'どの案にするか', runoff ? '1 位が同数でした。並んだ案だけで、もう一度投票します。' : '名前を押すと、その案に決まったときの割り振りが見えます。いちばん票の多い案に決まります。');
  if (first) { tab = cards[0].key; plan = null; }
  f.key = key;
  if (mine && f.asked !== mine.id) { f.asked = mine.id; app.play('turn'); }
  if (settled) f.lead.textContent = '割り振りが決まりました。名前を押すと、ほかの案も見られます。';
  const c = cards.find(x => x.key === tab) || cards[0], me = app.seat, base = m.draft, own = x => x.authors.includes(me);
  const nameOf = x => x.key === m.key ? 'くじのまま' : own(x) && x.authors.length === 1 ? 'あなたの案' : x.authors.join('・');
  const votes = {}; if (runoff && m.ballots[0]?.votes) for (const [who, to] of Object.entries(m.ballots[0].votes)) (votes[to] ||= []).push(who);
  const was = (base[me] || []).length;
  fill(f.tabs, ...cards.map(x => { const now = (x.table[me] || []).length;
    const sub = voted[key] === x.key ? '投票した' : runoff ? (votes[x.key] ? `${votes[x.key].length} 票：${votes[x.key].join('、')}` : '') : me in base ? `あなた ${now} 個` : `${x.moves.length} 個の変更`;
    return btn([x.authors[0] ? portrait(x.authors[0]) : el('span', { class: 'lot' }, 'くじ'), el('span', {}, el('b', {}, nameOf(x)), el('small', { class: !runoff && now !== was ? 'changed' : '' }, sub))], () => { tab = x.key; renderVote(app.council, app.council.mine && app.council.mine.id !== sent ? app.council.mine : null); }, 'plan-tab' + (voted[key] === x.key ? ' voted' : ''), pressed(x === c)); }));
  // 割り振りの全体。もらった品は「○○から」、渡した品は点線で「○○へ」
  const gave = {}, got = {}; for (const v of c.moves) { (gave[v.from] ||= []).push([v.item, v.to]); (got[v.to] ||= []).push([v.item, v.from]); }
  fill(f.board, ...m.people.map(n => {
    const plus = [...(got[n] || [])], now = c.table[n] || [], old = base[n] || [];
    const chips = now.map(item => { const i = plus.findIndex(p => p[0] === item); const from = i >= 0 ? plus.splice(i, 1)[0][1] : ''; return chip(item, from ? `${from}から` : place(item), from ? 'gain' : ''); });
    chips.sort((p, q) => p.classList.contains('gain') - q.classList.contains('gain'));
    chips.push(...(gave[n] || []).map(([item, to]) => chip(item, `${to}へ`, 'lost')));
    return row(n, chips, old.length === now.length ? `${now.length} 個` : `${old.length} → ${now.length} 個`, { changed: old.length !== now.length || !!gave[n] || !!got[n] });
  }));
  const now = (c.table[me] || []).length, can = mine && mine.options.includes(c.key);
  const vote = to => { app.send({ t: 'vote', ask: mine.id, target: to }); voted[key] = to; sent = mine.id; app.play('vote'); renderVote(app.council, null); };
  const watching = !me || app.crow || app.dead;
  if (!f.panel.firstChild) f.panel.append(f.box = el('div', { class: 'panel-body' }), f.time = el('span', { class: 'timer left' }));
  fill(f.box, el('div', { class: 'panel-head' }, el('h3', {}, c.key === m.key ? 'くじの表のまま' : own(c) && c.authors.length === 1 ? 'あなたの案' : `${c.authors.join('・')}の案`)),
    ...c.authors.filter(n => c.says[n]).map(n => el('div', { class: 'speech' }, portrait(n), el('p', {}, c.says[n]))),
    el('div', {}, el('p', { class: 'quiet' }, 'くじの表から変えたところ'), el('div', { class: 'moves' }, c.moves.length ? c.moves.map(v => el('p', {}, `${v.item}：${v.from} → ${v.to}`)) : el('p', {}, 'なし'))),
    me in base ? el('p', {}, 'あなたの分：', el('b', { class: now !== was ? 'changed' : '' }, now === was ? `${now} 個のまま` : `${was} 個 → ${now} 個`)) : null,
    settled ? [el('p', { class: 'key' }, c.key === settled.key ? 'この割り振りに決まりました。' : '選ばれなかった案です。'), btn('昼へ', settled.close, 'main')] : watching ? el('p', { class: 'quiet' }, 'みんなが投票しています。') : !mine ? el('p', {}, voted[key] === undefined ? 'もうすぐ始まります。' : '投票しました。ほかの人を待っています。')
      : [btn(can ? 'この案に投票する' : '自分の案には入れられません', () => vote(c.key), 'main', { disabled: !can }), btn('棄権する', () => vote(''), 'plain')],
    !settled && el('p', { class: 'quiet push-down' }, runoff ? '決選投票は 1 回だけです。また同数なら、並んだ案の中からくじで決めます。' : '誰も投票しなければ、くじの表のままになります。誰がどの案に入れたかは、全員そろってから見えます。'));
  f.panel.classList.toggle('mine', !!mine); f.time.hidden = !mine;
}

// 決まった分担を知らせる。「割り振りを見る」を押すと、幕を外して、決まった案の表を見せる
export function decidedCard(a, m, close) {
  app = a;
  const mine = m.table[m.seat], n = m.ballots.at(-1);
  const look = () => { settled = { key: app.council.cards.find(c => JSON.stringify(c.table) === JSON.stringify(m.table))?.key, close }; tab = settled.key || tab; uncover(); renderVote(app.council, null); };
  return el('div', { class: 'card decided' }, m.by[0] && portrait(m.by[0]), el('h2', {}, m.by.length ? `${m.by.join('・')}の案に決まった` : 'くじの表のままに決まった'),
    el('p', {}, { vote: '', runoff: '決選投票で決まりました。', lot: '決選投票でも同数だったので、くじで決めました。', draft: m.ballots.length ? '誰も投票しませんでした。' : '案を出した人がいませんでした。' }[m.how]),
    mine && el('p', { class: 'key' }, `あなたの今日の分担：${textOf(counts(mine)) || 'なし（残っている品を、朝から手伝えます）'}`),
    n && ballotBox(n, { '初期案': 'くじの表' }), el('div', { class: 'row' }, btn('昼へ', close, 'main'), n && ui?.box && btn('割り振りを見る', look, 'plain')));
}

// ── 日没の申告 ──
export function renderReport(a, m) {
  app = a;
  const key = `report${m.no}`, first = ui?.key !== key, mine = m.mine && m.mine.id !== sent ? m.mine : null;
  const f = frame(key, '今日やったことを申告する', '全員が同時に書き、そろってから見せ合います。');
  const watching = !app.seat || app.crow || app.dead;
  if (first) {
    did = { ...m.actual };
    f.text = el('textarea', { maxLength: app.game.config.speech_max_chars, placeholder: 'どこで何をしたか、誰を見たか など', 'aria-label': 'ひとこと' });
    f.said = el('span', {}); f.go = btn('これで申告する', () => { if (!f.mine) return; app.send({ t: 'report', ask: f.mine.id, did: Object.fromEntries(Object.entries(did).filter(([, n]) => n > 0)), text: f.text.value.trim() }); sent = f.mine.id; f.mine = null; app.play('vote'); paintReport(m); }, 'main');
    f.state = el('p', { class: 'quiet' });
    fill(f.panel, el('div', { class: 'panel-head' }, el('h3', {}, 'みんなに見せる申告'), el('span', { class: 'timer left' })),
      ...(watching ? [] : [el('div', { class: 'speech' }, portrait(app.seat), el('p', {}, el('b', {}, app.seat), el('br'), f.said)),
        el('p', { class: 'quiet' }, 'はじめは、実際に運んだ数が入っています。「実際に運んだ」の数は、あなたにしか見えません。'),
        el('label', { class: 'word' }, 'ひとこと（あなたの最初の発言になります）', f.text), el('div', { class: 'row' }, btn('記録から下書き', () => app.send({ t: 'draft' }), 'plain', { title: '自分の記録にある事実だけで、話す文を作ります' })), f.go]), f.state,
      ...(m.record.length ? [el('details', { class: 'mini-record' }, el('summary', {}, '今日の自分の記録'), m.record.map(([, clock, text]) => el('p', {}, el('time', {}, clock), el('span', {}, text))))] : []),
      el('p', { class: 'quiet push-down' }, '申告が正しいかどうかは、誰にも知らされません。品ごとの合計だけを、帳簿と並べて見せます。'));
  }
  f.mine = mine;
  if (mine && f.asked !== mine.id) { f.asked = mine.id; app.play('turn'); }
  paintReport(m);
}
function paintReport(m) {
  const f = ui, edit = !!f.mine, share = counts(m.allotted), watching = !app.seat || app.crow || app.dead;
  const order = Object.keys(m.today).sort((x, y) => ((m.actual[y] || 0) + (share[y] || 0) > 0) - ((m.actual[x] || 0) + (share[x] || 0) > 0));
  const add = (x, k) => { did[x] = Math.max(0, Math.min(m.today[x], (did[x] || 0) + k)); app.play('pick'); paintReport(m); };
  fill(f.board, ...order.map(x => { const n = did[x] || 0, real = m.actual[x] || 0;
    return el('div', { class: 'brow item' + (n !== real ? ' off' : '') + (n || share[x] ? ' me' : ''), 'data-item': x }, itemIcon(x), el('span', { class: 'what' }, el('b', {}, x), el('small', {}, route(x))),
      watching ? el('span', { class: 'quiet' }, `今日のリスト ${m.today[x]}`) : [el('span', { class: 'num' }, '朝の分担 ', el('b', {}, share[x] || 0)), el('span', { class: 'num' }, '実際に運んだ ', el('b', {}, real)),
        el('span', { class: 'stepper' }, btn('−', () => add(x, -1), '', { 'aria-label': `${x}の申告を減らす`, disabled: !edit || n <= 0 }), el('b', { class: n ? 'some' : '' }, n), btn('＋', () => add(x, 1), '', { 'aria-label': `${x}の申告を増やす`, disabled: !edit || n >= m.today[x] }))]); }));
  f.said.textContent = textOf(did) || '何も運んでいない'; f.go.disabled = !edit; f.text.disabled = !edit;
  f.state.textContent = watching ? 'みんなが、今日運んだ数を書いています。' : edit ? '' : sent ? '申告しました。ほかの人を待っています。' : 'もうすぐ始まります。';
  f.panel.classList.toggle('mine', edit);
}

// ── 寄り合いの表：朝の分担・本人の申告・帳簿の数 ──
export function workTable(a, rows, reporting) {
  app = a;
  const who = list => Object.keys(list).length === 0 ? el('span', { class: 'quiet' }, 'なし') : Object.entries(list).map(([n, k]) => el('span', { class: 'by' + (n === app.seat ? ' self' : '') }, portrait(n), `${n} ${k}`));
  return el('div', { class: 'worktable', role: 'table', 'aria-label': '今日の仕事' }, el('div', { class: 'wrow head', role: 'row' }, ['品', '朝の分担', ...(reporting ? ['本人の申告'] : []), '帳簿の数'].map(t => el('span', { role: 'columnheader' }, t))),
    rows.map(r => {
      const said = Object.values(r.did).reduce((x, y) => x + y, 0), odd = reporting && r.got !== null && said > r.got, extra = reporting && r.got !== null ? r.got - said : 0;
      const note = r.got === null ? '' : odd ? `申告は ${said}。${said - r.got} つ多い` : extra > 0 ? `申告より ${extra} つ多い` : r.got >= r.need ? 'そろった' : `${r.need - r.got} つ残った`;
      return el('div', { class: 'wrow' + (odd ? ' odd' : extra > 0 ? ' extra' : ''), role: 'row' }, el('span', { class: 'what', role: 'cell' }, itemIcon(r.item), el('span', {}, el('b', {}, r.item), el('small', {}, route(r.item)))),
        el('span', { class: 'plan', role: 'cell' }, Object.keys(r.plan).length ? Object.entries(r.plan).map(([n, k]) => el('span', { class: n === app.seat ? 'self' : '' }, `${n} ${k}`)) : el('span', { class: 'quiet' }, 'なし')), reporting && el('span', { class: 'bys', role: 'cell' }, who(r.did)),
        el('span', { class: 'got', role: 'cell' }, r.got === null ? el('span', { class: 'quiet' }, '（帳簿なし）') : el('span', { class: 'pips', role: 'img', 'aria-label': `${r.need} つのうち ${r.got} つ` }, Array.from({ length: r.need }, (_, i) => el('i', { class: i < r.got ? 'on' : '' }))), el('small', {}, note)));
    }));
}
