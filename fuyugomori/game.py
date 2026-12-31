"""ゲームの本体：1 tick ごとに全員の操作を受け取って、村を進める。

- 画面・通信・LLM のことは何も知らない。同じ種と同じ操作なら、必ず同じ試合になる
- 誰が操作しているか（人間・ボット・LLM）も区別しない。全員が同じ Command を出し、同じ決まりで動く
- 起きたことは emit() で events に積む（全員ぶんの正解。record.py が truth.jsonl に書く）
- 本人が知りえたことは memory.py が、本人の視野に入ったものだけから作る
"""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .config import DT, TPS, Config
from .memory import Memory
from .village import REACH, SNOWY, Spot, Village

VILLAGER, WOLF = "villager", "wolf"
ROLE_JA = {VILLAGER: "村人", WOLF: "人狼"}

# 名前は全部 3 文字で、ふつうの単語や互いの一部にならないもの（発言を規則で調べるとき、取り違えないように）
NAMES = ("アキラ", "イツキ", "カエデ", "シオン", "ツバサ", "ナギサ", "ヒナタ", "マコト", "ミナト", "ユズル", "リツカ", "ワカナ")

DAWN_MIN, DUSK_MIN = 8 * 60, 16 * 60
BANDS = (("朝のうち", 8 * 60, 10 * 60 + 40), ("昼ごろ", 10 * 60 + 40, 13 * 60 + 20), ("夕方", 13 * 60 + 20, 16 * 60))      # カラスが鳴いた時間帯


def band_of(minutes: float) -> str:
    return next((n for n, _, end in BANDS if minutes < end), BANDS[-1][0])


@dataclass(frozen=True)
class ChoreKind:
    """支度の種類：src で品を用意して、dst に納める"""
    item: str
    src: str
    dst: str
    pick: str     # 「薪を束ねる」
    drop: str     # 「囲炉裏に積む」


CHORES = {c.item: c for c in (
    ChoreKind("薪", "chop", "hearth", "薪を割って束ねる", "囲炉裏のそばに積む"),
    ChoreKind("炭", "kiln", "coalbin", "炭を窯から出す", "炭置き場に納める"),
    ChoreKind("水", "well", "trough", "井戸で水をくむ", "家畜の水桶に注ぐ"),
    ChoreKind("粉", "millstone", "shelf", "石臼で粉をひく", "食料棚に納める"),
    ChoreKind("干し魚", "net", "shelf", "網から魚を外して束ねる", "食料棚に吊るす"),
    ChoreKind("羊毛", "sheep", "spindle", "羊の毛を刈る", "糸車のそばに納める"),
    ChoreKind("毛布", "loom", "bedding", "織り上がった毛布をたたむ", "寝具棚にしまう"),
    ChoreKind("縄", "ropes", "mooring", "縄をなう", "舟をつなぎ直す"),
    ChoreKind("釘", "anvil", "waterwheel", "釘を打つ", "水車の軸を直す"),
    ChoreKind("薬草", "herbs", "mortar", "雪の下の薬草を摘む", "薬研でひく"),
    ChoreKind("油", "oil", "beacon", "油を汲み分ける", "かがり火の台に注ぐ"),
    ChoreKind("餅", "mochi", "altar", "供え物の餅を包む", "祭壇に供える"),
    ChoreKind("薬箱", "medicine", "bedding", "薬箱に薬を詰める", "寝具棚の隣に備える"),
)}


SRC_LOOK = 2.2            # 品の残りが分かる、置き場所までの距離（ユニット）


@dataclass
class Chore:
    id: str
    kind: ChoreKind
    owner: str
    stage: str = "todo"       # todo → carrying → done。村全体の仕事では、ほかの人が先に納めてそろえば filled
    fake: bool = False        # 人狼の「支度のふり」。帳簿に載らない（ver1 だけ）
    inherited_from: str = ""
    helping: bool = False     # 自分の分担ではない品（手伝い）

    @property
    def over(self) -> bool:
        return self.stage in ("done", "filled")


Table = dict[str, list[str]]      # 分担の表：名前 → 任された品（同じ品が 2 つなら 2 回並ぶ）


def in_order(items: Iterable[str]) -> list[str]:
    """品を、いつも同じ順に並べる"""
    rank = {k: i for i, k in enumerate(CHORES)}
    return sorted(items, key=lambda x: rank[x])


