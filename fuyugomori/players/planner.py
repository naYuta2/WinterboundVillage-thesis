"""規則ボットの、朝の相談での考え方。

- 村人：持ち分の偏りをならす案を出し、偏りが少なく、疑わしくない人の案に入れる
- 人狼：ならしたうえで、自分が多めに引き受ける案を出すことがある（票を集めるため）。仲間の案があれば、そちらに入れることが多い

人間の相手と、仕組みの確認のための簡単なもの。
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from ..council import DRAFT, difference
from ..game import CHORES, Table
from ..meeting import Proposal
from .base import View

if TYPE_CHECKING:
    from ..council import Council
    from ..meeting import Ask
    from .mind import Mind

QUIET = 0.2            # 案を出さない割合
MATE = 0.65            # 人狼が、仲間の案に入れる割合


def spread(table: Table) -> int:
    n = [len(x) for x in table.values()]
    return max(n) - min(n)


class Planner:
    def __init__(self, view: View, rng: random.Random, tone: str, mind: "Mind"):
        self.v, self.rng, self.tone, self.mind = view, rng, tone, mind

    # ── 案を出す ──
    def propose(self, council: "Council") -> Proposal:
        if self.rng.random() < QUIET:
            return Proposal()
        table = {n: list(x) for n, x in council.draft.items()}
        heavy = max(table, key=lambda n: (len(table[n]), n))
        while spread(table) > 1:
            src = self._pick(table, max)
            self._give(table, src, self._pick(table, min))
        extra = 0
        if self.v.is_wolf and self.rng.random() < 0.5:         # 多めに引き受けて、いい人に見せる
            for _ in range(self.rng.randint(1, 2)):
                src = max((n for n in table if n != self.v.name), key=lambda n: (len(table[n]), self.rng.random()))
                if table[src]:
                    self._give(table, src, self.v.name)
                    extra += 1
        moves = difference(council.draft, table)
        if not moves:
            return Proposal()
        return Proposal(moves, self._say(heavy, extra, len(council.draft[heavy])))

    def _pick(self, table: Table, best) -> str:
        n = best(len(x) for x in table.values())
        return self.rng.choice([p for p, x in table.items() if len(x) == n])

    def _give(self, table: Table, src: str, dst: str) -> None:
        """品を 1 つ渡す。受け取る人がもう行く場所のものがあれば、それを選ぶ（まとめて運べるように）"""
        st = self.v.village.stations
        going = {st[CHORES[x].src].place for x in table[dst]}
        near = [x for x in table[src] if st[CHORES[x].src].place in going]
        x = self.rng.choice(near or table[src])
        table[src].remove(x)
        table[dst].append(x)

    def _say(self, heavy: str, extra: int, n: int) -> str:
        me = {"polite": "わたし", "plain": "自分", "blunt": "おれ"}[self.tone]
        if extra:
            return {"polite": f"{me}が少し多めに運びますね。", "plain": f"{me}が多めに運ぶよ。", "blunt": f"力仕事は{me}がやる。"}[self.tone]
        if heavy == self.v.name:
            return {"polite": f"{n}つは多いので、少し分けてもらえますか。", "plain": f"{n}つは多いよ。少し分けてほしいな。", "blunt": f"{n}つは多すぎる。分けてくれ。"}[self.tone]
        return {"polite": f"{heavy}さんが多すぎるので、みんなで分けました。", "plain": f"{heavy}が多すぎるから、みんなで分けたよ。", "blunt": f"{heavy}が多すぎる。分けろ。"}[self.tone]

    # ── 投票する ──
    def choose(self, ask: "Ask", council: "Council") -> str:
        options = [o for o in ask.options if o]
        mates = [o for o in options if o != DRAFT and set(council.card(o).authors) & {self.v.name, *self.v.mates}]
        if self.v.is_wolf and mates and self.rng.random() < MATE:
            return self.rng.choice(mates)
        return max(options, key=lambda o: self._score(council, o), default="")

    def _score(self, council: "Council", key: str) -> float:
        c = council.card(key)
        mine = len(c.table.get(self.v.name, []))
        doubt = max((self.mind.sus.get(n, 0.0) for n in c.authors), default=0.0)
        return -spread(c.table) - 0.6 * mine - 4 * doubt + self.rng.random() * 1.5


