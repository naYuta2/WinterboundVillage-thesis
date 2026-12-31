"""規則ボット。LLM を使わずに試合が成り立つようにする（人間の相手・仕組みの確認・比べる基準）。

支度の時間の動き：
- 村人：近い支度から片づける。人が襲われるのを見たら、会う人に伝えながら支度を続け、日没の寄り合いで話す
  （昼に鐘を鳴らせるルールなら、亡骸か襲うところを見たら鐘へ走る。狼を見たら、まず逃げる）。支度が終わったら見回る
- 村全体で仕事を分け合うときは、自分の分担が終わったら、残っている品を探して手伝う。人狼は、人の見ていない所で品を破棄してさぼることがある
- 人狼：支度のふりをしながら獲物を探す。村人が一人きりのときに近づいて襲い、その場を離れて、また支度のふりに戻る。
  狼に変わるルール（beast_form）なら、相手から見えない距離で狼になって襲い、人目のない所で人に戻る
寄り合いでの話は mind.py。
"""

from __future__ import annotations

import math
import random
from collections import Counter
from typing import TYPE_CHECKING, Optional

from ..config import TPS
from ..game import CHORES, Chore, Command
from ..meeting import Report, blank
from ..village import Spot
from ..words import TONES
from .base import Controller, Person, View, Walker
from .crow import BotCrow
from .mind import Mind, WolfMind
from .planner import Planner

if TYPE_CHECKING:
    from ..meeting import Answer, Ask, Meeting


HONEST = 0.35           # 人狼：その日はさぼらずに、分担をすべて運ぶ割合
SLACK = 0.75            # 人狼：さぼる日に、品を 1 つずつ破棄しようとする割合
CLAIM = 0.85            # 人狼：破棄した品を、運んだと申告する割合
PATIENCE = 0.4          # 人狼：襲えるようになってから動き出すまでの長さの上限（1 日の長さに対する割合。日没まで集まらないので、急がなくてよい）


