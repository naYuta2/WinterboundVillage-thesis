"""1 つの部屋：待合 → 試合 → 結果。つないでいる人それぞれに、その人に見せてよいものだけを送る。

通信のことは知らない。receive() に届いた言葉を渡し、tick() を 0.05 秒ごとに呼び、out にたまった (相手, 言葉) を送ってもらう。
server.py（WebSocket）と、ブラウザだけで動く版（web/worker.js）が同じものを使う。
"""

from __future__ import annotations

import math
import random
import secrets
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from .config import Config, make_config
from .council import DRAFT, Council
from .game import CHORES, NAMES, ROLE_JA, VILLAGER, WIN_TEXT, WOLF
from .meeting import STAGE_JA
from .players.base import Controller, View
from .players.bot import Bot
from .players.human import Human
from .record import _lie_text, frame
from .session import Session
from .village import SOLID, OPAQUE, Village

OPTIONS = ("players", "wolves", "day_seconds", "shared_work", "plan", "report", "chores", "discussion_rounds", "defense", "field_talk", "day_bell", "kills_per_day", "beast_form", "beast_anonymous", "crows", "crow_caw", "caw_same_day", "crow_mimic",
           "ledger", "reveal_role", "announce_body_place", "autopsy", "pawprints")
REJOIN_SECONDS = 90
ROLE_SECONDS = 9             # 試合の始めに、自分の役を読む間


@dataclass
class Client:
    id: int
    token: str
    name: str = ""              # 使いたい名前（NAMES のどれか。空ならくじ）
    role: str = ""              # 希望の役（空ならくじ）
    watch: bool = False         # 観戦だけ
    seat: str = ""              # 試合での名前
    online: bool = True
    left_at: float = 0.0
    sent: dict[str, Any] = field(default_factory=dict)      # 前に送ったもの（変わったときだけ送る）


