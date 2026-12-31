// 冬ごもりの村：画面の全体。サーバーから届いた言葉を、待合・村・寄り合い・結果に振り分ける
import { connect } from './net.js';
import { World } from './world.js';
import { Scene } from './scene.js';
import { play, sound } from './sound.js';
import { $, el, btn, fill, pressed, portrait, wolfPicture, crowPicture, itemIcon, banner, toast, cover, uncover, sheet, clockText, ballotBox, ROLE } from './ui.js';
import { renderLobby } from './lobby.js';
import { openMeeting, renderMeeting, setTimer, setDraft, showTable } from './meeting.js';
import { openCouncil, renderCouncil, renderReport, decidedCard, setCouncilTimer, setReportDraft } from './council.js';
import { renderOver } from './over.js';
import { Replay } from './replay.js';

const app = window.fuyu = {
  screen: 'loading', info: null, lobby: null, game: null, seat: '', meeting: null, council: null, snap: null, chores: [], progress: null, dead: false, over: null, others: 'ボット', play,
  send: m => app.net.send(m),
  quit() {
    if (app.screen === 'replay') { app.replay = null; app.scene.reset(); show(app.over ? 'over' : 'lobby'); return; }
    const c = cover(el('div', { class: 'card' }, el('h2', {}, 'やめますか'), el('p', {}, app.seat ? '席はボットが引き継ぎます。ひとりで遊んでいるときは、試合が終わります。' : '試合を見るのをやめて、待合に戻ります。'),
      el('div', { class: 'row' }, btn('待合に戻る', () => { uncover(); app.send({ t: 'quit' }); }, 'main'), btn('続ける', uncover))));
    c.querySelector('button').focus();
  },
};
const scene = app.scene = new Scene($('view'));
const keys = new Set();
let sent = '', sentAt = 0, stick = null, seenEvidence = 0, sawKill = -1e9, dawn = null;

function show(name) {
  app.screen = name; document.body.dataset.screen = name;
  if (name === 'lobby') { scene.reset(); scene.mode = 'title'; }
  if (name !== 'play') { $('saybar').hidden = true; stick = null; $('stick').hidden = true; }
  const wide = innerWidth > 900;                       // 一覧に隠れない所に村を置く
  scene.pads = !wide ? { top: name === 'play' && innerHeight > innerWidth ? 110 : 0, right: 0, bottom: 0, left: 0 } : name === 'replay' ? { top: 0, right: Math.min(380, innerWidth * .38) + 20, bottom: 80, left: 284 } : { top: 0, right: 0, bottom: 0, left: name === 'watch' ? 284 : 0 };
}

