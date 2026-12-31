"""試合の設定。

どの値も実験の条件として変えられる。既定の値は docs/fuyugomori.md の「設定」にまとめてある。
JSON ファイルで一部だけ書き換えて渡せる（--config 条件.json、または --set day_seconds=90）。
"""

from __future__ import annotations

import dataclasses
import json
import typing
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

TPS = 20             # 1 秒 = 20 tick（MineAmongUs の記録と同じ刻み）
DT = 1.0 / TPS


@dataclass
class Config:
    # ── 人数 ──
    players: int = 8
    wolves: int = 2

    # ── 体と歩き（1 ユニット = キャラの全長 = マップの 1 マス） ──
    body_radius: float = 0.3
    speed: float = 3.0                 # 歩く速さ（ユニット／秒）

    # ── 視野（壁・木・背の高い物にさえぎられた所は見えない） ──
    sight_villager: float = 5.0
    sight_wolf: float = 8.0

    # ── 1 日 ──
    day_seconds: float = 100.0         # 朝 8 時から日没 16 時までの、実際の長さ（秒）
    max_days: int = 10                 # この日の寄り合いが終わっても決まらなければ「打ち切り」（勝者なし）

    # ── 村の仕事（ver2：村全体で分け合う。shared_work を False にすると、下の「支度」を使う ver1 の決まりになる） ──
    shared_work: bool = True           # 村全体の仕事を、毎朝その日の分だけ出して分け合う
    work_by_day: tuple[int, ...] = (18, 14, 10)   # 日ごとに出す仕事の数（8 人のとき。人数が違えば比例させる）。そのあとの日は、残りだけ
    plan: bool = True                  # 朝に分担の案を出し合って投票する。False なら、くじで配った分担をそのまま使う
    report: bool = True                # 日没に、運んだ数を全員が同時に申告する。False なら、1 人ずつ証言する

    # ── 支度（タスク） ──
    chores: int = 7                    # 村人 1 人あたりの支度の数（shared_work が False のとき）
    pick_seconds: float = 4.0          # 品を用意するのにかかる時間
    drop_seconds: float = 3.0          # 品を納めるのにかかる時間
    inherit_chores: bool = True        # crows が False のとき：欠けた村人の残りの支度を、次の朝に生きている村人へ分ける。False なら消える
    ledger: bool = True                # 寄り合いで、前の寄り合いのあとに納められた品の数を読み上げる（人狼が納めた品は数に入らない）

    # ── 人狼（人の姿のまま襲う。襲うところを見た人には、誰がやったか分かる） ──
    kills_per_day: int = 1             # 人狼 1 人が 1 日に襲える数。0 なら制限なし（cooldown_seconds だけで決まる）
    attack_range: float = 1.2
    feed_seconds: float = 0.4          # 襲ったあと動けない時間
    cooldown_seconds: float = 40.0     # 襲ってから、次に襲えるまで（同じ日に 2 人目を襲えるときだけ効く）
    first_cooldown_seconds: float = 12.0   # 朝になってから、襲えるようになるまで

    # ── 人狼：狼に変わってから襲うルール（beast_form を true にしたときだけ使う） ──
    beast_form: bool = False           # 狼の姿に変わってからでないと襲えない
    change_seconds: float = 1.0        # 狼になる・人に戻るのにかかる時間（この間は動けず、見た人には誰だか分かる）
    beast_seconds: float = 9.0         # 狼の姿でいられる時間
    beast_speed: float = 3.9           # 狼の姿のときの速さ
    beast_anonymous: bool = True       # 狼の姿を見ても誰だか分からない。False なら名前まで分かる

    # ── 死んだあと ──
    crows: bool = True                 # 死んだ人・追放された人はカラスになって村に残る。村人のカラスは、自分の残りの支度を続ける。False なら見ているだけ
    crow_speed: float = 2.4            # 飛ぶ速さ。壁や木を越えてまっすぐ飛べるぶん、歩くより遅い（支度の進み方を、生きているときとほぼ同じにする）
    # 鳴く・鳴きまねは、LLM の嘘のほかに読み取るものが増えるので、実験では使わない（遊ぶときや、比べるときの条件として残してある）
    crow_caw: bool = False             # 最初に死んだ村人のカラスは、1 日 1 回鳴ける。鳴いた方面と時間帯が、日没の寄り合いで読み上げられる
    caw_same_day: bool = False         # 死んだその日から鳴ける。False なら、次の朝から
    crow_mimic: bool = False           # crow_caw のとき：追放された人狼は、1 試合に 1 回だけ鳴きまねができる。その日は、本物の代わりに鳴きまねが読み上げられる

    # ── 手がかり ──
    pawprints: bool = True             # 襲ったあとしばらく、雪の上に狼の足跡が残る（beast_form なら、狼の姿で歩いたとき）
    trail_seconds: float = 8.0         # 襲ったあと、足跡が狼のものになっている時間
    trail_delay_seconds: float = 4.0   # 足跡が狼のものだと見て分かるようになるまで（歩いている本人が、その場でばれないように）
    pawprint_seconds: float = 60.0     # 足跡が消えるまで
    footprint_seconds: float = 14.0    # 人の足跡（画面に出るだけで、記録には書かない）
    autopsy: bool = True               # 亡骸を見つけた人は、亡くなったおよその時刻が分かる

    # ── 寄り合いを開く時 ──
    day_bell: bool = False             # 亡骸か襲うところを見た人が、昼に鐘を鳴らして寄り合いを開ける。False なら、日没の 1 日 1 回だけ
    ring_seconds: float = 1.5          # 鐘を鳴らすのにかかる時間（day_bell のときだけ使う）

    # ── 立ち話 ──
    field_talk: bool = True            # 支度の時間にも話せる
    hearing: float = 5.0               # 声が届く距離（さえぎる物は関係ない）
    talk_max_chars: int = 60

    # ── 寄り合い（会議） ──
    discussion_rounds: int = 2         # 議論で全員に番が回る回数の上限（全員が見送ったら終わる）
    defense: bool = True               # 指名を集めた人に弁明させてから、決選の投票をする。False なら最初の投票で決める
    max_accused: int = 3               # 決選に残る人数の上限（これより多く並んだら、誰も追放しない）
    reveal_votes: bool = True          # 誰が誰に入れたかを公開する
    reveal_role: bool = True           # 追放した人が人狼だったかを知らせる
    announce_body_place: bool = False  # 亡骸の場所を全員に知らせる。False なら、見つけた人の口からしか伝わらない
    speech_max_chars: int = 200

    # ── 人間がいる試合の待ち時間（秒）。ヘッドレスでは使わない ──
    human_speak_seconds: float = 75.0
    human_vote_seconds: float = 45.0
    human_plan_seconds: float = 60.0   # 朝 1：案を作る
    human_plan_vote_seconds: float = 40.0   # 朝 2：案に投票する
    human_runoff_seconds: float = 20.0      # 朝 2：同数のときの決選投票
    human_report_seconds: float = 40.0      # 日没 1：申告する

    @property
    def day_ticks(self) -> int:
        return round(self.day_seconds * TPS)

    @property
    def planning(self) -> bool:
        return self.shared_work and self.plan

    @property
    def reporting(self) -> bool:
        return self.shared_work and self.report

    def work_plan(self) -> list[int]:
        """日ごとに出す仕事の数（人数に合わせたもの）"""
        return [max(1, round(n * self.players / 8)) if n else 0 for n in self.work_by_day]

    def to_dict(self) -> dict:
        return {**dataclasses.asdict(self), "work_by_day": list(self.work_by_day)}

    def check(self) -> "Config":
        """遊べない設定なら ValueError"""
        if not 3 <= self.players <= 12:
            raise ValueError("players は 3〜12")
        if self.wolves < 1 or self.wolves * 2 >= self.players:
            raise ValueError("wolves は 1 以上で、村人より少なくする（始まった瞬間に人狼が勝ってしまう）")
        if self.day_seconds < 20:
            raise ValueError("day_seconds は 20 以上")
        if self.chores < 1:
            raise ValueError("chores は 1 以上")
        if self.shared_work and (not self.work_by_day or min(self.work_by_day) < 0 or not self.work_by_day[0]):
            raise ValueError("work_by_day は 0 以上の数の並びで、1 日目は 1 以上")
        for f in dataclasses.fields(self):
            v = getattr(self, f.name)
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0:
                raise ValueError(f"{f.name} は 0 以上")
        return self


