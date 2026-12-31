// 寄り合いの画面
import { $, el, btn, portrait, transcript, cover, uncover, lotName, ROLE, STAGE } from './ui.js';
import { workTable } from './council.js';

const HINT = {
  testimony: '今日、どこで何をして、誰を見たかを話す番です。', discuss: '気づいたことや、聞きたいことを話せます。なければ見送れます。',
  answer: '名指しで聞かれています。', defense: '票が集まりました。追放される前に、一度だけ話せます。',
  nominate: '追放したい人を選んでください。', verdict: '弁明を聞いて、追放する人を決めてください。',
};
const SECRET = new Set(['to_beast', 'to_human', 'kill']);
let start = 'record', shown = null, tab = 'record', choice = '', lineCount = -1, askId = null, sentId = null;      // sentId: 答えを送り終えた問い

export function openMeeting(table = false) { shown = null; start = table ? 'table' : 'record'; choice = ''; lineCount = -1; askId = sentId = null; tab = start; $('meeting').classList.remove('aside'); }

// 申告がそろったところで、点呼と表を大きく見せる
export function showTable(app, m) {
  const c = cover(el('div', { class: 'sheet work-sheet', role: 'dialog', 'aria-label': '点呼と、今日の表' }, el('header', {}, el('h2', {}, m.missing.length ? `${m.missing.join('と')}が死んでいた` : '欠けた人はいない'), btn('話し合いへ', () => { uncover(); app.send({ t: 'skip' }); }, 'main')),
    el('p', { class: 'quiet' }, facts(m).slice(1).join('　')), workTable(app, m.table, app.game.config.report), el('p', { class: 'quiet' }, '帳簿で分かるのは、品ごとの合計だけです。誰が納めたかも、カラスが運んだかも載りません。')));
  c.querySelector('button').focus();
}
const facts = m => m.table?.length ? m.facts.filter(f => !/^(帳簿|品)：/.test(f)) : m.facts;

