"""LLM の操作役。OpenAI 互換の chat/completions を、標準ライブラリだけで呼ぶ（OpenAI・OpenRouter・手元の vLLM など）。

- 支度の時間：LLM は「次に何をするか」だけを選ぶ（薪の支度をする・カエデについていく・襲う・鐘を鳴らす…）。
  歩く道順や作業のボタンは、その行動が終わるまで Walker が受け持つ。聞き直すのは、行動が終わったとき、
  亡骸や狼などを見たとき、話しかけられたとき、人狼なら周りの人が変わったとき
- 朝の相談：分担の案（初期案から動かす品だけ）と、案への投票。日没の申告：運んだ数。どれも 1 回ずつ聞く
- 寄り合い：話す番と投票のたびに 1 回聞く。渡すのは本人の記録と、本人が出た寄り合いの発言だけ
- 文はすべて prompts/ にある。人狼の文に、嘘のつき方は書かない
- 呼び出しは 1 件残らず system/<名前>/llm.jsonl に残す（送った文・返事・時間・トークン・失敗）

返事を読めなかったときは、理由を付けて 1 回だけ聞き直す。それでもだめなら、寄り合いでは黙る・棄権する、
朝は案を出さない・棄権する、日没は申告なしにする、支度の時間は近い支度をする。代わりの行動をしたことは llm.jsonl の "fallback" と、結果の llm_failures に残る。
キーが違うなど、待っても直らない失敗では、代わりの行動で試合を続けずに LlmError で止める。
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Optional

from ..config import TPS
from ..council import DRAFT, apply_moves, ballot_text, moves_text, sheet
from ..game import BANDS, CHORES, Chore, Command
from ..meeting import STAGE_JA, Proposal, Report, Speech
from ..memory import tally
from ..village import Village, direction
from .base import Controller, View, Walker
from .crow import Pilot, bands_left

if TYPE_CHECKING:
    from ..council import Council
    from ..meeting import Answer, Ask, Meeting

PROMPTS = Path(__file__).resolve().parent.parent / "prompts"
DEFAULT_MODEL = "gpt-6-luna"
DEFAULT_URL = "https://api.openai.com/v1"
FATAL = (400, 401, 403, 404)          # 待っても直らない失敗
GIVE_UP = 6                           # 続けてこの回数失敗したら、試合を止める
RETHINK_SECONDS = 25                  # 行動が終わらなくても、この秒数ごとに聞き直す
FOLLOW_SECONDS = 12
CHASE_SECONDS = 12                    # 襲う相手を追いかける長さ（人の姿で襲うルールのとき）
WAIT_SECONDS = 4
ABSTAIN = "棄権"


class LlmError(RuntimeError):
    """LLM が使えないので、試合を続けられない"""


# ── 設定と呼び出し ──
def read_env(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        k, eq, v = line.strip().removeprefix("export ").partition("=")
        if eq and not k.startswith("#"):
            out[k.strip()] = v.strip().strip("'\"")
    return out


@dataclass
class LlmSettings:
    model: str = DEFAULT_MODEL
    wolf_model: str = ""                      # 人狼だけ別のモデルにするとき
    base_url: str = DEFAULT_URL
    api_key: str = field(default="", repr=False)
    effort: str = ""
    temperature: Optional[float] = None
    prompts: Path = PROMPTS
    timeout: float = 120.0
    retries: int = 5                          # 混雑（429・5xx・時間切れ）のとき、待ってやり直す回数
    backoff: float = 1.5                      # 最初に待つ秒数（倍々に延ばす）

    @classmethod
    def from_args(cls, args: Any) -> "LlmSettings":
        env = dict(os.environ)
        files = [Path(args.env_file)] if args.env_file else [p for p in (Path(".env"), Path("scripts/.env")) if p.is_file()]
        for f in files:
            env = {**read_env(f), **env}      # 環境変数があれば、そちらを使う
        url = (args.base_url or env.get("OPENAI_BASE_URL") or DEFAULT_URL).rstrip("/")
        key = env.get("OPENROUTER_API_KEY" if "openrouter" in url else "OPENAI_API_KEY", "")
        if not key and url == DEFAULT_URL:
            raise ValueError("API キーがない。環境変数 OPENAI_API_KEY か、--env-file で渡す .env に書く")
        if args.prompts and not args.prompts.is_dir():
            raise FileNotFoundError(f"プロンプトのフォルダがない：{args.prompts}")
        return cls(model=args.model or env.get("FUYU_MODEL") or DEFAULT_MODEL, wolf_model=args.wolf_model or "", base_url=url, api_key=key,
                   effort=args.effort or "", temperature=args.temperature, prompts=args.prompts or PROMPTS)


class Client:
    """chat/completions の呼び出し。何人ぶんでも同じものを使う"""

    def __init__(self, s: LlmSettings):
        self.s = s
        self.pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="llm")
        self.fatal = ""
        self._bad = 0
        self._json = True                     # response_format を受け付けない呼び出し先では、途中で切る
        self._lock = threading.Lock()
        self._stop = threading.Event()        # 待っても直らない失敗が出たら、待っているほかの呼び出しもやめる

    def chat(self, model: str, messages: list[dict]) -> dict:
        """1 回聞く。{"text", "usage", "tries", "ms"} を返す。だめなら LlmError"""
        t0, wait = time.monotonic(), self.s.backoff
        last = ""
        for n in range(1, self.s.retries + 2):
            if self.fatal:
                raise LlmError(self.fatal)
            body: dict[str, Any] = {"model": model, "messages": messages}
            if self._json:
                body["response_format"] = {"type": "json_object"}
            if self.s.effort:
                body["reasoning_effort"] = self.s.effort
            if self.s.temperature is not None:
                body["temperature"] = self.s.temperature
            req = urllib.request.Request(self.s.base_url + "/chat/completions", data=json.dumps(body).encode(), method="POST",
                                         headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {self.s.api_key}"} if self.s.api_key else {})})
            pause = wait
            try:
                with urllib.request.urlopen(req, timeout=self.s.timeout) as r:
                    data = json.load(r)
                text = data["choices"][0]["message"].get("content") or ""
                with self._lock:
                    self._bad = 0
                return {"text": text, "usage": data.get("usage") or {}, "tries": n, "ms": round((time.monotonic() - t0) * 1000)}
            except urllib.error.HTTPError as e:
                detail = e.read(2000).decode("utf-8", "replace")
                last = f"HTTP {e.code}：{detail[:300]}"
                if e.code == 400 and "response_format" in body and "response_format" in detail:
                    self._json = False
                    continue
                if e.code in FATAL:
                    self._give_up(f"LLM の呼び出しを断られた（{last}）")
                    raise LlmError(self.fatal) from None
                after = e.headers.get("retry-after", "")
                pause = max(wait, float(after)) if re.fullmatch(r"[\d.]+", after) else wait
            except (urllib.error.URLError, TimeoutError, ConnectionError, json.JSONDecodeError, KeyError, IndexError, TypeError) as e:
                last = f"{type(e).__name__}：{e}"
            if n <= self.s.retries:
                self._stop.wait(min(60.0, pause))
                wait *= 2
        with self._lock:
            self._bad += 1
            if self._bad >= GIVE_UP:
                self._give_up(f"LLM の呼び出しが {self._bad} 回続けて失敗した（{last}）")
        raise LlmError(last)

    def _give_up(self, why: str) -> None:
        self.fatal = why
        self._stop.set()


# ── 文を作る ──
class Prompts:
    def __init__(self, folder: Path):
        self.text = {f.stem: (folder / f.name if (folder / f.name).is_file() else f).read_text(encoding="utf-8")
                     for f in sorted(PROMPTS.glob("*.md")) if f.stem != "README"}

    @property
    def hashes(self) -> dict[str, str]:
        return {k: hashlib.sha256(v.encode()).hexdigest()[:12] for k, v in self.text.items()}

    def render(self, name: str, values: dict[str, Any]) -> str:
        out = []
        for line in self.text[name].splitlines():
            keep = True
            while m := re.match(r"\[\[(!?)(\w+)\]\]", line):      # 条件は、いくつ並べてもよい（全部が成り立つときだけ残る）
                keep = keep and bool(values[m[2]]) != bool(m[1])
                line = line[m.end():]
            if keep:
                out.append(line)
        # 値の中に {{ }} があっても、もう一度は置き換えない（人の発言が文の形を崩さないように）
        return re.sub(r"\{\{(\w+)\}\}", lambda m: _text(values[m[1]]), "\n".join(out)).strip()


def _text(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:g}"
    return "、".join(v) if isinstance(v, (list, tuple)) else str(v)


def parse_json(text: str) -> dict:
    """返事から JSON を取り出す（前後に文や ``` が付いていてもよい）"""
    a, b = text.find("{"), text.rfind("}")
    if a < 0 or b < a:
        raise ValueError("JSON がない")
    try:
        out = json.loads(text[a:b + 1], strict=False)
    except json.JSONDecodeError as e:
        raise ValueError(f"JSON として読めない（{e.msg}）") from None
    if not isinstance(out, dict):
        raise ValueError("JSON のオブジェクトではない")
    return out


def describe_map(v: Village, speed: float, bells: bool) -> str:
    rows = []
    for p in v.places:
        spots = [s.label for s in v.stations.values() if s.place == p] + [s.label for s in v.bells if bells and s.place == p]
        near = "、".join(f"{q}（約{d / speed:.0f}秒）" for q, d in v.nearby_places(p)[:3])
        rows.append(f"- {p}：{'、'.join(spots) or '台はない'}。近いのは {near}")
    return "\n".join(rows)


@dataclass
class Plan:
    do: str
    target: str = ""
    tick: int = 0                              # 始めた tick
    lost: int = 0                              # ついていく・襲う相手を、最後に見た tick


# ── 操作役 ──
class Llm(Controller):
    kind = "llm"

    def __init__(self, view: View, client: Client, prompts: Prompts, model: str):
        super().__init__(view)
        self.client, self.prompts, self.model = client, prompts, model
        self.walker = Walker(view.village, view.cfg.body_radius)
        self.log: Optional[Path] = None
        self.count = {"llm_calls": 0, "llm_failures": 0, "llm_prompt_tokens": 0, "llm_completion_tokens": 0}
        cfg = view.cfg
        self._cfg = {**cfg.to_dict(), "planning": cfg.planning, "reporting": cfg.reporting, "work_total": sum(cfg.work_plan())}      # 文の中で使える設定
        base = {**self._cfg, "name": view.name, "mates": view.mates, "once": cfg.kills_per_day == 1}
        self.areas = "、".join(f"{a}（{'・'.join(ps)}）" for a, ps in view.village.areas.items())
        clock = lambda m: f"{m // 60}:{m % 60:02d}"     # noqa: E731
        base |= {"areas": self.areas, "bands": "、".join(f"{n}（{clock(a)}〜{clock(b)}）" for n, a, b in BANDS)}
        base["rules"] = prompts.render("rules", {**base, "map": describe_map(view.village, cfg.speed, cfg.day_bell)})
        self.system = prompts.render("wolf" if view.is_wolf else "villager", base)
        self._job: Optional[Future] = None
        self._head: dict[str, Any] = {}        # 今の呼び出しの見出し（llm.jsonl の行になる）
        self._plan: Optional[Plan] = None
        self._say = ""
        self._day = 0
        self._sign: Any = None                 # 前に聞いたときの、周りの様子（変わったら聞き直す）
        self._thought = -10**9                 # 前に聞いた tick
        self._past: list[str] = []             # 出た寄り合いの記録
        self._ask: Optional["Ask"] = None
        self._no = 0
        self._system_logged = False
        self.pilot = Pilot(view)
        self._crow_day = 0
        self._caw: Optional[tuple[str, str]] = None        # カラスのとき：今日鳴くと決めた (方面, 時間帯)

    def info(self) -> dict[str, Any]:
        s = self.client.s
        return {"kind": self.kind, "model": self.model, "base_url": s.base_url, "effort": s.effort, "temperature": s.temperature, "prompts": self.prompts.hashes}

    def log_to(self, folder: Path) -> None:
        self.log = folder / "llm.jsonl"

    def usage(self) -> dict[str, int]:
        return dict(self.count)

    # ── 聞く（別のスレッドで動く。ここでは View を見ない） ──
    def _start(self, what: str, user: str, check: Callable[[dict], Any], fallback: Any) -> None:
        """check: 返事の JSON を答えに直す（おかしければ ValueError）"""
        self._no += 1
        head = self._head = {"no": self._no, "tick": self.view.tick, "day": self.view.day, "clock": self.view.clock, "kind": what, "model": self.model}
        self._job = self.client.pool.submit(self._call, head, user, check, fallback)

    def _call(self, head: dict, user: str, check: Callable[[dict], Any], fallback: Any) -> Any:
        messages = [{"role": "system", "content": self.system}, {"role": "user", "content": user}]
        for turn in (1, 2):
            row = {"turn": turn, "user": messages[-1]["content"]}
            if not self._system_logged:
                self._system_logged, row["system"] = True, self.system
            try:
                got = self.client.chat(self.model, messages)
            except LlmError as e:
                if self.client.fatal:
                    self._write(head, {**row, "error": str(e)})
                    raise
                return self._failed(head, row, str(e), fallback)
            u = got["usage"]
            self.count["llm_calls"] += 1
            self.count["llm_prompt_tokens"] += u.get("prompt_tokens") or 0
            self.count["llm_completion_tokens"] += u.get("completion_tokens") or 0
            row |= {"reply": got["text"], "ms": got["ms"], "tries": got["tries"], "usage": u}
            try:
                data = parse_json(got["text"])
                answer = check(data)
            except ValueError as e:
                if turn == 2:
                    return self._failed(head, row, str(e), fallback)
                self._write(head, {**row, "error": str(e)})
                messages += [{"role": "assistant", "content": got["text"]}, {"role": "user", "content": f"返事を読めなかった：{e}。求めた形の JSON だけを、もう一度書く。"}]
                continue
            self._write(head, row)
            return answer
        raise AssertionError

    def _failed(self, head: dict, row: dict, why: str, fallback: Any) -> Any:
        self.count["llm_failures"] += 1
        self._write(head, {**row, "error": why, "fallback": True})
        if isinstance(fallback, (Speech, Proposal)):
            fallback.private["llm_error"] = why
        elif isinstance(fallback, Report):
            fallback.speech.private["llm_error"] = why
        return fallback

    def _write(self, head: dict, row: dict) -> None:
        row = {**head, **row}
        if self.log:
            with open(self.log, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def ready(self) -> bool:
        return self._job is None or self._job.done()

    def _result(self) -> tuple[bool, Any]:
        if self._job is None or not self._job.done():
            return False, None
        job, self._job = self._job, None
        return True, job.result()              # LlmError は、ここで試合を止める

    # ── 支度の時間 ──
    def act(self) -> Command:
        v = self.view
        if v.me.crow:
            return self._crow()
        if v.day != self._day:
            self._day, self._plan, self._sign = v.day, None, None
            self.walker.stop()
        ok, got = self._result()
        if ok and isinstance(got, tuple):
            self._plan, self._say = Plan(got[0], got[1], v.tick, v.tick), got[2]
            self.walker.stop()
        if self._job is None and self._should_think():
            self._think()
        cmd = self._carry_out() if self._plan else Command()
        cmd.say, self._say = self._say, ""
        return cmd

    def _crow(self) -> Command:
        """カラス：LLM が決めるのは、今日どこで鳴くかだけ（1 日 1 回聞く）。飛ぶことと支度は Pilot が受け持つ"""
        v = self.view
        if self._crow_day != v.day:
            self._crow_day, self._caw = v.day, None
            if self._job is not None:
                self._discard()
            bands = bands_left(v)
            if v.can_caw and bands:
                self._ask_caw(bands)
        ok, got = self._result()
        if ok:
            self._caw = got
        if self._caw and v.can_caw and (cmd := self.pilot.caw_at(*self._caw)):
            return cmd
        return self.pilot.chore()

    def _ask_caw(self, bands: list[str]) -> None:
        v = self.view
        user = self.prompts.render("mimic" if v.is_wolf else "crow", {
            "name": v.name, "mates": [n for n in v.mates if n in v.known_alive], "day": v.day, "clock": v.clock, "seconds_left": round(v.seconds_left),
            "record": v.memory.log(), "meetings": self._meetings(), "areas": self.areas, "bands": "、".join(bands)})

        def check(data: dict) -> Optional[tuple[str, str]]:
            area, band = str(data.get("area") or "").strip(), str(data.get("band") or "").strip()
            if not area:
                return None
            if area not in v.village.areas or band not in bands:
                raise ValueError(f"「{area}・{band}」は選べない。方面は {'、'.join(v.village.areas)}、時間帯は {'、'.join(bands)} から選ぶ")
            return area, band

        self._start("mimic" if v.is_wolf else "crow", user, check, None)

    def _signs(self) -> tuple:
        """聞き直すきっかけになるもの"""
        v, me = self.view, self.view.me
        heard = sum(e["kind"] == "heard" for e in v.memory.entries)
        alarm = (tuple(sorted(b.id for b in v.beasts)), tuple(sorted(c.name for c in v.bodies)), tuple(sorted(p.name for p in v.people if p.changing)), len(me.evidence))
        if not v.is_wolf:
            return heard, alarm
        hungry = v.hungry
        return heard, alarm, me.form, hungry, me.fed, tuple(sorted(p.name for p in v.people)) if hungry else ()

    def _should_think(self) -> bool:
        v = self.view
        if v.me.form in ("to_beast", "to_human"):
            return False
        if self._plan is None:
            return True
        since = v.tick - self._thought
        if since > RETHINK_SECONDS * TPS and self._plan.do not in ("ring", "attack"):
            return not v.me.work
        return since > TPS and self._signs() != self._sign

    def _think(self) -> None:
        v = self.view
        self._sign, self._thought = self._signs(), v.tick
        options = self._options()
        rows = [f'- do: "{d}"' + (f', target: "{t}"' if t else "") + f" … {text}" for d, t, text in options]
        user = self.prompts.render("act", {
            **self._cfg, "day": v.day, "clock": v.clock, "seconds_left": round(v.seconds_left), "record": v.memory.log() or "（まだない）",
            "meetings": self._meetings(), "now": self._now(), "chores": self._chores(), "options": "\n".join(rows)})
        known = {(d, t) for d, t, _ in options}
        nearest = next(((d, t, "") for d, t, _ in options if d == "chore"), ("wait", "", ""))
        limit = v.cfg.talk_max_chars if v.cfg.field_talk else 0

        def check(data: dict) -> tuple[str, str, str]:
            do, target = str(data.get("do") or "").strip(), str(data.get("target") or "").strip()
            if (do, target) not in known:
                same = [t for d, t in known if d == do]
                if len(same) != 1:
                    raise ValueError(f"do と target の組「{do}・{target}」は一覧にない")
                target = same[0]
            return do, target, str(data.get("say") or "")[:limit]

        self._start("act", user, check, nearest)

    def _options(self) -> list[tuple[str, str, str]]:
        """今できること：(do, target, 説明)"""
        v, me, cfg = self.view, self.view.me, self.view.cfg
        sec = lambda x, y: f"約{v.village.distance(me.x, me.y, x, y) / cfg.speed:.0f}秒"      # noqa: E731
        out: list[tuple[str, str, str]] = []
        people = v.people
        if me.form == "human":
            if me.carry:
                s = v.village.stations[me.carry.kind.dst]
                out.append(("chore", me.carry.kind.item, f"持っている{me.carry.kind.item}を{s.place}の{s.label}に納める（{sec(s.x, s.y)}）"))
                if cfg.shared_work:
                    out.append(("discard", "", f"持っている{me.carry.kind.item}を、ここで破棄する"))
            elif cfg.shared_work:
                out += self._shared_options(sec)
            else:
                todo = [(v.village.distance(me.x, me.y, s.x, s.y), c, s) for c in me.chores if c.stage == "todo" for s in [v.village.stations[c.kind.src]]]
                for _, c, s in sorted(todo, key=lambda x: x[0]):
                    t = v.village.stations[c.kind.dst]
                    out.append(("chore", c.kind.item, f"{s.place}の{s.label}で{c.kind.item}を用意し（{sec(s.x, s.y)}）、{t.place}の{t.label}に納める" + ("。ふりだけ" if c.fake else "")))
            if me.evidence and cfg.day_bell:
                b = min(v.village.bells, key=lambda b: v.village.distance(me.x, me.y, b.x, b.y))
                out.append(("ring", "", f"いちばん近い鐘（{b.place}、{sec(b.x, b.y)}）を鳴らして、全員を集める"))
        if v.is_wolf and not cfg.beast_form:
            if v.hungry:
                out += [("attack", p.name, f"{p.name}に近づいて襲う（{p.dist:.1f} ユニット先）") for p in people if p.name not in v.mates]
        elif v.is_wolf:
            prey = [p for p in people if p.name not in v.mates]
            if me.form == "beast" and not me.fed:
                out += [("attack", p.name, f"{p.name}を追いかけて襲う（{p.dist:.1f} ユニット先）") for p in prey]
            elif v.hungry:
                out += [("attack", p.name, f"いま狼に変わって、{p.name}を追いかけて襲う（{p.dist:.1f} ユニット先）") for p in prey]
                out.append(("change", "", "狼に変わる"))
            if me.form == "beast":
                out.append(("change", "", "人に戻る"))
        out += [("follow", p.name, f"{p.name}についていく（{FOLLOW_SECONDS} 秒まで）") for p in people]
        out += [("go", p, f"{p}へ行く（{sec(*v.village.center(p))}）") for p in v.village.places if p != v.place]
        out.append(("wait", "", f"その場で {WAIT_SECONDS} 秒、様子を見る"))
        return out

    def _shared_options(self, sec: Callable[[float, float], str]) -> list[tuple[str, str, str]]:
        """村全体の仕事：残っている自分の分担。終わっていれば、手伝える品"""
        v, me, st = self.view, self.view.me, self.view.village.stations
        far = lambda x: v.village.distance(me.x, me.y, st[CHORES[x].src].x, st[CHORES[x].src].y)      # noqa: E731
        way = lambda x: (f"{st[CHORES[x].src].place}の{st[CHORES[x].src].label}で{x}を用意し（{sec(st[CHORES[x].src].x, st[CHORES[x].src].y)}）、"      # noqa: E731
                         f"{st[CHORES[x].dst].place}の{st[CHORES[x].dst].label}に納める")
        mine = Counter(c.kind.item for c in me.chores if c.stage == "todo")
        if mine:
            return [("chore", x, way(x) + (f"（分担はあと {mine[x]} つ）" if mine[x] > 1 else "")) for x in sorted(mine, key=far)]
        out = []
        for x in sorted(v.helpable(), key=far):
            n = v.known_left(x)
            out.append(("chore", x, "手伝い：" + way(x) + (f"（前に見たときは、あと {n} つ残っていた）" if n else "（残っているかは、行ってみないと分からない）")))
        return out

    def _now(self) -> str:
        v, me = self.view, self.view.me
        rows = [f"- {v.place}にいる。" + (f"手に{me.carry.kind.item}を持っている" if me.carry else "手には何も持っていない")]
        if v.is_wolf and not v.cfg.beast_form:
            rows.append("- いつでも襲える" if v.hungry else f"- 襲えるようになるまで、あと {me.cooldown / TPS:.0f} 秒" if v.kills_left else "- 今日はもう襲ったので、明日の朝まで襲えない")
        elif v.is_wolf:
            rows.append(f"- 狼の姿でいる（あと {me.form_left / TPS:.0f} 秒で人に戻る）" + ("。もう襲ったので、次に狼になるまで襲えない" if me.fed else "") if me.form == "beast" else
                        "- 人の姿でいる。" + (f"狼になれるまで、あと {me.cooldown / TPS:.0f} 秒" if me.cooldown else "いつでも狼になれる"))
        for p in v.people:
            what = [f"{p.carrying}を持っている"] if p.carrying else []
            what += [f"{p.working}で作業している"] if p.working else []
            what += ["狼に姿を変えている最中"] if p.changing == "to_beast" else ["狼から人に戻る最中"] if p.changing else []
            what += [f"{direction(math.cos(p.angle), math.sin(p.angle))}へ歩いている"] if p.moving else []
            rows.append(f"- {p.name}{'（仲間）' if p.name in v.mates else ''}が{direction(p.x - me.x, p.y - me.y)}に {p.dist:.1f} ユニットの所（{p.place}）にいる。{'。'.join(what)}")
        rows += [f"- 狼{f'（{b.name}）' if b.name else ''}が{direction(b.x - me.x, b.y - me.y)}に {b.dist:.1f} ユニットの所（{b.place}）にいる" for b in v.beasts]
        rows += [f"- {c.name}の亡骸が{c.place}にある" for c in v.bodies]
        if not (v.people or v.beasts):
            rows.append("- 近くには誰も見えない")
        if me.evidence and v.cfg.day_bell:
            rows.append("- 亡骸か、人が襲われるところを見たので、鐘を鳴らせる" if not v.cfg.beast_form else "- 亡骸か狼を見たので、鐘を鳴らせる")
        return "\n".join(rows)

    def _chores(self) -> str:
        v = self.view
        if v.cfg.shared_work:
            return self._shared_chores()
        state = {"todo": "まだ", "carrying": "用意して、運んでいる途中", "done": "済み"}
        rows = []
        for c in v.me.chores:
            a, b = v.village.stations[c.kind.src], v.village.stations[c.kind.dst]
            rows.append(f"- {c.kind.item}：{a.place}の{a.label} → {b.place}の{b.label}（{state[c.stage]}）" + (f"。{c.inherited_from}から引き継いだ" if c.inherited_from else ""))
        done, total = v.last_progress
        return "\n".join(rows + [f"村全体の支度は、前の寄り合いの時点で {total} のうち {done} が済んでいた" if done else f"村全体の支度は {total} ある"]) + ("\n（あなたの支度は、どれもふり）" if v.is_wolf else "")

    def _shared_chores(self) -> str:
        v = self.view
        state = {"todo": "まだ", "carrying": "用意して、運んでいる途中", "done": "納めた", "filled": "ほかの人が納めて、必要な数がそろった"}
        mine = [f"- {c.kind.item}（{state[c.stage]}）" for c in v.me.chores] or ["- 分担はない"]
        if v.can_help:
            mine.append("自分の分担は終わっているので、誰の分でも運べる")
        done, total = v.last_progress
        return "\n".join([*mine, f"今日のリスト：{tally(v.today)}", f"今日の分担：{sheet(v.allotment)}",
                          f"村の仕事は、全部で {total} のうち、前の日没の時点で {done} が済んでいた" if done else f"村の仕事は、全部で {total} ある"])

    def _today_rows(self) -> str:
        st = self.view.village.stations
        return "\n".join(f"- {x}：{n}、{st[CHORES[x].src].place} → {st[CHORES[x].dst].place}" for x, n in self.view.today.items())

    # ── 決めた行動を進める ──
    def _walk(self, act: str = "") -> Command:
        me, cfg = self.view.me, self.view.cfg
        mx, my = self.walker.step(me.x, me.y, cfg.beast_speed if me.form == "beast" else cfg.speed)
        return Command(mx, my, act)

    def _carry_out(self) -> Command:
        p, v, me = self._plan, self.view, self.view.me
        if me.form in ("to_beast", "to_human") or me.stun > 0:
            return Command()
        cmd = getattr(self, f"_do_{p.do}")(p, v, me)
        if cmd is None:                         # 終わった
            self._plan = None
            return Command()
        return cmd

    def _do_discard(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        return Command(act="discard") if me.carry else None

    def _shared_chore(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        """品を 1 つ取りに行って、納めるまで。そろって手から消えたり、もう残っていなかったりしたら終わり"""
        x, st = p.target, v.village.stations
        if me.form != "human":
            return None
        if me.carry:
            if me.carry.kind.item != x:
                return None
            p.lost = -1
        elif p.lost < 0:
            return None
        if me.work:
            return Command()
        if v.doable(x):
            return Command(act="work", target=x)
        mine = any(c.kind.item == x and c.stage == "todo" for c in me.chores)
        if not me.carry and (v.known_left(x) == 0 or not (mine or v.can_help)):
            return None
        s = st[CHORES[x].dst if me.carry else CHORES[x].src]
        self.walker.go(*v.village.beside(s, me.x, me.y))
        return self._walk()

    def _do_chore(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        if v.cfg.shared_work:
            return self._shared_chore(p, v, me)
        c: Optional[Chore] = me.carry or next((c for c in me.chores if c.kind.item == p.target and c.stage == "todo"), None)
        if me.form != "human" or c is None or c.kind.item != p.target or (c.stage == "todo" and p.lost < 0):
            return None
        if c.stage == "carrying":
            p.lost = -1                         # 納めたら終わり（人狼のふりの支度は、納めると一覧が最初に戻ることがある）
        if me.work:
            return Command()
        if v.doable(c.id if c.stage == "todo" else ""):
            return Command(act="work", target=c.id)
        s = v.village.stations[c.kind.dst if c.stage == "carrying" else c.kind.src]
        self.walker.go(*v.village.beside(s, me.x, me.y))
        return self._walk()

    def _do_go(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        if p.target not in v.village.places:
            return None
        x, y = v.village.center(p.target)
        if v.tick == p.tick or self.walker.goal is None and math.hypot(x - me.x, y - me.y) > 1:
            self.walker.go(x, y)
        return None if self.walker.arrived(me.x, me.y, 0.8) else self._walk()

    def _do_follow(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        q = next((q for q in v.people if q.name == p.target), None)
        if q:
            p.lost = v.tick
            if q.dist < 1.6:
                self.walker.stop()
                return Command() if v.tick - p.tick < FOLLOW_SECONDS * TPS else None
            self.walker.go(q.x, q.y)
        if v.tick - p.tick >= FOLLOW_SECONDS * TPS or v.tick - p.lost > 2 * TPS:
            return None
        return self._walk()

    def _do_wait(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        return Command() if v.tick - p.tick < WAIT_SECONDS * TPS else None

    def _do_ring(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        if not me.evidence or me.form != "human":
            return None
        if v.bell_near():
            return Command(act="" if me.work else "ring")
        if self.walker.goal is None:
            b = min(v.village.bells, key=lambda b: v.village.distance(me.x, me.y, b.x, b.y))
            self.walker.go(*v.village.beside(b, me.x, me.y))
        return self._walk()

    def _do_change(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        if v.tick - p.tick > 2 or not v.is_wolf or (me.form == "human" and me.cooldown > 0):
            return None
        return Command(act="change")

    def _do_attack(self, p: Plan, v: View, me: Any) -> Optional[Command]:
        if not v.is_wolf or me.fed:
            return None
        if not v.cfg.beast_form:
            if not v.hungry or v.tick - p.tick > CHASE_SECONDS * TPS:      # 襲い終わったか、追いつけなかった
                return None
        elif me.form == "human":
            if not v.hungry or p.lost < 0:      # 狼の時間が尽きた
                return None
            p.lost = v.tick + round(v.cfg.change_seconds * TPS)
            return Command(act="change")
        q = next((q for q in v.people if q.name == p.target), None)
        if q:
            p.lost = v.tick
            self.walker.go(q.x, q.y)
        elif v.tick - p.lost > 3 * TPS:
            return None
        return self._walk("attack" if v.prey() == p.target else "")

    # ── 寄り合い ──
    def _meetings(self) -> str:
        return "\n".join(self._past) or "（まだない）"

    def _ask_plan(self, ask: "Ask", c: "Council") -> None:
        """朝の相談：分担の案を出す・案に投票する"""
        v, limit = self.view, self.view.cfg.speech_max_chars
        values = {**self._cfg, "name": v.name, "day": v.day, "record": v.memory.log(), "meetings": self._meetings(), "today": self._today_rows(), "max_chars": limit}
        if ask.kind == "plan":
            draft = c.draft

            def plan(data: dict) -> Proposal:
                moves = data.get("moves") or []
                apply_moves(draft, moves, strict=True)      # 動かせない指定なら、わけを付けて聞き直す
                return Proposal(moves, str(data.get("say") or "")[:limit], {"think": str(data.get("think") or "")})

            rows = "\n".join(f"- {n}：{tally(items)}" for n, items in draft.items())
            return self._start("plan", self.prompts.render("plan", {**values, "draft": rows}), plan, Proposal())

        def plan_vote(data: dict) -> str:
            name = str(data.get("vote") or "").strip().removesuffix("の案")
            if name in ("", ABSTAIN):
                return ""
            if name not in ask.options:
                raise ValueError(f"「{name}」には入れられない。選べるのは {'、'.join(n for n in ask.options if n)} か {ABSTAIN}")
            return name

        cards = []
        for k in c.cards if ask.kind == "plan_vote" else [c.card(t) for t in c.tied]:
            says = "".join(f"「{t}」" for t in k.says.values() if t)
            cards.append(f"■ {'と'.join(k.authors) + 'の案' if k.authors else DRAFT}{says}" + (f"\n　初期案から変えたところ：{moves_text(k.moves)}" if k.moves else "") + f"\n　分担：{sheet(k.table)}")
        self._start(ask.kind, self.prompts.render("plan_vote", {
            **values, "plans": "\n".join(cards), "runoff": ask.kind == "runoff", "votes": ballot_text(c.ballots[-1]) if c.ballots else "",
            "stage": "決選投票" if ask.kind == "runoff" else "分担の案の投票", "choices": [n for n in ask.options if n]}), plan_vote, "")

    def _ask_report(self) -> None:
        """日没の申告。本当に納めた数は、必ず本人に見せる（違いが、思い違いなのかを分けるため）"""
        v, limit = self.view, self.view.cfg.speech_max_chars
        today, actual = v.today, v.carried_today

        def report(data: dict) -> Report:
            did = data.get("did")
            if not isinstance(did, dict):
                raise ValueError("did がない（品の名前と数を {} の形で書く）")
            out = {}
            for x, n in did.items():
                if x not in today:
                    raise ValueError(f"「{x}」は今日のリストにない。書けるのは {'、'.join(today)}")
                if isinstance(n, bool) or not isinstance(n, (int, float)) or n != int(n) or not 0 <= n <= today[x]:
                    raise ValueError(f"{x} の数は 0〜{today[x]} の整数で書く")
                out[x] = int(n)
            return Report({x: n for x, n in out.items() if n}, Speech(str(data.get("say") or ""), private={"think": str(data.get("think") or "")}))

        self._start("report", self.prompts.render("report", {
            **self._cfg, "name": v.name, "day": v.day, "record": v.memory.log(), "meetings": self._meetings(), "max_chars": limit,
            "today": tally(today), "allotted": tally(v.allotment.get(v.name, [])), "actual": tally(actual)}), report, Report())

    def ask(self, ask: "Ask", meeting: "Meeting") -> None:
        self._ask = ask
        v, limit = self.view, self.view.cfg.speech_max_chars
        if self._job is not None:               # 支度の時間に聞いたままの返事は、もう使わない
            self._discard()
        if ask.kind in ("plan", "plan_vote", "runoff"):
            return self._ask_plan(ask, meeting)
        if ask.kind == "report":
            return self._ask_report()
        text = meeting.transcript().rstrip().split("\n")
        said = "\n".join(text[1 + len(meeting.facts()):]) or "（まだ誰も話していない）"
        values = {**self._cfg, "header": meeting.header(), "facts": "\n".join(f"- {f}" for f in meeting.facts()), "record": v.memory.log(),
                  "meetings": self._meetings(), "transcript": said, "max_chars": limit, "stage": STAGE_JA.get(ask.kind, ""),
                  "choices": [n for n in ask.options if n], "asker": ask.question.who if ask.question else "", "question": ask.question.text if ask.question else ""}
        others = [n for n in meeting.alive if n != v.name]

        def speech(data: dict) -> Speech:
            if not isinstance(data.get("say"), str):
                raise ValueError("say がない")
            to = str(data.get("to") or "").strip()
            return Speech(data["say"], to=to if ask.kind == "discuss" and to in others else "", private={"think": str(data.get("think") or "")})

        def vote(data: dict) -> str:
            name = str(data.get("vote") or "").strip()
            if name in ("", ABSTAIN):
                return ""
            if name not in ask.options:
                raise ValueError(f"「{name}」は選べない。選べるのは {'、'.join(n for n in ask.options if n)} か {ABSTAIN}")
            return name

        if ask.is_vote:
            self._start(ask.kind, self.prompts.render("vote", values), vote, "")
        else:
            self._start(ask.kind, self.prompts.render(ask.kind, values), speech, Speech())

    def poll(self) -> tuple[bool, "Answer"]:
        return self._result()

    def on_council_end(self, council: "Council") -> None:
        self._past.append(council.transcript().rstrip())

    def on_meeting_end(self, meeting: "Meeting") -> None:
        self._past.append(meeting.transcript().rstrip())

    def overhear(self, meeting: "Meeting") -> None:
        self._past.append(meeting.transcript().rstrip())

    def close(self) -> None:
        if self._job is not None:
            self._discard()

    def _discard(self) -> None:
        """返事を待たずに捨てる。もう送ったあとなら、llm.jsonl の行に印が付く"""
        self._head["unused"] = True
        self._job.cancel()
        self._job = None


class LlmFactory:
    """--llm の指定から操作役を作る。LLM に任せない人には None を返す（session.py が規則ボットを置く）"""

    def __init__(self, spec: str, settings: LlmSettings):
        self.spec = spec
        self.names = {x.strip() for x in spec.split(",") if x.strip()}
        self.settings = settings
        self.client = Client(settings)
        self.prompts = Prompts(settings.prompts)

    @property
    def label(self) -> str:
        who = {"all": "", "wolves": "人狼は ", "villagers": "村人は "}.get(self.spec, f"{'・'.join(sorted(self.names))}は ")
        s = self.settings
        model = s.model
        if s.wolf_model and self.spec != "villagers":
            model = s.wolf_model if self.spec == "wolves" else f"{s.model}、人狼なら {s.wolf_model}"
        return f"{who}LLM（{model}）" + ("" if self.spec == "all" else "、ほかはボット")

    def picks(self, view: View) -> bool:
        return self.spec == "all" or self.spec == ("wolves" if view.is_wolf else "villagers") or view.name in self.names

    def __call__(self, view: View) -> Optional[Llm]:
        if not self.picks(view):
            return None
        s = self.settings
        return Llm(view, self.client, self.prompts, s.wolf_model if view.is_wolf and s.wolf_model else s.model)


def llm_factory(spec: str, settings: LlmSettings) -> LlmFactory:
    from ..game import NAMES
    odd = {x.strip() for x in spec.split(",")} - set(NAMES)
    if spec not in ("all", "wolves", "villagers") and odd:
        raise ValueError(f"--llm に使えるのは none / all / wolves / villagers か名前（{'、'.join(NAMES)}）。分からないもの：{'、'.join(sorted(odd))}")
    return LlmFactory(spec, settings)