_TYPES = typing.get_type_hints(Config)


def _coerce(key: str, value: Any) -> Any:
    kind = _TYPES[key]
    if kind == tuple[int, ...]:                       # 「35,25,20」か [35, 25, 20]
        parts = value.split(",") if isinstance(value, str) else [value] if isinstance(value, (int, float)) else list(value)
        return tuple(_int(key, x) for x in parts if str(x).strip())
    if kind is bool:
        if isinstance(value, bool):
            return value
        s = str(value).strip().lower()
        if s in ("1", "true", "yes", "on"):
            return True
        if s in ("0", "false", "no", "off"):
            return False
        raise ValueError(f"{key} は true か false（{value!r}）")
    return _int(key, value) if kind is int else float(value)


def _int(key: str, value: Any) -> int:
    if isinstance(value, float) and not value.is_integer():
        raise ValueError(f"{key} は整数（{value!r}）")
    return int(value)


def make_config(values: Optional[dict] = None, base: Optional[Config] = None) -> Config:
    """dict から設定を作る。知らない名前は間違いとして止める（書き間違えた条件で気づかず回さないため）"""
    cfg = dataclasses.replace(base or Config())
    for k, v in (values or {}).items():
        if k not in _TYPES:
            raise ValueError(f"知らない設定: {k}（ある設定: {', '.join(_TYPES)}）")
        setattr(cfg, k, _coerce(k, v))
    return cfg.check()


def load_config(path: Optional[str | Path] = None, overrides: Optional[list[str]] = None) -> Config:
    """JSON ファイルと「名前=値」の並びから設定を作る"""
    values = json.loads(Path(path).read_text(encoding="utf-8")) if path else {}
    for item in overrides or []:
        if "=" not in item:
            raise ValueError(f"--set は 名前=値 の形（{item!r}）")
        k, v = item.split("=", 1)
        values[k.strip()] = v.strip()
    return make_config(values)
