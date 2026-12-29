// 結果：勝敗、配役、襲撃の一覧、発言の答え合わせ
import { $, el, btn, portrait, saidRow, ROLE } from './ui.js';

const FATE = { '': '生き残った', killed: '襲われた', exiled: '追放された' }, BY = { human: '人間', bot: 'ボット', llm: 'LLM', idle: '動かない' };

export function renderOver(app, r) {
  const me = r.players.find(p => p.name === app.seat), won = me && r.winner && me.role === r.winner, role = Object.fromEntries(r.players.map(p => [p.name, p.role]));
  const lies = r.lines.filter(x => x.lies.length).length;
  $('over').replaceChildren(el('div', { class: 'result' },
    el('div', { class: `top ${r.winner}` }, el('h2', {}, r.winner ? `${ROLE[r.winner]}の勝ち` : '勝者なし'), el('p', {}, r.text), me && r.winner && el('p', { class: 'quiet' }, `あなた（${me.name}・${me.role_ja}）は${won ? '勝ちました' : '負けました'}`),
      el('div', { class: 'row' }, btn('待合に戻る', () => app.send({ t: 'quit' }), 'main'), r.run && btn('この試合を再生する', () => app.openReplay(r.run)))),
    el('section', {}, el('h3', {}, '配役'), el('div', { class: 'cast' }, r.players.map(p => el('div', { class: `${p.role === 'wolf' ? 'wolf' : ''} ${p.fate ? 'gone' : ''}` }, portrait(p.name), el('b', {}, p.name), el('span', {}, p.role_ja), el('span', { class: 'quiet' }, FATE[p.fate]), el('span', { class: 'quiet' }, (p.role === 'wolf' ? '' : `支度 ${p.done}${p.crow_done ? `＋カラス ${p.crow_done}` : ''}・`) + (BY[p.by] || p.by)))))),
    el('section', {}, el('h3', {}, '襲撃'), r.kills.length ? el('div', { class: 'scroll' }, el('table', {}, el('thead', {}, el('tr', {}, ['いつ', 'どこで', '人狼', '襲われた人', '見ていた人'].map(t => el('th', {}, t)))),
      el('tbody', {}, r.kills.map(k => el('tr', {}, [`${k.day}日目 ${k.clock}`, k.place, k.killer, k.victim, k.witnesses.join('、') || 'なし'].map(t => el('td', {}, t))))))) : el('p', { class: 'quiet' }, '誰も襲われませんでした。')),
    r.caws?.length > 0 && el('section', {}, el('h3', {}, 'カラスの鳴き声'), el('div', { class: 'scroll' }, el('table', {}, el('thead', {}, el('tr', {}, ['いつ', 'どこで', '誰が', '伝わったこと'].map(t => el('th', {}, t)))),
      el('tbody', {}, r.caws.map(k => el('tr', {}, [`${k.day}日目 ${k.clock}`, k.place, k.who + (k.mimic ? '（人狼の鳴きまね）' : ''), !k.mimic && r.caws.some(o => o.day === k.day && o.mimic) ? '鳴きまねに消された' : `${k.band}、${k.area}のほう`].map(t => el('td', {}, t)))))))),
    r.meetings.length > 0 && el('section', {}, el('h3', {}, '発言の答え合わせ'), el('p', { class: 'quiet' }, `嘘の入った発言は ${lies} 件。印が付くのは規則ボットの発言だけで、人間と LLM の発言は自動では判定しません。`),
      r.meetings.map((h, i) => { const ls = r.lines.filter(x => x.meeting === i + 1);
        return el('details', { open: i === r.meetings.length - 1 }, el('summary', {}, `${h}　→　${r.results[i] ? `${r.results[i]}を追放（${ROLE[role[r.results[i]]]}）` : '追放なし'}`), el('div', { class: 'log' }, ls.map(x => saidRow({ ...x, role: role[x.who] }, x.who === app.seat)))); }))));
  $('over').scrollTop = 0;
}
