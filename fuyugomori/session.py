"""試合を進める係：Game と Meeting に、操作役（人間・ボット・LLM）の答えを渡し、起きたことを記録に回す。

- run()     時計を気にせず、できるだけ速く最後まで回す（ヘッドレス。LLM の返事を待つ間、村の時計は止まる）
- pump()    ブラウザ版の実時間の進行。0.05 秒ごとに 1 回呼ぶ（server.py と、ブラウザだけで動く版が使う）
"""

from __future__ import annotations

import time
from collections import Counter
from pathlib import Path
from typing import Callable, Optional

from .config import Config
from .council import Council
from .game import Game
from .meeting import Ask, Gathering, Line, Meeting, blank
from .players.base import Controller, View
from .players.bot import Bot
from .record import Recorder, summary
from .village import Village

Factory = Callable[[View], Optional[Controller]]


class Session:
    def __init__(self, cfg: Config, seed: int = 0, names: Optional[list[str]] = None, roles: Optional[dict[str, str]] = None,
                 factories: Optional[dict[str, Factory]] = None, run_dir: Optional[str | Path] = None, frames: bool = True,
                 village: Optional[Village] = None):
        """factories: 名前 → 操作役を作る関数。ない人と、None が返った人は規則ボット"""
        self.game = Game(cfg, village=village, names=names, roles=roles, seed=seed)
        self.meeting: Optional[Meeting] = None
        self.meetings: list[Meeting] = []
        self.council: Optional[Council] = None                   # 朝の相談（分担が決まるまで）
        self.councils: list[Council] = []
        self.controllers: dict[str, Controller] = {}
        for n in self.game.players:
            make, view = (factories or {}).get(n), View(self.game, n)
            self.controllers[n] = (make(view) if make else None) or Bot(view, seed)
        self.recorder = Recorder(run_dir, self.game, {n: c.info() for n, c in self.controllers.items()}, frames) if run_dir else None
        if self.recorder:
            for n, c in self.controllers.items():
                c.log_to(self.recorder.system / n)
        self.listeners: list[Callable[[dict], None]] = []       # 起きたことを受け取る関数（画面の音や知らせ）
        self.log: list[dict] = []                                # 起きたことの全部（結果の画面で使う）
        self.result: Optional[dict] = None
        self._asked: dict[str, int] = {}                         # 名前 → 渡し終えた問いの番号
        self.closing: Optional[Gathering] = None                 # 終わったばかりの寄り合いか相談（実時間では、結果を見せる間だけ入っている）
        self._quiet_until = 0.0
        self._ask_since: dict[str, float] = {}

    # ── 共通 ──
    def start(self) -> None:
        self.game.start()
        self._drain()
        self._morning()

    @property
    def talk(self) -> Optional[Gathering]:
        """いま開かれている、朝の相談か寄り合い"""
        return self.council or self.meeting

    def limit(self, a: Ask) -> float:
        """人間の持ち時間（秒）"""
        cfg = self.game.cfg
        return {"plan": cfg.human_plan_seconds, "plan_vote": cfg.human_plan_vote_seconds, "runoff": cfg.human_runoff_seconds,
                "report": cfg.human_report_seconds}.get(a.kind, cfg.human_vote_seconds if a.is_vote else cfg.human_speak_seconds)

    @property
    def over(self) -> bool:
        return self.game.phase == "over"

    def _drain(self) -> None:
        evs, self.game.events = self.game.events, []
        if not evs:
            return
        self.log += evs
        if self.recorder:
            self.recorder.events(evs)
        for e in evs:
            for f in self.listeners:
                f(e)

    def _day_tick(self) -> None:
        g = self.game
        g.step({n: self.controllers[n].act() for n in g.active()})
        if self.recorder:
            self.recorder.tick()
        if g.phase == "meeting":
            self._open_meeting()
        self._drain()
        self._maybe_finish()

    def _morning(self) -> None:
        """分担を決める朝なら、相談を始める"""
        if self.game.phase == "plan":
            self.council = Council(self.game)
            self.councils.append(self.council)
            self._asked.clear()

    def _close_council(self) -> None:
        m, self.council = self.council, None
        self.game.allot(m.result, m.how, m.by)
        if self.recorder:
            self.recorder.council(m)
        for n in self.game.active():
            self.controllers[n].on_council_end(m)
        self._drain()

    def _open_meeting(self) -> None:
        if self.recorder:
            self.recorder.history()
        self.meeting = Meeting(self.game)
        self.meetings.append(self.meeting)
        self._asked.clear()

    def _deliver_asks(self) -> None:
        """まだ渡していない問いを、操作役に渡す"""
        m = self.talk
        for who, a in list(m.asks.items()):
            if self._asked.get(who) != a.id:
                self._asked[who] = a.id
                self._ask_since[who] = time.monotonic()
                self.controllers[who].ask(a, m)

    def was_asked(self, who: str, a: Ask) -> bool:
        return self._asked.get(who) == a.id

    def forget_ask(self, who: str) -> None:
        """操作役を入れ替えたとき：待っている問いを、もう一度渡す"""
        self._asked.pop(who, None)

    def _submit(self, who: str, value) -> None:
        """答えを寄り合い（か朝の相談）に渡し、進んだら全員に知らせる"""
        m = self.talk
        if m is self.council:
            m.answer(who, value)
            self._drain()
            if m.done:
                self._close_council()
            return
        before = len(m.lines), len(m.ballots)
        m.answer(who, value)
        if (len(m.lines), len(m.ballots)) != before:
            for n in m.alive:
                self.controllers[n].hear(m)
        self._drain()
        if m.done:
            self._close_meeting()

    def _close_meeting(self) -> None:
        m, self.meeting = self.meeting, None
        self.game.close_meeting(m.exiled or None)
        if self.recorder:
            self.recorder.meeting(m)
        for n in m.alive:
            self.controllers[n].on_meeting_end(m)
        for n in self.game.crows():
            if n not in m.alive:
                self.controllers[n].overhear(m)
        self._drain()
        self._maybe_finish()
        self._morning()

    def _maybe_finish(self) -> None:
        if self.over and self.result is None:
            for c in self.controllers.values():
                c.close()
            used: Counter[str] = Counter()
            for c in self.controllers.values():
                used.update(c.usage())
            self.result = self.recorder.finish(dict(used)) if self.recorder else {**summary(self.game, self.log), **used}

    # ── ヘッドレス ──
    def run(self, on_meeting: Optional[Callable[[Meeting], None]] = None) -> dict:
        try:
            return self._run(on_meeting)
        except BaseException:                                    # LLM が使えなくなった・Ctrl+C。そこまでの記録は残す
            if self.recorder:
                self.recorder.history()
            raise

    def _run(self, on_meeting: Optional[Callable[[Meeting], None]]) -> dict:
        if self.game.phase == "ready":
            self.start()
        while not self.over:
            if self.talk is None:
                while not all(self.controllers[n].ready() for n in self.game.active()):
                    time.sleep(0.005)
                self._day_tick()
                continue
            m = self.talk
            self._deliver_asks()
            moved = False
            for who in list(m.asks):
                ok, value = self.controllers[who].poll()
                if ok:
                    moved = True
                    self._submit(who, value)
            if m.done and on_meeting and isinstance(m, Meeting):
                on_meeting(m)
            if not moved:
                time.sleep(0.005)
        return self.result

    # ── 実時間 ──
    def pump(self, wait_for_llm: bool = False) -> None:
        """実時間で 1 コマ進める。支度の時間なら 1 tick、寄り合いなら届いている答えを 1 つ進める"""
        if (self.meeting is None or self.council) and time.monotonic() < self._quiet_until:
            return                                               # 配役や、寄り合いの結果を読む間
        self.closing = None
        if self.over:
            return
        if self.talk is None:
            if wait_for_llm and not all(self.controllers[n].ready() for n in self.game.active()):
                return
            self._day_tick()
            if self.meeting:
                self._quiet_until = time.monotonic() + 3.5       # 集まって、点呼と帳簿を読む間
            return
        m, now = self.talk, time.monotonic()
        if now < self._quiet_until:
            return
        self._deliver_asks()
        for who in list(m.asks):
            a = m.asks[who]
            c = self.controllers[who]
            ok, value = c.poll()
            if not ok and c.kind == "human" and now - self._ask_since[who] > self.limit(a):
                ok, value = True, blank(a)
            if ok:
                n, stage = len(m.lines), m.stage
                self._submit(who, value)
                if self.talk is not m:
                    self.closing = m
                    self.hold(8.0)
                    return
                if isinstance(m, Council):
                    continue
                if stage == "report" and m.stage != "report":
                    self._quiet_until = now + 9.0                # 点呼と、分担・申告・帳簿の表を読む間
                    return
                if len(m.lines) > n:
                    self._quiet_until = now + self._reading_time(m.lines[-1])
                elif m.stage in ("defense", "verdict"):
                    self._quiet_until = now + 2.5                # 開票を見る間
                if now < self._quiet_until:
                    return

    def deadline(self, who: str) -> Optional[float]:
        """人間の番の残り秒"""
        m = self.talk
        if not m or who not in m.asks or who not in self._ask_since:
            return None
        return max(0.0, self.limit(m.asks[who]) - (time.monotonic() - self._ask_since[who]))

    def _reading_time(self, line: Line) -> float:
        """次の人が話すまでの間。人間がいないときや、話したのが人間のときは短い"""
        if not any(c.kind == "human" for c in self.controllers.values()) or self.controllers[line.who].kind == "human":
            return 0.8
        return min(5.0, 1.0 + 0.035 * len(line.text))

    def hold(self, seconds: float) -> None:
        """実時間の進行を、この秒数だけ待たせる"""
        self._quiet_until = time.monotonic() + seconds

    def skip_wait(self) -> None:
        """「先へ」：今の間を飛ばす"""
        self._quiet_until = 0.0
