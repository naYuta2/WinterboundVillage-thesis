// 絵。すべて canvas の線と面で描く。単位はユニット（1 = マップの 1 マス = キャラの全長）。
const TAU = Math.PI * 2;

export const COLORS = {
  アキラ: '#d2452d', イツキ: '#2f7f9e', カエデ: '#e8842c', シオン: '#8a63c2', ツバサ: '#2f8f5b', ナギサ: '#4fb8b4',
  ヒナタ: '#eebf3c', マコト: '#6c7284', ミナト: '#2f4fa3', ユズル: '#a9b53c', リツカ: '#e487a6', ワカナ: '#8c5a3c',
};
const shade = (hex, k) => {                       // k < 0 で暗く、k > 0 で明るく
  const n = parseInt(hex.slice(1), 16), m = k < 0 ? 0 : 255, a = Math.abs(k);
  const f = v => Math.round(v + (m - v) * a);
  return '#' + [n >> 16, n >> 8 & 255, n & 255].map(v => f(v).toString(16).padStart(2, '0')).join('');
};
// 決まった乱数（地面のむらなどを、毎回同じ形にする）
const rand = seed => () => { seed = seed * 16807 % 2147483647; return seed / 2147483647; };
const hash = (x, y, k = 0) => rand((x * 73856093 ^ y * 19349663 ^ (k + 7) * 83492791) >>> 1 || 1);

function poly(c, pts, fill) { c.beginPath(); pts.forEach(([x, y], i) => i ? c.lineTo(x, y) : c.moveTo(x, y)); c.closePath(); if (fill) { c.fillStyle = fill; c.fill(); } }
function dot(c, x, y, r, fill, ry = r, rot = 0) { c.beginPath(); c.ellipse(x, y, r, ry, rot, 0, TAU); c.fillStyle = fill; c.fill(); }
function box(c, x, y, w, h, fill, r = 0) { c.beginPath(); c.roundRect(x, y, w, h, r); c.fillStyle = fill; c.fill(); }
function line(c, pts, color, w, cap = 'round') { c.beginPath(); pts.forEach(([x, y], i) => i ? c.lineTo(x, y) : c.moveTo(x, y)); c.strokeStyle = color; c.lineWidth = w; c.lineCap = cap; c.lineJoin = 'round'; c.stroke(); }

// ── 品（中心が原点、だいたい 1×1 に収まる） ──
const ITEM = {
  薪(c) {
    for (const [x, y] of [[-.2, .16], [.12, .16], [-.04, -.08]]) { box(c, x - .2, y - .12, .5, .24, '#7a5130', .1); dot(c, x + .26, y, .115, '#e2b980'); dot(c, x + .26, y, .055, '#b9864f'); }
    line(c, [[-.12, -.22], [-.12, .3]], '#e9dcc0', .06);
  },
  炭(c) { box(c, -.32, -.06, .64, .36, '#a9835a', .06); for (const [x, y, r] of [[-.17, -.1, .14], [.12, -.13, .16], [-.02, -.2, .13]]) dot(c, x, y, r, '#26242c'); dot(c, .16, -.18, .04, '#5a5866'); line(c, [[-.32, .08], [.32, .08]], '#7e5e3d', .04); },
  水(c) { poly(c, [[-.28, -.16], [.28, -.16], [.21, .32], [-.21, .32]], '#96683e'); dot(c, 0, -.16, .28, '#6fb7cf', .09); line(c, [[-.26, .02], [.26, .02]], '#5e4128', .05); c.beginPath(); c.arc(0, -.16, .27, Math.PI, TAU); c.strokeStyle = '#5e4128'; c.lineWidth = .045; c.stroke(); },
  粉(c) { c.beginPath(); c.moveTo(-.16, -.2); c.bezierCurveTo(-.42, .1, -.34, .36, 0, .34); c.bezierCurveTo(.34, .36, .42, .1, .16, -.2); c.fillStyle = '#efe6d2'; c.fill(); poly(c, [[-.18, -.36], [.18, -.36], [.12, -.18], [-.12, -.18]], '#e0d3b8'); line(c, [[-.14, -.19], [.14, -.19]], '#a5713f', .06); },
  干し魚(c) { for (const y of [-.14, .12]) { dot(c, -.03, y, .27, '#8ba3ad', .1); poly(c, [[.2, y], [.38, y - .12], [.38, y + .12]], '#6d8792'); dot(c, -.2, y - .02, .025, '#20303a'); } line(c, [[-.3, -.3], [-.3, .3]], '#c9a368', .05); },
  羊毛(c) { for (const [x, y, r] of [[-.17, .06, .19], [.17, .06, .19], [0, -.1, .21], [0, .14, .2]]) dot(c, x, y, r, '#fdfbf5'); c.beginPath(); c.arc(0, .02, .12, .4, 4.6); c.strokeStyle = '#d8d0c0'; c.lineWidth = .04; c.stroke(); },
  毛布(c) { box(c, -.34, .04, .68, .2, '#b83c3a', .07); box(c, -.34, -.16, .68, .2, '#d9564c', .07); line(c, [[-.2, -.16], [-.2, .24]], '#f5e3c4', .06, 'butt'); line(c, [[.2, -.16], [.2, .24]], '#f5e3c4', .06, 'butt'); },
  縄(c) { for (const r of [.3, .2]) { c.beginPath(); c.ellipse(0, .02, r, r * .78, 0, 0, TAU); c.strokeStyle = '#cfa869'; c.lineWidth = .1; c.stroke(); c.strokeStyle = '#a27c43'; c.lineWidth = .02; c.stroke(); } line(c, [[.24, .16], [.38, .32]], '#cfa869', .09); },
  釘(c) { for (const [x, a] of [[-.16, -.25], [.02, 0], [.2, .25]]) { c.save(); c.translate(x, 0); c.rotate(a); line(c, [[0, -.22], [0, .3]], '#7f8794', .06); line(c, [[-.08, -.24], [.08, -.24]], '#aab2bd', .07); c.restore(); } },
  薬草(c) { for (const [a, l] of [[-.5, .36], [0, .44], [.5, .36]]) { c.save(); c.translate(0, .26); c.rotate(a); line(c, [[0, 0], [0, -l]], '#4d7c45', .045); for (const k of [.35, .65, .95]) { dot(c, -.07, -l * k, .08, '#6ea558', .04, .5); dot(c, .07, -l * k, .08, '#7fb868', .04, -.5); } c.restore(); } line(c, [[-.08, .2], [.08, .2]], '#e9dcc0', .06); },
  油(c) { c.beginPath(); c.moveTo(-.1, -.2); c.bezierCurveTo(-.36, -.02, -.3, .32, 0, .32); c.bezierCurveTo(.3, .32, .36, -.02, .1, -.2); c.fillStyle = '#7d5334'; c.fill(); box(c, -.12, -.34, .24, .16, '#5e3d25', .04); dot(c, -.11, .02, .06, '#c99a5f', .1); },
  餅(c) { poly(c, [[-.34, .1], [.34, .1], [.26, .28], [-.26, .28]], '#c49259'); dot(c, 0, .06, .25, '#fffdf6', .13); dot(c, 0, -.12, .17, '#fffdf6', .1); dot(c, 0, -.25, .065, '#ef9136'); },
  薬箱(c) { box(c, -.3, -.2, .6, .5, '#8e5a34', .05); box(c, -.3, -.2, .6, .12, '#a8713f', .04); for (const x of [-.17, .17]) for (const y of [.02, .18]) { box(c, x - .11, y - .06, .22, .12, '#c08a52', .02); dot(c, x, y, .02, '#4c2f1c'); } line(c, [[-.12, -.21], [-.1, -.32], [.1, -.32], [.12, -.21]], '#5e3d25', .05); },
};
export function drawItem(c, item, x, y, s) {
  if (!ITEM[item]) return;
  c.save(); c.translate(x, y); c.scale(s, s); ITEM[item](c); c.restore();
}

