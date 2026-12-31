// 待合：役・名前・人数・決まりを選んで始める
import { $, el, btn, pressed, portrait, wolfPicture, sheet, uncover } from './ui.js';

const FLAGS = [
  ['shared_work', '村全体の仕事を分け合う', '人狼も本当に運び、残りは納めたときだけ減る。切ると、前の決まり（1 人ずつの支度。人狼は運ぶふり）で遊ぶ'],
  ['plan', '朝に分担の案を出して投票する', '切ると、くじで配った表のまま一日が始まる', 'shared_work'],
  ['report', '日没に運んだ数を申告する', '切ると、分担と帳簿だけが並び、順に証言する', 'shared_work'],
  ['ledger', '帳簿を読み上げる', '寄り合いで、その日に納められた品の数が分かる。誰が納めたかは載らない'],
  ['defense', '弁明と決選の投票をする', '指名を集めた人が最後に話してから、もう一度投票する。切ると、最初の投票で決まる'],
  ['field_talk', '立ち話ができる', '支度の時間にも、5 ユニット以内の人に声が届く'],
  ['pawprints', '雪に狼の足跡が残る', '人狼が人を襲ったあとに雪の上を歩くと、少したってから、その足跡が狼のものに変わる'],
  ['autopsy', '亡くなった時刻が分かる', '亡骸を見つけた人に、およその時刻が伝わる'],
  ['reveal_role', '追放した人の正体を知らせる', '切ると、人狼だったかどうかは最後まで分からない'],
  ['announce_body_place', '亡骸のあった場所を全員に知らせる', '切ると、見つけた人の口からしか伝わらない'],
  ['crows', '死んだ人はカラスになる', '死んだ人・追放された人が村に残り、村人は仕事を続ける。切ると、見ているだけになる'],
  ['crow_caw', 'カラスが鳴いて知らせる', '最初に死んだ村人が、次の朝から 1 日 1 回鳴ける。方面と時間帯だけが、寄り合いで読み上げられる'],
  ['caw_same_day', '死んだその日から鳴ける', '切ると、鳴けるのは次の朝から'],
  ['crow_mimic', '人狼が鳴きまねをする', '追放された人狼が、1 試合に 1 回だけ、ほんものの代わりに鳴ける'],
  ['day_bell', '昼に鐘を鳴らせる', '亡骸か、人が襲われるところを見た人が、鐘を鳴らして寄り合いを開ける。切ると、寄り合いは日没の 1 日 1 回だけ'],
  ['beast_form', '人狼は狼に変わってから襲う', '変わる瞬間を見られると名前が知られるが、狼の姿は誰だか分からない。切ると、人の姿のまま襲う'],
];
const STEPS = [['players', '村の人数', 4, 12, 1, ' 人'], ['wolves', 'うち人狼', 1, 5, 1, ' 人'], ['day_seconds', '1 日の長さ', 40, 240, 20, ' 秒'], ['chores', '1 人の支度', 1, 8, 1, ' つ', false], ['kills_per_day', '人狼 1 人が 1 日に襲える数', 1, 3, 1, ' 人'], ['discussion_rounds', '議論の回り', 0, 5, 1, ' 回']];
let open = false;