export function renderMeeting(app, m) {
  const root = $('meeting'), seat = app.seat, god = !!m.roles, mine = m.mine?.id === sentId ? null : m.mine;
  if (!shown) {
    shown = { head: el('header'), hall: el('div', { class: 'hall' }), log: el('div', { class: 'log', role: 'log', 'aria-label': '発言' }), side: el('aside', { class: 'side' }), hand: el('div', { class: 'hand' }), seats: {}, wait: el('span') };
    root.replaceChildren(shown.head, shown.hall, shown.log, shown.side, shown.hand);
  }
  if (mine && mine.id !== askId) { askId = mine.id; choice = ''; }
  root.classList.toggle('wide', !!m.table?.length);
  const isVote = mine && ['nominate', 'verdict'].includes(mine.kind);
  const [title, why] = [`${m.no} 回目の寄り合い`, m.header.replace(/^[^（]*（|）$/g, '')];
  const stage = STAGE[m.stage];
  const aside = root.classList.contains('aside');
  if (shown.headFor !== m.stage + aside) {                 // 押している途中のボタンが消えないよう、変わったときだけ作り直す
    shown.headFor = m.stage + aside;
    shown.head.replaceChildren(el('h2', {}, title), el('p', { class: 'quiet' }, why),
      el('ol', { class: 'stages' }, [app.game.config.shared_work && app.game.config.report ? '申告' : '証言', '議論', '指名', ...(app.game.config.defense ? ['弁明', '決選'] : [])].map(s => el('li', { class: s === stage ? 'now' : '' }, s))),
      el('div', { class: 'tools' }, !god && btn(aside ? '発言に戻る' : m.table?.length ? '表と記録' : '自分の記録', () => { root.classList.toggle('aside'); renderMeeting(app, app.meeting); }, 'tool only-narrow'), btn('やめる', () => app.quit(), 'tool')));
  }

  // 並んだ人（席は作り直さず、中身だけ書き換える）
  const voting = m.stage === 'nominate' || m.stage === 'verdict';
  for (const n of app.game.players) {
    let s = shown.seats[n];
    if (!s) {
      s = shown.seats[n] = { name: el('span', {}, n), note: el('small') };
      s.root = btn([portrait(n), s.name, s.note], () => { choice = choice === n ? '' : n; app.play('vote'); renderMeeting(app, app.meeting); }, 'seat');
      shown.hall.append(s.root);
    }
    const alive = m.alive.includes(n), turn = m.waiting.includes(n), can = isVote && mine.options.includes(n);
    const role = god ? m.roles[n] : app.game.mates?.includes(n) || (n === seat && app.game.role === 'wolf') ? 'wolf' : '';
    s.name.className = role === 'wolf' ? 'wolfish' : n === seat ? 'self' : '';
    s.note.textContent = n in m.exiled ? '追放' + (m.exiled[n] ? `（${ROLE[m.exiled[n]]}）` : '') : m.missing.includes(n) ? '今日 死亡' : !alive ? '死亡'
      : voting ? (turn ? '選んでいる' : '投票した') : turn ? (n === seat ? 'あなたの番' : '考えている') : m.hands.includes(n) ? '手を挙げた' : m.accused.includes(n) ? '指名された'
        : n === m.caller ? '鐘を鳴らした' : n === seat ? 'あなた' : '';
    s.root.disabled = !can;
    s.root.className = 'seat' + (alive ? '' : ' out') + (can ? ' can' : '') + (turn && !voting ? ' turn' : '');
    if (can) s.root.setAttribute('aria-pressed', choice === n); else s.root.removeAttribute('aria-pressed');
  }

  // 発言
  const key = m.lines.length * 10 + m.ballots.length;
  if (key !== lineCount) {
    const box = shown.log, stick = lineCount < 0 || box.scrollHeight - box.scrollTop - box.clientHeight < 90;
    const said = r => r ? Object.entries(r).map(([x, n]) => `${x} ${n}`).join('、') || 'なし' : '';
    const lines = m.lines.map(([no, st, who, text, to]) => ({ stage: st, did: st === 'report' ? said(m.reports?.[who]) : '', who, text, to, lies: m.lies?.[no], role: m.roles?.[who] }));
    box.replaceChildren(el('ul', { class: 'facts' }, facts(m).map(f => el('li', {}, f))), ...transcript(lines, m.ballots, seat));
    if (lineCount >= 0 && m.lines.length && m.lines.at(-1)[2] !== seat) app.play('talk');
    lineCount = key;
    if (stick) box.scrollTop = m.lines.length || m.ballots.length ? box.scrollHeight : 0;
  }
  if (!shown.sideFor || shown.sideFor !== tab + (m.record?.length ?? 0) + god) { shown.sideFor = tab + (m.record?.length ?? 0) + god; renderSide(app, m, god); }
  const low = shown.log.scrollHeight - shown.log.scrollTop - shown.log.clientHeight < 90;
  renderHand(app, m, mine, isVote);
  if (low && m.lines.length) shown.log.scrollTop = shown.log.scrollHeight;      // 書く欄が開いて狭くなっても、最後の発言を見せる
}

function renderSide(app, m, god) {
  const tabs = [...(m.table?.length ? [['table', '今日の表']] : []), ...(god ? [['roles', '配役']] : [['record', '自分の記録'], ['past', m.table?.length ? '前の相談と寄り合い' : '前の寄り合い']])];
  if (!tabs.some(t => t[0] === tab)) tab = tabs[0][0];
  const pane = el('div', { class: 'pane' });
  if (tab === 'table') pane.append(workTable(app, m.table, app.game.config.report));
  else if (tab === 'record') {
    pane.append(el('p', { class: 'quiet' }, m.crow ? '死んだあとの記録も続いています。' : '選ぶと、話す文に入ります。'));
    let day = 0;
    for (const [d, clock, text, kind] of m.record) {
      if (d !== day) { day = d; pane.append(el('h3', {}, `${d}日目`)); }
      pane.append(btn([el('time', {}, clock), el('span', {}, text)], () => insert(`${clock}ごろ、${text}。`), 'rec' + (SECRET.has(kind) ? ' secret' : '')));
    }
  } else if (tab === 'past') pane.append(...(m.past.length ? m.past.map(t => el('pre', {}, lotName(t))) : [el('p', { class: 'quiet' }, 'まだありません。')]));
  else pane.append(...app.game.players.map(n => el('p', { class: m.roles[n] === 'wolf' ? 'wolfish' : '' }, `${n}：${ROLE[m.roles[n]]}`)));
  shown.side.replaceChildren(el('div', { class: 'tabs', role: 'tablist' }, tabs.map(([k, label]) => btn(label, () => { tab = k; shown.sideFor = ''; renderMeeting(app, app.meeting); }, '', { role: 'tab', 'aria-selected': String(tab === k) }))), pane);
}

