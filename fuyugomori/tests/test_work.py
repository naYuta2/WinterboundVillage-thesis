"""村全体の仕事（ver2）：取る・納める・破棄、そろったとき、手伝い、日没、カラス。"""
import math
from collections import Counter

import pytest

from fuyugomori.config import make_config
from fuyugomori.game import CHORES, Command, Game

ROLES = {"アキラ": "wolf", "イツキ": "villager", "カエデ": "villager", "シオン": "villager", "ナギサ": "villager"}


def start(table, today=None, **cfg) -> Game:
    """今日のリストと分担を決めて、昼から始める。table にない人は、分担なし"""
    g = Game(make_config({"players": len(ROLES), "wolves": 1, "plan": False, **cfg}), names=list(ROLES), roles=ROLES, seed=1)
    units = Counter(x for items in table.values() for x in items)
    g.stock.days[0] = dict(today or units)
    g.start()
    g.allot({n: table.get(n, []) for n in ROLES}, "draft")
    for n in ROLES:                                      # 台から離れた所に、ばらけて立たせる
        g.players[n].x, g.players[n].y = 31 + 1.2 * list(ROLES).index(n), 26
    return g


def at(g: Game, name: str, item: str, end: str) -> None:
    s = g.village.stations[getattr(CHORES[item], end)]
    g.players[name].x, g.players[name].y = g.village.beside(s, s.x, s.y)


def work(g: Game, name: str, item: str, end: str, until_done: bool = True) -> None:
    at(g, name, item, end)
    g.step({name: Command(act="work", target=item)})
    if until_done:
        for _ in range(round(max(g.cfg.pick_seconds, g.cfg.drop_seconds) * 20) + 1):
            g.step({})


def fetch(g, name, item): work(g, name, item, "src")
def deliver(g, name, item): work(g, name, item, "dst")
def kinds(g, name): return [e["kind"] for e in g.memories[name].entries]


def test_only_delivering_lowers_the_count():
    g = start({"イツキ": ["薪", "薪"]})
    fetch(g, "イツキ", "薪")
    assert g.players["イツキ"].carry.kind.item == "薪" and g.stock.left == {"薪": 2}
    deliver(g, "イツキ", "薪")
    assert g.players["イツキ"].carry is None and g.stock.left == {"薪": 1} and g.progress()[0] == 1


def test_a_hoarder_cannot_stop_the_work():
    """1 人が持ったまま動かなくても、ほかの人が同じ品を取って納められる"""
    g = start({"アキラ": ["薪"], "イツキ": []})
    fetch(g, "アキラ", "薪")
    fetch(g, "イツキ", "薪")
    assert g.players["イツキ"].carry and g.players["アキラ"].carry
    deliver(g, "イツキ", "薪")
    assert g.stock.left == {"薪": 0} and g.players["アキラ"].carry is None
    assert g.players["アキラ"].chores[0].stage == "filled"
    e = next(e for e in g.memories["アキラ"].entries if e["kind"] == "filled")
    assert e["data"] == {"item": "薪", "held": True}


def test_filled_is_told_only_to_those_it_concerns():
    g = start({"イツキ": ["薪"], "カエデ": ["薪"], "シオン": ["水"], "ナギサ": []}, today={"薪": 1, "水": 1})
    fetch(g, "イツキ", "薪")
    deliver(g, "イツキ", "薪")
    assert "filled" in kinds(g, "カエデ") and g.players["カエデ"].chores[0].over
    assert not {"filled"} & {*kinds(g, "シオン"), *kinds(g, "ナギサ"), *kinds(g, "イツキ")}


def test_filling_up_cancels_work_in_progress():
    g = start({"イツキ": ["薪"], "カエデ": ["薪"]}, today={"薪": 1})
    fetch(g, "イツキ", "薪")
    fetch(g, "カエデ", "薪")
    work(g, "カエデ", "薪", "dst", until_done=False)       # カエデが納めている途中で、イツキが先に納める
    g.players["カエデ"].work.done = 0
    at(g, "イツキ", "薪", "dst")
    g.step({"イツキ": Command(act="work")})
    g.players["イツキ"].work.done = g.players["イツキ"].work.need - 1
    g.step({})
    assert g.players["カエデ"].work is None and g.players["カエデ"].carry is None
    assert g.progress()[0] == 1 and g.stock.left["薪"] == 0


def test_help_only_after_ones_own_share():
    g = start({"イツキ": ["水"], "カエデ": ["薪", "薪"], "シオン": []})
    at(g, "イツキ", "薪", "src")
    assert g.doable(g.players["イツキ"]) is None          # まだ自分の水が残っている
    at(g, "シオン", "薪", "src")
    assert g.doable(g.players["シオン"])[1].helping        # 分担のない人は、朝から手伝える
    fetch(g, "イツキ", "水")
    deliver(g, "イツキ", "水")
    fetch(g, "イツキ", "薪")
    deliver(g, "イツキ", "薪")
    assert g.stock.left["薪"] == 1 and g.carried_today("イツキ") == {"薪": 1, "水": 1}
    drop = [e for e in g.events if e["kind"] == "drop"][-1]
    assert drop["helping"] and [c.stage for c in g.players["カエデ"].chores] == ["todo", "todo"]