class Room:
    def __init__(self, base: Optional[Config] = None, run_root: Optional[str | Path] = None, seed: Optional[int] = None,
                 factory: Optional[Callable[[View], Optional[Controller]]] = None, wait_for_llm: bool = False, map_name: str = "village"):
        """factory: 人間のいない席の操作役を作る関数（None を返したら規則ボット）"""
        self.base = base or Config()
        self.options: dict[str, Any] = {}
        self.run_root = Path(run_root) if run_root else None
        self.seed = seed
        self.factory = factory
        self.others = getattr(factory, "label", "")       # 画面に出す、相手の説明（空なら「ボット」）
        self.wait_for_llm = wait_for_llm
        self.village = Village.load(map_name)
        self.clients: dict[int, Client] = {}
        self.out: list[tuple[int, dict]] = []
        self.session: Optional[Session] = None
        self.phase = "lobby"
        self.paused = False
        self.speed = 1                  # 観戦だけのとき、早送りできる
        self._n = 0
        self._ticks = 0

    # ── つなぐ・切れる ──
    def connect(self) -> int:
        self._n += 1
        self.clients[self._n] = Client(self._n, secrets.token_hex(8))
        return self._n

    def disconnect(self, cid: int) -> None:
        c = self.clients.get(cid)
        if not c:
            return
        if c.seat and self.phase == "game":            # 試合中なら、少しの間は席を空けて待つ
            c.online, c.left_at = False, time.monotonic()
            ctl = self.session.controllers.get(c.seat)
            if isinstance(ctl, Human):
                ctl.move(0, 0)
        else:
            del self.clients[cid]
        self._lobby()

    def _send(self, cid: int, msg: dict) -> None:
        self.out.append((cid, msg))

    def _once(self, c: Client, key: str, msg: dict) -> None:
        """前と同じなら送らない"""
        if c.sent.get(key) != msg:
            c.sent[key] = msg
            self._send(c.id, msg)

    @property
    def host(self) -> Optional[int]:
        return min((c.id for c in self.clients.values() if c.online), default=None)

    # ── 届いた言葉 ──
    def receive(self, cid: int, msg: Any) -> None:
        c = self.clients.get(cid)
        if not c or not isinstance(msg, dict):
            return
        kind = msg.get("t")
        handler = getattr(self, f"_on_{kind}", None) if isinstance(kind, str) and kind.isidentifier() else None
        if handler:
            handler(c, msg)

    def _on_hello(self, c: Client, msg: dict) -> None:
        old = next((o for o in self.clients.values() if o is not c and o.token == msg.get("token") and not o.online), None)
        if old:                                         # 画面を読み込み直した人は、元の席に戻る
            c.token, c.name, c.role, c.watch, c.seat = old.token, old.name, old.role, old.watch, old.seat
            del self.clients[old.id]
        self._send(c.id, self._static(c))
        self._lobby()
        if self.phase != "lobby":
            self._enter(c, back=bool(c.seat))

    def _static(self, c: Client) -> dict:
        v = self.village
        return {
            "t": "static", "id": c.id, "token": c.token, "names": list(NAMES),
            "map": {"terrain": v.terrain, "codes": v._codes, "places": v.place_names, "areas": v.areas, "solid": "".join(sorted(SOLID)), "opaque": "".join(sorted(OPAQUE)),
                    "stations": [{"id": s.id, "x": s.x, "y": s.y, "place": s.place, "label": s.label} for s in v.stations.values()],
                    "bells": [{"id": s.id, "x": s.x, "y": s.y, "place": s.place, "label": s.label} for s in v.bells]},
            "chores": {k: {"src": x.src, "dst": x.dst, "pick": x.pick, "drop": x.drop} for k, x in CHORES.items()},
            "defaults": {k: getattr(self.base, k) for k in OPTIONS}, "others": self.others,
        }

    def _lobby(self) -> None:
        cfg = {k: getattr(self.base, k) for k in OPTIONS} | self.options
        people = [{"id": c.id, "name": c.name, "role": c.role, "watch": c.watch} for c in self.clients.values() if c.online]
        for c in self.clients.values():
            if c.online:
                mine = {"id": c.id, "name": c.name, "role": c.role, "watch": c.watch}
                # ほかの人の希望の役は見せない
                self._send(c.id, {"t": "lobby", "phase": self.phase, "host": self.host == c.id, "options": cfg,
                                  "me": mine, "people": [{k: v for k, v in p.items() if k != "role"} for p in people]})

    def _error(self, c: Client, text: str) -> None:
        self._send(c.id, {"t": "error", "text": text})

    def _on_prefs(self, c: Client, msg: dict) -> None:
        """名前・役の希望・観戦"""
        if self.phase == "game":
            return
        name = str(msg.get("name", c.name) or "")
        if name and (name not in NAMES or any(o.name == name for o in self.clients.values() if o is not c)):
            self._error(c, "その名前は、ほかの人が使っています")
            name = c.name
        c.name = name
        c.role = msg.get("role", c.role) if msg.get("role", c.role) in ("", VILLAGER, WOLF) else ""
        c.watch = bool(msg.get("watch", c.watch))
        self._lobby()

    def _on_options(self, c: Client, msg: dict) -> None:
        if self.phase == "game" or self.host != c.id or not isinstance(msg.get("options"), dict):
            return
        new = self.options | {k: v for k, v in msg["options"].items() if k in OPTIONS}
        try:
            make_config(new, self.base)
        except (ValueError, TypeError) as e:
            self._error(c, str(e))
        else:
            self.options = new
        self._lobby()

    def _on_start(self, c: Client, msg: dict) -> None:
        if self.phase == "game" or self.host != c.id:
            return
        self.clients = {k: v for k, v in self.clients.items() if v.online}
        seats = [x for x in self.clients.values() if not x.watch]
        try:
            cfg = make_config(self.options, self.base)
        except (ValueError, TypeError) as e:
            return self._error(c, str(e))
        if len(seats) > cfg.players:
            return self._error(c, f"遊ぶ人（{len(seats)} 人）が、村の人数（{cfg.players} 人）より多いです")
        seed = self.seed if self.seed is not None else secrets.randbelow(10 ** 9)
        self.seed = None                                # 決めた種を使うのは最初の 1 試合だけ
        rng = random.Random(f"room:{seed}")
        free = [n for n in NAMES if n not in {x.name for x in seats}]
        rng.shuffle(free)
        for x in self.clients.values():
            x.seat, x.sent = "", {}
        for x in seats:
            x.seat = x.name or free.pop()
        names = [x.seat for x in seats]
        names += [free.pop() for _ in range(cfg.players - len(names))]
        rng.shuffle(names)
        roles: dict[str, str] = {}
        for x in seats:                                 # 希望の役は、空きがあるかぎりかなえる
            room = cfg.wolves if x.role == WOLF else cfg.players - cfg.wolves
            if x.role and sum(r == x.role for r in roles.values()) < room:
                roles[x.seat] = x.role
        human = {x.seat for x in seats}

        def make(v: View) -> Controller:
            if v.name in human:
                return Human(v)
            return (self.factory(v) if self.factory else None) or Bot(v, seed)

        run_dir = None
        if self.run_root:
            stamp = time.strftime("%Y%m%d_%H%M%S")
            run_dir = self.run_root / f"{stamp}_play_s{seed}"
        self.session = Session(cfg, seed=seed, names=names, roles=roles, factories={n: make for n in names}, run_dir=run_dir, village=self.village)
        self.session.listeners.append(self._event)
        self.phase, self.paused, self.speed, self._ticks = "game", False, 1, 0
        for x in self.clients.values():
            self._enter(x)
        self.session.start()
        if seats:
            self.session.hold(ROLE_SECONDS)
        self._lobby()

    def _enter(self, c: Client, back: bool = False) -> None:
        """試合の画面に入る人へ、始めの知らせ（back：読み込み直して、元の席に戻った）"""
        g = self.session.game
        c.sent.clear()
        msg = {"t": "game", "seat": c.seat, "players": list(g.players), "config": g.cfg.to_dict(), "watch": not c.seat, "back": back}
        if c.seat:
            p = g.players[c.seat]
            msg |= {"role": p.role, "mates": g.mates(c.seat), "sight": g.sight(p)}
        else:
            msg["roles"] = {n: p.role for n, p in g.players.items()}
        self._send(c.id, msg)
        if self.phase == "over":
            self._send(c.id, self._result())
        elif self.paused:
            self._send(c.id, {"t": "paused", "on": True})

    def _human(self, c: Client) -> Optional[Human]:
        ctl = self.session.controllers.get(c.seat) if self.session and self.phase == "game" and c.seat else None
        return ctl if isinstance(ctl, Human) else None

    def _on_input(self, c: Client, msg: dict) -> None:
        if h := self._human(c):
            at = (msg.get("x"), msg.get("y")) if "x" in msg else None
            h.move(msg.get("mx", 0), msg.get("my", 0), at)

    def _on_act(self, c: Client, msg: dict) -> None:
        if h := self._human(c):
            h.press(str(msg.get("act", "")), str(msg.get("target", "")))

    def _on_say(self, c: Client, msg: dict) -> None:
        if h := self._human(c):
            h.say(msg.get("text", ""))

    def _on_speak(self, c: Client, msg: dict) -> None:
        if h := self._human(c):
            h.speak(msg.get("text", ""), msg.get("to", ""), msg.get("ask"))

    def _on_vote(self, c: Client, msg: dict) -> None:
        if h := self._human(c):
            h.vote(msg.get("target", ""), msg.get("ask"))

    def _on_plan(self, c: Client, msg: dict) -> None:
        if h := self._human(c):
            h.propose(msg.get("moves"), msg.get("say", ""), msg.get("ask"))

    def _on_report(self, c: Client, msg: dict) -> None:
        if h := self._human(c):
            h.declare(msg.get("did"), msg.get("text", ""), msg.get("ask"))

    def _on_hand(self, c: Client, msg: dict) -> None:
        if self._human(c) and self.session.meeting:
            self.session.meeting.raise_hand(c.seat)

    def _on_draft(self, c: Client, msg: dict) -> None:
        h = self._human(c)
        if h and self.session.meeting and c.seat in self.session.meeting.asks:
            self._send(c.id, {"t": "draft", "text": h.draft()})

    def _on_skip(self, c: Client, msg: dict) -> None:
        """「先へ」。ほかに遊んでいる人がいるときは使えない"""
        if self.session and self._alone(c):
            self.session.skip_wait()

    def _on_speed(self, c: Client, msg: dict) -> None:
        if self.session and self._alone(c) and not any(self._alive_human()):
            self.speed = msg.get("speed") if msg.get("speed") in (1, 2, 4, 8) else 1

    def _on_pause(self, c: Client, msg: dict) -> None:
        if self.phase == "game" and self._alone(c):
            self.paused = bool(msg.get("on"))
            self._send(c.id, {"t": "paused", "on": self.paused})

    def _on_quit(self, c: Client, msg: dict) -> None:
        """待合に戻る。試合中なら、残った席はボットが引き継ぐ（遊ぶ人が誰もいなくなれば、試合をやめる）"""
        if self.phase == "game" and c.seat:
            seat, c.seat = c.seat, ""
            self._to_bot(seat)
            if any(x.seat for x in self.clients.values()):
                self._send(c.id, {"t": "home"})
                return
        if self.phase == "game" and any(x.seat for x in self.clients.values()):
            self._send(c.id, {"t": "home"})
            return
        self.phase, self.session = "lobby", None
        for x in list(self.clients.values()):
            x.seat = ""
            if x.online:
                self._send(x.id, {"t": "home"})
            else:
                del self.clients[x.id]
        self._lobby()

    def _alone(self, c: Client) -> bool:
        return not any(x.online and x is not c and x.seat for x in self.clients.values())

    def _alive_human(self):
        """まだ遊んでいる人間（カラスになった人も含む）"""
        g = self.session.game
        return (n for n, k in self.session.controllers.items() if k.kind == "human" and (g.players[n].alive or g.players[n].crow))

    def _sees_all(self, c: Client) -> bool:
        """全員の正体まで見せてよい人：観戦だけの人と、（カラスにならない設定で）死んだ人"""
        if not c.seat:
            return True
        p = self.session.game.players[c.seat]
        return not p.alive and not p.crow

    def _to_bot(self, seat: str) -> None:
        s = self.session
        if s and s.controllers[seat].kind == "human":
            s.controllers[seat] = Bot(View(s.game, seat), s.game.seed)
            s.game.emit("takeover", who=seat, by="bot")
            s.forget_ask(seat)                          # 待っていた問いを、引き継いだボットに渡し直す

    # ── 0.05 秒ごと ──
    def tick(self) -> None:
        if self.phase != "game":
            return
        s, now = self.session, time.monotonic()
        for c in list(self.clients.values()):
            if not c.online and now - c.left_at > REJOIN_SECONDS:
                self._to_bot(c.seat)
                del self.clients[c.id]
        self._ticks += 1
        if not self.paused:
            for _ in range(self.speed if s.talk is None and not any(self._alive_human()) else 1):
                s.pump(self.wait_for_llm)
        for c in self.clients.values():
            if c.online:
                self._push(c)
        if s.over and s.result is not None and s.closing is None:
            self.phase = "over"
            for c in self.clients.values():
                if c.online:
                    self._send(c.id, self._result())
            self._lobby()

    def _event(self, e: dict) -> None:
        """試合で起きたことのうち、その人に届くものを知らせる（音と短い知らせ）"""
        g = self.session.game
        for c in self.clients.values():
            if not c.online:
                continue
            god = self._sees_all(c)
            me = g.players.get(c.seat)
            k = e["kind"]
            if k == "talk" and (god or c.seat == e["who"] or c.seat in e["heard"] or me.crow and math.hypot(e["x"] - me.x, e["y"] - me.y) <= g.cfg.hearing):
                seen = god or c.seat == e["who"] or e["who"] in g.players[c.seat].seen.people
                self._send(c.id, {"t": "talk", "who": e["who"], "text": e["text"], **({"x": e["x"], "y": e["y"]} if seen else {})})
            elif k in ("pick", "drop") and (god or e["who"] == c.seat):
                self._send(c.id, {"t": "chore", "who": e["who"], "kind": k, "item": e["item"]})
            elif k == "filled" and c.seat in e["held"] + e["freed"]:
                self._send(c.id, {"t": "filled", "item": e["item"], "held": c.seat in e["held"]})
            elif k == "discard" and (god or c.seat == e["who"] or c.seat in e["witnesses"]):
                self._send(c.id, {"t": "discard", "who": e["who"], "item": e["item"], "you": c.seat == e["who"]})
            elif k == "kill" and (god or c.seat in (e["victim"], e["killer"]) or c.seat in e["witnesses"] or me.crow and e["killer"] in me.seen.people):
                self._send(c.id, {"t": "kill", "victim": e["victim"], "you": c.seat == e["victim"], "crow": g.cfg.crows, "caller": g.cfg.crow_caw and g.caller == e["victim"], "mine": c.seat == e["killer"],
                                  "by": "" if g.cfg.beast_form and not god else e["killer"], "x": e["x"], "y": e["y"]})
            elif k == "caw" and (god or e["who"] == c.seat):
                self._send(c.id, {"t": "caw", "who": e["who"], "place": e["place"], "area": e["area"], "band": e["band"], "mimic": e["mimic"]})
            elif k in ("dawn", "meeting_open"):
                self._send(c.id, {"t": k, "day": e["day"], **({"handed": e["handed"].get(c.seat, [])} if k == "dawn" else {"reason": e["reason"]})})

    def _push(self, c: Client) -> None:
        s = self.session
        g = s.game
        god = self._sees_all(c)
        if s.closing:
            self._once(c, "closing", self._decided_state(c, s.closing) if isinstance(s.closing, Council) else self._closing_state(c, s.closing))
            return
        c.sent.pop("closing", None)
        if s.council:
            if self._ticks % 4 == 0 or "council" not in c.sent:
                self._once(c, "council", self._council_state(c, s.council))
            self._time_left(c, s.council)
            return
        c.sent.pop("council", None)
        if s.meeting:
            if self._ticks % 4 == 0 or "meeting" not in c.sent:
                self._once(c, "meeting", self._meeting_state(c, god))
            self._time_left(c, s.meeting)
            return
        if g.phase != "day":
            return
        c.sent.pop("meeting", None)
        if god:
            if self._ticks % 2 == 0:
                self._send(c.id, {**frame(g), "t": "frame", "k": g.tick, "day": g.day, "min": round(g.minutes(), 1), "left": round(g.seconds_left, 1),
                                  "done": g.progress()[0], "total": g.progress()[1]})
                self._once(c, "roles", {"t": "roles", "roles": {n: p.role for n, p in g.players.items()}})
            if self._ticks % 5 == 0:
                self._send(c.id, {"t": "prints", "p": [[q.x, q.y, q.angle, g.tick - q.tick, int(q.beast)] for q in g.prints]})
            return
        self._send(c.id, self._snapshot(c.seat))
        if self._ticks % 5 == 0:
            self._send(c.id, {"t": "prints", "p": self._visible_prints(c.seat)})
        me, view = g.players[c.seat], View(g, c.seat)
        mine = me.chores + ([me.carry] if me.carry and me.carry.helping else [])
        self._once(c, "chores", {"t": "chores", "list": [
            {"id": x.id, "item": x.kind.item, "stage": x.stage, "from": x.inherited_from, **({"help": True} if x.helping else {})} for x in mine], "progress": view.last_progress,
            **({"help": view.can_help, "today": [[x, n, view.known_left(x)] for x, n in view.today.items()]} if g.stock else {})})
        if self._ticks % 10 == 0:
            m = g.memories[c.seat]
            rows = [e for e in m.today() if e["kind"] not in ("dawn", "move", "said", "plan", "allot")][-4:]
            self._once(c, "notes", {"t": "notes", "rows": [[e["clock"], m.text(e), e["kind"]] for e in rows]})

    def _time_left(self, c: Client, talk) -> None:
        """人間の番の、残り時間"""
        if c.seat and c.seat in talk.asks and self._ticks % 20 == 0:
            left = self.session.deadline(c.seat)
            if left is not None:
                self._send(c.id, {"t": "left", "sec": round(left)})

    def _mine(self, c: Client, talk) -> Optional[dict]:
        """いま、その人が答えを求められている問い"""
        a = talk.asks.get(c.seat)
        if a is None or not self.session.was_asked(c.seat, a):
            return None
        return {"id": a.id, "kind": a.kind, "options": [o for o in a.options if o], "question": {"who": a.question.who, "text": a.question.text} if a.question else None}

    def _past(self, seat: str, crow: bool) -> list[str]:
        """これまでの朝の相談と寄り合いの記録（開かれた順。いま開いているものは除く）"""
        s = self.session
        rows = [(m.day, 0, m) for m in s.councils if m is not s.council] + [(m.call["day"], 1, m) for m in s.meetings if m is not s.meeting]
        return [m.transcript() for _, _, m in sorted(rows, key=lambda r: r[:2]) if seat in m.alive or crow]

    def _council_state(self, c: Client, m: Council) -> dict:
        g = self.session.game
        me = g.players.get(c.seat)
        done, total = g.progress()
        return {
            "t": "council", "day": m.day, "stage": m.stage, "today": m.today, "draft": m.draft, "people": m.alive, "done": done, "total": total, "key": DRAFT,
            "cards": [self._card(k) for k in m.cards], "tied": m.tied, "ballots": [self._ballot(b) for b in m.ballots], "mine": self._mine(c, m),
            "waiting": len(m.asks), "crow": bool(me and me.crow), "past": self._past(c.seat, bool(me and me.crow)) if me else [],
        }

    @staticmethod
    def _card(k) -> dict:
        return {"key": k.key, "authors": k.authors, "says": k.says, "table": k.table, "moves": k.moves}

    def _decided_state(self, c: Client, m: Council) -> dict:
        """朝の相談の結び：決まった分担と票"""
        return {"t": "decided", "day": m.day, "how": m.how, "by": m.by, "text": m.verdict(), "table": m.result, "draft": m.draft, "today": m.today,
                "ballots": [self._ballot(b) for b in m.ballots], "seat": c.seat}

    def _snapshot(self, seat: str) -> dict:
        g = self.session.game
        v, p = View(g, seat), g.players[seat]
        job = g.doable(p)
        bell = g.bell_near(p)
        near: dict[str, Any] = {}
        if job:
            near["work"] = {"kind": job[0], "item": job[1].kind.item, "label": job[1].kind.pick if job[0] == "pick" else job[1].kind.drop}
        if bell and p.human:
            near["ring"] = bool(p.evidence)
        if p.is_wolf:
            near["prey"] = g.prey(p) or ""
        if p.crow:
            near["caw"] = g.can_caw(p)
        if g.stock:
            near["discard"] = bool(p.carry)
            near["left"] = g.left_near(p)
        ctl = self.session.controllers[seat]
        return {
            "t": "snap", "k": g.tick, "day": g.day, "min": round(g.minutes(), 1), "left": round(g.seconds_left, 1), "place": g.place(p),
            "me": {"x": round(p.x, 3), "y": round(p.y, 3), "a": round(p.angle, 2), "form": p.form, "fl": round(p.form_left / 20, 1), "cd": round(p.cooldown / 20, 1),
                   "fed": p.fed, "full": p.is_wolf and not g.kills_left(p), "stun": p.stun > 0, "carry": p.carry.kind.item if p.carry else "", "mv": p.moving,
                   "work": [p.work.kind, round(p.work.done / p.work.need, 2)] if p.work else None, "ev": len(p.evidence),
                   **({"crow": True, "voice": "mimic" if p.is_wolf and g.cfg.crow_mimic and g.cfg.crow_caw else "caw" if g.cfg.crow_caw and g.caller == seat else "", "spent": p.mimicked, "tomorrow": p.fell_day == g.day and not g.cfg.caw_same_day, "auto": getattr(ctl, "auto", False)} if p.crow else {})},
            "p": [[q.name, round(q.x, 2), round(q.y, 2), round(q.angle, 2), q.carrying, q.working, q.changing, int(q.moving)] for q in v.people],
            "w": [[b.id, round(b.x, 2), round(b.y, 2), round(g.players[n].angle, 2), b.name, int(g.players[n].moving)]
                  for b in v.beasts for n in [next(m for m in p.seen.beasts if g.players[m].beast_id == b.id)]],
            "b": [[b.name, round(b.x, 2), round(b.y, 2)] for b in v.bodies],
            **({"c": [[n, round(q.x, 2), round(q.y, 2), round(q.angle, 2), q.carry.kind.item if q.carry else "", int(q.moving)] for n in p.seen.crows for q in [g.players[n]]]} if p.crow else {}),
            "near": near,
        }

    def _visible_prints(self, seat: str) -> list:
        g = self.session.game
        p, s = g.players[seat], g.sight(g.players[seat])
        return [[q.x, q.y, q.angle, g.tick - q.tick, int(g.paw(q))] for q in g.prints
                if abs(q.x - p.x) <= s and abs(q.y - p.y) <= s and (p.crow or self.village.can_see(p.x, p.y, q.x, q.y, s, 0.1))]

    def _meeting_state(self, c: Client, god: bool) -> dict:
        s = self.session
        m, g = s.meeting, s.game
        mine = self._mine(c, m)
        if m.stage == "report":                         # 書き終わるまで、誰が欠けたかも帳簿も見せない
            me = g.players.get(c.seat)
            here = c.seat in m.alive
            return {"t": "meeting", "no": m.no, "stage": m.stage, "day": m.call["day"], "today": m.call["work"], "mine": mine, "crow": bool(me and me.crow),
                    "allotted": m.call["allotment"].get(c.seat, []), "actual": g.carried_today(c.seat) if here else {},
                    "record": self._record(c.seat, today=True) if me and (me.alive or me.crow) else []}
        voting = m.stage in ("nominate", "verdict")
        state = {
            "t": "meeting", "no": m.no, "stage": m.stage, "stage_ja": STAGE_JA[m.stage], "header": m.header(), "facts": m.facts(),
            "alive": m.alive, "missing": m.call["missing"], "caller": m.call["caller"], "accused": m.accused,
            "ledger": m.call["ledger"], "table": m.table(), "reports": m.reports,
            "lines": [[x.no, x.stage, x.who, x.text, x.to] for x in m.lines],
            "ballots": [self._ballot(b) for b in m.ballots],
            "waiting": sorted(m.asks) if voting else list(m.asks), "hands": list(m.hands), "mine": mine,
            "dead": list(g.known_dead), "exiled": {n: r if g.cfg.reveal_role else "" for n, r in g.exiled.items()},
        }
        me = g.players.get(c.seat)
        if me and (me.alive or me.crow):
            state["crow"] = me.crow
            state["record"] = self._record(c.seat)
            state["past"] = self._past(c.seat, me.crow)
        if god:
            state["roles"] = {n: p.role for n, p in g.players.items()}
            state["lies"] = {e["no"]: [_lie_text(x) for x in e.get("claims", []) if x.get("lie")] for e in s.log
                             if e["kind"] == "speech" and e["meeting"] == m.no}
        return state

    def _record(self, seat: str, today: bool = False) -> list:
        """自分の記録（寄り合いで話すときに見る）"""
        mem = self.session.game.memories[seat]
        return [[e["day"], e["clock"], mem.text(e), e["kind"]] for e in sorted(mem.today() if today else mem.entries, key=lambda e: e["tick"])
                if e["kind"] not in ("meeting", "exile", "dawn", "plan")]

    def _closing_state(self, c: Client, m) -> dict:
        """寄り合いの結び：開票と、誰が追放されたか"""
        g = self.session.game
        return {"t": "closing", "no": m.no, "header": m.header(), "exiled": m.exiled, "you": bool(m.exiled) and m.exiled == c.seat,
                "role": g.exiled.get(m.exiled, "") if g.cfg.reveal_role else "", "ballots": [self._ballot(b) for b in m.ballots], "over": g.phase == "over", "crow": g.cfg.crows, "mimic": g.cfg.crow_caw and g.cfg.crow_mimic}

    def _ballot(self, b) -> dict:
        """投票の結果。公開しない設定なら、数だけ"""
        if self.session.game.cfg.reveal_votes:
            return {"stage": b.stage, "votes": b.votes, "top": b.top}
        return {"stage": b.stage, "counts": dict(Counter(b.votes.values())), "top": b.top}

    # ── 結果 ──
    def _result(self) -> dict:
        s = self.session
        g = s.game
        lines = []
        for e in s.log:
            if e["kind"] == "speech":
                lines.append({"meeting": e["meeting"], "no": e["no"], "stage": e["stage"], "who": e["who"], "to": e["to"], "text": e["text"],
                              "lies": [_lie_text(x) for x in e.get("claims", []) if x.get("lie")], "think": e.get("private", {}).get("think", "")})
        return {
            "t": "over", "winner": g.winner, "reason": g.win_reason, "text": WIN_TEXT[(g.winner, g.win_reason)],
            "players": [{"name": p.name, "role": p.role, "role_ja": ROLE_JA[p.role], "fate": p.fate, "by": s.controllers[p.name].kind,
                         "done": sum(d["who"] == p.name and not d["crow"] for d in g.deliveries),
                         "crow_done": sum(d["who"] == p.name and d["crow"] for d in g.deliveries)} for p in g.players.values()],
            "kills": [{**k, "clock": g.clock(k["tick"])} for k in g.kills], "meetings": [m.header() for m in s.meetings],
            "results": [m.exiled for m in s.meetings], "lines": lines, "summary": s.result,
            "reports": [{"day": e["day"], "who": e["who"], "did": e["did"], "actual": e["actual"], "think": e.get("private", {}).get("think", "")} for e in s.log if e["kind"] == "report"],
            "councils": [{"day": m.day, "text": m.verdict(), "log": m.transcript()} for m in s.councils if m.done], "shared": bool(g.stock),
            "caws": [{k: e[k] for k in ("day", "clock", "who", "place", "area", "band", "mimic")} for e in s.log if e["kind"] == "caw"],
            "run": s.recorder.dir.name if s.recorder else "",
        }
