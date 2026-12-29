"""村のマップ：地形・場所の名前・当たり判定・見通し・道順。

マップは maps/*.txt のテキスト。1 文字が 1 マスで、1 マスが 1 ユニット（キャラの全長）。
座標は連続値で、マス (3, 5) は x が 3.0〜4.0、y が 5.0〜6.0 の範囲。y は下向き。
"""

from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

MAPS = Path(__file__).resolve().parent / "maps"

OPAQUE = set("#TRH")          # 見通せない
SOLID = OPAQUE | set("b~")    # 通れない
SNOWY = set(".,")             # 足跡が残る
KNOWN = SOLID | set(".,=_")

REACH = 1.3                   # 台や鐘に手が届く距離（台のマスの中心から）
_DIRS8 = ("東", "南東", "南", "南西", "西", "北西", "北", "北東")


@dataclass(frozen=True)
class Spot:
    """支度をする台・鐘"""
    id: str
    x: float      # マスの中心
    y: float
    place: str
    label: str


def direction(dx: float, dy: float) -> str:
    """ベクトルの向きを八方位で（y は下向き）"""
    return _DIRS8[round(math.atan2(dy, dx) / (math.pi / 4)) % 8]


class Village:
    def __init__(self, text: str, name: str = ""):
        sections: dict[str, list[str]] = {}
        cur: Optional[list[str]] = None
        for line in text.splitlines():
            if line.startswith("[") and line.rstrip().endswith("]") and line.strip()[1:-1] in ("terrain", "places", "legend"):
                cur = sections.setdefault(line.strip()[1:-1], [])
            elif cur is not None:
                cur.append(line)
        self.name = name
        self.terrain = [r for r in sections["terrain"] if r]
        self._codes = [r for r in sections["places"] if r]
        legend = json.loads("\n".join(sections["legend"]))
        self.w, self.h = len(self.terrain[0]), len(self.terrain)
        for label, rows in (("terrain", self.terrain), ("places", self._codes)):
            if len(rows) != self.h or any(len(r) != self.w for r in rows):
                raise ValueError(f"マップの [{label}] の大きさがそろっていない")
        unknown = {c for r in self.terrain for c in r} - KNOWN
        if unknown:
            raise ValueError(f"マップに知らない文字がある: {unknown}")
        self.place_names: dict[str, str] = legend["places"]
        self.stations = {k: Spot(k, v["x"] + .5, v["y"] + .5, v["place"], v["label"]) for k, v in legend["stations"].items()}
        self.areas: dict[str, list[str]] = legend.get("areas", {})      # 方面 → 場所
        self._area = {p: a for a, ps in self.areas.items() for p in ps}
        self.bells = [Spot(b["id"], b["x"] + .5, b["y"] + .5, b["place"], b["label"]) for b in legend["bells"]]
        self.seats = [tuple(s) for s in legend["seats"]]
        self._solid = [[c in SOLID for c in r] for r in self.terrain]
        self._opaque = [[c in OPAQUE for c in r] for r in self.terrain]
        self._links = [[[] if self._solid[y][x] else list(self._steps(x, y)) for x in range(self.w)] for y in range(self.h)]
        self._fields: dict[tuple[int, int], list[list[float]]] = {}
        self._centers = self._find_centers()

    _loaded: dict[Path, "Village"] = {}

    @classmethod
    def load(cls, name: str = "village") -> "Village":
        """maps/<name>.txt か、.txt のパス。中身は変わらないので、試合をまたいで使い回す（道順の表も残る）"""
        path = Path(name) if name.endswith(".txt") else MAPS / f"{name}.txt"
        if path not in cls._loaded:
            cls._loaded[path] = cls(path.read_text(encoding="utf-8"), name=path.stem)
        return cls._loaded[path]

    # ── マス ──
    def cell(self, x: float, y: float) -> str:
        cx, cy = math.floor(x), math.floor(y)
        return self.terrain[cy][cx] if 0 <= cx < self.w and 0 <= cy < self.h else "#"

    def solid(self, cx: int, cy: int) -> bool:
        return not (0 <= cx < self.w and 0 <= cy < self.h) or self._solid[cy][cx]

    def opaque(self, cx: int, cy: int) -> bool:
        return not (0 <= cx < self.w and 0 <= cy < self.h) or self._opaque[cy][cx]

    def place_at(self, x: float, y: float) -> str:
        cx = min(self.w - 1, max(0, math.floor(x)))
        cy = min(self.h - 1, max(0, math.floor(y)))
        return self.place_names[self._codes[cy][cx]]

    @property
    def places(self) -> list[str]:
        return list(dict.fromkeys(self.place_names.values()))

    def _find_centers(self) -> dict[str, tuple[float, float]]:
        """場所ごとの目印の点（その場所の台・鐘のそば。なければ歩けるマスの真ん中あたり）"""
        out = {}
        for name in self.places:
            cells = [(x, y) for y in range(self.h) for x in range(self.w)
                     if self.place_names[self._codes[y][x]] == name and not self._solid[y][x]]
            if not cells:
                raise ValueError(f"マップの「{name}」に歩ける所がない")
            spots = [s for s in list(self.stations.values()) + self.bells if s.place == name]
            if spots:
                mx, my = sum(s.x for s in spots) / len(spots), sum(s.y for s in spots) / len(spots)
            else:
                mx, my = sum(c[0] for c in cells) / len(cells) + .5, sum(c[1] for c in cells) / len(cells) + .5
            bx, by = min(cells, key=lambda c: (math.hypot(c[0] + .5 - mx, c[1] + .5 - my), c))
            out[name] = (bx + .5, by + .5)
        return out

    def center(self, place: str) -> tuple[float, float]:
        return self._centers[place]

    # ── 当たり判定（体は円） ──
    def blocked(self, x: float, y: float, r: float) -> bool:
        for cy in range(math.floor(y - r), math.floor(y + r) + 1):
            for cx in range(math.floor(x - r), math.floor(x + r) + 1):
                if self.solid(cx, cy):
                    nx, ny = min(max(x, cx), cx + 1), min(max(y, cy), cy + 1)
                    if (x - nx) ** 2 + (y - ny) ** 2 < r * r - 1e-9:
                        return True
        return False

    def slide(self, x: float, y: float, dx: float, dy: float, r: float) -> tuple[float, float]:
        """(x, y) から (dx, dy) だけ動く。壁に当たったら、壁に沿って滑る"""
        x, y = x + dx, y + dy
        for _ in range(3):
            hit = False
            for cy in range(math.floor(y - r), math.floor(y + r) + 1):
                for cx in range(math.floor(x - r), math.floor(x + r) + 1):
                    if not self.solid(cx, cy):
                        continue
                    nx, ny = min(max(x, cx), cx + 1), min(max(y, cy), cy + 1)
                    ox, oy = x - nx, y - ny
                    d2 = ox * ox + oy * oy
                    if d2 >= r * r - 1e-9:
                        continue
                    hit = True
                    if d2 > 1e-12:
                        d = math.sqrt(d2)
                        x, y = nx + ox / d * r, ny + oy / d * r
                    else:                       # 中心がマスに入ってしまった：いちばん近い辺へ出す
                        exits = [(x - cx + r, -1, 0), (cx + 1 - x + r, 1, 0), (y - cy + r, 0, -1), (cy + 1 - y + r, 0, 1)]
                        m, ex, ey = min(exits)
                        x, y = x + ex * m, y + ey * m
            if not hit:
                break
        return x, y

    # ── 見通し ──
    def clear_line(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        """2 点の間に、見通せないマスがないか（両端のマスは数えない）"""
        cx, cy = math.floor(x0), math.floor(y0)
        ex, ey = math.floor(x1), math.floor(y1)
        dx, dy = x1 - x0, y1 - y0
        sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
        tdx = abs(1 / dx) if dx else math.inf
        tdy = abs(1 / dy) if dy else math.inf
        tx = ((cx + 1 - x0) if dx > 0 else (x0 - cx)) * tdx if dx else math.inf
        ty = ((cy + 1 - y0) if dy > 0 else (y0 - cy)) * tdy if dy else math.inf
        for _ in range(self.w + self.h):
            if cx == ex and cy == ey:
                return True
            if tx < ty:
                tx += tdx
                cx += sx
            else:
                ty += tdy
                cy += sy
            if (cx, cy) != (ex, ey) and self.opaque(cx, cy):
                return False
        return True

    def can_see(self, x0: float, y0: float, x1: float, y1: float, sight: float, r: float = 0.3) -> bool:
        """(x0, y0) から半径 sight の視野に、(x1, y1) の体（半径 r）が見えるか。中心か、左右どちらかの端が見えればよい"""
        dx, dy = x1 - x0, y1 - y0
        d = math.hypot(dx, dy)
        if d > sight:
            return False
        if d < 1e-6 or self.clear_line(x0, y0, x1, y1):
            return True
        px, py = -dy / d * r * .8, dx / d * r * .8
        return any(not self.opaque(math.floor(x1 + s * px), math.floor(y1 + s * py))
                   and self.clear_line(x0, y0, x1 + s * px, y1 + s * py) for s in (1, -1))

    # ── 道順 ──
    def field(self, cx: int, cy: int) -> list[list[float]]:
        """マス (cx, cy) までの歩く距離の表（行けない所は inf）。1 度作ったら使い回す"""
        key = (cx, cy)
        if key in self._fields:
            return self._fields[key]
        dist = [[math.inf] * self.w for _ in range(self.h)]
        dist[cy][cx] = 0.0
        heap = [(0.0, cx, cy)]
        while heap:
            d, x, y = heapq.heappop(heap)
            if d > dist[y][x]:
                continue
            for nx, ny, c in self._links[y][x]:
                nd = d + c
                if nd < dist[ny][nx] - 1e-9:
                    dist[ny][nx] = nd
                    heapq.heappush(heap, (nd, nx, ny))
        if len(self._fields) > 1500:
            self._fields.clear()
        self._fields[key] = dist
        return dist

    def _steps(self, x: int, y: int) -> Iterable[tuple[int, int, float]]:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if not self.solid(x + dx, y + dy):
                yield x + dx, y + dy, 1.0
        for dx, dy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            if not (self.solid(x + dx, y + dy) or self.solid(x + dx, y) or self.solid(x, y + dy)):
                yield x + dx, y + dy, math.sqrt(2)

    def open_cell_near(self, x: float, y: float, within: float = 3.0) -> tuple[int, int]:
        """(x, y) のマス。通れないマスなら、いちばん近い通れるマス"""
        cx, cy = math.floor(x), math.floor(y)
        if not self.solid(cx, cy):
            return cx, cy
        n = math.ceil(within) + 1
        cells = [(math.hypot(ax + .5 - x, ay + .5 - y), ax, ay)
                 for ay in range(cy - n, cy + n + 1) for ax in range(cx - n, cx + n + 1) if not self.solid(ax, ay)]
        if not cells:
            raise ValueError(f"({x}, {y}) の近くに歩ける所がない")
        _, ax, ay = min(cells)
        return ax, ay

    def beside(self, spot: Spot, x: float, y: float) -> tuple[float, float]:
        """台に手が届く、歩けるマスの中心のうち、(x, y) からいちばん近いもの"""
        sx, sy = math.floor(spot.x), math.floor(spot.y)
        cells = [(ax, ay) for ax, ay in ((sx + 1, sy), (sx - 1, sy), (sx, sy + 1), (sx, sy - 1)) if not self.solid(ax, ay)]
        if not cells:
            raise ValueError(f"{spot.label} のそばに立てない")
        px, py = self.open_cell_near(x, y)               # 台のほうから測る（台の数だけの表で済み、使い回せる）
        ax, ay = min(cells, key=lambda c: (self.field(*c)[py][px], c))
        return ax + .5, ay + .5

    def distance(self, x0: float, y0: float, x1: float, y1: float) -> float:
        """歩く距離"""
        gx, gy = self.open_cell_near(x1, y1)
        sx, sy = self.open_cell_near(x0, y0)
        return self.field(gx, gy)[sy][sx]

    def path(self, x0: float, y0: float, x1: float, y1: float, r: float = 0.3) -> list[tuple[float, float]]:
        """曲がり角だけの道順（最後の点は (x1, y1) か、その近くの歩けるマスの中心）。行けなければ空"""
        gx, gy = self.open_cell_near(x1, y1)
        f = self.field(gx, gy)
        cx, cy = self.open_cell_near(x0, y0)
        if math.isinf(f[cy][cx]):
            return []
        cells = [(cx, cy)]
        while (cx, cy) != (gx, gy):
            cx, cy = min(((nx, ny) for nx, ny, c in self._links[cy][cx] if f[ny][nx] + c <= f[cy][cx] + 1e-6),
                         key=lambda n: (f[n[1]][n[0]], n))
            cells.append((cx, cy))
        goal = (x1, y1) if not self.blocked(x1, y1, r) else (gx + .5, gy + .5)
        pts = [(x0, y0)] + [(c[0] + .5, c[1] + .5) for c in cells[1:-1]] + [goal]
        out, i = [], 0
        while i < len(pts) - 1:                 # まっすぐ行ける、いちばん先の点まで飛ばす
            j = min(len(pts) - 1, i + 14)
            while j > i + 1 and not self._walkable(pts[i], pts[j], r):
                j -= 1
            out.append(pts[j])
            i = j
        return out

    def _walkable(self, p: tuple[float, float], q: tuple[float, float], r: float) -> bool:
        d = math.hypot(q[0] - p[0], q[1] - p[1])
        n = max(1, math.ceil(d / 0.25))
        return not any(self.blocked(p[0] + (q[0] - p[0]) * k / n, p[1] + (q[1] - p[1]) * k / n, r + .02) for k in range(1, n + 1))

    # ── 全員が知っている、村のようす ──
    def area(self, place: str) -> str:
        """場所の方面（北西・北東・南西・南東）"""
        return self._area.get(place, "")

    def nearby_places(self, place: str) -> list[tuple[str, float]]:
        """place から近い順の (場所, 歩く距離)"""
        x, y = self.center(place)
        return sorted(((p, self.distance(x, y, *self.center(p))) for p in self.places if p != place), key=lambda v: v[1])