// ── 村人。足元が (x, y + .22)、頭のてっぺんが y − .78 で、ちょうど 1 ユニット。色だけでなく、形でも見分けられるように描き分ける ──
// wear：服の形、head：髪と被り物、hair：髪の色、sub：帯・襟・前掛けなどの差し色
const LOOKS = {
  アキラ: { wear: 'hanten', head: 'kasa', hair: '#2b2430', sub: '#f3e6cf' }, イツキ: { wear: 'hanten', head: 'band', hair: '#2a2733', sub: '#fbf8f2' },
  カエデ: { wear: 'apron', head: 'braids', hair: '#7a4426', sub: '#fff4df' }, シオン: { wear: 'robe', head: 'bob', hair: '#b4aecb', sub: '#e9d27a' },
  ツバサ: { wear: 'coat', head: 'furcap', hair: '#4a3328', sub: '#a87b4f' }, ナギサ: { wear: 'coat', head: 'knit', hair: '#3b2d33', sub: '#f6efe2' },
  ヒナタ: { wear: 'coat', head: 'hood', hair: '#4a3328', sub: '#fbf8f2' }, マコト: { wear: 'robe', head: 'beard', hair: '#e6e3ea', sub: '#3b4152' },
  ミナト: { wear: 'hanten', head: 'topknot', hair: '#231f2c', sub: '#d9564c' }, ユズル: { wear: 'mino', head: 'kasa', hair: '#3a2f28', sub: '#cda659' },
  リツカ: { wear: 'robe', head: 'zukin', hair: '#2a2230', sub: '#8d3557' }, ワカナ: { wear: 'apron', head: 'bun', hair: '#3a2620', sub: '#f4e9d6' },
};
const SKIN = '#f7dcc4';

const WEAR = {
  coat(c, col, L, side, back) {                       // 毛皮の縁の外套
    cloth(c, col, [-.15, -.34, -.3, -.05, -.27, .13, 0, .2, .27, .13, .3, -.05, .15, -.34], side, back);
    c.save(); shapeCoat(c); c.clip(); c.fillStyle = '#fbf8f2'; c.beginPath(); c.moveTo(-.3, .07); c.quadraticCurveTo(0, .14, .3, .07); c.lineTo(.3, .25); c.lineTo(-.3, .25); c.fill(); c.restore();
    box(c, -.15, -.375, .3, .075, L.sub, .035);
  },
  hanten(c, col, L, side, back) {                     // 半纏と股引き
    for (const k of [-1, 1]) box(c, k * .09 - .075, -.06, .15, .24, '#3d4257', .05);
    cloth(c, col, [-.17, -.34, -.29, -.16, -.25, .02, 0, .06, .25, .02, .29, -.16, .17, -.34], side, true);
    if (!back) { const x = side * .06; line(c, [[x - .1, -.35], [x - .02, -.1], [x - .02, .035]], L.sub, .045, 'butt'); line(c, [[x + .1, -.35], [x + .02, -.1], [x + .02, .035]], L.sub, .045, 'butt'); }
    box(c, -.25, -.1, .5, .05, shade(col, -.45), .02);
  },
  apron(c, col, L, side, back) {                      // 着物と前掛け
    cloth(c, col, [-.13, -.34, -.2, -.1, -.29, .15, 0, .21, .29, .15, .2, -.1, .13, -.34], side, true);
    box(c, -.18, -.16, .36, .07, L.sub, .02);
    if (!back) { const x = side * .07; poly(c, [[x - .12, -.12], [x + .12, -.12], [x + .17, .12], [x - .17, .12]], L.sub); line(c, [[x - .15, .06], [x + .15, .06]], shade(col, -.1), .02); }
    else { poly(c, [[-.1, -.17], [0, -.13], [-.09, -.06]], L.sub); poly(c, [[.1, -.17], [0, -.13], [.09, -.06]], L.sub); }
  },
  robe(c, col, L, side, back) {                       // 裾の長い着物
    cloth(c, col, [-.16, -.34, -.22, -.1, -.2, .17, 0, .21, .2, .17, .22, -.1, .16, -.34], side, true);
    box(c, -.21, -.13, .42, .08, L.sub, .02);
    if (!back) line(c, [[side * .06 - .08, -.35], [side * .06 + .03, -.2], [side * .06 + .03, .18]], shade(col, .45), .03, 'butt');
  },
  mino(c, col, L, side) {                             // 蓑
    cloth(c, col, [-.13, -.3, -.2, -.05, -.18, .17, 0, .21, .18, .17, .2, -.05, .13, -.3], side, true);
    for (const [y, w, h] of [[-.12, .3, .2], [-.34, .24, .28]]) {
      poly(c, [[-w * .5, y], [w * .5, y], [w, y + h], [-w, y + h]], L.sub);
      for (let i = -4; i <= 4; i++) line(c, [[i * w * .12, y + .02], [i * w * .24, y + h + (i % 2 ? .03 : 0)]], i % 2 ? shade(L.sub, -.22) : shade(L.sub, .2), .022);
    }
  },
};
function shapeCoat(c) { c.beginPath(); c.moveTo(-.15, -.34); c.quadraticCurveTo(-.3, -.05, -.27, .13); c.quadraticCurveTo(0, .2, .27, .13); c.quadraticCurveTo(.3, -.05, .15, -.34); c.closePath(); }
function cloth(c, col, [ax, ay, bx, by, cx, cy, dx, dy, ex, ey, fx, fy, gx, gy], side, plain) {      // 輪郭を塗り、右側に影を付ける
  c.beginPath(); c.moveTo(ax, ay); c.quadraticCurveTo(bx, by, cx, cy); c.quadraticCurveTo(dx, dy, ex, ey); c.quadraticCurveTo(fx, fy, gx, gy); c.closePath(); c.fillStyle = col; c.fill();
  c.save(); c.clip(); c.fillStyle = shade(col, -.26); c.beginPath(); c.moveTo(.06, -.4); c.quadraticCurveTo(.12, 0, .06, .25); c.lineTo(.4, .25); c.lineTo(.4, -.4); c.fill();
  if (!plain) { c.fillStyle = shade(col, -.4); c.fillRect(side * .1 - .012, -.3, .024, .5); }
  c.restore();
}

