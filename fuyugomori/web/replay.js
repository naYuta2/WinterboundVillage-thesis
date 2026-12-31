// 記録の再生：frames.jsonl（位置）と truth.jsonl（起きたこと）を読んで、村の画面で見せる
import { $, el, btn, pressed, clockText } from './ui.js';

const get = async (run, file) => { const r = await fetch(`/runs/${run.split('/').map(encodeURIComponent).join('/')}/system/${file}`); if (!r.ok) throw new Error(`${file} を読めませんでした（${r.status}）`); return r.text(); };
const rows = t => t.trim().split('\n').filter(Boolean).map(x => JSON.parse(x));
const amount = n => Object.entries(n || {}).map(([x, k]) => `${x} ${k}`).join('、') || 'なし';
const HOW = { vote: '投票で', runoff: '決選投票で', lot: '同数だったので、くじで' };
const LIE = { did_n: '申告の数', at: '居場所', did: '納品', saw: '目撃', body: '亡骸の発見', sus: '本心ではない疑い', deny: '人狼であることの否定', attack: '襲うところの目撃', relay: '伝え聞いた襲撃', change: '変身の目撃', alone: '誰にも会っていない' };

export function eventText(e) {
  const fake = e.fake ? '（ふり）' : e.crow ? '（カラス）' : '', names = (a, h) => a?.length ? `（${h}：${a.join('、')}）` : '';
  switch (e.kind) {
    case 'dawn': return [`${e.day}日目の朝`];
    case 'pick': return [`${e.who}が${e.item}を用意した${fake}`];
    case 'drop': return [`${e.who}が${e.place}に${e.item}を納めた${fake}`];
    case 'plan': return [`${e.who}が分担の案を出した${e.moves?.length ? `（${e.moves.length} 個の変更）` : ''}${e.say ? `「${e.say}」` : ''}`];
    case 'allot': return [e.how === 'draft' ? '分担は、くじの表のままに決まった' : `${HOW[e.how] || ''}${(e.by || []).join('・') || 'くじの表'}${e.by?.length ? 'の案' : ''}に決まった`];
    case 'filled': return [`${e.item}がそろった`];
    case 'discard': return [`${e.who}が${e.item}を破棄した${names(e.witnesses, '見ていた人')}`, 1];
    case 'report': { const off = e.did && ['' + amount(e.did), '' + amount(e.actual)].map(t => t.split('、').sort().join()).reduce((a, b) => a !== b); return [`${e.who}の申告：${e.did ? amount(e.did) : '申告なし'}${off ? `（本当は ${amount(e.actual)}）` : ''}`, off]; }
    case 'turning_beast': return [`${e.who}が${e.place}で狼に変わりはじめた`, 1];
    case 'human': return [`${e.who}が人の姿に戻った${names(e.witnesses, '見ていた人')}`, 1];
    case 'kill': return [`${e.killer}が${e.place}で${e.victim}を襲った${names(e.witnesses, '見ていた人')}`, 1];
    case 'talk': return [`${e.who}「${e.text}」`];
    case 'meeting_open': return [e.reason === 'bell' ? `${e.caller}が${e.bell}の鐘を鳴らした` : '日が沈み、寄り合いになった', 1];
    case 'speech': return [`${e.who}${e.to ? `→${e.to}` : ''}：${e.text}` + (e.claims?.some(c => c.lie) ? `（嘘：${e.claims.filter(c => c.lie).map(c => [LIE[c.k] || c.k, c.who, c.item, c.place].filter(Boolean).join(' ')).join('、')}）` : ''), e.claims?.some(c => c.lie)];
    case 'ballot': return [`${e.stage === 'nominate' ? '指名' : '決選'}：${Object.entries(e.votes).map(([a, b]) => `${a}→${b || '棄権'}`).join('、')}`];
    case 'exile': return [e.who ? `${e.who}が追放された（${e.role === 'wolf' ? '人狼' : '村人'}）` : '誰も追放されなかった', 1];
    case 'caw': return [`${e.who}のカラスが${e.place}で鳴いた（${e.band}、${e.area}）${e.mimic ? '。人狼の鳴きまね' : ''}`, 1];
    case 'takeover': return [`${e.who}の人が席を離れ、ボットが引き継いだ`];
    case 'game_over': return [e.winner === 'wolf' ? '人狼の勝ち' : e.winner ? '村人の勝ち' : '勝者なし', 1];
    default: return null;
  }
}

