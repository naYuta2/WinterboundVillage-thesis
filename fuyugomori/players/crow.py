"""カラスになったあとの操作。

- Pilot：飛び方・支度の片づけ・決めた方面で鳴くこと。ボット・LLM・手を離している人間で同じものを使う
  （支度の進む速さが、操作役によって変わらないように）
- BotCrow：規則ボットが、いつ・どこで鳴くかを決める
"""

from __future__ import annotations

import math
import random
from typing import Optional

from ..config import TPS
from ..game import BANDS, CHORES, Command, band_of
from .base import View

NEAR = 0.9            # 台のここまで近づいてから作業を始める（ユニット）


class Pilot:
    def __init__(self, view: View):
        self.view = view

    def fly(self, x: float, y: float, act: str = "", target: str = "") -> Command:
        """まっすぐ飛ぶ。行きすぎないように、最後の一歩は短くする"""
        me = self.view.me
        dx, dy = x - me.x, y - me.y
        d = math.hypot(dx, dy)
        if d < 0.05:
            return Command(act=act, target=target)
        k = min(1.0, d / (self.view.cfg.crow_speed / TPS))
        return Command(dx / d * k, dy / d * k, act, target)

    def chore(self) -> Command:
        """近い支度から片づける。もう残っていなければ、その場にいる"""
        me, v = self.view.me, self.view
        if me.work or me.is_wolf:
            return Command()
        st = v.village.stations
        if v.cfg.shared_work:                             # 誰の分でもよいので、残っていそうな品を近い順に見に行く
            if me.carry:
                x, s = me.carry.kind.item, st[me.carry.kind.dst]
            else:
                rest = [(math.hypot(st[CHORES[x].src].x - me.x, st[CHORES[x].src].y - me.y), x) for x in v.helpable()]
                if not rest:
                    return Command()
                x = min(rest)[1]
                s = st[CHORES[x].src]
            return Command(act="work", target=x) if math.hypot(s.x - me.x, s.y - me.y) <= NEAR else self.fly(s.x, s.y)
        if me.carry:
            c, s = me.carry, st[me.carry.kind.dst]
        else:
            todo = [(math.hypot(st[c.kind.src].x - me.x, st[c.kind.src].y - me.y), c.id, c, st[c.kind.src]) for c in me.chores if c.stage == "todo"]
            if not todo:
                return Command()
            _, _, c, s = min(todo, key=lambda r: r[:2])
        if math.hypot(s.x - me.x, s.y - me.y) <= NEAR:
            return Command(act="work", target=c.id)
        return self.fly(s.x, s.y)

    def caw_at(self, area: str, band: str) -> Optional[Command]:
        """決めた方面と時間帯で鳴きに行く。まだその時間でなければ None（支度を続ける）"""
        v, me = self.view, self.view.me
        if band_of(v.minutes) != band:
            return None
        if v.village.area(v.place) == area:
            return Command(act="caw")
        spot = min((v.village.center(p) for p in v.village.areas[area]), key=lambda c: math.hypot(c[0] - me.x, c[1] - me.y))
        return self.fly(*spot)


def bands_left(view: View, seconds: float = 6) -> list[str]:
    """今日これから鳴ける時間帯（終わりまで seconds 秒ないものは除く）"""
    spare = seconds * 480 / view.cfg.day_seconds
    return [n for n, _, end in BANDS if view.minutes < end - spare]


class BotCrow:
    """規則ボットのカラス。鳴く役なら、自分を襲った人狼を見つけた所で鳴く。人狼なら、村人が一人でいる所で鳴きまねをする"""

    def __init__(self, view: View, rng: random.Random):
        self.view, self.rng = view, rng
        self.pilot = Pilot(view)
        self._day = 0
        self._wait = 0
        self._until = 0
        self._goal: Optional[tuple[float, float]] = None

    def act(self) -> Command:
        v = self.view
        if v.day != self._day:
            self._day = v.day
            self._wait = v.tick + self.rng.randrange(TPS, 6 * TPS)
            self._until = v.tick + round(v.cfg.day_seconds * TPS * self.rng.uniform(.3, .6))      # 探すのは、1 日の半分ほどまで
        if v.can_caw and v.tick >= self._wait:
            cmd = self._mimic() if v.is_wolf else self._caw()
            if cmd:
                return cmd
        return self.pilot.chore()

    def _caw(self) -> Optional[Command]:
        """人狼を探して、見つけた所で鳴く。襲われた日にも鳴けるルール（caw_same_day）なら、その日はその場ですぐ"""
        v = self.view
        died = next((e for e in v.memory.today() if e["kind"] == "dead"), None)
        if died:
            return Command(act="caw")
        foes = [n for n in v.memory.proven if n in v.known_alive]
        if not foes:
            return None
        if any(p.name in foes for p in v.people):
            return Command(act="caw")
        return self._search() if v.tick < self._until else None

    def _mimic(self) -> Optional[Command]:
        v = self.view
        seen = [p.name for p in v.people]
        if len(seen) == 1 and seen[0] not in v.mates:
            return Command(act="caw")
        if v.seconds_left < 12 and not any(n in v.mates for n in seen):
            return Command(act="caw")
        return self._search()

    def _search(self) -> Command:
        v, me = self.view, self.view.me
        if self._goal is None or math.hypot(self._goal[0] - me.x, self._goal[1] - me.y) < 1:
            self._goal = v.village.center(self.rng.choice(v.village.places))
        return self.pilot.fly(*self._goal)