// 被り物は 2 回に分けて呼ぶ（under：顔より後ろ、そうでなければ顔より前）
const HEAD = {
  hood(c, col, L, side, back, under) {
    if (under) { c.beginPath(); c.moveTo(-.19, -.36); c.bezierCurveTo(-.27, -.7, -.1, -.79, side * -.02, -.78); c.bezierCurveTo(.14, -.77, .26, -.66, .19, -.36); c.quadraticCurveTo(0, -.27, -.19, -.36); c.fillStyle = col; c.fill(); }
    else if (!back) { c.beginPath(); c.ellipse(side * .05, -.5, .135, .145, 0, 0, TAU); c.strokeStyle = L.sub; c.lineWidth = .045; c.stroke(); }
  },
  kasa(c, col, L, side, back, under) {                // 菅笠
    if (under) { dot(c, 0, -.47, .165, L.hair, .15); return; }
    c.beginPath(); c.moveTo(-.36, -.55); c.quadraticCurveTo(-.12, -.68, 0, -.79); c.quadraticCurveTo(.12, -.68, .36, -.55); c.quadraticCurveTo(0, -.46, -.36, -.55); c.fillStyle = '#d8b56a'; c.fill();
    c.beginPath(); c.moveTo(0, -.79); c.quadraticCurveTo(.12, -.68, .36, -.55); c.quadraticCurveTo(.18, -.5, .06, -.505); c.closePath(); c.fillStyle = '#b48d45'; c.fill();
    for (const x of [-.2, -.08]) line(c, [[x * .1, -.77], [x, -.52]], '#a98341', .014);
  },
  band(c, col, L, side, back, under) {                // 短い髪に鉢巻き
    if (under) { dot(c, 0, -.56, .185, L.hair, .185); return; }
    if (!back) { c.beginPath(); c.moveTo(side * .05 - .14, -.55); c.quadraticCurveTo(side * .05, -.68, side * .05 + .14, -.55); c.quadraticCurveTo(.18, -.75, 0, -.76); c.quadraticCurveTo(-.18, -.75, side * .05 - .14, -.55); c.fillStyle = L.hair; c.fill(); }
    line(c, [[-.175, -.59], [0, -.62], [.175, -.59]], L.sub, .05, 'butt'); line(c, [[.16, -.6], [.27, -.66]], L.sub, .035); line(c, [[.16, -.59], [.27, -.55]], L.sub, .035);
  },
  braids(c, col, L, side, back, under) {              // 二つに編んだ髪
    if (under) { dot(c, 0, -.56, .195, L.hair, .2); for (const k of [-1, 1]) for (let i = 0; i < 4; i++) dot(c, k * (.17 + i * .012), -.42 + i * .075, .05 - i * .004, i % 2 ? shade(L.hair, .15) : L.hair); for (const k of [-1, 1]) dot(c, k * .21, -.13, .035, col); return; }
    if (!back) fringe(c, L, side);
  },
  bob(c, col, L, side, back, under) {                 // 肩までの白銀の髪
    if (under) { c.beginPath(); c.moveTo(-.2, -.34); c.bezierCurveTo(-.27, -.66, -.14, -.78, 0, -.78); c.bezierCurveTo(.14, -.78, .27, -.66, .2, -.34); c.closePath(); c.fillStyle = L.hair; c.fill(); return; }
    if (!back) fringe(c, L, side); else line(c, [[0, -.74], [0, -.38]], shade(L.hair, -.15), .015);
    dot(c, .15, -.67, .035, L.sub);
  },
  furcap(c, col, L, side, back, under) {              // 耳あての付いた毛皮の帽子
    if (under) { dot(c, 0, -.5, .17, L.hair, .17); return; }
    c.beginPath(); c.moveTo(-.18, -.58); c.quadraticCurveTo(-.17, -.78, 0, -.78); c.quadraticCurveTo(.17, -.78, .18, -.58); c.closePath(); c.fillStyle = shade(L.sub, -.3); c.fill();
    box(c, -.21, -.65, .42, .11, L.sub, .05); for (const k of [-1, 1]) box(c, k * .185 - .045, -.6, .09, .22, L.sub, .045);
    for (let i = -3; i <= 3; i++) line(c, [[i * .055, -.64], [i * .058, -.57]], shade(L.sub, .25), .014);
  },
  knit(c, col, L, side, back, under) {                // 玉の付いた毛糸の帽子
    if (under) { dot(c, 0, -.5, .175, L.hair, .18); return; }
    c.beginPath(); c.moveTo(-.18, -.57); c.quadraticCurveTo(-.17, -.74, 0, -.74); c.quadraticCurveTo(.17, -.74, .18, -.57); c.closePath(); c.fillStyle = shade(col, -.2); c.fill();
    for (const x of [-.09, 0, .09]) line(c, [[x, -.72], [x * 1.25, -.6]], shade(col, .25), .018);
    box(c, -.195, -.625, .39, .075, L.sub, .035); dot(c, 0, -.745, .055, L.sub);
  },
  beard(c, col, L, side, back, under) {               // 白い髭の年長者
    if (under) { dot(c, 0, -.53, .185, L.hair, .17); return; }
    if (back) { dot(c, 0, -.64, .13, SKIN, .09); return; }
    const x = side * .05; dot(c, x, -.66, .12, SKIN, .08);
    c.beginPath(); c.moveTo(x - .125, -.47); c.quadraticCurveTo(x - .13, -.27, x, -.2); c.quadraticCurveTo(x + .13, -.27, x + .125, -.47); c.quadraticCurveTo(x, -.4, x - .125, -.47); c.fillStyle = L.hair; c.fill();
    for (const k of [-1, 1]) line(c, [[x + k * .025, -.55], [x + k * .08, -.565]], L.hair, .025);
  },
  topknot(c, col, L, side, back, under) {             // 結い上げた髪
    if (under) { dot(c, 0, -.54, .18, L.hair, .185); dot(c, side * -.04, -.735, .055, L.hair, .05); return; }
    if (!back) fringe(c, L, side, .5);
    box(c, side * -.04 - .04, -.72, .08, .03, L.sub, .01);
  },
  zukin(c, col, L, side, back, under) {               // 肩まで垂れる頭巾
    if (under) { c.beginPath(); c.moveTo(-.25, -.25); c.bezierCurveTo(-.26, -.68, -.16, -.78, 0, -.78); c.bezierCurveTo(.16, -.78, .26, -.68, .25, -.25); c.quadraticCurveTo(0, -.2, -.25, -.25); c.fillStyle = shade(col, .25); c.fill(); if (back) line(c, [[-.19, -.36], [0, -.31], [.19, -.36]], L.sub, .03); return; }
    if (!back) { fringe(c, L, side, .6); c.beginPath(); c.ellipse(side * .05, -.51, .145, .155, 0, Math.PI * .95, TAU * 1.02); c.strokeStyle = L.sub; c.lineWidth = .03; c.stroke(); }
  },
  bun(c, col, L, side, back, under) {                 // 団子に結った髪とかんざし
    if (under) { dot(c, 0, -.54, .185, L.hair, .185); dot(c, side * -.1, -.71, .08, L.hair, .07); return; }
    if (!back) fringe(c, L, side);
    line(c, [[side * -.1 - .11, -.76], [side * -.1 + .1, -.68]], '#d9a441', .022); dot(c, side * -.1 - .11, -.76, .025, '#e5533d');
  },
};
function fringe(c, L, side, k = 1) { const x = side * .05; c.beginPath(); c.ellipse(x, -.55, .13, .085 * k, 0, Math.PI, TAU); c.fillStyle = L.hair; c.fill(); }

// 立ち姿。dead なら目を閉じ、色を沈める
function figure(c, name, { side = 0, back = false, dead = false } = {}) {
  const L = LOOKS[name] || LOOKS.ヒナタ, base = COLORS[name] || '#888', col = dead ? shade(base, -.18) : base;
  WEAR[L.wear](c, col, L, side, back);
  HEAD[L.head](c, col, L, side, back, true);
  if (!back) {
    const fx = side * .05;
    dot(c, fx, -.5, .125, dead ? '#e6d2c4' : SKIN, .135);
    if (L.head === 'hood') { c.beginPath(); c.ellipse(fx, -.555, .115, .075, 0, Math.PI, TAU); c.fillStyle = L.hair; c.fill(); }
    const ex = fx + side * .03;
    if (dead) for (const k of [-.05, .05]) line(c, [[k - .025, -.49], [k + .025, -.49]], '#5a4650', .014);
    else {
      for (const k of side ? [-.03, .055] : [-.048, .048]) dot(c, ex + k * (side || 1), -.49, .015, '#2c2028', .022);
      dot(c, ex - .075, -.45, .022, 'rgba(230,110,90,.45)', .015); dot(c, ex + .075, -.45, .022, 'rgba(230,110,90,.45)', .015);
    }
  }
  HEAD[L.head](c, col, L, side, back, false);
}

export function drawVillager(c, x, y, o) {
  const { name, angle = Math.PI / 2, moving, t = 0, item, seed = 0 } = o;
  const dx = Math.cos(angle), dy = Math.sin(angle), back = dy < -.75, side = Math.abs(dx) > .45 ? Math.sign(dx) : 0;
  const step = moving ? Math.sin(t * 13 + seed) : 0, bob = moving ? Math.abs(step) * .025 : Math.sin(t * 1.8 + seed) * .006;
  c.save(); c.translate(x, y);
  dot(c, 0, .21, .27, 'rgba(40,30,70,.28)', .085);
  for (const [k, s] of [[-1, step], [1, -step]]) box(c, k * .1 - .065 + side * s * .05, .08 + Math.min(0, s) * .05, .13, .14, '#3a2a2a', .05);
  c.translate(0, -bob);
  if (item && back) drawItem(c, item, side * .1, -.2, .42);
  figure(c, name, { side, back });
  if (item && !back) {
    drawItem(c, item, side * .15, -.06, .46);
    dot(c, side * .15 - .16, -.03, .045, SKIN); dot(c, side * .15 + .16, -.03, .045, SKIN);
  }
  c.restore();
}