export function renderLobby(app) {
  const { lobby: L, info } = app, o = L.options, me = L.me, send = app.send, set = v => send({ t: 'options', options: v });
  const role = me.watch ? 'watch' : me.role;
  const taken = new Set(L.people.filter(p => p.id !== me.id && !p.watch).map(p => p.name));
  const pick = (key, label, small) => btn([label, el('small', {}, small)], () => send({ t: 'prefs', name: me.name, role: key === 'watch' ? '' : key, watch: key === 'watch' }), 'pick', pressed(role === key));
  const step = ([key, label, lo, hi, by, unit]) => {
    const v = o[key], max = key === 'wolves' ? Math.max(1, Math.ceil(o.players / 2) - 1) : hi;
    const go = d => { const n = Math.min(max, Math.max(lo, v + d * by)); const more = key === 'players' && o.wolves * 2 >= n ? { wolves: Math.max(1, Math.ceil(n / 2) - 1) } : {}; set({ [key]: n, ...more }); };
    return el('div', { class: 'step' }, label, el('span', {}, btn('−', () => go(-1), '', { 'aria-label': `${label}を減らす`, disabled: !L.host || v <= lo }), el('b', {}, `${v}${unit}`), btn('＋', () => go(1), '', { 'aria-label': `${label}を増やす`, disabled: !L.host || v >= max })));
  };
  const busy = L.phase === 'game';
  const root = $('lobby'), top = root.scrollTop;
  root.replaceChildren(
    el('div', { class: 'sign' }, el('div', {}, el('h1', {}, '冬ごもりの村')), el('p', {}, '雪が道を閉ざす前に、支度を終える。', el('br'), 'この中の誰かは、人ではない。')),
    el('div', { class: 'desk' },
      el('fieldset', { class: 'field' }, el('legend', {}, 'あなたの役'), el('div', { class: 'picks' }, pick('', 'くじ', '配られるまで分からない'), pick('villager', '村人', '仕事をして人狼を探す'), pick('wolf', '人狼', '正体を隠して村人を襲う'), pick('watch', '観戦', 'ボットだけの試合を見る'))),
      !me.watch && el('fieldset', { class: 'field' }, el('legend', {}, 'あなたの名前'), el('div', { class: 'names' },
        btn('くじ', () => send({ t: 'prefs', name: '' }), 'pick any', pressed(!me.name)),
        info.names.map(n => btn([portrait(n), n], () => send({ t: 'prefs', name: n }), 'pick', { ...pressed(me.name === n), disabled: taken.has(n) })))),
      el('div', { class: 'field' }, el('div', { class: 'counts' }, STEPS.slice(0, 2).map(step))),
      el('details', { class: 'rules', open, ontoggle: e => { open = e.currentTarget.open; } }, el('summary', {}, '決まりを変える'), el('div', { class: 'grid' }, STEPS.slice(2).filter(s => s[6] === undefined || s[6] === !!o.shared_work).map(step),
        FLAGS.filter(f => !f[3] || o[f[3]]).map(([k, label, text]) => el('label', { class: 'check' }, el('input', { type: 'checkbox', checked: !!o[k], disabled: !L.host, onchange: e => set({ [k]: e.target.checked }) }), el('span', {}, label, el('br'), el('span', { class: 'quiet' }, text)))))),
      L.people.length > 1 && el('div', { class: 'field' }, el('span', { class: 'label' }, `ここにいる人（${L.people.length} 人）`), el('div', { class: 'crowd' }, L.people.map(p => el('span', {}, (p.name || '名前はくじ') + (p.id === me.id ? '（自分）' : '') + (p.watch ? '：観戦' : ''))))),
      el('div', { class: 'foot' },
        btn(busy ? '試合の途中です' : L.host ? (me.watch ? '試合を始めて見る' : '村に入る') : '始まるのを待っています', () => send({ t: 'start' }), 'main', { disabled: busy || !L.host }),
        btn('遊び方', () => howTo(app)), !app.net.local && btn('記録を見る', () => app.openRuns())),
      !me.watch && el('p', { class: 'quiet' }, `ほかの ${Math.max(0, o.players - L.people.filter(p => !p.watch).length)} 人の操作役：${app.others}`)),
    el('div'));
  root.scrollTop = top;
}

