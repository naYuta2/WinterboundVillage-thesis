// 村の地図：当たり判定と視野。サーバー（village.py）と同じ計算を、画面のなめらかさと暗がりの描画のために行う
export class World {
  constructor(map) {
    Object.assign(this, map);
    this.h = map.terrain.length;
    this.w = map.terrain[0].length;
    const solid = new Set(map.solid), opaque = new Set(map.opaque);
    this._solid = map.terrain.map(r => [...r].map(c => solid.has(c)));
    this._opaque = map.terrain.map(r => [...r].map(c => opaque.has(c)));
    this.spots = Object.fromEntries([...map.stations, ...map.bells].map(s => [s.id, s]));
    this.spotAt = new Map([...map.stations, ...map.bells].map(s => [`${Math.floor(s.x)},${Math.floor(s.y)}`, s]));
    this.bellIds = new Set(map.bells.map(b => b.id));
  }
  inside(x, y) { return x >= 0 && y >= 0 && x < this.w && y < this.h; }
  char(x, y) { return this.inside(x, y) ? this.terrain[y][x] : '#'; }
  solidAt(x, y) { return !this.inside(x, y) || this._solid[y][x]; }
  opaqueAt(x, y) { return !this.inside(x, y) || this._opaque[y][x]; }
  placeAt(x, y) { return this.places[this.codes[Math.min(this.h - 1, Math.max(0, Math.floor(y)))][Math.min(this.w - 1, Math.max(0, Math.floor(x)))]]; }

  slide(x, y, dx, dy, r) {
    x += dx; y += dy;
    for (let k = 0; k < 3; k++) {
      let hit = false;
      for (let cy = Math.floor(y - r); cy <= Math.floor(y + r); cy++) for (let cx = Math.floor(x - r); cx <= Math.floor(x + r); cx++) {
        if (!this.solidAt(cx, cy)) continue;
        const nx = Math.min(Math.max(x, cx), cx + 1), ny = Math.min(Math.max(y, cy), cy + 1);
        const ox = x - nx, oy = y - ny, d2 = ox * ox + oy * oy;
        if (d2 >= r * r - 1e-9 || d2 < 1e-12) continue;
        hit = true;
        const d = Math.sqrt(d2);
        x = nx + ox / d * r; y = ny + oy / d * r;
      }
      if (!hit) break;
    }
    return [x, y];
  }

  // (x, y) から角度 a の方向に、見通せないマスに当たるまでの距離（最大 R）
  cast(x, y, a, R) {
    const dx = Math.cos(a), dy = Math.sin(a);
    let cx = Math.floor(x), cy = Math.floor(y);
    const sx = dx > 0 ? 1 : -1, sy = dy > 0 ? 1 : -1;
    const tdx = dx ? Math.abs(1 / dx) : Infinity, tdy = dy ? Math.abs(1 / dy) : Infinity;
    let tx = dx ? (dx > 0 ? cx + 1 - x : x - cx) * tdx : Infinity, ty = dy ? (dy > 0 ? cy + 1 - y : y - cy) * tdy : Infinity;
    for (let i = 0; i < 64; i++) {
      let t;
      if (tx < ty) { t = tx; tx += tdx; cx += sx; } else { t = ty; ty += tdy; cy += sy; }
      if (t >= R) return R;
      if (this.opaqueAt(cx, cy)) return t;
    }
    return R;
  }

  // 視野の多角形。壁は手前の面が少し見えるように、当たった所から少しだけ先まで含める
  fov(x, y, R) {
    const angles = [];
    for (let i = 0; i < 72; i++) angles.push(i / 72 * Math.PI * 2 - Math.PI);
    for (let cy = Math.floor(y - R); cy <= y + R; cy++) for (let cx = Math.floor(x - R); cx <= x + R; cx++) {
      if (!this.opaqueAt(cx, cy)) continue;
      for (const [ox, oy] of [[0, 0], [1, 0], [0, 1], [1, 1]]) {
        const a = Math.atan2(cy + oy - y, cx + ox - x);
        angles.push(a - 1e-4, a, a + 1e-4);
      }
    }
    angles.sort((p, q) => p - q);
    return angles.map(a => {
      const d = this.cast(x, y, a, R);
      const e = d < R ? Math.min(R, d + 0.62) : R;
      return [x + Math.cos(a) * e, y + Math.sin(a) * e];
    });
  }
}