export function drawBody(c, x, y, name) {
  c.save(); c.translate(x, y + .05);
  dot(c, .05, .12, .42, 'rgba(150,28,36,.55)', .17); dot(c, -.3, .2, .1, 'rgba(150,28,36,.5)', .05); dot(c, .42, .02, .07, 'rgba(150,28,36,.5)', .04);
  c.rotate(-Math.PI / 2 + .12); c.scale(.96, .96); c.translate(.02, .28);
  for (const k of [-1, 1]) box(c, k * .1 - .06, .1, .12, .13, '#3a2a2a', .05);
  figure(c, name, { dead: true });
  c.restore();
}

// カラス。影は地面、体は少し上。生きている人には見えない
export function drawCrow(c, x, y, o) {
  const { angle = 0, moving, t = 0, item, seed = 0 } = o, f = Math.cos(angle) < 0 ? -1 : 1;
  const flap = moving ? Math.sin(t * 15 + seed) : Math.sin(t * 3 + seed) * .25 + .35, lift = .5 + Math.sin(t * 2.4 + seed) * .03;
  c.save(); c.translate(x, y); dot(c, 0, .16, .2, 'rgba(30,24,60,.3)', .06); c.translate(0, -lift + .16); c.scale(f, 1);
  if (item) { drawItem(c, item, .02, .3, .4); line(c, [[-.02, .1], [.0, .2]], '#3a3550', .025); line(c, [[.05, .1], [.04, .2]], '#3a3550', .025); }
  poly(c, [[-.2, .02], [-.46, -.03], [-.5, .06], [-.42, .1], [-.2, .1]], '#191829');
  c.beginPath(); c.ellipse(0, .02, .25, .125, -.12, 0, TAU); c.fillStyle = '#24233a'; c.fill();
  dot(c, .22, -.1, .105, '#24233a'); poly(c, [[.29, -.15], [.46, -.08], [.29, -.045]], '#c89b45'); dot(c, .245, -.12, .022, '#ffd76e'); dot(c, .25, -.12, .01, '#14121f');
  for (const [k, col] of [[-.05, '#191829'], [.03, '#302f4d']]) { c.beginPath(); c.moveTo(.1 + k, -.04); c.quadraticCurveTo(-.02 + k, -.12 - flap * .34, -.3 + k, -.06 - flap * .4); c.quadraticCurveTo(-.2 + k, .02 - flap * .08, -.12 + k, .06); c.closePath(); c.fillStyle = col; c.fill(); }
  c.restore();
}

export function drawWolf(c, x, y, o) {
  const { angle = 0, moving, t = 0, shake = 0 } = o;
  const f = Math.cos(angle) < 0 ? -1 : 1, run = moving ? Math.sin(t * 17) : 0;
  c.save(); c.translate(x + Math.sin(t * 60) * shake, y + .05);
  dot(c, 0, .16, .55, 'rgba(30,20,60,.35)', .12);
  c.scale(f, 1); c.translate(0, -Math.abs(run) * .05);
  const fur = '#3b3a4d', dark = '#26253a', light = '#6b6a82';
  // 脚
  for (const [lx, k, col] of [[-.34, 1, dark], [.24, -1, dark], [-.26, -1, fur], [.33, 1, fur]])
    line(c, [[lx, -.14], [lx + run * k * .13, .02], [lx + run * k * .2, .15]], col, .1);
  // 尾
  c.beginPath(); c.moveTo(-.42, -.3); c.bezierCurveTo(-.66, -.42 - run * .05, -.82, -.24, -.86, -.06); c.bezierCurveTo(-.7, -.1, -.56, -.1, -.4, -.14); c.fillStyle = dark; c.fill();
  // 胴
  c.beginPath(); c.moveTo(-.5, -.2); c.bezierCurveTo(-.48, -.44, -.2, -.46, .02, -.44); c.bezierCurveTo(.12, -.58, .3, -.6, .42, -.5); c.bezierCurveTo(.5, -.3, .42, -.08, .26, -.05); c.bezierCurveTo(0, -.12, -.2, -.02, -.4, -.05); c.closePath(); c.fillStyle = fur; c.fill();
  // たてがみ
  for (const [mx, my] of [[-.08, -.45], [.03, -.5], [.14, -.56], [.24, -.58]]) poly(c, [[mx - .05, my + .06], [mx - .02, my - .09], [mx + .09, my + .04]], dark);
  c.beginPath(); c.moveTo(.18, -.12); c.quadraticCurveTo(.36, -.1, .4, -.3); c.quadraticCurveTo(.3, -.2, .16, -.22); c.fillStyle = light; c.fill();
  // 頭
  poly(c, [[.36, -.62], [.4, -.84], [.52, -.64]], dark); poly(c, [[.46, -.62], [.54, -.82], [.61, -.6]], fur);
  c.beginPath(); c.moveTo(.32, -.5); c.bezierCurveTo(.36, -.7, .56, -.7, .63, -.56); c.lineTo(.84, -.47); c.quadraticCurveTo(.86, -.4, .78, -.38); c.lineTo(.6, -.34); c.quadraticCurveTo(.42, -.3, .32, -.5); c.fillStyle = fur; c.fill();
  poly(c, [[.6, -.36], [.8, -.4], [.72, -.31]], '#8d2430'); poly(c, [[.72, -.39], [.75, -.31], [.78, -.39]], '#fff'); poly(c, [[.64, -.38], [.665, -.31], [.69, -.385]], '#fff');
  dot(c, .84, -.465, .03, '#14121f');
  dot(c, .575, -.545, .075, 'rgba(255,190,60,.35)'); dot(c, .575, -.545, .034, '#ffd25a'); dot(c, .582, -.545, .014, '#2b1500');
  c.restore();
}

// 変身の途中：人の影が揺れて、黒い煙に包まれる
export function drawChanging(c, x, y, o, k) {
  const { t = 0 } = o;
  drawVillager(c, x + Math.sin(t * 55) * .03, y, o);
  for (let i = 0; i < 9; i++) {
    const a = i / 9 * TAU + t * 2.4, r = .34 - k * .1;
    dot(c, x + Math.cos(a) * r, y - .28 + Math.sin(a) * r * 1.1, .13 + .05 * Math.sin(t * 9 + i * 2), `rgba(38,32,58,${.35 + k * .4})`);
  }
}

