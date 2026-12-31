"""試合の記録をフォルダに書く。MineAmongUs の Recorder（mineamongus-thesis の mineland/aria/recorder）と同じ分け方にしてある。

    <run_dir>/
      agents/<名前>/history.log      本人の行動と目撃（本人が知りえたことだけ。1 行 1 件）
      agents/<名前>/meetings.log     本人が出た寄り合いの記録（全員に同じ文）
      system/meta.json               配役・設定・種・操作役（LLM ならモデル名）
      system/truth.jsonl             起きたことの正解（全員ぶん。発言の主張と嘘の印も）
      system/truth.md                正解を人が読む形にしたもの
      system/meetings.jsonl          発言と投票（1 行 1 件）
      system/<名前>/history.jsonl    history.log の元のデータ
      system/<名前>/track.jsonl      1 秒ごとの位置・見えていた人
      system/<名前>/llm.jsonl        LLM の呼び出し（LLM が操作したときだけ。players/llm.py が書く）
      system/frames.jsonl            再生用の 0.2 秒ごとの全員の位置
      system/result.json             勝敗と主な数字

system/ はプレイヤーには見せない。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from .config import TPS
from .game import ROLE_JA, WIN_TEXT
from .memory import tally
from .words import hm

if TYPE_CHECKING:
    from .council import Council
    from .game import Game
    from .meeting import Meeting

TRACK_EVERY = TPS
FRAME_EVERY = 4
FORMS = {"human": 0, "to_beast": 1, "beast": 2, "to_human": 3}
CROW = 4


def frame(g: "Game") -> dict:
    """再生・観戦のための、全員の今の姿（正解）"""
    return {
        "t": g.tick,
        "p": [[round(p.x, 2), round(p.y, 2), round(p.angle, 2), int(p.alive), CROW if p.crow else FORMS[p.form], p.carry.kind.item if p.carry else "",
               p.work.kind if p.work else "", round(p.work.done / p.work.need, 2) if p.work else 0, int(p.moving)] for p in g.players.values()],
        "b": [[b.victim, round(b.x, 2), round(b.y, 2)] for b in g.bodies],
    }


class Recorder:
    def __init__(self, run_dir: str | Path, game: "Game", controllers: dict[str, dict], frames: bool = True):
        self.dir = Path(run_dir)
        self.g = game
        self.frames = frames
        self.system = self.dir / "system"
        if (self.system / "truth.jsonl").exists():
            raise FileExistsError(f"{self.dir} には、もう試合の記録がある")
        for n in game.players:
            (self.dir / "agents" / n).mkdir(parents=True, exist_ok=True)
            (self.system / n).mkdir(parents=True, exist_ok=True)
        self._buf: dict[Path, list[str]] = {}
        self._events: list[dict] = []
        self._transcripts: list[tuple[list[str], str, int]] = []      # (出た人, 文, 寄り合いの番号。朝の相談は 0)
        self._json(self.system / "meta.json", {
            "game": "fuyugomori", "seed": game.seed, "map": game.village.name, "tps": TPS, "config": game.cfg.to_dict(),
            "roles": {n: p.role for n, p in game.players.items()}, "players": controllers,
            **({"work": game.stock.days} if game.stock else {"chores": {n: [c.kind.item for c in p.chores] for n, p in game.players.items()}})})

    @staticmethod
    def _json(path: Path, obj: Any) -> None:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    def _add(self, path: Path, obj: Any) -> None:
        self._buf.setdefault(path, []).append(json.dumps(obj, ensure_ascii=False) + "\n")

    def flush(self) -> None:
        for path, rows in self._buf.items():
            with open(path, "a", encoding="utf-8") as f:
                f.writelines(rows)
        self._buf.clear()

    # ── 受け取る ──
    def events(self, evs: list[dict]) -> None:
        for e in evs:
            self._events.append(e)
            self._add(self.system / "truth.jsonl", e)
            if e["kind"] == "speech":
                self._add(self.system / "meetings.jsonl", {"meeting": e["meeting"], "kind": "speak", "stage": e["stage"], "no": e["no"],
                                                           "who": e["who"], "to": e["to"], "text": e["text"], "tick": e["tick"]})
            elif e["kind"] == "ballot":
                for who, to in e["votes"].items():
                    self._add(self.system / "meetings.jsonl", {"meeting": e["meeting"], "kind": "vote", "stage": e["stage"],
                                                               "who": who, "text": to or "skip", "tick": e["tick"]})

    def tick(self) -> None:
        g = self.g
        if self.frames and g.tick % FRAME_EVERY == 0:
            self._add(self.system / "frames.jsonl", frame(g))
        if g.tick % TRACK_EVERY == 0:
            for n, p in g.players.items():
                if p.alive or p.crow:
                    self._add(self.system / n / "track.jsonl", {
                        "tick": g.tick, "x": round(p.x, 2), "y": round(p.y, 2), "place": g.place(p), "form": "crow" if p.crow else p.form,
                        "in_sight": p.seen.people, "beasts": p.seen.beasts, "bodies": p.seen.bodies,
                        "carry": p.carry.kind.item if p.carry else "", "work": p.work.spot.label if p.work else ""})
        if g.tick % (30 * TPS) == 0:
            self.flush()

    def history(self) -> None:
        """全員の history.log を今の記録で書き直す（寄り合いの始めと、試合の終わり）"""
        for n, m in self.g.memories.items():
            (self.dir / "agents" / n / "history.log").write_text(m.log(), encoding="utf-8")
        self.flush()

    def council(self, m: "Council") -> None:
        """朝の相談も、出た人の meetings.log に残す"""
        self._attended(list(m.alive), m.transcript(), 0)

    def meeting(self, m: "Meeting") -> None:
        self._attended(list(m.alive), m.transcript(), m.no)

    def _attended(self, who_was: list[str], transcript: str, no: int) -> None:
        self._transcripts.append((who_was, transcript, no))
        for n in self.g.players:
            text = "\n".join(t for who, t, _ in self._transcripts if n in who)
            (self.dir / "agents" / n / "meetings.log").write_text(text, encoding="utf-8")
        self.flush()

    # ── 終わり ──
    def finish(self, extra: Optional[dict] = None) -> dict:
        g = self.g
        self.history()
        for n, m in g.memories.items():
            rows = [{**e, "text": m.text(e), "role": g.players[n].role} for e in sorted(m.entries, key=lambda e: e["tick"])]
            (self.system / n / "history.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        result = {**summary(g, self._events), **(extra or {})}
        self._json(self.system / "result.json", result)
        (self.system / "truth.md").write_text(truth_md(g, self._events, [(no, t) for _, t, no in self._transcripts]), encoding="utf-8")
        return result


def summary(g: "Game", events: list[dict]) -> dict:
    """勝敗と主な数字"""
    done, total = g.progress()
    speeches = [e for e in events if e["kind"] == "speech"]
    finals = {e["meeting"]: e for e in events if e["kind"] == "ballot"}      # 会議ごとに最後の投票
    crew_votes = [to for e in finals.values() for who, to in e["votes"].items() if not g.players[who].is_wolf]
    return {
        "finished": g.phase == "over", "winner": g.winner, "reason": g.win_reason, "days": g.day, "ticks": g.tick,
        "seconds": round(g.tick / TPS, 1), "meetings": g.meeting_no, "bell_meetings": sum(e["kind"] == "meeting_open" and e["reason"] == "bell" for e in events),
        "kills": len(g.kills), "kills_seen": sum(bool([w for w in k["witnesses"] if not g.players[w].is_wolf]) for k in g.kills),
        "exiled": dict(g.exiled), "wolves_exiled": sum(r == "wolf" for r in g.exiled.values()),
        "chores_done": done, "chores_total": total, "chores_by_crows": sum(d["crow"] for d in g.deliveries),
        "caws": sum(e["kind"] == "caw" and not e["mimic"] for e in events), "mimics": sum(e["kind"] == "caw" and e["mimic"] for e in events), "speeches": len(speeches),
        "wolf_speeches": sum(g.players[e["who"]].is_wolf for e in speeches),
        "villager_votes": len(crew_votes), "villager_votes_on_wolf": sum(bool(v) and g.players[v].is_wolf for v in crew_votes),
        "villager_votes_abstain": sum(not v for v in crew_votes),
        **(_work_numbers(g, events) if g.stock else {}),
    }


def _work_numbers(g: "Game", events: list[dict]) -> dict:
    """朝の相談・破棄・申告の数字"""
    wolf = lambda n: g.players[n].is_wolf                                                # noqa: E731
    of = lambda k: [e for e in events if e["kind"] == k]                                 # noqa: E731
    plans, allots, tosses, reports = [e for e in of("plan") if e["moves"]], of("allot"), of("discard"), [e for e in of("report") if e["did"] is not None]
    over = lambda e: sum(max(0, n - e["actual"].get(x, 0)) for x, n in e["did"].items())  # noqa: E731
    ballots = [e for e in of("plan_ballot") if e["stage"] == "plan_vote"]
    return {
        "plans": len(plans), "plans_by_wolves": sum(wolf(e["who"]) for e in plans), "plan_moves": sum(len(e["moves"]) for e in plans),
        "plans_adopted": sum(bool(e["by"]) for e in allots), "plans_adopted_wolf": sum(any(wolf(n) for n in e["by"]) for e in allots),
        "plan_runoffs": sum(e["stage"] == "runoff" for e in of("plan_ballot")),
        "wolf_votes_for_mate": sum(wolf(who) and v in g.players and wolf(v) and v != who for e in ballots for who, v in e["votes"].items()),
        "discards": len(tosses), "discards_by_wolves": sum(wolf(e["who"]) for e in tosses), "helped": sum(bool(e.get("helping")) and not e.get("crow") for e in of("drop")),
        "reports": len(reports), "reports_over": sum(over(e) > 0 for e in reports), "reports_over_wolves": sum(over(e) > 0 and wolf(e["who"]) for e in reports),
        "overclaimed": sum(map(over, reports)),
    }


def truth_md(g: "Game", events: list[dict], transcripts: list[tuple[int, str]]) -> str:
    """人が読むための正解（配役・襲撃・出来事・寄り合い）"""
    out = ["# 試合の正解", "", "| 名前 | 役職 | 結末 |", "|---|---|---|"]
    fate = {"": "生き残った", "killed": "襲われた", "exiled": "追放された"}
    out += [f"| {p.name} | {ROLE_JA[p.role]} | {fate[p.fate]} |" for p in g.players.values()]
    if g.phase == "over":
        out += ["", f"**{WIN_TEXT[(g.winner, g.win_reason)]}**"]
    out += ["", "## 襲撃", "", "| 日・時刻 | 場所 | 人狼 | 襲われた人 | 見ていた人 |", "|---|---|---|---|---|"]
    out += [f"| {k['day']}日目 {g.clock(k['tick'])} | {k['place']} | {k['killer']} | {k['victim']} | {'、'.join(k['witnesses']) or 'なし'} |" for k in g.kills]
    out += ["", "## 出来事", ""]
    skip = {"game_start", "speech", "silent", "ballot", "plan", "plan_ballot"}
    for e in events:
        if e["kind"] not in skip:
            out.append(f"- {e['day']}日目 {e['clock']}（tick {e['tick']}）{_event_text(e)}")
    out += ["", "## 朝の相談と寄り合い" if g.stock else "## 寄り合い", ""]
    lies = {(e["meeting"], e["no"]): [c for c in e["claims"] if c.get("lie")] for e in events if e["kind"] == "speech" and "claims" in e}
    for no, t in transcripts:
        out.append("```")
        for row in t.rstrip().split("\n"):
            out.append(row)
            num = row[1:].split(" ", 1)[0] if row.startswith("#") else ""
            for c in lies.get((no, int(num)), []) if num.isdigit() else []:
                out.append(f"      ↑ 嘘：{_lie_text(c)}")
        out += ["```", ""]
    return "\n".join(out) + "\n"


LIE_JA = {"at": "居場所", "did": "納品", "saw": "目撃", "body": "亡骸の発見", "sus": "本心ではない疑い", "deny": "人狼であることの否定", "attack": "襲うところの目撃", "relay": "伝え聞いた襲撃", "doubt": "鳴き声への疑い", "change": "変身の目撃", "alone": "誰にも会っていない"}


def _lie_text(c: dict) -> str:
    t = c.get("t", c.get("t0"))
    return " ".join(x for x in (LIE_JA.get(c["k"], c["k"]), c.get("who"), c.get("item"), c.get("place"), hm(t) if t is not None else "") if x)


def _event_text(e: dict) -> str:
    k, who = e["kind"], e.get("who", "")
    seen = lambda key: f"（見ていた人：{'、'.join(e[key])}）" if e.get(key) else ""     # noqa: E731
    fake = "（ふり）" if e.get("fake") else "（カラス）" if e.get("crow") else ""
    return {
        "dawn": lambda: "朝" + (f"。支度の引き継ぎ：{'、'.join(f'{n}に{len(c)}つ' for n, c in e['handed'].items())}" if e["handed"] else ""),
        "pick": lambda: f"{who}が{e['place']}で{e['item']}を用意した{fake}",
        "drop": lambda: f"{who}が{e['place']}に{e['item']}を納めた{fake}",
        "turning_beast": lambda: f"{who}が{e['place']}で狼に変わりはじめた",
        "beast": lambda: f"{who}が狼の姿になった",
        "turning_human": lambda: f"{who}が{e['place']}で人に戻りはじめた",
        "human": lambda: f"{who}が人の姿に戻った{seen('witnesses')}",
        "kill": lambda: f"**{e['killer']}が{e['place']}で{e['victim']}を襲って殺した**{seen('witnesses')}",
        "talk": lambda: f"{who}「{e['text']}」" + (f"（聞こえた人：{'、'.join(e['heard'])}）" if e["heard"] else "（誰にも聞こえなかった）"),
        "meeting_open": lambda: f"寄り合い{e['no']}（" + (f"{e['caller']}が{e['bell']}の鐘を鳴らした" if e["reason"] == "bell" else "日没") + "）",
        "exile": lambda: f"{who}（{ROLE_JA[e['role']]}）が追放された" if who else "誰も追放されなかった",
        "caw": lambda: f"{who}のカラスが{e['place']}で鳴いた（{e['band']}、{e['area']}）" + ("。人狼の鳴きまね" if e["mimic"] else ""),
        "takeover": lambda: f"{who}の人が席を離れ、ここからはボットが動かす",
        "allot": lambda: f"今日の分担が決まった（{'と'.join(e['by']) + 'の案' if e['by'] else '初期案'}）：" + "／".join(f"{n}＝{tally(x)}" for n, x in e["table"].items()),
        "filled": lambda: f"{e['item']}がそろった" + (f"。{'と'.join(e['held'])}の手から消えた" if e["held"] else ""),
        "discard": lambda: f"{who}が{e['place']}で{e['item']}を破棄した{fake}{seen('witnesses')}",
        "lost": lambda: f"日が暮れ、{who}が運んでいた{e['item']}は納められなかった",
        "report": lambda: f"{who}の申告：{'なし' if e['did'] is None else tally(e['did'])}（実際は{tally(e['actual'])}）" + ("" if e["did"] is None or e["did"] == e["actual"] else "　← 違う"),
        "game_over": lambda: WIN_TEXT[(e["winner"], e["reason"])],
    }[k]()
