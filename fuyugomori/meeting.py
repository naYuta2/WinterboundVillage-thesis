"""寄り合い（会議）の進行。

    申告   今日運んだ数を、全員が同時に書く。書き終わってから、点呼と帳簿と並べて見せる（村全体で仕事を分け合うとき）。
           添えたひとことが、それぞれの最初の発言になる
    証言   全員が 1 回ずつ話す（鐘を鳴らした人が最初。あとはくじ）。申告がないときだけ
    議論   番を回す。話すことがなければ見送れる。名指しで問われた人は、その場で答える
    指名   追放したい人に全員が同時に投票する（棄権もできる）
    弁明   票を集めた人が、最後に一度だけ話す
    決選   弁明した人の中から、追放する人に投票する。棄権より多く、ただ一人だけ最多なら追放

だれが何を考えて話すかは知らない。asks に「いま答えを待っている人」を出し、answer() で受け取って先へ進む。
人間・ボット・LLM のどれでも、同じ問いに同じ形で答える。
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Generator, Optional, Union

from .memory import tally

if TYPE_CHECKING:
    from .game import Game

SPEAK = ("testimony", "discuss", "answer", "defense")
VOTE = ("nominate", "verdict", "plan_vote", "runoff")      # 後ろの 2 つは、朝の相談（council.py）
STAGE_JA = {"report": "申告", "testimony": "証言", "discuss": "議論", "nominate": "指名", "defense": "弁明", "verdict": "決選", "done": "終わり",
            "plan": "案", "plan_vote": "投票", "runoff": "決選投票"}


@dataclass
class Ask:
    """ある人への問い。話す・選ぶ（is_vote）・分担の案を出す（plan）・運んだ数を申告する（report）"""
    who: str
    kind: str
    question: Optional["Line"] = None      # answer のとき、答える相手の発言
    options: tuple[str, ...] = ()          # vote のとき、選べる人（自分は入っていない。空文字は棄権）
    id: int = 0

    @property
    def is_vote(self) -> bool:
        return self.kind in VOTE


@dataclass
class Speech:
    """話す番への答え。text が空なら見送り"""
    text: str = ""
    to: str = ""                                       # 問いかける相手（議論のときだけ）
    claims: Optional[list[dict]] = None                # 発言を主張に分けたもの（ボットだけが付ける。words.py）
    private: dict[str, Any] = field(default_factory=dict)   # 記録にだけ残すもの（考え・どの嘘か・LLM の失敗など）


@dataclass
class Proposal:
    """朝の案。moves は初期案から動かす品 {"item", "from", "to"}。空なら、案を出さない"""
    moves: list[dict] = field(default_factory=list)
    say: str = ""
    private: dict[str, Any] = field(default_factory=dict)


@dataclass
class Report:
    """日没の申告。did は品ごとの数。None なら申告しなかった（時間切れや LLM の失敗）"""
    did: Optional[dict[str, int]] = None
    speech: Speech = field(default_factory=Speech)     # 添えるひとこと


@dataclass
class Line:
    """みんなに聞こえた発言"""
    no: int
    meeting: int
    stage: str
    who: str
    text: str
    to: str = ""
    claims: Optional[list[dict]] = None                # lie の印は消してある


@dataclass
class Ballot:
    meeting: int
    stage: str
    votes: dict[str, str]                              # 投票した人 → 相手（空文字は棄権）
    top: list[str]                                     # 残った人（指名なら弁明へ、決選なら追放）


Answer = Union[Speech, Proposal, Report, str, None]


def blank(ask: Ask) -> Answer:
    """答えがなかったときの答え（棄権・見送り・案なし・申告なし）"""
    return "" if ask.is_vote else Proposal() if ask.kind == "plan" else Report() if ask.kind == "report" else Speech()


class Gathering:
    """問いを出して、答えがそろったら先へ進む仕組み（寄り合いと、朝の相談で使う）"""

    def __init__(self, game: "Game", stage: str, rng: random.Random):
        self.g = game
        self.alive = game.alive()
        self.rng = rng
        self.stage = stage
        self.lines: list[Line] = []
        self.ballots: list[Ballot] = []
        self.done = False
        self.asks: dict[str, Ask] = {}
        self._answers: dict[str, Answer] = {}
        self._ask_id = 0
        self._gen = self._run()
        self._post(next(self._gen))

    # ── 外とのやりとり ──
    def answer(self, who: str, value: Answer) -> None:
        """待っている問いに答える。全員そろったら先へ進む"""
        ask = self.asks.pop(who, None)
        if ask is None:
            return
        if ask.is_vote:
            value = value if isinstance(value, str) and value in ask.options else ""
        elif type(value) is not type(blank(ask)):
            value = blank(ask)
        self._answers[who] = value
        if self.asks:
            return
        answers, self._answers = self._answers, {}
        try:
            self._post(self._gen.send(answers))
        except StopIteration:
            self.done, self.stage = True, "done"

    def _post(self, asks: list[Ask]) -> None:
        for a in asks:
            self._ask_id += 1
            a.id = self._ask_id
        self.asks = {a.who: a for a in asks}

    def _run(self) -> Generator[list[Ask], dict[str, Answer], None]:
        raise NotImplementedError


class Meeting(Gathering):
    def __init__(self, game: "Game"):
        self.no = game.meeting_no
        self.call = game.call
        self.accused: list[str] = []
        self.exiled = ""
        self.hands: list[str] = []                     # 議論で、次に話したいと手を挙げた人
        self.reports: dict[str, Optional[dict[str, int]]] = {}      # 申告：名前 → 品ごとの数（None は申告なし）
        self.called = not game.cfg.reporting           # 点呼と帳簿が読み上げられたか（申告があるときは、書き終わってから）
        super().__init__(game, "report" if game.cfg.reporting else "testimony", random.Random(f"meeting:{game.seed}:{game.meeting_no}"))

    def raise_hand(self, who: str) -> bool:
        if self.stage != "discuss" or who not in self.alive or who in self.hands or who in self.asks:
            return False
        self.hands.append(who)
        return True

    # ── 進行 ──
    def _run(self) -> Generator[list[Ask], dict[str, Answer], None]:
        order = list(self.alive)
        self.rng.shuffle(order)
        caller = self.call["caller"]
        if caller in order:
            order.remove(caller)
            order.insert(0, caller)
        if self.g.cfg.reporting:
            got = yield [Ask(n, "report") for n in self.alive]
            for who in order:
                self._declare(who, got[who])
            self.g.roll_call()
            self.called = True
            for who in order:
                self._say(who, "report", got[who].speech)
        else:
            for who in order:
                got = yield [Ask(who, "testimony")]
                self._say(who, "testimony", got[who])

        self.stage = "discuss"
        yield from self._discussion()

        self.stage = "nominate"
        got = yield [Ask(n, "nominate", options=self._options(n, self.alive)) for n in self.alive]
        ballot = self._count("nominate", got)
        if self.g.cfg.defense and 1 <= len(ballot.top) <= self.g.cfg.max_accused:
            self.stage, self.accused = "defense", ballot.top
            for who in ballot.top:
                got = yield [Ask(who, "defense")]
                self._say(who, "defense", got[who])
            self.stage = "verdict"
            asks = [Ask(n, "verdict", options=self._options(n, self.accused)) for n in self.alive if self.accused != [n]]
            got = yield asks                           # 残ったのが自分だけの人は、選ぶ相手がいないので聞かずに棄権とする
            ballot = self._count("verdict", {n: got.get(n, "") for n in self.alive})
        self.exiled = ballot.top[0] if len(ballot.top) == 1 else ""

    def _discussion(self) -> Generator[list[Ask], dict[str, Answer], None]:
        limit = 3 * len(self.alive)
        start = len(self.lines)
        for _ in range(self.g.cfg.discussion_rounds):
            queue = list(self.alive)
            self.rng.shuffle(queue)
            spoke = False
            while queue or self.hands:
                if self.hands:                                 # 手を挙げた人が先
                    who = self.hands.pop(0)
                    if who in queue:
                        queue.remove(who)
                else:
                    who = queue.pop(0)
                got = yield [Ask(who, "discuss")]
                line = self._say(who, "discuss", got[who])
                if line is None:
                    continue
                spoke = True
                if line.to:
                    got = yield [Ask(line.to, "answer", question=line)]
                    self._say(line.to, "answer", got[line.to])
                if len(self.lines) - start >= limit:
                    return
            if not spoke:
                return

    def _declare(self, who: str, r: Answer) -> None:
        """申告を受け取る。今日のリストにない品は外し、数はリストの数までにする"""
        assert isinstance(r, Report)
        today, did = self.call["work"], None
        if r.did is not None:
            did = {x: min(n, int(r.did.get(x) or 0)) for x, n in today.items() if int(r.did.get(x) or 0) > 0}
        actual = self.g.carried_today(who)
        self.reports[who] = did
        private = r.speech.private
        self.g.emit("report", meeting=self.no, who=who, did=did, actual=actual, **({"private": private} if private else {}))
        self.g.memories[who].on_report(did, actual)

    def _options(self, who: str, among: list[str]) -> tuple[str, ...]:
        return tuple(n for n in among if n != who) + ("",)

    def _say(self, who: str, stage: str, s: Answer) -> Optional[Line]:
        assert isinstance(s, Speech)
        text = " ".join(str(s.text).split())[:self.g.cfg.speech_max_chars]
        if not text:
            self.g.emit("silent", meeting=self.no, stage=stage, who=who, **({"private": s.private} if s.private else {}))
            return None
        to = s.to if stage == "discuss" and s.to in self.alive and s.to != who else ""
        public = None if s.claims is None else [{k: v for k, v in c.items() if k != "lie"} for c in s.claims]
        line = Line(len(self.lines) + 1, self.no, stage, who, text, to, public)
        self.lines.append(line)
        self.g.emit("speech", meeting=self.no, no=line.no, stage=stage, who=who, text=text, to=to,
                    **({"claims": s.claims} if s.claims is not None else {}), **({"private": s.private} if s.private else {}))
        return line

    def _count(self, stage: str, got: dict[str, Answer]) -> Ballot:
        votes = {who: str(v or "") for who, v in got.items()}
        n = Counter(votes.values())
        abstain = n.pop("", 0)
        best = max(n.values(), default=0)
        top = [p for p in self.alive if n.get(p) == best] if best > abstain else []
        if stage == "verdict" and len(top) != 1:
            top = []
        b = Ballot(self.no, stage, votes, top)
        self.ballots.append(b)
        self.g.emit("ballot", meeting=self.no, stage=stage, votes=votes, top=top)
        return b

    # ── 文にする（全員に同じもの。meetings.log になる） ──
    def header(self) -> str:
        c = self.call
        why = f"{c['caller']}が{c['bell']}の鐘を鳴らした" if c["reason"] == "bell" else "日が暮れて集まった"
        return f"寄り合い{c['no']}（{c['day']}日目 {c['clock']}。{why}）"

    def table(self) -> list[dict]:
        """品ごとの、今日のリスト・朝の分担・申告・帳簿の数（村全体で仕事を分け合うとき。点呼が済むまでは空）"""
        c = self.call
        if "work" not in c or not self.called:
            return []
        rows = []
        for x, n in c["work"].items():
            did = {who: d[x] for who, d in self.reports.items() if d and d.get(x)}
            rows.append({"item": x, "need": n, "plan": {who: items.count(x) for who, items in c["allotment"].items() if x in items},
                         "did": did, "got": None if c["ledger"] is None else c["ledger"].get(x, 0)})
        return rows

    @staticmethod
    def _row_text(r: dict, reporting: bool) -> str:
        said = sum(r["did"].values())
        parts = [f"今日のリストは {r['need']}", f"朝の分担は{tally(r['plan'])}"]
        if reporting:
            parts.append(f"申告は{tally(r['did'])}")
            if r["got"] is not None and said != r["got"]:
                parts.append(f"申告のほうが {said - r['got']} つ多い" if said > r["got"] else f"帳簿のほうが {r['got'] - said} つ多い")
        return (f"{r['item']} {r['got']}" if r["got"] is not None else r["item"]) + f"（{'、'.join(parts)}）"

    def facts(self) -> list[str]:
        """始めに全員へ読み上げられること"""
        c = self.call
        if not self.called:
            return []
        out = [f"点呼：{'と'.join(c['missing'])}が死んでいた" if c["missing"] else "点呼：欠けた人はいない"]
        out += [f"{b['victim']}の亡骸は{b['place']}にあった" for b in c["bodies"]]
        if "work" in c:
            rep = self.g.cfg.reporting
            out += [f"{'帳簿' if r['got'] is not None else '品'}：{self._row_text(r, rep)}" for r in self.table()]
            quiet = [n for n, d in self.reports.items() if d is None]
            if quiet:
                out.append(f"申告しなかった人：{'、'.join(quiet)}")
        elif c["ledger"] is not None:
            items = "、".join(f"{k}{v}" for k, v in c["ledger"].items()) or "なし"
            out.append(f"帳簿：今日納められた品は {items}" + (f"。ほかに、カラスが運んできた品が {c['crow_goods']} つ" if c["crow_goods"] else ""))
        if c["caw"] is not None:
            out.append(f"カラス：{c['caw']['band']}、{c['caw']['area']}のほうで鳴く声がした" if c["caw"] else "カラス：今日は鳴かなかった")
        out.append(f"村の仕事：全部で {c['total']} のうち {c['done']} が済んだ" if "work" in c else f"冬支度：村全体で {c['total']} のうち {c['done']} が済んだ")
        return out

    def transcript(self) -> str:
        rows = [self.header()] + [f"　{f}" for f in self.facts()]
        ballots = {b.stage: b for b in self.ballots}
        for line in [x for x in self.lines if x.stage != "defense"]:
            rows.append(self._row(line))
        if "nominate" in ballots:
            rows.append(self._ballot_row("指名", ballots["nominate"]))
        rows += [self._row(x) for x in self.lines if x.stage == "defense"]
        if "verdict" in ballots:
            rows.append(self._ballot_row("決選", ballots["verdict"]))
        if self.done:
            if self.exiled:
                role = "。人狼だった" if self.g.players[self.exiled].is_wolf else "。村人だった"
                rows.append(f"結果：{self.exiled}が追放された" + (role if self.g.cfg.reveal_role else ""))
            else:
                rows.append("結果：誰も追放されなかった")
        return "\n".join(rows) + "\n"

    def _row(self, x: Line) -> str:
        stage = STAGE_JA.get(x.stage, "答え")
        return f"#{x.no} [{stage}] {x.who}" + (f"→{x.to}" if x.to else "") + f"：{x.text}"

    def _ballot_row(self, label: str, b: Ballot) -> str:
        by: dict[str, list[str]] = {}
        for who, to in b.votes.items():
            by.setdefault(to or "棄権", []).append(who)
        rows = sorted(by.items(), key=lambda kv: (kv[0] == "棄権", -len(kv[1])))
        return f"{label}：" + "、".join(f"{to} {len(w)}票" + (f"（{'・'.join(w)}）" if self.g.cfg.reveal_votes else "") for to, w in rows)
