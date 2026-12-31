"""ルール：勝敗・支度・人狼・鐘・視野"""
import math

import pytest

from fuyugomori.config import make_config
from fuyugomori.game import Command, Game

from .conftest import put, run, to_beast, V1

PLAZA = (31.0, 21.0)


def test_one_unit_is_one_body_and_default_sight():
    c = make_config(V1)
    assert (c.sight_villager, c.sight_wolf) == (5, 8)


def test_wolf_sees_farther_than_villager(make_game):
    g = make_game()
    put(g, アキラ=PLAZA, イツキ=(PLAZA[0] - 6, PLAZA[1]))
    assert "イツキ" in g.players["アキラ"].seen.people          # 6 ユニット：人狼（8）には見える
    assert "アキラ" not in g.players["イツキ"].seen.people       # 村人（5）には見えない


def test_villagers_win_when_every_chore_is_done(make_game):
    g = make_game(chores=1, day_seconds=600)
    for n in ("イツキ", "カエデ", "シオン"):
        p = g.players[n]
        for kind, act in (("src", "pick"), ("dst", "drop")):
            s = g.village.stations[getattr(p.chores[0].kind, kind)]
            p.x, p.y = g.village.beside(s, p.x, p.y)
            assert g.phase == "day"
            g.step({n: Command(act="work")})
            run(g, 85)
    assert (g.phase, g.winner, g.win_reason) == ("over", "villager", "chores")


def test_moving_cancels_work(make_game):
    g = make_game()
    p = g.players["イツキ"]
    s = g.village.stations[p.chores[0].kind.src]
    p.x, p.y = g.village.beside(s, p.x, p.y)
    g.step({"イツキ": Command(act="work")})
    assert p.work
    run(g, 5, イツキ=dict(mx=1.0))
    assert not p.work and p.chores[0].stage == "todo"


def test_wolf_chores_do_not_count(make_game):
    g = make_game()
    p = g.players["アキラ"]
    c = p.chores[0]
    for spot in (c.kind.src, c.kind.dst):
        s = g.village.stations[spot]
        p.x, p.y = g.village.beside(s, p.x, p.y)
        g.step({"アキラ": Command(act="work", target=c.id)})
        run(g, 85)
    assert c.stage == "done" and g.progress()[0] == 0 and g.ledger_counts() == {}


def test_beast_rule_attack_needs_beast_form_and_range(make_game):
    g = make_game(beast_form=True)
    put(g, アキラ=PLAZA, イツキ=(PLAZA[0] + 1, PLAZA[1]), カエデ=(6, 9), シオン=(6, 9))
    g.step({"アキラ": Command(act="attack")})
    assert g.players["イツキ"].alive                            # 人の姿では襲えない
    to_beast(g, "アキラ")
    g.step({"アキラ": Command(act="attack")})
    assert not g.players["イツキ"].alive and [b.victim for b in g.bodies] == ["イツキ"]
    put(g, カエデ=(g.players["アキラ"].x + .5, g.players["アキラ"].y))
    run(g, 20)
    g.step({"アキラ": Command(act="attack")})
    assert g.players["カエデ"].alive                            # 1 度に 1 人


FAR = dict(カエデ=(6, 9), シオン=(6, 9))


def strike(g, **where):
    """アキラが広場で、目の前のイツキを襲う"""
    put(g, アキラ=PLAZA, イツキ=(PLAZA[0] + 1, PLAZA[1]), **{**FAR, **where})
    g.players["アキラ"].cooldown = 0
    g.step({"アキラ": Command(act="attack")})
    assert not g.players["イツキ"].alive


def test_wolf_attacks_in_human_form_at_once(make_game):
    g = make_game(day_seconds=600)
    put(g, アキラ=PLAZA, イツキ=(PLAZA[0] + 1, PLAZA[1]), **FAR)
    g.step({"アキラ": Command(act="attack")})
    assert g.players["イツキ"].alive                            # 朝のうちは、まだ襲えない
    strike(g)
    p = g.players["アキラ"]
    assert p.form == "human" and p.cooldown == round(g.cfg.cooldown_seconds * 20)
    assert not any(e["kind"] in ("turning_beast", "beast") for e in g.events)
    put(g, カエデ=(p.x + .5, p.y))
    p.cooldown = 0
    run(g, 30, アキラ=dict(act="attack"))
    assert g.players["カエデ"].alive                            # 1 日に襲えるのは、人狼 1 人につき 1 人まで
    g.step({"アキラ": Command(act="change")})
    assert p.form == "human"                                   # 狼の姿には、ならない


