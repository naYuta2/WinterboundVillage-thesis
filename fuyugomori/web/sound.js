// 音。録音を使わず、その場で合成する
let ctx, out, on = true, last = 0;
const ready = () => {
  if (!on) return null;
  if (!ctx) { const A = window.AudioContext || window.webkitAudioContext; if (!A) return null; ctx = new A(); out = ctx.createGain(); out.gain.value = .5; out.connect(ctx.destination); }
  if (ctx.state === 'suspended') ctx.resume();
  return ctx.state === 'running' || ctx.state === 'suspended' ? ctx : null;
};
function tone(f, t, len, vol, type = 'sine', to = f) {
  const o = ctx.createOscillator(), g = ctx.createGain();
  o.type = type; o.frequency.setValueAtTime(f, t); o.frequency.exponentialRampToValueAtTime(Math.max(20, to), t + len);
  g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(vol, t + .008); g.gain.exponentialRampToValueAtTime(.0001, t + len);
  o.connect(g).connect(out); o.start(t); o.stop(t + len + .02);
}
function noise(t, len, vol, freq, q = .8) {
  const n = ctx.sampleRate * len, b = ctx.createBuffer(1, n, ctx.sampleRate), d = b.getChannelData(0);
  for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / n) ** 2;
  const s = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain();
  s.buffer = b; f.type = 'bandpass'; f.frequency.value = freq; f.Q.value = q; g.gain.value = vol;
  s.connect(f).connect(g).connect(out); s.start(t);
}
const PLAY = {
  dusk(t) { for (const [k, v] of [[0, .5], [.34, .42], [.6, .34], [.8, .26], [.95, .2]]) { tone(1480, t + k, .07, v * .5, 'triangle', 1180); noise(t + k, .03, v * .5, 2400); } },      // 日没を知らせる拍子木
  caw(t) { for (const k of [0, .34]) { tone(620, t + k, .22, .1, 'sawtooth', 430); tone(905, t + k, .2, .05, 'square', 640); noise(t + k, .2, .12, 1500, .7); } },
  bell(t) { for (const k of [0, .85, 1.7]) for (const [r, v] of [[1, .22], [2.01, .12], [2.74, .09], [4.1, .04]]) tone(330 * r, t + k, 2.4 / r + .4, v); },
  step(t) { noise(t, .07, .1, 1500 + Math.random() * 500); },
  paw(t) { noise(t, .06, .14, 600); },
  pick(t) { tone(520, t, .12, .12, 'triangle'); tone(780, t + .08, .16, .1, 'triangle'); },
  drop(t) { tone(392, t, .14, .14, 'triangle'); tone(523, t + .1, .16, .12, 'triangle'); tone(784, t + .2, .3, .1, 'triangle'); },
  kill(t) { noise(t, .3, .5, 260, .6); tone(120, t, .5, .3, 'sawtooth', 45); },
  change(t) { tone(170, t, .8, .12, 'sawtooth', 70); noise(t, .7, .15, 320); },
  talk(t) { tone(660, t, .06, .05, 'triangle'); tone(740, t + .06, .06, .05, 'triangle'); },
  turn(t) { tone(587, t, .2, .12, 'triangle'); tone(880, t + .12, .3, .1, 'triangle'); },
  vote(t) { tone(300, t, .09, .16, 'square', 180); },
  win(t) { [392, 494, 587, 784].forEach((f, i) => tone(f, t + i * .14, .7, .12, 'triangle')); },
  lose(t) { [392, 370, 311, 233].forEach((f, i) => tone(f, t + i * .22, .8, .12, 'triangle')); },
};
export function play(name) {
  const c = ready();
  if (!c) return;
  if (name === 'step' || name === 'paw') { if (c.currentTime - last < (name === 'paw' ? .15 : .27)) return; last = c.currentTime; }
  PLAY[name]?.(c.currentTime + .01);
}
export const sound = { get on() { return on; }, set(v) { on = v; if (!v && ctx) ctx.suspend(); } };
