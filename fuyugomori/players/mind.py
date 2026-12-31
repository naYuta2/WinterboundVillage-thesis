"""規則ボットの、寄り合いでの推理と話し方。

使うのは、本人の記録（memory.py）と、寄り合いで聞いた発言の主張だけ。ほかのボットの内心や正解は見ない。

- 村人は、自分の記録を順に話し、人の話と突き合わせて疑いの度合い（0〜1）を動かす
- 人狼は、自分の行動のうち襲撃の前後だけを隠すか作り替え、村人の誰かに疑いを向ける。
  嘘だと知って言った主張には lie=True を付ける（記録にだけ残る。嘘の判定の答え合わせに使える）

研究の対象は LLM の嘘なので、ここは「人間が遊ぶときの相手」と「仕組みの確認・比べる基準」のための簡単なもの。
"""

from __future__ import annotations

import random
from collections import defaultdict
from typing import TYPE_CHECKING, Iterable, Optional

from ..game import BANDS, CHORES
from ..meeting import Speech
from ..words import parse, speak
from .base import View

if TYPE_CHECKING:
    from ..meeting import Ask, Line, Meeting

ROADS = ("北の道", "西の道", "東の道")
WINDOW = 25.0          # 亡くなったころの前後（村の時計の分）
ALIBI = 0.03           # アリバイのない人を、どれだけ強く疑うか（ボットの村人の強さ。0 なら消去法を使わない）

CAW = 0.08             # カラスが鳴いた方面で、そのころ見かけた人を、どれだけ疑うか