function insert(text) {
  const a = $('meeting').querySelector('textarea');
  if (!a) return;
  const at = a.selectionStart ?? a.value.length;
  a.value = (a.value.slice(0, at) + text + a.value.slice(a.selectionEnd ?? at)).slice(0, a.maxLength);
  a.focus(); a.selectionStart = a.selectionEnd = Math.min(a.value.length, at + text.length);
  a.dispatchEvent(new Event('input'));
  $('meeting').classList.remove('aside');
}

function renderHand(app, m, mine, isVote) {
  const box = shown.hand, seat = app.seat;
  const answer = msg => { app.send({ ...msg, ask: mine.id }); sentId = mine.id; renderMeeting(app, m); };
  const canHand = m.stage === 'discuss' && seat && m.alive.includes(seat) && !m.roles, raised = m.hands.includes(seat);
  const mode = mine ? (isVote ? `vote${mine.id}${choice}` : `speak${mine.id}`) : `wait${canHand}${raised}`;
  if (!mine) {
    const voting = m.stage === 'nominate' || m.stage === 'verdict', who = m.waiting[0];
    shown.wait.textContent = (m.crow ? '集会所の屋根から聞いています（話すことはできません）。' : '') + (!m.lines.length && !m.ballots.length && m.stage === 'testimony' ? '全員が集会所に集まりました。' : voting ? `開票を待っています（あと ${m.waiting.length} 人）` : who ? `${who}が話そうとしています` : '');
  }
  if (box.dataset.mode === mode) return;
  box.dataset.mode = mode; box.classList.toggle('mine', !!mine);
  const timer = el('span', { class: 'timer', id: 'timer' });
  if (mine && !isVote) {
    const max = app.game.config.speech_max_chars, count = el('span', { class: 'timer' }, `0／${max}`);
    const text = el('textarea', { maxLength: max, placeholder: '話すことを書く', 'aria-label': '話すこと', oninput: () => { count.textContent = `${text.value.length}／${max}`; go.disabled = !text.value.trim(); } });
    const to = mine.kind === 'discuss' ? el('select', { 'aria-label': '答えてほしい人' }, el('option', { value: '' }, '全員に話す'), m.alive.filter(n => n !== seat).map(n => el('option', { value: n }, `${n}に答えてもらう`))) : null;
    const submit = v => answer({ t: 'speak', text: v, to: v && to ? to.value : '' });
    const go = btn('話す', () => submit(text.value), 'main', { disabled: true });
    text.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); if (text.value.trim()) submit(text.value); } });
    box.replaceChildren(el('div', { class: 'row' }, el('b', {}, mine.question ? `${mine.question.who}「${mine.question.text}」` : HINT[mine.kind]), el('span', { class: 'push' }), timer), text,
      el('div', { class: 'row' }, go, to, btn(mine.kind === 'discuss' ? '見送る' : '何も言わない', () => submit('')), mine.kind !== 'discuss' && btn('記録から下書き', () => app.send({ t: 'draft' }), 'plain', { title: '自分の記録にある事実だけで、話す文を作ります' }), el('span', { class: 'push' }), count));
    if (matchMedia('(pointer: fine)').matches) text.focus();
    app.play('turn');
  } else if (mine) {
    const vote = to => answer({ t: 'vote', target: to });
    box.replaceChildren(el('div', { class: 'row' }, el('b', {}, HINT[mine.kind]), el('span', { class: 'push' }), timer),
      el('div', { class: 'row' }, btn(choice ? `${choice}に入れる` : '上の並びから選ぶ', () => vote(choice), 'main', { disabled: !choice }), btn('棄権する', () => vote(''))));
    if (!choice) app.play('turn');
  } else {
    box.replaceChildren(el('div', { class: 'row' }, shown.wait, el('span', { class: 'push' }),
      canHand && btn(raised ? '次に話せます' : '手を挙げる', () => app.send({ t: 'hand' }), 'plain', { disabled: raised, title: '次に話す番をもらいます' }), btn('先へ', () => app.send({ t: 'skip' }), 'plain', { title: '読む間を飛ばします（遊ぶ人が 1 人のとき）' })));
  }
}
export function setTimer(sec) { const t = $('timer'); if (t) { t.textContent = `残り ${sec} 秒`; t.classList.toggle('soon', sec <= 15); } }
export function setDraft(text) { const a = $('meeting').querySelector('textarea'); if (a) { a.value = ''; insert(text); } }