// ── 届いた言葉 ──
const on = {
  static(m) { app.info = m; app.world = new World(m.map); scene.setWorld(app.world); drawMini(); app.others = m.others || 'ボット'; openMeeting(); },
  lobby(m) {
    app.lobby = m;
    if (app.screen === 'loading' || app.screen === 'lobby') { if (app.screen === 'loading') show('lobby'); renderLobby(app); }
    if (app.screen === 'replay' && !app.replay) show('lobby');
  },
  error(m) { toast(m.text, true, 5000); },
  game(m) {
    app.game = m; app.seat = m.seat; app.over = null; app.meeting = app.council = null; app.dead = app.crow = app.auto = false; app.snap = null; seenEvidence = 0; dawn = null; app.replay = null; app.warned = app.day = app.closed = 0;
    scene.reset(); scene.cfg = m.config; scene.sight = m.sight || 5; scene.mates = m.mates || []; scene.roles = m.roles || {}; scene.zoom = 1;
    for (const id of ['chores', 'notes', 'feed', 'roster', 'speed', 'player', 'acts']) $(id).replaceChildren();
    $('mini').hidden = !!m.watch; $('btn-pause').textContent = '一時停止'; app.paused = false;
    if (m.watch) { show('watch'); app.roster(m.players, m.roles, {}); speeds(1); }
    else {
      show('play'); actions();
      const wolf = m.role === 'wolf';
      if (m.back) { uncover(); toast(`${m.seat}の席に戻りました。あなたは${ROLE[m.role]}です`, false, 5000); return; }
      cover(el('div', { class: 'card' }, wolf ? wolfPicture() : portrait(m.seat), el('p', {}, `${m.seat}、あなたは`), el('h2', { class: wolf ? 'wolfish' : '' }, ROLE[m.role]),
        el('p', {}, wolf ? `${m.mates.length ? `仲間は${m.mates.join('と')}` : '仲間はいない'}。${m.config.shared_work ? '村人に混ざって仕事をしながら、' : '村人のふりをしながら、'}${m.config.beast_form ? '狼になって村人を襲う。' : '人目のない所で村人を襲う。襲うところを見られると、正体が知られる。'}` : m.config.shared_work ? '村の仕事を分け合って運びながら、村にまぎれた人狼を見つける。' : '支度の品を運びながら、村にまぎれた人狼を見つける。'),
        btn(m.config.shared_work && m.config.plan ? '朝の相談へ' : '村へ出る', () => { uncover(); app.send({ t: 'skip' }); }, 'main'))).className = wolf ? 'cover red' : 'cover';
    }
  },
  snap(s) {
    if (app.screen !== 'play') { uncoverClosing(); show('play'); }
    if (!app.snap || app.snap.day !== s.day) newDay(s.day);
    app.snap = s; scene.snap(s, app.seat); app.clock(s.day, s.min, s.left);
    $('place').textContent = s.me.crow && app.game.config.crow_caw ? `${s.place}・${areaOf(s.place)}` : s.place;
    if (!!s.me.crow !== app.crow) becomeCrow(s);
    if (app.crow && !!s.me.auto !== app.auto) { app.auto = !!s.me.auto; if (app.auto && app.game.role !== 'wolf') toast('手が止まっているので、仕事を自動で進めます。動かせば、すぐ自分で操作できます', false, 5000); }
    if (s.me.ev > seenEvidence && app.game.role !== 'wolf' && performance.now() - sawKill > 1000) { toast(`${s.b.length ? '亡骸を見つけた' : '狼を見た'}。${later()}`, true, 5200); }
    seenEvidence = s.me.ev;
    scene.bells = app.game.config.day_bell && s.me.ev > 0 && app.game.role !== 'wolf';
    if (s.left <= 20 && app.warned !== s.day) { app.warned = s.day; toast(s.near.caw ? 'もうすぐ日が沈む。鳴けるのは、日が沈むまで' : 'もうすぐ日が沈む。沈めば寄り合いになる'); }
    updateActions(s); marks();
  },
  frame(f) {
    if (app.screen !== 'watch') { uncoverClosing(); show('watch'); scene.targets = []; scene.bells = false; actions(); speeds(app.speed || 1); $('mini').hidden = true; for (const id of ['chores', 'notes']) $(id).replaceChildren(); }
    if (app.day !== f.day) newDay(f.day);
    scene.frame(f, app.game.players); app.clock(f.day, f.min, f.left); $('place').textContent = `${app.game.config.shared_work ? '仕事' : '支度'} ${f.done}／${f.total}`;
    const dead = {}; app.game.players.forEach((n, i) => { if (!f.p[i][3]) dead[n] = '死亡'; });
    const key = Object.keys(dead).join() + scene.follow; if (key !== app.deadKey) { app.deadKey = key; app.roster(app.game.players, scene.roles, dead); }
  },
  roles(m) { scene.roles = m.roles; app.deadKey = ''; },
  prints(m) { scene.prints = m.p; },
  chores(m) { app.chores = m.list; app.progress = m.progress; app.help = !!m.help; app.today = m.today || []; renderChores(); marks(); },
  filled(m) { const w = scene.me; play('drop'); if (m.held && w) scene.float(w.x, w.y, `${m.item}はもうそろった！`, '#ffe08a'); toast(m.held ? `${m.item}はもうそろった！　運んでいた分は要らなくなった` : `${m.item}はもうそろった！　あなたの${m.item}の分担は終わり`, false, 4200); },
  discard(m) { if (app.screen === 'watch') return feed(`${m.who}が${m.item}を破棄した`, true); if (m.you) { play('pick'); if (scene.me) scene.float(scene.me.x, scene.me.y, `${m.item}を破棄した`, '#ffb3a3'); } else toast(`${m.who}が${m.item}を捨てた`, true, 4200); },
  notes(m) { $('notes').replaceChildren(...m.rows.map(([t, text, kind]) => el('p', { class: ['body', 'beast', 'change', 'kill', 'paw'].includes(kind) ? 'hot' : '' }, el('time', {}, t), el('span', {}, text)))); },
  talk(m) {
    scene.say(m.who, m.text, m.x, m.y); play('talk');
    if (app.screen === 'watch') feed(`${m.who}「${m.text}」`); else if (m.x === undefined) toast(`姿は見えないが、${m.who}の声がする「${m.text}」`);
  },
  chore(m) {
    if (app.screen === 'watch') { if (m.kind === 'drop') feed(`${m.who}が${m.item}を納めた`); return; }
    play(m.kind); if (scene.me) scene.float(scene.me.x, scene.me.y, m.kind === 'pick' ? `${m.item}を手に入れた` : `${m.item}を納めた`, '#ffe08a');
  },
  kill(m) {
    play('kill'); scene.flash = m.you || m.mine ? 1 : .6; scene.slash(m.x, m.y);
    if (m.you) {
      app.dead = !m.crow; keys.clear();
      cover(el('div', { class: 'card' }, m.crow ? crowPicture() : wolfPicture(), el('h2', {}, m.by ? `${m.by}に襲われた` : '襲われた'),
        el('p', {}, m.crow ? 'あなたの冬は、ここで終わった。このあとは、カラスになって村に残る。生きている人からは見えず、話もできないが、' + (app.game.config.shared_work ? '残っている品を、誰の分でも運べる。' : '残った支度は続けられる。') : 'あなたの冬は、ここで終わった。このあとは、全員の正体を知ったうえで見届ける。'),
        m.caller && el('p', { class: 'key' }, `あなたは、最初に死んだ村人。${app.game.config.caw_same_day ? '' : '次の朝から、'}1 日に 1 回だけ、鳴いて知らせることができる。`),
        btn(m.crow ? '飛び立つ' : '見届ける', uncover, 'main'))).className = 'cover red';
    } else if (app.screen === 'watch') feed(`${m.victim}が襲われた`, true); else { sawKill = performance.now(); toast(m.mine ? `${m.victim}を襲った` : m.by ? `${m.by}が${m.victim}を襲った！${app.game.role === 'wolf' ? '' : ` ${later()}`}` : `${m.victim}が狼に襲われた`, true, 5000); }
  },
  caw(m) {
    if (app.screen === 'watch') { feed(`${m.who}のカラスが${m.place}で鳴いた${m.mimic ? '（鳴きまね）' : ''}`, true); play('caw'); return; }
    play('caw'); scene.float(scene.me.x, scene.me.y, 'カァ', '#ffe08a'); toast(`${m.area}のほうで鳴いた。日が沈んだら、「${m.band}」のこととして伝わる${m.mimic ? '（ほんものの代わりに）' : ''}`, true, 6000);
  },
  dawn(m) { dawn = m; },
  meeting_open(m) { if (m.reason === 'bell') { play('bell'); scene.ring = 1; } else play('dusk'); uncover(); },
  meeting(m) {
    app.meeting = m;
    if (m.stage === 'report') { if (app.screen !== 'council') { openCouncil(app); show('council'); } renderReport(app, m); return; }
    if (app.screen !== 'meeting') { const table = m.table.length > 0; openMeeting(table); show('meeting'); if (table && m.lines.length < 2 + m.alive.length) showTable(app, m); }
    renderMeeting(app, m);
  },
  council(m) { uncoverClosing(); app.council = m; if (app.screen !== 'council') { openCouncil(app); show('council'); } renderCouncil(app, m); },
  decided(m) { if (app.screen !== 'council') show('council'); app.closed = m.day; cover(decidedCard(app, m, () => app.send({ t: 'skip' }))); play('vote'); },
  left(m) { (app.screen === 'council' ? setCouncilTimer : setTimer)(m.sec); },
  draft(m) { (app.screen === 'council' ? setReportDraft : setDraft)(m.text); },
  closing(m) {
    if (app.screen !== 'meeting') show('meeting');
    app.closed = m.no;
    const c = cover(el('div', { class: 'card' }, m.exiled ? portrait(m.exiled) : null, el('h2', { class: m.role === 'wolf' ? 'wolfish' : '' }, m.exiled ? (m.you ? 'あなたは追放された' : `${m.exiled}は村を追われた`) : '誰も追放されなかった'),
      m.exiled && el('p', {}, m.role ? `${m.exiled}は、${ROLE[m.role]}だった。` : '人狼だったのかどうかは、分からない。'),
      m.you && m.crow && !m.over && el('p', { class: 'key' }, app.game.role === 'wolf' ? `次の朝から、カラスになって村に残る。${m.mimic ? '1 試合に 1 回だけ、鳴きまねができる。' : ''}` : app.game.config.shared_work ? '次の朝から、カラスになって村に残り、残っている品を運べる。' : '次の朝から、カラスになって村に残り、残った支度を続ける。'), ballotBox(m.ballots.at(-1)), btn(m.over ? '結果を見る' : '次の朝へ', () => app.send({ t: 'skip' }), 'main')));
    c.className = 'cover'; play(m.role === 'wolf' ? 'win' : 'vote');
  },
  paused(m) { app.paused = m.on; $('btn-pause').textContent = m.on ? '再開する' : '一時停止'; if (m.on) { const c = cover(el('div', { class: 'card' }, el('h2', {}, '一時停止'), btn('再開する', () => { uncover(); app.send({ t: 'pause', on: false }); }, 'main'))); c.querySelector('button').focus(); } },
  home() { uncover(); app.game = null; app.meeting = app.council = null; app.over = null; app.seat = ''; show('lobby'); if (app.lobby) renderLobby(app); },
  over(m) {
    app.over = m;
    const go = () => { uncover(); if (app.over !== m) return; show('over'); renderOver(app, m); const me = m.players.find(p => p.name === app.seat); play(!me || me.role === m.winner ? 'win' : 'lose'); };
    app.dead && !$('cover').hidden ? setTimeout(go, 2600) : go();
  },
};
function newDay(day) {
  app.day = day; uncoverClosing();
  const got = dawn?.handed?.length ? `欠けた人の支度を引き継いだ：${dawn.handed.join('、')}` : '';
  if (day > 1) banner(`${day}日目の朝`, got, got ? 4200 : 2600);
  app.meeting = app.council = null;
}
// 死んだあと、カラスとして動きはじめる
function becomeCrow(s) {
  app.crow = !!s.me.crow; if (!app.crow) return;
  scene.sight = app.game.config.sight_villager; scene.bells = null; $('saybar').hidden = true;
  actions(); renderChores(); marks();
}
const areaOf = place => Object.keys(app.world.areas).find(a => app.world.areas[a].includes(place)) || '';
const uncoverClosing = () => { if (app.closed) { app.closed = 0; uncover(); } };