// ── 木・岩（マスの左上が原点） ──
function drawTree(c, r) {
  const w = .62 + r() * .1, h = 1.62 + r() * .25, lean = (r() - .5) * .05;
  dot(c, .5, .88, .42, 'rgba(50,40,90,.22)', .13);
  box(c, .44, .7, .13, .22, '#5a3d2c', .03);
  const greens = r() < .5 ? ['#1f5148', '#2a6656', '#37796280'] : ['#26543d', '#33694a', '#40805980'];
  for (let i = 0; i < 3; i++) {
    const base = .82 - i * .42 * h / 1.7, half = w * (1 - i * .24), top = base - .74;
    c.beginPath(); c.moveTo(.5 + lean * i, top); c.quadraticCurveTo(.5 + half * .35, base - .22, .5 + half, base - .02); c.quadraticCurveTo(.5, base + .14, .5 - half, base - .02); c.quadraticCurveTo(.5 - half * .35, base - .22, .5 + lean * i, top);
    c.fillStyle = greens[0]; c.fill();
    c.save(); c.clip();
    c.fillStyle = greens[1]; c.beginPath(); c.moveTo(.5 + lean * i, top); c.quadraticCurveTo(.5 - half * .1, base - .2, .5 - half * .3, base + .15); c.lineTo(.5 - half * 1.1, base + .15); c.lineTo(.5 - half * 1.1, top); c.fill();
    c.fillStyle = '#f7f6fb'; c.beginPath(); c.moveTo(.5 + lean * i, top - .02); c.quadraticCurveTo(.5 - half * .5, base - .26, .5 - half * 1.05, base - .03); c.quadraticCurveTo(.5 - half * .62, base - .1, .5 - half * .42, base - .05); c.quadraticCurveTo(.5 - half * .2, base - .3, .5 + half * .1, base - .26); c.quadraticCurveTo(.5 + half * .2, base - .4, .5 + lean * i, top); c.fill();
    c.restore();
  }
}
function drawRock(c, r) {
  dot(c, .52, .82, .5, 'rgba(50,40,90,.22)', .14);
  poly(c, [[.02, .8], [.1, .34], [.36, .06], [.7, .1], [.94, .4], [1, .8], [.6, .92], [.3, .92]], '#837f94');
  poly(c, [[.6, .3], [.94, .4], [1, .8], [.6, .92], [.52, .6]], '#686379');
  c.beginPath(); c.moveTo(.08, .4); c.quadraticCurveTo(.2, .02, .5, -.02); c.quadraticCurveTo(.86, 0, .95, .42); c.quadraticCurveTo(.76, .3, .66, .36); c.quadraticCurveTo(.5, .2, .36, .34); c.quadraticCurveTo(.2, .28, .08, .4); c.fillStyle = '#f7f6fb'; c.fill();
}

// ── 背の高い物（場所によって姿を変える。マスの左上が原点） ──
function drawTall(c, place, r) {
  box(c, .02, .78, .96, .2, 'rgba(40,20,20,.25)', .1);
  if (place === '牧舎') {                                        // 干し草
    box(c, .04, -.2, .92, 1.12, '#d9ab4a', .16); box(c, .04, .36, .92, .56, '#bd8d35', .12);
    for (let i = 0; i < 16; i++) { const x = .1 + r() * .8, y = -.12 + r() * .95; line(c, [[x, y], [x + (r() - .5) * .16, y + .1]], r() < .5 ? '#f1cd74' : '#9c7228', .025); }
    line(c, [[.05, .28], [.95, .28]], '#8a6226', .05);
  } else if (place === '集会所') {                                // 柱
    box(c, .22, -.3, .56, 1.2, '#7b4a2e', .08); box(c, .22, .3, .56, .6, '#5f3722', .06); box(c, .18, -.34, .64, .14, '#95603c', .05); line(c, [[.36, -.1], [.36, .8]], '#8f5a38', .04);
  } else if (place === '鍛冶場') {                                // 炉
    box(c, .02, -.26, .96, 1.18, '#6e6776', .1); box(c, .02, .3, .96, .62, '#575063', .08); box(c, .24, .42, .52, .42, '#241a24', .16); dot(c, .5, .76, .2, '#ff8a2c', .1); dot(c, .5, .78, .1, '#ffe08a', .05);
  } else if (place === '機織り小屋') {                              // 反物
    for (const [i, col] of ['#c8493b', '#3c6fa3', '#e2ae3a'].entries()) { box(c, .06, .52 - i * .34, .88, .32, col, .14); dot(c, .9, .68 - i * .34, .09, shade(col, .45), .14); }
  } else if (place === '薬師の家') {                               // 薬瓶の棚
    box(c, .02, -.3, .96, 1.22, '#7a4d2f', .05); for (const y of [-.2, .18, .54]) { box(c, .09, y, .82, .3, '#43281a', .02); for (let i = 0; i < 3; i++) box(c, .14 + i * .27, y + .08, .18, .22, ['#6fae7a', '#d9a34a', '#7f93c9', '#c96a5a'][Math.floor(r() * 4)], .05); }
  } else {                                                      // 米俵・木箱
    box(c, .03, .3, .94, .62, '#94663d', .06); box(c, .1, -.24, .8, .58, '#b17d4b', .06);
    line(c, [[.03, .6], [.97, .6]], '#6b4527', .04); line(c, [[.1, .05], [.9, .05]], '#7d5431', .04); line(c, [[.5, -.24], [.5, .92]], '#7d5431', .035);
  }
}