def test_only_those_who_saw_the_attack_learn_the_name(make_game):
    g = make_game(day_seconds=600)
    strike(g, カエデ=(PLAZA[0], PLAZA[1] + 3))
    saw = [e for e in g.memories["カエデ"].entries if e["kind"] == "attack"]
    assert len(saw) == 1 and "アキラがイツキを襲って殺すのを見た" in g.memories["カエデ"].text(saw[0])
    assert "アキラ" in g.memories["カエデ"].proven and g.players["カエデ"].evidence
    assert not any(e["kind"] == "body" for e in g.memories["カエデ"].entries)      # 見ていた亡骸を「見つけた」とは書かない
    assert not any(e["kind"] == "attack" for e in g.memories["シオン"].entries) and not g.memories["シオン"].proven
    # あとから来た人に分かるのは、亡骸だけ
    put(g, アキラ=(6, 20), シオン=(PLAZA[0], PLAZA[1] + 2))
    assert [e["kind"] for e in g.memories["シオン"].entries if e["kind"] in ("body", "attack")] == ["body"]
    assert "アキラ" not in g.memories["シオン"].log().split("亡骸")[-1]


def test_paw_trail_shows_only_after_the_walker_has_left(make_game):
    g = make_game(day_seconds=600)
    strike(g)
    run(g, 40, アキラ=dict(mx=-1.0))
    trail = [q for q in g.prints if q.beast]
    assert trail and not any(g.paw(q) for q in trail)          # 残した直後は、人の足跡と見分けがつかない
    run(g, round(g.cfg.trail_delay_seconds * 20) + 5, アキラ=dict(mx=-1.0))
    assert g.paw(trail[0])
    walker = g.players["アキラ"]
    assert math.hypot(walker.x - trail[0].x, walker.y - trail[0].y) > g.cfg.sight_villager
    n = len([q for q in g.prints if q.beast])
    run(g, round(g.cfg.trail_seconds * 20), アキラ=dict(mx=-1.0))
    m = len([q for q in g.prints if q.beast])
    run(g, 60, アキラ=dict(mx=1.0))
    assert m >= n and len([q for q in g.prints if q.beast]) <= m      # しばらくすれば、もう残らない


def test_no_trail_when_pawprints_are_off(make_game):
    g = make_game(day_seconds=600, pawprints=False)
    strike(g)
    run(g, 60, アキラ=dict(mx=-1.0))
    assert g.prints and not any(q.beast for q in g.prints)


@pytest.mark.parametrize("beast", [False, True])
def test_no_attack_through_a_wall(make_game, beast):
    g = make_game(attack_range=3.0, beast_form=beast)
    # 薬師の家の壁をはさんで立つ
    v = g.village
    a, b = next(((x + .5, y - .5), (x + .5, y + 1.5)) for y in range(1, v.h - 1) for x in range(1, v.w)
                if v.terrain[y][x] == "#" and not v.solid(x, y - 1) and not v.solid(x, y + 1))
    put(g, アキラ=(6, 9), イツキ=(30, 21), カエデ=(30, 21), シオン=(30, 21))
    if beast:
        to_beast(g, "アキラ")
    g.players["アキラ"].cooldown = 0
    put(g, アキラ=a, イツキ=b)
    assert math.dist(a, b) <= 3 and g.prey(g.players["アキラ"]) is None


def test_wolves_win_on_parity(make_game):
    g = make_game()
    for n in ("イツキ", "カエデ"):
        wolf = g.players["アキラ"]
        put(g, アキラ=PLAZA, **{n: (PLAZA[0] + .8, PLAZA[1])}, シオン=(6, 9))
        wolf.cooldown = wolf.kills_today = 0
        g.step({"アキラ": Command(act="attack")})
        run(g, 25)
    assert (g.winner, g.win_reason) == ("wolf", "kill")          # 人狼 1・村人 1


def test_exile_of_all_wolves_wins(make_game):
    g = make_game(day_seconds=20)
    run(g, 20 * 20)
    assert g.phase == "meeting"
    g.close_meeting("アキラ")
    assert (g.winner, g.win_reason) == ("villager", "exile")


def test_day_always_ends_in_a_meeting(make_game):
    g = make_game(day_seconds=20)
    run(g, 20 * 20 - 1)
    assert g.phase == "day"
    g.step({})
    assert g.phase == "meeting" and g.call["reason"] == "dusk" and g.clock() == "16:00"


def test_bell_rule_needs_evidence(make_game):
    g = make_game(day_bell=True)
    bell = g.village.bells[0]
    put(g, イツキ=g.village.beside(bell, 31, 21), アキラ=(6, 9), カエデ=(6, 9), シオン=(6, 9))
    run(g, 60, イツキ=dict(act="ring"))
    assert g.phase == "day"                                    # 何も見ていなければ鳴らせない
    g.players["イツキ"].evidence.append(("body", "カエデ"))
    run(g, 60, イツキ=dict(act="ring"))
    assert g.phase == "meeting" and g.call["caller"] == "イツキ"