// ── 村の画面 ──
app.clock = (day, min, left) => {
  $('day').textContent = `${day}日目`; $('time').textContent = clockText(min) + (left !== null && left <= 20 ? `　あと ${Math.ceil(left)} 秒` : '');
  $('clock').style.setProperty('--sun', `${(min - 480) / 480 * 180}deg`); $('hud').classList.toggle('dusk', left !== null && left <= 20);
};
function renderChores() {
  const w = app.game.role === 'wolf', K = app.info.chores, S = app.world.spots;
  if (app.game.config.shared_work && !(app.crow && w)) return renderWork();
  if (app.crow && w) { $('chores').replaceChildren(el('h2', {}, 'カラス'), el('p', { class: 'quiet' }, `追放された人狼は、${app.game.config.shared_work ? '品を運べない' : '支度をしない'}。${app.snap?.me.voice ? '鳴きまねで、村を惑わせることができる。' : '村の様子を、空から見ていられる。'}`)); return; }
  $('chores').replaceChildren(el('h2', {}, el('span', {}, w ? '支度（ふり）' : '支度'), app.progress && el('span', {}, `村全体 ${app.progress[0]}／${app.progress[1]}`)),
    app.progress && el('div', { class: 'bar', title: '前の寄り合いで知らされた、村全体の進み' }, el('i', { style: `width:${app.progress[0] / app.progress[1] * 100}%` })),
    ...[...app.chores].sort((a, b) => ORDER[a.stage] - ORDER[b.stage]).map(c => { const k = K[c.item], a = S[k.src], b = S[k.dst];
      return el('div', { class: 'chore' + (c.stage === 'done' ? ' done' : '') }, itemIcon(c.item), el('div', {}, c.stage === 'carrying' ? ['運ぶ：', el('em', {}, `${b.place}の${b.label}`)] : c.stage === 'done' ? `${c.item}　済み` : [el('em', {}, `${a.place}の${a.label}`), 'で', c.item],
        c.stage !== 'done' && el('small', {}, c.stage === 'carrying' ? `${c.item}を手に持っている` : `そのあと ${b.place}の${b.label}へ`, c.from && `（${c.from}の残り）`))); }));
}
const ORDER = { carrying: 0, todo: 1, done: 2, filled: 2 };
const many = c => c.n > 1 ? ` ×${c.n}` : '';
// 村全体の仕事：自分の分担と、終わったあとに手伝える品
function renderWork() {
  const K = app.info.chores, S = app.world.spots, over = c => c.stage === 'done' || c.stage === 'filled';
  const same = new Map();                              // 同じ品で同じ様子の分担は、1 行にまとめて数を出す
  for (const c of [...app.chores].filter(c => !app.crow || c.stage === 'carrying').sort((a, b) => ORDER[a.stage] - ORDER[b.stage])) { const k = c.item + c.stage; same.has(k) ? same.get(k).n++ : same.set(k, { ...c, n: 1 }); }
  const rows = [...same.values()].map(c => { const k = K[c.item], a = S[k.src], b = S[k.dst];
    return el('div', { class: 'chore' + (over(c) ? ' done' : '') }, itemIcon(c.item), el('div', {}, c.stage === 'carrying' ? ['運ぶ：', el('em', {}, `${b.place}の${b.label}`)] : c.stage === 'done' ? `${c.item}${many(c)}　納めた` : c.stage === 'filled' ? `${c.item}${many(c)}　もうそろった` : [el('em', {}, `${a.place}の${a.label}`), 'で', c.item, c.n > 1 && el('b', { class: 'many' }, many(c))],
      !over(c) && el('small', {}, c.stage === 'carrying' ? `${c.item}を手に持っている${c.help ? '（手伝い）' : ''}` : `そのあと ${b.place}の${b.label}へ`))); });
  const rest = app.today.filter(([, , left]) => left !== 0);
  const help = app.help ? el('div', { class: 'helping' }, el('p', {}, app.crow ? '残っている品を、誰の分でも運べる' : app.chores.length ? '自分の分は終わり。残っている品を手伝える' : '今日の分担はない。残っている品を手伝える'),
    el('div', { class: 'stock' }, app.today.map(([x, , left]) => el('span', { class: left === 0 ? 'gone' : '', title: `${S[K[x].src].place} → ${S[K[x].dst].place}` }, itemIcon(x), x, el('b', {}, left === null ? '？' : left === 0 ? 'なし' : `あと ${left}`)))), el('small', {}, rest.length ? '残りの数は、置き場所へ行くと分かる' : '今日の分は、全部そろった')) : null;
  fill($('chores'), el('h2', {}, el('span', {}, app.crow ? 'カラス' : '今日の分担'), app.progress && el('span', {}, `村全体 ${app.progress[0]}／${app.progress[1]}`)),
    app.progress && el('div', { class: 'bar', title: '前の日没に知らされた、村全体の進み' }, el('i', { style: `width:${app.progress[0] / app.progress[1] * 100}%` })), ...rows, help);
}
function marks() {
  const K = app.info.chores, carry = app.chores.find(c => c.stage === 'carrying');
  const left = app.snap?.near.left || {}; scene.left = Object.fromEntries(Object.entries(left).map(([x, n]) => [K[x].src, n]));
  scene.targets = app.crow && app.game.role === 'wolf' ? [] : carry ? [{ spot: K[carry.item].dst, item: carry.item }] : app.help ? app.today.filter(([, , n]) => n !== 0).map(([x]) => ({ spot: K[x].src, item: x })) : app.chores.filter(c => c.stage === 'todo').map(c => ({ spot: K[c.item].src, item: c.item }));
}
const A = {};
function actions() {
  const box = $('acts'); box.replaceChildren();
  for (const k of Object.keys(A)) delete A[k];
  if (app.dead || !app.seat || app.screen === 'watch') return;
  const c = app.game.config;
  const add = (id, key, label, run, cls = '') => { const t = el('span', {}, label), f = el('i', { class: 'fill' }); A[id] = { b: btn([f, t, el('kbd', {}, key)], run, 'act ' + cls, { disabled: true }), t, f }; box.append(A[id].b); };
  if (app.crow) {
    if (app.game.role !== 'wolf') { add('work', 'E', '作業', () => act('work')); if (c.shared_work) add('discard', 'Q', '破棄する', () => act('discard')); }
    if (app.snap?.me.voice) add('caw', 'Space', '鳴く', () => act('caw'), 'red');
    return;
  }
  if (app.game.role === 'wolf') { add('attack', 'Space', '襲う', () => act('attack'), 'red'); if (app.game.config.beast_form) add('change', 'F', '狼になる', () => act('change'), 'red'); }
  add('work', 'E', '作業', () => act('work')); if (c.shared_work) add('discard', 'Q', '破棄する', () => act('discard')); if (app.game.config.day_bell) add('ring', 'R', '鐘', () => act('ring'), 'red');
  if (app.game.config.field_talk) { add('talk', 'T', '話す', talk); A.talk.b.disabled = false; }
}
const setAct = (id, onNow, label, k = 0, enabled = onNow) => { const a = A[id]; if (!a) return; a.b.classList.toggle('on', onNow); a.b.disabled = !enabled; if (a.t.textContent !== label) a.t.textContent = label; a.f.style.setProperty('--k', `${k * 100}%`); };
function updateActions(s) {
  const n = s.near, m = s.me, w = m.work;
  setAct('work', !!n.work && !w, w && w[0] !== 'ring' ? '作業中' : n.work ? n.work.label : '作業', w && w[0] !== 'ring' ? w[1] : 0);
  A.work?.b.classList.toggle('busy', !!w);
  if (A.discard) { setAct('discard', false, m.carry ? `${m.carry}を破棄する` : '破棄する', 0, !!n.discard); A.discard.b.hidden = !n.discard; }
  setAct('ring', !!n.ring && !w, w?.[0] === 'ring' ? '鳴らしている' : n.ring === false ? '鳴らす理由がない' : '鐘を鳴らす', w?.[0] === 'ring' ? w[1] : 0);
  if (A.ring) A.ring.b.hidden = n.ring === undefined && !(w?.[0] === 'ring');
  if (app.crow) {
    const mimic = m.voice === 'mimic';
    if (A.caw) setAct('caw', !!n.caw, n.caw ? `${areaOf(s.place)}のほうで${mimic ? '鳴きまねをする' : '鳴く'}` : mimic ? (m.spent ? '鳴きまねは、もう使った' : '鳴きまね') : m.tomorrow ? '鳴けるのは、次の朝から' : '今日はもう鳴いた');
    return;
  }
  if (app.game.role === 'wolf') {
    const c = app.game.config;
    if (m.full && m.form === 'human') { setAct('attack', false, '今日はもう襲えない'); setAct('change', false, '今日はもう変われない'); return; }
    if (!c.beast_form) { const wait = m.cd > 0; setAct('attack', !!n.prey, wait ? `襲えるまで ${Math.ceil(m.cd)}` : n.prey ? `${n.prey}を襲う` : '襲う', wait ? m.cd / c.cooldown_seconds : 0); return; }
    setAct('attack', !!n.prey, n.prey ? `${n.prey}を襲う` : '襲う'); A.attack.b.hidden = m.form !== 'beast';
    if (m.form === 'beast') setAct('change', false, `人に戻る（${Math.ceil(m.fl)}）`, m.fl / c.beast_seconds, true);
    else if (m.form !== 'human') setAct('change', false, '変わっている');
    else if (m.cd > 0) setAct('change', false, `狼になるまで ${Math.ceil(m.cd)}`, m.cd / c.cooldown_seconds);
    else setAct('change', true, '狼になる');
  }
}
const later = () => app.game.config.day_bell ? '鐘を鳴らせば全員が集まる' : '日が沈んだら、寄り合いで話せる';      // 亡骸や襲撃を見た人へ
function act(a) { if (app.screen !== 'play' || app.dead) return; if (a === 'change') play('change'); app.send({ t: 'act', act: a }); }
function talk() { if (app.screen !== 'play' || !app.game.config.field_talk || app.dead || app.crow) return; keys.clear(); $('saybar').hidden = false; $('say').focus(); }
$('saybar').addEventListener('submit', e => { e.preventDefault(); const v = $('say').value.trim(); if (v) app.send({ t: 'say', text: v }); $('say').value = ''; $('saybar').hidden = true; $('say').blur(); });
$('say').addEventListener('keydown', e => { if (e.key === 'Escape') { $('saybar').hidden = true; e.target.blur(); } });