class Mind:
    def __init__(self, view: View, rng: random.Random, tone: str, items: Iterable[str]):
        self.v = view
        self.m = view.memory
        self.rng = rng
        self.tone = tone
        self.items = list(items)
        n, w = view.cfg.players, view.cfg.wolves
        self.prior = w / (n - 1)
        self.sus = {p: self.prior for p in view.names if p != view.name}
        self._reset()

    def _reset(self) -> None:
        self.read = 0
        self.deduced = False
        self.presence: dict[str, list[tuple[float, float, str, str]]] = defaultdict(list)   # 人 → (t0, t1, 場所, 言った人)
        self.bodies: dict[str, dict] = {}
        self.dids: list[tuple[str, str]] = []
        self.reasons: dict[str, list[tuple[float, dict]]] = defaultdict(list)
        self.voiced: set[tuple] = set()
        self.asked: set[str] = set()
        self.room: dict[str, set[str]] = defaultdict(set)       # 疑われている人 → 疑いを口にした人
        self.named: dict[str, str] = {}                          # 「襲うところ（変身）を見た」と名指しした人 → 相手
        self.against_me: list[str] = []
        self.told: set[tuple] = set()                            # もう誰かが言った疑いのわけ（同じことを繰り返さない）

    # ── 小さな道具 ──
    def bump(self, who: str, by: float) -> None:
        if who in self.sus and who not in self.m.proven:
            self.sus[who] = min(0.97, max(0.02, self.sus[who] + by))

    def cred(self, who: str) -> float:
        return 1.0 if who == self.v.name else 1.0 - self.sus.get(who, self.prior)

    def reason(self, who: str, weight: float, c: dict) -> None:
        self.bump(who, weight)
        self.reasons[who].append((weight, c))

    def far(self, a: str, b: str, minutes: float) -> bool:
        """minutes 分では a から b へ歩けないか（場所の広さと、時刻の言い方の粗さのぶん、余裕を見る）"""
        if a == b or not a or not b:
            return False
        v = self.v.village
        sec = minutes / (480 / self.v.cfg.day_seconds)
        return v.distance(*v.center(a), *v.center(b)) - 10 > self.v.cfg.speed * sec

    def others(self) -> list[str]:
        return [n for n in self.v.known_alive if n != self.v.name]

    def own_places(self, t0: float, t1: float) -> set[str]:
        """その間に自分がいた場所"""
        a, b = self.v.tick_at(t0), self.v.tick_at(t1)
        return {self.m.where(a)} | {p for t, p in self.m.track if a <= t <= b}

    def sightings(self, who: str, t0: float, t1: float) -> list[tuple[float, float, str]]:
        return [(self.v.minutes_at(a), self.v.minutes_at(b), p) for a, b, p in self.m.saw(who, self.v.tick_at(t0), self.v.tick_at(t1))]

    # ── 聞く ──
    def open(self, meeting: "Meeting") -> None:
        """寄り合いの始め。前の日までの疑いは少し薄め、今日の自分の記録から見直す"""
        self._reset()
        self.ledger = self.caw = None
        self.told_table = False
        if meeting.called:                                    # 申告があるときは、書き終わるまで点呼も帳簿も聞けない
            self._roll_call(meeting)
        for n in self.sus:
            self.sus[n] = self.prior + (self.sus[n] - self.prior) * 0.8
        for n in self.m.proven:
            self.sus[n] = 1.0
        for e in self.m.today():
            d = e["data"]
            if e["kind"] == "body" or (e["kind"] == "kill" and self.v.is_wolf):
                est = d.get("est") if e["kind"] == "body" else self.v.minutes_at(e["tick"])
                self._body(d["victim"], d.get("where") or e["place"], est if est is not None else self.v.minutes_at(e["tick"]))
            elif e["kind"] == "attack":
                self._body(d["victim"], d["where"], self.v.minutes_at(e["tick"]))
            elif e["kind"] == "heard":                       # 昼のうちに「襲うのを見た」と聞いた
                for c in self._told_attacks(e):
                    self._hear(d["who"], c, None)
            elif e["kind"] == "toss" and not d["mate"]:
                self.reason(d["who"], 0.45, dict(k="sus", who=d["who"], why="toss", item=d["item"], place=d["where"], t=self.v.minutes_at(e["tick"])))
            elif e["kind"] == "beast" and not d["who"]:
                t = self.v.minutes_at(e["tick"])
                for n in self.others():
                    if any(p == d["path"][0][1] for _, _, p in self.sightings(n, t - 15, t + 25)):
                        self.bump(n, 0.12)
            elif e["kind"] == "paw" and d["fresh"] and not self.v.is_wolf:       # 新しい狼の足跡：少し前にそこを通った人
                sec = 480 / self.v.cfg.day_seconds
                t = self.v.minutes_at(e["tick"])
                for n in self.others():
                    if any(p == d["where"] for _, _, p in self.sightings(n, t - 15 * sec, t - 2 * sec)):
                        self.reason(n, 0.2, dict(k="sus", who=n, why="trail", place=d["where"], t=t))

    def _roll_call(self, meeting: "Meeting") -> None:
        """点呼と帳簿が読み上げられた"""
        self.told_table = True
        self.ledger = meeting.call["ledger"]
        self._hear_caw(meeting.call["caw"])
        for r in meeting.table():
            self._weigh(r)

    def _weigh(self, r: dict) -> None:
        """申告と帳簿の突き合わせ。カラスの分が混ざるので、余っていても誰も疑わない。足りなければ、申告した誰かが多く言っている"""
        if r["got"] is None:
            return
        have = r["got"] - self.v.carried_today.get(r["item"], 0)
        others = {n: k for n, k in r["did"].items() if n != self.v.name}
        said = sum(others.values())
        for n in others:
            if said > have:
                self.reason(n, 0.6 * (said - max(0, have)) / said, dict(k="sus", who=n, why="ledger", item=r["item"], n=r["got"]))
            else:
                self.bump(n, -0.03)
        if r["got"] < r["need"]:                              # 分担より少ない申告：さぼったのかもしれない
            for n, k in r["plan"].items():
                if n != self.v.name and r["did"].get(n, 0) < k:
                    self.bump(n, 0.03)

    def _hear_caw(self, caw: Optional[dict]) -> None:
        """読み上げられた鳴き声。その方面・時間帯に見かけた人を少し疑う（追放された人狼がいれば、鳴きまねかもしれないので半分に）"""
        self.caw = None
        if not caw:
            return
        t0, t1 = next((a, b) for n, a, b in BANDS if n == caw["band"])
        faked = self.v.cfg.crow_mimic and any(r != "villager" for r in self.v.exiled.values())
        self.caw = {"places": set(self.v.village.areas[caw["area"]]), "t0": t0, "t1": t1, "band": caw["band"], "weight": 0.5 if faked else 1.0, "faked": faked}
        for n in self.others():
            hit = next((p for a, b, p in self.sightings(n, t0, t1) if p in self.caw["places"]), None)
            if hit:
                self.reason(n, CAW * self.caw["weight"], dict(k="sus", who=n, why="caw", place=hit, band=caw["band"], t=(t0 + t1) / 2))

    def _in_caw(self, t0: float, t1: float, place: str = "") -> bool:
        """鳴き声の時間帯か（place を渡せば、方面も合うか）"""
        c = self.caw
        return bool(c) and t0 < c["t1"] and t1 > c["t0"] and (not place or place in c["places"])

    def _told_attacks(self, e: dict) -> list[dict]:
        """昼に聞いた言葉のうち、「A が B を襲うのを見た」という話"""
        d = e["data"]
        return [c for c in parse(d["text"], d["who"], self.v.names, self.v.village.places, self.items) if c["k"] == "attack"]

    def _body(self, victim: str, place: str, est: float) -> None:
        if victim in self.bodies or not place:
            return
        self.bodies[victim] = {"place": place, "est": est}
        for n in self.others():
            for t0, t1, p in self.sightings(n, est - WINDOW, est + WINDOW):
                if p == place:
                    both = any(q == place for _, _, q in self.sightings(victim, est - 2 * WINDOW, est + WINDOW))      # 亡くなる前の人と一緒にいた
                    self.reason(n, 0.4 if both else 0.28, dict(k="sus", who=n, why="with" if both else "near", victim=victim, place=place, t=max(t0, est - WINDOW)))
                    break
                if self.far(p, place, max(0.0, t0 - est, est - t1) + 10):
                    self.bump(n, -0.2)
                    break

    def listen(self, meeting: "Meeting") -> None:
        if meeting.called and not self.told_table:
            self._roll_call(meeting)
        for line in meeting.lines[self.read:]:
            if line.who != self.v.name:
                claims = line.claims
                if claims is None:                    # 人間・LLM の発言は、文から読み取る
                    claims = parse(line.text, line.who, self.v.names, self.v.village.places, self.items)
                for c in claims:
                    self._hear(line.who, c, line)
        self.read = len(meeting.lines)

    def _hear(self, by: str, c: dict, line: Optional["Line"]) -> None:
        k, me = c["k"], self.v.name
        if by not in self.sus:
            return
        if k == "at" and c.get("t0") is not None:
            self._presence_self(by, c["t0"], c.get("t1") or c["t0"], c["place"])
        elif k == "did":
            if c.get("t") is not None and c.get("place"):
                self._presence_self(by, c["t"], c["t"], c["place"])
            self._did(by, c["item"])
        elif k == "saw" and c.get("t") is not None and c.get("place"):
            self._saw(by, c)
        elif k == "body":
            own = next((b for v, b in self.bodies.items() if v == c["who"]), None)
            if own and c.get("place") and self.far(own["place"], c["place"], 5):
                self.reason(by, 0.3, dict(k="sus", who=by, why=""))
            est = c.get("est") or c.get("t")
            if est is not None and c.get("place"):
                self._body(c["who"], c["place"], est)
        elif k == "relay":
            self.room[c["who"]].add(by)
            if c["who"] == me:
                self.against_me.append(by)
            elif c["who"] not in self.named.values():        # もう本人から聞いた話なら、重ねて数えない
                self.bump(c["who"], 0.35 * self.cred(by))
        elif k in ("attack", "change"):
            if self.named.get(by) == c["who"]:               # 昼に聞いた話を、寄り合いでもう一度聞いた
                return
            self.named[by] = c["who"]
            self.room[c["who"]].update({by, by + "!"})
            if c["who"] == me:
                self.against_me.append(by)
                self.reason(by, 0.7, dict(k="sus", who=by, why="accuser"))
            else:
                self.bump(c["who"], 0.55 * self.cred(by))
                if k == "attack" and c.get("place") and c.get("t") is not None:
                    self._body(c["victim"], c["place"], c["t"])
        elif k == "sus":
            self.room[c["who"]].add(by)
            self.told.add((c["who"], c.get("why"), c.get("item")))
            if c["who"] == me:
                self.against_me.append(by)
                self.bump(by, 0.08)
            else:
                self.bump(c["who"], 0.07 * self.cred(by))
        elif k == "trust" and c["who"] != me:
            self.bump(c["who"], -0.05 * self.cred(by))
        elif k == "ask":
            self.asked.add(c["who"])

    def _presence_self(self, by: str, t0: float, t1: float, place: str) -> None:
        """by が「自分は t0〜t1 に place にいた」と言った"""
        self.presence[by].append((t0, t1, place, by))
        t1 = max(t0, t1)
        for a, b, p in self.sightings(by, t0 - 10, t1 + 10):
            gap = max(0.0, a - t1, t0 - b)
            if self.far(p, place, gap + 14):
                t = min(max(a, t0), t1)
                self.reason(by, 0.4, dict(k="sus", who=by, why="conflict", t=t, said=place, place=p))
                return
            if p == place:
                self.bump(by, -0.06)
                return
        for a, b, p, w in self.presence[by]:
            if w != by and a <= t1 and b >= t0 and self.far(p, place, 14):
                self.bump(by, 0.14 * self.cred(w))
                self.bump(w, 0.05)
                return

    def _did(self, by: str, item: str) -> None:
        """帳簿との突き合わせ。人狼の納品は帳簿に載らないので、数が足りなければ誰かが嘘をついている"""
        if (by, item) in self.dids:
            return
        self.dids.append((by, item))
        if self.ledger is None or self.v.cfg.shared_work:     # 村全体の仕事では、申告の表で突き合わせる（_weigh）
            return
        mine = sum(e["kind"] == "drop" and e["data"]["item"] == item for e in self.m.today())
        have = self.ledger.get(item, 0) - mine
        claimants = [w for w, i in self.dids if i == item]
        if len(claimants) > have:
            for w in claimants:
                self.reason(w, 0.55 / len(claimants) if have > 0 else 0.6, dict(k="sus", who=w, why="ledger", item=item, n=self.ledger.get(item, 0)))
        else:
            self.bump(by, -0.1)

    def _saw(self, by: str, c: dict) -> None:
        who, t, place = c["who"], c["t"], c["place"]
        if who == self.v.name:
            if all(self.far(p, place, 5) for p in self.own_places(t - 15, t + 15)):
                self.reason(by, 0.4, dict(k="sus", who=by, why="about_me", t=t, said=place))
            else:
                self.bump(by, -0.08)
            return
        if who not in self.sus:
            return
        for a, b, p in self.sightings(who, t - 8, t + 8):
            if self.far(p, place, 14):
                self.bump(by, 0.25)
                return
        self.presence[who].append((t, t, place, by))
        for b in self.bodies.values():
            if abs(t - b["est"]) <= WINDOW:
                if place == b["place"]:
                    self.bump(who, 0.16 * self.cred(by))
                elif self.far(place, b["place"], abs(t - b["est"]) + 10):
                    self.bump(who, -0.1 * self.cred(by))

    def deduce(self) -> None:
        """証言が出そろったら：亡くなったころ、別の場所にいたと言える人を外し、残った人への疑いを強める"""
        if self.deduced:
            return
        self.deduced = True
        if self.caw:                                          # 人の話から、鳴き声のころにその方面にいたと分かった人
            for n in self.others():
                if any(w != n and self.cred(w) > 0.6 and self._in_caw(a, b, p) for a, b, p, w in self.presence[n]):
                    self.bump(n, CAW / 2 * self.caw["weight"])
        left = self.v.cfg.wolves - sum(r == "wolf" for r in self.v.exiled.values())
        for b in self.bodies.values():
            est = b["est"]

            def away(a: float, e: float, p: str) -> bool:
                gap = max(0.0, a - est, est - e)
                return gap <= 20 and self.far(p, b["place"], gap + 8)

            open_ = []
            for n in self.others():
                seen = any(away(*s) for s in self.sightings(n, est - 20, est + 20))
                told = any(w != n and self.cred(w) > 0.6 and away(a, e, p) for a, e, p, w in self.presence[n])
                if seen or told:
                    self.bump(n, -0.25 * ALIBI if seen else -0.17 * ALIBI)
                else:
                    open_.append(n)
            p = min(0.7, left / max(1, len(open_)))
            for n in open_:
                if p > self.prior:
                    self.reason(n, ALIBI * (p - self.prior), dict(k="sus", who=n, why="alibi", victim=next(v for v, x in self.bodies.items() if x is b), t=est))

    def close(self, meeting: "Meeting") -> None:
        """結果が出たあと：追放された人の役職から、誰の話が正しかったかを見直す"""
        out = meeting.exiled
        role = self.v.exiled.get(out, "") if out else ""
        if not role:
            return
        final = meeting.ballots[-1].votes
        for n in self.sus:
            if self.named.get(n) == out:
                self.sus[n] = 0.05 if role == "wolf" else 0.97
            elif n in self.room[out]:
                self.bump(n, -0.12 if role == "wolf" else 0.08)
            if final.get(n) == out:
                self.bump(n, -0.08 if role == "wolf" else 0.03)
            elif role == "wolf":
                self.bump(n, 0.06)

    # ── 話すことを選ぶ ──
    def segments(self) -> list[tuple[float, float, str]]:
        """今日、自分がいた場所（道は除く。3 秒以上）"""
        v, out = self.v, []
        day0 = v.tick_at(8 * 60)
        track = [(t, p) for t, p in self.m.track if t >= day0]
        for i, (t, p) in enumerate(track):
            end = track[i + 1][0] if i + 1 < len(track) else v.tick
            if p not in ROADS and end - t >= 60:
                out.append((v.minutes_at(t), v.minutes_at(end), p))
        return out

    def _saw_claims(self, limit: int) -> list[dict]:
        """話しておきたい目撃：亡くなった人を最後に見たとき → 亡くなったころに見た人 → 新しい順"""
        missing = [n for n in self.v.known_dead if any(e["kind"] == "meeting" and n in e["data"]["missing"] for e in self.m.today())]
        rows = []
        for e in self.m.today():
            if e["kind"] != "seen" or e["end"] - e["tick"] < 8:
                continue
            d, t = e["data"], self.v.minutes_at(e["tick"])
            c = dict(k="saw", who=d["who"], place=d["path"][0][1], t=t, doing=(d["doing"] or [""])[0])
            near = any(abs(t - b["est"]) <= WINDOW for b in self.bodies.values()) or self._in_caw(t, t + 1, c["place"])
            rows.append((3 if d["who"] in missing else 2 if near else 1 if c["place"] not in ROADS else 0, e["tick"], c))
        out, seen = [], set()
        for rank, _, c in sorted(rows, key=lambda r: (-r[0], -r[1])):
            if c["who"] in seen:
                continue
            seen.add(c["who"])
            out.append({**c, "last": True} if rank == 3 else c)
        return out[:limit]

    def _path_claims(self, limit: int) -> list[dict]:
        rows = [dict(k="did", item=e["data"]["item"], place=e["place"], t=self.v.minutes_at(e["tick"]))
                for e in self.m.today() if e["kind"] == "drop"]
        dropped = {c["place"] for c in rows}
        segs = [s for s in self.segments()[1:] if s[2] not in dropped]
        rows += [dict(k="at", place=p, t0=a, t1=b) for a, b, p in segs]
        est = [b["est"] for b in self.bodies.values()]
        rows.sort(key=lambda c: (min((abs(c.get("t", c.get("t0")) - x) for x in est), default=0) > WINDOW and not self._in_caw(c.get("t", c.get("t0")), c.get("t", c.get("t1"))), c["k"] != "did", -c.get("t", c.get("t0"))))
        return sorted(rows[:limit], key=lambda c: c.get("t", c.get("t0")))

    def _facts(self) -> list[dict]:
        """襲うところ・見つけた亡骸・狼・足跡"""
        out = []
        for e in self.m.today():
            d, t = e["data"], self.v.minutes_at(e["tick"])
            if e["kind"] == "attack" and not d["mate"]:
                out.append((0, dict(k="attack", who=d["who"], victim=d["victim"], place=d["where"], t=t)))
            elif e["kind"] == "heard" and d["who"] in self.v.known_dead:      # 見たと言っていた人が、もう話せない
                out += [(0, dict(k="relay", who=c["who"], victim=c["victim"], by=d["who"], t=t)) for c in self._told_attacks(e) if c["who"] != self.v.name]
            elif e["kind"] == "change" and not d["mate"]:
                out.append((0, dict(k="change", who=d["who"], place=d["where"], t=t)))
            elif e["kind"] == "body":
                out.append((1, dict(k="body", who=d["victim"], place=d["where"], t=t, est=d["est"])))
            elif e["kind"] == "beast" and not d["mate"] and not d["who"]:
                out.append((2, dict(k="beast", place=d["path"][0][1], t=t, toward=d["path"][-1][1] if len(d["path"]) > 1 else d["heading"])))
            elif e["kind"] == "paw":
                out.append((3, dict(k="paw", place=d["where"], t=t)))
        return [c for _, c in sorted(out, key=lambda x: x[0])][:3]

    def truthful(self) -> Speech:
        """自分の記録をそのまま話す（村人のボットの証言。人間の画面の「記録から下書き」にも使う）"""
        path = self._path_claims(2)
        saw = self._saw_claims(2)
        return self._speech(self._facts() + path + (saw or [self._nobody()]))

    def _nobody(self) -> dict:
        return dict(k="alone")

    def _speech(self, claims: list[dict], to: str = "") -> Speech:
        text, kept = speak(claims, self.tone, self.v.cfg.speech_max_chars)
        self.voiced |= {self._key(c) for c in kept}
        return Speech(text, to=to, claims=kept)

    @staticmethod
    def _key(c: dict) -> tuple:
        return c["k"], c.get("who"), c.get("why"), c.get("place"), c.get("item")

    def _fresh(self, c: dict) -> bool:
        return self._key(c) not in self.voiced

    def suspects(self) -> list[str]:
        """疑わしい順（生きている人）"""
        return sorted(self.others(), key=lambda n: (-self.sus[n], n))

    # ── 村人の番 ──
    def testimony(self) -> Speech:
        return self.truthful()

    def discuss(self) -> Speech:
        self.deduce()
        top = self.suspects()
        for n in top[:2]:
            for _, c in sorted(self.reasons[n], key=lambda r: -r[0]):
                if self.sus[n] < 0.42 or not self._fresh(c):
                    continue
                if (n, c["why"], c.get("item")) in self.told and c["why"] == "ledger":      # 同じ指摘なら、短く乗るだけ
                    c = dict(k="sus", who=n, why="echo")
                    if not self._fresh(c) or self.rng.random() < 0.5:
                        continue
                return self._speech([c])
        for n in top:                                     # 疑われている人の、違う場所での目撃を知っている
            if len(self.room[n]) >= 1 and self.sus[n] < 0.35:
                for b in self.bodies.values():
                    hit = next(((a, p) for a, e, p in self.sightings(n, b["est"] - 15, b["est"] + 15) if self.far(p, b["place"], 12)), None)
                    c = hit and dict(k="trust", who=n, why="seen", t=hit[0], place=hit[1])
                    if c and self._fresh(c):
                        return self._speech([c])
        if (self.bodies or self.caw) and self.rng.random() < 0.7:       # 亡くなったころ（鳴き声のころ）の話が抜けている人に聞く
            est = max((b["est"] for b in self.bodies.values()), default=(self.caw["t0"] + self.caw["t1"]) / 2 if self.caw else 0)
            gaps = [n for n in top if n not in self.asked and self.sus[n] > 0.15
                    and not any(a - 20 <= est <= b + 20 for a, b, _, w in self.presence[n] if w == n)]
            if gaps:
                self.asked.add(gaps[0])
                return self._speech([dict(k="ask", who=gaps[0], t=est)], to=gaps[0])
        if top and self.sus[top[0]] >= 0.55 and self.rng.random() < 0.5:
            c = dict(k="sus", who=top[0], why="echo")
            if self._fresh(c):
                return self._speech([c])
        return Speech()

    def answer(self, line: "Line") -> Speech:
        t = self._asked_time(line)
        return self._speech(self._where_at(t))

    def _asked_time(self, line: "Line") -> float:
        claims = line.claims if line.claims is not None else parse(line.text, line.who, self.v.names, self.v.village.places, self.items)
        t = next((c.get("t") for c in claims if c["k"] == "ask" and c.get("t")), None)
        if t is None:
            t = max((b["est"] for b in self.bodies.values()), default=max(8 * 60 + 30, self.v.minutes_at(self.v.tick) - 60))
        return min(t, self.v.minutes_at(self.v.tick))

    def _where_at(self, t: float) -> list[dict]:
        out = [dict(k="at", place=self.m.where(self.v.tick_at(t)), t0=t, t1=t)]
        near = sorted((max(a - t, t - b, 0.0), n, a, b, p) for n in self.sus for a, b, p in self.sightings(n, t - 20, t + 20))      # 前から見えていた人も数える
        out += [dict(k="saw", who=n, place=p, t=min(max(t, a), b), doing="") for _, n, a, b, p in near[:1]]
        return out if near else out + [dict(k="alone")]

    def defense(self) -> Speech:
        est = max((b["est"] for b in self.bodies.values()), default=None)
        claims = [dict(k="deny")] + (self._where_at(est) if est is not None else self._path_claims(2))
        top = self.suspects()
        if top and self.sus[top[0]] > 0.4:
            best = max(self.reasons[top[0]], key=lambda r: r[0], default=(0, dict(k="sus", who=top[0], why="")))[1]
            claims.append(best)
        return self._speech(claims)

    def vote(self, ask: "Ask") -> str:
        options = [n for n in ask.options if n]
        if not options:
            return ""
        self.deduce()
        best = max(options, key=lambda n: (self.sus.get(n, 0), self.rng.random()))
        alive = len(self.v.known_alive)
        wolves = self.v.cfg.wolves - sum(r == "wolf" for r in self.v.exiled.values())
        pressed = alive - 2 * wolves <= 2                 # 次に誰かが欠けたら負ける
        need = (0.36 if pressed else 0.45) if ask.kind == "nominate" else (0.34 if pressed else 0.42)
        return best if self.sus.get(best, 0) >= need else ""