def test_nothing_opens_a_meeting_before_dusk(make_game):
    g = make_game(day_seconds=30)
    put(g, イツキ=g.village.beside(g.village.bells[0], 31, 21), アキラ=(6, 9), カエデ=(6, 9), シオン=(6, 9))
    g.players["イツキ"].evidence.append(("body", "カエデ"))
    assert g.bell_near(g.players["イツキ"]) is None
    run(g, 30 * 20 - 5, イツキ=dict(act="ring"))
    assert g.phase == "day" and g.meeting_no == 0
    run(g, 10)
    assert g.phase == "meeting" and g.call["reason"] == "dusk"


def test_each_wolf_has_its_own_kill_and_gets_it_back_next_morning(make_game):
    names = ["アキラ", "イツキ", "カエデ", "シオン", "ツバサ", "ナギサ", "ヒナタ", "マコト"]
    g = make_game(roles={n: "wolf" if n in ("アキラ", "イツキ") else "villager" for n in names}, day_seconds=30)
    away = {n: (6, 9) for n in names[4:]}
    put(g, アキラ=PLAZA, カエデ=(PLAZA[0] + 1, PLAZA[1]), イツキ=(6, 20), シオン=(7, 20), **away)
    for w in ("アキラ", "イツキ"):
        g.players[w].cooldown = 0
    g.step({"アキラ": Command(act="attack"), "イツキ": Command(act="attack")})
    assert not g.players["カエデ"].alive and not g.players["シオン"].alive
    assert not any(g.hungry(g.players[w]) for w in ("アキラ", "イツキ"))
    run(g, 30 * 20)
    g.close_meeting(None)
    g.players["アキラ"].cooldown = 0
    assert g.day == 2 and g.hungry(g.players["アキラ"])


@pytest.mark.parametrize("n", [0, 2])
def test_more_kills_when_configured(make_game, n):
    g = make_game(day_seconds=600, kills_per_day=n, cooldown_seconds=1)
    strike(g)
    p = g.players["アキラ"]
    put(g, カエデ=(p.x + .5, p.y))
    assert g.prey(p) is None                                   # 次に襲えるまでの間はある
    run(g, 21)
    assert g.prey(p) == "カエデ"


def test_beast_is_anonymous_but_changing_is_not(make_game):
    g = make_game(day_seconds=600, beast_form=True)
    put(g, アキラ=PLAZA, イツキ=(PLAZA[0] + 3, PLAZA[1]), カエデ=(6, 9), シオン=(6, 9))
    to_beast(g, "アキラ")
    seen = [(e["kind"], e["data"].get("who")) for e in g.memories["イツキ"].entries if e["kind"] in ("change", "beast")]
    assert ("change", "アキラ") in seen                        # 変わるところを見れば、名前まで分かる
    g2 = make_game(day_seconds=600, beast_form=True)
    put(g2, アキラ=(6, 9), イツキ=(31, 21), カエデ=(31, 21), シオン=(31, 21))
    to_beast(g2, "アキラ")
    put(g2, アキラ=(33, 21))
    beast = [e for e in g2.memories["イツキ"].entries if e["kind"] == "beast"]
    assert beast and beast[0]["data"]["who"] == ""
    assert "アキラ" not in g2.memories["イツキ"].text(beast[0])


def test_chores_of_the_dead_are_inherited_without_crows(make_game):
    g = make_game(day_seconds=20, crows=False)
    total = g.progress()[1]
    run(g, 20 * 20)
    g.close_meeting("イツキ")
    assert g.phase == "day" and g.progress()[1] == total
    left = [c for p in g.villagers(alive=True) for c in p.chores]
    assert len(left) == total and sum(c.inherited_from == "イツキ" for c in left) == g.cfg.chores


def test_talk_reaches_only_nearby(make_game):
    g = make_game()
    put(g, イツキ=PLAZA, カエデ=(PLAZA[0] + 4, PLAZA[1]), シオン=(6, 9), アキラ=(6, 9))
    run(g, 25)
    g.step({"イツキ": Command(say="水をくんでくる")})
    ev = next(e for e in g.events if e["kind"] == "talk")
    assert ev["heard"] == ["カエデ"]
    assert not any(e["kind"] == "heard" for e in g.memories["シオン"].entries)


@pytest.mark.parametrize("bad", [{"players": 4, "wolves": 2}, {"players": 13}, {"wolves": 0}, {"day_seconds": 5}, {"なぞ": 1}])
def test_unplayable_settings_are_refused(bad):
    with pytest.raises(ValueError):
        make_config({**V1, **bad})


def test_same_seed_same_roles():
    c = make_config(V1)
    a, b = Game(c, seed=7), Game(c, seed=7)
    assert {n: p.role for n, p in a.players.items()} == {n: p.role for n, p in b.players.items()}
    assert [c.kind.item for p in a.players.values() for c in p.chores] == [c.kind.item for p in b.players.values() for c in p.chores]