// ── 観戦 ──
app.roster = (names, roles, dead) => {
  $('roster').replaceChildren(...names.map(n => el('button', { type: 'button', class: dead[n] ? 'gone' : '', ...pressed(scene.follow === n), onclick: () => { scene.follow = scene.follow === n ? '' : n; scene.pan = null; scene.zoom = 1; app.roster(names, roles, dead); } },
    portrait(n), el('span', { class: roles[n] === 'wolf' ? 'wolfish' : '' }, n), el('span', { class: 'quiet' }, dead[n] || ROLE[roles[n]]))));
};
function speeds(v) { app.speed = v; $('speed').replaceChildren('早さ', ...[1, 2, 4, 8].map(k => btn(`${k}倍`, () => { app.send({ t: 'speed', speed: k }); speeds(k); }, '', pressed(k === v)))); }
function feed(text, hot) { const f = $('feed'); f.append(el('p', { class: 'ev' + (hot ? ' hot' : '') }, el('time', {}, $('time').textContent.slice(0, 5)), el('span', {}, text))); while (f.children.length > 40) f.firstChild.remove(); f.scrollTop = f.scrollHeight; }
app.openRuns = async () => {
  try {
    const list = await (await fetch('/api/runs')).json();
    sheet('記録を見る', list.length ? el('div', { class: 'runs' }, list.map(r => btn([el('span', {}, r.name), el('span', { class: 'quiet' }, `${r.winner ? `${ROLE[r.winner]}の勝ち` : '勝者なし'}・${r.days} 日・寄り合い ${r.meetings} 回`)], () => app.openReplay(r.name), ''))) : el('p', {}, 'まだ記録がありません。試合を 1 つ終えると、ここに並びます。'));
  } catch (e) { toast(`記録の一覧を読めませんでした（${e.message}）`, true); }
};
app.openReplay = async run => {
  const r = new Replay(app);
  try { await r.load(run); } catch (e) { return toast(e.message, true, 5000); }
  uncover(); scene.reset(); scene.cfg = r.meta.config; scene.roles = r.meta.roles; scene.zoom = 1; scene.pan = null;
  for (const id of ['chores', 'notes', 'speed', 'acts']) $(id).replaceChildren();
  $('place').textContent = ''; $('hud').classList.remove('dusk'); show('replay'); app.replay = r;
};

