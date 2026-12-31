"""操作役の共通の形と、操作役に渡す「見えているもの」。

View には、本人が知りえることだけを入れる。操作役（ボットも LLM も）は Game を直接見ない。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Optional

from ..config import TPS, Config
from ..village import Village

if TYPE_CHECKING:
    from pathlib import Path

    from ..council import Council
    from ..game import Command, Game
    from ..meeting import Answer, Ask, Meeting


@dataclass(frozen=True)
class Person:
    """見えている人（人の姿）"""
    name: str
    x: float
    y: float
    dist: float
    place: str
    carrying: str           # 手に持っている品
    working: str            # 作業している台（鐘なら鐘の名前）
    changing: str           # 変身の途中なら to_beast / to_human
    angle: float
    moving: bool


@dataclass(frozen=True)
class Beast:
    """見えている狼。name は、誰だか分かるとき（仲間・条件しだい）だけ入る"""
    id: str
    x: float
    y: float
    dist: float
    place: str
    name: str = ""


@dataclass(frozen=True)
class Corpse:
    name: str
    x: float
    y: float
    dist: float
    place: str


class View:
    """ある人から見た今の村"""

    def __init__(self, game: "Game", name: str):
        self._g = game
        self.name = name
        self.village: Village = game.village
        self.cfg: Config = game.cfg
        self.memory = game.memories[name]

    # ── 自分のこと ──
    @property
    def me(self):
        """自分の Player（位置・支度・手に持っている品・狼の姿の残り時間など）"""
        return self._g.players[self.name]

    @property
    def is_wolf(self) -> bool:
        return self.me.is_wolf

    @property
    def mates(self) -> list[str]:
        return self._g.mates(self.name)

    @property
    def place(self) -> str:
        return self._g.place(self.me)

    @property
    def sight(self) -> float:
        return self._g.sight(self.me)

    def doable(self, target: str = ""):
        return self._g.doable(self.me, target)

    def prey(self) -> Optional[str]:
        return self._g.prey(self.me)

    @property
    def dawn(self) -> int:
        """今日の朝の tick"""
        return self._g.day_start

    @property
    def can_caw(self) -> bool:
        return self._g.can_caw(self.me)

    # ── 村全体の仕事 ──
    @property
    def today(self) -> dict[str, int]:
        """今日のリスト（全員が知っている。残りの数ではない）"""
        return dict(self._g.stock.today) if self._g.stock else {}

    @property
    def allotment(self) -> dict[str, list[str]]:
        """今日の分担（全員が知っている）"""
        return self._g.allotment

    @property
    def can_help(self) -> bool:
        """自分の分担が終わっていて、ほかの人の分も運べるか"""
        return bool(self._g.stock) and self._g.can_help(self.me)

    @property
    def carried_today(self) -> dict[str, int]:
        """自分が今日、納めた数"""
        return self._g.carried_today(self.name)

    def known_left(self, item: str) -> Optional[int]:
        """置き場所で最後に見た、今日の残り（まだ見ていなければ None）"""
        return self.memory.stock[item][0] if item in self.memory.stock else None

    def helpable(self) -> list[str]:
        """手伝いに行ける品：今日のリストのうち、もうそろったと分かっているものを除く"""
        return [x for x in self.today if self.known_left(x) != 0] if self.can_help else []

    @property
    def hungry(self) -> bool:
        return self._g.hungry(self.me)

    @property
    def kills_left(self) -> bool:
        return self._g.kills_left(self.me)

    def bell_near(self):
        return self._g.bell_near(self.me)

    # ── 見えているもの ──
    @property
    def people(self) -> list[Person]:
        out = []
        for n in self.me.seen.people:
            q = self._g.players[n]
            out.append(Person(n, q.x, q.y, self.dist(q.x, q.y), self._g.place(q), q.carry.kind.item if q.carry else "",
                              q.work.spot.label if q.work else "", "" if q.human else q.form, q.angle, q.moving))
        return sorted(out, key=lambda p: p.dist)

    @property
    def beasts(self) -> list[Beast]:
        out = []
        for n in self.me.seen.beasts:
            q = self._g.players[n]
            known = self.is_wolf or not self.cfg.beast_anonymous
            out.append(Beast(q.beast_id, q.x, q.y, self.dist(q.x, q.y), self._g.place(q), n if known else ""))
        return sorted(out, key=lambda b: b.dist)

    @property
    def bodies(self) -> list[Corpse]:
        return [Corpse(b.victim, b.x, b.y, self.dist(b.x, b.y), b.place) for b in self._g.bodies if b.victim in self.me.seen.bodies]

    @property
    def pawprints(self) -> list[tuple[float, float, float, int]]:
        return [(q.x, q.y, q.angle, q.tick) for q in self.me.seen.paws]

    # ── 全員が知っていること ──
    @property
    def tick(self) -> int:
        return self._g.tick

    @property
    def day(self) -> int:
        return self._g.day

    @property
    def phase(self) -> str:
        return self._g.phase

    @property
    def names(self) -> list[str]:
        return list(self._g.players)

    @property
    def known_alive(self) -> list[str]:
        """自分の知るかぎり生きている人（点呼と、自分が見た亡骸から）"""
        found = {e["data"]["victim"] for e in self.memory.entries if e["kind"] in ("body", "attack", "kill")}
        return [n for n in self._g.publicly_alive() if n not in found]

    @property
    def known_dead(self) -> list[str]:
        return list(self._g.known_dead)

    @property
    def exiled(self) -> dict[str, str]:
        """追放された人 → 役職（公開しない設定なら空文字）"""
        return {n: r if self.cfg.reveal_role else "" for n, r in self._g.exiled.items()}

    @property
    def last_progress(self) -> tuple[int, int]:
        """直近の寄り合いで聞いた、村全体の支度の進み（済み、全体）"""
        call = next((e["data"] for e in reversed(self.memory.entries) if e["kind"] == "meeting"), None)
        return (call["done"], call["total"]) if call else (0, self._g.total_chores)

    @property
    def clock(self) -> str:
        return self._g.clock()

    @property
    def minutes(self) -> float:
        return self._g.minutes()

    @property
    def seconds_left(self) -> float:
        return self._g.seconds_left

    def tick_at(self, minutes: float) -> int:
        return self._g.tick_at(self.day, minutes)

    def minutes_at(self, tick: int) -> float:
        return self._g.minutes(tick)

    def dist(self, x: float, y: float) -> float:
        me = self.me
        return math.hypot(x - me.x, y - me.y)


class Walker:
    """目的地まで、マップの道順どおりに歩く（人間がマップを見て歩くのと同じ。見えていない人は避けない）"""

    def __init__(self, village: Village, radius: float):
        self.v, self.r = village, radius
        self.goal: Optional[tuple[float, float]] = None
        self._path: list[tuple[float, float]] = []
        self._last = (0.0, 0.0)
        self._stuck = 0

    def go(self, x: float, y: float) -> None:
        if self.goal is None or math.hypot(self.goal[0] - x, self.goal[1] - y) > 0.4:
            self.goal, self._path, self._stuck = (x, y), [], 0

    def stop(self) -> None:
        self.goal, self._path = None, []

    def arrived(self, x: float, y: float, within: float = 0.25) -> bool:
        return self.goal is None or math.hypot(self.goal[0] - x, self.goal[1] - y) <= within

    def step(self, x: float, y: float, speed: float) -> tuple[float, float]:
        """今の位置から、次に動く向き（着いていれば (0, 0)）"""
        if self.goal is None:
            return 0.0, 0.0
        moved = math.hypot(x - self._last[0], y - self._last[1])
        self._last = (x, y)
        self._stuck = self._stuck + 1 if moved < speed / TPS * .15 else 0
        if not self._path or self._stuck > 12:
            self._path, self._stuck = self.v.path(x, y, *self.goal, self.r), 0
            if not self._path:
                self.goal = None
                return 0.0, 0.0
        near = max(0.12, speed / TPS)
        while self._path and math.hypot(self._path[0][0] - x, self._path[0][1] - y) <= near:
            last = self._path.pop(0)
            if not self._path:
                self.goal = last                       # 台の中などは、いちばん近い歩けるマスに着いたとみなす
                return 0.0, 0.0
        dx, dy = self._path[0][0] - x, self._path[0][1] - y
        d = math.hypot(dx, dy)
        k = min(1.0, d / (speed / TPS)) if len(self._path) == 1 else 1.0
        return dx / d * k, dy / d * k


class Controller:
    """操作役。session.py が、支度の時間は毎 tick act() を、寄り合いでは ask() と poll() を呼ぶ"""

    kind = "none"             # human / bot / llm（記録に残す）

    def __init__(self, view: View):
        self.view = view

    def info(self) -> dict[str, Any]:
        """meta.json に残す、この操作役の説明"""
        return {"kind": self.kind}

    def log_to(self, folder: "Path") -> None:
        """記録を残す試合のとき、本人用の system/<名前>/ を受け取る"""

    def usage(self) -> dict[str, int]:
        """結果に足す数字（LLM の呼び出しの回数など）。全員ぶんを足し合わせる"""
        return {}

    def act(self) -> "Command":
        """支度の時間の操作。すぐ返す"""
        raise NotImplementedError

    def ready(self) -> bool:
        """今の tick の操作が決まっているか。False の間、待つ設定なら時計を止める（LLM の返事待ち）"""
        return True

    def ask(self, ask: "Ask", meeting: "Meeting") -> None:
        """寄り合いの問いを受け取る（1 つの問いにつき 1 回だけ呼ばれる）"""
        raise NotImplementedError

    def poll(self) -> tuple[bool, "Answer"]:
        """問いへの答え。(まだなら False, 答え)"""
        raise NotImplementedError

    def hear(self, meeting: "Meeting") -> None:
        """寄り合いで何かが起きた（発言・投票）あとに呼ばれる"""

    def on_council_end(self, council: "Council") -> None:
        """朝の相談で、今日の分担が決まったあとに呼ばれる"""

    def on_meeting_end(self, meeting: "Meeting") -> None:
        """寄り合いの結果が出たあとに呼ばれる"""

    def overhear(self, meeting: "Meeting") -> None:
        """カラスとして聞いていた寄り合いが終わったあとに呼ばれる"""

    def close(self) -> None:
        """試合の終わり"""