export class Replay {
  constructor(app) { this.app = app; }
  async load(run) {
    const [meta, frames, truth] = await Promise.all(['meta.json', 'frames.jsonl', 'truth.jsonl'].map(f => get(run, f)));
    this.run = run; this.meta = JSON.parse(meta); this.frames = rows(frames); this.names = Object.keys(this.meta.roles);
    this.app.scene.cfg = { day_bell: true, ...this.meta.config };      // 前の版の記録には day_bell がなく、いつも鐘があった
    this.events = rows(truth).map(e => ({ ...e, view: eventText(e) })).filter(e => e.view);
    this.days = this.events.filter(e => e.kind === 'dawn'); this.at = 0; this.speed = 2; this.on = true; this.shown = -1;
    this.last = this.frames.at(-1).t;
    this.build();
  }
  build() {
    this.items = this.events.map(e => el('button', { type: 'button', class: 'ev' + (e.view[1] ? ' hot' : ''), onclick: () => this.seek(e.tick) }, el('time', {}, e.clock), el('span', {}, e.view[0])));
    $('feed').replaceChildren(...this.items);
    this.bar = el('input', { type: 'range', min: '0', max: String(this.last), step: '4', value: '0', 'aria-label': '再生の位置', oninput: () => this.seek(Number(this.bar.value)) });
    this.controls();
  }
  controls() {
    $('player').replaceChildren(btn(this.on ? '止める' : '再生', () => { if (this.at >= this.last) this.at = 0; this.on = !this.on; this.controls(); }, ''), this.bar,
      ...[1, 2, 4, 8, 16].map(v => btn(`${v}倍`, () => { this.speed = v; this.controls(); }, '', pressed(this.speed === v))));
  }
  seek(t) { this.at = Math.min(this.last, Math.max(0, t)); this.shown = -1; }
  update(dt) {
    if (this.on) { this.at += dt * 20 * this.speed; if (this.at >= this.last) { this.at = this.last; this.on = false; this.controls(); } }
    const i = Math.min(this.frames.length - 1, Math.max(0, Math.floor(this.at / 4) - 1)), f = this.frames[i], day = this.days.filter(d => d.tick <= f.t).at(-1) || this.days[0];
    const min = 480 + (f.t - day.tick) / 20 / this.meta.config.day_seconds * 480;
    this.app.scene.frame({ ...f, min: Math.min(960, min) }, this.names);
    this.app.clock(day.day, Math.min(960, min), null);
    if (document.activeElement !== this.bar) this.bar.value = this.at;
    let n = this.events.findIndex(e => e.tick > this.at); if (n < 0) n = this.events.length;
    if (n !== this.shown) {
      const back = this.shown < 0; this.shown = n;
      this.items.forEach((x, k) => { x.classList.toggle('next', k >= n); x.classList.toggle('now', k === n - 1); });
      if (n) this.items[n - 1].scrollIntoView({ block: 'nearest' });
      const e = this.events[n - 1];
      if (!back && e) { if (e.kind === 'talk') this.app.scene.say(e.who, e.text, e.x, e.y); if (e.kind === 'meeting_open' && e.reason === 'bell') this.app.scene.ring = 1; }
      const dead = {}; for (const x of this.events.slice(0, n)) { if (x.kind === 'kill') dead[x.victim] = '襲撃'; if (x.kind === 'exile' && x.who) dead[x.who] = '追放'; }
      this.app.roster(this.names, this.meta.roles, dead);
    }
  }
}
export { clockText };