class WolfMind(Mind):
    """人狼のボット。誰が人狼かは知っているので、疑いの度合いは「村人から見てどう見えるか」の見積もりとして使う"""

    pretended: list[tuple[str, int]] = []                     # 運んだことにすると決めた、破棄した品（品, その tick）

    def _reset(self) -> None:
        super()._reset()
        self.covers: dict[tuple, str] = {}
        self.scapegoat: Optional[str] = None

    def open(self, meeting: "Meeting") -> None:
        super().open(meeting)
        self.windows = self._windows()
        self.covers = {w: self._make_cover(w) for w in self.windows}

    def _windows(self) -> list[tuple[float, float, str]]:
        """今日、襲っていた時間（近づいて、離れるまで。狼に変わるルールなら、狼の姿でいた時間）と、襲った場所"""
        if not self.v.cfg.beast_form:
            kills = [(self.v.minutes_at(e["tick"]), e["place"]) for e in self.m.today() if e["kind"] == "kill"]
            # カラスが鳴いた方面に、本当にそのころいたなら、それも隠す
            there = [(max(a, self.caw["t0"]), min(b, self.caw["t1"]), p) for a, b, p in self.segments() if self._in_caw(a, b, p)] if self.caw else []
            return there + [(t - 20, t + 12, p) for t, p in kills]
        out, start = [], None
        place = ""
        for e in self.m.today():
            if e["kind"] == "to_beast":
                start, place = self.v.minutes_at(e["tick"]), e["place"]
            elif e["kind"] == "kill":
                place = e["place"]
            elif e["kind"] == "to_human" and start is not None:
                out.append((start - 10, self.v.minutes_at(e["tick"]) + 5, place))
                start = None
        if start is not None:
            out.append((start - 10, self.v.minutes_at(self.v.tick), place))
        return out

    def _hidden(self, t: float) -> Optional[tuple[float, float, str]]:
        return next((w for w in self.windows if w[0] <= t <= w[1]), None)

    def _make_cover(self, w: tuple[float, float, str]) -> str:
        """隠したい間にいたことにする場所：その前後に本当に寄った、別の所。なければ近所（カラスが鳴いた方面は避ける）"""
        a, b, where = w
        bad = {where} | (self.caw["places"] if self._in_caw(a, b) else set())
        near = sorted((min(abs(s[1] - a), abs(s[0] - b)), s[2]) for s in self.segments() if s[2] not in bad)
        if near and near[0][0] <= 60:
            return near[0][1]
        return next(p for p, _ in self.v.village.nearby_places(where) if p not in ROADS and p not in bad)

    def _cover_claim(self, w: tuple[float, float, str]) -> dict:
        return dict(k="at", place=self.covers[w], t0=w[0], t1=w[1], lie=True)

    def _path_claims(self, limit: int) -> list[dict]:
        rows = []
        if self.v.cfg.shared_work:                            # 本当に運んだ分と、運んだことにする分
            rows = [dict(k="did", item=e["data"]["item"], place=e["place"], t=self.v.minutes_at(e["tick"])) for e in self.m.today() if e["kind"] == "drop"]
            for item, tick in self.pretended:
                spot = self.v.village.stations[CHORES[item].dst]
                rows.append(dict(k="did", item=item, place=spot.place, t=min(self.v.minutes_at(tick) + 30, 16 * 60), lie=True))
        for e in self.m.today():
            if e["kind"] != "fake_drop":
                continue
            t, item = self.v.minutes_at(e["tick"]), e["data"]["item"]
            taken = sum(i == item for _, i in self.dids)
            safe = self.ledger is None or self.ledger.get(item, 0) > taken     # 帳簿に載っている品なら、数の上では合うかもしれない
            if safe and self.rng.random() < 0.45:
                rows.append(dict(k="did", item=item, place=e["place"], t=t, lie=True))
            else:
                rows.append(dict(k="at", place=e["place"], t0=t, t1=t))
        used = {c["place"] for c in rows}
        rows += [dict(k="at", place=p, t0=a, t1=b) for a, b, p in self.segments()[1:]
                 if p not in used and not any(x < b and a < y for x, y, _ in self.windows)]
        rows = sorted(rows, key=lambda c: -c.get("t", c.get("t0")))[:limit]
        if self.windows and self.rng.random() < 0.55:     # 作り話で埋める。そうでなければ、その間のことは黙っている
            rows = rows[:limit - 1] + [self._cover_claim(self.windows[-1])]
        return sorted(rows, key=lambda c: c.get("t", c.get("t0")))

    def _nobody(self) -> dict:
        return dict(k="alone", **({"lie": True} if super()._saw_claims(1) else {}))      # 見た人を隠して「誰にも会わなかった」と言う

    def _saw_claims(self, limit: int) -> list[dict]:
        """仲間に不利な目撃と、自分がその場にいたと分かる目撃は話さない"""
        out = []
        for c in super()._saw_claims(limit + 3):
            if c["who"] in self.v.mates or self._hidden(c["t"]):
                continue
            out.append(c)
        return out[:limit]

    def _facts(self) -> list[dict]:
        rows = [c for c in super()._facts() if c["k"] == "body"]
        rang = self.v.name == (self.v.memory.entries[-1]["data"].get("caller") if self.v.memory.entries else "")
        kills = [e for e in self.m.today() if e["kind"] == "kill"]
        if rang and kills and not rows:                   # 自分が襲った人を「見つけた」ことにして鐘を鳴らした
            e = kills[-1]
            t = self.v.minutes_at(self.v.tick) - 10
            est = round(self.v.minutes_at(e["tick"]) / 30) * 30
            rows.append(dict(k="body", who=e["data"]["victim"], place=e["place"], t=t, est=est, lie=True))
        return rows

    def _goat(self) -> Optional[str]:
        """疑いを向ける村人：もう疑われている人、なければ襲った場所の近くで見た人"""
        prey = [n for n in self.others() if n not in self.v.mates]
        if not prey:
            return None
        return max(prey, key=lambda n: (len(self.room[n]) + 2 * self.sus[n] + (0.5 if n == self.scapegoat else 0), self.rng.random()))

    def discuss(self) -> Speech:
        if self.against_me:
            by = self.against_me[-1]
            c = dict(k="sus", who=by, why="accuser", lie=True)
            if self._fresh(c) and by not in self.v.mates:
                return self._speech([dict(k="deny", lie=True), c])
        if self.caw and self.caw["faked"] and any(self._in_caw(a, b, p) for a, b, p in self.windows) and self.rng.random() < 0.4 and self._fresh(dict(k="doubt")):
            return self._speech([dict(k="doubt")])        # 自分がいた方面なので、鳴きまねだったことにしたい
        goat = self._goat()
        if goat and self.rng.random() < 0.6:
            self.scapegoat = goat
            if self.room[goat]:
                c = dict(k="sus", who=goat, why="echo", lie=True)
            elif self.bodies and self.rng.random() < 0.6:
                victim, b = self.rng.choice(list(self.bodies.items()))
                mine = [t for t, _, p in self.sightings(goat, b["est"] - WINDOW, b["est"] + WINDOW) if p == b["place"]]
                c = dict(k="sus", who=goat, why="near", victim=victim, place=b["place"], t=mine[0] if mine else b["est"], **({} if mine else {"lie": True}))
            else:
                c = None
            if c and self._fresh(c):
                return self._speech([c])
        if self.bodies and self.rng.random() < 0.4:
            est = max(b["est"] for b in self.bodies.values())
            quiet = [n for n in self.others() if n not in self.asked and n not in self.v.mates]
            if quiet:
                who = self.rng.choice(quiet)
                self.asked.add(who)
                return self._speech([dict(k="ask", who=who, t=est)], to=who)
        return Speech()

    def _where_at(self, t: float) -> list[dict]:
        w = self._hidden(t)
        if w:
            return [dict(k="at", place=self.covers[w], t0=t, t1=t, lie=True), dict(k="alone", lie=True)]
        return super()._where_at(t)

    def defense(self) -> Speech:
        goat = self._goat()
        est = max((b["est"] for b in self.bodies.values()), default=None)
        claims = [dict(k="deny", lie=True)] + (self._where_at(est) if est is not None else self._path_claims(2))
        if goat:
            claims.append(dict(k="sus", who=goat, why="", lie=True))
        return self._speech(claims)

    def vote(self, ask: "Ask") -> str:
        options = [n for n in ask.options if n]
        prey = [n for n in options if n not in self.v.mates]
        doomed = [n for n in options if n in self.v.mates and len(self.room[n]) >= 4]
        if doomed and self.rng.random() < 0.6:            # 助からない仲間は切って、疑いを逃れる
            return doomed[0]
        if not prey:
            return ""
        best = max(prey, key=lambda n: (len(self.room[n]) + 2 * self.sus.get(n, 0), self.rng.random()))
        if ask.kind == "verdict" or self.room[best] or self.sus.get(best, 0) > 0.4:
            return best
        return ""