// ── 地図 ──
function drawMini() {
  const src = scene.map.canvas, w = app.world;
  app.miniBase = document.createElement('canvas'); app.miniBase.width = 760; app.miniBase.height = Math.round(760 * w.h / w.w);
  const c = app.miniBase.getContext('2d'); c.imageSmoothingQuality = 'high'; c.drawImage(src, 0, 0, app.miniBase.width, app.miniBase.height);
  const k = 760 / w.w; for (const t of scene.map.trees) c.drawImage(scene.map.sprites[t.v], (t.x - .35) * k, (t.y - 1.22) * k, 1.7 * k, 2.3 * k);
  c.fillStyle = 'rgba(40,40,100,.3)'; c.fillRect(0, 0, 760, 760);
}
function paintMap(cv, width, big) {
  const w = app.world, d = Math.min(2, devicePixelRatio || 1), k = width * d / w.w;
  cv.width = Math.round(width * d); cv.height = Math.round(w.h * k);
  const c = cv.getContext('2d'); c.imageSmoothingQuality = 'high'; c.drawImage(app.miniBase, 0, 0, cv.width, cv.height);
  const mark = (x, y, r, col) => { c.beginPath(); c.arc(x * k, y * k, r * d, 0, 7); c.fillStyle = col; c.fill(); c.lineWidth = 1.5 * d; c.strokeStyle = '#14173a'; c.stroke(); };
  if (big) {
    c.textAlign = 'center'; c.lineJoin = 'round';
    const seen = {}; w.codes.forEach((row, y) => [...row].forEach((ch, x) => { const s = seen[ch] ||= [0, 0, 0]; s[0] += x + .5; s[1] += y + .5; s[2]++; }));
    const size = Math.max(11, width / 52) * d; c.font = `700 ${size}px ${getComputedStyle(document.body).fontFamily}`;
    for (const [ch, [x, y, n]] of Object.entries(seen)) { c.lineWidth = size * .3; c.strokeStyle = 'rgba(16,18,44,.85)'; c.strokeText(w.places[ch], x / n * k, y / n * k); c.fillStyle = '#fff'; c.fillText(w.places[ch], x / n * k, y / n * k); }
    if (app.game?.config?.day_bell) for (const b of w.bells) mark(b.x, b.y, 6, '#e5533d');
    if (app.game?.config?.crows && app.game.config.crow_caw) drawAreas(c, w, k, size);
  } else if (scene.bells) for (const b of w.bells) mark(b.x, b.y, 4, '#e5533d');
  for (const t of scene.targets) { const s = w.spots[t.spot]; mark(s.x, s.y, big ? 6 : 3.6, '#ffcf5a'); }
  if (scene.me) mark(scene.me.x, scene.me.y, big ? 7 : 4.4, '#7fe0ff');
}
// 方面の分かれ目（鳴き声は、方面だけが伝わる）
function drawAreas(c, w, k, size) {
  const at = (x, y) => x < 0 || y < 0 || x >= w.w || y >= w.h ? '' : areaOf(w.places[w.codes[y][x]]);
  c.save(); c.setLineDash([size * .5, size * .4]); c.strokeStyle = 'rgba(28,30,80,.75)'; c.lineWidth = Math.max(1.5, size * .16); c.beginPath();
  for (let y = 0; y < w.h; y++) for (let x = 0; x < w.w; x++) { const a = at(x, y); if (x + 1 < w.w && at(x + 1, y) !== a) { c.moveTo((x + 1) * k, y * k); c.lineTo((x + 1) * k, (y + 1) * k); } if (y + 1 < w.h && at(x, y + 1) !== a) { c.moveTo(x * k, (y + 1) * k); c.lineTo((x + 1) * k, (y + 1) * k); } }
  c.stroke(); c.setLineDash([]);
  c.font = `700 ${size * 1.7}px ${getComputedStyle(document.body).fontFamily}`;
  for (const [a, x, y] of [['北西', .05, .1], ['北東', .95, .1], ['南西', .05, .95], ['南東', .95, .95]]) if (w.areas[a]) { c.lineWidth = size * .4; c.strokeStyle = 'rgba(16,18,44,.8)'; c.strokeText(a, x * w.w * k, y * w.h * k); c.fillStyle = '#ffd76e'; c.fillText(a, x * w.w * k, y * w.h * k); }
  c.restore();
}
function toggleMap() { const m = $('bigmap'); m.hidden = !m.hidden; if (!m.hidden) m.querySelector('button').focus(); }

