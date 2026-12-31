"""人間の操作役。画面から届いた操作をためておき、次の tick に渡す"""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING, Any, Optional

from ..config import TPS
from ..game import CHORES, Command
from ..meeting import Proposal, Report, Speech
from .base import Controller, View
from .crow import Pilot
from .mind import Mind

if TYPE_CHECKING:
    from ..meeting import Answer, Ask, Meeting

ACTS = ("work", "discard", "ring", "change", "attack", "caw")
STOP_REACH = 0.4       # 止まった位置として受け取る、今の位置からの距離の上限（ユニット）
STOP_TICKS = 4         # そこまで詰めるのに使ってよい tick
IDLE_SECONDS = 12      # カラスのとき、これだけ操作がなければ、支度は自動で進める（1 人でも手を止めると、村人が支度で勝てなくなるので）


class Human(Controller):
    kind = "human"

    def __init__(self, view: View):
        super().__init__(view)
        self._move = (0.0, 0.0)
        self._stop: Optional[tuple[float, float, int]] = None       # 画面で止まった位置（x, y, 残りの tick）
        self._act = ("", "")
        self._touched = 0                                 # 最後に操作した tick（カラスのとき）
        self.pilot = Pilot(view)
        self._say = ""
        self._ask: Optional["Ask"] = None
        self._answer: Optional["Answer"] = None

    # ── 画面から ──
    def move(self, mx: Any, my: Any, stop_at: Any = None) -> None:
        """動く向き。止まるときは、画面で止まった位置を stop_at で受け取れる（1 tick に満たない端数を、普段の速さで詰める）"""
        try:
            x, y = float(mx), float(my)
            sx, sy = (float(stop_at[0]), float(stop_at[1])) if stop_at else (math.nan, math.nan)
        except (TypeError, ValueError, IndexError, KeyError):
            return
        if math.isfinite(x) and math.isfinite(y):
            if x or y:
                self._touched = self.view.tick
            self._move = (x, y)
            self._stop = (sx, sy, STOP_TICKS) if x == y == 0 and math.isfinite(sx) and math.isfinite(sy) else None

    def press(self, act: str, target: str = "") -> None:
        if act in ACTS:
            self._touched = self.view.tick
            self._act = (act, str(target))

    def say(self, text: str) -> None:
        self._say = str(text)

    def speak(self, text: str, to: str = "", ask_id: Optional[int] = None) -> None:
        if self._ask and not self._ask.is_vote and self._ask.kind not in ("plan", "report") and ask_id in (None, self._ask.id):
            self._answer = Speech(str(text), to=str(to or ""))

    def vote(self, target: str, ask_id: Optional[int] = None) -> None:
        if self._ask and self._ask.is_vote and ask_id in (None, self._ask.id):
            self._answer = str(target or "")

    def propose(self, moves: Any, say: str = "", ask_id: Optional[int] = None) -> None:
        """朝の案（動かした品だけ。空なら、案を出さない）"""
        if self._ask and self._ask.kind == "plan" and ask_id in (None, self._ask.id):
            self._answer = Proposal([m for m in moves if isinstance(m, dict)] if isinstance(moves, list) else [], str(say or ""))

    def declare(self, did: Any, text: str = "", ask_id: Optional[int] = None) -> None:
        """日没の申告（品ごとの数と、ひとこと）"""
        if self._ask and self._ask.kind == "report" and ask_id in (None, self._ask.id):
            ok = {str(k): v for k, v in did.items() if isinstance(v, int) and not isinstance(v, bool)} if isinstance(did, dict) else {}
            self._answer = Report(ok, Speech(str(text or "")))

    def draft(self) -> str:
        """自分の記録をそのまま話す下書き（事実だけ。人狼が使えば、襲撃のことは含まれないが、作り話もしない）"""
        m = Mind(self.view, random.Random(0), "plain", CHORES)
        m.open(self._meeting)
        line = self._ask.question if self._ask else None
        return (m.answer(line) if line else m.truthful()).text

    # ── session から ──
    def act(self) -> Command:
        act, target = self._act
        cmd = Command(self._move[0], self._move[1], act, target, self._say)
        if self._stop:
            self._settle(cmd)
        self._act, self._say = ("", ""), ""
        if not self.view.me.crow:
            self._touched = self.view.tick
        return self.pilot.chore() if self.auto else cmd

    @property
    def auto(self) -> bool:
        """手を離しているカラス。支度だけを自動で進める（鳴くのは本人だけ）。操作すれば、すぐ本人に戻る"""
        v = self.view
        return v.me.crow and v.tick - max(self._touched, v.dawn) > IDLE_SECONDS * TPS

    def _settle(self, cmd: Command) -> None:
        """画面で止まった位置まで詰める。作業や襲撃を始めたら、もう動かない"""
        me, (x, y, left) = self.view.me, self._stop
        step = (self.view.cfg.crow_speed if me.crow else self.view.cfg.beast_speed if me.form == "beast" else self.view.cfg.speed) / TPS
        d = math.hypot(x - me.x, y - me.y)
        k = min(1.0, d / step)
        if cmd.act or me.work or left <= 0 or d > STOP_REACH or k <= 0.05:
            self._stop = None
            return
        self._stop = (x, y, left - 1)
        cmd.mx, cmd.my, cmd.nudge = (x - me.x) / d * k, (y - me.y) / d * k, True

    def ask(self, ask: "Ask", meeting: "Meeting") -> None:
        self._ask, self._answer, self._meeting = ask, None, meeting
        self._move, self._stop = (0.0, 0.0), None

    def poll(self) -> tuple[bool, "Answer"]:
        if self._answer is None:
            return False, None
        a, self._answer, self._ask = self._answer, None, None
        return True, a