// ── 台（中心が原点）。動かない部分は地図に焼き込み、動く部分は animate で上に描く ──
const STATION = {
  chop(c) { dot(c, 0, .28, .44, 'rgba(50,40,90,.22)', .13); box(c, -.36, -.12, .72, .44, '#7a5130', .1); dot(c, 0, -.12, .36, '#dcb27c', .16); dot(c, 0, -.12, .2, '#c5945c', .09); line(c, [[.04, -.16], [.34, -.62]], '#8a5a34', .07); poly(c, [[-.04, -.24], [.14, -.1], [.02, -.02], [-.16, -.14]], '#b9c2cc'); for (const [x, y] of [[-.55, .3], [.52, .34]]) { box(c, x - .16, y - .07, .36, .15, '#8b5d38', .06); dot(c, x + .19, y, .07, '#e2b980'); } },
  kiln(c) { dot(c, 0, .42, .62, 'rgba(50,40,90,.25)', .14); c.beginPath(); c.moveTo(-.56, .42); c.bezierCurveTo(-.62, -.5, -.3, -.82, 0, -.82); c.bezierCurveTo(.3, -.82, .62, -.5, .56, .42); c.fillStyle = '#9a6a55'; c.fill(); c.beginPath(); c.moveTo(.1, -.82); c.bezierCurveTo(.4, -.7, .62, -.4, .56, .42); c.lineTo(.2, .42); c.fillStyle = '#7d5244'; c.fill(); c.beginPath(); c.moveTo(-.44, -.4); c.quadraticCurveTo(-.2, -.88, 0, -.86); c.quadraticCurveTo(.26, -.86, .46, -.4); c.quadraticCurveTo(.2, -.54, 0, -.44); c.quadraticCurveTo(-.24, -.54, -.44, -.4); c.fillStyle = '#f7f6fb'; c.fill(); c.beginPath(); c.arc(0, .42, .24, Math.PI, 0); c.fillStyle = '#2a1a20'; c.fill(); },
  millstone(c) { dot(c, 0, .3, .5, 'rgba(40,20,20,.25)', .14); dot(c, 0, .16, .48, '#7f7b8c', .26); dot(c, 0, -.06, .42, '#a9a5b5', .22); dot(c, 0, -.06, .1, '#4c4859', .05); line(c, [[.24, -.08], [.24, -.42]], '#8a5a34', .08); for (let i = 0; i < 8; i++) { const a = i / 8 * TAU; line(c, [[Math.cos(a) * .15, -.06 + Math.sin(a) * .08], [Math.cos(a) * .36, -.06 + Math.sin(a) * .19]], '#8b8798', .025); } },
  waterwheel(c) { box(c, -.4, .1, .8, .26, '#6b4527', .05); line(c, [[-.5, -.12], [.7, -.12]], '#8a5a34', .18); for (const x of [-.24, .2]) { dot(c, x, -.12, .3, '#a8713f', .34); dot(c, x, -.12, .2, '#7a4f2d', .23); dot(c, x, -.12, .07, '#d3a067', .08); } },
  net(c) { line(c, [[-.42, .4], [-.42, -.6]], '#7a5130', .09); line(c, [[.42, .4], [.42, -.6]], '#7a5130', .09); line(c, [[-.5, -.52], [.5, -.52]], '#8f6540', .07); c.strokeStyle = 'rgba(236,228,205,.95)'; c.lineWidth = .025; c.beginPath(); for (let i = -4; i <= 4; i++) { c.moveTo(i * .1, -.5); c.lineTo(i * .1 + .16, .2); c.moveTo(i * .1, -.5); c.lineTo(i * .1 - .16, .2); } c.stroke(); for (const [x, y] of [[-.18, -.12], [.14, .02], [.22, -.28]]) { dot(c, x, y, .11, '#9fb6c0', .045, .4); } },
  mooring(c) { c.save(); c.translate(-.2, -.5); c.beginPath(); c.moveTo(-1.1, -.12); c.quadraticCurveTo(0, .46, 1.2, -.12); c.quadraticCurveTo(.9, .52, 0, .5); c.quadraticCurveTo(-.9, .52, -1.1, -.12); c.fillStyle = '#7a4d2f'; c.fill(); c.beginPath(); c.moveTo(-1.02, -.1); c.quadraticCurveTo(0, .4, 1.1, -.1); c.quadraticCurveTo(0, .16, -1.02, -.1); c.fillStyle = '#4c2f1f'; c.fill(); line(c, [[-.4, .08], [.4, .06]], '#a8713f', .09); c.restore(); line(c, [[0, .4], [0, -.2]], '#5e3f28', .16); dot(c, 0, -.22, .08, '#f7f6fb', .05); line(c, [[-.07, .02], [.07, .07]], '#cfa869', .06); line(c, [[-.05, .05], [-.5, -.2]], '#cfa869', .035); },
  hearth(c) { box(c, -.62, -.5, 1.24, 1.06, '#4b3428', .08); box(c, -.5, -.38, 1, .82, '#8d8799', .05); box(c, -.42, -.3, .84, .66, '#3a3038', .04); for (const [x, y, a] of [[-.12, .1, .5], [.14, .08, -.6], [0, .16, .05]]) { c.save(); c.translate(x, y); c.rotate(a); box(c, -.24, -.05, .48, .1, '#5a3a28', .05); c.restore(); } },
  bedding(c) { box(c, -.48, -.8, .96, 1.24, '#7a4d2f', .05); for (const [i, cols] of [['#d9564c', '#eee4d2'], ['#3c6fa3', '#e2ae3a'], ['#eee4d2', '#6ea07a']].entries()) { box(c, -.41, -.72 + i * .38, .82, .32, '#3f2618', .02); box(c, -.38, -.58 + i * .38, .76, .1, cols[0], .04); box(c, -.38, -.5 + i * .38, .76, .1, cols[1], .04); } },
  well(c) { dot(c, 0, .36, .6, 'rgba(50,40,90,.22)', .15); dot(c, 0, .12, .52, '#7d788d', .34); dot(c, 0, -.04, .52, '#a8a3b5', .32); dot(c, 0, -.04, .37, '#22304a', .22); dot(c, 0, .0, .3, '#3f6d8c', .15); for (const x of [-.46, .46]) line(c, [[x, .06], [x, -.86]], '#6b4527', .09); poly(c, [[-.7, -.78], [0, -1.22], [.7, -.78]], '#7a4430'); poly(c, [[-.74, -.8], [0, -1.32], [.74, -.8], [.5, -.86], [0, -1.12], [-.46, -.86]], '#f7f6fb'); line(c, [[-.46, -.62], [.46, -.62]], '#8a5a34', .06); line(c, [[.08, -.62], [.08, -.2]], '#cfa869', .03); box(c, 0, -.28, .17, .15, '#96683e', .03); },
  beacon(c) { dot(c, 0, .36, .42, 'rgba(40,20,20,.25)', .1); for (const x of [-.26, .26]) line(c, [[x, .38], [x * .3, -.14]], '#40394a', .07); line(c, [[0, .34], [0, -.1]], '#40394a', .07); poly(c, [[-.42, -.42], [.42, -.42], [.26, -.08], [-.26, -.08]], '#57505f'); dot(c, 0, -.42, .42, '#2d2734', .12); },
  herbs(c) { dot(c, 0, .22, .5, '#fbfaff', .26); for (const [x, y] of [[-.28, .16], [0, .26], [.27, .14], [-.08, 0]]) drawItem(c, '薬草', x, y - .14, .55); dot(c, -.3, .28, .16, '#fbfaff', .07); dot(c, .2, .34, .2, '#fbfaff', .08); },
  altar(c) { box(c, -.46, -.08, .92, .46, '#8c2f2a', .04); box(c, -.52, -.16, 1.04, .14, '#b5433a', .03); for (const x of [-.34, .34]) { box(c, x - .05, -.42, .1, .27, '#f3efe6', .03); poly(c, [[x, -.42], [x - .035, -.5], [x, -.6], [x + .035, -.5]], '#ffc145'); } box(c, -.12, -.36, .24, .2, '#c49259', .02); },
  mortar(c) { box(c, -.46, .04, .92, .32, '#8e5a34', .05); c.beginPath(); c.moveTo(-.4, -.08); c.quadraticCurveTo(0, .26, .4, -.08); c.quadraticCurveTo(.3, .16, 0, .16); c.quadraticCurveTo(-.3, .16, -.4, -.08); c.fillStyle = '#5b5667'; c.fill(); dot(c, 0, -.14, .2, '#8d879b'); dot(c, 0, -.14, .06, '#474252'); line(c, [[-.3, -.14], [.3, -.14]], '#8a5a34', .06); },
  medicine(c) { box(c, -.48, -.8, .96, 1.24, '#8e5a34', .05); for (let i = 0; i < 3; i++) for (let j = 0; j < 4; j++) { box(c, -.42 + i * .285, -.72 + j * .28, .25, .23, '#b57f4a', .02); dot(c, -.295 + i * .285, -.6 + j * .28, .025, '#3f2618'); } },
  anvil(c) { box(c, -.26, .08, .52, .32, '#7a5130', .05); poly(c, [[-.56, -.26], [.38, -.26], [.38, -.06], [.16, 0], [.2, .1], [-.2, .1], [-.16, 0], [-.3, -.08]], '#4a4756'); poly(c, [[-.56, -.26], [.38, -.26], [.38, -.2], [-.44, -.2]], '#8f8c9e'); line(c, [[.1, -.34], [.42, -.52]], '#8a5a34', .06); box(c, -.02, -.44, .2, .15, '#6c697b', .03); },
  coalbin(c) { box(c, -.44, -.1, .88, .48, '#7a5130', .04); for (const [x, y, r] of [[-.24, -.14, .16], [.06, -.2, .19], [.28, -.12, .14], [-.06, -.08, .15]]) dot(c, x, y, r, '#28252f'); line(c, [[-.44, .12], [.44, .12]], '#5a3a22', .04); },
  trough(c) { poly(c, [[-.52, -.12], [.52, -.12], [.42, .32], [-.42, .32]], '#7a5130'); dot(c, 0, -.12, .5, '#5e3f28', .13); dot(c, 0, -.11, .43, '#7cc0d4', .09); },
  sheep(c) { for (const x of [-.46, 0, .46]) line(c, [[x, .4], [x, -.02]], '#8f6540', .07); line(c, [[-.5, .28], [.5, .28]], '#a5774b', .06); line(c, [[-.5, .1], [.5, .1]], '#a5774b', .06); },
  shelf(c) { box(c, -.48, -.8, .96, 1.24, '#7a4d2f', .05); for (const y of [-.7, -.3, .08]) box(c, -.41, y, .82, .32, '#3f2618', .02); drawItem(c, '粉', -.22, -.52, .34); drawItem(c, '粉', .06, -.52, .34); drawItem(c, '干し魚', -.1, -.13, .4); drawItem(c, '粉', .24, .26, .32); drawItem(c, '干し魚', -.16, .25, .38); },
  oil(c) { dot(c, 0, .34, .36, 'rgba(40,20,20,.25)', .1); c.beginPath(); c.moveTo(-.3, -.36); c.quadraticCurveTo(-.42, 0, -.3, .34); c.lineTo(.3, .34); c.quadraticCurveTo(.42, 0, .3, -.36); c.fillStyle = '#93633a'; c.fill(); dot(c, 0, -.36, .3, '#b98a56', .1); for (const y of [-.2, .18]) line(c, [[-.35, y], [.35, y]], '#4b4552', .055); dot(c, .02, .06, .05, '#3b2718'); },
  mochi(c) { box(c, -.44, -.04, .88, .4, '#a8713f', .04); box(c, -.38, -.12, .76, .14, '#7d5431', .02); for (const x of [-.22, 0, .22]) { dot(c, x, -.13, .12, '#fffdf6', .08); } line(c, [[-.44, .16], [.44, .16]], '#7d5431', .04); },
  spindle(c) { box(c, -.44, .16, .88, .1, '#7a5130', .03); for (const x of [-.34, .34]) line(c, [[x, .2], [x, .4]], '#7a5130', .07); c.beginPath(); c.arc(-.1, -.12, .34, 0, TAU); c.strokeStyle = '#a5713f'; c.lineWidth = .06; c.stroke(); for (let i = 0; i < 6; i++) { const a = i / 6 * TAU; line(c, [[-.1, -.12], [-.1 + Math.cos(a) * .33, -.12 + Math.sin(a) * .33]], '#c08a52', .025); } drawItem(c, '羊毛', .36, .04, .36); },
  loom(c) { for (const x of [-.44, .44]) line(c, [[x, .42], [x, -.84]], '#7a4d2f', .1); line(c, [[-.5, -.78], [.5, -.78]], '#94623c', .1); line(c, [[-.5, .16], [.5, .16]], '#94623c', .09); for (let i = -7; i <= 7; i++) line(c, [[i * .052, -.74], [i * .052, .12]], '#f1ead9', .018); box(c, -.38, -.2, .76, .34, '#c8493b', .01); for (const y of [-.12, .04]) line(c, [[-.38, y], [.38, y]], '#f5d79a', .035, 'butt'); },
  ropes(c) { line(c, [[-.4, .38], [-.4, -.4]], '#7a5130', .08); line(c, [[.4, .38], [.4, -.4]], '#7a5130', .08); line(c, [[-.46, -.34], [.46, -.34]], '#94623c', .07); for (const x of [-.22, 0, .22]) { c.beginPath(); c.ellipse(x, -.1, .08, .23, 0, 0, TAU); c.strokeStyle = '#cfa869'; c.lineWidth = .06; c.stroke(); } drawItem(c, '縄', .05, .28, .4); },
};
// 鐘のない村では、同じ場所に石灯籠が立つ（通れない場所は、どちらの決まりでも同じ）
export function drawLantern(c, x, y, t) {
  c.save(); c.translate(x, y);
  dot(c, 0, .36, .34, 'rgba(50,40,90,.22)', .1);
  poly(c, [[-.24, .4], [.24, .4], [.18, .26], [-.18, .26]], '#6f6b80'); box(c, -.09, -.16, .18, .44, '#8b879c', .03); box(c, .01, -.16, .08, .44, '#6f6b80', .02);
  poly(c, [[-.2, -.16], [.2, -.16], [.15, -.24], [-.15, -.24]], '#a19db1'); box(c, -.16, -.5, .32, .27, '#7a768b', .03);
  const k = .85 + Math.sin(t * 5 + x) * .08 + Math.sin(t * 11.3 + y) * .05;
  box(c, -.1, -.46, .2, .19, `rgba(255,${Math.round(196 * k)},92,1)`, .03); line(c, [[0, -.46], [0, -.27]], '#5b576b', .02, 'butt');
  poly(c, [[-.3, -.5], [.3, -.5], [.12, -.68], [-.12, -.68]], '#8b879c'); c.beginPath(); c.moveTo(-.31, -.52); c.quadraticCurveTo(-.1, -.76, 0, -.78); c.quadraticCurveTo(.1, -.76, .31, -.52); c.quadraticCurveTo(0, -.62, -.31, -.52); c.fillStyle = '#f7f6fb'; c.fill();
  c.restore();
}
export function drawBell(c, x, y) {
  c.save(); c.translate(x, y);
  dot(c, 0, .36, .46, 'rgba(50,40,90,.22)', .11);
  for (const x of [-.42, .42]) line(c, [[x, .4], [x * .86, -.86]], '#b5372c', .1);
  line(c, [[-.56, -.84], [.56, -.84]], '#b5372c', .11); line(c, [[-.42, -.6], [.42, -.6]], '#94291f', .06);
  c.beginPath(); c.moveTo(-.58, -.9); c.quadraticCurveTo(0, -1.05, .58, -.9); c.lineTo(.54, -.84); c.quadraticCurveTo(0, -.96, -.54, -.84); c.fillStyle = '#f7f6fb'; c.fill();
  c.restore();
}
export function drawBellBody(c, x, y, swing) {
  c.save(); c.translate(x, y - .6); c.rotate(swing);
  line(c, [[0, 0], [0, .1]], '#4b4552', .05);
  c.beginPath(); c.moveTo(-.12, .1); c.quadraticCurveTo(-.2, .3, -.25, .54); c.lineTo(.25, .54); c.quadraticCurveTo(.2, .3, .12, .1); c.quadraticCurveTo(0, .04, -.12, .1); c.fillStyle = '#c99a35'; c.fill();
  c.beginPath(); c.moveTo(.04, .08); c.quadraticCurveTo(.16, .28, .16, .54); c.lineTo(.25, .54); c.quadraticCurveTo(.2, .3, .12, .1); c.fillStyle = '#9a7022'; c.fill();
  box(c, -.27, .5, .54, .07, '#e4bd5c', .02); dot(c, 0, .6, .045, '#6e4f18');
  c.restore();
}
export function flame(c, x, y, s, t) {
  c.save(); c.translate(x, y); c.scale(s, s);
  for (const [w, h, col, k] of [[.3, .72, '#f0682c', 0], [.2, .5, '#ffab3d', 1.7], [.1, .28, '#fff0b0', 3.1]]) {
    const f = Math.sin(t * 9 + k) * .06, g = 1 + Math.sin(t * 13 + k * 2) * .1;
    c.beginPath(); c.moveTo(-w, 0); c.quadraticCurveTo(-w * 1.1, -h * .5 * g, f, -h * g); c.quadraticCurveTo(w * 1.1, -h * .45 * g, w, 0); c.quadraticCurveTo(0, w * .5, -w, 0); c.fillStyle = col; c.fill();
  }
  c.restore();
}
export function drawSheep(c, x, y, t) {
  const b = Math.sin(t * 1.3) * .02;
  c.save(); c.translate(x, y + b);
  for (const lx of [-.16, .14]) line(c, [[lx, .02], [lx, .2]], '#3a3340', .06);
  for (const [dx, dy, r] of [[-.2, -.08, .17], [0, -.16, .2], [.18, -.08, .17], [0, 0, .2]]) dot(c, dx, dy, r, '#fdfbf5');
  dot(c, .32, -.12, .11, '#3a3340', .13); dot(c, .35, -.14, .018, '#fff'); dot(c, .27, -.24, .09, '#fdfbf5', .06);
  c.restore();
}
export function drawWaterwheel(c, x, y, t) {
  c.save(); c.translate(x, y);
  for (let i = 0; i < 8; i++) {                                 // 横から見た水車。羽根板が川に入っては上がる
    const a = i / 8 * TAU + t * .8, h = Math.sin(a);
    if (Math.cos(a) > -.2) box(c, -.42, h * 1.15 - .1, .84, .2, i % 2 ? '#8a5a34' : '#a06b40', .03);
  }
  for (const k of [-.42, .36]) line(c, [[k + .03, -1.22], [k + .03, 1.22]], '#6b4527', .09);
  line(c, [[-.7, 0], [.5, 0]], '#54351f', .16);
  c.restore();
}