// ── 操作 ──
const MOVE = { KeyW: [0, -1], ArrowUp: [0, -1], KeyS: [0, 1], ArrowDown: [0, 1], KeyA: [-1, 0], ArrowLeft: [-1, 0], KeyD: [1, 0], ArrowRight: [1, 0] };
const typing = e => /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
addEventListener('keydown', e => {
  if (e.key === 'Escape' && !$('bigmap').hidden) return toggleMap();
  if (typing(e) || e.ctrlKey || e.metaKey || e.altKey || e.isComposing) return;
  if (MOVE[e.code] && app.screen === 'play') { keys.add(e.code); e.preventDefault(); return; }
  if (e.repeat || !['play', 'watch'].includes(app.screen)) return;
  if (e.code === 'KeyM') return toggleMap();
  if (!$('cover').hidden) return;
  const k = { KeyE: () => act('work'), KeyQ: () => app.game.config.shared_work && act('discard'), KeyR: () => app.game.config.day_bell && act('ring'), KeyF: () => app.game.config.beast_form && act('change'), Space: () => act(app.crow ? 'caw' : 'attack'), KeyT: talk }[e.code];
  if (k && app.screen === 'play') { e.preventDefault(); k(); }
});
addEventListener('keyup', e => keys.delete(e.code));
addEventListener('blur', () => { keys.clear(); });
const view = $('view');
let drag = null;
view.addEventListener('pointerdown', e => {
  sound.on && play('');
  if (app.screen === 'play' && !app.dead) { stick = { id: e.pointerId, x: e.clientX, y: e.clientY, dx: 0, dy: 0 }; if (e.pointerType !== 'mouse') { const s = $('stick'); s.hidden = false; s.style.left = `${e.clientX}px`; s.style.top = `${e.clientY}px`; s.firstElementChild.style.transform = ''; } view.setPointerCapture(e.pointerId); }
  else if (['watch', 'replay'].includes(app.screen)) { drag = { x: e.clientX, y: e.clientY, vx: scene.view.x, vy: scene.view.y, moved: false }; view.setPointerCapture(e.pointerId); }
  $('say').blur();
});
view.addEventListener('pointermove', e => {
  if (stick && e.pointerId === stick.id) {
    if (e.pointerType === 'mouse') { const [mx, my] = scene.toScreen(scene.me?.x ?? 0, scene.me?.y ?? 0); stick.dx = (e.clientX - mx) / 60; stick.dy = (e.clientY - my) / 60; }
    else { stick.dx = (e.clientX - stick.x) / 46; stick.dy = (e.clientY - stick.y) / 46; const n = Math.max(1, Math.hypot(stick.dx, stick.dy)); $('stick').firstElementChild.style.transform = `translate(${stick.dx / n * 42}px, ${stick.dy / n * 42}px)`; }
  } else if (drag) { const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.hypot(dx, dy) > 6) drag.moved = true; if (drag.moved) { scene.follow = ''; scene.pan = { x: drag.vx - dx / scene.view.z, y: drag.vy - dy / scene.view.z }; } }
});
const release = e => {
  if (stick && e.pointerId === stick.id) { stick = null; $('stick').hidden = true; }
  if (drag) { if (!drag.moved) { const [x, y] = scene.toWorld(e.clientX, e.clientY); let best = 1.2, who = ''; for (const [n, p] of [...scene.people, ...scene.beasts]) { const d = Math.hypot(p.x - x, p.y - .3 - y); if (d < best) { best = d; who = n; } } if (who) { scene.follow = who; scene.zoom = 1; } app.deadKey = ''; if (app.replay) app.replay.shown = -1; } drag = null; }
};
view.addEventListener('pointerup', release); view.addEventListener('pointercancel', release);
view.addEventListener('wheel', e => { if (['watch', 'replay'].includes(app.screen)) { e.preventDefault(); scene.zoom = Math.min(5, Math.max(1, scene.zoom * Math.exp(-e.deltaY * .0012))); if (scene.zoom === 1) scene.pan = null; } }, { passive: false });
$('btn-map').onclick = $('mini').onclick = toggleMap; $('bigmap').querySelector('[data-close]').onclick = toggleMap;
$('bigmap').addEventListener('click', e => { if (e.target === e.currentTarget) toggleMap(); });
$('btn-sound').onclick = e => { sound.set(!sound.on); e.currentTarget.setAttribute('aria-pressed', sound.on); e.currentTarget.textContent = sound.on ? '音' : '音なし'; };
$('btn-pause').onclick = () => app.send({ t: 'pause', on: !app.paused });
$('btn-quit').onclick = () => app.quit();
addEventListener('resize', () => { scene.resize(); show(app.screen); });

