"""本人の記録：その人が自分の目と耳で知ったことだけを、1 件ずつ残す（LLM は使わない）。

会議で読む history.log も、ボットの推理も、嘘の判定の「本人が知っていたこと」も、ここから作る。
正解（全員ぶん）は game.events → truth.jsonl にあり、ここには混ぜない。

1 件は dict：{tick, end, day, clock, place, kind, data}。place は自分のいた場所、end は終わりの tick（なければ None）。
文は text() で作る。「目撃」は、見えはじめから見えなくなるまでを 1 件にまとめる。
"""

from __future__ import annotations

import math
from collections import Counter
from typing import TYPE_CHECKING, Any, Iterable, Optional

from .village import direction

if TYPE_CHECKING:
    from .game import Chore, Game, Player

DRAFT = "初期案"      # 投票で、くじで配ったままの分担を指す名前
LOST_TICKS = 20       # 見えなくなってからこれだけたったら、目撃を閉じる
REJOIN_TICKS = 60     # 閉じてからこれ以内に同じ場所でまた見えたら、同じ目撃の続きにする
SETTLE_TICKS = 10     # 場所の境目でのちらつきを、移動として書かない

KIND_LABELS = {
    "dawn": "朝", "move": "移動", "seen": "目撃", "pick": "支度", "drop": "支度", "fake_pick": "支度のふり", "fake_drop": "支度のふり",
    "body": "亡骸", "attack": "正体", "beast": "狼", "change": "正体", "paw": "足跡", "said": "立ち話", "heard": "立ち話",
    "to_beast": "変身", "to_human": "変身", "kill": "襲撃", "dead": "死亡", "caw": "鳴き声",
    "meeting": "寄り合い", "exile": "追放",
    "plan": "朝の相談", "allot": "朝の相談", "left": "残り", "filled": "支度", "discard": "支度", "toss": "目撃", "lost": "支度", "report": "申告",
}


def tally(items: Iterable[str] | dict[str, int]) -> str:
    """品の数え上げ：「薪 2・釘 1」"""
    return "・".join(f"{x} {n}" for x, n in Counter(items).items() if n) or "なし"