// ── 地図を 1 枚の絵に焼き込む。木は別（人の手前に重なるため）に返す ──
export function renderMap(world, P) {
  const cv = document.createElement('canvas');
  cv.width = world.w * P; cv.height = world.h * P;
  const c = cv.getContext('2d');
  c.scale(P, P);
  const each = f => { for (let y = 0; y < world.h; y++) for (let x = 0; x < world.w; x++) f(world.terrain[y][x], x, y); };
  c.fillStyle = '#f1f0f7'; c.fillRect(0, 0, world.w, world.h);
  // 雪のむら
  const r = rand(4242);
  for (let i = 0; i < 520; i++) dot(c, r() * world.w, r() * world.h, .5 + r() * 1.8, r() < .5 ? 'rgba(255,255,255,.5)' : 'rgba(205,203,228,.22)', .2 + r() * .5);
  for (let i = 0; i < 900; i++) dot(c, r() * world.w, r() * world.h, .02 + r() * .025, 'rgba(170,166,205,.5)');
  // 踏み固めた道
  const trod = (t, x, y) => t === ',' || t === 'b' && [[1, 0], [-1, 0], [0, 1], [0, -1]].filter(([a, b]) => world.char(x + a, y + b) === ',').length >= 3;      // 広場の中の低い物は、足元も踏み固めた道にする
  for (const [rad, col] of [[.86, '#e4dfe4'], [.68, '#d6cfd3']]) each((t, x, y) => { if (trod(t, x, y)) dot(c, x + .5, y + .5, rad, col); });
  each((t, x, y) => { if (t === ',') { const q = hash(x, y); for (let i = 0; i < 3; i++) dot(c, x + q(), y + q(), .05 + q() * .08, q() < .5 ? 'rgba(168,156,166,.45)' : 'rgba(255,255,255,.5)', .04); } });
  // 川と湖
  const wet = t => t === '~' || t === '=' ;
  const water = (x, y) => world.char(x, y) === '~' || (world.char(x, y) === '=') || (world.char(x, y) === 'b' && [[1, 0], [-1, 0], [0, 1], [0, -1]].filter(([a, b]) => '~='.includes(world.char(x + a, y + b))).length >= 3);
  for (const [rad, col] of [[.82, '#d5e3ee'], [.7, '#a9cddb'], [.6, '#4f93ab']]) each((t, x, y) => { if (water(x, y)) dot(c, x + .5, y + .5, rad, col); });
  each((t, x, y) => { if (water(x, y)) { c.fillStyle = '#4f93ab'; for (const [a, b] of [[1, 0], [0, 1]]) if (water(x + a, y + b)) c.fillRect(x + .1, y + .1, .8 + a, .8 + b); if (water(x + 1, y) && water(x, y + 1) && water(x + 1, y + 1)) c.fillRect(x + .5, y + .5, 1, 1); } });
  each((t, x, y) => { if (t === '~') { const q = hash(x, y, 2); if (q() < .45) line(c, [[x + .15 + q() * .2, y + .3 + q() * .5], [x + .55 + q() * .3, y + .3 + q() * .5]], 'rgba(190,226,236,.55)', .04); } });
  // 橋と桟橋
  each((t, x, y) => {
    if (t !== '=') return;
    c.fillStyle = 'rgba(30,40,80,.25)'; c.fillRect(x, y + .9, 1, .22);
    c.fillStyle = '#9a6b45'; c.fillRect(x, y, 1, 1);
    for (let i = 0; i < 3; i++) { c.fillStyle = ['#a87850', '#8f6240', '#b0835a'][Math.floor(hash(x * 3 + i, y, 3)() * 3)]; c.fillRect(x + i / 3 + .015, y, .3, 1); }
    c.fillStyle = 'rgba(255,255,255,.35)'; if (hash(x, y, 9)() < .4) c.fillRect(x + .1, y + .1, .5, .12);
  });
  // 床
  each((t, x, y) => {
    const inside = t === '_' || ((t === 'b' || t === 'H') && ['_'].some(k => [[1, 0], [-1, 0], [0, 1], [0, -1]].some(([a, b]) => world.char(x + a, y + b) === k)));
    if (!inside) return;
    const barn = world.placeAt(x, y) === '牧舎', smith = world.placeAt(x, y) === '鍛冶場';
    c.fillStyle = barn ? '#c8a263' : smith ? '#8b8291' : '#b98a5c'; c.fillRect(x, y, 1, 1);
    const q = hash(x, y, 4);
    if (barn) for (let i = 0; i < 7; i++) { const a = x + q(), b = y + q(); line(c, [[a, b], [a + (q() - .5) * .3, b + (q() - .5) * .1]], q() < .5 ? '#e3c385' : '#a9833f', .03); }
    else for (let i = 0; i < 2; i++) { c.fillStyle = smith ? ['#938a99', '#837a89', '#9b92a0'][Math.floor(q() * 3)] : ['#c09164', '#b18254', '#c79a6c'][Math.floor(q() * 3)]; c.fillRect(x, y + i * .5 + .015, 1, .47); c.fillStyle = 'rgba(70,35,20,.28)'; c.fillRect(x + q(), y + i * .5, .025, .5); }
  });
  // 壁（少し高さをつける）
  const wall = (x, y) => world.char(x, y) === '#';
  each((t, x, y) => {
    if (t !== '#' || !world.inside(x, y)) return;
    if (!wall(x, y + 1)) {
      c.fillStyle = 'rgba(40,25,60,.25)'; c.fillRect(x, y + 1, 1, .22);
      c.fillStyle = '#5b3a2b'; c.fillRect(x, y + .45, 1, .55);
      for (let i = 0; i < 4; i++) { c.fillStyle = i % 2 ? '#6a4532' : '#523325'; c.fillRect(x + i * .25, y + .45, .23, .55); }
    }
  });
  each((t, x, y) => {
    if (t !== '#') return;
    const end = wall(x, y + 1) ? 1 : .6;
    c.fillStyle = '#8b5d42'; c.fillRect(x, y - .3, 1, end + .3);
    c.fillStyle = '#fbfaff';
    const l = wall(x - 1, y) ? 0 : .1, rr = wall(x + 1, y) ? 0 : .1, u = wall(x, y - 1) ? 0 : .1, d = wall(x, y + 1) ? 0 : .14;
    c.beginPath(); c.roundRect(x + l, y - .3 + u, 1 - l - rr, end + .3 - u - d, [u && l ? .16 : 0, u && rr ? .16 : 0, d && rr ? .16 : 0, d && l ? .16 : 0]); c.fill();
    c.fillStyle = 'rgba(190,186,220,.35)'; if (d) c.fillRect(x + l, y - .3 + end + .3 - d - .08, 1 - l - rr, .08);
  });
  // 低い柵・背の高い物・岩・台
  each((t, x, y) => {
    const spot = world.spotAt.get(`${x},${y}`);
    c.save();
    if (spot) { c.translate(x + .5, y + .5); STATION[spot.id]?.(c); }      // 鐘・灯籠は決まりで変わるので、scene.js が上に描く
    else if (t === 'H') { c.translate(x, y); drawTall(c, world.placeAt(x, y), hash(x, y, 5)); }
    else if (t === 'R') { c.translate(x, y); drawRock(c, hash(x, y, 6)); }
    else if (t === 'b') { c.translate(x, y); for (const px of [.15, .85]) line(c, [[px, .8], [px, .05]], '#7a5130', .12); line(c, [[-.05, .3], [1.05, .3]], '#94663d', .09); line(c, [[-.05, .58], [1.05, .58]], '#94663d', .09); for (const px of [.15, .85]) dot(c, px, .03, .09, '#fff', .05); }
    c.restore();
  });
  const trees = [];
  each((t, x, y) => { if (t === 'T') trees.push({ x, y, v: Math.floor(hash(x, y, 8)() * 6) }); });
  const sprites = Array.from({ length: 6 }, (_, i) => {
    const s = document.createElement('canvas'); s.width = Math.ceil(1.7 * P); s.height = Math.ceil(2.3 * P);
    const k = s.getContext('2d'); k.scale(P, P); k.translate(.35, 1.22); drawTree(k, hash(i, 31)); return s;
  });
  return { canvas: cv, trees, sprites, P };
}