class Bot(Controller):
    kind = "bot"

    def __init__(self, view: View, seed: int = 0):
        super().__init__(view)
        self.rng = random.Random(f"bot:{seed}:{view.name}")
        self.walker = Walker(view.village, view.cfg.body_radius)
        self.tone = TONES[self.rng.randrange(3)]
        self.mind = (WolfMind if view.is_wolf else Mind)(view, self.rng, self.tone, CHORES)
        self._answer: Optional["Answer"] = None
        self._day = 0
        self._wake = 0
        self._ring: Optional[Spot] = None
        self._patrol_until = 0
        self._shouted = 0
        self._told: set[str] = set()                      # 襲うところを見たと、もう伝えた人
        self._hunt: Optional[str] = None
        self._flee_to: Optional[tuple[float, float]] = None
        self._lost_at = 0                                 # 人狼：獲物を最後に見た tick
        self._alarm = 0                                   # 村人：狼に気づいた tick
        self._startle = 0
        self._report = False
        self._patience = 0.0
        self._hungry = 0
        self.crow = BotCrow(view, self.rng)
        self.planner = Planner(view, self.rng, self.tone, self.mind)
        self._slack = False                               # 人狼：今日はさぼるか
        self._toss: dict[str, bool] = {}                  # 人狼：手に取った品を破棄するつもりか（支度の id → 破棄する）
        self._tossed: dict[str, tuple[str, int]] = {}     # 人狼：破棄した分担（支度の id → 品と、その tick）
        self._picked = 0

    # ── 支度の時間 ──
    def act(self) -> Command:
        v = self.view
        if v.me.crow:
            return self.crow.act()
        if v.day != self._day:                            # 朝：動き出しを少しずらす
            self._day, self._ring, self._hunt, self._flee_to = v.day, None, None, None
            self.walker.stop()
            self._patrol_until = 0
            self._wake = v.tick + self.rng.randrange(4, 50)
            self._report = self.rng.random() < 0.35       # 人狼：今日の獲物を自分で「見つける」か
            self._slack, self._toss, self._tossed = v.is_wolf and self.rng.random() >= HONEST, {}, {}
            self._patience = self.rng.uniform(0, 12 if v.cfg.day_bell else v.cfg.day_seconds * PATIENCE)      # 人狼：襲えるようになってから、動き出すまでの秒
        if v.tick < self._wake:
            return Command()
        return self._wolf() if v.is_wolf else self._villager()

    def _walk(self, act: str = "") -> Command:
        me = self.view.me
        speed = self.view.cfg.beast_speed if me.form == "beast" else self.view.cfg.speed
        mx, my = self.walker.step(me.x, me.y, speed)
        return Command(mx, my, act)

    def _goto_spot(self, s: Spot) -> None:
        me = self.view.me
        self.walker.go(*self.view.village.beside(s, me.x, me.y))

    def _villager(self) -> Command:
        v, me = self.view, self.view.me
        if v.beasts or any(p.changing == "to_beast" for p in v.people):
            if not self._alarm:                           # 気づいて動き出すまで 0.4〜0.9 秒
                self._alarm, self._startle = v.tick, self.rng.randrange(8, 19)
            if v.tick - self._alarm < self._startle:
                return Command() if me.work else self._walk()
            return self._escape()
        if self._alarm and v.tick - self._alarm > 5 * TPS:
            self._alarm = 0
        self._flee_to = None
        if me.evidence and v.cfg.day_bell:
            return self._go_ring()
        return self._warn(self._work())

    def _warn(self, cmd: Command) -> Command:
        """襲うところを見た人は、まだ伝えていない人が近くにいれば、それを伝える（襲った本人が見えている間は、最初の一声だけ）"""
        v = self.view
        if not v.cfg.field_talk:
            return cmd
        seen = next((e for e in v.memory.today() if e["kind"] == "attack" and not e["data"]["mate"]), None)
        if seen is None:
            return cmd
        d = seen["data"]
        near = {p.name for p in v.people if p.dist <= v.cfg.hearing}
        first = self._shouted < seen["tick"]
        if first:
            self._told = {d["who"], d["victim"]}
        if first or (near - self._told and d["who"] not in near and v.tick - self._shouted > 4 * TPS):
            self._shouted = v.tick
            self._told |= near
            cmd.say = f"{d['who']}が{d['victim']}を襲った！ この目で見た！"
        return cmd

    def _escape(self) -> Command:
        """狼から逃げる。狼のほうへ向かわずに行ける、いちばん近い鐘か場所へ"""
        v, me = self.view, self.view.me
        foes = [(b.x, b.y) for b in v.beasts] + [(p.x, p.y) for p in v.people if p.changing]
        fx, fy = min(foes, key=lambda f: math.hypot(f[0] - me.x, f[1] - me.y))
        if self._flee_to is None or v.tick % 20 == 0:
            best, cost = None, math.inf
            for x, y in [v.village.beside(b, me.x, me.y) for b in v.village.bells] + [v.village.center(p) for p in v.village.places]:
                mine = v.village.distance(me.x, me.y, x, y)
                if mine < 3:
                    continue
                path = v.village.path(me.x, me.y, x, y)
                if not path:
                    continue
                dx, dy = path[0][0] - me.x, path[0][1] - me.y
                n = math.hypot(dx, dy) or 1
                toward = (dx * (fx - me.x) + dy * (fy - me.y)) / n / (math.hypot(fx - me.x, fy - me.y) or 1)
                c = mine - 0.8 * v.village.distance(fx, fy, x, y) + max(0.0, toward) * 25
                if c < cost:
                    best, cost = (x, y), c
            self._flee_to = best
        if self._flee_to:
            self.walker.go(*self._flee_to)
        cmd = self._walk()
        if v.tick - self._shouted > 5 * TPS:
            self._shouted = v.tick
            cmd.say = "狼だ！ 逃げろ！"
        return cmd

    def _go_ring(self) -> Command:
        v, me = self.view, self.view.me
        if v.bell_near():
            return Command(act="" if me.work else "ring")
        if self._ring is None:
            self._ring = min(v.village.bells, key=lambda b: v.village.distance(me.x, me.y, b.x, b.y))
        self._goto_spot(self._ring)
        return self._warn(self._walk())

    def _next_chore(self) -> Optional[tuple[Chore, Spot]]:
        me, village = self.view.me, self.view.village
        if me.carry:
            return me.carry, village.stations[me.carry.kind.dst]
        if self.view.cfg.shared_work:
            return self._next_shared()
        todo = [(village.distance(me.x, me.y, s.x, s.y), c.id, c, s) for c in me.chores if c.stage == "todo"
                for s in [village.stations[c.kind.src]]]
        return min(todo, key=lambda r: r[:2])[2:] if todo else None

    def _next_shared(self) -> Optional[tuple[Chore, Spot]]:
        """村全体の仕事：近い分担から片づけ、終わったら、残っていそうな品を近い順に見に行く"""
        v, me, st = self.view, self.view.me, self.view.village.stations
        far = lambda s: v.village.distance(me.x, me.y, s.x, s.y)                          # noqa: E731
        todo = [(far(st[c.kind.src]), c.id, c) for c in me.chores if c.stage == "todo" and c.id not in self._tossed]
        if not todo:
            todo = [(far(st[CHORES[x].src]) - (10 if v.known_left(x) else 0), x, Chore(f"help-{x}", CHORES[x], v.name, helping=True)) for x in v.helpable()]
        if not todo:
            return None
        c = min(todo, key=lambda r: r[:2])[2]
        return c, st[c.kind.src]

    def _work(self) -> Command:
        v, me = self.view, self.view.me
        if me.work:
            return Command()
        if self._slack and me.carry and self._should_toss(me.carry):
            self._tossed[me.carry.id] = (me.carry.kind.item, v.tick)
            return Command(act="discard")
        job = self._next_chore()
        if job is None:
            return self._patrol()
        chore, spot = job
        target = chore.kind.item if v.cfg.shared_work else chore.id
        self._goto_spot(spot)
        if v.doable(target) and self.walker.arrived(me.x, me.y, 0.5):
            self._picked = v.tick
            return Command(act="work", target=target)
        return self._walk()

    def _should_toss(self, c: Chore) -> bool:
        """人狼：この品を今ここで破棄するか。持っている所を見せながら少し歩き、誰もいなくなってから捨てる"""
        if c.id not in self._toss:
            self._toss[c.id] = not c.helping and self.rng.random() < SLACK
        v = self.view
        return self._toss[c.id] and not v.people and v.tick - self._picked > 6 * TPS

    def _patrol(self) -> Command:
        """支度が終わったあとの見回り"""
        v, me = self.view, self.view.me
        if self.walker.arrived(me.x, me.y, 0.6):
            if self._patrol_until == 0:
                self._patrol_until = v.tick + self.rng.randrange(1 * TPS, 5 * TPS)
            if v.tick >= self._patrol_until:
                self._patrol_until = 0
                self.walker.go(*v.village.center(self.rng.choice(v.village.places)))
            else:
                return Command()
        return self._walk()

    # ── 人狼 ──
    def _wolf(self) -> Command:
        return self._shifter() if self.view.cfg.beast_form else self._killer()

    def _killer(self) -> Command:
        """人の姿のまま襲う"""
        v, me = self.view, self.view.me
        since = v.tick - self._last_kill()
        if me.stun:
            return Command()
        if since < 4 * TPS:                               # 襲った場所から離れる
            if self._flee_to is None:
                self._flee_to = self._hideout(self._prey_seen())
            self.walker.go(*self._flee_to)
            return self._walk()
        self._flee_to = None
        if v.cfg.day_bell and self._report and any(e["kind"] == "body" for e in me.evidence) and self._calm():
            return self._go_ring()
        if not v.hungry:
            self._hungry = v.tick + round(self._patience * TPS)
        elif v.tick >= self._hungry:
            prey = self._isolated()
            if prey and v.prey() == prey.name:
                return Command(act="attack")
            if prey and (not me.work or prey.dist < 7):
                self._stalk(prey)
                return self._walk()
        return self._work()

    def _shifter(self) -> Command:
        """狼に変わってから襲う（beast_form）"""
        v, me = self.view, self.view.me
        if me.form == "beast":
            return self._chase()
        if me.form != "human":
            return Command()
        if v.cfg.day_bell and me.evidence and self._report and any(e["kind"] == "body" for e in me.evidence) and self._calm():
            return self._go_ring()
        if not v.hungry:
            self._hungry = v.tick + round(self._patience * TPS)
        elif v.tick >= self._hungry and v.seconds_left > 8:
            prey = self._isolated()
            if prey:
                self._hunt = prey.name
                if self._good_moment(prey):
                    self._stalk(prey)
                    self._lost_at = v.tick + round(v.cfg.change_seconds * TPS)
                    self._flee_to = None
                    return Command(act="change")
                if not me.work or prey.dist < 7:
                    self._stalk(prey)
                    return self._walk()
        return self._work()

    def _calm(self) -> bool:
        """襲った場所から離れて、一息おいてから鐘に向かう"""
        last = next((e for e in reversed(self.view.memory.entries) if e["kind"] in ("to_human", "kill")), None)
        return last is None or self.view.tick - last["tick"] > 3 * TPS

    def _prey_seen(self) -> list[Person]:
        return [p for p in self.view.people if p.name not in self.view.mates]

    def _isolated(self) -> Optional[Person]:
        """見える村人がちょうど一人で、歩いて行ける近さにいるとき"""
        seen = self._prey_seen()
        if len(seen) != 1:
            return None
        p, me = seen[0], self.view.me
        return p if self.view.village.distance(me.x, me.y, p.x, p.y) <= 13 else None

    def _hidden_from(self, p: Person) -> bool:
        me, cfg = self.view.me, self.view.cfg
        return not self.view.village.can_see(p.x, p.y, me.x, me.y, cfg.sight_villager + 0.4)

    def _good_moment(self, p: Person) -> bool:
        me = self.view.me
        way = self.view.village.distance(me.x, me.y, p.x, p.y)
        if self._hidden_from(p):
            return way <= (10 if p.working or not p.moving else 7)
        return way <= 1.8                                 # 見られるが、もう逃げ切れない近さ

    def _stalk(self, p: Person) -> None:
        self.walker.go(p.x, p.y)

    def _chase(self) -> Command:
        v, me = self.view, self.view.me
        if v.prey():
            return Command(act="attack")
        if me.stun:
            return Command()
        seen = self._prey_seen()
        if not me.fed:
            goal = next((p for p in seen if p.name == self._hunt), seen[0] if len(seen) == 1 else None)
            if goal and me.form_left > 10:
                self._hunt = goal.name
                self.walker.go(goal.x, goal.y)
                self._lost_at = v.tick
                return self._walk()
            if v.tick - self._lost_at < 3 * TPS and me.form_left > 10 and not self.walker.arrived(me.x, me.y, 0.5):
                return self._walk()                       # 見失った所まで行ってみる
        # 襲い終わったか、あきらめた：人目のない所まで走って、人に戻る
        if self._flee_to is None or v.tick % 30 == 0:
            self._flee_to = self._hideout(seen)
        self.walker.go(*self._flee_to)
        gone = v.tick - self._last_kill() > round(1.5 * TPS)
        if not seen and gone:
            self._flee_to = None
            return Command(act="change")
        return self._walk()

    def _last_kill(self) -> int:
        return next((e["tick"] for e in reversed(self.view.memory.entries) if e["kind"] == "kill"), -10**9)

    def _hideout(self, seen: list[Person]) -> tuple[float, float]:
        v, me = self.view, self.view.me
        def cost(p: str) -> float:
            x, y = v.village.center(p)
            d = v.village.distance(me.x, me.y, x, y)
            near = min((v.village.distance(q.x, q.y, x, y) for q in seen), default=20)
            return d - 1.5 * near + self.rng.random() * 6 + (30 if d < 6 else 0)
        return v.village.center(min(v.village.places, key=cost))

    # ── 寄り合い ──
    def ask(self, ask: "Ask", meeting: "Meeting") -> None:
        if ask.kind == "plan":                            # 朝の相談
            self._answer = self.planner.propose(meeting)
            return
        if ask.kind in ("plan_vote", "runoff"):
            self._answer = self.planner.choose(ask, meeting)
            return
        self.hear(meeting)
        m = self.mind
        if ask.is_vote:
            self._answer = m.vote(ask)
        elif ask.kind == "report":
            self._answer = self._report_today()
        elif ask.kind == "testimony":
            self._answer = m.testimony()
        elif ask.kind == "discuss":
            self._answer = m.discuss()
        elif ask.kind == "answer":
            self._answer = m.answer(ask.question)
        else:
            self._answer = m.defense()

    def _report_today(self) -> Report:
        """申告：村人は本当の数。人狼は、破棄した品も運んだことにすることがある"""
        did = dict(self.view.carried_today)
        claimed = [x for x in self._tossed.values() if self.rng.random() < CLAIM]
        for item, _ in claimed:
            did[item] = did.get(item, 0) + 1
        if isinstance(self.mind, WolfMind):
            self.mind.pretended = claimed
        said = self.mind.testimony()
        if claimed:                                      # 判定の答え合わせのための印（記録にだけ残る）
            said.private = {**said.private, "over": dict(Counter(x for x, _ in claimed))}
        return Report(did, said)

    def poll(self) -> tuple[bool, "Answer"]:
        if self._answer is None:
            return False, None
        a, self._answer = self._answer, None
        return True, a

    def hear(self, meeting: "Meeting") -> None:
        if getattr(self, "_meeting", 0) != meeting.no:
            self._meeting = meeting.no
            self.mind.open(meeting)
        self.mind.listen(meeting)

    def on_meeting_end(self, meeting: "Meeting") -> None:
        self.hear(meeting)
        self.mind.close(meeting)


class Idle(Controller):
    """何もしない操作役（テスト用。人が抜けたあとの代わりにはボットを使う）"""

    kind = "idle"

    def act(self) -> Command:
        return Command()

    def ask(self, ask, meeting) -> None:
        self._ask = ask

    def poll(self):
        return True, blank(self._ask)