def test_discard_anywhere_and_fetch_again():
    g = start({"イツキ": ["薪"]})
    fetch(g, "イツキ", "薪")
    g.players["イツキ"].x, g.players["イツキ"].y = 31, 24
    g.players["カエデ"].x, g.players["カエデ"].y = 32.5, 24
    g.step({})
    g.step({"イツキ": Command(act="discard")})
    p = g.players["イツキ"]
    assert p.carry is None and p.chores[0].stage == "todo" and g.stock.left == {"薪": 1}
    e = next(e for e in g.events if e["kind"] == "discard")
    assert "カエデ" in e["witnesses"] and "toss" in kinds(g, "カエデ") and "discard" in kinds(g, "イツキ")
    fetch(g, "イツキ", "薪")
    assert p.carry
    g.step({"カエデ": Command(act="discard")})              # 手ぶらなら、何も起きない
    assert sum(e["kind"] == "discard" for e in g.events) == 1


def test_wolves_really_work():
    g = start({"アキラ": ["薪"]}, today={"薪": 1})
    fetch(g, "アキラ", "薪")
    deliver(g, "アキラ", "薪")
    assert g.progress()[0] == 1 and g.ledger_counts() == {"薪": 1}
    assert not {"fake_pick", "fake_drop"} & set(kinds(g, "アキラ"))


def test_the_count_is_seen_only_at_the_stand():
    g = start({"イツキ": ["薪", "薪"], "カエデ": ["水"]})
    g.step({})
    assert not g.left_near(g.players["カエデ"]) and "薪" not in g.memories["カエデ"].stock
    at(g, "カエデ", "薪", "src")
    for _ in range(4):
        g.step({})
    assert g.memories["カエデ"].stock["薪"][0] == 2
    assert next(e for e in g.memories["カエデ"].entries if e["kind"] == "left")["data"] == {"item": "薪", "n": 2}


def test_dusk_empties_hands_and_leftovers_come_back():
    g = start({"イツキ": ["薪", "薪"]}, report=False)
    fetch(g, "イツキ", "薪")
    deliver(g, "イツキ", "薪")
    fetch(g, "イツキ", "薪")
    g.stock.days[1] = {"薪": 1, "水": 2}
    g.tick = g.day_start + g.cfg.day_ticks - 1
    g.step({})
    assert g.phase == "meeting" and g.players["イツキ"].carry is None and "lost" in kinds(g, "イツキ")
    g.close_meeting(None)
    assert g.day == 2 and g.stock.today == {"薪": 2, "水": 2} == g.stock.left
    assert Counter(x for v in g.allotment.values() for x in v) == {"薪": 2, "水": 2}


def test_all_work_done_wins_but_a_days_work_does_not_end_the_day():
    g = start({"イツキ": ["薪"]}, work_by_day="1,1")
    g.stock.days[:] = [{"薪": 1}, {"水": 1}]
    fetch(g, "イツキ", "薪")
    deliver(g, "イツキ", "薪")
    assert g.phase == "day" and g.stock.left == {"薪": 0}
    g.total_chores = 1                                     # 全体が終われば、その場で村人の勝ち
    g._check_win()
    assert g.phase == "over" and g.win_reason == "chores"


def test_the_dead_carry_on_for_anyone_and_the_ledger_does_not_say_so():
    g = start({"イツキ": [], "カエデ": ["薪", "薪"]}, report=False)
    p = g.players["イツキ"]
    p.alive, p.fate = False, "killed"
    g._become_crow(p)
    for end in ("src", "dst"):
        s = g.village.stations[getattr(CHORES["薪"], end)]
        p.x, p.y = s.x, s.y
        g.step({"イツキ": Command(act="work")})
        for _ in range(100):
            g.step({})
    assert g.stock.left == {"薪": 1} and g.ledger_counts() == {"薪": 1} and g.carried_today("イツキ") == {}
    g.tick = g.day_start + g.cfg.day_ticks - 1
    g.step({})
    assert g.call["crow_goods"] is None and g.call["ledger"] == {"薪": 1}


def test_an_exiled_wolf_cannot_carry():
    g = start({"アキラ": ["薪"]})
    p = g.players["アキラ"]
    p.alive = False
    g._become_crow(p)
    s = g.village.stations[CHORES["薪"].src]
    p.x, p.y = s.x, s.y
    assert g.doable(p) is None


def test_dying_with_an_item_loses_it():
    g = start({"イツキ": ["薪"]})
    fetch(g, "イツキ", "薪")
    g.players["アキラ"].x, g.players["アキラ"].y = g.players["イツキ"].x + .8, g.players["イツキ"].y
    g.players["アキラ"].cooldown = 0
    g.step({"アキラ": Command(act="attack")})
    assert not g.players["イツキ"].alive and g.stock.left == {"薪": 1} and g.bodies[0].item == "薪"


@pytest.mark.parametrize("players, want", [(8, [18, 14, 10]), (6, [14, 10, 8]), (4, [9, 7, 5])])
def test_work_scales_with_the_village(players, want):
    c = make_config({"players": players, "wolves": 1})
    assert c.work_plan() == want
    g = Game(c, seed=4)
    assert [sum(d.values()) for d in g.stock.days] == want and g.total_chores == sum(want)


def test_the_draft_uses_every_item_once_and_the_same_seed_repeats_it():
    a, b = Game(make_config({}), seed=9), Game(make_config({}), seed=9)
    a.start(), b.start()
    assert a.draft == b.draft and a.phase == "plan"
    assert Counter(x for v in a.draft.values() for x in v) == a.stock.today
    assert set(a.draft) == set(a.players)


def test_the_plan_can_be_switched_off():
    g = Game(make_config({"plan": False}), seed=9)
    g.start()
    assert g.phase == "day" and g.allotment == g.draft and all(math.isfinite(p.x) for p in g.players.values())
