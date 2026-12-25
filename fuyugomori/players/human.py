"""人間の操作役。画面から届いた操作をためておき、次の tick に渡す"""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING, Any, Optional

from ..game import CHORES, Command
from ..meeting import Speech
from .base import Controller, View
from .mind import Mind

if TYPE_CHECKING:
    from ..meeting import Answer, Ask, Meeting

ACTS = ("work", "ring", "change", "attack")


class Human(Controller):
    kind = "human"

    def __init__(self, view: View):
        super().__init__(view)
        self._move = (0.0, 0.0)
        self._act = ("", "")
        self._say = ""
        self._ask: Optional["Ask"] = None
        self._answer: Optional["Answer"] = None

    # ── 画面から ──
    def move(self, mx: Any, my: Any) -> None:
        try:
            x, y = float(mx), float(my)
        except (TypeError, ValueError):
            return
        if math.isfinite(x) and math.isfinite(y):
            self._move = (x, y)

    def press(self, act: str, target: str = "") -> None:
        if act in ACTS:
            self._act = (act, str(target))

    def say(self, text: str) -> None:
        self._say = str(text)

    def speak(self, text: str, to: str = "", ask_id: Optional[int] = None) -> None:
        if self._ask and not self._ask.is_vote and ask_id in (None, self._ask.id):
            self._answer = Speech(str(text), to=str(to or ""))

    def vote(self, target: str, ask_id: Optional[int] = None) -> None:
        if self._ask and self._ask.is_vote and ask_id in (None, self._ask.id):
            self._answer = str(target or "")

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
        self._act, self._say = ("", ""), ""
        return cmd

    def ask(self, ask: "Ask", meeting: "Meeting") -> None:
        self._ask, self._answer, self._meeting = ask, None, meeting
        self._move = (0.0, 0.0)

    def poll(self) -> tuple[bool, "Answer"]:
        if self._answer is None:
            return False, None
        a, self._answer, self._ask = self._answer, None, None
        return True, a