class Stock:
    """村全体の仕事。日ごとに出す品と、今日のリストの残り。残りは、納めたときだけ減る"""

    def __init__(self, amounts: list[int], rng: random.Random):
        self.days = [self._draw(n, rng) for n in amounts]
        self.total = sum(amounts)
        self.today: dict[str, int] = {}        # 今日のリスト（前の日の残りも入っている）
        self.left: dict[str, int] = {}         # そのうち、まだ納められていない数

    @staticmethod
    def _draw(n: int, rng: random.Random) -> dict[str, int]:
        """n 個を、1 種類あたり 3 個くらいになるように品へ割り振る（数を突き合わせられるように、種類を散らしすぎない）"""
        if n == 0:
            return {}
        k = min(len(CHORES), max(1, round(n / 3)))
        kinds = rng.sample(list(CHORES), k)
        out = {x: n // k + (i < n % k) for i, x in enumerate(kinds)}
        for _ in range(k // 2):                # 数がそろいすぎないよう、少しずらす
            a, b = rng.choice(kinds), rng.choice(kinds)
            if a != b and out[a] > 1 and out[b] < 4:
                out[a], out[b] = out[a] - 1, out[b] + 1
        return {x: out[x] for x in in_order(out)}

    def open(self, day: int) -> None:
        """朝：残っている分に、今日の分を足す"""
        rest = Counter(self.left) + Counter(self.days[day - 1] if day <= len(self.days) else {})
        self.today = {x: rest[x] for x in in_order(rest)}
        self.left = dict(self.today)

    def units(self) -> list[str]:
        return [x for x, n in self.today.items() for _ in range(n)]


@dataclass
class Work:
    """台の前での作業（品の用意・納める・鐘を鳴らす）"""
    kind: str                 # pick / drop / ring
    spot: Spot
    need: int                 # かかる tick
    done: int = 0
    chore: Optional[Chore] = None


@dataclass
class Command:
    """1 tick ぶんの操作。mx・my は動く向き（長さ 1 まで）"""
    mx: float = 0.0
    my: float = 0.0
    act: str = ""             # work（作業）・discard（持っている品を破棄する。村全体の仕事のときだけ）・ring（鐘。day_bell のときだけ）・attack（襲う）・change（狼になる／人に戻る。beast_form のときだけ）・caw（カラスが鳴く）
    target: str = ""          # work なら支度の id か品の名前（省略すると、その場でできるもの）
    say: str = ""             # 立ち話
    nudge: bool = False       # 止まる位置の端数を詰めるだけの動き（向きも足跡も変えない。人間の操作だけが使う）


@dataclass
class Player:
    name: str
    role: str
    index: int
    x: float = 0.0
    y: float = 0.0
    angle: float = math.pi / 2
    alive: bool = True
    fate: str = ""                         # killed / exiled
    crow: bool = False                     # 死んだあと、カラスになって村にいる（alive は False のまま）
    fell_day: int = 0                      # 死んだ（追放された）日
    mimicked: bool = False                 # 鳴きまねを、もう使った（追放された人狼）
    chores: list[Chore] = field(default_factory=list)
    carry: Optional[Chore] = None
    work: Optional[Work] = None
    moving: bool = False
    # 人狼だけ（form・form_left・fed・beast_id は、beast_form のときだけ変わる）
    form: str = "human"                    # human / to_beast / beast / to_human
    form_left: int = 0                     # 今の姿の残り tick
    cooldown: int = 0                      # 次に襲える（beast_form なら、狼になれる）までの tick
    kills_today: int = 0
    trail: int = 0                         # この tick まで、雪に残る足跡が狼のものになる
    fed: bool = False                      # この変身でもう襲った
    stun: int = 0
    beast_id: str = ""                     # 狼の姿の間だけの、誰だか分からない番号
    # 目と耳
    seen: "Seen" = None                    # 今見えているもの
    evidence: list[dict] = field(default_factory=list)   # 前の寄り合いのあとに見た亡骸・襲うところ・狼（day_bell なら、あれば鐘を鳴らせる）
    last_print: tuple[float, float] = (0.0, 0.0)
    last_talk: int = -10**9

    @property
    def is_wolf(self) -> bool:
        return self.role == WOLF

    @property
    def human(self) -> bool:
        return self.form == "human"


@dataclass
class Seen:
    """ある人に今見えているもの。people は人の姿（変身の途中も含む）、beasts は狼の姿"""
    people: list[str] = field(default_factory=list)
    beasts: list[str] = field(default_factory=list)     # 名前（見た人に教えてよいかは view が決める）
    bodies: list[str] = field(default_factory=list)
    paws: list["Print"] = field(default_factory=list)
    crows: list[str] = field(default_factory=list)      # ほかのカラス（カラスどうしにだけ見える）


@dataclass
class Body:
    victim: str
    x: float
    y: float
    place: str
    tick: int
    killer: str
    item: str = ""            # 亡くなったとき手に持っていた品


@dataclass
class Print:
    x: float
    y: float
    angle: float
    tick: int
    beast: bool
    shows: int = 0            # 狼の足跡だと見て分かるようになる tick
    who: str = ""             # 残した人（正解。見た人には教えない）


class Game:
    def __init__(self, cfg: Config, village: Optional[Village] = None, names: Optional[list[str]] = None,
                 roles: Optional[dict[str, str]] = None, seed: int = 0):
        self.cfg = cfg.check()
        self.village = village or Village.load()
        self.seed = seed
        self.rng = random.Random(f"game:{seed}")
        names = list(names or self.rng.sample(NAMES, cfg.players))
        if len(names) != cfg.players or len(set(names)) != len(names):
            raise ValueError("names は players と同じ数の、重ならない名前")
        if cfg.players > len(self.village.seats):
            raise ValueError("このマップの席の数より人が多い")
        self.players: dict[str, Player] = {}
        roles = self._deal(names, roles)
        for i, n in enumerate(names):
            self.players[n] = Player(n, roles[n], i, seen=Seen())
        self.tick = 0                 # 支度の時間だけ進む。寄り合いの間は止まる
        self.day = 0
        self.day_start = 0
        self._days: list[tuple[int, int]] = []        # (何日目, その朝の tick)
        self.phase = "ready"          # ready → (plan →) day → meeting → (plan →) day …  → over
        self.winner: Optional[str] = None      # villager / wolf / ""（打ち切り）
        self.win_reason = ""
        self.bodies: list[Body] = []
        self.prints: list[Print] = []
        self.kills: list[dict] = []
        self.events: list[dict] = []           # 起きたことの正解（取り出す側が空にする）
        self.deliveries: list[dict] = []       # 本物の納品（tick, who, item）
        self.known_dead: list[str] = []        # 寄り合いの点呼で全員に知れた死者
        self.caller = ""                       # 鳴く役：最初に死んだ村人
        self.caws: dict[bool, dict] = {}       # 今日の鳴き声（鳴きまねか → 誰が・どこで・いつ）
        self.exiled: dict[str, str] = {}       # 追放された人 → 役職
        self.meeting_no = 0
        self.call: Optional[dict] = None       # 今の寄り合いが開かれたわけ
        self._ledger_from = 0
        self.stock: Optional[Stock] = None     # 村全体の仕事（shared_work のとき）
        self.draft: Table = {}                 # 今朝の初期案（くじで配った分担）
        self.allotment: Table = {}             # 今日の分担（決まったもの）
        if cfg.shared_work:
            self._lots = random.Random(f"work:{seed}")
            self.stock = Stock(cfg.work_plan(), self._lots)
            self._sources = [(x, self.village.stations[c.src]) for x, c in CHORES.items()]
            self.total_chores = self.stock.total
        else:
            self._deal_chores()
            self.total_chores = sum(len(p.chores) for p in self.villagers())
        self.memories = {n: Memory(self, p) for n, p in self.players.items()}

    # ── 配役と支度 ──
    def _deal(self, names: list[str], roles: Optional[dict[str, str]]) -> dict[str, str]:
        """roles で決まっている人はそのまま、残りをくじで決める"""
        roles = dict(roles or {})
        bad = set(roles) - set(names) or set(roles.values()) - {VILLAGER, WOLF}
        if bad:
            raise ValueError(f"配役が正しくない: {bad}")
        rest = [n for n in names if n not in roles]
        need = self.cfg.wolves - sum(r == WOLF for r in roles.values())
        if not 0 <= need <= len(rest):
            raise ValueError("決めた配役と人狼の数が合わない")
        wolves = set(self.rng.sample(rest, need))
        return {n: roles.get(n) or (WOLF if n in wolves else VILLAGER) for n in names}

    def _deal_chores(self) -> None:
        """全員に同じ数の支度を配る。長い道のりばかりの人が出ないよう、何通りか引いて差の小さいものを使う"""
        kinds = list(CHORES.values())
        k = self.cfg.chores

        def cost(items: Iterable[ChoreKind]) -> float:
            return sum(self.haul(c) for c in items)

        def draw() -> dict[str, list[ChoreKind]]:
            out = {}
            for n in self.players:
                pool: list[ChoreKind] = []
                while len(pool) < k:
                    pool += self.rng.sample(kinds, min(len(kinds), k - len(pool)))
                out[n] = pool
            return out

        best = min((draw() for _ in range(40)), key=lambda d: max(map(cost, d.values())) - min(map(cost, d.values())))
        no = 0
        for n, items in best.items():
            p = self.players[n]
            for c in items:
                no += 1
                p.chores.append(Chore(f"c{no}", c, n, fake=p.is_wolf))

    def haul(self, c: ChoreKind) -> float:
        a, b = self.village.stations[c.src], self.village.stations[c.dst]
        return self.village.distance(a.x, a.y, b.x, b.y)

    # ── 人の一覧 ──
    def alive(self) -> list[str]:
        return [n for n, p in self.players.items() if p.alive]

    def villagers(self, alive: bool = False) -> list[Player]:
        return [p for p in self.players.values() if not p.is_wolf and (p.alive or not alive)]

    def wolves(self, alive: bool = False) -> list[Player]:
        return [p for p in self.players.values() if p.is_wolf and (p.alive or not alive)]

    def crows(self) -> list[str]:
        return [n for n, p in self.players.items() if p.crow]

    def active(self) -> list[str]:
        """支度の時間に動ける人（生きている人と、カラス）"""
        return [n for n, p in self.players.items() if p.alive or p.crow]

    def mates(self, name: str) -> list[str]:
        return [p.name for p in self.wolves() if p.name != name] if self.players[name].is_wolf else []

    def publicly_alive(self) -> list[str]:
        """全員が「生きている」と思っている人（寄り合いの点呼のあとに死んだ人は、まだ入っている）"""
        return [n for n in self.players if n not in self.known_dead and n not in self.exiled]

    # ── 時刻 ──
    def day_of(self, tick: int) -> int:
        for d, start in reversed(self._days):
            if tick >= start:
                return d
        return self.day

    def minutes(self, tick: Optional[int] = None) -> float:
        """村の時計で、その日の 0 時から何分か（8:00〜16:00）"""
        tick = self.tick if tick is None else tick
        start = next((s for d, s in reversed(self._days) if tick >= s), self.day_start)
        frac = min(1.0, (tick - start) / self.cfg.day_ticks)
        return DAWN_MIN + (DUSK_MIN - DAWN_MIN) * frac

    def clock(self, tick: Optional[int] = None) -> str:
        m = int(self.minutes(tick))
        return f"{m // 60}:{m % 60:02d}"

    def tick_at(self, day: int, minutes: float) -> int:
        """村の時計の時刻を tick に直す"""
        start = next((s for d, s in self._days if d == day), self.day_start)
        return round(start + (minutes - DAWN_MIN) / (DUSK_MIN - DAWN_MIN) * self.cfg.day_ticks)

    @property
    def seconds_left(self) -> float:
        return max(0.0, (self.day_start + self.cfg.day_ticks - self.tick) * DT)

    # ── 進行 ──
    def emit(self, kind: str, **data) -> dict:
        ev = {"tick": self.tick, "day": self.day, "clock": self.clock() if self.day else "", "kind": kind, **data}
        self.events.append(ev)
        return ev

    def start(self) -> None:
        self.emit("game_start", roles={n: p.role for n, p in self.players.items()}, total_chores=self.total_chores)
        self._dawn()

    def _dawn(self) -> None:
        self.day += 1
        self.day_start = self.tick
        self._days.append((self.day, self.tick))
        self.phase = "day"
        self.call = None
        self.bodies.clear()
        self.prints.clear()
        self._ledger_from = self.tick
        self.caws = {}
        seats = list(self.village.seats)
        self.rng.shuffle(seats)
        for p, (x, y) in zip(self.players.values(), seats):
            p.x, p.y = x, y
            p.last_print = (x, y)
            p.angle = math.pi / 2
            p.work = None
            p.evidence = []
            p.seen = Seen()
            self._be_human(p)
            p.cooldown = round(self.cfg.first_cooldown_seconds * TPS) if p.is_wolf else 0
            p.trail = p.kills_today = 0
        for n in self.crows():                                # カラスは、集会所の屋根から飛び立つ
            p = self.players[n]
            x, y = self.village.center("集会所") if "集会所" in self.village.places else seats[0]
            p.x, p.y, p.angle, p.work, p.seen = x - 3 + p.index % 7, y - 1.5, math.pi / 2, None, Seen()
        handed = self._hand_over() if self.cfg.inherit_chores and not self.cfg.crows and not self.stock else {}
        if self.stock:
            self._open_work()
        self.emit("dawn", alive=self.alive(), handed=handed, **({"work": dict(self.stock.today), "draft": self.draft} if self.stock else {}))
        self._look()
        for n in self.active():
            self.memories[n].on_dawn(handed)
        if self.stock:
            if self.cfg.planning and self.stock.today:
                self.phase = "plan"                           # 分担が決まるまで、時計は止まる（council.py）
            else:
                self.allot(self.draft, "draft")

    # ── 村全体の仕事 ──
    def _open_work(self) -> None:
        """朝：今日のリストを出し、くじで生きている人に 1 個ずつ割り振る（初期案）"""
        self.stock.open(self.day)
        people = self.alive()
        table: Table = {n: [] for n in people}
        for x in self.stock.units():
            table[self._lots.choice(people)].append(x)
        self.draft, self.allotment = table, {}
        for p in self.players.values():
            p.chores, p.carry = [], None

    def allot(self, table: Table, how: str, by: Iterable[str] = ()) -> None:
        """今日の分担を決めて、昼を始める。how は決まり方（vote・runoff・lot・draft）、by は案を出した人"""
        self.allotment = {n: in_order(table.get(n, [])) for n in self.alive()}
        no = 0
        for n, items in self.allotment.items():
            p = self.players[n]
            p.chores = []
            for x in items:
                no += 1
                p.chores.append(Chore(f"d{self.day}-{no}", CHORES[x], n))
        self.phase = "day"
        self.emit("allot", how=how, by=list(by), table=self.allotment)
        for n in self.active():
            self.memories[n].on_allot(how, list(by), self.allotment)

    def can_help(self, p: Player) -> bool:
        """自分の分担が終わっていて、ほかの人の分も運べるか（カラスは、いつでも）"""
        return p.crow or all(c.over for c in p.chores)

    def takeable(self, p: Player, item: str) -> Optional[Chore]:
        """p が今、item を手に取れるなら、その仕事"""
        if not self.stock or self.stock.left.get(item, 0) <= 0:
            return None
        own = next((c for c in p.chores if c.kind.item == item and c.stage == "todo"), None)
        if own or not self.can_help(p):
            return own
        return Chore(f"help-{item}", CHORES[item], p.name, helping=True)

    def left_near(self, p: Player) -> dict[str, int]:
        """置き場所のそばにいるとき、そこで分かる品の残り（今日のリストにあるものだけ）"""
        if not self.stock:
            return {}
        return {x: self.stock.left[x] for x, s in self._sources
                if x in self.stock.left and math.hypot(p.x - s.x, p.y - s.y) <= SRC_LOOK}

    def _filled(self, item: str) -> None:
        """必要な数がそろった：運んでいる途中の品は手から消え、残っていた分担も終わった扱いになる"""
        held, freed = [], []
        for n in self.active():
            p = self.players[n]
            if p.carry and p.carry.kind.item == item or p.work and p.work.chore and p.work.chore.kind.item == item:
                p.carry = p.work = None
                held.append(n)
            rest = [c for c in p.chores if c.kind.item == item and not c.over]
            for c in rest:
                c.stage = "filled"
            if rest and p.alive:
                freed.append(n)
        self.emit("filled", item=item, held=held, freed=freed)
        for n in self.active():
            if n in held or n in freed:
                self.memories[n].on_filled(item, n in held)

    def _discard(self, p: Player) -> None:
        """持っている品を破棄する。残りの数は変わらず、また取りに行ける"""
        if not self.stock or not p.carry:
            return
        c, p.carry, p.work = p.carry, None, None
        if c.stage == "carrying":
            c.stage = "todo"
        saw = self.watchers(p.name) if p.alive else []
        self.emit("discard", who=p.name, item=c.kind.item, place=self.place(p), witnesses=saw, **self._xy(p), **({"crow": True} if p.crow else {}))
        self.memories[p.name].on_discard(p.name, c.kind.item, self.place(p))
        for w in saw:
            self.memories[w].on_discard(p.name, c.kind.item, self.place(p))

    def carried_today(self, name: str) -> dict[str, int]:
        """その人が今日、生きているあいだに納めた数"""
        got = Counter(d["item"] for d in self.deliveries if d["tick"] > self._ledger_from and d["who"] == name and not d["crow"])
        return {x: got[x] for x in in_order(got)}

    def _hand_over(self) -> dict[str, list[str]]:
        """欠けた村人の残りの支度を、残りの少ない人から順に分ける"""
        handed: dict[str, list[str]] = {}
        heirs = self.villagers(alive=True)
        for p in self.villagers():
            if p.alive:
                continue
            for c in [c for c in p.chores if c.stage != "done"]:
                heir = min(heirs, key=lambda q: (sum(x.stage != "done" for x in q.chores), q.index))
                p.chores.remove(c)
                c.stage, c.owner, c.inherited_from = "todo", heir.name, c.inherited_from or p.name
                heir.chores.append(c)
                handed.setdefault(heir.name, []).append(c.kind.item)
        return handed

    def step(self, commands: dict[str, Command]) -> None:
        """支度の時間を 1 tick 進める"""
        if self.phase != "day":
            raise RuntimeError(f"支度の時間ではない（{self.phase}）")
        self.tick += 1
        for n in self.alive():
            self._timers(self.players[n])
        for n in self.alive():
            p = self.players[n]
            if p.alive:                                 # この tick のうちに襲われた人は動けない
                self._act(p, commands.get(n) or Command())
            if self.phase != "day":
                return
        for n in self.crows():
            self._fly(self.players[n], commands.get(n) or Command())
            if self.phase != "day":
                return
        life = {True: round(self.cfg.pawprint_seconds * TPS), False: round(self.cfg.footprint_seconds * TPS)}
        if self.tick % TPS == 0:
            self.prints = [q for q in self.prints if self.tick - q.tick < life[q.beast]]
        self._look()
        for n in self.active():
            self.memories[n].update()
        if self.tick - self.day_start >= self.cfg.day_ticks:
            self._open_meeting(reason="dusk")

    def _timers(self, p: Player) -> None:
        if p.stun > 0:
            p.stun -= 1
        if not p.is_wolf:
            return
        if p.form == "human":
            p.cooldown = max(0, p.cooldown - 1)
            return
        p.form_left -= 1
        if p.form_left > 0:
            return
        if p.form == "to_beast":
            p.form, p.form_left, p.fed = "beast", round(self.cfg.beast_seconds * TPS), False
            p.beast_id = f"beast{self.rng.randrange(10 ** 6)}"
            self.emit("beast", who=p.name, place=self.place(p), **self._xy(p))
        elif p.form == "beast":
            self._turn_back(p)
        else:
            self._be_human(p)
            p.cooldown = round(self.cfg.cooldown_seconds * TPS)
            self.emit("human", who=p.name, place=self.place(p), witnesses=self.watchers(p.name), **self._xy(p))
            self.memories[p.name].on_human()

    def _be_human(self, p: Player) -> None:
        p.form, p.form_left, p.fed, p.stun, p.beast_id = "human", 0, False, 0, ""

    def _turn_back(self, p: Player) -> None:
        p.form, p.form_left = "to_human", max(1, round(self.cfg.change_seconds * TPS))
        self.emit("turning_human", who=p.name, place=self.place(p), **self._xy(p))

    # ── 操作 ──
    def _act(self, p: Player, c: Command) -> None:
        if c.say and self.cfg.field_talk and p.human:
            self._talk(p, c.say)
        d = math.hypot(c.mx, c.my) if math.isfinite(c.mx) and math.isfinite(c.my) else 0.0
        busy = p.form in ("to_beast", "to_human") or p.stun > 0
        p.moving = False
        if d > 0.05 and not busy:
            p.work = None                                # 動いたら作業はやめる
            v = (self.cfg.beast_speed if p.form == "beast" else self.cfg.speed) * DT * min(1.0, d)
            if not c.nudge:
                p.angle = math.atan2(c.my, c.mx)
            nx, ny = self.village.slide(p.x, p.y, c.mx / d * v, c.my / d * v, self.cfg.body_radius)
            p.moving = not c.nudge and math.hypot(nx - p.x, ny - p.y) > v * .1
            p.x, p.y = nx, ny
            if not c.nudge:
                self._leave_print(p)
        if busy:
            return
        if c.act == "work":
            self._start_work(p, c.target)
        elif c.act == "discard":
            self._discard(p)
        elif c.act == "ring":
            self._start_ring(p)
        elif c.act == "change":
            self._change(p)
        elif c.act == "attack":
            self._attack(p)
        if p.work:
            p.work.done += 1
            if p.work.done >= p.work.need:
                self._finish_work(p)

    # ── カラス ──
    def _become_crow(self, p: Player) -> None:
        if not p.is_wolf and not self.caller:
            self.caller = p.name
        p.crow, p.fell_day = self.cfg.crows, self.day
        self._be_human(p)

    def _fly(self, p: Player, c: Command) -> None:
        """壁も木も越えて飛ぶ。生きている人には見えない"""
        d = math.hypot(c.mx, c.my) if math.isfinite(c.mx) and math.isfinite(c.my) else 0.0
        p.moving = False
        if d > 0.05:
            p.work = None
            v = self.cfg.crow_speed * DT * min(1.0, d)
            if not c.nudge:
                p.angle = math.atan2(c.my, c.mx)
            p.moving = not c.nudge
            p.x = min(max(p.x + c.mx / d * v, 0.5), self.village.w - 0.5)
            p.y = min(max(p.y + c.my / d * v, 0.5), self.village.h - 0.5)
        if c.act == "work":
            self._start_work(p, c.target)
        elif c.act == "discard":
            self._discard(p)
        elif c.act == "caw":
            self._caw(p)
        if p.work:
            p.work.done += 1
            if p.work.done >= p.work.need:
                self._finish_work(p)

    def can_caw(self, p: Player) -> bool:
        """今、鳴けるか（鳴く役は死んだ次の日から 1 日 1 回、追放された人狼は 1 試合に 1 回）"""
        if not (p.crow and self.cfg.crow_caw) or (p.fell_day == self.day and not self.cfg.caw_same_day):
            return False
        if p.is_wolf:
            return self.cfg.crow_mimic and not p.mimicked and True not in self.caws
        return p.name == self.caller and False not in self.caws

    def _caw(self, p: Player) -> None:
        if not self.can_caw(p):
            return
        place = self.place(p)
        p.mimicked = p.is_wolf
        rec = {"who": p.name, "mimic": p.is_wolf, "area": self.village.area(place), "band": band_of(self.minutes()), "place": place}
        self.caws[p.is_wolf] = rec
        self.emit("caw", **rec, **self._xy(p))
        self.memories[p.name].on_caw(rec)

    def paw(self, q: Print) -> bool:
        """狼の足跡だと、見て分かるか"""
        return q.beast and self.tick >= q.shows

    def _leave_print(self, p: Player) -> None:
        beast = p.form == "beast" or self.tick <= p.trail
        if beast and not self.cfg.pawprints:
            beast = False
            if p.form == "beast":
                return
        if math.hypot(p.x - p.last_print[0], p.y - p.last_print[1]) < 0.7:
            return
        p.last_print = (p.x, p.y)
        if self.village.cell(p.x, p.y) in SNOWY:
            delay = 0 if p.form == "beast" else round(self.cfg.trail_delay_seconds * TPS)
            self.prints.append(Print(round(p.x, 2), round(p.y, 2), round(p.angle, 2), self.tick, beast, self.tick + delay, p.name))

    def _talk(self, p: Player, text: str) -> None:
        text = " ".join(str(text).split())[:self.cfg.talk_max_chars]
        if not text or self.tick - p.last_talk < TPS:
            return
        p.last_talk = self.tick
        heard = [q.name for q in self.players.values()
                 if q.alive and q is not p and math.hypot(q.x - p.x, q.y - p.y) <= self.cfg.hearing]
        self.emit("talk", who=p.name, text=text, heard=heard, place=self.place(p), **self._xy(p))
        for n in [p.name] + heard:
            self.memories[n].on_talk(p.name, text, visible=n == p.name or p.name in self.players[n].seen.people)

    # ── 支度 ──
    def doable(self, p: Player, target: str = "") -> Optional[tuple[str, Chore, Spot]]:
        """今いる所でできる支度（pick か drop）"""
        if not p.human or (p.crow and p.is_wolf):
            return None
        if p.carry:
            s = self.village.stations[p.carry.kind.dst]
            return ("drop", p.carry, s) if self.near(p, s) else None
        if self.stock:
            own = next((c.kind.item for c in p.chores if c.id == target), target)      # 支度の id でも、品の名前でもよい
            here = [(math.hypot(p.x - s.x, p.y - s.y), x, s) for x, s in self._sources if (not own or x == own) and self.near(p, s)]
            for _, x, s in sorted(here, key=lambda h: h[0]):
                if c := self.takeable(p, x):
                    return "pick", c, s
            return None
        for c in p.chores:
            if c.stage == "todo" and (not target or target in (c.id, c.kind.item)):
                s = self.village.stations[c.kind.src]
                if self.near(p, s):
                    return "pick", c, s
        return None

    def near(self, p: Player, s: Spot) -> bool:
        return math.hypot(p.x - s.x, p.y - s.y) <= REACH

    def _start_work(self, p: Player, target: str) -> None:
        if p.work:
            return
        job = self.doable(p, target)
        if not job:
            return
        kind, chore, spot = job
        sec = self.cfg.pick_seconds if kind == "pick" else self.cfg.drop_seconds
        p.work = Work(kind, spot, max(1, round(sec * TPS)), chore=chore)
        p.angle = math.atan2(spot.y - p.y, spot.x - p.x)

    def _finish_work(self, p: Player) -> None:
        w, p.work = p.work, None
        if w.kind == "ring":
            self._open_meeting(reason="bell", caller=p.name, bell=w.spot)
            return
        c = w.chore
        if w.kind == "pick":
            c.stage, p.carry = "carrying", c
        else:
            c.stage, p.carry = "done", None
            if not c.fake:
                self.deliveries.append({"tick": self.tick, "who": p.name, "item": c.kind.item, "crow": p.crow})
        self.emit(w.kind, who=p.name, item=c.kind.item, place=w.spot.place, fake=c.fake, **({"crow": True} if p.crow else {}), **({"helping": True} if c.helping else {}))
        self.memories[p.name].on_chore(w.kind, c)
        if self.stock:
            if w.kind == "drop":
                self.stock.left[c.kind.item] -= 1
                if self.stock.left[c.kind.item] == 0:
                    self._filled(c.kind.item)
        elif p.is_wolf and all(x.stage == "done" for x in p.chores):
            for x in p.chores:                           # ふりをする支度が尽きないように、また最初から
                x.stage = "todo"
        self._check_win()

    def progress(self) -> tuple[int, int]:
        return len(self.deliveries), self.total_chores

    def ledger_counts(self) -> dict[str, int]:
        """前の寄り合いのあと（＝今日）に納められた品の数。誰が納めたかは載らない。
        ver1 では生きている人の分だけ。村全体の仕事では、カラスの分も混ぜた合計だけにする（余りがカラスの分かどうかは、話し合いで推し量る）"""
        out: dict[str, int] = {}
        for d in self.deliveries:
            if d["tick"] > self._ledger_from and (self.stock or not d["crow"]):
                out[d["item"]] = out.get(d["item"], 0) + 1
        return out

    def crow_goods(self) -> int:
        """今日、カラスが納めた品の数。混ぜると人狼の嘘を数で確かめられなくなるので、分けて数だけ読み上げる"""
        return sum(d["tick"] > self._ledger_from and d["crow"] for d in self.deliveries)

    # ── 人狼 ──
    def _change(self, p: Player) -> None:
        if not p.is_wolf or not self.cfg.beast_form:
            return
        if p.form == "beast":
            self._turn_back(p)
        elif self.hungry(p):
            p.work = None
            p.form, p.form_left = "to_beast", max(1, round(self.cfg.change_seconds * TPS))
            self.emit("turning_beast", who=p.name, place=self.place(p), **self._xy(p))
            self.memories[p.name].on_beast()

    def kills_left(self, p: Player) -> bool:
        """今日、まだ襲える数が残っているか"""
        return p.is_wolf and (self.cfg.kills_per_day == 0 or p.kills_today < self.cfg.kills_per_day)

    def hungry(self, p: Player) -> bool:
        """今すぐ襲いにかかれるか（beast_form なら、狼になれるか、狼の姿でまだ襲っていない）"""
        return self.kills_left(p) and (p.form == "beast" and not p.fed or p.form == "human" and p.cooldown == 0)

    def prey(self, p: Player) -> Optional[str]:
        """今襲える相手（いちばん近い村人）"""
        if not self.hungry(p) or p.stun > 0 or (self.cfg.beast_form and p.form != "beast"):
            return None
        near = [(math.hypot(q.x - p.x, q.y - p.y), q.name) for q in self.villagers(alive=True)]
        near = [(d, n) for d, n in near if d <= self.cfg.attack_range
                and self.village.clear_line(p.x, p.y, self.players[n].x, self.players[n].y)]
        return min(near)[1] if near else None

    def _attack(self, p: Player) -> None:
        victim = self.prey(p)
        if not victim:
            return
        q = self.players[victim]
        saw_kill = [w for w in self.watchers(p.name) if w != victim]
        q.alive, q.fate, q.work = False, "killed", None
        item = q.carry.kind.item if q.carry else ""
        if q.carry:
            q.carry.stage, q.carry = "todo", None
        body = Body(victim, q.x, q.y, self.place(q), self.tick, p.name, item)
        self.bodies.append(body)
        p.kills_today += 1
        p.stun, p.work = round(self.cfg.feed_seconds * TPS), None
        if self.cfg.beast_form:
            p.fed = True
        else:
            p.cooldown = round(self.cfg.cooldown_seconds * TPS)
            p.trail = self.tick + p.stun + round(self.cfg.trail_seconds * TPS)
            p.angle = math.atan2(q.y - p.y, q.x - p.x)
        rec = {"killer": p.name, "victim": victim, "place": body.place, "witnesses": saw_kill}
        self.kills.append({"tick": self.tick, "day": self.day, **rec, **self._xy(q)})
        self.emit("kill", **rec, **self._xy(q))
        if not self.cfg.inherit_chores and not self.cfg.crows and not self.stock:
            self.total_chores -= sum(c.stage != "done" for c in q.chores)
        self.memories[p.name].on_kill(victim)
        if not self.cfg.beast_form:                      # 人の姿のまま襲うので、見た人には誰がやったか分かる
            for w in saw_kill:
                self._note(self.players[w], "attack", victim)
                self.memories[w].on_attack(p.name, victim, body.place)
            for w in self.crows():                       # 空から見ていたカラス
                if p.name in self.players[w].seen.people:
                    self.memories[w].on_attack(p.name, victim, body.place)
        self.memories[victim].on_dead("" if self.cfg.beast_form and self.cfg.beast_anonymous else p.name)
        self._become_crow(q)
        self._check_win()

    # ── 鐘 ──
    def bell_near(self, p: Player) -> Optional[Spot]:
        """手の届く鐘（昼に鳴らせるルールのときだけ）"""
        return next((b for b in self.village.bells if self.near(p, b)), None) if self.cfg.day_bell else None

    def _start_ring(self, p: Player) -> None:
        bell = self.bell_near(p)
        if bell and p.human and p.evidence and not (p.work and p.work.kind == "ring"):
            p.work = Work("ring", bell, max(1, round(self.cfg.ring_seconds * TPS)))
            p.angle = math.atan2(bell.y - p.y, bell.x - p.x)

    # ── 目 ──
    def sight(self, p: Player) -> float:
        return self.cfg.sight_wolf if p.is_wolf and not p.crow else self.cfg.sight_villager

    def _look(self) -> None:
        v, r = self.village, self.cfg.body_radius
        alive = [p for p in self.players.values() if p.alive]
        paws = [q for q in self.prints if self.paw(q)]
        for p in alive:
            s = self.sight(p)
            seen = Seen()
            for q in alive:
                if q is not p and v.can_see(p.x, p.y, q.x, q.y, s, r):
                    (seen.beasts if q.form == "beast" else seen.people).append(q.name)
            for b in self.bodies:
                if v.can_see(p.x, p.y, b.x, b.y, s, r):
                    seen.bodies.append(b.victim)
            if paws and self.tick % 5 == p.index % 5:
                seen.paws = [q for q in paws if v.can_see(p.x, p.y, q.x, q.y, s, 0.1)]
            p.seen = seen
            for n in seen.bodies:
                self._note(p, "body", n)
            for n in seen.beasts:
                self._note(p, "beast", self.players[n].beast_id)
            for n in seen.people:
                if self.players[n].form != "human":
                    self._note(p, "change", n)
        for n in self.crows():                                # カラスは上から見るので、壁や木にさえぎられない
            p = self.players[n]
            near = lambda q, s=self.cfg.sight_villager + r: math.hypot(q.x - p.x, q.y - p.y) <= s     # noqa: E731,B023
            p.seen = Seen(people=[q.name for q in alive if q.form != "beast" and near(q)], beasts=[q.name for q in alive if q.form == "beast" and near(q)],
                          bodies=[b.victim for b in self.bodies if near(b)], paws=[q for q in paws if near(q)],
                          crows=[m for m in self.crows() if m != n and near(self.players[m])])

    @staticmethod
    def _note(p: Player, kind: str, what: str) -> None:
        if not any(e["kind"] == kind and e["what"] == what for e in p.evidence):
            p.evidence.append({"kind": kind, "what": what})

    def watchers(self, name: str) -> list[str]:
        """今その人が見えている、生きている人（村人も人狼も）"""
        q = self.players[name]
        return [p.name for p in self.players.values() if p.alive and p.name != name
                and self.village.can_see(p.x, p.y, q.x, q.y, self.sight(p), self.cfg.body_radius)]

    def place(self, p: Player) -> str:
        return self.village.place_at(p.x, p.y)

    @staticmethod
    def _xy(p: Player) -> dict:
        return {"x": round(p.x, 2), "y": round(p.y, 2)}

    # ── 寄り合い ──
    def _open_meeting(self, reason: str, caller: str = "", bell: Optional[Spot] = None) -> None:
        for n in self.active():
            p = self.players[n]
            p.work = None
            if p.form != "human":                        # 鐘の音で人の姿に戻る（誰にも見られない）
                self._be_human(p)
            if self.stock and p.carry:                   # 日が暮れたら、手は空になる
                self.memories[n].on_lost(p.carry.kind.item)
                self.emit("lost", who=n, item=p.carry.kind.item)
                p.carry.stage, p.carry = "todo", None
        self.phase = "meeting"
        self.meeting_no += 1
        missing = [n for n, p in self.players.items() if not p.alive and n not in self.known_dead and n not in self.exiled]
        could = self.cfg.caw_same_day or bool(self.known_dead or self.exiled)      # 今日、鳴けるカラスがいたかもしれないか（前の日までに誰かが欠けていたか。全員が知っている）
        done, total = self.progress()
        said = self.caws.get(True) or self.caws.get(False)    # 鳴きまねがあった日は、そちらが本物の代わりになる
        self.call = {
            "no": self.meeting_no, "day": self.day, "clock": self.clock(), "tick": self.tick, "reason": reason,
            "caller": caller, "bell": bell.place if bell else "", "missing": missing,
            "ledger": self.ledger_counts() if self.cfg.ledger else None, "crow_goods": self.crow_goods() if self.cfg.crows and not self.stock else None, "done": done, "total": total,
            **({"work": dict(self.stock.today), "allotment": self.allotment} if self.stock else {}),
            "caw": {k: said[k] for k in ("area", "band")} if said else {} if self.cfg.crows and self.cfg.crow_caw and could else None,
            "bodies": [{"victim": b.victim, "place": b.place} for b in self.bodies] if self.cfg.announce_body_place else [],
        }
        self.emit("meeting_open", **{k: v for k, v in self.call.items() if k not in ("day", "clock", "tick")},
                  body_seen_by={b.victim: [n for n in self.alive() if any(
                      e["kind"] == "body" and e["what"] == b.victim for e in self.players[n].evidence)] for b in self.bodies},
                  **({"caw_by": said["who"], "caw_mimic": said["mimic"]} if said else {}))
        if not self.cfg.reporting:                       # 申告があるときは、書き終わるまで点呼をしない（meeting.py が呼ぶ）
            self.roll_call()

    def roll_call(self) -> None:
        """点呼と帳簿：誰が欠けたかと、納められた数が、全員に知れる"""
        self.known_dead += self.call["missing"]
        for n in self.active():
            self.memories[n].on_meeting(self.call)

    def close_meeting(self, exiled: Optional[str]) -> None:
        """寄り合いの結果を反映して、次の朝へ（決着がついていれば終わり）"""
        if self.phase != "meeting":
            raise RuntimeError("寄り合いの途中ではない")
        if exiled:
            p = self.players[exiled]
            p.alive, p.fate = False, "exiled"
            if p.carry:
                p.carry.stage, p.carry = "todo", None
            self.exiled[exiled] = p.role
            if not self.cfg.inherit_chores and not self.cfg.crows and not p.is_wolf and not self.stock:
                self.total_chores -= sum(c.stage != "done" for c in p.chores)
        self.emit("exile", who=exiled or "", role=self.players[exiled].role if exiled else "")
        for n in self.players:
            if self.players[n].alive or self.players[n].crow or n == exiled:
                self.memories[n].on_exile(exiled)
        if exiled:
            self._become_crow(self.players[exiled])
        if self._check_win():
            return
        if self.day >= self.cfg.max_days:
            self._finish("", "max_days")
            return
        self._dawn()

    # ── 勝敗 ──
    def _check_win(self) -> bool:
        if self.phase == "over":
            return True
        wolves, villagers = len(self.wolves(alive=True)), len(self.villagers(alive=True))
        done, total = self.progress()
        if wolves == 0:
            self._finish(VILLAGER, "exile")
        elif villagers <= wolves:
            self._finish(WOLF, "kill")
        elif done >= total:
            self._finish(VILLAGER, "chores")
        return self.phase == "over"

    def _finish(self, winner: str, reason: str) -> None:
        self.phase, self.winner, self.win_reason = "over", winner, reason
        done, total = self.progress()
        self.emit("game_over", winner=winner, reason=reason, alive=self.alive(), done=done, total=total)
        for n in self.players:
            self.memories[n].finish()


WIN_TEXT = {
    (VILLAGER, "chores"): "冬支度がすべて整い、村は門を閉ざした。村人の勝ち。",
    (VILLAGER, "exile"): "人狼はすべて村を追われた。村人の勝ち。",
    (WOLF, "kill"): "村人の数が人狼と並んだ。もう誰も止められない。人狼の勝ち。",
    ("", "max_days"): "決着がつかないまま、日が尽きた。勝者なし。",
}