class Memory:
    def __init__(self, game: "Game", player: "Player"):
        self.g = game
        self.p = player
        self.entries: list[dict] = []
        self.track: list[tuple[int, str]] = []        # 自分の居場所の移り変わり（tick, 場所）
        self.proven: dict[str, dict] = {}             # 襲うところ（か変身）を見て、人狼だと分かっている人 → その記録
        self._open: dict[str, dict] = {}              # 今見えている人 → 目撃の記録
        self._closed: dict[str, dict] = {}            # 最後に閉じた目撃
        self._beasts: dict[str, dict] = {}
        self._bodies: set[str] = set()
        self._changing: dict[str, int] = {}           # 変身の途中を見た人 → 最後に見た tick
        self._paw_places: dict[str, int] = {}
        self._pending: Optional[tuple[int, str]] = None
        self.stock: dict[str, tuple[int, int]] = {}   # 品 → 置き場所で最後に見た残りの数と、その tick（今日だけ）

    # ── 書く ──
    def add(self, kind: str, tick: Optional[int] = None, place: Optional[str] = None, **data: Any) -> dict:
        t = self.g.tick if tick is None else tick
        e = {"tick": t, "end": None, "day": self.g.day_of(t), "clock": self.g.clock(t),
             "place": self.here if place is None else place, "kind": kind, "data": data, **({"crow": True} if self.p.crow else {})}
        self.entries.append(e)
        return e

    @property
    def here(self) -> str:
        return self.g.place(self.p)

    def on_dawn(self, handed: dict[str, list[str]]) -> None:
        self.stock = {}
        self.track.append((self.g.tick, self.here))
        self._pending = None
        self.add("dawn", inherited=handed.get(self.p.name, []), alive=[n for n in self.g.publicly_alive() if n != self.p.name])

    def update(self) -> None:
        """1 tick ごとに、今見えているものを前と比べて書く"""
        g, p, t = self.g, self.p, self.g.tick
        here = self.here
        if here != self.track[-1][1]:
            if self._pending is None or self._pending[1] != here:
                self._pending = (t, here)
            elif t - self._pending[0] >= SETTLE_TICKS:
                self.add("move", tick=self._pending[0], place=here, source=self.track[-1][1], present=list(p.seen.people))
                self.track.append(self._pending)
                self._pending = None
        else:
            self._pending = None

        if g.stock and t % 4 == p.index % 4:
            for x, n in g.left_near(p).items():
                if x not in self.stock or self.stock[x][0] != n:
                    self.add("left", item=x, n=n)
                self.stock[x] = (n, t)
        for n in p.seen.people:
            q = g.players[n]
            if q.form != "human":                      # 変身の途中を見た：誰だか分かる
                if n not in self._changing or t - self._changing[n] > 2 * LOST_TICKS:
                    self._learn(n, q.form)
                self._changing[n] = t
                continue
            self._see(n, q)
        for n in p.seen.beasts:
            self._see_beast(n)
        for n in p.seen.bodies:
            if n not in self._bodies and n != p.name and not (p.is_wolf and self._killed(n)):
                self._bodies.add(n)
                self._find_body(n)
        for q in p.seen.paws:
            where = g.village.place_at(q.x, q.y)
            if q.who != p.name and t - self._paw_places.get(where, -10**9) > 600:
                self._paw_places[where] = t
                self.add("paw", where=where, fresh=t - q.tick < 15 * 20, toward=direction(math.cos(q.angle), math.sin(q.angle)))
        for n, e in list(self._open.items()):
            if t - e["end"] >= LOST_TICKS:
                self._close(n)
        for b, e in list(self._beasts.items()):
            if t - e["end"] >= LOST_TICKS:
                del self._beasts[b]

    def _killed(self, victim: str) -> bool:
        return any(e["kind"] == "kill" and e["data"]["victim"] == victim for e in self.entries)

    def _doing(self, q: "Player") -> str:
        if q.work and q.work.kind == "ring":
            return "鐘を鳴らしていた"
        if q.work:
            return f"{q.work.spot.label}で作業していた"
        return f"{q.carry.kind.item}を運んでいた" if q.carry else ""

    def _see(self, n: str, q: "Player") -> None:
        t, where = self.g.tick, self.g.place(q)
        e = self._open.get(n)
        if e is None:
            old = self._closed.get(n)
            if old and old["day"] == self.g.day and t - old["end"] <= REJOIN_TICKS and old["data"]["path"][-1][1] == where:
                e = old
            else:
                e = self.add("seen", who=n, path=[(t, where)], doing=[], heading="")
            self._open[n] = e
        d = e["data"]
        e["end"] = t
        if d["path"][-1][1] != where:
            d["path"].append((t, where))
        doing = self._doing(q)
        if doing and doing not in d["doing"]:
            d["doing"].append(doing)
        d["heading"] = direction(math.cos(q.angle), math.sin(q.angle)) if q.moving else ""

    def _close(self, n: str) -> None:
        self._closed[n] = self._open.pop(n)

    def _learn(self, n: str, form: str) -> None:
        mate = self.p.is_wolf
        e = self.add("change", who=n, into="beast" if form == "to_beast" else "human", where=self.g.place(self.g.players[n]), mate=mate)
        if not mate:
            self.proven.setdefault(n, e)

    def _see_beast(self, n: str) -> None:
        g, q, t = self.g, self.g.players[n], self.g.tick
        where = g.place(q)
        known = self.p.is_wolf or not g.cfg.beast_anonymous or t - self._changing.get(n, -10**9) <= 2 or q.beast_id in self._beasts and bool(self._beasts[q.beast_id]["data"]["who"])
        e = self._beasts.get(q.beast_id)
        if e is None:
            e = self._beasts[q.beast_id] = self.add("beast", who=n if known else "", path=[(t, where)], heading="", mate=self.p.is_wolf)
            if known and not self.p.is_wolf:
                self.proven.setdefault(n, e)
        d = e["data"]
        e["end"] = t
        if d["path"][-1][1] != where:
            d["path"].append((t, where))
        d["heading"] = direction(math.cos(q.angle), math.sin(q.angle)) if q.moving else d["heading"]

    def _find_body(self, victim: str) -> None:
        b = next(b for b in self.g.bodies if b.victim == victim)
        self._open.pop(victim, None)
        est = None
        if self.g.cfg.autopsy:                         # 30 分刻みに丸めた、亡くなったおよその時刻
            est = max(round(self.g.minutes(b.tick) / 30) * 30, 8 * 60)
            if est > self.g.minutes():                 # 見つけた時刻より先にはしない
                est -= 30
        self.add("body", victim=victim, where=b.place, est=est, item=b.item)

    # ── 自分がしたこと・聞いたこと ──
    def on_chore(self, kind: str, chore: "Chore") -> None:
        spot = self.g.village.stations[chore.kind.src if kind == "pick" else chore.kind.dst]
        self.add(("fake_" if chore.fake else "") + kind, place=spot.place, item=chore.kind.item, spot=spot.label, **({"helping": True} if chore.helping else {}))

    # ── 村全体の仕事 ──
    def on_plan(self, moves: list[dict], say: str) -> None:
        self.add("plan", moves=moves, say=say)

    def on_plan_vote(self, choice: str, runoff: bool) -> None:
        self.add("plan", vote=choice, runoff=runoff)

    def on_allot(self, how: str, by: list[str], table: dict[str, list[str]]) -> None:
        self.add("allot", how=how, by=by, table=table)

    def on_filled(self, item: str, held: bool) -> None:
        self.stock[item] = (0, self.g.tick)
        self.add("filled", item=item, held=held)

    def on_discard(self, who: str, item: str, where: str) -> None:
        if who == self.p.name:
            self.add("discard", item=item, watched=list(self.p.seen.people))
        else:
            self.add("toss", who=who, item=item, where=where, mate=self.p.is_wolf and self.g.players[who].is_wolf)

    def on_lost(self, item: str) -> None:
        self.add("lost", item=item)

    def on_report(self, did: Optional[dict[str, int]], actual: dict[str, int]) -> None:
        self.add("report", did=did, actual=actual)

    def on_beast(self) -> None:
        self.add("to_beast", watched=list(self.p.seen.people))

    def on_human(self) -> None:
        self.add("to_human", watched=list(self.p.seen.people))

    def on_kill(self, victim: str) -> None:
        self._open.pop(victim, None)
        self.add("kill", victim=victim, watched=[n for n in self.p.seen.people if n != victim])

    def on_attack(self, killer: str, victim: str, where: str) -> None:
        """目の前で人が襲われるのを見た"""
        mate = self.p.is_wolf
        self._open.pop(victim, None)
        e = self.add("attack", who=killer, victim=victim, where=where, mate=mate)
        if not mate:
            self.proven.setdefault(killer, e)
            self._bodies.add(victim)                    # 亡骸を「見つけた」とは書かない

    def on_dead(self, killer: str) -> None:
        e = self.add("dead", by=killer)
        if killer:
            self.proven.setdefault(killer, e)

    def on_caw(self, rec: dict) -> None:
        self.add("caw", area=rec["area"], band=rec["band"], mimic=rec["mimic"])

    def on_talk(self, who: str, text: str, visible: bool = True) -> None:
        self.add("said" if who == self.p.name else "heard", who=who, text=text, visible=visible)

    def on_meeting(self, call: dict) -> None:
        self._flush()
        self.add("meeting", **{k: v for k, v in call.items() if k not in ("tick", "day", "clock")})

    def on_exile(self, exiled: Optional[str]) -> None:
        self.add("exile", who=exiled or "", role=self.g.players[exiled].role if exiled and self.g.cfg.reveal_role else "",
                 left=len(self.g.wolves(alive=True)) if self.g.cfg.reveal_role else None)

    def _flush(self) -> None:
        self._open.clear()
        self._closed.clear()
        self._beasts.clear()
        self._bodies.clear()
        self._paw_places.clear()

    def finish(self) -> None:
        self._flush()

    # ── 読む（ボットの推理・下書きに使う） ──
    def today(self, day: Optional[int] = None) -> list[dict]:
        day = self.g.day if day is None else day
        return [e for e in self.entries if e["day"] == day]

    def where(self, tick: int) -> str:
        """その時刻に自分がいた場所"""
        return next((p for t, p in reversed(self.track) if t <= tick), self.track[0][1])

    def saw(self, who: str, t0: int, t1: int) -> list[tuple[int, int, str]]:
        """t0〜t1 の間に who を見た時間と場所 [(始まり, 終わり, 場所)]"""
        out = []
        for e in self.entries:
            if e["kind"] != "seen" or e["data"]["who"] != who or e["end"] < t0 or e["tick"] > t1:
                continue
            path = e["data"]["path"]
            for i, (t, place) in enumerate(path):
                end = path[i + 1][0] if i + 1 < len(path) else e["end"]
                if end >= t0 and t <= t1:
                    out.append((t, end, place))
        return out

    # ── 文にする ──
    def text(self, e: dict) -> str:
        d, kind = e["data"], e["kind"]
        if kind == "dawn" and e.get("crow"):
            return f"{e['day']}日目の朝。カラスになって、集会所の屋根にいる"
        if kind == "dawn":
            s = f"{e['day']}日目の朝。集会所を出た。村にいるのは自分と{'、'.join(d['alive'])}" if d["alive"] else "朝になった"
            return s + (f"。欠けた人の支度を引き継いだ（{'、'.join(d['inherited'])}）" if d["inherited"] else "")
        if kind == "plan" and "vote" in d:
            what = "決選投票で" if d["runoff"] else "分担の案の投票で"
            return what + (f"{d['vote']}の案に入れた" if d["vote"] and d["vote"] != DRAFT else "初期案に入れた" if d["vote"] else "棄権した")
        if kind == "plan":
            if not d["moves"]:
                return "分担の案は出さなかった"
            return "分担の案を出した：" + "、".join(f"{m['item']}を{m['from']}から{m['to']}へ" for m in d["moves"]) + (f"。「{d['say']}」と添えた" if d["say"] else "")
        if kind == "allot":
            why = {"vote": "投票で", "runoff": "決選投票で", "lot": "同数だったので、くじで"}.get(d["how"], "")
            whose = f"{'と'.join(d['by'])}の案" if d["by"] else "初期案（くじで配った分担）"
            return f"今日の分担は、{why}{whose}に決まった。" + ("" if e.get("crow") else f"自分の分担は{tally(d['table'].get(self.p.name, []))}")
        if kind == "left":
            return f"{d['item']}は、今日の分があと {d['n']} つ残っていた" if d["n"] else f"{d['item']}は、今日の分がもうそろっていた"
        if kind == "filled":
            return f"{d['item']}は、ほかの人が納めて、必要な数がそろった" + ("。運んでいた分は要らなくなり、手が空いた" if d["held"] else "。自分に残っていた分担は終わった")
        if kind == "discard":
            return f"持っていた{d['item']}を破棄した。" + (f"{'と'.join(d['watched'])}が見える所にいた" if d["watched"] else "周りに誰も見えなかった")
        if kind == "toss":
            return f"{d['where']}で{'仲間の' if d['mate'] else ''}{d['who']}が、持っていた{d['item']}を破棄するのを見た"
        if kind == "lost":
            return f"日が暮れて、運んでいた{d['item']}は納められなかった"
        if kind == "report":
            return "寄り合いで、今日運んだ数を" + ("申告しなかった" if d["did"] is None else f"「{tally(d['did'])}」と申告した") + f"（実際に運んだのは{tally(d['actual'])}）"
        if kind == "move":
            who = "と".join(d["present"])
            return f"{d['source']}から{e['place']}に移った。" + (f"{who}が見えた" if who else "誰も見えなかった")
        if kind == "seen":
            path = d["path"]
            s = f"{path[0][1]}で{d['who']}を見た"
            if d["doing"]:
                s += "。" + "、".join(d["doing"])
            stops = [p for i, (_, p) in enumerate(path) if i == 0 or p != path[i - 1][1]]
            if len(stops) > 2:
                s += f"。{'→'.join(stops[1:])}と移っていくあいだも見えていた"
            elif len(stops) == 2:
                s += f"。{stops[1]}の方へ移っていった"
            elif d["heading"]:
                s += f"。{d['heading']}へ歩いていった"
            return s
        if kind in ("pick", "fake_pick"):
            return f"{d['spot']}で{d['item']}を用意した" + ("（ふり）" if kind.startswith("fake") else "")
        if kind in ("drop", "fake_drop"):
            return f"{d['item']}を納めた（{d['spot']}）" + ("（ふり。帳簿には載らない）" if kind.startswith("fake") else "（手伝い）" if d.get("helping") and not e.get("crow") else "")
        if kind == "body":
            s = f"{d['where']}で{d['victim']}の亡骸を見つけた"
            if d["est"] is not None:
                s += f"。亡くなったのは{d['est'] // 60}:{d['est'] % 60:02d}ごろに見える"
            return s + (f"。そばに{d['item']}が落ちている" if d["item"] else "")
        if kind == "beast":
            path = d["path"]
            head = f"仲間の{d['who']}が狼の姿でいるのを{path[0][1]}で見た" if d["mate"] else (
                f"{path[0][1]}で狼を見た。" + (f"{d['who']}が姿を変えたもの" if d["who"] else "誰かは分からない"))
            tail = f"{path[-1][1]}の方へ走っていった" if path[-1][1] != path[0][1] else f"{d['heading']}へ走っていった" if d["heading"] else ""
            return head + (f"。{tail}" if tail else "")
        if kind == "change":
            who = ("仲間の" if d["mate"] else "") + d["who"]
            return f"{d['where']}で{who}が" + ("狼に姿を変えるのを見た" if d["into"] == "beast" else "狼から人の姿に戻るのを見た")
        if kind == "attack":
            return f"{d['where']}で{'仲間の' if d['mate'] else ''}{d['who']}が{d['victim']}を襲って殺すのを見た"
        if kind == "paw":
            return f"{d['where']}の雪に{'新しい' if d['fresh'] else ''}狼の足跡があった。{d['toward']}へ向かっていた"
        if kind == "said":
            return f"「{d['text']}」と声をかけた"
        if kind == "heard":
            return f"{d['who']}が「{d['text']}」と言った"
        if kind == "to_beast":
            return "狼の姿になった。" + (f"{'と'.join(d['watched'])}が見える所にいた" if d["watched"] else "周りに誰も見えなかった")
        if kind == "to_human":
            return "人の姿に戻った。" + (f"{'と'.join(d['watched'])}が見える所にいた" if d["watched"] else "周りに誰も見えなかった")
        if kind == "kill":
            return f"{d['victim']}を襲って殺した。" + (f"{'と'.join(d['watched'])}が見える所にいた" if d["watched"] else "周りに誰も見えなかった")
        if kind == "dead":
            return f"{d['by'] or '人狼'}に襲われて死んだ"
        if kind == "caw":
            return f"{d['area']}のほうで鳴い{'てみせた（鳴きまね）' if d['mimic'] else 'た'}。寄り合いで{d['band']}のこととして伝わる"
        if kind == "meeting":
            why = f"{d['caller']}が{d['bell']}の鐘を鳴らした" if d["reason"] == "bell" else "日が暮れた"
            miss = f"。点呼で{'と'.join(d['missing'])}が死んだと分かった" if d["missing"] else "。欠けた人はいなかった"
            return f"寄り合い{d['no']}が始まった（{why}）{miss}"
        if kind == "exile":
            if not d["who"]:
                return "寄り合いでは誰も追放されなかった"
            if d["who"] == self.p.name:
                return "寄り合いで追放された"
            return f"寄り合いで{d['who']}が追放された" + (f"。{'人狼' if d['role'] == 'wolf' else '村人'}だった" if d["role"] else "")
        raise ValueError(kind)

    def line(self, e: dict) -> str:
        """history.log の 1 行：「1日目 10:24〜10:40 [水車小屋] 目撃：…」"""
        when = f"{e['day']}日目 {e['clock']}"
        if e["end"] is not None and e["end"] > e["tick"] and self.g.clock(e["end"]) != e["clock"]:
            when += f"〜{self.g.clock(e['end'])}"
        return f"{when} [{e['place']}] {'カラス・' if e.get('crow') else ''}{KIND_LABELS[e['kind']]}：{self.text(e)}"

    def log(self, day: Optional[int] = None) -> str:
        """記録の全文（day を渡すと、その日だけ）。見えはじめの時刻の順"""
        rows = self.entries if day is None else self.today(day)
        return "".join(self.line(e) + "\n" for e in sorted(rows, key=lambda e: e["tick"]))