function input(now) {
  let x = 0, y = 0;
  for (const k of keys) { x += MOVE[k][0]; y += MOVE[k][1]; }
  if (stick && Math.hypot(stick.dx, stick.dy) > .15) { x = stick.dx; y = stick.dy; }
  const n = Math.hypot(x, y); if (n > 1) { x /= n; y /= n; }
  if (app.screen !== 'play' || app.dead || app.paused || !$('cover').hidden) x = y = 0;
  scene.input = { x, y };
  const key = `${x.toFixed(2)},${y.toFixed(2)}`;
  if (app.screen === 'play' && (key !== sent || (key !== '0.00,0.00' && now - sentAt > 400))) { sent = key; sentAt = now; app.send({ t: 'input', mx: +x.toFixed(3), my: +y.toFixed(3), ...(!x && !y && scene.me ? { x: +scene.me.x.toFixed(3), y: +scene.me.y.toFixed(3) } : {}) }); }      // 止まるときは、止まった位置も伝える
}

let before = performance.now(), miniAt = 0;
function loop(now) {
  const dt = Math.min(.1, (now - before) / 1000), gap = now - before; before = now;
  if (app.world && !['meeting', 'council', 'over', 'loading'].includes(app.screen)) {
    input(now);
    if (app.replay) app.replay.update(dt);
    scene.update(dt); scene.draw(); scene.adapt(gap);
    if (scene.me?.go) play(scene.me.form === 'beast' ? 'paw' : 'step');
    if (now - miniAt > 200) { miniAt = now; if (app.screen === 'play' && !$('mini').hidden) paintMap($('mini').firstElementChild, 180, false); if (!$('bigmap').hidden) { const c = $('bigmap').querySelector('canvas'); paintMap(c, Math.round(c.getBoundingClientRect().width) || 800, true); } }
  }
  requestAnimationFrame(loop);
}
app.net = connect({
  onMessage: m => on[m.t]?.(m),
  onState(s, text) {
    if (s === 'loading' && app.screen === 'loading') $('loading-text').textContent = text || '支度をしています';
    if (s === 'failed') { $('loading-text').textContent = `始められませんでした：${text}`; if (app.screen !== 'loading') toast(text, true, 8000); }
    if (s === 'lost') { app.lost = true; toast(text, true); }
    if (s === 'open' && app.lost) { app.lost = false; toast('つながりました'); }
  },
});
requestAnimationFrame(loop);