export function howTo(app) {
  const c = app.lobby?.options || app.info.defaults;
  sheet('遊び方', el('div', { class: 'how' },
    el('section', {}, el('h3', {}, '勝ち負け'), el('ul', {},
      el('li', {}, c.shared_work ? '村人は、村の仕事をすべて終えるか、人狼を全員追放すれば勝ち。その日に残った分は、次の日に回る。' : '村人は、全員の支度をすべて終えるか、人狼を全員追放すれば勝ち。'), el('li', {}, '人狼は、生きている村人の数を自分たちと同じかそれ以下まで減らせば勝ち。'))),
    c.shared_work && c.plan && el('section', {}, el('h3', {}, '朝の相談'), el('ul', {},
      el('li', {}, 'その日に運ぶ品が、くじで全員に割り振られる。この表をもとに、誰が何を運ぶかの案を、全員が同時に作る。いくつ動かしてもよく、案を出さなくてもよい。'),
      el('li', {}, '出そろった案に、1 人 1 票ずつ投票する。自分の案には入れられない。同数なら決選投票を 1 回だけ行い、それでも同数ならくじで決める。'))),
    el('section', {}, el('h3', {}, `${c.shared_work ? '昼' : '支度の時間'}（朝 8 時から 16 時の日没まで）`), el('ul', {},
      el('li', {}, (c.shared_work ? '仕事' : '支度') + 'は運びもの。品を用意する場所で作業し、納める場所まで運んで、もう一度作業する。手に持った品は、見た人に分かる。'),
      c.shared_work && el('li', {}, '残りの数は、納めたときにだけ減る。自分の分担が終わったら、残っている品を誰の分でも手伝える。あといくつ残っているかは、その品の置き場所へ行くと分かる。'),
      c.shared_work && el('li', {}, '持っている品は、いつでも破棄できる。誰かが納めて必要な数がそろうと、同じ品を運んでいた人の手からは自動で消える。日が沈んだときに持っていた品もなくなる。'),
      el('li', {}, '見えるのは、村人は 5 ユニット、人狼は 8 ユニット先まで。壁や木の向こうは見えない。1 ユニットは人の背丈。'),
      el('li', {}, c.day_bell ? '亡骸か、人が襲われるところを見た人は、広場・見張り台・牧舎の鐘を鳴らして全員を集められる。鳴らさなくても、日が沈めば寄り合いになる。' : '寄り合いは、日が沈んだときに 1 日 1 回だけ開かれる。昼に亡骸や襲撃を見ても、全員に話せるのは日が沈んでから。近くの人には、その場で伝えられる。'))),
    el('section', {}, el('h3', {}, '人狼'), el('ul', {},
      c.beast_form ? el('li', {}, '狼に姿を変えると、足が速くなり、近くの村人を襲える。狼の姿は誰だか分からないが、変わる瞬間を見られると名前まで知られる。人に戻ってしばらくは、また変わることができない。')
        : el('li', {}, '人の姿のまま、すぐ近くの村人を襲える。襲うところを見られると、誰がやったか知られる。' + (c.kills_per_day ? `襲えるのは、人狼 1 人につき 1 日 ${c.kills_per_day} 人まで。` : '1 人襲うと、しばらくは次の人を襲えない。')),
      c.pawprints && el('li', {}, c.beast_form ? '狼の姿で雪の上を歩くと、足跡が少しのあいだ残る。' : '襲ったあとに雪の上を歩くと、少したってから、その足跡が狼のものに変わる。建物の中と橋の上には残らない。'),
      el('li', {}, c.shared_work ? '人狼にも分担があり、運べば本当に村の仕事が進む。運ばずにいることも、破棄することもできる。' : '支度はふりだけ。納めても、寄り合いで読まれる帳簿の数には入らない。'))),
    c.crows && el('section', {}, el('h3', {}, '死んだあと'), el('ul', {},
      el('li', {}, '襲われた人と追放された人は、カラスになって村に残る。壁も木も越えて飛べるが、生きている人からは見えず、話もできない。' + (c.shared_work ? '村人のカラスは、残っている品を誰の分でも運べる。追放された人狼は運べない。' : '村人のカラスは、自分の残りの支度を続ける。')),
      c.crow_caw && el('li', {}, `最初に死んだ村人のカラスは、${c.caw_same_day ? '死んだその日から' : '次の朝から'}、1 日に 1 回だけ鳴ける。` + 'どの方面（北西・北東・南西・南東）で、いつごろ鳴いたかだけが、日没の寄り合いで読み上げられる。'),
      c.crow_caw && c.crow_mimic && el('li', {}, '追放された人狼は、1 試合に 1 回だけ鳴きまねができる。その日は、ほんものの代わりに読み上げられる。どちらなのかは、生きている人には分からない。'))),
    el('section', {}, el('h3', {}, '寄り合い'), el('ul', {},
      el('li', {}, '死んだ人の名前だけが知らされる。どこで何があったかは、見た人が話さなければ伝わらない。'),
      c.shared_work && c.report && el('li', {}, 'はじめに、今日運んだ品の数を全員が同時に申告する。そのあと、品ごとに「朝の分担」「本人の申告」「帳簿の合計」が並ぶ。申告が正しいかどうかも、カラスが運んだ数も知らされない。'),
      el('li', {}, (c.shared_work && c.report ? '表を見ながら' : '順に証言し、') + '議論し、追放したい人を指名する。票を集めた人の弁明を聞いてから、最後の投票をする。棄権が最多なら、誰も追放されない。'),
      el('li', {}, '右の「自分の記録」には、自分が見たことが時刻つきで残る。選ぶと、話す文に入る。'))),
    el('section', {}, el('h3', {}, '操作'), el('table', {}, el('tbody', {}, [['W A S D・矢印', '歩く（画面に触れて、引いた方へも歩ける）'], ['E', '作業をする（動くとやめる）'], ...(c.shared_work ? [['Q', '持っている品を破棄する']] : []), ...(c.day_bell ? [['R', '鐘を鳴らす']] : []), ['T', c.field_talk ? '近くの人に話す' : '（立ち話はこの村では使えない）'], ...(c.beast_form ? [['F', '狼になる・人に戻る（人狼）']] : []), ['Space', (c.beast_form ? '襲う（狼の姿のとき）' : '襲う（人狼）') + (c.crows && c.crow_caw ? '・鳴く（カラス）' : '')], ['M', '地図']].map(([k, v]) => el('tr', {}, el('td', {}, el('b', {}, k)), el('td', {}, v)))))),
    el('div', {}, btn('閉じる', uncover, 'main'))));
}
export { wolfPicture };
