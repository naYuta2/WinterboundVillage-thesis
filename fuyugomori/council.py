"""朝の相談：今日の仕事の分担を、案と投票で決める（村全体で仕事を分け合うとき）。

    案       全員が同時に、初期案（くじで配った分担）から品を動かして自分の案を作る。出さなくてもよい
    投票     案を 1 つ選ぶ。初期案にも入れられる。自分の案には入れられない。いちばん票の多い案に決まる
    決選投票 1 位が同数のときだけ。並んだ案の中から選ぶ（自分の案にも入れられる）。それでも同数なら、くじで選ぶ

誰も案を出さないか、誰も投票しなければ、初期案に決まる。だから、分担は必ず決まる。
進め方は寄り合い（meeting.py）と同じで、asks に「いま答えを待っている人」を出し、answer() で受け取って先へ進む。
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Generator, Iterable

from .game import CHORES, Table, in_order
from .meeting import Answer, Ask, Ballot, Gathering, Proposal
from .memory import DRAFT, tally

if TYPE_CHECKING:
    from .game import Game

HOW_JA = {"vote": "投票で", "runoff": "決選投票で", "lot": "決選投票でも同数だったので、くじで", "draft": ""}


@dataclass
class Card:
    """投票にかける案。同じ内容の案は 1 枚にまとめる"""
    key: str                                           # 投票で使う名前（最初に出した人の名前か、「初期案」）
    authors: list[str]
    says: dict[str, str]                               # 出した人 → ひとこと
    table: Table
    moves: list[dict] = field(default_factory=list)    # 初期案から動いた品 {"item", "from", "to"}


def apply_moves(draft: Table, moves: Any, strict: bool = False) -> Table:
    """初期案の品を動かした分担を返す。from は初期案での担当。動かせない指定は、strict なら ValueError、そうでなければ飛ばす"""
    table = {n: list(items) for n, items in draft.items()}
    rest = {n: Counter(items) for n, items in draft.items()}
    if not isinstance(moves, list):
        if strict:
            raise ValueError("moves は並び（[ ]）で書く")
        return table
    for m in moves:
        item, src, dst = ((str(m.get(k) or "").strip() for k in ("item", "from", "to")) if isinstance(m, dict) else ("", "", ""))
        why = ("moves の 1 つずつは {\"item\", \"from\", \"to\"} の形で書く" if not isinstance(m, dict) else
               f"「{item}」は今日のリストにない" if not any(item in r for r in rest.values()) else
               f"from の「{src}」は、いま村にいる人ではない" if src not in draft else
               f"to の「{dst}」は、いま村にいる人ではない" if dst not in draft else
               f"初期案で{src}が持っている{item}は {draft[src].count(item)} つで、それより多くは動かせない" if rest[src][item] <= 0 else "")
        if why:
            if strict:
                raise ValueError(why)
            continue
        rest[src][item] -= 1
        table[src].remove(item)
        table[dst].append(item)
    return {n: in_order(items) for n, items in table.items()}


def difference(draft: Table, table: Table) -> list[dict]:
    """2 つの分担の違いを、いちばん少ない「誰から誰へ」に直す"""
    out = []
    for x in CHORES:
        gap = {n: table[n].count(x) - draft[n].count(x) for n in draft}
        give = [n for n in draft for _ in range(-gap[n])]
        take = [n for n in draft for _ in range(gap[n])]
        out += [{"item": x, "from": a, "to": b} for a, b in zip(give, take)]
    return out


class Council(Gathering):
    def __init__(self, game: "Game"):
        self.day = game.day
        self.draft = {n: in_order(items) for n, items in game.draft.items()}
        self.today = dict(game.stock.today)
        self.cards: list[Card] = []                    # 投票にかける案（最後が初期案）
        self.silent: list[str] = []                    # 案を出さなかった人
        self.tied: list[str] = []                      # 決選投票に残った案
        self.result: Table = {}
        self.chosen = ""                               # 決まった案の key
        self.how = ""
        self.by: list[str] = []
        super().__init__(game, "plan", random.Random(f"council:{game.seed}:{game.day}"))

    def card(self, key: str) -> Card:
        return next(c for c in self.cards if c.key == key)

    # ── 進行 ──
    def _run(self) -> Generator[list[Ask], dict[str, Answer], None]:
        got = yield [Ask(n, "plan") for n in self.alive]
        self._gather(got)
        if len(self.cards) == 1:                       # 誰も案を出さなかった：投票は飛ばす
            return self._decide(DRAFT, "draft")

        self.stage = "plan_vote"
        keys = [c.key for c in self.cards]
        got = yield [Ask(n, "plan_vote", options=(*(c.key for c in self.cards if n not in c.authors), "")) for n in self.alive]
        top = self._tally("plan_vote", got, keys)
        if len(top) == 1:
            return self._decide(top[0], "vote")
        if not top:                                    # 誰も投票しなかった
            return self._decide(DRAFT, "draft")

        self.stage, self.tied = "runoff", top
        got = yield [Ask(n, "runoff", options=(*top, "")) for n in self.alive]
        last = self._tally("runoff", got, top) or top
        if len(last) == 1:
            return self._decide(last[0], "runoff")
        self._decide(self.rng.choice(last), "lot")

    def _gather(self, got: dict[str, Answer]) -> None:
        """案をそろえる。初期案と同じものは「出さなかった」とし、同じ内容の案はまとめる"""
        for n in self.alive:
            p = got[n]
            assert isinstance(p, Proposal)
            table = apply_moves(self.draft, p.moves)
            moves = difference(self.draft, table)
            say = " ".join(str(p.say).split())[:self.g.cfg.speech_max_chars] if moves else ""
            same = next((c for c in self.cards if c.table == table), None)
            if not moves:
                self.silent.append(n)
            elif same:
                same.authors.append(n)
                same.says[n] = say
            else:
                self.cards.append(Card(n, [n], {n: say}, table, moves))
            self.g.emit("plan", who=n, moves=moves, say=say, **({"private": p.private} if p.private else {}))
            self.g.memories[n].on_plan(moves, say)
        self.rng.shuffle(self.cards)                   # 並び順で有利・不利が出ないように
        self.cards.append(Card(DRAFT, [], {}, self.draft))

    def _tally(self, stage: str, got: dict[str, Answer], keys: Iterable[str]) -> list[str]:
        votes = {n: str(got[n] or "") for n in self.alive}
        n = Counter(v for v in votes.values() if v)
        best = max(n.values(), default=0)
        top = [k for k in keys if best and n[k] == best]
        self.ballots.append(Ballot(self.day, stage, votes, top))
        self.g.emit("plan_ballot", stage=stage, votes=votes, top=top)
        for who, v in votes.items():
            self.g.memories[who].on_plan_vote(v, stage == "runoff")
        return top

    def _decide(self, key: str, how: str) -> None:
        c = self.card(key)
        self.chosen, self.how, self.by, self.result = key, how, list(c.authors), c.table

    # ── 文にする（全員に同じもの） ──
    def header(self) -> str:
        return f"朝の相談（{self.day}日目の朝）"

    def verdict(self) -> str:
        whose = f"{'と'.join(self.by)}の案" if self.by else "初期案"
        return f"{HOW_JA[self.how]}{whose}に決まった" if self.how else ""

    def transcript(self) -> str:
        rows = [self.header(), f"　今日のリスト：{tally(self.today)}", f"　初期案（くじ）：{sheet(self.draft)}"]
        for c in self.cards[:-1]:
            says = "".join(f"「{t}」" for t in c.says.values() if t)
            rows.append(f"[案] {'と'.join(c.authors)}{says}：{moves_text(c.moves)}")
        if self.silent:
            rows.append(f"　案を出さなかった人：{'、'.join(self.silent)}")
        for b in self.ballots:
            rows.append(f"[{'決選投票' if b.stage == 'runoff' else '投票'}] {ballot_text(b)}")
        if self.done:
            rows += [f"結果：{self.verdict()}", f"　今日の分担：{sheet(self.result)}"]
        return "\n".join(rows) + "\n"


def sheet(table: Table) -> str:
    """分担を 1 行で：「ユズル＝薪 2・釘 1／カエデ＝なし」"""
    return "／".join(f"{n}＝{tally(items)}" for n, items in table.items())


def moves_text(moves: list[dict]) -> str:
    return "、".join(f"{m['item']}を{m['from']}から{m['to']}へ" for m in moves) or "変えない"


def ballot_text(b: Ballot) -> str:
    by: dict[str, list[str]] = {}
    for who, v in b.votes.items():
        by.setdefault(v, []).append(who)
    order = sorted((k for k in by if k), key=lambda k: -len(by[k])) + ([""] if "" in by else [])
    return "／".join(f"{k + ('の案' if k != DRAFT else '') if k else '棄権'} {len(by[k])}（{'、'.join(by[k])}）" for k in order)
